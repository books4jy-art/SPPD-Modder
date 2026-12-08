"""Game host resilience, on a computer: malformed messages in both directions, both games at
once, and one game's failure not reaching the other. (The Android versions of these checks are
android/app/src/androidTest/.../GameHostDeviceTest.java and docs/DEVICE_TESTING.md.)"""

import json
import socket
import socketserver
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas.host import adapters  # noqa: E402
from canvas.host.lifecycle import CONNECTED, LOST, HostError, HostSession  # noqa: E402
from canvas.host.orchard_wire import OrchardConnection, SocketLines, sign  # noqa: E402
from canvas.host.platforms import DesktopPlatform  # noqa: E402
from canvas.host.protocol import LinkError, SocketLink, decode_response  # noqa: E402


class BothGamesAtOnce(unittest.TestCase):
    def setUp(self):
        self.platform = DesktopPlatform(env={"orchard": {"ORCHARD_DAY": "0"}})
        self.tg = HostSession(self.platform, adapters.TestGameAdapter())
        self.oc = HostSession(self.platform, adapters.OrchardAdapter())
        self.tg.launch()
        self.oc.launch()

    def tearDown(self):
        for s in (self.tg, self.oc):
            s._drop_link()
        self.platform.shutdown()

    def test_each_game_keeps_its_own_state(self):
        self.tg.request("write", "coins", 4321)
        self.oc.request("act", "water")
        self.assertEqual(self.tg.request("read", ["coins"]), {"coins": 4321})
        self.assertEqual(self.oc.request("read", ["water"]), {"water": 80})
        self.assertEqual(self.oc.described["protocol"], "orchard-wire/2")
        self.assertEqual(self.tg.described["protocol"], "gamelink/1")

    def test_killing_one_game_leaves_the_other_working(self):
        self.platform.crash("orchard")
        with self.assertRaises(HostError):
            self.oc.request("read", ["water"])
        self.assertEqual(self.oc.state, LOST)
        self.assertEqual(self.tg.request("read", ["coins"]), {"coins": 100})
        self.assertEqual(self.tg.state, CONNECTED)
        self.oc.launch()
        self.platform.crash("testgame")
        with self.assertRaises(HostError):
            self.tg.request("read", ["coins"])
        self.assertEqual(self.oc.request("read", ["water"]), {"water": 50})

    def test_credentials_are_not_interchangeable(self):
        tg_port = self.platform._games["testgame"].port
        oc_port = self.platform._games["orchard"].port
        # The Orchard key does not open GameLink...
        link = SocketLink(tg_port, self.oc.adapter.integration.key)
        with self.assertRaises(LinkError):
            link.call("state.get")
        # ...and the GameLink token does not log in to Orchard.
        with self.assertRaises(LinkError) as ctx:
            OrchardConnection(SocketLines(oc_port), self.platform._games["testgame"].token)
        self.assertEqual(ctx.exception.code, "forbidden")
        # GameLink spoken to Orchard's port is not mistaken for Orchard Wire, and the reverse.
        with self.assertRaises(LinkError):
            SocketLink(oc_port, "x" * 32).call("link.hello")
        with self.assertRaises(LinkError) as ctx:
            OrchardConnection(SocketLines(tg_port), "k" * 32, timeout=0.5)
        self.assertIn(ctx.exception.code, ("timeout", "incompatible", "link_lost"))


class MalformedToTheGames(unittest.TestCase):
    def setUp(self):
        self.platform = DesktopPlatform(env={"orchard": {"ORCHARD_DAY": "0"}})
        self.oc_adapter = adapters.OrchardAdapter()
        self.platform.launch(adapters.TestGameAdapter())
        self.platform.launch(self.oc_adapter)

    def tearDown(self):
        self.platform.shutdown()

    def raw(self, port):
        s = socket.create_connection(("127.0.0.1", port), timeout=3)
        return s, s.makefile("rw", encoding="utf-8", newline="\n")

    def test_gamelink_game_refuses_garbage_and_keeps_answering(self):
        s, f = self.raw(self.platform._games["testgame"].port)
        f.write(json.dumps({"token": self.platform._games["testgame"].token}) + "\n")
        for junk in ("not json", "[1, 2]", json.dumps({"id": 5, "method": "state.set", "params": {"key": "coins", "value": "lots"}}),
                     json.dumps({"id": 6, "method": "no.such"})):
            f.write(junk + "\n")
            f.flush()
            answer = json.loads(f.readline())
            self.assertFalse(answer["ok"], junk)
        f.write(json.dumps({"id": 7, "method": "state.get", "params": {"keys": ["coins"]}}) + "\n")
        f.flush()
        self.assertEqual(json.loads(f.readline())["result"], {"coins": 100})
        s.close()

    def test_orchard_ignores_garbage_frames_and_refuses_bad_logins(self):
        port = self.platform._games["orchard"].port
        s, f = self.raw(port)
        self.assertTrue(f.readline().startswith("WELCOME\t"))
        f.write("hello?\n")
        f.flush()
        self.assertTrue(f.readline().startswith("DENY\t"))
        s.close()
        lines = SocketLines(port)
        conn = OrchardConnection(lines, self.oc_adapter.integration.key)
        for junk in ("", "garbage", "Q", "Q\tt9", "E\t{}", "A\tt1\t{}", "Q\tt2\tNOPE"):
            lines.send(junk)
        with self.assertRaises(LinkError) as ctx:
            conn.read(["gold"])
        self.assertEqual(ctx.exception.code, "no_field")
        with self.assertRaises(LinkError) as ctx:
            conn.act("fly")
        self.assertEqual(ctx.exception.code, "no_command")
        self.assertEqual(conn.ping(), "pong")
        conn.close()


class FakeOrchard:
    """A scripted server that misbehaves in a chosen way."""

    def __init__(self, script):
        self.script = script
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                outer.script(self)

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def send(h, line):
    h.wfile.write((line + "\n").encode())
    h.wfile.flush()


def login_then(after, manifest='{"game": "orchard", "features": ["observe"], "fields": ["water"]}'):
    def script(h):
        send(h, "WELCOME\torchard-wire/2\tn1")
        auth = h.rfile.readline().decode().strip().split("\t")
        if auth != ["AUTH", sign("k" * 32, "n1")]:
            return send(h, "DENY\tno")
        send(h, "READY\t" + manifest)
        after(h)
    return script


class MalformedFromTheGame(unittest.TestCase):
    KEY = "k" * 32

    def connect(self, script, **kw):
        fake = FakeOrchard(script)
        self.addCleanup(fake.close)
        return OrchardConnection(SocketLines(fake.port), self.KEY, **kw)

    def test_wrong_greeting_is_incompatible(self):
        with self.assertRaises(LinkError) as ctx:
            self.connect(lambda h: send(h, "HELLO\tsomething-else/1"))
        self.assertEqual(ctx.exception.code, "incompatible")

    def test_unreadable_manifest_is_refused(self):
        with self.assertRaises(LinkError) as ctx:
            self.connect(login_then(lambda h: None, manifest="{not json"))
        self.assertEqual(ctx.exception.code, "bad_response")

    def test_unreadable_answer_is_reported_and_junk_ignored(self):
        def after(h):
            for raw in h.rfile:
                f = raw.decode().strip().split("\t")
                if f[0] == "Q":
                    send(h, "E\tnot json")             # bad event: dropped
                    send(h, "ZZZ\twhat")                 # unknown frame: ignored
                    send(h, f"A\tother-tag\t{{}}")        # answer to nobody: ignored
                    send(h, f"A\t{f[1]}\t{{broken")       # the answer itself is broken
        conn = self.connect(login_then(after))
        with self.assertRaises(LinkError) as ctx:
            conn.read(["water"])
        self.assertEqual(ctx.exception.code, "bad_response")
        self.assertEqual(conn.events()["events"], [])
        conn.close()

    def test_silent_game_times_out(self):
        conn = self.connect(login_then(lambda h: h.rfile.readline() and threading.Event().wait(2)), timeout=0.3)
        with self.assertRaises(LinkError) as ctx:
            conn.read(["water"])
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertFalse(conn.alive)

    def test_gamelink_garbage_answers(self):
        for raw, code in (("not json", "bad_response"), ('{"id": 2, "ok": true}', "bad_response"),
                          ('{"id": 1, "ok": false}', "refused")):
            with self.assertRaises(LinkError) as ctx:
                decode_response(raw, 1)
            self.assertEqual(ctx.exception.code, code)


if __name__ == "__main__":
    unittest.main()
