"""Connection to the local practice server (no game or network needed)."""

from pathlib import Path

from .. import ADMIN_API_VERSION
from ..sandbox_store import OpError, SandboxStore
from .base import Connector, ConnectorError


class SandboxConnector(Connector):
    type_name = "sandbox"

    def __init__(self, world_path: Path):
        self.world_path = world_path
        self.store = None

    def connect(self) -> dict:
        try:
            self.store = SandboxStore(self.world_path)
        except (OSError, ValueError) as exc:
            raise ConnectorError(f"could not open the sandbox file {self.world_path}: {exc}")
        return {
            "server": self.store.call("server.info", {}),
            "admin_api_version": ADMIN_API_VERSION,
            "capabilities": self.store.capabilities(),
        }

    def call(self, op: str, params: dict):
        if self.store is None:
            raise ConnectorError("not connected")
        try:
            return self.store.call(op, params)
        except OpError as exc:
            raise ConnectorError(str(exc), code=exc.code)

    def describe(self) -> str:
        return f"Sandbox ({self.world_path})"
