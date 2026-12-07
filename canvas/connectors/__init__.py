"""Server connections. New connection types are added here and in make_connector()."""

from pathlib import Path

from .base import Connector, ConnectorError, MissingCapability
from .http_admin import HttpAdminConnector
from .sandbox import SandboxConnector

CONNECTION_TYPES = ("sandbox", "http_admin")


def make_connector(conn: dict, data_dir: Path) -> Connector:
    kind = conn.get("type", "sandbox")
    if kind == "sandbox":
        return SandboxConnector(data_dir / "sandbox" / "world.json")
    if kind == "http_admin":
        return HttpAdminConnector(conn.get("base_url", ""), conn.get("token", ""), conn.get("timeout_seconds", 10),
                                  conn.get("extra_header", ""))
    raise ConnectorError(f"unknown connection type '{kind}' (use one of: {', '.join(CONNECTION_TYPES)})", code="bad_config")


__all__ = ["Connector", "ConnectorError", "MissingCapability", "make_connector", "CONNECTION_TYPES"]
