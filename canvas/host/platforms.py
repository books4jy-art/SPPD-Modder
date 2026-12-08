"""Where the host runs: Android (the SPPD Modder app) or a computer (development and tests).

A platform starts games and opens GameLink connections. It can only start or reach a game the
way the operating system allows one app to start another: on Android, a launch intent and a
bound service that the game itself exports (protected by a signature permission). It cannot
look inside another app's process.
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
        raise LinkError(f"{adapter.name} has no GameLink on this platform", code="unsupported")

    def is_running(self, adapter):
        return None  # unknown

    def foreground(self, adapter):
        return None

    def stop(self, adapter, wait: float = 3.0):
        pass


class DesktopPlatform(Platform):
    """A computer. It can run the desktop test game (canvas/host/testgame_sim.py) as a separate
    process, which gives the host a real process boundary to manage. Phone Destroyer does not
    run here."""

    kind = "desktop"

    def __init__(self, testgame_version: str = None):
        self._proc = None
        self._port = None
        self._token = None
        self._lock = threading.Lock()
        self.testgame_version = testgame_version or "1.0.0"

    def package_version(self, package):
        return self.testgame_version if package == "io.github.sppdmodder.testgame" else None

    def launch(self, adapter):
        if adapter.id != "testgame":
            return super().launch(adapter)
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            self._token = secrets.token_urlsafe(24)
            env = {**os.environ, "GAMELINK_TOKEN": self._token, "TESTGAME_VERSION": self.testgame_version,
                   "PYTHONPATH": str(ROOT)}
            self._proc = subprocess.Popen([sys.executable, "-m", "canvas.host.testgame_sim"], cwd=ROOT, env=env,
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            line = self._proc.stdout.readline().strip()
            if not line.startswith("PORT "):
                self._proc.kill()
                raise LinkError(f"the test game did not start ({line or 'no output'})", code="launch_failed")
            self._port = int(line.split()[1])

    def open_link(self, adapter):
        if adapter.id != "testgame":
            return super().open_link(adapter)
        if not self.is_running(adapter):
            raise LinkError("the test game is not running")
        return SocketLink(self._port, self._token)

    def is_running(self, adapter):
        if adapter.id != "testgame":
            return None
        return bool(self._proc and self._proc.poll() is None)

    def stop(self, adapter, wait: float = 3.0):
        if adapter.id == "testgame" and self._proc:
            try:
                self._proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
            if self._proc.stdout:
                self._proc.stdout.close()

    def crash(self):
        """Tests: kill the game process, as Android might."""
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait()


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
        if not self._bridge.launch(adapter.package):
            raise LinkError(f"Android could not start {adapter.name} (is it installed?)", code="launch_failed")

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
