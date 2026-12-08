"""The local web interface: a small HTTP server that only listens on this computer.

Open http://127.0.0.1:8765 in a browser. Every change request must carry a secret that is
created at each start and placed in the page, so other websites cannot drive Canvas.
"""

import hmac
import json
import mimetypes
import secrets
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import ADMIN_API_VERSION, FRAMEWORK_VERSION, PLUGIN_API_VERSION, versioning
from .connectors import CONNECTION_TYPES, ConnectorError
from .connectors.http_admin import check_token
from .integration import diagnostics
from .plugin_manager import PluginRequestError
from .sandbox_authority import GROUPS, AccessDenied, SandboxAuthority
from .game import facts
from .sandbox_store import DEFAULT_PLAYER, OpError, get_store

HOST_API_VERSION = 1

STATIC_DIR = Path(__file__).parent / "static"
MAX_BODY = 1_000_000


class CanvasWebServer:
    def __init__(self, manager, errors, host: str, port: int, access_key: str = None):
        self.manager = manager
        self.errors = errors
        self.session_secret = secrets.token_urlsafe(24)
        # Optional key every request must carry (used by the Android app, where other apps on
        # the phone could otherwise open this local page). Given once as ?key=..., then a cookie.
        self.access_key = access_key
        handler = _make_handler(self)
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        self.host, self.port = self.httpd.server_address[:2]

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def serve_forever(self):
        self.httpd.serve_forever()

    def shutdown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    # API ------------------------------------------------------------------------------------

    def state(self) -> dict:
        return {
            "framework": {
                "version": FRAMEWORK_VERSION,
                "plugin_api_version": PLUGIN_API_VERSION,
                "admin_api_version": ADMIN_API_VERSION,
            },
            "connection": self.manager.connection_status(),
            "connection_types": list(CONNECTION_TYPES),
            "plugins": self.manager.describe_all(),
            "error_count": len(self.errors.entries()),
        }

    # The local sandbox ------------------------------------------------------------------
    # These endpoints always use the local sandbox files, whatever the plugin connection is,
    # so the sandbox page can never change a private-server account.

    @property
    def sandbox_dir(self) -> Path:
        return self.manager.data_dir / "sandbox"

    def sandbox_store(self):
        return get_store(self.sandbox_dir / "world.json")

    def sandbox_authority(self):
        return SandboxAuthority(self.sandbox_dir)

    def _sandbox_state(self, query: dict):
        store = self.sandbox_store()
        auth = self.sandbox_authority()
        player_id = (query.get("player") or [DEFAULT_PLAYER])[0]
        view = store.view(player_id)
        try:
            auth.ensure_default(DEFAULT_PLAYER)
            view["authority"] = auth.summary()
        except AccessDenied as exc:
            view["authority"] = {"testers": [], "current": "", "groups": list(GROUPS), "default_limits": {}, "error": str(exc)}
        view["change_log"] = auth.recent_log(30)
        conn = self.manager.config.connection()
        view["plugins_use_sandbox"] = conn.get("type", "sandbox") == "sandbox"
        view["plugin_player"] = conn.get("player_id", "")
        return view

    def _sandbox_action(self, body: dict):
        action = str(body.get("action", ""))
        params = body.get("params") or {}
        if not isinstance(params, dict):
            raise PluginRequestError("params must be an object", status=400)
        try:
            return self.sandbox_store().owner_action(action, params)
        except OpError as exc:
            raise PluginRequestError(str(exc), status=404 if exc.code in ("not_found", "unknown_op") else 400)

    def _sandbox_authority_action(self, body: dict):
        auth = self.sandbox_authority()
        action = body.get("action")
        name = str(body.get("name", "")).strip()
        try:
            if action == "issue":
                limits = body.get("limits") or {}
                if not isinstance(limits, dict):
                    raise ValueError("limits must be an object")
                players = body.get("players") or []
                if isinstance(players, str):
                    players = [p.strip() for p in players.split(",")]
                auth.issue(name, players, list(body.get("allow") or []), limits, str(body.get("expires") or ""))
            elif action == "regenerate":
                auth.regenerate(name)
            elif action == "revoke":
                auth.revoke(name)
            elif action == "remove":
                auth.remove(name)
            else:
                raise ValueError("unknown action")
        except ValueError as exc:
            raise PluginRequestError(str(exc), status=400)
        except AccessDenied as exc:
            raise PluginRequestError(str(exc), status=409)
        # Plugins connected to the sandbox pick up the new token and permissions now.
        if self.manager.config.connection().get("type", "sandbox") == "sandbox":
            self.manager.reconnect()
        return auth.summary()

    def _host_post(self, what: str, body: dict):
        """The game host: choose the game adapter, launch/close/restart/attach, grant permissions."""
        from .host.lifecycle import HostError
        from .host.runtime import HostAccessError
        m = self.manager
        host = m.host
        try:
            if what == "select":
                host.select(str(body.get("adapter", "")))
                with m._lock:
                    m._evaluate_all()
            elif what in ("launch", "close", "restart", "attach", "disconnect"):
                getattr(host.session(), what)()
                with m._lock:
                    m._evaluate_all()
            elif what == "grant":
                m.set_host_grant(str(body.get("plugin", "")), str(body.get("permission", "")), bool(body.get("granted")))
            else:
                return 404, {"error": "not found"}
        except (HostError, HostAccessError) as exc:
            raise PluginRequestError(str(exc), status=409)
        return 200, host.status()

    MOCK_ACTIONS = ("client", "bridge", "rollback", "testers", "reset")

    def _integration_post(self, what: str, body: dict):
        m = self.manager
        if what == "recheck":
            ids = [body["id"]] if "id" in body else [c["id"] for c in m.changes.entries()]
            out = []
            for change_id in ids:
                try:
                    out.append(m.recheck_change(int(change_id)))
                except (TypeError, ValueError):
                    raise PluginRequestError("id must be a number", status=400)
                except PluginRequestError as exc:
                    if "id" in body:
                        raise
                    out.append({"id": change_id, "error": str(exc)})
            return 200, {"changes": out}
        if what == "clear":
            m.changes.clear()
            return 200, {"ok": True}
        if what == "mock/token":
            token = str(body.get("token", "")).strip()
            if token and not token.startswith("mock_"):
                raise PluginRequestError("the mock control token starts with 'mock_'", status=400)
            m.mock_token = token
            return 200, {"token_set": bool(token)}
        if what == "mock/use_token":
            # Switch the connection to a tester token made in the mock, keeping the mock controls.
            m.mock_call("GET", "/mock/v1/state")  # refuses unless this is the mock
            token = str(body.get("token", "")).strip()
            if not token.startswith("cvt_MOCK_") and not token.startswith("mock_"):
                raise PluginRequestError("only tokens made by the mock environment can be used here", status=400)
            current = m.config.connection().get("token", "") or ""
            if not m.mock_token and current.startswith("mock_"):
                m.mock_token = current
            m.config.set_connection({"token": check_token(token)})
            return 200, m.reconnect()
        if what.startswith("mock/") and what[5:] in self.MOCK_ACTIONS:
            action = what[5:]
            result = m.mock_call("POST", "/mock/v1/" + action, body)
            if action == "rollback":
                tracked = m.changes.by_journal(str(body.get("change_id", "")))
                if tracked:
                    m.changes.update(tracked["id"], rolled_back=True)
            if action in ("bridge", "testers", "reset"):
                # Bridge mode and tokens change what this connection may do: ask the server again.
                m.reconnect()
            return 200, {"result": result}
        return 404, {"error": "not found"}

    def host_info(self) -> dict:
        """What a front end (web page, Android app, overlay, a future in-game host) needs to know."""
        return {
            "host_api_version": HOST_API_VERSION,
            "framework": FRAMEWORK_VERSION,
            "plugins": [{"id": p["id"], "name": p["name"], "state": p["state"]} for p in self.manager.describe_all()],
            "pages": {"plugin": "/#plugin={id}", "plugin_list": "/", "compact": "&compact=1",
                      "sandbox": "/sandbox#tab={tab}", "integration": "/integration",
                      "sandbox_tabs": ["collection", "decks", "battle", "energy", "settings", "access"]},
            "sandbox_groups": list(GROUPS),
            # A native host (one that renders panels itself instead of showing the web page)
            # sends this as X-Canvas-Secret on POST requests, as the web page does.
            "session_secret": self.session_secret,
        }

    def handle_get(self, path: str, query: dict = None):
        query = query or {}
        if path == "/api/host":
            return 200, self.host_info()
        if path == "/api/sandbox/revision":
            return 200, {"revision": self.sandbox_store().revision}
        if path == "/api/sandbox/state":
            return 200, self._sandbox_state(query)
        if path == "/api/sandbox/catalog":
            store = self.sandbox_store()
            return 200, {"cards": store.call("cards.catalog", {}), "source": store.world.get("card_source", ""),
                         "facts": facts.facts()}
        if path == "/api/state":
            return 200, self.state()
        if path == "/api/gamehost":
            return 200, self.manager.host.status()
        if path == "/api/integration":
            return 200, diagnostics(self.manager, self.manager.changes)
        if path == "/api/integration/mock/state":
            return 200, {"mock": self.manager.mock_call("GET", "/mock/v1/state"),
                         "token_set": bool(self.manager.mock_token)}
        if path == "/api/errors":
            return 200, {"errors": self.errors.entries()}
        parts = path.strip("/").split("/")
        if len(parts) == 4 and parts[:2] == ["api", "plugins"] and parts[3] == "page":
            pid = parts[2]
            return 200, {"actions": self.manager.actions(pid), "panel": self.manager.panel(pid)}
        return 404, {"error": "not found"}

    def handle_post(self, path: str, body: dict):
        m = self.manager
        if path == "/api/rescan":
            return 200, m.scan()
        if path == "/api/connection":
            values = {}
            for key in ("type", "base_url", "player_id"):
                if key in body:
                    values[key] = str(body[key]).strip()
            if "timeout_seconds" in body:
                try:
                    values["timeout_seconds"] = max(1, min(120, float(body["timeout_seconds"])))
                except (TypeError, ValueError):
                    raise PluginRequestError("timeout must be a number of seconds", status=400)
            if values.get("type") and values["type"] not in CONNECTION_TYPES:
                raise PluginRequestError("unknown connection type", status=400)
            if body.get("token"):
                try:
                    values["token"] = check_token(str(body["token"]))
                except ConnectorError as exc:
                    raise PluginRequestError(str(exc), status=400)
            if "extra_header" in body:
                values["extra_header"] = str(body["extra_header"]).strip()
            if body.get("clear_token"):
                values["token"] = ""
            m.config.set_connection(values)
            return 200, m.reconnect()
        if path == "/api/game":
            values = {k: body[k] for k in ("version", "files_dir") if k in body}
            if "version" in values:
                try:
                    versioning.parse(str(values["version"]))
                except ValueError:
                    raise PluginRequestError("the game version must look like 5.4.2", status=400)
            if values.get("files_dir") and not Path(str(values["files_dir"])).expanduser().is_dir():
                raise PluginRequestError("that game files folder does not exist", status=400)
            m.config.set_game(values)
            m.scan()
            m.reconnect()
            return 200, {"game": m.config.game()}
        if path == "/api/reconnect":
            return 200, m.reconnect()
        if path == "/api/errors/clear":
            self.errors.clear()
            return 200, {"ok": True}
        if path == "/api/sandbox/action":
            return 200, self._sandbox_action(body)
        if path.startswith("/api/gamehost/"):
            return self._host_post(path[len("/api/gamehost/"):], body)
        if path.startswith("/api/integration/"):
            return self._integration_post(path[len("/api/integration/"):], body)
        if path == "/api/sandbox/authority":
            return 200, self._sandbox_authority_action(body)
        parts = path.strip("/").split("/")
        if len(parts) >= 4 and parts[:2] == ["api", "plugins"]:
            pid, verb = parts[2], parts[3]
            if verb == "enable" and len(parts) == 4:
                return 200, m.enable(pid)
            if verb == "disable" and len(parts) == 4:
                return 200, m.disable(pid)
            if verb == "reload" and len(parts) == 4:
                return 200, m.reload(pid)
            if verb == "settings" and len(parts) == 4:
                return 200, {"settings": m.update_settings(pid, body.get("values", {}))}
            if verb == "actions" and len(parts) == 5:
                before = m.changes.last_id()
                result = m.run_action(pid, parts[4], body.get("params", {}))
                # What happened to each change the action made (simulated, pending, confirmed, ...).
                return 200, {"result": result, "changes": m.changes.since(before)}
        return 404, {"error": "not found"}


def _make_handler(app: CanvasWebServer):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Canvas"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _host_ok(self) -> bool:
            # Refuse requests addressed to another host name (protects against DNS rebinding).
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return host in ("127.0.0.1", "localhost", "::1", str(app.host))

        def _key_ok(self) -> bool:
            if not app.access_key:
                return True
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie") or "")
            except Exception:
                return False
            morsel = cookies.get("canvas_key")
            return morsel is not None and hmac.compare_digest(morsel.value, app.access_key)

        def _accept_key_from_url(self) -> bool:
            """If the URL carries the right ?key=, store it in a cookie and redirect to /."""
            if not app.access_key:
                return False
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            given = (query.get("key") or [""])[0]
            if not given or not hmac.compare_digest(given, app.access_key):
                return False
            self.send_response(302)
            self.send_header("Set-Cookie", f"canvas_key={app.access_key}; Path=/; HttpOnly; SameSite=Strict")
            target = urllib.parse.urlparse(self.path).path
            self.send_header("Location", target if target in ("/", "/sandbox") else "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True

        def _send(self, status: int, payload, content_type="application/json"):
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden host"})
            if self._accept_key_from_url():
                return
            if not self._key_ok():
                return self._send(403, {"error": "missing access key"})
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html", "/sandbox", "/integration"):
                page = {"/sandbox": "sandbox.html", "/integration": "integration.html"}.get(path, "index.html")
                html = (STATIC_DIR / page).read_text(encoding="utf-8")
                html = html.replace("__CANVAS_SECRET__", app.session_secret)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path.startswith("/static/"):
                target = (STATIC_DIR / path[len("/static/"):]).resolve()
                if STATIC_DIR.resolve() not in target.parents or not target.is_file():
                    return self._send(404, {"error": "not found"})
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                return self._send(200, target.read_bytes(), ctype)
            try:
                status, payload = app.handle_get(path, urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
            except PluginRequestError as exc:
                status, payload = exc.status, {"error": str(exc)}
            except Exception as exc:
                app.errors.record("web", f"request {path} failed", exc=exc)
                status, payload = 500, {"error": f"internal error: {exc}"}
            self._send(status, payload)

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden host"})
            if not self._key_ok():
                return self._send(403, {"error": "missing access key"})
            if not hmac.compare_digest(self.headers.get("X-Canvas-Secret") or "", app.session_secret):
                return self._send(403, {"error": "missing or wrong session secret; reload the page"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0:
                    raise ValueError
            except ValueError:
                return self._send(400, {"error": "bad Content-Length"})
            if length > MAX_BODY:
                return self._send(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._send(400, {"error": "request body must be a JSON object"})
            path = urllib.parse.urlparse(self.path).path
            try:
                status, payload = app.handle_post(path, body)
            except PluginRequestError as exc:
                status, payload = exc.status, {"error": str(exc)}
            except Exception as exc:
                app.errors.record("web", f"request {path} failed", exc=exc)
                status, payload = 500, {"error": f"internal error: {exc}"}
            self._send(status, payload)

    return Handler
