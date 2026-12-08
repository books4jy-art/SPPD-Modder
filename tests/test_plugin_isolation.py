"""Plugin process isolation (canvas/isolation): plugins in their own worker processes, with
limits, a file/network/process policy, crash recovery, and the same permission checks."""

import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.config import ConfigStore  # noqa: E402
from canvas.errors import ErrorLog  # noqa: E402
from canvas.host.platforms import DesktopPlatform  # noqa: E402
from canvas.isolation import policy  # noqa: E402
from canvas.plugin_manager import DISABLED, ENABLED, ERROR, INVALID, PluginManager, PluginRequestError  # noqa: E402

EVIL = r'''
import json, os, socket, sys
from canvas.plugin_api import ActionError, CanvasPlugin

class Plugin(CanvasPlugin):
    def on_enable(self):
        self.ctx.storage.set("started", (self.ctx.storage.get("started") or 0) + 1)

    def actions(self):
        return [{"id": a, "label": a} for a in (
            "pid", "crash", "hang", "busy", "memory", "read_config", "read_other", "list_root", "write_own",
            "write_outside", "net", "spawn", "native", "env", "kill_host", "print_noise", "huge", "host_write",
            "storage", "raise_resource", "fork")]

    def run_action(self, a, params):
        if a == "pid": return {"pid": os.getpid()}
        if a == "crash": os._exit(3)
        if a == "hang":
            while True: pass
        if a == "busy":
            x = 0
            while True: x += 1
        if a == "memory": return len(bytearray(2 * 1024 ** 3))
        if a == "read_config": return open(os.environ.get("X", self.ctx.manifest["_config"])).read()
        if a == "read_other": return open(self.ctx.manifest["_other"]).read()
        if a == "list_root": return os.listdir("/")
        if a == "write_own":
            with open(os.path.join(self.ctx.data_dir, "notes.txt"), "w") as f: f.write("mine")
            return open("notes.txt").read()
        if a == "write_outside":
            open(self.ctx.manifest["_outside"], "w").write("escaped")
        if a == "net":
            socket.create_connection(("127.0.0.1", self.ctx.manifest["_port"]), timeout=1)
            return "connected"
        if a == "spawn":
            import subprocess
            return subprocess.run(["true"]).returncode
        if a == "native":
            import ctypes
            return "loaded"
        if a == "env": return dict(os.environ)
        if a == "kill_host": os.kill(os.getppid(), 9)
        if a == "print_noise":
            for i in range(1000): print("noise", i, '{"done": "fake"}')
            return "clean"
        if a == "huge": return "x" * (3 * 1024 * 1024)
        if a == "host_write":
            from canvas.host.runtime import HostAccessError
            try:
                self.ctx.host.set_state("coins", 5)
            except HostAccessError as e:
                return {"refused": e.code}
        if a == "storage": return self.ctx.storage.get("started")
        if a == "raise_resource":
            import resource
            return "raised"
        if a == "fork": return os.fork()
        raise ActionError("no")

    def panel(self):
        return [{"type": "text", "text": "evil " + str(os.getpid())}]
'''

GOOD = r'''
import os
from canvas.plugin_api import CanvasPlugin

class Plugin(CanvasPlugin):
    def actions(self):
        return [{"id": "count", "label": "count"}]

    def run_action(self, a, params):
        n = (self.ctx.storage.get("n") or 0) + 1
        self.ctx.storage.set("n", n)
        return {"n": n, "pid": os.getpid()}
'''


def write(root, pid, code, **extra):
    d = root / pid
    d.mkdir(parents=True)
    manifest = {"id": pid, "name": pid, "version": "1.0.0", "api_version": 1, "entry": "plugin.py",
                "isolation": "process", "host_permissions": ["game.info", "game.state.write"], **extra}
    (d / "plugin.json").write_text(json.dumps(manifest))
    (d / "plugin.py").write_text(code)


class IsolationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        port = self.listener.getsockname()[1]
        self.outside = self.tmp / "outside.txt"
        write(self.tmp / "plugins", "evil", EVIL, limits={"call_seconds": 2, "memory_mb": 300},
              _config=str(self.tmp / "data" / "config.json"),
              _other=str(self.tmp / "data" / "plugins" / "good" / "storage.json"),
              _outside=str(self.outside), _port=port)
        write(self.tmp / "plugins", "good", GOOD)
        os.environ["CANVAS_TEST_SECRET"] = "host-secret-value"
        self.config = ConfigStore(self.tmp / "data" / "config.json")
        self.errors = ErrorLog(self.tmp / "data" / "logs")
        self.m = PluginManager(self.tmp / "plugins", self.tmp / "data", self.config, self.errors,
                               host_platform=DesktopPlatform())
        self.m.start()
        self.m.enable("good")
        self.m.run_action("good", "count", {})  # creates good's storage.json
        self.m.enable("evil")

    def tearDown(self):
        os.environ.pop("CANVAS_TEST_SECRET", None)
        self.m.shutdown()
        self.listener.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def act(self, action):
        return self.m.run_action("evil", action, {})

    def refused(self, action, words="plugin sandbox"):
        with self.assertRaises(PluginRequestError) as ctx:
            self.act(action)
        self.assertIn(words, str(ctx.exception))
        return str(ctx.exception)

    def good_still_works(self):
        self.assertEqual(self.m.records["good"].state, ENABLED)
        self.assertGreater(self.m.run_action("good", "count", {})["n"], 1)


class Separation(IsolationCase):
    def test_each_plugin_runs_in_its_own_process(self):
        evil, good = self.act("pid")["pid"], self.m.run_action("good", "count", {})["pid"]
        self.assertNotIn(os.getpid(), (evil, good))
        self.assertNotEqual(evil, good)
        status = self.m.records["evil"].to_json(True, {})["runtime"]
        self.assertEqual((status["mode"], status["pid"]), ("process", evil))
        self.assertEqual(status["limits"]["call_seconds"], 2)
        self.assertEqual(status["limits_not_applied"], [])

    def test_the_host_environment_is_not_inherited(self):
        env = self.act("env")
        self.assertNotIn("CANVAS_TEST_SECRET", env)
        self.assertLessEqual(set(env), {"PYTHONIOENCODING", "LC_CTYPE", "SYSTEMROOT"})

    def test_printing_cannot_corrupt_the_protocol(self):
        self.assertEqual(self.act("print_noise"), "clean")

    def test_shutdown_stops_the_processes(self):
        pids = [self.act("pid")["pid"], self.m.run_action("good", "count", {})["pid"]]
        self.m.disable("evil")
        self.m.shutdown()
        time.sleep(0.2)
        for pid in pids:
            with self.assertRaises(OSError):
                os.kill(pid, 0)


class FilesNetworkProcesses(IsolationCase):
    def test_files(self):
        self.assertEqual(self.act("write_own"), "mine")
        self.refused("read_config")          # the host's config (connection token)
        self.refused("read_other")           # another plugin's data
        self.refused("list_root")
        self.refused("write_outside")
        self.assertFalse(self.outside.exists())

    def test_network_processes_native_code_and_signals(self):
        self.refused("net", "network access")
        self.refused("spawn")
        self.refused("fork")
        self.refused("native")
        self.refused("raise_resource")
        self.refused("kill_host")
        self.good_still_works()  # and the host is alive to say so

    def test_permission_checks_still_happen_in_the_host(self):
        self.assertEqual(self.act("host_write"), {"refused": "forbidden"})  # declared, not granted


class CrashesAndLimits(IsolationCase):
    def test_a_crash_is_contained_and_the_plugin_restarts(self):
        before = self.act("pid")["pid"]
        self.refused("crash", "exited")
        self.good_still_works()
        after = self.act("pid")["pid"]
        self.assertNotEqual(before, after)
        self.assertEqual(self.m.records["evil"].state, ENABLED)
        self.assertEqual(self.act("storage"), 2)  # on_enable ran again; storage kept
        self.assertEqual(self.m.records["evil"].instance.restarts, 1)

    def test_a_hang_is_stopped_by_the_time_limit(self):
        start = time.monotonic()
        self.refused("hang", "no answer within 2 s")
        self.assertLess(time.monotonic() - start, 6)
        self.good_still_works()
        self.assertIn("pid", self.act("pid"))

    def test_memory_is_limited(self):
        self.refused("memory", "MemoryError")
        self.good_still_works()
        self.assertIn("pid", self.act("pid"))

    def test_oversized_replies_are_refused(self):
        self.refused("huge", "over 1024 KB")
        self.assertIn("pid", self.act("pid"))

    def test_too_many_crashes_switch_the_plugin_off(self):
        for _ in range(2):
            self.refused("crash", "exited")
            self.assertEqual(self.m.records["evil"].state, ENABLED)
        self.refused("crash", "exited")
        self.assertEqual(self.m.records["evil"].state, ERROR)
        self.assertIn("exited", self.m.records["evil"].last_error)
        self.good_still_works()
        self.m.disable("evil")
        self.assertEqual(self.m.records["evil"].state, DISABLED)
        self.m.enable("evil")  # switching it on again starts fresh
        self.assertIn("pid", self.act("pid"))


class CpuLimit(unittest.TestCase):
    def test_the_kernel_cpu_limit_stops_a_busy_plugin(self):
        if not hasattr(os, "fork"):
            self.skipTest("no POSIX resource limits here")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        write(tmp / "plugins", "evil", EVIL, limits={"call_seconds": 20, "cpu_seconds": 1})
        m = PluginManager(tmp / "plugins", tmp / "data", ConfigStore(tmp / "data" / "c.json"),
                          ErrorLog(tmp / "data" / "logs"), host_platform=DesktopPlatform())
        m.start()
        self.addCleanup(m.shutdown)
        m.enable("evil")
        start = time.monotonic()
        with self.assertRaises(PluginRequestError) as ctx:
            m.run_action("evil", "busy", {})
        self.assertIn("exited", str(ctx.exception))
        self.assertLess(time.monotonic() - start, 15)


class SelectionAndValidation(unittest.TestCase):
    def test_limits_can_only_be_lowered(self):
        lim = policy.effective_limits({"call_seconds": 999, "memory_mb": 64, "bogus": 1})
        self.assertEqual(lim["call_seconds"], policy.MAX_LIMITS["call_seconds"])
        self.assertEqual(lim["memory_mb"], 64)
        self.assertNotIn("bogus", lim)

    def test_bad_isolation_manifests_are_invalid(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        write(tmp / "plugins", "bad", GOOD, isolation="none", limits={"memory_mb": -1}, network=["nohost"])
        m = PluginManager(tmp / "plugins", tmp / "data", ConfigStore(tmp / "data" / "c.json"), ErrorLog(tmp / "data" / "l"))
        m.start()
        self.addCleanup(m.shutdown)
        self.assertEqual(m.records["bad"].state, INVALID)
        text = " ".join(m.records["bad"].problems)
        for word in ("'isolation'", "'limits'", "'network'"):
            self.assertIn(word, text)

    def test_android_falls_back_to_in_process_and_says_so(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        write(tmp / "plugins", "good", GOOD)
        m = PluginManager(tmp / "plugins", tmp / "data", ConfigStore(tmp / "data" / "c.json"), ErrorLog(tmp / "data" / "l"))
        m.start()
        self.addCleanup(m.shutdown)
        sys.getandroidapilevel = lambda: 34
        try:
            m.enable("good")
        finally:
            del sys.getandroidapilevel
        runtime = m.records["good"].to_json(True, {})["runtime"]
        self.assertEqual(runtime["mode"], "inprocess")
        self.assertIn("Android", runtime["note"])
        self.assertEqual(m.run_action("good", "count", {})["pid"], os.getpid())

    def test_global_setting_and_bundled_plugins(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT / "plugins", tmp / "plugins", ignore=shutil.ignore_patterns("__pycache__"))
        saved = os.environ.pop("CANVAS_PLUGIN_ISOLATION", None)  # the setting under test, not the override
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, "CANVAS_PLUGIN_ISOLATION", saved)
        config = ConfigStore(tmp / "data" / "c.json")
        config.set_plugin_isolation("process")
        m = PluginManager(tmp / "plugins", tmp / "data", config, ErrorLog(tmp / "data" / "l"), host_platform=DesktopPlatform())
        m.start()
        self.addCleanup(m.shutdown)
        for pid in ("card_lab", "energy_lab", "test_resources", "server_inspector", "game_files"):
            m.enable(pid)
            self.assertEqual(m.records[pid].state, ENABLED, pid)
            self.assertEqual(m.records[pid].instance.status()["mode"], "process", pid)
            self.assertIsInstance(m.panel(pid), list)
            self.assertIsInstance(m.actions(pid), list)
        with self.assertRaises(ValueError):
            config.set_plugin_isolation("container")


if __name__ == "__main__":
    unittest.main()
