"""Lifecycle manager: launch, close, restart and reconnect, for one game at a time.

It works through the adapter's integration (integration.py), never a particular protocol.

States:
  stopped       no game session
  launching     asked the platform to start the game, waiting for its integration to answer
  connected     the integration answered and described the game
  running       the game was started but offers no integration (e.g. Phone Destroyer)
  lost          the connection broke (game closed or crashed); the host keeps working
"""

import threading
import time

from .integration import FINAL_CODES
from .protocol import LinkError

STOPPED, LAUNCHING, CONNECTED, RUNNING, LOST = "stopped", "launching", "connected", "running", "lost"
OPERATIONS = ("read", "write", "act", "events")
# GameLink method names, still accepted by call() for code written before integrations existed.
_LEGACY = {"state.get": ("read", lambda p: [p.get("keys")]), "state.set": ("write", lambda p: [p["key"], p["value"]]),
           "action.run": ("act", lambda p: [p["name"], p.get("args")]), "events.poll": ("events", lambda p: [p.get("since", 0)])}


class HostError(Exception):
    def __init__(self, message, code="host_error"):
        super().__init__(message)
        self.code = code


class HostSession:
    def __init__(self, platform, adapter, connect_attempts: int = 20, retry_delay: float = 0.15):
        self.platform = platform
        self.adapter = adapter
        self.state = STOPPED
        self.link = None        # integration.GameConnection
        self.described = None   # its neutral description of the game
        self.history = []
        self._lock = threading.RLock()
        self._attempts = connect_attempts
        self._delay = retry_delay

    @property
    def hello(self):  # older name
        return self.described

    @property
    def has_integration(self):
        return self.adapter.integration is not None

    def _log(self, what):
        self.history.append({"time": time.strftime("%H:%M:%S"), "state": self.state, "event": what})
        del self.history[:-50]

    def _set(self, state, what):
        self.state = state
        self._log(what)

    # --- connecting ---

    def _connect(self, attempts):
        last = None
        for i in range(attempts):
            try:
                conn = self.adapter.integration.connect(self.platform, self.adapter)
            except LinkError as exc:
                last = exc
                if exc.code in FINAL_CODES:
                    raise HostError(f"cannot connect to {self.adapter.name}: {exc}", code=exc.code)
                time.sleep(self._delay * min(i + 1, 5))
                continue
            described = conn.describe()
            if described.get("game_id") != self.adapter.id:
                conn.close()
                raise HostError(f"the game says it is '{described.get('game_id')}', expected '{self.adapter.id}'",
                                code="incompatible")
            self.link, self.described = conn, described
            self._set(CONNECTED, f"connected to {described.get('game_name')} {described.get('game_version')} "
                                 f"({described.get('protocol')})")
            return
        raise HostError(f"no connection to {self.adapter.name}: {last}", code="link_failed")

    def launch(self):
        with self._lock:
            if self.state == CONNECTED and self.link and self.link.alive:
                return self.status()
            self._set(LAUNCHING, f"launching {self.adapter.name}")
            try:
                self.platform.launch(self.adapter)
            except LinkError as exc:
                self._set(STOPPED, f"launch failed: {exc}")
                raise HostError(str(exc), code=exc.code)
            if not self.has_integration:
                self._set(RUNNING, "started; this game offers no integration, so the host can only watch it from outside")
                return self.status()
            try:
                self._connect(self._attempts)
            except HostError as exc:
                self._set(LOST, str(exc))
                raise
            return self.status()

    def attach(self):
        """Reconnect to a game that is already running (after the host restarted, or the connection broke)."""
        with self._lock:
            if not self.has_integration:
                raise HostError(f"{self.adapter.name} offers no integration to reconnect to", code="unsupported")
            self._drop_link()
            try:
                self._connect(3)
            except HostError as exc:
                self._set(LOST, str(exc))
                raise
            return self.status()

    def disconnect(self):
        """Stop talking to the game; it keeps running and can be attached again."""
        with self._lock:
            self._drop_link()
            self._set(STOPPED, "disconnected; the game keeps running")
            return self.status()

    def close(self):
        """Close the game if its integration can ask it to; otherwise only disconnect."""
        with self._lock:
            if not self.has_integration:
                if self.state == RUNNING:
                    self._set(STOPPED, "the host stopped watching; Android does not let it close the game")
                return self.status()
            cap = self.adapter.capabilities(self.platform).get("game.close")
            can_close = bool(cap and cap.supported)
            if can_close and self.link and self.link.alive:
                try:
                    self.link.request_close()
                except LinkError:
                    pass  # the game went away while being asked: that is closed too
            if not can_close:
                return self.disconnect()
            self._drop_link()
            self.platform.stop(self.adapter)
            self._set(STOPPED, "closed")
            return self.status()

    def restart(self):
        """Close (or, without a quit command, disconnect) and launch again."""
        with self._lock:
            self.close()
            return self.launch()

    def _drop_link(self):
        if self.link:
            self.link.close()
        self.link, self.described = None, None

    # --- calls ---

    def request(self, op, *args):
        """One neutral operation (read, write, act, events). If the connection broke, try once to
        reconnect to a game that is still running."""
        if op not in OPERATIONS:
            raise HostError(f"unknown operation '{op}'", code="bad_request")
        with self._lock:
            if self.state not in (CONNECTED, LOST):
                raise HostError(f"{self.adapter.name} is not connected (state: {self.state}); launch it first",
                                code="not_connected")
            for attempt in (1, 2):
                if self.link is None or not self.link.alive:
                    if attempt == 2 or self.platform.is_running(self.adapter) is False:
                        self._drop_link()
                        self._set(LOST, "the game is gone")
                        raise HostError(f"{self.adapter.name} is not running any more", code="link_lost")
                    try:
                        self._connect(2)
                    except HostError:
                        self._set(LOST, "reconnect failed")
                        raise
                try:
                    return getattr(self.link, op)(*args)
                except LinkError as exc:
                    if exc.code in ("link_lost", "timeout"):
                        self._drop_link()
                        self._set(LOST, f"connection lost: {exc}")
                        continue
                    raise HostError(str(exc), code=exc.code)
            raise HostError("the connection to the game is lost", code="link_lost")

    def call(self, method, params=None):
        """GameLink-style call, kept for older code: mapped onto request()."""
        if method not in _LEGACY:
            raise HostError(f"unknown method '{method}'", code="bad_request")
        op, args = _LEGACY[method]
        return self.request(op, *args(params or {}))

    def status(self):
        running = self.platform.is_running(self.adapter)
        if self.state == CONNECTED and self.link is not None and not self.link.alive:
            self._drop_link()
            self._set(LOST, "the connection closed")
        return {"state": self.state, "running": running, "game": self.described, "history": list(reversed(self.history[-20:]))}
