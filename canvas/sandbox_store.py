"""A small practice "server" kept in a JSON file.

It implements the operations of the admin API contract (docs/ADMIN_API.md) so that plugins can
be written and tested before a real private server offers that API. Both the "sandbox"
connection type and tools/reference_admin_server.py use it.

The card catalogue and players here are PLACEHOLDER SAMPLE DATA. They are not taken from the
game and do not describe real cards, stats or balance.
"""

import copy
import json
import os
import threading
from pathlib import Path

SAMPLE_WORLD = {
    "server": {"name": "Canvas sandbox", "version": "1", "environment": "sandbox"},
    "card_catalog": [
        {"card_id": "sample_tank", "name": "Sample Tank", "rarity": "common", "theme": "neutral",
         "cost": 4, "max_level": 7},
        {"card_id": "sample_ranged", "name": "Sample Ranged", "rarity": "rare", "theme": "neutral",
         "cost": 3, "max_level": 7},
        {"card_id": "sample_spell", "name": "Sample Spell", "rarity": "epic", "theme": "neutral",
         "cost": 2, "max_level": 7},
        {"card_id": "sample_legend", "name": "Sample Legend", "rarity": "legendary", "theme": "neutral",
         "cost": 6, "max_level": 7},
    ],
    "resource_types": ["coins", "cash", "upgrade_material"],
    # Development rules. In the sandbox they are only stored; a real server must enforce them.
    "rules": {"ignore_resource_costs": False, "ignore_energy_costs": False, "allow_any_card_in_decks": False},
    "players": {
        "test-player-1": {
            "profile": {"player_id": "test-player-1", "name": "Test Player", "level": 1},
            "cards": [{"card_id": "sample_tank", "level": 1, "copies": 1}],
            "decks": [],
            "resources": {"coins": 100, "cash": 0, "upgrade_material": 0},
            "energy": {"current": 3, "max": 3, "regen_seconds": 3600},
        }
    },
}


class OpError(Exception):
    """An operation failed because of bad input; `code` follows docs/ADMIN_API.md."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _require(params: dict, name: str, kind=str):
    if name not in params:
        raise OpError("bad_request", f"missing parameter '{name}'")
    value = params[name]
    if kind is int and (isinstance(value, bool) or not isinstance(value, int)):
        raise OpError("bad_request", f"parameter '{name}' must be a whole number")
    if kind is str and not isinstance(value, str):
        raise OpError("bad_request", f"parameter '{name}' must be text")
    if kind is list and not isinstance(value, list):
        raise OpError("bad_request", f"parameter '{name}' must be a list")
    return value


class SandboxStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        if not path.exists():
            self.reset()
        self.world = json.loads(path.read_text(encoding="utf-8"))

    def reset(self):
        with self._lock:
            self.world = copy.deepcopy(SAMPLE_WORLD)
            self._save()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.world, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def capabilities(self) -> list:
        return sorted(self._ops())

    def _ops(self) -> dict:
        return {
            "server.info": self._server_info,
            "players.list": self._players_list,
            "player.get": self._player_get,
            "cards.catalog": self._cards_catalog,
            "player.cards.get": self._player_cards_get,
            "player.cards.set": self._player_cards_set,
            "player.decks.get": self._player_decks_get,
            "player.decks.set": self._player_decks_set,
            "player.resources.get": self._player_resources_get,
            "player.resources.set": self._player_resources_set,
            "player.energy.get": self._player_energy_get,
            "player.energy.set": self._player_energy_set,
            "player.rules.get": self._player_rules_get,
            "player.rules.set": self._player_rules_set,
            "server.rules.get": self._rules_get,
            "server.rules.set": self._rules_set,
        }

    def call(self, op: str, params: dict):
        handler = self._ops().get(op)
        if handler is None:
            raise OpError("unknown_op", f"operation '{op}' is not supported")
        if not isinstance(params, dict):
            raise OpError("bad_request", "parameters must be an object")
        with self._lock:
            result = handler(params)
            return copy.deepcopy(result)

    # Operations ------------------------------------------------------------------------------

    def _player(self, params):
        player_id = _require(params, "player_id")
        player = self.world["players"].get(player_id)
        if player is None:
            raise OpError("not_found", f"no player '{player_id}'")
        return player

    def _rules_get(self, params):
        return self.world.setdefault("rules", copy.deepcopy(SAMPLE_WORLD["rules"]))

    def _rules_set(self, params):
        rules = self._rules_get(params)
        rule = _require(params, "rule")
        if rule not in rules:
            raise OpError("bad_request", f"unknown rule '{rule}'")
        value = params.get("value")
        if not isinstance(value, bool):
            raise OpError("bad_request", "value must be true or false")
        rules[rule] = value
        self._save()
        return rules

    def _effective_rules(self, player) -> dict:
        rules = dict(self._rules_get({}))
        for name, value in (player.get("rules") or {}).items():
            rules[name] = bool(rules.get(name) or value)
        return rules

    def _player_rules_get(self, params):
        player = self._player(params)
        return {**self._effective_rules(player), "account_only": dict(player.get("rules") or {})}

    def _player_rules_set(self, params):
        player = self._player(params)
        rule = _require(params, "rule")
        if rule not in self._rules_get(params):
            raise OpError("bad_request", f"unknown rule '{rule}'")
        value = params.get("value")
        if not isinstance(value, bool):
            raise OpError("bad_request", "value must be true or false")
        player.setdefault("rules", {})[rule] = value
        self._save()
        return self._player_rules_get(params)

    def _server_info(self, params):
        return self.world["server"]

    def _players_list(self, params):
        return [p["profile"] for p in self.world["players"].values()]

    def _player_get(self, params):
        return self._player(params)["profile"]

    def _cards_catalog(self, params):
        return self.world["card_catalog"]

    def _player_cards_get(self, params):
        return self._player(params)["cards"]

    def _player_cards_set(self, params):
        player = self._player(params)
        card_id = _require(params, "card_id")
        card_def = next((c for c in self.world["card_catalog"] if c["card_id"] == card_id), None)
        if card_def is None:
            raise OpError("not_found", f"no card '{card_id}' in the catalogue")
        entry = next((c for c in player["cards"] if c["card_id"] == card_id), None)
        if entry is None:
            entry = {"card_id": card_id, "level": 1, "copies": 0}
            player["cards"].append(entry)
        if "level" in params:
            level = _require(params, "level", int)
            if not 1 <= level <= card_def["max_level"]:
                raise OpError("bad_request", f"level must be between 1 and {card_def['max_level']}")
            entry["level"] = level
        if "copies" in params:
            copies = _require(params, "copies", int)
            if copies < 0:
                raise OpError("bad_request", "copies cannot be negative")
            entry["copies"] = copies
        if params.get("remove") is True:
            player["cards"].remove(entry)
        self._save()
        return entry

    def _player_decks_get(self, params):
        return self._player(params)["decks"]

    def _player_decks_set(self, params):
        player = self._player(params)
        deck_id = _require(params, "deck_id")
        card_ids = _require(params, "card_ids", list)
        known = {c["card_id"] for c in self.world["card_catalog"]}
        unknown = [c for c in card_ids if c not in known]
        if unknown:
            raise OpError("bad_request", f"unknown card ids: {', '.join(map(str, unknown))}")
        if not self._effective_rules(player).get("allow_any_card_in_decks"):
            owned = {c["card_id"] for c in player["cards"] if c.get("copies", 0) > 0}
            missing = [c for c in card_ids if c not in owned]
            if missing:
                raise OpError("bad_request", f"the player does not own: {', '.join(missing)} "
                                             "(turn on the rule allow_any_card_in_decks to skip this check)")
        deck = next((d for d in player["decks"] if d["deck_id"] == deck_id), None)
        if deck is None:
            deck = {"deck_id": deck_id}
            player["decks"].append(deck)
        deck["name"] = str(params.get("name", deck.get("name", deck_id)))
        deck["card_ids"] = list(card_ids)
        self._save()
        return deck

    def _player_resources_get(self, params):
        player = self._player(params)
        for name in self.world["resource_types"]:
            player["resources"].setdefault(name, 0)
        return player["resources"]

    def _player_resources_set(self, params):
        player = self._player(params)
        resource = _require(params, "resource")
        amount = _require(params, "amount", int)
        if resource not in self.world["resource_types"]:
            raise OpError("bad_request", f"unknown resource '{resource}'")
        if amount < 0:
            raise OpError("bad_request", "amount cannot be negative")
        player["resources"][resource] = amount
        self._save()
        return player["resources"]

    def _player_energy_get(self, params):
        return self._player(params)["energy"]

    def _player_energy_set(self, params):
        player = self._player(params)
        energy = player["energy"]
        for key in ("current", "max", "regen_seconds"):
            if key in params:
                value = _require(params, key, int)
                if value < 0:
                    raise OpError("bad_request", f"{key} cannot be negative")
                energy[key] = value
        self._save()
        return energy
