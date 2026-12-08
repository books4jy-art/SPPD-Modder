"""Orchard Wire, version 2: the integration interface of the second test game, Pocket Orchard.

Designed independently of GameLink to check that the host does not depend on GameLink. Where
GameLink is JSON request/response with a token or Binder permission and a game-side event log,
Orchard Wire is:

  * text frames, one per line, fields separated by TAB;
  * a challenge-response login: the host gives the game a secret key when it starts it, and
    each connection proves it knows the key (HMAC-SHA256 over a fresh nonce from the game);
  * requests tagged by the host and answered in any order;
  * events PUSHED by the game at any time (the host keeps its own buffer);
  * features named by the game ("observe", "command", "feed"), which the adapter maps onto
    host capabilities; there is no way to set a value or to ask the game to quit.

Frames:
  game -> host  WELCOME <TAB> orchard-wire/<major> <TAB> <nonce>        on connect
  host -> game  AUTH <TAB> hex(hmac_sha256(key, nonce))
  game -> host  READY <TAB> {manifest json}   |   DENY <TAB> <reason>   (then hangs up)
  host -> game  Q <TAB> <tag> <TAB> LOOK <TAB> field,field | *
  host -> game  Q <TAB> <tag> <TAB> DO <TAB> <command> <TAB> {args json}
  host -> game  Q <TAB> <tag> <TAB> PING
  game -> host  A <TAB> <tag> <TAB> {result json}
  game -> host  X <TAB> <tag> <TAB> <code> <TAB> <message>
  game -> host  E <TAB> {"kind": ..., ...}                               any time after READY
  either        BYE                                                      disconnect only

Manifest: {"game", "title", "build", "features": [...], "fields": [...], "commands": {name: {...}}}

Transports: a loopback TCP socket on a computer; on Android an abstract-namespace LocalSocket,
where the game also checks that the peer app is signed with its own key.
"""

import hashlib
import hmac
import json
import secrets
import socket
import threading

from .integration import GameConnection, Integration
from .protocol import LinkError

WIRE_MAJOR = 2
ANDROID_SOCKET = "io.github.sppdmodder.orchard.wire"
KEY_EXTRA = "ORCHARD_KEY"  # env var on a computer, intent extra on Android
FEATURES = {"observe": "game.state.read", "command": "game.actions", "feed": "game.events"}


def sign(key: str, nonce: str) -> str:
    return hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()


# --- transports: send and receive lines ------------------------------------------------------

class LineTransport:
    def send(self, line: str):
        raise NotImplementedError

    def recv(self, timeout: float):
        """One line without its newline; None on timeout. LinkError when the other side is gone."""
        raise NotImplementedError

    def close(self):
        pass


class SocketLines(LineTransport):
    def __init__(self, port: int):
        try:
            self._sock = socket.create_connection(("127.0.0.1", int(port)), timeout=3.0)
        except OSError as exc:
            raise LinkError(f"cannot reach the game: {exc}")
        self._buf = b""
        self._send_lock = threading.Lock()

    def send(self, line):
        with self._send_lock:
            try:
                self._sock.sendall((line + "\n").encode("utf-8"))
            except OSError as exc:
                raise LinkError(f"the game closed the connection: {exc}")

    def recv(self, timeout):
        while b"\n" not in self._buf:
            self._sock.settimeout(timeout)
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                return None
            except OSError as exc:
                raise LinkError(f"the game closed the connection: {exc}")
            if not chunk:
                raise LinkError("the game closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8")

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass


class AndroidLines(LineTransport):
    """Wraps the app's Java io.github.sppdmodder.WireClient (a LocalSocket)."""

    def __init__(self, client):
        self._client = client

    def send(self, line):
        try:
            ok = self._client.send(line)
        except Exception as exc:  # Java exceptions arrive as Python exceptions (Chaquopy)
            raise LinkError(f"the game closed the connection: {exc}")
        if not ok:
            raise LinkError("the game closed the connection")

    def recv(self, timeout):
        try:
            line = self._client.read(int(timeout * 1000))
        except Exception as exc:
            raise LinkError(f"the game closed the connection: {exc}")
        return None if line is None else str(line)

    def close(self):
        try:
            self._client.close()
        except Exception:
            pass


# --- the connection --------------------------------------------------------------------------

class OrchardConnection(GameConnection):
    def __init__(self, transport: LineTransport, key: str, timeout: float = 3.0):
        self._t = transport
        self._timeout = timeout
        self._pending = {}
        self._lock = threading.Lock()
        self._next = 0
        self._events, self._seq = [], 0
        self._alive = False
        try:
            self._manifest = self._login(key)
        except LinkError:
            transport.close()
            raise
        self._alive = True
        threading.Thread(target=self._reader, daemon=True, name="orchard-wire").start()

    def _expect(self):
        line = self._t.recv(self._timeout)
        if line is None:
            raise LinkError("the game did not answer the login in time", code="timeout")
        return line.split("\t")

    def _login(self, key):
        f = self._expect()
        if f[0] != "WELCOME" or len(f) < 3 or not f[1].startswith("orchard-wire/"):
            raise LinkError("the game does not speak Orchard Wire", code="incompatible")
        major = f[1].split("/", 1)[1].split(".")[0]
        if major != str(WIRE_MAJOR):
            self._t.send("BYE")
            raise LinkError(f"the game speaks {f[1]}, the host needs orchard-wire/{WIRE_MAJOR}", code="incompatible")
        self._t.send(f"AUTH\t{sign(key, f[2])}")
        f = self._expect()
        if f[0] == "DENY":
            raise LinkError(f"the game refused the login: {f[1] if len(f) > 1 else ''}", code="forbidden")
        if f[0] != "READY" or len(f) < 2:
            raise LinkError("unexpected answer to the login", code="bad_response")
        try:
            manifest = json.loads(f[1])
        except ValueError:
            raise LinkError("the game sent an unreadable manifest", code="bad_response")
        manifest["wire"] = f"orchard-wire/{major}"
        return manifest

    def _reader(self):
        try:
            while self._alive:
                line = self._t.recv(0.5)
                if line is None:
                    continue
                f = line.split("\t")
                if f[0] == "E" and len(f) > 1:
                    try:
                        ev = json.loads(f[1])
                    except ValueError:
                        continue
                    with self._lock:
                        self._seq += 1
                        self._events.append({"seq": self._seq, "type": ev.pop("kind", "event"), "data": ev})
                        del self._events[:-200]
                elif f[0] in ("A", "X") and len(f) > 2:
                    with self._lock:
                        slot = self._pending.get(f[1])
                    if slot is not None:
                        slot["frame"] = f
                        slot["done"].set()
                elif f[0] == "BYE":
                    break
        except LinkError:
            pass
        self._die()

    def _die(self):
        self._alive = False
        self._t.close()
        with self._lock:
            for slot in self._pending.values():
                slot["done"].set()

    def _request(self, *fields):
        if not self._alive:
            raise LinkError("the connection is closed")
        with self._lock:
            self._next += 1
            tag = f"t{self._next}"
            slot = self._pending[tag] = {"done": threading.Event(), "frame": None}
        try:
            self._t.send("\t".join(("Q", tag) + fields))
            if not slot["done"].wait(self._timeout):
                self._die()
                raise LinkError("the game did not answer in time", code="timeout")
        finally:
            with self._lock:
                self._pending.pop(tag, None)
        f = slot["frame"]
        if f is None:
            raise LinkError("the game closed the connection")
        if f[0] == "X":
            raise LinkError(f[3] if len(f) > 3 else "refused", code=f[2])
        try:
            return json.loads(f[2])
        except ValueError:
            raise LinkError("the game sent an unreadable answer", code="bad_response")

    # --- GameConnection ---

    def describe(self):
        m, features = self._manifest, set(self._manifest.get("features") or [])
        return {"integration": OrchardWire.name, "protocol": m["wire"], "game_id": m.get("game"),
                "game_name": m.get("title"), "game_version": m.get("build"),
                "readable": list(m.get("fields") or []) if "observe" in features else [],
                "writable": {}, "actions": sorted(m.get("commands") or {}) if "command" in features else [],
                "events": "feed" in features, "can_close": False, "features": sorted(features)}

    def read(self, keys=None):
        return self._request("LOOK", ",".join(keys) if keys else "*")

    def act(self, name, args=None):
        return self._request("DO", str(name), json.dumps(args or {}))

    def ping(self):
        return self._request("PING")

    def events(self, since=0):
        with self._lock:
            return {"next": self._seq, "events": [e for e in self._events if e["seq"] > int(since)]}

    def close(self):
        if self._alive:
            try:
                self._t.send("BYE")
            except LinkError:
                pass
        self._die()

    @property
    def alive(self):
        return self._alive


class OrchardWire(Integration):
    name = "orchard-wire"
    description = (f"Orchard Wire v{WIRE_MAJOR}: tab-separated text frames, HMAC challenge login, pushed events; "
                   "Android abstract LocalSocket with a peer signature check")

    def __init__(self, key: str = None):
        self.key = key or secrets.token_hex(16)  # given to the game when the host starts it

    def launch_extras(self):
        return {KEY_EXTRA: self.key}

    def connect(self, platform, adapter):
        return OrchardConnection(platform.open_lines(adapter), self.key)
