"""Game Files Inspector: describes a local copy of the game's data folder (read-only).

What was found in the 5.4.2 Android data folder while designing Canvas:
  * files/Assets/... holds Unity asset bundles. Each starts with a short UTF-16 text prefix,
    followed by a normal "UnityFS" header; the bundles were built with Unity 2022.3.62f2.
  * files/Assets/configs is one bundle with ~816 text entries: CardsCatalog, LevelsCatalog,
    GearCatalog, SettingsCatalog, pvp_settings, ... and one entry per card ("card0000000001").
  * Every entry's content is encrypted (it starts with the bytes 0c 2a f2 and is otherwise
    random-looking). Canvas lists the entries but cannot read their contents.

Listing the entries inside a bundle needs the free UnityPy package (pip install UnityPy).
Without it the plugin still reports the bundles and their headers.
"""

import collections
import re
from pathlib import Path

from canvas.plugin_api import ActionError, CanvasPlugin

ENCRYPTED_MAGIC = bytes.fromhex("0c2af2")
MAX_FILES = 20000


def read_bundle_header(path: Path):
    """Return header facts for a Unity bundle, or None if the file is not one."""
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError:
        return None
    at = head.find(b"UnityFS\x00")
    if at < 0:
        return None
    rest = head[at + 8 + 4:].split(b"\x00")
    prefix = head[:at].decode("utf-16-le", errors="replace").strip("\x00") if at else ""
    return {
        "prefix": prefix,
        "player_version": rest[0].decode("ascii", "replace") if rest else "",
        "unity_version": rest[1].decode("ascii", "replace") if len(rest) > 1 else "",
    }


def _unitypy():
    try:
        import UnityPy  # optional
        return UnityPy
    except ImportError:
        return None


class Plugin(CanvasPlugin):
    def _folder(self) -> Path:
        raw = self.ctx.game.get("files_dir", "")
        if not raw:
            raise ActionError("Set the game files folder first (Game settings at the top of the page).")
        folder = Path(raw).expanduser()
        if not folder.is_dir():
            raise ActionError(f"The folder {folder} does not exist.")
        return folder

    def _assets_dir(self, folder: Path) -> Path:
        for candidate in (folder / "files" / "Assets", folder / "Assets", folder):
            if candidate.is_dir():
                return candidate
        return folder

    def panel(self):
        game = self.ctx.game
        blocks = [{"type": "kv", "title": "Game files", "items": {
            "Game version set in Canvas": game.get("version") or "(not set)",
            "Game files folder": game.get("files_dir") or "(not set)",
            "UnityPy installed": "yes" if _unitypy() else "no (only headers can be read)",
        }}]
        if not game.get("files_dir"):
            blocks.append({"type": "notice", "level": "info", "text":
                           "Copy the game's data folder (Android/data/com.ubisoft.dragonfire) to this computer, "
                           "then enter its location under Game settings."})
        return blocks

    def actions(self):
        return [
            {"id": "scan", "label": "Scan bundles",
             "description": "Find every asset bundle and report the Unity version it was built with."},
            {"id": "configs", "label": "List configuration entries",
             "description": "List the entries in the 'configs' bundle (cards, levels, gear, settings). Needs UnityPy."},
        ]

    def run_action(self, action_id, params):
        folder = self._folder()
        if action_id == "scan":
            return self._scan(self._assets_dir(folder))
        if action_id == "configs":
            return self._configs(self._assets_dir(folder))
        raise ActionError(f"unknown action '{action_id}'")

    def _scan(self, assets: Path):
        versions = collections.Counter()
        groups = collections.Counter()
        count = 0
        for i, path in enumerate(p for p in assets.rglob("*") if p.is_file()):
            if i >= MAX_FILES:
                break
            header = read_bundle_header(path)
            if header is None:
                continue
            count += 1
            versions[header["unity_version"]] += 1
            rel = path.relative_to(assets)
            groups[rel.parts[0] if len(rel.parts) > 1 else "(top level)"] += 1
        if not count:
            raise ActionError(f"No Unity bundles found under {assets}.")
        return [
            {"type": "kv", "title": "Summary", "items": {
                "Folder scanned": str(assets),
                "Bundles found": count,
                "Built with Unity": ", ".join(f"{v} ({n})" for v, n in versions.most_common()),
            }},
            {"type": "table", "title": "Bundles per folder", "columns": ["Folder", "Bundles"],
             "rows": [[k, v] for k, v in sorted(groups.items())]},
        ]

    def _configs(self, assets: Path):
        unitypy = _unitypy()
        if unitypy is None:
            raise ActionError("This needs the UnityPy package. Install it with:  python -m pip install UnityPy")
        bundle = assets / "configs"
        if not bundle.is_file():
            raise ActionError(f"There is no 'configs' bundle in {assets}.")
        data = bundle.read_bytes()
        env = unitypy.load(data[data.find(b"UnityFS"):])
        kinds = collections.Counter()
        rows = []
        encrypted = 0
        for obj in env.objects:
            if obj.type.name != "TextAsset":
                continue
            asset = obj.read()
            name = asset.m_Name
            script = asset.m_Script
            raw = script.encode("utf-8", "surrogateescape") if isinstance(script, str) else bytes(script)
            is_encrypted = _looks_encrypted(raw)
            encrypted += is_encrypted
            kind = re.sub(r"\d+$", "", name) or name
            kinds[kind] += 1
            rows.append([name, kind, len(raw), "yes" if is_encrypted else "no"])
        rows.sort()
        limit = self.ctx.settings["max_rows"]
        blocks = [
            {"type": "kv", "title": "configs bundle", "items": {
                "Entries": len(rows),
                "Encrypted entries": encrypted,
                "Cards": kinds.get("card", 0),
                "Levels": kinds.get("level", 0),
                "Gear": kinds.get("gear", 0),
                "Avatar parts": kinds.get("avatarpart", 0),
            }},
            {"type": "table", "title": "Entry types", "columns": ["Type", "Count"],
             "rows": [[k, v] for k, v in kinds.most_common()]},
            {"type": "table", "title": "Entries", "columns": ["Name", "Type", "Size (bytes)", "Encrypted"],
             "rows": rows[:limit]},
        ]
        if encrypted:
            blocks.insert(1, {"type": "notice", "level": "warning", "text":
                              f"{encrypted} entries are encrypted, so card names, stats and costs cannot be read "
                              "from these files. Card experiments need the card data from your private server."})
        return blocks


def _looks_encrypted(raw: bytes) -> bool:
    import base64
    import binascii
    text = raw.strip()
    try:
        decoded = base64.b64decode(text[:64] + b"=" * (-len(text[:64]) % 4), validate=False)
    except (binascii.Error, ValueError):
        return False
    return decoded.startswith(ENCRYPTED_MAGIC)
