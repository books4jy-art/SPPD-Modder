"""Integration diagnostics: what a change really did, and what the connected server can do.

Every change a plugin sends through the framework is recorded with a status that says how far
Canvas could follow it:

  simulated   nothing reached game data: the local sandbox, a dry run, or a server that keeps
              Canvas data in its own standalone file
  pending     the server accepted the change, but Canvas could not read it back
  confirmed   the server's data source returned the new value when Canvas read it back
  mismatch    the server accepted the change but returned a different value
  failed      the server refused it or it failed
  changed     a later recheck found a different value (changed again, rolled back, or
              overwritten by a game client)

"confirmed" is about the server's storage only. When the game client shows a stored value
depends on when the client reads its data, which is not known for Phone Destroyer.
"""

import itertools
import threading
import time

SIMULATED, PENDING, CONFIRMED, MISMATCH, FAILED, CHANGED = (
    "simulated", "pending", "confirmed", "mismatch", "failed", "changed")
STATUSES = (SIMULATED, PENDING, CONFIRMED, MISMATCH, FAILED, CHANGED)

# Every operation of admin API v1 (docs/ADMIN_API.md), with what it is for.
ALL_OPS = {
    "server.info": "server name and version",
    "players.list": "list player accounts",
    "player.get": "read a profile",
    "player.create": "create a test account",
    "cards.catalog": "the server's card list",
    "player.cards.get": "read a collection",
    "player.cards.set": "change cards (level, copies)",
    "player.decks.get": "read decks",
    "player.decks.set": "change decks",
    "player.resources.get": "read currencies and tickets",
    "player.resources.set": "change currencies and tickets",
    "player.energy.get": "read energy",
    "player.energy.set": "change energy",
    "player.rules.get": "read an account's development rules",
    "player.rules.set": "change an account's development rules",
    "server.rules.get": "read server-wide development rules",
    "server.rules.set": "change server-wide development rules",
}

CLIENT_CAVEAT = ("Confirmed in the server's storage. When a game client shows it depends on when the client "
                 "reads its data, which is not known for Phone Destroyer.")

_MISSING = object()


def _find(items, key, value):
    if not isinstance(items, list):
        return _MISSING
    return next((x for x in items if isinstance(x, dict) and x.get(key) == value), None)


def _pick(obj, keys):
    if not isinstance(obj, dict):
        return _MISSING
    return {k: obj.get(k) for k in keys}


def _card_check(p, result):
    entry = _find(result, "card_id", p.get("card_id"))
    if entry is _MISSING:
        return _MISSING, None
    if p.get("remove") is True:
        return ("absent" if entry is None else "present"), "absent"
    keys = [k for k in ("level", "copies") if k in p]
    return (None if entry is None else _pick(entry, keys)), {k: p[k] for k in keys}


def _deck_check(p, result):
    entry = _find(result, "deck_id", p.get("deck_id"))
    if entry is _MISSING:
        return _MISSING, None
    want = {"card_ids": list(p.get("card_ids") or [])}
    if isinstance(p.get("name"), str):
        want["name"] = p["name"]
    return (None if entry is None else _pick(entry, list(want))), want


# set operation -> (read operation, read parameters, check(params, read result) -> (observed, expected))
READBACK = {
    "player.resources.set": ("player.resources.get", lambda p: {"player_id": p.get("player_id")},
                             lambda p, r: (r.get(p.get("resource"), None) if isinstance(r, dict) else _MISSING, p.get("amount"))),
    "player.energy.set": ("player.energy.get", lambda p: {"player_id": p.get("player_id")},
                          lambda p, r: (_pick(r, [k for k in ("current", "max", "regen_seconds") if k in p]),
                                        {k: p[k] for k in ("current", "max", "regen_seconds") if k in p})),
    "player.cards.set": ("player.cards.get", lambda p: {"player_id": p.get("player_id")}, _card_check),
    "player.decks.set": ("player.decks.get", lambda p: {"player_id": p.get("player_id")}, _deck_check),
    "player.rules.set": ("player.rules.get", lambda p: {"player_id": p.get("player_id")},
                         lambda p, r: (((r.get("account_only") or {}).get(p.get("rule")) if isinstance(r, dict) else _MISSING),
                                       p.get("value"))),
    "server.rules.set": ("server.rules.get", lambda p: {},
                         lambda p, r: ((r.get(p.get("rule")) if isinstance(r, dict) else _MISSING), p.get("value"))),
    "player.create": ("player.get", lambda p: {"player_id": p.get("player_id")},
                      lambda p, r: ((r.get("player_id") if isinstance(r, dict) else _MISSING), p.get("player_id"))),
}

CHANGE_OPS = frozenset(READBACK)


def where_changes_go(connection_type: str, server: dict) -> dict:
    """Where a change made through this connection ends up, as far as the server says."""
    if connection_type == "sandbox":
        return {"kind": "sandbox", "simulated": True,
                "text": "SPPD Modder's local sandbox. No server is involved and the game never sees these values."}
    source = server.get("data_source")
    if server.get("mock") is True:
        return {"kind": "mock", "simulated": False,
                "text": "The MOCK environment's fictional database on this computer. Real bridge code, fictional data: "
                        "nothing reaches Phone Destroyer."}
    if source == "standalone":
        return {"kind": "standalone", "simulated": True,
                "text": "The extension's own file on the server (standalone). The game does not read it."}
    if source == "bridge":
        mode = server.get("bridge_mode", "")
        return {"kind": "bridge", "simulated": mode == "dry_run",
                "text": f"The server's own player records, through the bridge (mode {mode or 'unknown'})."}
    return {"kind": "unknown", "simulated": False,
            "text": "The server did not say where it keeps this data (no data_source in server.info)."}


class ChangeTracker:
    """The last changes plugins made through the framework, with their status."""

    LIMIT = 200

    def __init__(self):
        self._lock = threading.Lock()
        self._changes = []
        self._ids = itertools.count(1)

    def clear(self):
        with self._lock:
            self._changes.clear()

    def record(self, entry: dict) -> dict:
        with self._lock:
            entry = dict(entry, id=next(self._ids), time=time.strftime("%Y-%m-%d %H:%M:%S"))
            self._changes.append(entry)
            del self._changes[:-self.LIMIT]
            return dict(entry)

    def update(self, change_id: int, **values) -> dict:
        with self._lock:
            for entry in self._changes:
                if entry["id"] == change_id:
                    entry.update(values)
                    return dict(entry)
        return {}

    def get(self, change_id: int) -> dict:
        with self._lock:
            return next((dict(e) for e in self._changes if e["id"] == change_id), {})

    def by_journal(self, journal_id: str) -> dict:
        with self._lock:
            return next((dict(e) for e in self._changes if journal_id in e.get("journal", [])), {})

    def last_id(self) -> int:
        with self._lock:
            return self._changes[-1]["id"] if self._changes else 0

    def since(self, change_id: int) -> list:
        with self._lock:
            return [dict(e) for e in self._changes if e["id"] > change_id]

    def entries(self, limit: int = 100) -> list:
        with self._lock:
            return [dict(e) for e in reversed(self._changes[-limit:])]

    def summary(self) -> dict:
        with self._lock:
            counts = {s: 0 for s in STATUSES}
            for e in self._changes:
                counts[e["status"]] = counts.get(e["status"], 0) + 1
            return counts


def readback(call, capabilities, op: str, params: dict):
    """Reads a change back from the server. Returns (status, detail, observed, expected)."""
    spec = READBACK.get(op)
    if spec is None:
        return PENDING, "Canvas has no way to read this change back.", None, None
    get_op, get_params, check = spec
    if get_op not in capabilities:
        return (PENDING, f"The server accepted it, but this connection cannot use '{get_op}' to read it back, "
                         "so it is not confirmed.", None, None)
    try:
        result = call(get_op, get_params(params))
    except Exception as exc:  # noqa: BLE001 - shown to the user
        return PENDING, f"The server accepted it, but reading it back failed: {exc}", None, None
    observed, expected = check(params, result)
    if observed is _MISSING:
        return PENDING, f"'{get_op}' answered in an unexpected format, so the change is not confirmed.", None, expected
    if observed == expected:
        return CONFIRMED, CLIENT_CAVEAT, observed, expected
    return (MISMATCH, f"The server accepted the change but '{get_op}' returned {observed!r} instead of {expected!r}.",
            observed, expected)


def diagnostics(manager, tracker: ChangeTracker) -> dict:
    """Everything the integration dashboard shows."""
    conn = manager.connection_status()
    server = conn.get("server") or {}
    caps = set(conn.get("capabilities") or [])
    kind = (conn.get("settings") or {}).get("type") or "sandbox"
    with manager._lock:
        records = list(manager.records.values())
    users = {op: [] for op in ALL_OPS}
    plugins = []
    for record in sorted(records, key=lambda r: r.id):
        m = record.manifest or {}
        required = [op for op in m.get("requires_capabilities", []) if isinstance(op, str)]
        optional = [op for op in m.get("optional_capabilities", []) if isinstance(op, str)]
        for op in required:
            users.setdefault(op, []).append({"plugin": record.id, "need": "required"})
        for op in optional:
            users.setdefault(op, []).append({"plugin": record.id, "need": "optional"})
        if not required and not optional:
            continue
        plugins.append({
            "id": record.id, "name": m.get("name", record.id), "state": record.state,
            "missing_required": [op for op in required if op not in caps],
            "missing_optional": [op for op in optional if op not in caps],
        })
    operations = []
    for op, what in ALL_OPS.items():
        available = op in caps
        reason = ""
        if not conn.get("ok"):
            reason = "not connected"
        elif not available:
            reason = ("not offered to this connection: the server does not support it, its bridge does not map it, "
                      "or the token does not allow it")
        operations.append({"op": op, "what": what, "available": available, "reason": reason, "used_by": users.get(op, [])})
    unavailable = [o for o in operations if not o["available"] and o["used_by"]]
    return {
        "connected": bool(conn.get("ok")),
        "connection_error": conn.get("error", ""),
        "connection_type": kind,
        "description": conn.get("description", ""),
        "server": server,
        "mock": server.get("mock") is True,
        "access": conn.get("access") or {},
        "where_changes_go": where_changes_go(kind, server) if conn.get("ok") else {"kind": "none", "simulated": True,
                                                                                    "text": "Not connected."},
        "bridge": {k: server[k] for k in ("data_source", "bridge_mode", "bridge_backend", "bridge_fields") if k in server},
        "operations": operations,
        "unavailable": unavailable,
        "plugins": plugins,
        "sync": tracker.summary(),
        "changes": tracker.entries(),
        "statuses": list(STATUSES),
    }
