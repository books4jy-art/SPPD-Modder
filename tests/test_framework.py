"""Tests for the framework. Run from the PhoneDestroyerCanvas folder:  python -m unittest -v"""

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas import fields, versioning  # noqa: E402
from canvas.config import ConfigStore  # noqa: E402
from canvas.connectors import ConnectorError  # noqa: E402
from canvas.connectors.http_admin import HttpAdminConnector, check_base_url  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.plugin_manager import (DISABLED, ENABLED, ERROR, INCOMPATIBLE, INVALID,  # noqa: E402
                                   PluginManager, PluginRequestError)
from canvas.sandbox_store import SandboxStore  # noqa: E402
from canvas.game.economy import DEFAULT_STARTING  # noqa: E402
from canvas.web import CanvasWebServer  # noqa: E402
from tools.reference_admin_server import make_server  # noqa: E402


def write_plugin(plugins_dir: Path, pid: str, manifest_extra=None, code=None):
    folder = plugins_dir / pid
    folder.mkdir(parents=True)
    manifest = {"id": pid, "name": pid.title(), "version": "1.0.0", "api_version": 1}
    manifest.update(manifest_extra or {})
    (folder / "plugin.json").write_text(json.dumps(manifest))
    (folder / "plugin.py").write_text(code or (
        "from canvas.plugin_api import CanvasPlugin\n"
        "class Plugin(CanvasPlugin):\n"
        "    def actions(self):\n"
        "        return [{'id': 'res', 'label': 'r'}]\n"
        "    def run_action(self, a, p):\n"
        "        return self.ctx.server.call('player.resources.get', player_id='test-player-1')\n"
    ))
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "data"
        self.plugins = self.tmp / "plugins"
        self.plugins.mkdir()
        self.errors = ErrorLog(self.data / "logs")
        self.config = ConfigStore(self.data / "config.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def manager(self):
        m = PluginManager(self.plugins, self.data, self.config, self.errors)
        m.start()
        return m


class HelperTests(unittest.TestCase):
    def test_versions(self):
        self.assertTrue(versioning.satisfies("0.1.0", ">=0.1, <1.0"))
        self.assertFalse(versioning.satisfies("1.2.0", ">=0.1, <1.0"))
        with self.assertRaises(ValueError):
            versioning.satisfies("0.1.0", "~0.1")

    def test_fields(self):
        schema = [{"key": "n", "type": "int", "min": 0, "max": 10, "default": 1},
                  {"key": "c", "type": "choice", "choices": ["a", "b"]}]
        self.assertEqual(fields.apply(schema, {"n": "5"}), {"n": 5, "c": "a"})
        with self.assertRaises(ValueError):
            fields.apply(schema, {"n": 11})
        with self.assertRaises(ValueError):
            fields.apply(schema, {"zzz": 1})
        self.assertTrue(fields.check_fields([{"key": "x", "type": "nope"}], "s"))

    def test_official_hosts_refused(self):
        for url in ("https://public-ubiservices.ubi.com", "https://x.ubisoft.com/api"):
            with self.assertRaises(ConnectorError):
                check_base_url(url)
        self.assertEqual(check_base_url("http://192.168.1.5:8780/"), "http://192.168.1.5:8780")


class ManagerTests(Base):
    def test_example_plugin_runs_against_sandbox(self):
        shutil.copytree(ROOT / "plugins" / "server_inspector", self.plugins / "server_inspector")
        m = self.manager()
        self.assertTrue(m.connection_ok)
        self.assertEqual(m.records["server_inspector"].state, DISABLED)
        m.enable("server_inspector")
        self.assertEqual(m.records["server_inspector"].state, ENABLED)
        self.assertTrue(m.panel("server_inspector"))
        result = m.run_action("server_inspector", "view_player", {"what": "Resources", "player_id": "test-player-1"})
        self.assertEqual(result[0]["items"]["coins"], DEFAULT_STARTING["coins"])

    def test_enabled_state_persists(self):
        write_plugin(self.plugins, "alpha", {"requires_capabilities": ["player.resources.get"]})
        m = self.manager()
        m.enable("alpha")
        m.shutdown()
        again = PluginManager(self.plugins, self.data, ConfigStore(self.data / "config.json"), self.errors)
        again.start()
        self.assertEqual(again.records["alpha"].state, ENABLED)
        self.assertEqual(again.run_action("alpha", "res", {})["coins"], DEFAULT_STARTING["coins"])

    def test_invalid_and_ignored_plugins(self):
        bad = self.plugins / "broken"
        bad.mkdir()
        (bad / "plugin.json").write_text("{not json")
        write_plugin(self.plugins, "_skipped")
        write_plugin(self.plugins, "wrongid", {"id": "other"})
        m = self.manager()
        self.assertEqual(m.records["broken"].state, INVALID)
        self.assertEqual(m.records["wrongid"].state, INVALID)
        self.assertNotIn("_skipped", m.records)
        with self.assertRaises(PluginRequestError):
            m.enable("broken")

    def test_incompatible_api_framework_and_capabilities(self):
        write_plugin(self.plugins, "oldapi", {"api_version": 99})
        write_plugin(self.plugins, "future", {"framework": ">=9.0"})
        write_plugin(self.plugins, "needsop", {"requires_capabilities": ["battle.energy.rules.set"]})
        m = self.manager()
        for pid in ("oldapi", "future", "needsop"):
            self.assertEqual(m.records[pid].state, INCOMPATIBLE, pid)
        self.assertEqual(m.records["needsop"].missing_capabilities, ["battle.energy.rules.set"])

    def test_crash_on_enable_is_contained(self):
        write_plugin(self.plugins, "crashy", code=(
            "from canvas.plugin_api import CanvasPlugin\n"
            "class Plugin(CanvasPlugin):\n"
            "    def on_enable(self):\n"
            "        raise RuntimeError('boom')\n"))
        m = self.manager()
        with self.assertRaises(PluginRequestError):
            m.enable("crashy")
        self.assertEqual(m.records["crashy"].state, ERROR)
        self.assertFalse(self.config.plugin_entry("crashy")["enabled"])
        self.assertTrue(any("boom" in e["message"] for e in self.errors.entries()))

    def test_undeclared_operation_is_refused(self):
        write_plugin(self.plugins, "sneaky")  # calls player.resources.get without declaring it
        m = self.manager()
        m.enable("sneaky")
        with self.assertRaises(PluginRequestError) as ctx:
            m.run_action("sneaky", "res", {})
        self.assertIn("did not declare", str(ctx.exception))

    def test_settings_validated_and_saved(self):
        shutil.copytree(ROOT / "plugins" / "server_inspector", self.plugins / "server_inspector")
        m = self.manager()
        m.update_settings("server_inspector", {"max_rows": 5})
        self.assertEqual(self.config.plugin_entry("server_inspector")["settings"]["max_rows"], 5)
        with self.assertRaises(PluginRequestError):
            m.update_settings("server_inspector", {"max_rows": 0})

    def test_new_plugin_found_by_rescan(self):
        m = self.manager()
        self.assertEqual(m.records, {})
        write_plugin(self.plugins, "late")
        m.scan()
        self.assertIn("late", m.records)


class GameVersionTests(Base):
    def test_game_version_gate(self):
        write_plugin(self.plugins, "for542", {"game_versions": ["5.4.2"]})
        write_plugin(self.plugins, "for537", {"game_versions": ["5.3.7"]})
        write_plugin(self.plugins, "range54", {"game_versions": [">=5.4.0, <5.5"]})
        m = self.manager()
        self.assertEqual(m.config.game()["version"], "5.4.2")
        self.assertEqual(m.records["for542"].state, DISABLED)
        self.assertEqual(m.records["range54"].state, DISABLED)
        self.assertEqual(m.records["for537"].state, INCOMPATIBLE)
        self.config.set_game({"version": "5.3.7"})
        m.reconnect()
        self.assertEqual(m.records["for537"].state, DISABLED)
        self.assertEqual(m.records["for542"].state, INCOMPATIBLE)

    def test_game_files_header_reader(self):
        sys.path.insert(0, str(ROOT / "plugins" / "game_files"))
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("gf", ROOT / "plugins" / "game_files" / "plugin.py")
            gf = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(gf)
        finally:
            sys.path.pop(0)
        fake = self.tmp / "bundle"
        fake.write_bytes("DFAB1234".encode("utf-16-le") + b"UnityFS\x00\x00\x00\x00\x085.x.x\x002022.3.62f2\x00rest")
        header = gf.read_bundle_header(fake)
        self.assertEqual(header["unity_version"], "2022.3.62f2")
        self.assertEqual(header["prefix"], "DFAB1234")
        (self.tmp / "notbundle").write_bytes(b"hello")
        self.assertIsNone(gf.read_bundle_header(self.tmp / "notbundle"))


class HttpAdminTests(Base):
    def test_http_admin_connector_against_reference_server(self):
        store = SandboxStore(self.data / "ref" / "world.json")
        server = make_server(store, "secret-token", port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}"
            with self.assertRaises(ConnectorError) as ctx:
                HttpAdminConnector(url, "wrong").connect()
            self.assertEqual(ctx.exception.code, "unauthorized")
            conn = HttpAdminConnector(url, "secret-token")
            info = conn.connect()
            self.assertIn("player.resources.set", info["capabilities"])
            conn.call("player.resources.set", {"player_id": "test-player-1", "resource": "coins", "amount": 5})
            self.assertEqual(conn.call("player.resources.get", {"player_id": "test-player-1"})["coins"], 5)
            with self.assertRaises(ConnectorError) as ctx:
                conn.call("player.resources.set", {"player_id": "test-player-1", "resource": "coins", "amount": -1})
            self.assertEqual(ctx.exception.code, "bad_request")
        finally:
            server.shutdown()
            server.server_close()


class WebTests(Base):
    def test_post_requires_session_secret(self):
        shutil.copytree(ROOT / "plugins" / "server_inspector", self.plugins / "server_inspector")
        m = self.manager()
        web = CanvasWebServer(m, self.errors, "127.0.0.1", 0)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        try:
            base = web.url.rstrip("/")
            state = json.loads(urllib.request.urlopen(base + "/api/state").read())
            self.assertEqual(state["plugins"][0]["id"], "server_inspector")
            req = urllib.request.Request(base + "/api/plugins/server_inspector/enable", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)
            req.add_header("X-Canvas-Secret", web.session_secret)
            self.assertEqual(json.loads(urllib.request.urlopen(req).read())["state"], ENABLED)
            page = urllib.request.urlopen(base + "/").read().decode()
            self.assertIn(web.session_secret, page)
        finally:
            web.shutdown()


if __name__ == "__main__":
    unittest.main()


class EmbeddedAccessKeyTest(unittest.TestCase):
    def test_access_key_required(self):
        import http.client
        import tempfile
        from canvas import embedded

        with tempfile.TemporaryDirectory() as tmp:
            key = "k" * 32
            port = embedded.start(tmp, key)
            try:
                def get(path, headers=None):
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    c.request("GET", path, headers=headers or {})
                    r = c.getresponse()
                    r.read()
                    return r
                self.assertEqual(get("/").status, 403)
                self.assertEqual(get("/api/state").status, 403)
                self.assertEqual(get("/?key=wrong").status, 403)
                r = get("/?key=" + key)
                self.assertEqual(r.status, 302)
                self.assertIn("canvas_key=", r.getheader("Set-Cookie"))
                self.assertEqual(get("/api/state", {"Cookie": "canvas_key=" + key}).status, 200)
                self.assertEqual(get("/", {"Cookie": "canvas_key=" + key}).status, 200)
            finally:
                embedded.stop()
