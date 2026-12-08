"""The host runtime: the chosen game adapter, its session, compatibility, and the host API that
plugins get as ctx.host."""

import threading

from .. import versioning
from ..plugin_api import ActionError
from . import permissions
from .adapters import HOST_CAPABILITIES, default_adapters
from .lifecycle import CONNECTED, HostError, HostSession


class HostAccessError(ActionError):
    """A host API call was refused (permission, unavailable capability, or the game said no)."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code


class GameHost:
    def __init__(self, manager, platform):
        self.manager = manager
        self.platform = platform
        # Player data counts only from a real private server (the local sandbox is not one).
        self.adapters = default_adapters(lambda: set(manager.server_capabilities)
                                         if manager.connection_ok and manager.config.connection().get("type") == "http_admin"
                                         else set())
        self._sessions = {}
        self._lock = threading.RLock()

    # --- adapter and session ---

    @property
    def adapter(self):
        return self.adapters.get(self.manager.config.host().get("adapter")) or self.adapters["sppd"]

    def select(self, adapter_id: str):
        if adapter_id not in self.adapters:
            raise HostAccessError(f"no game adapter '{adapter_id}' (known: {', '.join(self.adapters)})", code="bad_request")
        self.manager.config.set_host_adapter(adapter_id)

    def session(self, adapter=None) -> HostSession:
        adapter = adapter or self.adapter
        with self._lock:
            if adapter.id not in self._sessions:
                self._sessions[adapter.id] = HostSession(self.platform, adapter)
            return self._sessions[adapter.id]

    def shutdown(self):
        for s in list(self._sessions.values()):
            s._drop_link()

    # --- capabilities and compatibility ---

    def installed_version(self, adapter=None):
        adapter = adapter or self.adapter
        try:
            return self.platform.package_version(adapter.package)
        except Exception:
            return None

    def capabilities(self, adapter=None) -> dict:
        adapter = adapter or self.adapter
        session = self.session(adapter)
        connected = session.state == CONNECTED
        caps = adapter.capabilities(self.platform, session.described if connected else None)
        live = adapter.integration.name if adapter.integration else None
        installed = self.installed_version(adapter) is not None
        for cap in caps.values():
            if not cap.supported:
                continue
            if live and cap.via == live:  # provided by the game itself: only while connected
                cap.available = connected
            elif cap.name == "game.version":
                cap.available = installed
            elif cap.name == "game.launch":
                cap.available = installed
            else:
                cap.available = True
        return caps

    def compatibility(self, adapter=None) -> dict:
        adapter = adapter or self.adapter
        version = self.installed_version(adapter)
        ok, text = adapter.version_supported(version)
        caps = self.capabilities(adapter)
        return {
            "adapter": adapter.id, "name": adapter.name, "package": adapter.package, "platform": self.platform.kind,
            "installed_version": version, "supported_versions": adapter.supported_versions,
            "version_supported": ok, "text": text,
            "integration": ({"name": adapter.integration.name, "description": adapter.integration.description}
                            if adapter.integration else None),
            "capabilities": [c.to_json() for c in caps.values()],
            "unavailable": [c.to_json() for c in caps.values() if not c.supported],
        }

    def plugin_problems(self, manifest: dict) -> list:
        """Why a plugin cannot run with the current game adapter (empty if it can)."""
        games = manifest.get("games") or {}
        required = manifest.get("requires_host") or []
        if not games and not required:
            return []
        adapter = self.adapter
        problems = []
        if not games:  # a capability-based plugin: any game, as long as the host supports its version
            version = self.installed_version(adapter)
            if version is not None and not adapter.version_supported(version)[0]:
                problems.append(f"the host does not support this game version: {adapter.version_supported(version)[1]}")
        else:
            if adapter.id not in games:
                return [f"made for {', '.join(games)}; the host is set to {adapter.id}"]
            version = self.installed_version(adapter)
            if version is None:
                problems.append(f"{adapter.name} is not installed")
            elif not versioning.satisfies(version, games[adapter.id]):
                problems.append(f"made for {adapter.id} {games[adapter.id]}; installed is {version}")
            else:
                ok, text = adapter.version_supported(version)
                if not ok:
                    problems.append(f"the host does not support this game version: {text}")
        caps = self.capabilities(adapter)
        missing = [c for c in required if not (c in caps and caps[c].supported)]
        if missing:
            problems.append(f"{adapter.name} does not offer: {', '.join(missing)}")
        return problems

    def status(self) -> dict:
        session = self.session()
        plugins = []
        with self.manager._lock:
            records = list(self.manager.records.values())
        for r in sorted(records, key=lambda r: r.id):
            declared = r.manifest.get("host_permissions") or []
            if declared:
                plugins.append({"id": r.id, "name": r.manifest.get("name", r.id), "state": r.state,
                                "permissions": permissions.describe(declared, self.manager.config.plugin_grants(r.id))})
        return {"adapters": [{"id": a.id, "name": a.name} for a in self.adapters.values()],
                "compatibility": self.compatibility(), "session": session.status(), "plugins": plugins}


class HostAccess:
    """ctx.host: what a plugin may do with the hosted game. Every call checks the plugin's
    permissions and whether the capability is available right now."""

    def __init__(self, host: GameHost, plugin_id: str, manifest: dict):
        self._host = host
        self._plugin = plugin_id
        self._declared = list(manifest.get("host_permissions") or [])

    def _allowed(self) -> set:
        return permissions.effective(self._declared, self._host.manager.config.plugin_grants(self._plugin))

    def can(self, permission: str) -> bool:
        return permission in self._allowed()

    def _need(self, permission: str):
        if permission not in self._declared:
            raise HostAccessError(f"plugin '{self._plugin}' did not declare the host permission '{permission}' "
                                  "in plugin.json", code="forbidden")
        if permission not in self._allowed():
            raise HostAccessError(f"'{permission}' ({permissions.PERMISSIONS[permission][1]}) has not been granted to "
                                  f"this plugin; grant it on the Diagnostics page", code="forbidden")
        cap = permissions.PERMISSIONS[permission][2]
        if cap:
            c = self._host.capabilities().get(cap)
            if c is None or not c.supported:
                raise HostAccessError(f"{self._host.adapter.name} does not offer {cap}: "
                                      f"{c.reason if c else 'unknown'}", code="unsupported")
            if not c.available and cap != "game.launch":
                raise HostAccessError(f"{HOST_CAPABILITIES[cap]} is not available right now: "
                                      f"{self._host.adapter.name} is not connected", code="not_connected")

    def _call(self, op, *args):
        try:
            return self._host.session().request(op, *args)
        except HostError as exc:
            raise HostAccessError(str(exc), code=exc.code)

    # --- information (game.info) ---

    def info(self) -> dict:
        self._need("game.info")
        h = self._host
        return {"adapter": h.adapter.id, "name": h.adapter.name, "installed_version": h.installed_version(),
                "session": h.session().state, "game": h.session().described,
                "integration": h.adapter.integration.name if h.adapter.integration else None}

    def capabilities(self) -> dict:
        """{capability: {supported, available, evidence, reason}} for the hosted game."""
        self._need("game.info")
        return {n: c.to_json() for n, c in self._host.capabilities().items()}

    # --- state, actions, events ---

    def state(self, *keys) -> dict:
        self._need("game.state.read")
        return self._call("read", list(keys) if keys else None)

    def set_state(self, key: str, value):
        self._need("game.state.write")
        result = self._call("write", key, value)
        self._host.manager.errors.info(self._plugin, f"host: set {key} = {value!r} in {self._host.adapter.name}")
        return result

    def run(self, action: str, **args):
        self._need("game.actions")
        return self._call("act", action, args)

    def events(self, since: int = 0) -> dict:
        self._need("game.events")
        return self._call("events", int(since))

    # --- lifecycle ---

    def launch(self) -> dict:
        self._need("game.lifecycle")
        try:
            return self._host.session().launch()
        except HostError as exc:
            raise HostAccessError(str(exc), code=exc.code)

    def close(self) -> dict:
        """Close the game if its integration can; otherwise disconnect and leave it running
        (check capabilities()["game.close"] to know which)."""
        self._need("game.lifecycle")
        return self._host.session().close()

    def disconnect(self) -> dict:
        self._need("game.lifecycle")
        return self._host.session().disconnect()

    def attach(self) -> dict:
        """Reconnect to the game if it is still running."""
        self._need("game.lifecycle")
        try:
            return self._host.session().attach()
        except HostError as exc:
            raise HostAccessError(str(exc), code=exc.code)

    def restart(self) -> dict:
        self._need("game.lifecycle")
        try:
            return self._host.session().restart()
        except HostError as exc:
            raise HostAccessError(str(exc), code=exc.code)
