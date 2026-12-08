"""Persistent configuration stored in data/config.json.

The file is plain JSON, so it can be read or backed up by hand. Writes go to a temporary file
first and are then renamed, so a crash cannot leave a half-written config behind.
"""

import copy
import json
import os
import threading
from pathlib import Path

from . import DEFAULT_GAME_VERSION

DEFAULT_CONFIG = {
    "web": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
    # The game client version your private server runs. Plugins can say which versions they
    # support ("game_versions" in plugin.json); others are shown as incompatible.
    # "files_dir" optionally points at your own copy of the game's data folder
    # (Android/data/com.ubisoft.dragonfire/files) for plugins that read game files.
    "game": {"version": DEFAULT_GAME_VERSION, "files_dir": ""},
    "connection": {
        # "sandbox": a local practice server stored in data/sandbox/world.json (no game needed).
        # "http_admin": a real private server that implements docs/ADMIN_API.md.
        "type": "sandbox",
        "base_url": "http://127.0.0.1:8780",
        "token": "",
        # Optional extra header sent with every request, as "Name: value". For SPPDPS servers
        # started with ENDPOINT_AUTHENTICATION=Name:value.
        "extra_header": "",
        "player_id": "",
        "timeout_seconds": 10,
    },
    "plugins": {},
}


class ConfigStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load_problem = None
        self.load()

    def load(self):
        with self._lock:
            if not self.path.exists():
                self.save()
                return
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("top level is not an object")
            except (OSError, ValueError) as exc:
                # Keep the broken file for inspection and start from defaults.
                backup = self.path.with_suffix(".broken.json")
                try:
                    os.replace(self.path, backup)
                except OSError:
                    pass
                self.load_problem = f"config.json could not be read ({exc}); it was moved to {backup.name}"
                self.save()
                return
            merged = copy.deepcopy(DEFAULT_CONFIG)
            for section, value in loaded.items():
                if isinstance(value, dict) and isinstance(merged.get(section), dict):
                    merged[section].update(value)
                else:
                    merged[section] = value
            self.data = merged

    def save(self):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)

    # Connection -----------------------------------------------------------------------------

    def connection(self) -> dict:
        with self._lock:
            conn = copy.deepcopy(self.data["connection"])
        # An environment variable overrides the stored token, so it need not be saved to disk.
        env_token = os.environ.get("CANVAS_ADMIN_TOKEN")
        if env_token:
            conn["token"] = env_token
        return conn

    def set_connection(self, values: dict):
        allowed = set(DEFAULT_CONFIG["connection"])
        with self._lock:
            for key, value in values.items():
                if key in allowed:
                    self.data["connection"][key] = value
            self.save()

    # Game ----------------------------------------------------------------------------------

    def game(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data["game"])

    def set_game(self, values: dict):
        with self._lock:
            for key in ("version", "files_dir"):
                if key in values:
                    self.data["game"][key] = str(values[key]).strip()
            self.save()

    # Plugins --------------------------------------------------------------------------------

    def plugin_entry(self, plugin_id: str) -> dict:
        with self._lock:
            entry = self.data["plugins"].setdefault(plugin_id, {"enabled": False, "settings": {}})
            entry.setdefault("enabled", False)
            entry.setdefault("settings", {})
            return copy.deepcopy(entry)

    def set_plugin_enabled(self, plugin_id: str, enabled: bool):
        with self._lock:
            self.data["plugins"].setdefault(plugin_id, {"enabled": False, "settings": {}})["enabled"] = bool(enabled)
            self.save()

    def set_plugin_settings(self, plugin_id: str, settings: dict):
        with self._lock:
            self.data["plugins"].setdefault(plugin_id, {"enabled": False, "settings": {}})["settings"] = dict(settings)
            self.save()

    # Game host ------------------------------------------------------------------------------

    def host(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data.get("host") or {"adapter": "sppd"})

    def set_host_adapter(self, adapter_id: str):
        with self._lock:
            self.data.setdefault("host", {})["adapter"] = str(adapter_id)
            self.save()

    # Plugin runtime: "inprocess" (default) or "process" (each plugin in its own worker process;
    # docs/GAME_HOST.md). The CANVAS_PLUGIN_ISOLATION environment variable overrides it.

    def plugin_isolation(self) -> str:
        with self._lock:
            return str((self.data.get("runtime") or {}).get("isolation", "inprocess"))

    def set_plugin_isolation(self, mode: str):
        if mode not in ("inprocess", "process"):
            raise ValueError("isolation must be 'inprocess' or 'process'")
        with self._lock:
            self.data.setdefault("runtime", {})["isolation"] = mode
            self.save()

    def plugin_grants(self, plugin_id: str) -> list:
        with self._lock:
            return list((self.data["plugins"].get(plugin_id) or {}).get("host_grants", []))

    def set_plugin_grant(self, plugin_id: str, permission: str, granted: bool):
        with self._lock:
            entry = self.data["plugins"].setdefault(plugin_id, {"enabled": False, "settings": {}})
            grants = set(entry.get("host_grants", []))
            (grants.add if granted else grants.discard)(permission)
            entry["host_grants"] = sorted(grants)
            self.save()
