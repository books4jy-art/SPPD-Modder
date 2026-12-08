"""The game host: adapters, compatibility, permissions, lifecycle and ctx.host.

The hosted game is the SPPD Modder Test Game (canvas/host/testgame_sim.py), run as a separate
process, so launching, crashing, closing and reconnecting cross a real process boundary.
The Android path is checked with a fake of the app's Java bridge.
"""

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.host import adapters  # noqa: E402
from canvas.host.lifecycle import CONNECTED, LOST, STOPPED, HostSession  # noqa: E402
from canvas.host.platforms import AndroidPlatform, DesktopPlatform  # noqa: E402
from canvas.host.runtime import HostAccessError  # noqa: E402
from canvas.host.testgame_sim import Game  # noqa: E402
from canvas.plugin_manager import ENABLED, INCOMPATIBLE, PluginManager, PluginRequestError  # noqa: E402

PLUGINS = ("test_game_lab", "card_lab", "test_resources", "energy_lab", "server_inspector")


class HostTestCase(unittest.TestCase):
    version = "1.0.0"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for pid in PLUGINS:
            shutil.copytree(ROOT / "plugins" / pid, self.tmp / "plugins" / pid)
        self.config = ConfigStore(self.tmp / "data" / "config.json")
        self.errors = ErrorLog(self.tmp / "data" / "logs")
        self.platform = DesktopPlatform(testgame_version=self.version)
        self.m = PluginManager(self.tmp / "plugins", self.tmp / "data", self.config, self.errors, host_platform=self.platform)
        self.m.start()

    def tearDown(self):
        try:
            self.m.host.session(self.m.host.adapters["testgame"]).close()
        except Exception:
            pass
        self.m.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def use_testgame(self):
        self.m.host.select("testgame")
        with self.m._lock:
            self.m._evaluate_all()

    def grant(self, *perms):
        for p in perms:
            self.m.set_host_grant("test_game_lab", p, True)


class Compatibility(HostTestCase):
    def test_existing_plugins_unchanged_and_game_plugin_needs_its_game(self):
        self.assertEqual(self.m.host.adapter.id, "sppd")  # default adapter
        for pid in ("card_lab", "test_resources", "energy_lab", "server_inspector"):
            self.m.enable(pid)
            self.assertEqual(self.m.records[pid].state, ENABLED, pid)
        with self.assertRaises(PluginRequestError):
            self.m.enable("test_game_lab")
        self.assertEqual(self.m.records["test_game_lab"].state, INCOMPATIBLE)
        # It names no game; it needs a readable game, which Phone Destroyer is not.
        self.assertIn("does not offer: game.state.read", " ".join(self.m.records["test_game_lab"].problems))
        self.use_testgame()
        self.m.enable("test_game_lab")
        self.assertEqual(self.m.records["test_game_lab"].state, ENABLED)
        # Existing plugins keep working: they do not use the host.
        self.assertEqual(self.m.records["card_lab"].state, ENABLED)

    def test_sppd_capabilities_are_labelled_and_never_faked(self):
        report = self.m.host.compatibility()
        caps = {c["name"]: c for c in report["capabilities"]}
        self.assertIsNone(report["installed_version"])  # not on a computer
        self.assertFalse(report["version_supported"])
        for name in ("game.state.read", "game.state.write", "game.actions"):
            self.assertFalse(caps[name]["supported"])
            self.assertEqual(caps[name]["evidence"], adapters.NEEDS_AUTH)
            self.assertIn("rights holder", caps[name]["reason"])
        self.assertEqual(caps["game.events"]["evidence"], adapters.UNVERIFIED)
        self.assertFalse(caps["game.close"]["supported"])
        self.assertFalse(caps["player.data"]["supported"])  # sandbox connection: no operator server

    def test_sppd_on_android_offers_only_android_level_capabilities(self):
        android = AndroidPlatform(FakeBridge(installed={"com.ubisoft.dragonfire": "5.4.2"}))
        caps = adapters.SppdAdapter(lambda: {"player.resources.get"}).capabilities(android)
        supported = sorted(n for n, c in caps.items() if c.supported)
        self.assertEqual(supported, ["game.foreground", "game.launch", "game.version", "player.data"])
        self.assertEqual(caps["player.data"].evidence, adapters.NEEDS_AUTH)
        self.assertEqual(adapters.SppdAdapter().version_supported("5.4.2")[0], True)
        self.assertEqual(adapters.SppdAdapter().version_supported("5.5.0")[0], False)


class WrongGameVersion(HostTestCase):
    version = "2.0.0"

    def test_unsupported_version_makes_the_plugin_incompatible(self):
        self.use_testgame()
        with self.assertRaises(PluginRequestError):
            self.m.enable("test_game_lab")
        self.assertEqual(self.m.records["test_game_lab"].state, INCOMPATIBLE)
        self.assertIn("version 2.0.0 is not supported", " ".join(self.m.records["test_game_lab"].problems))


class PermissionsAndLifecycle(HostTestCase):
    def setUp(self):
        super().setUp()
        self.use_testgame()
        self.m.enable("test_game_lab")
        self.assertEqual(self.m.records["test_game_lab"].state, ENABLED)
        self.host = self.m.records["test_game_lab"].instance.ctx.host

    def test_sensitive_permissions_need_a_grant(self):
        self.assertTrue(self.host.can("game.state.read"))
        self.assertFalse(self.host.can("game.lifecycle"))
        with self.assertRaises(PluginRequestError):
            self.m.run_action("test_game_lab", "launch", {})
        self.grant("game.lifecycle")
        self.m.run_action("test_game_lab", "launch", {})
        self.assertEqual(self.host.state("coins"), {"coins": 100})
        with self.assertRaises(HostAccessError) as ctx:
            self.host.set_state("coins", 500)
        self.assertEqual(ctx.exception.code, "forbidden")
        self.grant("game.state.write", "game.actions")
        self.assertEqual(self.host.set_state("coins", 500), {"coins": 500})
        self.assertEqual(self.host.run("play"), {"coins": 510, "energy": 3, "score": 5})
        with self.assertRaises(HostAccessError):  # the game's own limits still apply
            self.host.set_state("coins", -1)
        with self.assertRaises(HostAccessError):  # not writable at all
            self.host.set_state("score", 9999)
        events = [e["type"] for e in self.host.events(0)["events"]]
        self.assertEqual(events, ["state_changed", "played"])
        self.m.set_host_grant("test_game_lab", "game.state.write", False)
        with self.assertRaises(HostAccessError):
            self.host.set_state("coins", 1)
        with self.assertRaises(PluginRequestError):  # reading needs no grant
            self.m.set_host_grant("test_game_lab", "game.state.read", True)

    def test_undeclared_permission_is_refused_even_if_granted(self):
        self.m.records["test_game_lab"].manifest["host_permissions"].remove("game.actions")
        self.config.set_plugin_grant("test_game_lab", "game.actions", True)
        from canvas.host.runtime import HostAccess
        host = HostAccess(self.m.host, "test_game_lab", self.m.records["test_game_lab"].manifest)
        with self.assertRaises(HostAccessError) as ctx:
            host.run("play")
        self.assertIn("did not declare", str(ctx.exception))

    def test_calls_before_launch_say_not_connected(self):
        with self.assertRaises(HostAccessError) as ctx:
            self.host.state()
        self.assertEqual(ctx.exception.code, "not_connected")

    def test_crash_restart_close_and_reattach(self):
        self.grant("game.lifecycle", "game.state.write")
        session = self.m.host.session()
        self.host.launch()
        self.assertEqual(session.state, CONNECTED)
        self.host.set_state("coins", 777)

        self.platform.crash()  # the game process dies
        with self.assertRaises(HostAccessError) as ctx:
            self.host.state()
        self.assertEqual(ctx.exception.code, "link_lost")
        self.assertEqual(session.state, LOST)
        self.host.launch()  # a new game process: fresh state
        self.assertEqual(self.host.state("coins"), {"coins": 100})

        # The host restarts while the game keeps running: a new session attaches to it.
        self.host.set_state("coins", 321)
        fresh = HostSession(self.platform, self.m.host.adapter)
        fresh.attach()
        self.assertEqual(fresh.call("state.get", {"keys": ["coins"]}), {"coins": 321})
        fresh._drop_link()

        self.host.restart()
        self.assertEqual(self.host.state("coins"), {"coins": 100})
        self.host.close()
        self.assertEqual(session.state, STOPPED)
        self.assertFalse(self.platform.is_running(self.m.host.adapter))
        history = [h["event"] for h in session.status()["history"]]
        self.assertTrue(any("link lost" in h or "gone" in h for h in history), history)

    def test_link_token_is_required(self):
        from canvas.host.protocol import LinkError, SocketLink
        self.grant("game.lifecycle")
        self.host.launch()
        bad = SocketLink(self.platform._port, "not-the-token-0123456789")
        with self.assertRaises(LinkError):
            bad.call("state.get")


# --- the Android path, with a fake of io.github.sppdmodder.GameHostBridge ---------------------

class FakeClient:
    """Stands in for the Java GameLinkClient: forwards JSON to an in-process test game."""

    def __init__(self, game):
        self.game = game
        self.connected = True

    def call(self, request, timeout_ms):
        msg = json.loads(request)
        try:
            out = {"id": msg["id"], "ok": True, "result": self.game.handle(msg["method"], msg["params"])}
        except Exception as exc:  # noqa: BLE001
            out = {"id": msg["id"], "ok": False, "error": {"code": "bad_request", "message": str(exc)}}
        return json.dumps(out)

    def isConnected(self):
        return self.connected

    def close(self):
        self.connected = False


class FakeBridge:
    def __init__(self, installed=None):
        self.installed = installed or {}
        self.launched = []
        self.game = Game()

    def packageVersion(self, package):
        return self.installed.get(package)

    def launch(self, package):
        self.launched.append(package)
        return package in self.installed

    def openLink(self, package, timeout_ms):
        return FakeClient(self.game) if package == "io.github.sppdmodder.testgame" and self.launched else None

    def foregroundState(self, package):
        return 1 if package in self.launched else 0


class AndroidPath(unittest.TestCase):
    def test_session_over_the_android_bridge(self):
        bridge = FakeBridge(installed={"io.github.sppdmodder.testgame": "1.0.0"})
        session = HostSession(AndroidPlatform(bridge), adapters.TestGameAdapter())
        session.launch()
        self.assertEqual(bridge.launched, ["io.github.sppdmodder.testgame"])
        self.assertEqual(session.state, CONNECTED)
        self.assertEqual(session.call("state.set", {"key": "energy", "value": 9}), {"energy": 9})

    def test_sppd_launch_on_android_runs_but_offers_no_link(self):
        bridge = FakeBridge(installed={"com.ubisoft.dragonfire": "5.4.2"})
        session = HostSession(AndroidPlatform(bridge), adapters.SppdAdapter())
        status = session.launch()
        self.assertEqual(status["state"], "running")
        self.assertIsNone(status["game"])
        from canvas.host.lifecycle import HostError
        with self.assertRaises(HostError):
            session.call("state.get")
        with self.assertRaises(HostError):
            session.attach()


if __name__ == "__main__":
    unittest.main()
