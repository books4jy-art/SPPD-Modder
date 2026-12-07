"""The local sandbox's own token authority.

It works like the tester tokens of the SPPDPS extension (server-extension/sppdps/Source/Modules/
CanvasAccess.ts), but for the local sandbox only, so no server administrator is needed:

- Tokens are random. Only a SHA-256 hash of each is kept (data/sandbox/authority.json).
- A token is valid ONLY for this sandbox: no other server knows its hash, so an unrelated server
  rejects it. Sandbox tokens are never sent anywhere.
- Each tester identity has players, operation groups, limits, optional expiry, and can be
  disabled, re-issued or removed. Every change request is written to data/sandbox/changes.log.

Canvas's sandbox connection reads the token it should use from data/sandbox/credentials.json,
kept apart from the private-server token in data/config.json.
"""

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import date
from pathlib import Path

GROUPS = {
    "profile": ["players.list", "player.get"],
    "cards": ["cards.catalog", "player.cards.get", "player.cards.set"],
    "decks": ["cards.catalog", "player.decks.get", "player.decks.set"],
    "resources": ["player.resources.get", "player.resources.set"],
    "energy": ["player.energy.get", "player.energy.set"],
    "rules": ["player.rules.get", "player.rules.set"],
}
ADMIN_ONLY = {"player.create", "server.rules.get", "server.rules.set"}
READ_ONLY = {"server.info", "players.list", "player.get", "cards.catalog", "player.cards.get",
             "player.decks.get", "player.resources.get", "player.energy.get", "player.rules.get",
             "server.rules.get"}
DEFAULT_LIMITS = {"max_resource_amount": 1_000_000, "max_card_level": 99, "max_card_copies": 10_000,
                  "max_energy": 99, "min_regen_seconds": 1, "max_regen_seconds": 7 * 24 * 3600}
DEFAULT_TESTER = "local-tester"


class AccessDenied(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code  # "unauthorized" or "forbidden"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return "sbx_" + secrets.token_urlsafe(24)


def expand(allow: list) -> set:
    ops = {"server.info"}
    for item in allow:
        ops.update(op for op in GROUPS.get(item, [item]) if op not in ADMIN_ONLY)
    return ops


def _write_json(path: Path, data, private=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class SandboxAuthority:
    def __init__(self, sandbox_dir: Path):
        self.dir = Path(sandbox_dir)
        self.file = self.dir / "authority.json"
        self.credentials_file = self.dir / "credentials.json"
        self.log_file = self.dir / "changes.log"
        self._lock = threading.RLock()

    # Storage ------------------------------------------------------------------------------

    def testers(self) -> list:
        if not self.file.exists():
            return []
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            testers = data["testers"]
            if not isinstance(testers, list) or not all(isinstance(t, dict) and "name" in t for t in testers):
                raise ValueError
            return testers
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            # Never guess access from a damaged file: refuse everything until it is fixed.
            raise AccessDenied("unauthorized", f"the sandbox access file {self.file} is damaged; delete it to "
                                               "start again with a new local token")

    def _save(self, testers: list):
        _write_json(self.file, {"testers": testers}, private=True)

    def credentials(self) -> dict:
        if not self.credentials_file.exists():
            return {}
        try:
            data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}  # treated as "no token": requests are refused, nothing is guessed

    def _store_credentials(self, name: str, token: str):
        _write_json(self.credentials_file, {"tester": name, "token": token}, private=True)

    # Management (the sandbox owner) -------------------------------------------------------

    def ensure_default(self, player_id: str) -> None:
        """First use: create a tester identity with every group, and connect Canvas with it."""
        with self._lock:
            if not self.testers():
                self.issue(DEFAULT_TESTER, [player_id], list(GROUPS), {})

    def issue(self, name: str, players: list, allow: list, limits: dict, expires: str = "") -> str:
        """Creates (or replaces) a tester identity and makes it the one Canvas uses."""
        name = str(name).strip()
        if not name or len(name) > 40 or not name.isprintable():
            raise ValueError("a tester needs a name of 1 to 40 visible characters")
        if not isinstance(players, list) or not isinstance(allow, list):
            raise ValueError("players and allow must be lists")
        players = [str(p).strip() for p in players if str(p).strip()]
        if not players:
            raise ValueError("a tester needs at least one player")
        if any(len(p) > 40 or not p.isprintable() for p in players):
            raise ValueError("player ids must be 1 to 40 visible characters")
        unknown = [g for g in allow if g not in GROUPS]
        if unknown:
            raise ValueError("unknown groups: " + ", ".join(unknown))
        clean_limits = self._clean_limits(limits)
        if expires:
            try:
                date.fromisoformat(expires)
            except (ValueError, TypeError):
                raise ValueError("expiry must be a date like 2027-01-31")
        token = new_token()
        with self._lock:
            testers = [t for t in self.testers() if t["name"] != name]
            testers.append({"name": name, "token_sha256": hash_token(token), "players": players,
                            "allow": list(allow), "limits": clean_limits, "enabled": True,
                            "expires": expires, "created": time.strftime("%Y-%m-%d %H:%M:%S")})
            self._save(testers)
            self._store_credentials(name, token)
        return token

    @staticmethod
    def _clean_limits(limits: dict) -> dict:
        out = {}
        for key, value in (limits or {}).items():
            if key == "resource_limits":
                if not isinstance(value, dict):
                    raise ValueError("resource_limits must be an object")
                for r, v in value.items():
                    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                        raise ValueError(f"the limit for {r} must be a whole number of at least 0")
                out[key] = {str(r): v for r, v in value.items()}
            elif key in DEFAULT_LIMITS:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"limit {key} must be a whole number of at least 0")
                out[key] = value
            else:
                raise ValueError(f"unknown limit '{key}'")
        return out

    def regenerate(self, name: str) -> str:
        """New token for an existing tester; the old token stops working at once."""
        token = new_token()
        with self._lock:
            testers = self.testers()
            entry = self._find(testers, name)
            entry["token_sha256"] = hash_token(token)
            entry["enabled"] = True
            self._save(testers)
            self._store_credentials(name, token)
        return token

    def revoke(self, name: str) -> None:
        """Disables a tester; its token is refused until it is re-issued."""
        with self._lock:
            testers = self.testers()
            self._find(testers, name)["enabled"] = False
            self._save(testers)
            if self.credentials().get("tester") == name:
                self.credentials_file.unlink(missing_ok=True)

    def remove(self, name: str) -> None:
        with self._lock:
            testers = self.testers()
            self._find(testers, name)
            self._save([t for t in testers if t["name"] != name])
            if self.credentials().get("tester") == name:
                self.credentials_file.unlink(missing_ok=True)

    @staticmethod
    def _find(testers, name):
        for t in testers:
            if t["name"] == name:
                return t
        raise ValueError(f"no tester named '{name}'")

    def summary(self) -> dict:
        """For the sandbox page: testers without hashes, and which one Canvas uses."""
        current = self.credentials().get("tester", "")
        out = []
        for t in self.testers():
            out.append({k: v for k, v in t.items() if k != "token_sha256"} | {
                "in_use": t["name"] == current, "groups": list(GROUPS),
                "effective_limits": {**DEFAULT_LIMITS, **t.get("limits", {})}})
        return {"testers": out, "current": current, "groups": list(GROUPS), "default_limits": DEFAULT_LIMITS}

    # Checking requests --------------------------------------------------------------------

    def identify(self, token: str, today: date = None) -> dict:
        if not isinstance(token, str) or not token:
            raise AccessDenied("unauthorized", "no sandbox token: issue one under Sandbox → Access")
        digest = hash_token(token)
        for t in self.testers():
            if hmac.compare_digest(digest, t.get("token_sha256", "")):
                if not t.get("enabled", True):
                    raise AccessDenied("unauthorized", f"the sandbox token for '{t['name']}' was revoked")
                try:
                    expired = bool(t.get("expires")) and (today or date.today()) > date.fromisoformat(t["expires"])
                except (ValueError, TypeError):
                    expired = True  # unreadable expiry: treat as expired
                if expired:
                    raise AccessDenied("unauthorized", f"the sandbox token for '{t['name']}' has expired")
                return {"role": "tester", "name": t["name"], "players": list(t["players"]),
                        "ops": expand(t.get("allow", [])),
                        "limits": {**DEFAULT_LIMITS, **t.get("limits", {})}}
        raise AccessDenied("unauthorized", "unknown sandbox token")

    @staticmethod
    def describe(access: dict) -> dict:
        return {"role": access["role"], "name": access["name"], "players": sorted(access["players"]),
                "limits": access["limits"], "authority": "local sandbox"}

    def authorize(self, access: dict, op: str, params: dict, energy_now: dict = None) -> None:
        """Raises AccessDenied if `access` may not run `op` with `params`."""
        if op not in access["ops"]:
            raise AccessDenied("forbidden", f"this sandbox token may not use '{op}'")
        player_id = params.get("player_id")
        if player_id is not None and player_id not in access["players"]:
            raise AccessDenied("forbidden", f"this sandbox token cannot use player '{player_id}'")
        lim = access["limits"]

        def at_most(value, cap, what):
            if isinstance(value, int) and not isinstance(value, bool) and value > cap:
                raise AccessDenied("forbidden", f"{what} cannot be above {cap} for this sandbox token")

        if op == "player.cards.set" and params.get("remove") is not True:
            at_most(params.get("level"), lim["max_card_level"], "card level")
            at_most(params.get("copies"), lim["max_card_copies"], "card copies")
        elif op == "player.resources.set":
            resource = params.get("resource")
            cap = (lim.get("resource_limits") or {}).get(resource, lim["max_resource_amount"])
            at_most(params.get("amount"), cap, f"'{resource}'")
        elif op == "player.energy.set":
            nxt = {**(energy_now or {}), **{k: params[k] for k in ("current", "max", "regen_seconds") if k in params}}
            at_most(nxt.get("max"), lim["max_energy"], "maximum energy")
            at_most(nxt.get("current"), lim["max_energy"], "current energy")
            if "regen_seconds" in params:
                regen = params["regen_seconds"]
                if isinstance(regen, int) and regen < lim["min_regen_seconds"]:
                    raise AccessDenied("forbidden", f"regeneration time cannot be below "
                                                    f"{lim['min_regen_seconds']} seconds for this sandbox token")
                at_most(regen, lim["max_regen_seconds"], "regeneration time")

    def log(self, who: str, op: str, params: dict, ok: bool, error: str = "") -> None:
        if op in READ_ONLY:
            return
        entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "who": who, "op": op, "params": params, "ok": ok}
        if error:
            entry["error"] = error
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except OSError:
            pass

    def recent_log(self, limit: int = 50) -> list:
        if not self.log_file.exists():
            return []
        lines = self.log_file.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(line) for line in reversed(lines) if line.strip()]
