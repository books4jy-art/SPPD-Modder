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
from .connectors import CONNECTION_TYPES
from .plugin_manager import PluginRequestError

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

    def handle_get(self, path: str):
        if path == "/api/state":
            return 200, self.state()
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
                values["token"] = str(body["token"])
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
                return 200, {"result": m.run_action(pid, parts[4], body.get("params", {}))}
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
            self.send_header("Location", "/")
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
            if path in ("/", "/index.html"):
                html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("__CANVAS_SECRET__", app.session_secret)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path.startswith("/static/"):
                target = (STATIC_DIR / path[len("/static/"):]).resolve()
                if STATIC_DIR.resolve() not in target.parents or not target.is_file():
                    return self._send(404, {"error": "not found"})
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                return self._send(200, target.read_bytes(), ctype)
            try:
                status, payload = app.handle_get(path)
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
            if self.headers.get("X-Canvas-Secret") != app.session_secret:
                return self._send(403, {"error": "missing or wrong session secret; reload the page"})
            length = int(self.headers.get("Content-Length") or 0)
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
