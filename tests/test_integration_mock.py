"""End to end: the integration simulator (server-extension/sppdps/mock-env) driven through Canvas.

The server is mock-env/server.ts: the extension's real admin route and bridge in front of an
in-memory database of FICTIONAL accounts, plus the mock control API. It listens on 127.0.0.1
only and has no game endpoints. Canvas is driven through its web layer (the same calls the
Diagnostics page makes) and its plugins.

The three client behaviours are test models, not confirmed Phone Destroyer behaviour.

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
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas import integration  # noqa: E402
from canvas.config import ConfigStore  # noqa: E402
from canvas.connectors import ConnectorError  # noqa: E402
from canvas.connectors.http_admin import HttpAdminConnector  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.plugin_manager import ENABLED, INCOMPATIBLE, PluginManager, PluginRequestError  # noqa: E402
from canvas.web import CanvasWebServer  # noqa: E402

EXT = ROOT / "server-extension" / "sppdps"
NODE = shutil.which("node")
READY = NODE is not None and (EXT / "node_modules" / "ts-node").is_dir()
PLUGINS = ("test_resources", "energy_lab", "card_lab", "server_inspector")


@unittest.skipUnless(READY, "needs Node.js and `npm install` in server-extension/sppdps")
class MockEnvironment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        env = {**os.environ, "MOCK_DATA_DIR": str(cls.tmp / "mock-data"), "TS_NODE_TRANSPILE_ONLY": "true"}
        cls.proc = subprocess.Popen([NODE, "-r", "ts-node/register", "mock-env/server.ts"], cwd=EXT, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = {}
        while "TOKEN" not in lines:
            line = cls.proc.stdout.readline()
            if not line:
                cls.proc.kill()
                raise RuntimeError("mock server did not start: " + json.dumps(lines))
            key, _, value = line.strip().partition(" ")
            lines[key] = value
        cls.port = int(lines["PORT"])
        cls.token = lines["TOKEN"]
        cls.url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.proc.stdout.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=self.tmp))
        plugins = self.dir / "plugins"
        for pid in PLUGINS:
            shutil.copytree(ROOT / "plugins" / pid, plugins / pid)
        data = self.dir / "data"
        self.config = ConfigStore(data / "config.json")
        self.config.set_connection({"type": "http_admin", "base_url": self.url, "token": self.token,
                                    "player_id": "mock-alice"})
        self.errors = ErrorLog(data / "logs")
        self.m = PluginManager(plugins, data, self.config, self.errors)
        self.m.start()
        self.web = CanvasWebServer(self.m, self.errors, "127.0.0.1", 0)
        self.post("mock/reset")
        self.m.reconnect()
        for pid in PLUGINS:
            self.m.enable(pid)

    def tearDown(self):
        self.web.httpd.server_close()

    # helpers

    def post(self, what, body=None):
        status, payload = self.web.handle_post("/api/integration/" + what, body or {})
        self.assertEqual(status, 200, payload)
        return payload

    def diag(self):
        return self.web.handle_get("/api/integration")[1]

    def state(self):
        return self.web.handle_get("/api/integration/mock/state")[1]["mock"]

    def account(self, pid):
        return next(a for a in self.state()["accounts"] if a["player_id"] == pid)

    def action(self, plugin, action_id, **params):
        status, payload = self.web.handle_post(f"/api/plugins/{plugin}/actions/{action_id}", {"params": params})
        self.assertEqual(status, 200, payload)
        return payload

    def client(self, pid, action, **extra):
        return self.post("mock/client", {"player_id": pid, "action": action, **extra})

    def visibility(self, journal_id):
        entry = next(j for j in self.state()["journal"] if j["id"] == journal_id and j["phase"] == "applied")
        return entry["client"][0]["state"]

    # identification and safety

    def test_mock_is_labelled_everywhere(self):
        d = self.diag()
        self.assertTrue(d["mock"])
        self.assertEqual(d["where_changes_go"]["kind"], "mock")
        self.assertIn("not a game server", d["server"]["name"])
        self.assertEqual(d["server"]["environment"], "mock")
        self.assertIn("MOCK", self.state()["notice"])
        self.assertTrue(all(a["storage"]["_mock"] is True for a in self.state()["accounts"]))
        self.assertTrue(all(a["player_id"].startswith("mock-") for a in self.state()["accounts"]))
        messages = " ".join(e["message"] for e in self.errors.entries())
        self.assertIn("MOCK environment", messages)
        self.assertNotIn("real player records", messages)

    def test_mock_has_no_game_endpoints_and_controls_need_the_mock_token(self):
        for path in ("/", "/game/login", "/api/player"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(self.url + path, timeout=5)
            self.assertEqual(ctx.exception.code, 404)
        conn = HttpAdminConnector(self.url, "")
        with self.assertRaises(ConnectorError):
            conn.mock_request("GET", "/mock/v1/state", token="mock_wrong-token-000000000000")
        with self.assertRaises(ConnectorError):
            conn.mock_request("GET", "/admin/v1/capabilities", token=self.token)
        with self.assertRaises(ConnectorError):
            HttpAdminConnector("http://192.0.2.10:8780", "").mock_request("GET", "/mock/v1/state", token=self.token)

    def test_mock_controls_refused_for_other_servers(self):
        self.config.set_connection({"type": "sandbox"})
        self.m.reconnect()
        with self.assertRaises(PluginRequestError):
            self.m.mock_call("GET", "/mock/v1/state")

    # change status through the four plugins

    def test_plugin_changes_are_confirmed_by_read_back(self):
        out = self.action("test_resources", "set", resource="coins", amount=1500, player_id="")
        [change] = out["changes"]
        self.assertEqual(change["status"], integration.CONFIRMED)
        self.assertEqual(change["observed"], 1500)
        self.assertTrue(change["journal"])
        self.assertEqual(self.account("mock-alice")["storage"]["wallet"]["coins"], 1500)
        self.assertEqual(self.visibility(change["journal"][0]), "next_login")

        out = self.action("card_lab", "set_level", card_id="mock_card_01", level=4, player_id="")
        self.assertEqual(out["changes"][0]["status"], integration.CONFIRMED)
        out = self.action("card_lab", "save_deck", deck_id="main", name="MOCK tuned", card_ids="mock_card_05, mock_card_01",
                          player_id="")
        self.assertEqual(out["changes"][0]["status"], integration.CONFIRMED)
        out = self.action("energy_lab", "set", current=5, max=12, regen_seconds=-1, player_id="")
        self.assertEqual(out["changes"][0]["status"], integration.CONFIRMED)
        storage = self.account("mock-alice")["storage"]
        self.assertEqual(storage["energyState"], {"current": 5, "max": 12, "regenSeconds": 3})
        self.assertEqual(storage["decks"]["main"], {"title": "MOCK tuned", "cards": ["mock_card_05", "mock_card_01"]})
        self.assertEqual(storage["collection"][0], {"cardId": "mock_card_01", "lvl": 4, "count": 5})
        # Server Inspector only reads: nothing tracked.
        before = len(self.diag()["changes"])
        self.action("server_inspector", "view_player", what="Resources", player_id="")
        self.assertEqual(len(self.diag()["changes"]), before)

    def test_refused_changes_are_failed_and_change_nothing(self):
        before = self.account("mock-alice")["storage"]
        with self.assertRaises(PluginRequestError):  # adding a card the record lacks is off
            self.m.run_action("card_lab", "give", {"card_id": "mock_card_03", "copies": 1, "level": 1, "player_id": ""})
        with self.assertRaises(PluginRequestError):  # level above the card's max
            self.m.run_action("card_lab", "set_level", {"card_id": "mock_card_05", "level": 6, "player_id": ""})
        with self.assertRaises(PluginRequestError):  # not in the bridge's players list
            self.m.run_action("test_resources", "set", {"resource": "coins", "amount": 5, "player_id": "mock-dave"})
        self.assertEqual(self.account("mock-alice")["storage"], before)
        statuses = [c["status"] for c in self.diag()["changes"]]
        self.assertTrue(statuses and set(statuses) <= {integration.FAILED}, statuses)

    def test_dry_run_is_simulated_and_read_only_removes_capabilities(self):
        self.post("mock/bridge", {"mode": "dry_run"})
        with self.assertRaises(PluginRequestError):
            self.m.run_action("test_resources", "set", {"resource": "coins", "amount": 7, "player_id": ""})
        change = self.diag()["changes"][0]
        self.assertEqual(change["status"], integration.SIMULATED)
        self.assertIn("Dry run", change["detail"])
        self.assertTrue(change["journal"])
        self.assertEqual(self.account("mock-alice")["storage"]["wallet"]["coins"], 1200)

        self.post("mock/bridge", {"mode": "read_only"})
        d = self.diag()
        self.assertEqual(d["bridge"]["bridge_mode"], "read_only")
        self.assertEqual(self.m.records["test_resources"].state, INCOMPATIBLE)
        missing = {o["op"]: o for o in d["unavailable"]}
        self.assertIn("player.resources.set", missing)
        self.assertIn({"plugin": "test_resources", "need": "required"}, missing["player.resources.set"]["used_by"])
        plugin = next(p for p in d["plugins"] if p["id"] == "test_resources")
        self.assertIn("player.resources.set", plugin["missing_required"])
        # Reading still works; nothing was invented locally.
        self.assertEqual(self.m.server_call("player.resources.get", {"player_id": "mock-alice"})["coins"], 1200)

    # client-state simulation

    def test_login_only_client_needs_a_new_login(self):
        self.client("mock-bob", "login")
        with self.assertRaises(ConnectorError):  # writes are refused while the player is in a session
            self.m.server_call("player.resources.set", {"player_id": "mock-bob", "resource": "coins", "amount": 999})
        self.assertIn("game session", self.diag()["changes"][0]["detail"])
        self.post("mock/bridge", {"allow_online_writes": True})
        self.m.server_call("player.resources.set", {"player_id": "mock-bob", "resource": "coins", "amount": 999})
        change = self.diag()["changes"][0]
        self.assertEqual(change["status"], integration.CONFIRMED)
        jid = change["journal"][0]
        self.assertEqual(self.visibility(jid), "next_login")
        self.client("mock-bob", "request")
        self.assertEqual(self.visibility(jid), "next_login")
        self.client("mock-bob", "logout")
        self.client("mock-bob", "login")
        self.assertEqual(self.visibility(jid), "visible")
        self.assertEqual(self.account("mock-bob")["client"]["view"]["wallet"]["coins"], 999)

    def test_per_request_client_sees_it_after_its_next_request(self):
        self.post("mock/bridge", {"allow_online_writes": True})
        self.client("mock-alice", "login")
        self.m.server_call("player.resources.set", {"player_id": "mock-alice", "resource": "coins", "amount": 1300})
        jid = self.diag()["changes"][0]["journal"][0]
        self.assertEqual(self.visibility(jid), "next_request")
        self.client("mock-alice", "request")
        self.assertEqual(self.visibility(jid), "visible")

    def test_session_cache_overwrites_a_confirmed_change_and_recheck_notices(self):
        self.post("mock/bridge", {"allow_online_writes": True})
        self.client("mock-carol", "login")
        self.client("mock-carol", "spend_coins", amount=100)
        self.m.server_call("player.resources.set", {"player_id": "mock-carol", "resource": "coins", "amount": 20000})
        change = self.diag()["changes"][0]
        self.assertEqual(change["status"], integration.CONFIRMED)
        self.assertEqual(self.visibility(change["journal"][0]), "will_be_overwritten")
        self.client("mock-carol", "logout")
        self.assertEqual(self.account("mock-carol")["storage"]["wallet"]["coins"], 8900)
        [rechecked] = self.post("recheck", {"id": change["id"]})["changes"]
        self.assertEqual(rechecked["status"], integration.CHANGED)
        self.assertEqual(rechecked["observed"], 8900)

    # tokens

    def test_tester_token_permissions_expiry_and_revocation(self):
        self.post("mock/token", {"token": self.token})
        made = self.post("mock/testers", {"action": "add", "name": "alice-tester", "players": ["mock-alice"],
                                          "allow": ["resources"], "limits": {"max_resource_amount": 2000}})
        tester = made["result"]["token"]
        self.assertTrue(tester.startswith("cvt_MOCK_"))
        self.post("mock/use_token", {"token": tester})
        self.assertTrue(self.m.connection_ok)
        d = self.diag()
        self.assertEqual(d["access"]["role"], "tester")
        self.assertNotIn("player.cards.set", self.m.server_capabilities)
        self.assertEqual(self.m.records["card_lab"].state, INCOMPATIBLE)

        self.m.server_call("player.resources.set", {"player_id": "mock-alice", "resource": "coins", "amount": 1999})
        for params in ({"player_id": "mock-alice", "resource": "coins", "amount": 2001},
                       {"player_id": "mock-bob", "resource": "coins", "amount": 1}):
            with self.assertRaises(ConnectorError):
                self.m.server_call("player.resources.set", params)
        self.assertEqual([c["status"] for c in self.diag()["changes"][:3]],
                         [integration.FAILED, integration.FAILED, integration.CONFIRMED])

        self.post("mock/testers", {"action": "disable", "name": "alice-tester"})
        self.assertFalse(self.m.connection_ok)
        self.assertEqual(len(self.state()["testers"]), 1)  # mock controls still work
        self.post("mock/testers", {"action": "enable", "name": "alice-tester"})
        self.assertTrue(self.m.connection_ok)
        self.post("mock/testers", {"action": "expire", "name": "alice-tester"})
        self.assertFalse(self.m.connection_ok)
        self.assertIn("expired", self.m.connection_error)
        self.post("mock/testers", {"action": "remove", "name": "alice-tester"})
        self.assertFalse(self.m.connection_ok)

    # rollback

    def test_rollback_restores_and_detects_conflicts(self):
        first = self.action("test_resources", "set", resource="coins", amount=1500, player_id="")["changes"][0]
        self.post("mock/rollback", {"change_id": first["journal"][0]})
        self.assertEqual(self.account("mock-alice")["storage"]["wallet"]["coins"], 1200)
        tracked = next(c for c in self.diag()["changes"] if c["id"] == first["id"])
        self.assertTrue(tracked["rolled_back"])
        self.assertEqual(self.post("recheck", {"id": first["id"]})["changes"][0]["status"], integration.CHANGED)
        with self.assertRaises(PluginRequestError):  # already rolled back
            self.post("mock/rollback", {"change_id": first["journal"][0]})

        second = self.action("test_resources", "set", resource="coins", amount=1600, player_id="")["changes"][0]
        self.action("test_resources", "set", resource="coins", amount=1700, player_id="")
        with self.assertRaises(PluginRequestError) as ctx:  # changed since: refused without force
            self.post("mock/rollback", {"change_id": second["journal"][0]})
        self.assertIn("changed since", str(ctx.exception))
        self.post("mock/rollback", {"change_id": second["journal"][0], "force": True})
        self.assertEqual(self.account("mock-alice")["storage"]["wallet"]["coins"], 1200)


if __name__ == "__main__":
    unittest.main()
