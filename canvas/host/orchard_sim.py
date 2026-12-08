"""Pocket Orchard, desktop edition: the second fictional test game, speaking Orchard Wire.

Same rules as the Android app in android/orchard. Run by DesktopPlatform as its own process:

  ORCHARD_KEY      secret the host gave us at launch (required, at least 16 characters)
  ORCHARD_VERSION  build to report (default 2.1.0)
  ORCHARD_WIRE     protocol major to speak (default 2; tests use others)
  ORCHARD_DAY      seconds per in-game day, 0 = only the "rest" command advances (default 5)
  ORCHARD_STALL    "1": accept logins but never answer requests (tests)

Prints "PORT <n>" and runs until it is killed: Orchard Wire has no quit command.
"""

import json
import os
import secrets
import socketserver
import sys
import threading
import time

from .orchard_wire import sign

TITLE, GAME_ID = "Pocket Orchard", "orchard"
FIELDS = ("day", "water", "trees", "fruit", "basket")
COMMANDS = {"water": {"adds": 30}, "harvest": {}, "plant": {"cost": 5}, "rest": {}}


class GameError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Orchard:
    def __init__(self):
        self.s = {"day": 1, "water": 50, "trees": 3, "fruit": 0, "basket": 0}
        self.lock = threading.Lock()
        self.listeners = set()

    def _emit(self, kind, **data):
        for push in list(self.listeners):
            push(dict(data, kind=kind))

    def new_day(self):
        with self.lock:
            s = self.s
            s["day"] += 1
            if s["water"] >= 10:
                s["water"] -= 10
                s["fruit"] += s["trees"]
                self._emit("grew", day=s["day"], fruit=s["fruit"])
            else:
                self._emit("dry", day=s["day"])

    def look(self, fields):
        with self.lock:
            if fields == ["*"]:
                return dict(self.s)
            unknown = [f for f in fields if f not in self.s]
            if unknown:
                raise GameError("no_field", f"no such field: {', '.join(unknown)}")
            return {f: self.s[f] for f in fields}

    def do(self, command, args):
        if command == "rest":
            self.new_day()
            return self.look(["day", "water", "fruit"])
        with self.lock:
            s = self.s
            if command == "water":
                s["water"] = min(100, s["water"] + COMMANDS["water"]["adds"])
                self._emit("watered", water=s["water"])
                return {"water": s["water"]}
            if command == "harvest":
                got, s["basket"], s["fruit"] = s["fruit"], s["basket"] + s["fruit"], 0
                self._emit("harvested", amount=got)
                return {"basket": s["basket"], "fruit": 0}
            if command == "plant":
                if s["basket"] < COMMANDS["plant"]["cost"]:
                    raise GameError("not_enough", f"planting costs {COMMANDS['plant']['cost']} fruit from the basket")
                s["basket"] -= COMMANDS["plant"]["cost"]
                s["trees"] += 1
                self._emit("planted", trees=s["trees"])
                return {"trees": s["trees"], "basket": s["basket"]}
        raise GameError("no_command", f"no such command: {command}")


def serve(key: str, build="2.1.0", wire="2", stall=False, port=0):
    game = Orchard()
    manifest = json.dumps({"game": GAME_ID, "title": TITLE, "build": build,
                           "features": ["observe", "command", "feed"], "fields": list(FIELDS), "commands": COMMANDS})

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            lock = threading.Lock()

            def send(line):
                with lock:
                    self.wfile.write((line + "\n").encode("utf-8"))
                    self.wfile.flush()

            nonce = secrets.token_hex(12)
            send(f"WELCOME\torchard-wire/{wire}\t{nonce}")
            f = (self.rfile.readline().decode("utf-8").rstrip("\n")).split("\t")
            if f[0] != "AUTH" or len(f) < 2 or not secrets.compare_digest(f[1], sign(key, nonce)):
                if f[0] == "AUTH":
                    send("DENY\twrong key: only the app that started this game can connect")
                return
            send(f"READY\t{manifest}")

            def push(ev):
                try:
                    send("E\t" + json.dumps(ev))
                except OSError:
                    game.listeners.discard(push)

            game.listeners.add(push)
            try:
                for raw in self.rfile:
                    f = raw.decode("utf-8").rstrip("\n").split("\t")
                    if f[0] == "BYE":
                        break
                    if f[0] != "Q" or len(f) < 3 or stall:
                        continue
                    tag, verb = f[1], f[2]
                    try:
                        if verb == "LOOK":
                            result = game.look((f[3] if len(f) > 3 else "*").split(","))
                        elif verb == "DO":
                            result = game.do(f[3], json.loads(f[4]) if len(f) > 4 else {})
                        elif verb == "PING":
                            result = "pong"
                        else:
                            raise GameError("no_verb", f"unknown request {verb}")
                        send(f"A\t{tag}\t{json.dumps(result)}")
                    except (GameError, ValueError, IndexError) as exc:
                        send(f"X\t{tag}\t{getattr(exc, 'code', 'bad_request')}\t{exc}")
            finally:
                game.listeners.discard(push)

    server = socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, game


def main():
    key = os.environ.get("ORCHARD_KEY", "")
    if len(key) < 16:
        sys.exit("ORCHARD_KEY must be set (at least 16 characters)")
    server, game = serve(key, os.environ.get("ORCHARD_VERSION", "2.1.0"), os.environ.get("ORCHARD_WIRE", "2"),
                         os.environ.get("ORCHARD_STALL") == "1")
    print(f"PORT {server.server_address[1]}", flush=True)
    day = float(os.environ.get("ORCHARD_DAY", "5"))
    while True:
        time.sleep(day if day > 0 else 3600)
        if day > 0:
            game.new_day()


if __name__ == "__main__":
    main()
