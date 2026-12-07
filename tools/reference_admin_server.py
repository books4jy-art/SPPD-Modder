#!/usr/bin/env python3
"""Reference implementation of the Canvas admin API (docs/ADMIN_API.md).

It serves the sandbox practice data over HTTP, exactly as a real private server would serve its
own data. Use it to:
  * try Canvas's "Private server admin API" connection type without a game server, and
  * see a complete, working example when adding the admin API to a private server.

Run from the PhoneDestroyerCanvas folder:
    python tools/reference_admin_server.py --token change-me
Then in Canvas choose Connection -> Private server admin API, address http://127.0.0.1:8780,
and the same token.
"""

import argparse
import hmac
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from canvas import ADMIN_API_VERSION  # noqa: E402
from canvas.sandbox_store import OpError, SandboxStore  # noqa: E402

STATUS_FOR_CODE = {"bad_request": 400, "unauthorized": 401, "not_found": 404, "unknown_op": 404}


def make_server(store: SandboxStore, token: str, host="127.0.0.1", port=8780) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            sys.stderr.write("[admin-api] " + (fmt % args) + "\n")

        def _reply(self, status, payload):
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, code, message):
            self._reply(STATUS_FOR_CODE.get(code, 500), {"ok": False, "error": {"code": code, "message": message}})

        def _authorised(self):
            sent = self.headers.get("Authorization", "")
            expected = "Bearer " + token
            if not token or not hmac.compare_digest(sent.encode(), expected.encode()):
                self._error("unauthorized", "missing or wrong admin token")
                return False
            return True

        def do_GET(self):
            if self.path != "/admin/v1/capabilities":
                return self._error("not_found", "no such path")
            if not self._authorised():
                return
            self._reply(200, {"ok": True, "result": {
                "admin_api_version": ADMIN_API_VERSION,
                "server": store.call("server.info", {}),
                "capabilities": store.capabilities(),
            }})

        def do_POST(self):
            prefix = "/admin/v1/op/"
            if not self.path.startswith(prefix):
                return self._error("not_found", "no such path")
            if not self._authorised():
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                params = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._error("bad_request", "body must be JSON")
            try:
                result = store.call(self.path[len(prefix):], params)
            except OpError as exc:
                return self._error(exc.code, str(exc))
            self._reply(200, {"ok": True, "result": result})

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--token", required=True, help="admin token clients must send")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--world", default=str(ROOT / "data" / "reference_server" / "world.json"),
                        help="JSON file holding the practice data")
    args = parser.parse_args()
    store = SandboxStore(Path(args.world))
    server = make_server(store, args.token, port=args.port)
    print(f"Reference admin API on http://127.0.0.1:{args.port}  (data: {args.world})  Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
