"""Lifecycle manager: launch, close, restart and reconnect, for one game at a time.

States:
  stopped       no game session
  launching     asked the platform to start the game, waiting for its GameLink
  connected     the link answered link.hello
  running       the game was started but offers no link (e.g. Phone Destroyer)
  lost          the link broke (game closed or crashed); the host keeps working
"""

import threading
import time

from .protocol import LinkError, PROTOCOL_VERSION

STOPPED, LAUNCHING, CONNECTED, RUNNING, LOST = "stopped", "launching", "connected", "running", "lost"


class HostError(Exception):
    def __init__(self, message, code="host_error"):
        super().__init__(message)
        self.code = code


class HostSession:
    def __init__(self, platform, adapter, connect_attempts: int = 20, retry_delay: float = 0.15):
        self.platform = platform
        self.adapter = adapter
        self.state = STOPPED
        self.link = None
        self.hello = None
        self.history = []
        self._lock = threading.RLock()
        self._attempts = connect_attempts
        self._delay = retry_delay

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
                link = self.platform.open_link(self.adapter)
                hello = link.call("link.hello")
                if not isinstance(hello, dict) or hello.get("protocol") != PROTOCOL_VERSION:
                    link.close()
                    raise HostError(f"the game speaks GameLink {hello.get('protocol') if isinstance(hello, dict) else '?'}, "
                                    f"the host needs version {PROTOCOL_VERSION}", code="incompatible")
                if hello.get("game_id") != self.adapter.id:
                    link.close()
                    raise HostError(f"the game says it is '{hello.get('game_id')}', expected '{self.adapter.id}'",
                                    code="incompatible")
                self.link, self.hello = link, hello
                self._set(CONNECTED, f"linked to {hello.get('game_name')} {hello.get('game_version')}")
                return
            except LinkError as exc:
                last = exc
                if exc.code == "unsupported":
                    break
                time.sleep(self._delay * min(i + 1, 5))
        raise HostError(f"no link to {self.adapter.name}: {last}", code="link_failed")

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
            if not self.adapter.uses_gamelink:
                self._set(RUNNING, "started; this game offers no link, so the host can only watch it from outside")
                return self.status()
            try:
                self._connect(self._attempts)
            except HostError as exc:
                self._set(LOST, str(exc))
                raise
            return self.status()

    def attach(self):
        """Reconnect to a game that is already running (after the host restarted, or the link broke)."""
        with self._lock:
            if not self.adapter.uses_gamelink:
                raise HostError(f"{self.adapter.name} offers no link to reconnect to", code="unsupported")
            self._drop_link()
            self._connect(3)
            return self.status()

    def close(self):
        with self._lock:
            if self.link and self.link.alive:
                try:
                    self.link.call("game.close")
                except LinkError:
                    pass
            elif self.adapter.uses_gamelink is False and self.state == RUNNING:
                self._set(STOPPED, "the host stopped watching; Android does not let it close the game")
                return self.status()
            self._drop_link()
            self.platform.stop(self.adapter)
            self._set(STOPPED, "closed")
            return self.status()

    def restart(self):
        with self._lock:
            self.close()
            return self.launch()

    def _drop_link(self):
        if self.link:
            self.link.close()
        self.link, self.hello = None, None

    # --- calls ---

    def call(self, method, params=None):
        """One GameLink request. If the link broke, try once to reconnect to a still-running game."""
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
                    return self.link.call(method, params)
                except LinkError as exc:
                    if exc.code in ("link_lost", "timeout"):
                        self._drop_link()
                        self._set(LOST, f"link lost: {exc}")
                        continue
                    raise HostError(str(exc), code=exc.code)
            raise HostError("the game link is lost", code="link_lost")

    def status(self):
        running = self.platform.is_running(self.adapter)
        if self.state == CONNECTED and self.link is not None and not self.link.alive:
            self._drop_link()
            self._set(LOST, "the link closed")
        return {"state": self.state, "running": running, "game": self.hello, "history": list(reversed(self.history[-20:]))}
