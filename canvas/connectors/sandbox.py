"""Connection to the local SPPD sandbox (no game or network needed).

Requests go through the sandbox's own token authority (canvas/sandbox_authority.py), so plugins
meet the same permissions and limits they would meet with an operator's tester token on a real
server. The first time, a tester identity with full sandbox access is created automatically.
"""

from pathlib import Path

from .. import ADMIN_API_VERSION
from ..sandbox_authority import AccessDenied, SandboxAuthority
from ..sandbox_store import DEFAULT_PLAYER, OpError, get_store
from .base import Connector, ConnectorError


class SandboxConnector(Connector):
    type_name = "sandbox"

    def __init__(self, world_path: Path):
        self.world_path = Path(world_path)
        self.authority = SandboxAuthority(self.world_path.parent)
        self.store = None
        self.access = None

    def connect(self) -> dict:
        try:
            self.store = get_store(self.world_path)
        except (OSError, ValueError) as exc:
            raise ConnectorError(f"could not open the sandbox file {self.world_path}: {exc}")
        try:
            self.authority.ensure_default(DEFAULT_PLAYER)
            self.access = self.authority.identify(self.authority.credentials().get("token", ""))
        except AccessDenied as exc:
            raise ConnectorError(str(exc), code=exc.code)
        return {
            "server": self.store.call("server.info", {}),
            "admin_api_version": ADMIN_API_VERSION,
            "capabilities": sorted(op for op in self.store.capabilities() if op in self.access["ops"]),
            "access": self.authority.describe(self.access),
        }

    def call(self, op: str, params: dict):
        if self.store is None or self.access is None:
            raise ConnectorError("not connected")
        params = params or {}
        who = self.access["name"]
        try:
            # Re-check the token on every call, so revoking it takes effect at once.
            self.access = self.authority.identify(self.authority.credentials().get("token", ""))
            energy = None
            if op == "player.energy.set" and isinstance(params.get("player_id"), str):
                try:
                    energy = self.store.call("player.energy.get", {"player_id": params["player_id"]})
                except OpError:
                    energy = None
            self.authority.authorize(self.access, op, params, energy)
            result = self.store.call(op, params)
        except AccessDenied as exc:
            self.authority.log(who, op, params, False, str(exc))
            raise ConnectorError(str(exc), code=exc.code)
        except OpError as exc:
            self.authority.log(who, op, params, False, str(exc))
            raise ConnectorError(str(exc), code=exc.code)
        self.authority.log(who, op, params, True)
        return result

    def describe(self) -> str:
        return "SPPD Sandbox (local, isolated)"
