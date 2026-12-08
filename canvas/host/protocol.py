"""GameLink protocol, version 1: how the host talks to a game that chose to cooperate.

A game that wants to be hosted embeds the GameLink SDK (android/gamelink for Android; the
desktop test game below implements the same messages). Nothing here reaches into a game that
did not embed it. Messages are JSON objects:

  request   {"id": 7, "method": "state.get", "params": {}}
  response  {"id": 7, "ok": true, "result": ...}
            {"id": 7, "ok": false, "error": {"code": "forbidden", "message": "..."}}

Methods:
  link.hello                  -> {protocol, game_id, game_name, game_version, readable: [keys],
                                  writable: {key: {min, max}}, actions: [names], events: bool}
  state.get   {keys?}         -> {key: value}
  state.set   {key, value}    -> {key: value}  (only keys listed as writable, within min..max)
  action.run  {name, args?}   -> result of the action
  events.poll {since}         -> {next: seq, events: [{seq, type, data}]}
  game.close                  -> {closing: true}
"""

import json
import socket
import threading

PROTOCOL_VERSION = 1
METHODS = ("link.hello", "state.get", "state.set", "action.run", "events.poll", "game.close")


class LinkError(Exception):
    """The link failed (game gone, timeout) or the game refused a request."""

    def __init__(self, message: str, code: str = "link_lost"):
        super().__init__(message)
        self.code = code


class Link:
    """A connection to one running game. Platforms provide the transport."""

    def call(self, method: str, params: dict = None):
        raise NotImplementedError

    def close(self):
        pass

    @property
    def alive(self) -> bool:
        return False


def decode_response(raw: str, want_id: int):
    try:
        msg = json.loads(raw)
    except ValueError:
        raise LinkError("the game sent something that is not GameLink JSON", code="bad_response")
    if not isinstance(msg, dict) or msg.get("id") != want_id:
        raise LinkError("the game answered a different request", code="bad_response")
    if msg.get("ok") is True:
        return msg.get("result")
    err = msg.get("error") if isinstance(msg.get("error"), dict) else {}
    raise LinkError(str(err.get("message", "refused")), code=str(err.get("code", "refused")))


class SocketLink(Link):
    """JSON lines over a loopback socket (the desktop test game). The first line carries the
    link token the host gave the game when it launched it, standing in for Android's
    signature permission."""

    def __init__(self, port: int, token: str, timeout: float = 3.0):
        self._lock = threading.Lock()
        self._next = 0
        try:
            self._sock = socket.create_connection(("127.0.0.1", int(port)), timeout=timeout)
        except OSError as exc:
            raise LinkError(f"cannot reach the game: {exc}")
        self._file = self._sock.makefile("rw", encoding="utf-8", newline="\n")
        self._alive = True
        self._send({"token": token})

    def _send(self, obj):
        try:
            self._file.write(json.dumps(obj) + "\n")
            self._file.flush()
        except OSError as exc:
            self._alive = False
            raise LinkError(f"the game closed the link: {exc}")

    def call(self, method: str, params: dict = None):
        with self._lock:
            if not self._alive:
                raise LinkError("the link is closed")
            self._next += 1
            self._send({"id": self._next, "method": method, "params": params or {}})
            try:
                line = self._file.readline()
            except OSError as exc:
                line = ""
                err = exc
            else:
                err = None
            if not line:
                self._alive = False
                raise LinkError(f"the game closed the link{': ' + str(err) if err else ''}")
            return decode_response(line, self._next)

    def close(self):
        self._alive = False
        try:
            self._sock.close()
        except OSError:
            pass

    @property
    def alive(self) -> bool:
        return self._alive
