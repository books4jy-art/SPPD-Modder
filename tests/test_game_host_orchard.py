"""The game host with a second, independently designed integration: Pocket Orchard over
Orchard Wire (canvas/host/orchard_wire.py, orchard_sim.py).

These tests show that plugins depend on the host API, not on GameLink: the same plugin runs
against both games, and what differs is only what each game offers.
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
from canvas.host import adapters, orchard_sim  # noqa: E402
from canvas.host.lifecycle import CONNECTED, LOST, STOPPED, HostError, HostSession  # noqa: E402
from canvas.host.orchard_wire import OrchardWire, SocketLines  # noqa: E402
from canvas.host.platforms import AndroidPlatform, DesktopPlatform  # noqa: E402
from canvas.host.runtime import HostAccess, HostAccessError  # noqa: E402
from canvas.plugin_manager import ENABLED, INCOMPATIBLE, PluginManager, PluginRequestError  # noqa: E402

ALL_HOST_PERMS = ["game.info", "game.state.read", "game.events", "game.state.write", "game.actions", "game.lifecycle"]


def write_plugin(root: Path, pid: str, requires: list, perms: list):
    """A minimal capability-based plugin, as a third party would write it."""
    d = root / pid
    d.mkdir(parents=True)
    (d / "plugin.json").write_text(json.dumps({
        "id": pid, "name": pid, "version": "1.0.0", "author": "tests", "description": "test plugin",
        "api_version": 1, "framework": ">=0.1.0", "entry": "plugin.py",
        "requires_host": requires, "host_permissions": perms, "settings": []}))
    (d / "plugin.py").write_text("from canvas.plugin_api import CanvasPlugin\n\n\nclass Plugin(CanvasPlugin):\n"
                                 "    def panel(self):\n        return []\n")


class OrchardCase(unittest.TestCase):
    orchard_version = "2.1.0"
    orchard_env = {"ORCHARD_DAY": "0"}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for pid in ("test_game_lab", "card_lab", "energy_lab"):
            shutil.copytree(ROOT / "plugins" / pid, self.tmp / "plugins" / pid)
        write_plugin(self.tmp / "plugins", "tuner", ["game.state.write"], ["game.info", "game.state.write"])
        write_plugin(self.tmp / "plugins", "watcher", ["game.events"], ["game.info", "game.events"])
        self.config = ConfigStore(self.tmp / "data" / "config.json")
        self.errors = ErrorLog(self.tmp / "data" / "logs")
        self.platform = DesktopPlatform(orchard_version=self.orchard_version, env={"orchard": dict(self.orchard_env)})
        self.m = PluginManager(self.tmp / "plugins", self.tmp / "data", self.config, self.errors, host_platform=self.platform)
        self.m.start()

    def tearDown(self):
        self.m.shutdown()
        self.platform.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def use(self, adapter_id):
        self.m.host.select(adapter_id)
        with self.m._lock:
            self.m._evaluate_all()

    def lab(self, *grants):
        self.m.enable("test_game_lab")
        for g in grants:
            self.m.set_host_grant("test_game_lab", g, True)
        return self.m.records["test_game_lab"].instance.ctx.host

    def state(self, pid):
        return self.m.records[pid].state


class SamePluginBothGames(OrchardCase):
    def test_capabilities_differ_between_the_two_games(self):
        tg = {c["name"]: c for c in self.m.host.compatibility(self.m.host.adapters["testgame"])["capabilities"]}
        oc = {c["name"]: c for c in self.m.host.compatibility(self.m.host.adapters["orchard"])["capabilities"]}
        for name in ("game.state.read", "game.actions", "game.events"):
            self.assertTrue(tg[name]["supported"] and oc[name]["supported"], name)
        self.assertEqual(oc["game.state.read"]["via"], "orchard-wire")
        self.assertEqual(tg["game.state.read"]["via"], "gamelink")
        for name in ("game.state.write", "game.close"):
            self.assertTrue(tg[name]["supported"], name)
            self.assertFalse(oc[name]["supported"], name)
            self.assertTrue(oc[name]["reason"])

    def test_partial_compatibility_follows_required_capabilities(self):
        self.use("testgame")
        for pid in ("test_game_lab", "tuner", "watcher", "card_lab"):
            self.m.enable(pid)
            self.assertEqual(self.state(pid), ENABLED, pid)
        self.use("orchard")
        self.assertEqual(self.state("test_game_lab"), ENABLED)   # needs only game.state.read
        self.assertEqual(self.state("watcher"), ENABLED)         # game.events: both games have it
        self.assertEqual(self.state("card_lab"), ENABLED)        # does not use the host at all
        self.assertEqual(self.state("tuner"), INCOMPATIBLE)      # game.state.write: Orchard has none
        self.assertIn("does not offer: game.state.write", " ".join(self.m.records["tuner"].problems))
        self.use("sppd")
        for pid in ("test_game_lab", "watcher", "tuner"):
            self.assertEqual(self.state(pid), INCOMPATIBLE, pid)
        self.assertEqual(self.state("card_lab"), ENABLED)

    def test_the_same_plugin_drives_both_games(self):
        for adapter_id, expected_action, can_set in (("testgame", "play", True), ("orchard", "water", False)):
            self.use(adapter_id)
            host = self.lab(*ALL_HOST_PERMS[3:])
            self.m.run_action("test_game_lab", "launch", {})
            ids = {a["id"]: a for a in self.m.actions("test_game_lab")}
            self.assertEqual("set" in ids, can_set, adapter_id)
            self.assertIn(expected_action, ids["run"]["params"][0]["choices"])
            self.m.run_action("test_game_lab", "run", {"name": expected_action})
            panel = self.m.panel("test_game_lab")
            self.assertIn("Game state (through the host API)", json.dumps(panel))
            self.assertTrue(host.events(0)["events"], adapter_id)
            self.m.run_action("test_game_lab", "disconnect", {})
            self.m.disable("test_game_lab")


class OrchardThroughHostApi(OrchardCase):
    def setUp(self):
        super().setUp()
        self.use("orchard")
        self.host = self.lab()

    def test_version_and_capability_discovery(self):
        self.m.set_host_grant("test_game_lab", "game.lifecycle", True)
        info = self.host.info()
        self.assertEqual((info["installed_version"], info["session"], info["integration"]), ("2.1.0", "stopped", "orchard-wire"))
        self.host.launch()
        game = self.host.info()["game"]
        self.assertEqual(game["protocol"], "orchard-wire/2")
        self.assertEqual(game["game_version"], "2.1.0")
        self.assertEqual(game["actions"], ["harvest", "plant", "rest", "water"])
        self.assertEqual(game["writable"], {})
        self.assertFalse(game["can_close"])
        caps = self.host.capabilities()
        self.assertTrue(caps["game.events"]["available"])
        self.assertIn("declared in READY", caps["game.events"]["reason"])

    def test_reads_actions_and_pushed_events(self):
        self.m.set_host_grant("test_game_lab", "game.lifecycle", True)
        self.m.set_host_grant("test_game_lab", "game.actions", True)
        self.host.launch()
        self.assertEqual(self.host.state("water", "fruit"), {"water": 50, "fruit": 0})
        self.assertEqual(self.host.run("water"), {"water": 80})
        self.host.run("rest")
        self.assertEqual(self.host.run("harvest"), {"basket": 3, "fruit": 0})
        with self.assertRaises(HostAccessError) as ctx:  # the game's own rule, reported with its code
            self.host.run("plant")
        self.assertEqual(ctx.exception.code, "not_enough")
        with self.assertRaises(HostAccessError) as ctx:
            self.host.state("gold")
        self.assertEqual(ctx.exception.code, "no_field")
        deadline = time.time() + 2
        while len(self.host.events(0)["events"]) < 3 and time.time() < deadline:
            time.sleep(0.02)  # events are pushed, so they may arrive just after the answers
        self.assertEqual([e["type"] for e in self.host.events(0)["events"]], ["watered", "grew", "harvested"])
        last = self.host.events(0)["next"]
        self.assertEqual(self.host.events(last)["events"], [])

    def test_missing_permissions(self):
        with self.assertRaises(HostAccessError) as ctx:
            self.host.launch()
        self.assertEqual(ctx.exception.code, "forbidden")
        self.m.set_host_grant("test_game_lab", "game.lifecycle", True)
        self.host.launch()
        with self.assertRaises(HostAccessError) as ctx:
            self.host.run("water")
        self.assertEqual(ctx.exception.code, "forbidden")
        watcher = self.m.records["watcher"]
        self.m.enable("watcher")
        with self.assertRaises(HostAccessError) as ctx:  # declared nothing but events
            watcher.instance.ctx.host.state()
        self.assertIn("did not declare", str(ctx.exception))
        self.assertIsInstance(watcher.instance.ctx.host.events(0), dict)

    def test_unavailable_capabilities(self):
        for g in ("game.lifecycle", "game.state.write", "game.actions"):
            self.m.set_host_grant("test_game_lab", g, True)
        with self.assertRaises(HostAccessError) as ctx:  # supported, but not connected yet
            self.host.run("water")
        self.assertEqual(ctx.exception.code, "not_connected")
        self.host.launch()
        with self.assertRaises(HostAccessError) as ctx:  # granted, but Orchard Wire cannot set values
            self.host.set_state("water", 100)
        self.assertEqual(ctx.exception.code, "unsupported")
        self.host.run("water")
        status = self.host.close()  # no quit command: the host only disconnects
        self.assertEqual(status["state"], STOPPED)
        self.assertTrue(self.platform.is_running(self.m.host.adapter))
        self.host.attach()  # ...and the game kept its state
        self.assertEqual(self.host.state("water"), {"water": 80})


class OrchardFailuresAndRecovery(OrchardCase):
    def setUp(self):
        super().setUp()
        self.use("orchard")
        self.adapter = self.m.host.adapter
        self.session = self.m.host.session()

    def test_crash_is_detected_and_a_relaunch_recovers(self):
        self.session.launch()
        self.session.request("act", "water")
        self.platform.crash("orchard")
        with self.assertRaises(HostError) as ctx:
            self.session.request("read", ["water"])
        self.assertEqual(ctx.exception.code, "link_lost")
        self.assertEqual(self.session.state, LOST)
        self.session.launch()
        self.assertEqual(self.session.state, CONNECTED)
        self.assertEqual(self.session.request("read", ["water"]), {"water": 50})  # a new game process

    def test_dropped_connection_reconnects_by_itself(self):
        self.session.launch()
        self.session.request("act", "water")
        self.session.link._t.close()  # the connection breaks; the game keeps running
        deadline = time.time() + 2
        while self.session.link.alive and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.session.request("read", ["water"]), {"water": 80})
        self.assertEqual(self.session.state, CONNECTED)
        self.assertTrue(any("connected to Pocket Orchard" in h["event"] for h in self.session.status()["history"][:2]))

    def test_a_restarted_host_attaches_to_the_running_game(self):
        self.session.launch()
        self.session.request("act", "water")
        self.session.disconnect()
        fresh = HostSession(self.platform, self.adapter)  # same host key, new session
        fresh.attach()
        self.assertEqual(fresh.request("read", ["water"]), {"water": 80})
        fresh.disconnect()

    def test_a_host_without_the_key_is_refused(self):
        self.session.launch()
        stranger = adapters.OrchardAdapter(OrchardWire(key="not-the-key-the-game-was-given"))
        with self.assertRaises(HostError) as ctx:
            HostSession(self.platform, stranger).attach()
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_attach_with_no_game_running(self):
        with self.assertRaises(HostError) as ctx:
            HostSession(self.platform, self.adapter, retry_delay=0.01).attach()
        self.assertEqual(ctx.exception.code, "link_failed")


class OrchardWrongProtocol(OrchardCase):
    orchard_env = {"ORCHARD_DAY": "0", "ORCHARD_WIRE": "3"}

    def test_a_newer_wire_version_is_refused_not_guessed(self):
        self.use("orchard")
        with self.assertRaises(HostError) as ctx:
            self.m.host.session().launch()
        self.assertEqual(ctx.exception.code, "incompatible")
        self.assertIn("orchard-wire/3", str(ctx.exception))
        self.assertEqual(self.m.host.session().state, LOST)


class OrchardStalls(OrchardCase):
    orchard_env = {"ORCHARD_DAY": "0", "ORCHARD_STALL": "1"}

    def test_a_game_that_stops_answering_times_out(self):
        self.use("orchard")
        session = self.m.host.session()
        session.launch()  # the login works
        for link in [session.link]:
            link._timeout = 0.3
        with self.assertRaises(HostError) as ctx:
            session.request("read", ["water"])
        self.assertIn(ctx.exception.code, ("timeout", "link_lost"))
        self.assertEqual(session.state, LOST)


class OrchardLaunchFails(OrchardCase):
    orchard_env = {"ORCHARD_KEY": "short"}  # the game refuses to start

    def test_launch_failure_is_reported(self):
        self.use("orchard")
        with self.assertRaises(HostError) as ctx:
            self.m.host.session().launch()
        self.assertEqual(ctx.exception.code, "launch_failed")
        self.assertEqual(self.m.host.session().state, STOPPED)


class OrchardWrongVersion(OrchardCase):
    orchard_version = "3.0.0"

    def test_unsupported_version_makes_host_plugins_incompatible(self):
        self.use("orchard")
        with self.assertRaises(PluginRequestError):
            self.m.enable("test_game_lab")
        self.assertIn("version 3.0.0 is not supported", " ".join(self.m.records["test_game_lab"].problems))
        self.m.enable("card_lab")  # plugins that do not use the host are not affected
        self.assertEqual(self.state("card_lab"), ENABLED)


# --- Android path, with a fake of the app's Java bridge --------------------------------------------

class FakeWireClient:
    """Stands in for io.github.sppdmodder.WireClient, over a real in-process Orchard server."""

    def __init__(self, port):
        self._lines = SocketLines(port)

    def send(self, line):
        self._lines.send(line)
        return True

    def read(self, timeout_ms):
        return self._lines.recv(timeout_ms / 1000)

    def close(self):
        self._lines.close()


class FakeBridge:
    def __init__(self):
        self.extras = None
        self.server = None

    def packageVersion(self, package):
        return "2.1.0" if package == "io.github.sppdmodder.orchard" else None

    def launch(self, package):
        raise AssertionError("Orchard needs its key: launchWithExtras must be used")

    def launchWithExtras(self, package, extras_json):
        self.extras = json.loads(extras_json)
        self.server, _ = orchard_sim.serve(self.extras["ORCHARD_KEY"])
        return True

    def openWire(self, socket_name, package, timeout_ms):
        assert socket_name == "io.github.sppdmodder.orchard.wire"
        return FakeWireClient(self.server.server_address[1]) if self.server else None

    def foregroundState(self, package):
        return 1 if self.server else 0


class OrchardOnAndroid(unittest.TestCase):
    def test_session_over_the_android_bridge(self):
        bridge = FakeBridge()
        adapter = adapters.OrchardAdapter()
        session = HostSession(AndroidPlatform(bridge), adapter)
        session.launch()
        self.assertEqual(bridge.extras, {"ORCHARD_KEY": adapter.integration.key})
        self.assertEqual(session.request("act", "water"), {"water": 80})
        caps = adapter.capabilities(AndroidPlatform(bridge), session.described)
        self.assertTrue(caps["game.foreground"].supported)
        self.assertFalse(caps["game.close"].supported)
        session.disconnect()
        bridge.server.shutdown()
        bridge.server.server_close()


if __name__ == "__main__":
    unittest.main()
