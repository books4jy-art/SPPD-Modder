"""The central mod manager: finds plugins, checks them, switches them on and off, and keeps
each plugin's failures away from the rest of the application."""

import importlib.util
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from . import FRAMEWORK_VERSION, PLUGIN_API_VERSION, fields, integration, versioning
from .host import permissions
from .isolation import policy as isolation_policy
from .isolation.runner import IsolatedPlugin, PluginCrashed, available as isolation_available
from .connectors import ConnectorError, make_connector
from .plugin_api import ActionError, CanvasPlugin, PluginContext

PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")

# Plugin states shown in the interface.
INVALID = "invalid"            # plugin.json is missing or wrong; cannot be loaded
INCOMPATIBLE = "incompatible"  # needs another framework version or server operations it lacks
DISABLED = "disabled"
ENABLED = "enabled"
ERROR = "error"                # failed while starting; switched off


class PluginRecord:
    def __init__(self, folder: Path):
        self.folder = folder
        self.id = folder.name
        self.manifest = {}
        self.state = DISABLED
        self.problems = []           # reasons the plugin cannot be loaded at all
        self.missing_capabilities = []
        self.instance = None
        self.module_name = None
        self.last_error = ""
        self.runtime = {"mode": "inprocess"}  # how it runs now (see PluginManager._runtime_for)

    def to_json(self, wanted: bool, settings: dict) -> dict:
        m = self.manifest
        return {
            "id": self.id,
            "name": m.get("name", self.id),
            "version": m.get("version", "?"),
            "author": m.get("author", ""),
            "description": m.get("description", ""),
            "state": self.state,
            "wanted": wanted,
            "problems": list(self.problems),
            "missing_capabilities": list(self.missing_capabilities),
            "game_versions": list(m.get("game_versions", [])),
            "requires_capabilities": list(m.get("requires_capabilities", [])),
            "optional_capabilities": list(m.get("optional_capabilities", [])),
            "settings_schema": list(m.get("settings", [])),
            "settings": settings,
            "last_error": self.last_error,
            "runtime": (self.instance.status() if hasattr(self.instance, "status") else dict(self.runtime)),
        }


def validate_manifest(manifest, folder_name: str) -> list:
    if not isinstance(manifest, dict):
        return ["plugin.json must contain a JSON object"]
    problems = []
    pid = manifest.get("id")
    if not isinstance(pid, str) or not PLUGIN_ID_RE.match(pid):
        problems.append("'id' must be lowercase letters, digits and _ (starting with a letter)")
    elif pid != folder_name:
        problems.append(f"'id' is '{pid}' but the folder is named '{folder_name}'; they must match")
    for key in ("name", "version"):
        if not isinstance(manifest.get(key), str) or not manifest.get(key):
            problems.append(f"'{key}' is required")
    if isinstance(manifest.get("version"), str):
        try:
            versioning.parse(manifest["version"])
        except ValueError:
            problems.append("'version' must look like 1.0.0")
    if not isinstance(manifest.get("api_version"), int):
        problems.append("'api_version' is required (a whole number)")
    entry = manifest.get("entry", "plugin.py")
    if not isinstance(entry, str) or not entry.endswith(".py") or "/" in entry or "\\" in entry or entry.startswith("."):
        problems.append("'entry' must be a .py file name inside the plugin folder")
    if "framework" in manifest:
        try:
            versioning.satisfies(FRAMEWORK_VERSION, manifest["framework"])
        except ValueError as exc:
            problems.append(f"'framework': {exc}")
    game_versions = manifest.get("game_versions", [])
    if not isinstance(game_versions, list) or not all(isinstance(v, str) for v in game_versions):
        problems.append("'game_versions' must be a list such as [\"5.4.2\"] or [\">=5.4.0, <5.5\"]")
    else:
        for spec in game_versions:
            try:
                versioning.satisfies("0.0.0", spec if spec[:1] in "<>=" else "==" + spec)
            except ValueError as exc:
                problems.append(f"'game_versions': {exc}")
    for key in ("requires_capabilities", "optional_capabilities"):
        value = manifest.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            problems.append(f"'{key}' must be a list of operation names")
    problems += permissions.check_declared(manifest.get("host_permissions", []))
    games = manifest.get("games", {})
    if not isinstance(games, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in games.items()):
        problems.append("'games' must map game adapter ids to versions, e.g. {\"testgame\": \">=1.0.0\"}")
    else:
        for spec in games.values():
            try:
                versioning.satisfies("0.0.0", spec)
            except ValueError as exc:
                problems.append(f"'games': {exc}")
    required = manifest.get("requires_host", [])
    if not isinstance(required, list) or not all(isinstance(v, str) for v in required):
        problems.append("'requires_host' must be a list of host capabilities")
    if manifest.get("isolation", "any") not in ("any", "process"):
        problems.append("'isolation' must be \"process\" (always run in its own process) or \"any\"")
    limits = manifest.get("limits", {})
    if not isinstance(limits, dict) or not all(k in isolation_policy.DEFAULT_LIMITS and isinstance(v, (int, float))
                                               and not isinstance(v, bool) and v > 0 for k, v in limits.items()):
        problems.append("'limits' may only set positive numbers for: " + ", ".join(isolation_policy.DEFAULT_LIMITS))
    network = manifest.get("network", [])
    if not isinstance(network, list) or not all(isinstance(v, str) and ":" in v for v in network):
        problems.append("'network' must be a list of \"host:port\" addresses the plugin may connect to directly")
    problems += fields.check_fields(manifest.get("settings", []), "settings")
    return problems


class PluginManager:
    def __init__(self, plugins_dir: Path, data_dir: Path, config, errors, host_platform=None):
        self.plugins_dir = plugins_dir
        self.data_dir = data_dir
        self.config = config
        self.errors = errors
        self.records = {}
        self._lock = threading.RLock()
        self.connector = None
        self.connection_ok = False
        self.connection_error = ""
        self.server_info = {}
        self.server_capabilities = set()
        self.server_access = {}
        # Changes made through server_call, with how far Canvas could confirm them.
        self.changes = integration.ChangeTracker()
        # The mock environment's control token (kept in memory only, never saved).
        self.mock_token = ""
        # The game host (canvas/host): game adapters, sessions and ctx.host for plugins.
        from .host.platforms import DesktopPlatform
        from .host.runtime import GameHost
        self.host = GameHost(self, host_platform or DesktopPlatform())

    # Startup and shutdown -------------------------------------------------------------------

    def start(self):
        if self.config.load_problem:
            self.errors.record("config", self.config.load_problem, level="warning")
        self.scan()
        self.reconnect()

    def shutdown(self):
        with self._lock:
            for record in self.records.values():
                if record.state == ENABLED:
                    self._stop(record, reason="shutdown")
            if self.connector:
                self.connector.close()
            self.host.shutdown()

    # Discovery ------------------------------------------------------------------------------

    def scan(self) -> dict:
        """Look for plugin folders. New plugins appear without restarting the application."""
        with self._lock:
            self.plugins_dir.mkdir(parents=True, exist_ok=True)
            found = set()
            for folder in sorted(p for p in self.plugins_dir.iterdir() if p.is_dir()):
                if folder.name.startswith((".", "_")) or folder.name == "__pycache__":
                    continue  # "_template" and similar folders are ignored on purpose
                found.add(folder.name)
                record = self.records.get(folder.name)
                if record is None:
                    record = PluginRecord(folder)
                    self.records[folder.name] = record
                if record.state != ENABLED:
                    self._read_manifest(record)
            for gone in set(self.records) - found:
                record = self.records.pop(gone)
                if record.state == ENABLED:
                    self._stop(record, reason="folder removed")
                self.errors.record("manager", f"plugin folder '{gone}' disappeared", level="warning")
            self._evaluate_all()
            return {"plugins": len(self.records)}

    def _read_manifest(self, record: PluginRecord):
        record.problems = []
        path = record.folder / "plugin.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            record.manifest, record.problems, record.state = {}, ["plugin.json is missing"], INVALID
            return
        except (OSError, ValueError) as exc:
            record.manifest, record.problems, record.state = {}, [f"plugin.json could not be read: {exc}"], INVALID
            return
        record.manifest = manifest if isinstance(manifest, dict) else {}
        record.problems = validate_manifest(manifest, record.folder.name)
        if not record.problems and not (record.folder / manifest.get("entry", "plugin.py")).is_file():
            record.problems.append(f"entry file {manifest.get('entry', 'plugin.py')} is missing")
        record.state = INVALID if record.problems else DISABLED

    # Compatibility --------------------------------------------------------------------------

    def _compat_problems(self, record: PluginRecord) -> list:
        m = record.manifest
        problems = []
        if m.get("api_version") != PLUGIN_API_VERSION:
            problems.append(
                f"written for plugin API {m.get('api_version')}, this Canvas provides API {PLUGIN_API_VERSION}"
            )
        spec = m.get("framework", "")
        if spec and not versioning.satisfies(FRAMEWORK_VERSION, spec):
            problems.append(f"needs Canvas {spec}, this is Canvas {FRAMEWORK_VERSION}")
        game_versions = m.get("game_versions", [])
        game_version = self.config.game().get("version", "")
        if game_versions:
            try:
                ok = any(versioning.satisfies(game_version, s if s[:1] in "<>=" else "==" + s) for s in game_versions)
            except ValueError:
                ok = False
            if not ok:
                problems.append(
                    f"made for game version {' or '.join(game_versions)}; Canvas is set to game version {game_version or '(none)'}"
                )
        problems += self.host.plugin_problems(m)
        required = m.get("requires_capabilities", [])
        record.missing_capabilities = sorted(set(required) - self.server_capabilities)
        if required and not self.connection_ok:
            problems.append("needs a server connection, and Canvas is not connected")
        elif record.missing_capabilities:
            problems.append("the server does not provide: " + ", ".join(record.missing_capabilities))
        return problems

    def _evaluate_all(self):
        """Re-check every plugin and start/stop them so the actual state follows the user's wishes."""
        for record in self.records.values():
            if record.state == INVALID:
                continue
            wanted = self.config.plugin_entry(record.id)["enabled"]
            problems = self._compat_problems(record)
            if problems:
                if record.state == ENABLED:
                    self._stop(record, reason="no longer compatible")
                record.state = INCOMPATIBLE
                record.problems = problems
                continue
            record.problems = []
            if record.state == INCOMPATIBLE:
                record.state = DISABLED
            if wanted and record.state in (DISABLED,):
                self._start(record)
            elif record.state == ENABLED:
                self._notify(record, "on_connection_changed")

    # Enable / disable -----------------------------------------------------------------------

    def enable(self, plugin_id: str) -> dict:
        with self._lock:
            record = self._get(plugin_id)
            if record.state == ENABLED:
                return {"state": ENABLED}
            if record.state == INVALID:
                raise PluginRequestError("this plugin cannot be loaded: " + "; ".join(record.problems))
            problems = self._compat_problems(record)
            if problems:
                record.state, record.problems = INCOMPATIBLE, problems
                raise PluginRequestError("this plugin is not compatible: " + "; ".join(problems))
            self.config.set_plugin_enabled(plugin_id, True)
            if not self._start(record):
                self.config.set_plugin_enabled(plugin_id, False)
                raise PluginRequestError(f"the plugin failed to start: {record.last_error}")
            return {"state": record.state}

    def disable(self, plugin_id: str) -> dict:
        with self._lock:
            record = self._get(plugin_id)
            self.config.set_plugin_enabled(plugin_id, False)
            if record.state == ENABLED:
                self._stop(record, reason="switched off")
            if record.state == ERROR:
                record.state = DISABLED
            return {"state": record.state}

    def reload(self, plugin_id: str) -> dict:
        """Re-read the plugin's files from disk (use after editing a plugin)."""
        with self._lock:
            record = self._get(plugin_id)
            was_on = record.state == ENABLED
            if was_on:
                self._stop(record, reason="reload")
            self._read_manifest(record)
            self._evaluate_all()
            if was_on and record.state == DISABLED:
                self._start(record)
            return {"state": record.state}

    def _start(self, record: PluginRecord) -> bool:
        entry = self.config.plugin_entry(record.id)
        schema = record.manifest.get("settings", [])
        try:
            settings = fields.apply(schema, {}, base=entry["settings"])
        except ValueError:
            settings = fields.defaults(schema)
        instance = None
        try:
            data_dir = self.data_dir / "plugins" / record.id
            data_dir.mkdir(parents=True, exist_ok=True)
            ctx = PluginContext(self, record.id, record.manifest, data_dir, settings)
            record.runtime = self._runtime_for(record)
            if record.runtime["mode"] == "process":
                instance = IsolatedPlugin(ctx, record.folder, record.manifest.get("limits") or {}, self.errors)
                instance.start()
            else:
                instance = self._load_class(record)(ctx)
            instance.on_enable()
        except Exception as exc:  # a plugin must never take the application down
            if hasattr(instance, "shutdown"):
                instance.shutdown()
            record.instance = None
            record.state = ERROR
            record.last_error = f"{type(exc).__name__}: {exc}"
            self.errors.record(record.id, f"failed to start: {record.last_error}", exc=exc)
            self.config.set_plugin_enabled(record.id, False)
            return False
        record.instance = instance
        record.state = ENABLED
        record.last_error = ""
        self.errors.info(record.id, "enabled")
        return True

    def _stop(self, record: PluginRecord, reason: str):
        instance, record.instance = record.instance, None
        record.state = DISABLED
        if instance is not None:
            try:
                instance.on_disable()
            except Exception as exc:
                self.errors.record(record.id, f"error while stopping ({reason})", exc=exc)
            if hasattr(instance, "shutdown"):
                instance.shutdown()
        if record.module_name:
            sys.modules.pop(record.module_name, None)
        self.errors.info(record.id, f"disabled ({reason})")

    def _runtime_for(self, record: PluginRecord) -> dict:
        """In-process or in its own worker process: the global setting (or CANVAS_PLUGIN_ISOLATION),
        and "isolation": "process" in a manifest always asks for a process."""
        wanted = os.environ.get("CANVAS_PLUGIN_ISOLATION") or self.config.plugin_isolation()
        if record.manifest.get("isolation") == "process":
            wanted = "process"
        if wanted != "process":
            return {"mode": "inprocess"}
        ok, why = isolation_available()
        if not ok:
            self.errors.record(record.id, f"runs in the app's process: process isolation is not available ({why})",
                               level="warning")
            return {"mode": "inprocess", "note": f"process isolation unavailable: {why}"}
        return {"mode": "process"}

    def _crash_check(self, record: PluginRecord, exc: Exception):
        """After a failed call: a plugin process that crashed too often is switched off."""
        if isinstance(exc, PluginCrashed) and exc.final and record.state == ENABLED:
            instance, record.instance = record.instance, None
            if hasattr(instance, "shutdown"):
                instance.shutdown()
            record.state = ERROR
            record.last_error = str(exc)

    def _load_class(self, record: PluginRecord):
        entry = record.folder / record.manifest.get("entry", "plugin.py")
        # A fresh module name each time, so edits are picked up without restarting.
        record.module_name = f"canvas_plugin_{record.id}_{id(object())}"
        spec = importlib.util.spec_from_file_location(
            record.module_name, entry, submodule_search_locations=[str(record.folder)]
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[record.module_name] = module
        spec.loader.exec_module(module)
        cls_name = record.manifest.get("class", "Plugin")
        cls = getattr(module, cls_name, None)
        if not (isinstance(cls, type) and issubclass(cls, CanvasPlugin)):
            raise TypeError(f"{entry.name} must define a class '{cls_name}' based on CanvasPlugin")
        return cls

    def _notify(self, record: PluginRecord, method: str, *args):
        try:
            getattr(record.instance, method)(*args)
        except Exception as exc:
            self.errors.record(record.id, f"error in {method}", exc=exc)
            self._crash_check(record, exc)

    # Settings -------------------------------------------------------------------------------

    def update_settings(self, plugin_id: str, values: dict) -> dict:
        with self._lock:
            record = self._get(plugin_id)
            if record.state == INVALID:
                raise PluginRequestError("this plugin cannot be loaded, so its settings cannot be changed")
            schema = record.manifest.get("settings", [])
            old = self._current_settings(record)
            try:
                new = fields.apply(schema, values, base=old)
            except ValueError as exc:
                raise PluginRequestError(str(exc))
            self.config.set_plugin_settings(plugin_id, new)
            if record.state == ENABLED:
                record.instance.ctx.settings.clear()
                record.instance.ctx.settings.update(new)
                self._notify(record, "on_settings_changed", old, dict(new))
            return new

    def _current_settings(self, record: PluginRecord) -> dict:
        schema = record.manifest.get("settings", [])
        stored = self.config.plugin_entry(record.id)["settings"]
        try:
            return fields.apply(schema, {}, base=stored)
        except ValueError:
            return fields.defaults(schema)

    # Actions and panels ---------------------------------------------------------------------

    def actions(self, plugin_id: str) -> list:
        record = self._get(plugin_id)
        if record.state != ENABLED:
            return []
        try:
            actions = record.instance.actions() or []
            for action in actions:
                problems = fields.check_fields(action.get("params", []), f"action {action.get('id')}")
                if problems:
                    raise ValueError("; ".join(problems))
            return actions
        except Exception as exc:
            self.errors.record(plugin_id, "error listing actions", exc=exc)
            self._crash_check(record, exc)
            return []

    def run_action(self, plugin_id: str, action_id: str, params: dict):
        record = self._get(plugin_id)
        if record.state != ENABLED:
            raise PluginRequestError("switch the plugin on first")
        action = next((a for a in self.actions(plugin_id) if a.get("id") == action_id), None)
        if action is None:
            raise PluginRequestError(f"unknown action '{action_id}'")
        try:
            clean = fields.apply(action.get("params", []), params or {})
        except ValueError as exc:
            raise PluginRequestError(str(exc))
        try:
            return record.instance.run_action(action_id, clean)
        except (ActionError, ConnectorError) as exc:
            raise PluginRequestError(str(exc))
        except Exception as exc:
            self.errors.record(plugin_id, f"action '{action_id}' crashed: {exc}", exc=exc)
            self._crash_check(record, exc)
            raise PluginRequestError(f"the action crashed ({type(exc).__name__}: {exc}); see the error log")

    def panel(self, plugin_id: str) -> list:
        record = self._get(plugin_id)
        if record.state != ENABLED:
            return []
        try:
            return record.instance.panel() or []
        except ConnectorError as exc:
            return [{"type": "notice", "level": "error", "text": f"Server error: {exc}"}]
        except Exception as exc:
            self.errors.record(plugin_id, "error drawing the plugin page", exc=exc)
            self._crash_check(record, exc)
            return [{"type": "notice", "level": "error", "text": f"The plugin page failed: {exc}"}]

    # Server connection ----------------------------------------------------------------------

    def reconnect(self) -> dict:
        with self._lock:
            if self.connector:
                try:
                    self.connector.close()
                except Exception:
                    pass
            self.connector = None
            self.connection_ok = False
            self.server_info = {}
            self.server_capabilities = set()
            self.server_access = {}
            try:
                connector = make_connector(self.config.connection(), self.data_dir)
                info = connector.connect()
                self.connector = connector
                self.server_info = info.get("server", {})
                self.server_capabilities = set(info.get("capabilities", []))
                access = info.get("access")
                self.server_access = access if isinstance(access, dict) else {}
                self.connection_ok = True
                self.connection_error = ""
                self._note_data_source()
                server_game = str(self.server_info.get("game_version", "") or "")
                ours = self.config.game().get("version", "")
                if server_game and ours and server_game != ours and self.server_info.get("mock") is not True:
                    self.errors.record(
                        "connection",
                        f"the server reports game version {server_game} but Canvas is set to {ours}; "
                        "change it under Game settings if the server is right",
                        level="warning",
                    )
                allowed = self.server_access.get("players")
                player_id = self.config.connection().get("player_id", "")
                if (self.config.connection().get("type", "sandbox") == "sandbox" and isinstance(allowed, list)
                        and allowed and player_id not in allowed):
                    # Local sandbox: configure the plugins' test player from the sandbox token.
                    player_id = str(allowed[0])
                    self.config.set_connection({"player_id": player_id})
                    self.errors.info("connection", f"sandbox test player set to {player_id}")
                if self.server_access.get("role") == "tester" and isinstance(allowed, list) and player_id not in allowed:
                    self.errors.record(
                        "connection",
                        f"this tester token only works for: {', '.join(map(str, allowed)) or 'no players'}; "
                        f"set the test player under Connection",
                        level="warning",
                    )
                self.errors.info("connection", f"connected: {connector.describe()}")
            except ConnectorError as exc:
                self.connection_error = str(exc)
                self.errors.record("connection", f"could not connect: {exc}", level="warning")
            except Exception as exc:
                self.connection_error = f"{type(exc).__name__}: {exc}"
                self.errors.record("connection", "unexpected error while connecting", exc=exc)
            self._evaluate_all()
            return self.connection_status()

    def _note_data_source(self):
        """Optional server.info fields from the SPPDPS extension (docs/ADMIN_API.md): say plainly
        whether changes reach the game."""
        source = self.server_info.get("data_source")
        if self.server_info.get("mock") is True:
            self.errors.record("connection", "connected to the SPPD Modder MOCK environment: fictional accounts on this "
                                             "computer, not a game server. Nothing here reaches Phone Destroyer.",
                               level="warning")
            return
        if source == "standalone":
            self.errors.record(
                "connection",
                "this server keeps Canvas data in its own file (standalone): the game does not see "
                "changes made here. The server's operator can connect it to real player records with the bridge.",
                level="warning",
            )
        elif source == "bridge":
            mode = self.server_info.get("bridge_mode", "")
            if mode == "read_only":
                self.errors.record("connection", "the server's bridge is read-only: plugins can read real player "
                                               "records but not change them", level="warning")
            elif mode == "dry_run":
                self.errors.record("connection", "the server's bridge is in dry-run mode: changes are shown "
                                                 "but not saved", level="warning")
            else:
                self.errors.record("connection", "connected to the server's real player records through the bridge "
                                               "(every change is journalled on the server)", level="info")

    def connection_status(self) -> dict:
        conn = self.config.connection()
        return {
            "game": self.config.game(),
            "ok": self.connection_ok,
            "error": self.connection_error,
            "description": self.connector.describe() if self.connector else "",
            "server": self.server_info,
            "capabilities": sorted(self.server_capabilities),
            "access": self.server_access,
            "settings": {
                "type": conn.get("type"),
                "base_url": conn.get("base_url"),
                "player_id": conn.get("player_id"),
                "timeout_seconds": conn.get("timeout_seconds"),
                "token_set": bool(conn.get("token")),
                "extra_header_set": bool(conn.get("extra_header")),
            },
        }

    def set_host_grant(self, plugin_id: str, permission: str, granted: bool) -> list:
        """The user grants or withdraws a sensitive host permission a plugin declared."""
        from .host import permissions as perms
        record = self._get(plugin_id)
        if permission not in (record.manifest.get("host_permissions") or []):
            raise PluginRequestError(f"{plugin_id} did not ask for '{permission}'", status=400)
        if perms.PERMISSIONS[permission][0] != "sensitive":
            raise PluginRequestError(f"'{permission}' is granted automatically when declared", status=400)
        self.config.set_plugin_grant(plugin_id, permission, granted)
        self.errors.info(plugin_id, f"host permission {permission} {'granted' if granted else 'withdrawn'}")
        return perms.describe(record.manifest.get("host_permissions"), self.config.plugin_grants(plugin_id))

    def server_call(self, op: str, params: dict, plugin_id: str = ""):
        connector = self.connector
        if connector is None or not self.connection_ok:
            raise ConnectorError("Canvas is not connected to a server")
        if op not in self.server_capabilities:
            raise ConnectorError(f"the server does not provide '{op}'", code="missing_capability")
        if op not in integration.CHANGE_OPS:
            return connector.call(op, params)
        return self._tracked_change(connector, op, params, plugin_id)

    def _tracked_change(self, connector, op: str, params: dict, plugin_id: str):
        """Runs a change and records what happened to it (see canvas/integration.py)."""
        kind = self.config.connection().get("type", "sandbox")
        target = integration.where_changes_go(kind, self.server_info)
        base = {"plugin": plugin_id or "-", "op": op, "params": dict(params or {}),
                "player_id": (params or {}).get("player_id", ""), "target": target["kind"],
                "server": connector.describe()}
        try:
            result, meta = connector.call_with_meta(op, params)
        except ConnectorError as exc:
            dry = exc.code == "forbidden" and str(exc).startswith("Dry run")
            self.changes.record(dict(base, status=integration.SIMULATED if dry else integration.FAILED,
                                     detail=str(exc), journal=exc.journal))
            raise
        journal = meta.get("journal", [])
        if kind == "sandbox":
            self.changes.record(dict(base, status=integration.SIMULATED, journal=journal, detail=target["text"]))
            return result
        status, detail, observed, expected = integration.readback(connector.call, self.server_capabilities, op, params)
        if target["kind"] == "standalone" and status == integration.CONFIRMED:
            status, detail = integration.SIMULATED, ("Saved in the extension's standalone file (read-back matched); "
                                                     "the game does not read that file.")
        self.changes.record(dict(base, status=status, detail=detail, journal=journal,
                                 observed=observed, expected=expected))
        return result

    def recheck_change(self, change_id: int) -> dict:
        """Reads a recorded change back again: has the value stayed?"""
        entry = self.changes.get(change_id)
        if not entry:
            raise PluginRequestError(f"no change {change_id}", status=404)
        if entry["status"] not in (integration.CONFIRMED, integration.MISMATCH, integration.PENDING, integration.CHANGED):
            return entry
        connector = self.connector
        if connector is None or not self.connection_ok:
            raise PluginRequestError("Canvas is not connected to a server")
        if entry.get("server") != connector.describe():
            raise PluginRequestError(f"this change was made on another connection ({entry.get('server')})")
        status, detail, observed, _ = integration.readback(connector.call, self.server_capabilities,
                                                           entry["op"], entry["params"])
        if status == integration.MISMATCH and entry["status"] in (integration.CONFIRMED, integration.CHANGED):
            status = integration.CHANGED
            detail = (f"Recheck: the server now returns {observed!r}. It was changed again, rolled back, or "
                      "overwritten (for example by a game client writing back its copy).")
        elif status == integration.CONFIRMED:
            detail = "Recheck: the server still returns the value. " + integration.CLIENT_CAVEAT
        return self.changes.update(change_id, status=status, detail=detail, observed=observed,
                                   rechecked=time.strftime("%Y-%m-%d %H:%M:%S"))

    def mock_call(self, method: str, path: str, body=None):
        """Drives the MOCK environment's control API. Refused unless the connected server says it
        is the mock and runs on this computer."""
        connector = self.connector
        base_url = self.config.connection().get("base_url", "")
        if connector is not None and self.connection_ok:
            if self.server_info.get("mock") is not True or not connector.is_loopback():
                raise PluginRequestError("the connected server is not the SPPD Modder mock environment on this computer; "
                                         "mock controls are only for the mock", status=403)
            self._mock_url = base_url
        elif base_url and base_url == getattr(self, "_mock_url", None):
            # The connection failed (for example a revoked tester token), but this address was the
            # mock a moment ago: its controls stay usable so the token can be switched back on.
            from .connectors.http_admin import HttpAdminConnector
            connector = HttpAdminConnector(base_url, "")
            if not connector.is_loopback():
                raise PluginRequestError("mock controls only work with a mock server on this computer", status=403)
        else:
            raise PluginRequestError("connect to the mock server first")
        token = self.mock_token or (self.config.connection().get("token", "") or "")
        try:
            return connector.mock_request(method, path, body, token=token)
        except ConnectorError as exc:
            raise PluginRequestError(str(exc), status=400)

    # Helpers --------------------------------------------------------------------------------

    def _get(self, plugin_id: str) -> PluginRecord:
        record = self.records.get(plugin_id)
        if record is None:
            raise PluginRequestError(f"no plugin '{plugin_id}'", status=404)
        return record

    def describe_all(self) -> list:
        with self._lock:
            out = []
            for record in sorted(self.records.values(), key=lambda r: r.manifest.get("name", r.id).lower()):
                entry = self.config.plugin_entry(record.id)
                settings = self._current_settings(record) if record.state != INVALID else {}
                out.append(record.to_json(entry["enabled"], settings))
            return out


class PluginRequestError(Exception):
    """A request from the interface that cannot be carried out; shown to the user as-is."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status
