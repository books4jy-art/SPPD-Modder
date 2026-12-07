"""End to end: Canvas and its plugins against the SPPDPS extension's player-data bridge.

The server side is tests/mock-server.ts from server-extension/sppdps: the real admin route and
bridge, mounted the way SPPDPS mounts routes, serving a temporary COPY of the mock records
(server-extension/sppdps/mock). It listens on 127.0.0.1 only. No game server is involved.

Skipped when Node.js or the extension's development packages are missing
(run `npm install` in server-extension/sppdps).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.plugin_manager import ENABLED, PluginManager, PluginRequestError  # noqa: E402

EXT = ROOT / "server-extension" / "sppdps"
TOKEN = "e2e-admin-token-0123456789abcdef"
NODE = shutil.which("node")
READY = NODE is not None and (EXT / "node_modules" / "ts-node").is_dir()


@unittest.skipUnless(READY, "needs Node.js and `npm install` in server-extension/sppdps")
class OperatorBridgeEndToEnd(unittest.TestCase):
    mode = "write"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.mock = self.tmp / "mock"
        shutil.copytree(EXT / "mock", self.mock)
        cfg_file = self.mock / "canvas-bridge.mock.json"
        cfg = json.loads(cfg_file.read_text())
        cfg["mode"] = self.mode
        cfg["players"] = ["test-player-1"]
        cfg_file.write_text(json.dumps(cfg))
        env = {**os.environ, "CANVAS_ADMIN_TOKEN": TOKEN, "CANVAS_BRIDGE_CONFIG": str(cfg_file),
               "CANVAS_TESTERS_FILE": str(self.tmp / "testers.json"), "CANVAS_CHANGE_LOG": str(self.tmp / "changes.log"),
               "TS_NODE_TRANSPILE_ONLY": "true"}
        self.proc = subprocess.Popen([NODE, "-r", "ts-node/register", "tests/mock-server.ts"], cwd=EXT, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = self.proc.stdout.readline().strip()
        if not line.startswith("PORT "):
            self.proc.kill()
            self.fail(f"mock server did not start: {line} {self.proc.stdout.read()}")
        self.port = int(line.split()[1])

        plugins = self.tmp / "plugins"
        for pid in ("test_resources", "energy_lab", "card_lab", "server_inspector"):
            shutil.copytree(ROOT / "plugins" / pid, plugins / pid)
        data = self.tmp / "data"
        self.config = ConfigStore(data / "config.json")
        self.config.set_connection({"type": "http_admin", "base_url": f"http://127.0.0.1:{self.port}",
                                    "token": TOKEN, "player_id": "test-player-1"})
        self.errors = ErrorLog(data / "logs")
        self.m = PluginManager(plugins, data, self.config, self.errors)
        self.m.start()

    def tearDown(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def record(self, player="test-player-1"):
        return json.loads((self.mock / "records" / f"{player}.json").read_text())

    def journal(self):
        f = self.mock / "journal.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def messages(self):
        return " ".join(e["message"] for e in self.errors.entries())


class WriteMode(OperatorBridgeEndToEnd):
    def test_single_value_change_reaches_the_record(self):
        """The first real-client test step, on mock data: one player, one value (coins)."""
        self.assertTrue(self.m.connection_ok)
        self.assertEqual(self.m.server_info.get("data_source"), "bridge")
        self.assertIn("real player records", self.messages())
        self.m.enable("test_resources")
        self.assertEqual(self.m.records["test_resources"].state, ENABLED)
        before = self.record()
        self.m.run_action("test_resources", "set", {"resource": "coins", "amount": 1500, "player_id": ""})
        after = self.record()
        self.assertEqual(after["wallet"]["coins"], 1500)
        before["wallet"]["coins"] = 1500
        self.assertEqual(after, before, "only the one value changed")
        applied = [e for e in self.journal() if e["phase"] == "applied"]
        self.assertEqual(applied[-1]["changes"], [{"path": "wallet.coins", "before": 1200, "after": 1500}])

    def test_read_only_field_and_mapping_limits(self):
        self.m.enable("test_resources")
        with self.assertRaises(PluginRequestError):
            self.m.run_action("test_resources", "set", {"resource": "cash", "amount": 60, "player_id": ""})
        with self.assertRaises(PluginRequestError):
            self.m.run_action("test_resources", "set", {"resource": "coins", "amount": 2_000_000, "player_id": ""})
        self.assertEqual(self.record()["wallet"], {"coins": 1200, "cash": 50, "tickets": 4})

    def test_energy_lab_and_card_lab_on_real_records(self):
        self.m.enable("energy_lab")
        self.assertEqual(self.m.records["energy_lab"].state, ENABLED)
        self.m.run_action("energy_lab", "set", {"current": 5, "max": 12, "regen_seconds": 2, "player_id": ""})
        self.assertEqual(self.record()["energyState"], {"current": 5, "max": 12, "regenSeconds": 2})
        self.m.enable("card_lab")
        self.assertEqual(self.m.records["card_lab"].state, ENABLED)
        self.m.run_action("card_lab", "set_level", {"card_id": "c_kyle", "level": 3, "player_id": ""})
        self.assertEqual(self.record()["collection"][1]["lvl"], 3)
        with self.assertRaises(PluginRequestError):  # not in the record: the bridge does not add cards
            self.m.run_action("card_lab", "give", {"card_id": "c_unowned", "copies": 1, "level": 0, "player_id": ""})

    def test_other_accounts_are_unreachable(self):
        before = self.record("test-player-2")
        with self.assertRaises(Exception):
            self.m.server_call("player.resources.set", {"player_id": "test-player-2", "resource": "coins", "amount": 1})
        self.assertEqual(self.record("test-player-2"), before)


class ReadOnlyMode(OperatorBridgeEndToEnd):
    mode = "read_only"

    def test_plugins_that_change_data_are_switched_off(self):
        self.assertIn("read-only", self.messages())
        self.assertNotIn("player.resources.set", self.m.server_capabilities)
        with self.assertRaises(PluginRequestError) as ctx:
            self.m.enable("test_resources")
        self.assertIn("player.resources.set", str(ctx.exception))
        self.m.enable("server_inspector")
        self.assertEqual(self.m.records["server_inspector"].state, ENABLED)
        self.assertEqual(self.m.server_call("player.resources.get", {"player_id": "test-player-1"}), {"coins": 1200, "cash": 50})
        self.assertEqual(self.journal(), [])


class DryRunMode(OperatorBridgeEndToEnd):
    mode = "dry_run"

    def test_changes_are_described_not_saved(self):
        self.m.enable("test_resources")
        before = self.record()
        with self.assertRaises(PluginRequestError) as ctx:
            self.m.run_action("test_resources", "set", {"resource": "coins", "amount": 1300, "player_id": ""})
        self.assertIn("Dry run", str(ctx.exception))
        self.assertEqual(self.record(), before)
        self.assertEqual([e["phase"] for e in self.journal()], ["dry_run"])


del OperatorBridgeEndToEnd  # only the subclasses run

if __name__ == "__main__":
    unittest.main()
