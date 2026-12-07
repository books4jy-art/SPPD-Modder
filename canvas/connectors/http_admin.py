"""Connection to a private server that implements the admin API in docs/ADMIN_API.md."""

import json
import urllib.error
import urllib.parse
import urllib.request

from .. import ADMIN_API_VERSION
from .base import Connector, ConnectorError

# This tool is for privately operated servers only. These are the publisher's own domains; the
# connector refuses to send admin requests to them.
BLOCKED_HOST_SUFFIXES = ("ubi.com", "ubisoft.com", "ubisoftconnect.com", "ubisoft.org")


def check_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConnectorError(f"'{base_url}' is not a valid http:// or https:// address", code="bad_config")
    host = parsed.hostname.lower().rstrip(".")
    for suffix in BLOCKED_HOST_SUFFIXES:
        if host == suffix or host.endswith("." + suffix):
            raise ConnectorError(
                f"'{host}' belongs to the official game services. Canvas only connects to private servers.",
                code="blocked_host",
            )
    return base_url.rstrip("/")


SANDBOX_TOKEN_PREFIX = "sbx_"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def check_token(token: str, extra_header: str = "") -> str:
    """Refuses local sandbox tokens and tokens that cannot be sent safely in a header."""
    token = (token or "").strip()
    if token.startswith(SANDBOX_TOKEN_PREFIX) or SANDBOX_TOKEN_PREFIX in (extra_header or ""):
        raise ConnectorError(
            "this is a local sandbox token (it starts with 'sbx_'). It only works in SPPD Modder's own "
            "sandbox and is never sent to a server. Ask the server's operator for a tester token.",
            code="sandbox_token")
    if any(ord(c) < 33 or ord(c) == 127 for c in token):
        raise ConnectorError("the token contains spaces or control characters", code="bad_config")
    return token


class HttpAdminConnector(Connector):
    type_name = "http_admin"

    def __init__(self, base_url: str, token: str, timeout: float = 10, extra_header: str = ""):
        self.base_url = check_base_url(base_url)
        self.token = check_token(token, extra_header)
        self.timeout = float(timeout or 10)
        self.extra_header = None
        if extra_header:
            name, sep, value = extra_header.partition(":")
            if not sep or not name.strip() or any(c in extra_header for c in "\r\n"):
                raise ConnectorError("the extra header must look like  Name: value", code="bad_config")
            self.extra_header = (name.strip(), value.strip())

    def _request(self, method: str, path: str, body=None, token=None):
        return self._request_full(method, path, body, token)[0]

    def _request_full(self, method: str, path: str, body=None, token=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        token = self.token if token is None else token
        if token:
            req.add_header("Authorization", "Bearer " + token)
        if self.extra_header:
            req.add_header(*self.extra_header)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            payload = _decode(raw)
            if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                err = payload["error"]
                journal = payload.get("journal") if isinstance(payload.get("journal"), list) else []
                raise ConnectorError(str(err.get("message", "server error")), code=str(err.get("code", "server_error")),
                                     journal=[str(x) for x in journal])
            if exc.code in (401, 403):
                raise ConnectorError("the server refused the admin token", code="unauthorized")
            if exc.code == 404:
                raise ConnectorError(f"{path} was not found: the server may not have the admin API", code="not_found")
            raise ConnectorError(f"server answered HTTP {exc.code}", code="server_error")
        except urllib.error.URLError as exc:
            raise ConnectorError(f"could not reach {self.base_url}: {exc.reason}")
        except (TimeoutError, OSError) as exc:
            raise ConnectorError(f"could not reach {self.base_url}: {exc}")
        payload = _decode(raw)
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ConnectorError("the server's answer is not in the admin API format", code="bad_response")
        journal = payload.get("journal") if isinstance(payload.get("journal"), list) else []
        return payload.get("result"), {"journal": [str(x) for x in journal]}

    def connect(self) -> dict:
        info = self._request("GET", "/admin/v1/capabilities")
        if not isinstance(info, dict) or not isinstance(info.get("capabilities"), list):
            raise ConnectorError("capabilities answer is missing the 'capabilities' list", code="bad_response")
        version = info.get("admin_api_version")
        if version != ADMIN_API_VERSION:
            raise ConnectorError(
                f"server speaks admin API version {version}, Canvas needs version {ADMIN_API_VERSION}",
                code="incompatible_server",
            )
        info.setdefault("server", {})
        return info

    def call(self, op: str, params: dict):
        return self._request("POST", "/admin/v1/op/" + urllib.parse.quote(op, safe="."), params or {})

    def call_with_meta(self, op: str, params: dict):
        return self._request_full("POST", "/admin/v1/op/" + urllib.parse.quote(op, safe="."), params or {})

    def is_loopback(self) -> bool:
        host = (urllib.parse.urlparse(self.base_url).hostname or "").lower()
        return host in LOOPBACK_HOSTS

    def mock_request(self, method: str, path: str, body=None, token: str = ""):
        """A request to the MOCK environment's control API (server-extension/sppdps/mock-env).
        Only for a server on this computer, and only under /mock/v1/: Canvas never sends this to
        a real server. The caller checks that the server said it is a mock."""
        if not self.is_loopback():
            raise ConnectorError("mock controls only work with a mock server on this computer", code="forbidden")
        if not path.startswith("/mock/v1/") or ".." in path:
            raise ConnectorError("not a mock control path", code="bad_request")
        if not token.startswith("mock_"):
            raise ConnectorError("enter the mock control token (it starts with 'mock_'; the mock server prints it)",
                                 code="unauthorized")
        return self._request(method, path, body, token=token)

    def describe(self) -> str:
        return f"Private server admin API ({self.base_url})"


def _decode(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        return None
