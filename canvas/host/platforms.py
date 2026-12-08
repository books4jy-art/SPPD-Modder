"""Where the host runs: Android (the SPPD Modder app) or a computer (development and tests).

A platform starts games and opens the transports their integrations use. It can only start or
reach a game the way the operating system allows one app to start another: on Android, a launch
intent, a bound service the game exports (GameLink) or a local socket the game listens on
(Orchard Wire). It cannot look inside another app's process.
"""

import json
import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path

from .protocol import Link, LinkError, SocketLink

ROOT = Path(__file__).resolve().parent.parent.parent


class Platform:
    kind = "none"

    def package_version(self, package: str):
        return None

    def launch(self, adapter):
        raise LinkError(f"{adapter.name} cannot be started here", code="unsupported")

    def open_link(self, adapter) -> Link:
        """GameLink transport."""
        raise LinkError(f"{adapter.name} has no GameLink on this platform", code="unsupported")

    def open_lines(self, adapter):
        """Line transport (Orchard Wire)."""
        raise LinkError(f"{adapter.name} has no line connection on this platform", code="unsupported")

    def is_running(self, adapter):
        return None  # unknown

    def foreground(self, adapter):
        return None

    def stop(self, adapter, wait: float = 3.0):
        pass


class _DesktopGame:
    def __init__(self, module, version):
        self.module, self.version = module, version
        self.proc = self.port = self.token = None
        self.env = {}


class DesktopPlatform(Platform):
    """A computer. It runs our desktop test games (testgame_sim.py, orchard_sim.py) as separate
    processes, which gives the host a real process boundary to manage. Phone Destroyer does not
    run here.

    `env` adds environment variables per game id (tests use it to make a game misbehave)."""

    kind = "desktop"
    GAMES = {"io.github.sppdmodder.testgame": ("testgame", "canvas.host.testgame_sim"),
             "io.github.sppdmodder.orchard": ("orchard", "canvas.host.orchard_sim")}

    def __init__(self, testgame_version: str = None, orchard_version: str = None, env: dict = None):
        self._lock = threading.Lock()
        self.testgame_version = testgame_version or "1.0.0"
        self._games = {"testgame": _DesktopGame("canvas.host.testgame_sim", self.testgame_version),
                       "orchard": _DesktopGame("canvas.host.orchard_sim", orchard_version or "2.1.0")}
        for gid, extra in (env or {}).items():
            self._games[gid].env.update(extra)

    def _game(self, adapter):
        return self._games.get(adapter.id)

    # older attribute, used by tests of the first test game
    @property
    def _port(self):
        return self._games["testgame"].port

    def package_version(self, package):
        entry = self.GAMES.get(package)
        return self._games[entry[0]].version if entry else None

    def launch(self, adapter):
        g = self._game(adapter)
        if g is None:
            return super().launch(adapter)
        with self._lock:
            if g.proc and g.proc.poll() is None:
                return
            if g.proc and g.proc.stdout and not g.proc.stdout.closed:
                g.proc.stdout.close()  # the previous, finished run
            g.token = secrets.token_urlsafe(24)
            extras = adapter.integration.launch_extras() if adapter.integration else {}
            env = {**os.environ, "GAMELINK_TOKEN": g.token, "TESTGAME_VERSION": g.version,
                   "ORCHARD_VERSION": g.version, "PYTHONPATH": str(ROOT), **extras, **g.env}
            g.proc = subprocess.Popen([sys.executable, "-m", g.module], cwd=ROOT, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            line = g.proc.stdout.readline().strip()
            if not line.startswith("PORT "):
                g.proc.kill()
                g.proc.wait()
                g.proc.stdout.close()
                raise LinkError(f"{adapter.name} did not start ({line or 'no output'})", code="launch_failed")
            g.port = int(line.split()[1])

    def open_link(self, adapter):
        g = self._game(adapter)
        if adapter.id != "testgame":
            return super().open_link(adapter)
        if not self.is_running(adapter):
            raise LinkError("the test game is not running")
        return SocketLink(g.port, g.token)

    def open_lines(self, adapter):
        from .orchard_wire import SocketLines
        if adapter.id != "orchard":
            return super().open_lines(adapter)
        if not self.is_running(adapter):
            raise LinkError(f"{adapter.name} is not running")
        return SocketLines(self._game(adapter).port)

    def is_running(self, adapter):
        g = self._game(adapter)
        if g is None:
            return None
        return bool(g.proc and g.proc.poll() is None)

    def stop(self, adapter, wait: float = 3.0):
        g = self._game(adapter)
        if g and g.proc:
            try:
                g.proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                g.proc.kill()
                g.proc.wait()
            if g.proc.stdout:
                g.proc.stdout.close()

    def crash(self, game_id: str = "testgame"):
        """Tests: kill a game process, as Android might."""
        g = self._games[game_id]
        if g.proc and g.proc.poll() is None:
            g.proc.kill()
            g.proc.wait()
        if g.proc and g.proc.stdout and not g.proc.stdout.closed:
            g.proc.stdout.close()

    def shutdown(self):
        """Stop every game this platform started (the computer's equivalent of the user closing them)."""
        for gid in self._games:
            self.crash(gid)


class AndroidLink(Link):
    """GameLink over Android Binder, through the app's Java GameLinkClient."""

    def __init__(self, client, timeout_ms: int = 3000):
        self._client = client
        self._timeout = int(timeout_ms)
        self._next = 0
        self._lock = threading.Lock()

    def call(self, method, params=None):
        from .protocol import decode_response
        with self._lock:
            self._next += 1
            request = json.dumps({"id": self._next, "method": method, "params": params or {}})
            try:
                raw = self._client.call(request, self._timeout)
            except Exception as exc:  # Java exceptions arrive as Python exceptions (Chaquopy)
                raise LinkError(f"the game link failed: {exc}")
            if raw is None:
                raise LinkError("the game did not answer in time", code="timeout")
            return decode_response(str(raw), self._next)

    def close(self):
        try:
            self._client.close()
        except Exception:
            pass

    @property
    def alive(self):
        try:
            return bool(self._client.isConnected())
        except Exception:
            return False


class AndroidPlatform(Platform):
    """The SPPD Modder app. `bridge` is the Java io.github.sppdmodder.GameHostBridge."""

    kind = "android"

    def __init__(self, bridge):
        self._bridge = bridge

    def package_version(self, package):
        v = self._bridge.packageVersion(package)
        return str(v) if v is not None else None

    def launch(self, adapter):
        extras = adapter.integration.launch_extras() if adapter.integration else {}
        if extras:  # handed to the game in its launch intent, which only the game receives
            ok = self._bridge.launchWithExtras(adapter.package, json.dumps(extras))
        else:
            ok = self._bridge.launch(adapter.package)
        if not ok:
            raise LinkError(f"Android could not start {adapter.name} (is it installed?)", code="launch_failed")

    def open_lines(self, adapter):
        from .orchard_wire import ANDROID_SOCKET, AndroidLines
        if adapter.id != "orchard":
            return super().open_lines(adapter)
        client = self._bridge.openWire(ANDROID_SOCKET, adapter.package, 3000)
        if client is None:
            raise LinkError(f"{adapter.name} is not listening (not running, or not started by SPPD Modder)")
        return AndroidLines(client)

    def open_link(self, adapter):
        if not adapter.uses_gamelink:
            return super().open_link(adapter)
        client = self._bridge.openLink(adapter.package, 4000)
        if client is None:
            raise LinkError(f"{adapter.name} did not accept the link (not running, not installed, "
                            "or signed with a different key)")
        return AndroidLink(client)

    def is_running(self, adapter):
        return self.foreground(adapter)

    def foreground(self, adapter):
        state = int(self._bridge.foregroundState(adapter.package))
        return None if state < 0 else state == 1
