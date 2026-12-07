"""Security and isolation of the sandbox: tokens, refused and malformed requests, and the
guarantee that sandbox work never reaches a real server (and server credentials never reach
the sandbox)."""

import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.connectors.base import ConnectorError  # noqa: E402
from canvas.connectors.http_admin import HttpAdminConnector  # noqa: E402
from canvas.connectors.sandbox import SandboxConnector  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.game import catalog  # noqa: E402
from canvas.plugin_manager import PluginManager  # noqa: E402
from canvas.sandbox_authority import ADMIN_ONLY, AccessDenied, SandboxAuthority, expand  # noqa: E402
from canvas.sandbox_store import SandboxStore  # noqa: E402
from canvas.web import MAX_BODY, CanvasWebServer  # noqa: E402
from tools.reference_admin_server import make_server  # noqa: E402

P = {"player_id": "test-player-1"}
CARD = next(c["card_id"] for c in catalog.load_catalog()["cards"] if c.get("collectible", True))


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.sandbox = self.tmp / "data" / "sandbox"
        self.auth = SandboxAuthority(self.sandbox)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connector(self):
        conn = SandboxConnector(self.sandbox / "world.json")
        conn.connect()
        return conn

    def refused(self, conn, op, params, code="forbidden"):
        with self.assertRaises(ConnectorError) as ctx:
            conn.call(op, params)
        self.assertEqual(ctx.exception.code, code, (op, params))


class TokenTests(TempDir):
    def test_tokens_are_random_prefixed_and_stored_only_as_hashes(self):
        a = self.auth.issue("a", ["p"], ["resources"], {})
        b = self.auth.issue("b", ["p"], ["resources"], {})
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("sbx_") and len(a) >= 36)
        stored = (self.sandbox / "authority.json").read_text()
        self.assertNotIn(a, stored)
        self.assertNotIn(b, stored)
        if os.name == "posix":
            for f in ("authority.json", "credentials.json"):
                self.assertEqual(os.stat(self.sandbox / f).st_mode & 0o777, 0o600, f)

    def test_tampered_missing_and_wrong_type_tokens(self):
        token = self.auth.issue("a", ["p"], ["resources"], {})
        last = "A" if token[-1] != "A" else "B"
        for bad in (token[:-1] + last, token + "x", "", None, 123, ["sbx_x"], token.upper()):
            with self.assertRaises(AccessDenied) as ctx:
                self.auth.identify(bad)
            self.assertEqual(ctx.exception.code, "unauthorized")

    def test_expiry_is_inclusive_and_unreadable_expiry_is_refused(self):
        token = self.auth.issue("a", ["p"], ["resources"], {}, expires="2027-03-10")
        self.auth.identify(token, today=date(2027, 3, 10))
        with self.assertRaises(AccessDenied):
            self.auth.identify(token, today=date(2027, 3, 11))
        data = json.loads((self.sandbox / "authority.json").read_text())
        data["testers"][0]["expires"] = "soon"
        (self.sandbox / "authority.json").write_text(json.dumps(data))
        with self.assertRaises(AccessDenied):
            self.auth.identify(token)

    def test_revoke_regenerate_remove(self):
        token = self.auth.issue("a", ["p"], ["resources"], {})
        self.auth.revoke("a")
        self.assertEqual(self.auth.credentials(), {})
        with self.assertRaises(AccessDenied):
            self.auth.identify(token)
        new = self.auth.regenerate("a")
        self.auth.identify(new)
        with self.assertRaises(AccessDenied):
            self.auth.identify(token)  # the old token stays dead
        self.auth.remove("a")
        with self.assertRaises(AccessDenied):
            self.auth.identify(new)

    def test_admin_operations_are_never_granted(self):
        self.assertFalse(expand(list(ADMIN_ONLY) + ["profile", "cards", "rules"]) & ADMIN_ONLY)
        with self.assertRaises(ValueError):
            self.auth.issue("a", ["p"], ["player.create"], {})

    def test_malformed_issue_requests(self):
        bad = [
            dict(name="", players=["p"], allow=[], limits={}),
            dict(name="x" * 41, players=["p"], allow=[], limits={}),
            dict(name="a", players=[], allow=[], limits={}),
            dict(name="a", players="p", allow=[], limits={}),
            dict(name="a", players=["p"], allow="cards", limits={}),
            dict(name="a", players=["p"], allow=["everything"], limits={}),
            dict(name="a", players=["p"], allow=[], limits={"max_energy": -1}),
            dict(name="a", players=["p"], allow=[], limits={"max_energy": True}),
            dict(name="a", players=["p"], allow=[], limits={"max_energy": 1.5}),
            dict(name="a", players=["p"], allow=[], limits={"unknown": 1}),
            dict(name="a", players=["p"], allow=[], limits={"resource_limits": {"cash": "x"}}),
            dict(name="a", players=["p"], allow=[], limits={"resource_limits": [1]}),
            dict(name="a", players=["p"], allow=[], limits={}, expires="tomorrow"),
        ]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                self.auth.issue(**kw)
        self.assertFalse((self.sandbox / "authority.json").exists())

    def test_damaged_files_refuse_instead_of_guessing(self):
        conn = self.connector()
        (self.sandbox / "authority.json").write_text("{not json")
        self.refused(conn, "player.resources.get", P, code="unauthorized")
        with self.assertRaises(ConnectorError):
            SandboxConnector(self.sandbox / "world.json").connect()
        self.assertEqual((self.sandbox / "authority.json").read_text(), "{not json")  # not silently replaced
        (self.sandbox / "authority.json").unlink()
        conn = self.connector()
        (self.sandbox / "credentials.json").write_text("garbage")
        self.refused(conn, "player.resources.get", P, code="unauthorized")


class UnauthorizedActionTests(TempDir):
    def test_each_group_is_needed_and_other_players_are_off_limits(self):
        self.sandbox.mkdir(parents=True)
        SandboxStore(self.sandbox / "world.json").call("player.create", {"player_id": "other"})
        self.auth.issue("t", ["test-player-1"], ["resources"], {"max_resource_amount": 100})
        conn = self.connector()
        conn.call("player.resources.set", {**P, "resource": "coins", "amount": 100})
        for op, params in [
            ("player.cards.set", {**P, "card_id": CARD, "copies": 1}),
            ("player.decks.set", {**P, "deck_id": "d", "card_ids": []}),
            ("player.energy.set", {**P, "max": 5}),
            ("player.rules.set", {**P, "rule": "ignore_resource_costs", "value": True}),
            ("server.rules.set", {"rule": "ignore_resource_costs", "value": True}),
            ("player.create", {"player_id": "new"}),
            ("player.resources.set", {"player_id": "other", "resource": "coins", "amount": 1}),
            ("player.resources.get", {"player_id": ["test-player-1"]}),
            ("player.resources.set", {**P, "resource": "coins", "amount": 101}),
        ]:
            self.refused(conn, op, params)
        # Wrong types never get past the store either, and change nothing.
        for params in ({**P, "resource": "coins", "amount": 1e12}, {**P, "resource": "coins", "amount": "5"},
                       {"resource": "coins", "amount": 5}):
            self.refused(conn, "player.resources.set", params, code="bad_request")
        self.refused(conn, "no.such.op", P)
        self.assertEqual(conn.call("player.resources.get", P)["coins"], 100)
        log = [e for e in self.auth.recent_log(50) if not e["ok"]]
        self.assertGreaterEqual(len(log), 9)


class HttpTests(unittest.TestCase):
    """The local web API, over real HTTP, with the Android-style access key."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        data = self.tmp / "data"
        self.config = ConfigStore(data / "config.json")
        self.m = PluginManager(ROOT / "plugins", data, self.config, ErrorLog(data / "logs"))
        self.m.start()
        self.web = CanvasWebServer(self.m, self.m.errors, "127.0.0.1", 0, access_key="k" * 48)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.port = self.web.port

    def tearDown(self):
        self.web.httpd.shutdown()
        self.web.httpd.server_close()
        self.m.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def raw(self, method, path, body=None, headers=None, key=True, secret=True):
        h = {"Host": f"127.0.0.1:{self.port}"}
        if key:
            h["Cookie"] = "canvas_key=" + "k" * 48
        if secret:
            h["X-Canvas-Secret"] = self.web.session_secret
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        if body is not None:
            h["Content-Length"] = str(len(body))
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders()
        if body:
            c.send(body)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, r.getheader("Set-Cookie"), data

    def test_access_key_secret_and_host(self):
        self.assertEqual(self.raw("GET", "/api/host", key=False)[0], 403)
        self.assertEqual(self.raw("GET", "/api/host", headers={"Cookie": "canvas_key=wrong"})[0], 403)
        status, cookie, _ = self.raw("GET", "/?key=wrong", key=False)
        self.assertEqual((status, cookie), (403, None))
        status, cookie, _ = self.raw("GET", "/sandbox?key=" + "k" * 48, key=False)
        self.assertEqual(status, 302)
        self.assertIn("HttpOnly", cookie)
        self.assertEqual(self.raw("GET", "/api/host", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.raw("POST", "/api/reconnect", {}, secret=False)[0], 403)
        self.assertEqual(self.raw("POST", "/api/reconnect", {}, headers={"X-Canvas-Secret": "nope"})[0], 403)
        self.assertEqual(self.raw("GET", "/static/../web.py")[0], 404)
        self.assertEqual(self.raw("GET", "/static/%2e%2e/web.py")[0], 404)

    def test_malformed_bodies(self):
        self.assertEqual(self.raw("POST", "/api/sandbox/action", b"{not json")[0], 400)
        self.assertEqual(self.raw("POST", "/api/sandbox/action", b"[1,2]")[0], 400)
        self.assertEqual(self.raw("POST", "/api/sandbox/action", b"\xff\xfe")[0], 400)
        self.assertEqual(self.raw("POST", "/api/sandbox/action", headers={"Content-Length": "-5"})[0], 400)
        self.assertEqual(self.raw("POST", "/api/sandbox/action", headers={"Content-Length": "abc"})[0], 400)
        self.assertEqual(self.raw("POST", "/api/sandbox/action", headers={"Content-Length": str(MAX_BODY + 1)})[0], 413)
        self.assertEqual(self.raw("POST", "/api/no/such/path", {})[0], 404)

    def test_malformed_sandbox_requests(self):
        cases = [
            ({"action": "no.such.action"}, 404),
            ({"action": "wallet.set", "params": [1]}, 400),
            ({"action": "wallet.set", "params": {**P, "resource": "coins", "amount": "lots"}}, 400),
            ({"action": "wallet.adjust", "params": {**P, "resource": "coins", "delta": 1.5}}, 400),
            ({"action": "card.unlock", "params": {**P, "card_id": CARD, "copies": "x"}}, 400),
            ({"action": "card.unlock", "params": {**P, "card_id": "no_such_card"}}, 404),
            ({"action": "deck.save", "params": {**P, "deck_id": "d", "card_ids": {"a": 1}}}, 400),
            ({"action": "battle.play", "params": {**P, "card_id": CARD}}, 400),
            ({"action": "settings.set", "params": {"values": {"deck_size": -1}}}, 400),
            ({"action": "player.create", "params": {"player_id": "\n"}}, 400),
            ({"action": "wallet.set", "params": {"player_id": "nobody", "resource": "coins", "amount": 1}}, 404),
        ]
        for body, status in cases:
            self.assertEqual(self.raw("POST", "/api/sandbox/action", body)[0], status, body)
        for body in ({"action": "issue", "name": "", "players": "p"}, {"action": "issue", "name": "a", "players": "p", "allow": ["x"]},
                     {"action": "issue", "name": "a", "players": "p", "limits": [1]}, {"action": "revoke", "name": "nobody"},
                     {"action": "explode"}):
            self.assertEqual(self.raw("POST", "/api/sandbox/authority", body)[0], 400, body)

    def test_sandbox_token_cannot_be_saved_as_a_server_token(self):
        status, _, data = self.raw("POST", "/api/connection",
                                   {"type": "http_admin", "base_url": "http://127.0.0.1:9", "token": "sbx_abcdef"})
        self.assertEqual(status, 400)
        self.assertIn("sandbox token", json.loads(data)["error"])
        self.assertNotIn("sbx_", (self.tmp / "data" / "config.json").read_text() if (self.tmp / "data" / "config.json").exists() else "")
        with self.assertRaises(ConnectorError) as ctx:
            HttpAdminConnector("http://127.0.0.1:9", "tok", extra_header="X-Token: sbx_abc")
        self.assertEqual(ctx.exception.code, "sandbox_token")


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sandbox_connection_makes_no_network_connections(self):
        def no_network(*a, **kw):
            raise AssertionError("the sandbox tried to use the network")
        with mock.patch.object(socket.socket, "connect", no_network), \
                mock.patch.object(socket, "create_connection", no_network):
            conn = SandboxConnector(self.tmp / "sandbox" / "world.json")
            conn.connect()
            conn.call("player.cards.set", {**P, "card_id": CARD, "copies": 1})
            conn.call("player.resources.set", {**P, "resource": "coins", "amount": 9999})
            store = SandboxStore(self.tmp / "sandbox" / "world.json")
            store.owner_action("card.upgrade", {**P, "card_id": CARD})

    def test_sandbox_page_never_touches_the_connected_server(self):
        server_store = SandboxStore(self.tmp / "server" / "world.json")  # stands in for a real server
        requests = []
        real_call = server_store.call

        def counting(op, params):
            requests.append(op)
            return real_call(op, params)
        server_store.call = counting
        server = make_server(server_store, "operator-token", port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        data = self.tmp / "data"
        config = ConfigStore(data / "config.json")
        config.set_connection({"type": "http_admin", "base_url": f"http://127.0.0.1:{server.server_address[1]}",
                               "token": "operator-token", "player_id": "test-player-1"})
        m = PluginManager(ROOT / "plugins", data, config, ErrorLog(data / "logs"))
        m.start()
        web = CanvasWebServer(m, m.errors, "127.0.0.1", 0)
        try:
            self.assertTrue(m.connection_ok)
            requests.clear()
            before = json.dumps(server_store.world["players"], sort_keys=True)
            for action, params in [("wallet.set", {**P, "resource": "coins", "amount": 1}),
                                   ("card.unlock", {**P, "card_id": CARD}),
                                   ("settings.set", {"values": {"deck_size": 3}}),
                                   ("player.reset", P), ("world.reset", {})]:
                web.handle_post("/api/sandbox/action", {"action": action, "params": params})
            web.handle_post("/api/sandbox/authority", {"action": "issue", "name": "x", "players": "test-player-1",
                                                       "allow": ["resources"]})
            web.handle_get("/api/sandbox/state", {})
            self.assertEqual(requests, [], "sandbox actions reached the server")
            self.assertEqual(json.dumps(server_store.world["players"], sort_keys=True), before)
            # Credentials never cross over.
            sandbox_files = " ".join(p.read_text() for p in (data / "sandbox").glob("*.json"))
            self.assertNotIn("operator-token", sandbox_files)
            self.assertNotIn("sbx_", (data / "config.json").read_text())
        finally:
            web.httpd.server_close()
            m.shutdown()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
