"""The interface a plugin is written against.

A plugin is a folder in plugins/ with a plugin.json manifest and a Python file that defines a
class named Plugin (or the name given as "class" in the manifest) based on CanvasPlugin.
See docs/WRITING_PLUGINS.md for a walkthrough.

Plugins must only reach the server through `self.ctx.server.call(...)`: that is how the
framework enforces the operations each plugin declared and reports what the server lacks.
"""

import json
import os
import threading
from pathlib import Path

from .connectors.base import ConnectorError, MissingCapability


class ServerAccess:
    """A plugin's view of the server, limited to the operations its manifest declares."""

    def __init__(self, manager, plugin_id: str, declared: set):
        self._manager = manager
        self._plugin_id = plugin_id
        self._declared = frozenset(declared)

    @property
    def connected(self) -> bool:
        return self._manager.connection_ok

    def has(self, op: str) -> bool:
        """True if the plugin declared `op` and the connected server supports it."""
        return op in self._declared and op in self._manager.server_capabilities

    def call(self, op: str, **params):
        if op not in self._declared:
            raise MissingCapability(
                f"plugin '{self._plugin_id}' did not declare '{op}' in plugin.json "
                f"(add it to requires_capabilities or optional_capabilities)"
            )
        return self._manager.server_call(op, params, plugin_id=self._plugin_id)

    @property
    def access(self) -> dict:
        """What the server says this connection may do, e.g. {"role": "tester", "players": [...],
        "limits": {...}}. Empty if the server does not say (older servers, the sandbox)."""
        return dict(self._manager.server_access)

    def limit(self, name: str):
        """A tester limit such as "max_card_level", or None if there is none."""
        value = (self._manager.server_access.get("limits") or {}).get(name)
        return value if isinstance(value, int) else None

    def resource_limit(self, resource: str):
        """The most of `resource` this connection may set, or None if unlimited."""
        own = ((self._manager.server_access.get("limits") or {}).get("resource_limits") or {}).get(resource)
        return own if isinstance(own, int) else self.limit("max_resource_amount")

    @property
    def player_id(self) -> str:
        """The test player chosen in the connection settings (may be empty)."""
        return self._manager.config.connection().get("player_id", "")


class PluginStorage:
    """Small persistent key/value store for a plugin's own state (not its settings).

    Values must be JSON-compatible. Saved to data/plugins/<id>/storage.json after every change,
    so they survive restarts, plugin reloads and app updates.
    """

    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.Lock()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str, default=None):
        with self._lock:
            return json.loads(json.dumps(self._data.get(key, default)))

    def set(self, key: str, value):
        text = json.dumps(value)  # raises TypeError for values that cannot be stored
        with self._lock:
            self._data[key] = json.loads(text)
            self._save()

    def delete(self, key: str):
        with self._lock:
            if self._data.pop(key, None) is not None:
                self._save()

    def all(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def _save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
        os.replace(tmp, self._path)


class PluginContext:
    """Everything the framework gives a plugin."""

    def __init__(self, manager, plugin_id: str, manifest: dict, data_dir: Path, settings: dict):
        self.plugin_id = plugin_id
        self.manifest = manifest
        self.data_dir = data_dir  # a folder the plugin may use for its own files
        self.settings = settings  # current settings values (kept up to date by the framework)
        self.storage = PluginStorage(Path(data_dir) / "storage.json")  # the plugin's own saved state
        declared = set(manifest.get("requires_capabilities", [])) | set(manifest.get("optional_capabilities", []))
        self.server = ServerAccess(manager, plugin_id, declared)
        from .host.runtime import HostAccess
        # The hosted game (docs/GAME_HOST.md): permission-checked, adapter-independent.
        self.host = HostAccess(manager.host, plugin_id, manifest)
        self._errors = manager.errors
        self._config = manager.config

    @property
    def game(self) -> dict:
        """{"version": "5.4.2", "files_dir": "..."} as set by the user."""
        return self._config.game()

    def log(self, message: str):
        self._errors.info(self.plugin_id, message)

    def warn(self, message: str):
        self._errors.record(self.plugin_id, message, level="warning")


class ActionError(Exception):
    """Raise from run_action to show a plain message to the user (no traceback is logged)."""


class CanvasPlugin:
    """Base class for plugins. Override what you need; every method is optional."""

    def __init__(self, ctx: PluginContext):
        self.ctx = ctx

    def on_enable(self):
        """Called when the plugin is switched on (also at startup if it was left on)."""

    def on_disable(self):
        """Called when the plugin is switched off or the application stops."""

    def on_settings_changed(self, old: dict, new: dict):
        """Called after the user saves new settings. self.ctx.settings already holds `new`."""

    def on_connection_changed(self):
        """Called after the server connection is (re)established or lost."""

    def actions(self) -> list:
        """Buttons shown in the plugin's page.

        Return a list of {"id", "label", "description"?, "params"?: [fields], "confirm"?: text}.
        """
        return []

    def run_action(self, action_id: str, params: dict):
        """Run one action. Return blocks (see panel) or any JSON value to show as the result."""
        raise ActionError(f"unknown action '{action_id}'")

    def panel(self) -> list:
        """Content of the plugin's page, as a list of blocks:

        {"type": "text", "text": "..."}
        {"type": "kv", "title"?: "...", "items": {"Label": value, ...}}
        {"type": "table", "title"?: "...", "columns": [...], "rows": [[...], ...]}
        {"type": "json", "title"?: "...", "value": any}
        {"type": "notice", "level": "info"|"warning"|"error", "text": "..."}
        """
        return []


__all__ = ["CanvasPlugin", "PluginContext", "ServerAccess", "ActionError", "ConnectorError", "MissingCapability"]
