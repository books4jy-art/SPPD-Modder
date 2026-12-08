"""SPPD Modder Test Game, desktop twin: a tiny game WE control that embeds GameLink.

It is the stand-in "supported game" for developing and testing the host on a computer; the
Android test game (android/testgame) implements the same rules and messages. It is not Phone
Destroyer and knows nothing about it.

    GAMELINK_TOKEN=<token> python -m canvas.host.testgame_sim     prints "PORT <n>"

Game rules: you have coins and energy; energy refills by 1 per second up to energy_max while
the game is not paused; "play" spends 2 energy and earns 10 coins and 5 score.
"""

import json
import os
import socketserver
import sys
import threading
import time

from .protocol import PROTOCOL_VERSION

GAME_ID = "testgame"
GAME_NAME = "SPPD Modder Test Game"
GAME_VERSION = os.environ.get("TESTGAME_VERSION", "1.0.0")
WRITABLE = {"coins": {"min": 0, "max": 1_000_000}, "energy": {"min": 0, "max": 20}}
ACTIONS = ("play", "pause", "resume")


class Game:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"coins": 100, "energy": 5, "energy_max": 10, "score": 0, "level": 1, "paused": False}
        self.events = []
        self.seq = 0
        self.last_tick = time.monotonic()
        self.closing = threading.Event()

    def _emit(self, kind, data):
        self.seq += 1
        self.events.append({"seq": self.seq, "type": kind, "data": data})
        del self.events[:-200]

    def _tick(self):
        now = time.monotonic()
        gained = int(now - self.last_tick)
        if gained <= 0:
            return
        self.last_tick += gained
        if not self.state["paused"] and self.state["energy"] < self.state["energy_max"]:
            self.state["energy"] = min(self.state["energy_max"], self.state["energy"] + gained)

    def handle(self, method, params):
        with self.lock:
            self._tick()
            s = self.state
            if method == "link.hello":
                return {"protocol": PROTOCOL_VERSION, "game_id": GAME_ID, "game_name": GAME_NAME,
                        "game_version": GAME_VERSION, "readable": sorted(s), "writable": WRITABLE,
                        "actions": list(ACTIONS), "events": True}
            if method == "state.get":
                keys = params.get("keys") or list(s)
                unknown = [k for k in keys if k not in s]
                if unknown:
                    raise ValueError(f"unknown state keys: {', '.join(map(str, unknown))}")
                return {k: s[k] for k in keys}
            if method == "state.set":
                key, value = params.get("key"), params.get("value")
                rule = WRITABLE.get(key)
                if rule is None:
                    raise PermissionError(f"'{key}' cannot be changed through GameLink")
                if not isinstance(value, int) or isinstance(value, bool) or not rule["min"] <= value <= rule["max"]:
                    raise ValueError(f"'{key}' must be a whole number from {rule['min']} to {rule['max']}")
                before = s[key]
                s[key] = min(value, s["energy_max"]) if key == "energy" else value
                self._emit("state_changed", {"key": key, "before": before, "after": s[key], "by": "host"})
                return {key: s[key]}
            if method == "action.run":
                name = params.get("name")
                if name == "play":
                    if s["paused"]:
                        raise ValueError("the game is paused")
                    if s["energy"] < 2:
                        raise ValueError("not enough energy")
                    s["energy"] -= 2
                    s["coins"] += 10
                    s["score"] += 5
                    self._emit("played", {"coins": s["coins"], "score": s["score"]})
                    return {k: s[k] for k in ("coins", "energy", "score")}
                if name in ("pause", "resume"):
                    s["paused"] = name == "pause"
                    self._emit(name + "d", {})
                    return {"paused": s["paused"]}
                raise LookupError(f"unknown action '{name}'")
            if method == "events.poll":
                since = int(params.get("since", 0))
                return {"next": self.seq, "events": [e for e in self.events if e["seq"] > since]}
            if method == "game.close":
                self.closing.set()
                return {"closing": True}
            raise LookupError(f"unknown method '{method}'")


def serve(token: str, port: int = 0):
    game = Game()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                hello = json.loads(self.rfile.readline() or b"{}")
            except ValueError:
                return
            if not isinstance(hello, dict) or hello.get("token") != token:
                return  # not the host that launched us: drop the connection
            for raw in self.rfile:
                try:
                    msg = json.loads(raw)
                    rid = msg.get("id")
                    result = game.handle(str(msg.get("method")), msg.get("params") or {})
                    out = {"id": rid, "ok": True, "result": result}
                except PermissionError as exc:
                    out = {"id": rid, "ok": False, "error": {"code": "forbidden", "message": str(exc)}}
                except LookupError as exc:
                    out = {"id": rid, "ok": False, "error": {"code": "unknown", "message": str(exc)}}
                except (ValueError, TypeError, AttributeError) as exc:
                    out = {"id": locals().get("rid"), "ok": False, "error": {"code": "bad_request", "message": str(exc)}}
                self.wfile.write((json.dumps(out) + "\n").encode("utf-8"))
                self.wfile.flush()

    server = socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, game


def main():
    token = os.environ.get("GAMELINK_TOKEN", "")
    if len(token) < 16:
        sys.exit("GAMELINK_TOKEN must be set (at least 16 characters)")
    server, game = serve(token)
    print(f"PORT {server.server_address[1]}", flush=True)
    game.closing.wait()
    time.sleep(0.2)  # let the reply to game.close go out
    server.shutdown()


if __name__ == "__main__":
    main()
