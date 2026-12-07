"""Tests for plugin persistence (settings and storage) and the host description."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.plugin_api import PluginStorage  # noqa: E402
from canvas.plugin_manager import PluginManager  # noqa: E402
from canvas.web import CanvasWebServer  # noqa: E402


class PluginStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_values_survive_a_restart(self):
        s = PluginStorage(self.tmp / "p" / "storage.json")
        s.set("favourites", ["a", "b"])
        s.set("count", 3)
        s.delete("count")
        again = PluginStorage(self.tmp / "p" / "storage.json")
        self.assertEqual(again.all(), {"favourites": ["a", "b"]})
        got = again.get("favourites")
        got.append("c")  # a copy: the stored value is unchanged
        self.assertEqual(again.get("favourites"), ["a", "b"])
        with self.assertRaises(TypeError):
            again.set("bad", object())

    def test_settings_and_storage_persist_through_the_manager(self):
        data = self.tmp / "data"

        def manager():
            m = PluginManager(ROOT / "plugins", data, ConfigStore(data / "config.json"), ErrorLog(data / "logs"))
            m.start()
            return m

        m = manager()
        m.enable("energy_lab")
        m.update_settings("energy_lab", {"profile_1": "30,1"})
        m._get("energy_lab").instance.ctx.storage.set("last_profile", 1)
        m.shutdown()

        m = manager()
        try:
            record = m._get("energy_lab")
            self.assertEqual(record.instance.ctx.settings["profile_1"], "30,1")
            self.assertEqual(record.instance.ctx.storage.get("last_profile"), 1)
            host = CanvasWebServer(m, m.errors, "127.0.0.1", 0, access_key="k")
            try:
                info = host.host_info()
            finally:
                host.httpd.server_close()
            self.assertEqual(info["host_api_version"], 1)
            self.assertIn("energy_lab", [p["id"] for p in info["plugins"]])
            self.assertIn("battle", info["pages"]["sandbox_tabs"])
        finally:
            m.shutdown()


if __name__ == "__main__":
    unittest.main()
