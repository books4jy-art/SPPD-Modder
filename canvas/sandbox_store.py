"""The local SPPD sandbox: a practice game world kept in one JSON file.

It implements the admin API operations (docs/ADMIN_API.md), so plugins work with it exactly as
with a private server, and adds owner actions used by the sandbox page (unlock and upgrade cards,
build decks, adjust the wallet, play a battle). The game rules themselves live in canvas/game/.

The sandbox is isolated: it only ever reads and writes its own file (data/sandbox/world.json).
It never contacts any server.
"""

import copy
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from .game import catalog, economy, energy, facts, rules

SCHEMA = 2
DEFAULT_PLAYER = "test-player-1"
ENERGY_KEYS = ("current", "max", "regen_seconds")


class OpError(Exception):
    """An operation failed; `code` follows docs/ADMIN_API.md."""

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
    if kind is bool and not isinstance(value, bool):
        raise OpError("bad_request", f"parameter '{name}' must be true or false")
    return value


MAX_ID_LENGTH = 40


def _require_id(params: dict, name: str) -> str:
    """A player, deck or tester id: 1-40 visible characters."""
    value = _require(params, name).strip()
    if not value or len(value) > MAX_ID_LENGTH or not value.isprintable():
        raise OpError("bad_request", f"'{name}' must be 1 to {MAX_ID_LENGTH} visible characters")
    return value


def catalog_fingerprint() -> str:
    return hashlib.sha256(catalog.DATA_FILE.read_bytes()).hexdigest()[:16]


def default_settings() -> dict:
    return {
        "max_card_level": catalog.DEFAULT_MAX_LEVEL,
        "deck_size": catalog.DECK_SIZE,
        "max_themes": catalog.MAX_THEMES,
        "hand_size": catalog.HAND_SIZE,
        "enforce_deck_rules": True,
        "starting_resources": dict(economy.DEFAULT_STARTING),
        "resource_caps": {},  # resource -> highest allowed balance (0 or missing = no limit)
        "upgrade_costs": copy.deepcopy(economy.DEFAULT_UPGRADE_COSTS),
        "starting_energy": {"current": energy.DEFAULT_START, "max": energy.DEFAULT_MAX,
                            "regen_seconds": energy.DEFAULT_REGEN_SECONDS},
    }


def new_world() -> dict:
    cards = catalog.load_catalog()
    world = {
        "schema": SCHEMA,
        "server": {"name": "SPPD Sandbox", "version": str(SCHEMA), "environment": "sandbox",
                   "game_version": "5.4.2"},
        "card_source": f"{cards['source']} Fetched {cards['fetched']}.",
        "card_catalog": cards["cards"],
        "catalog_fingerprint": catalog_fingerprint(),
        "notices": [],
        "resource_types": economy.resource_types(),
        "resource_labels": economy.resource_labels(),
        "settings": default_settings(),
        "rules": dict(rules.DEFAULT_RULES),
        "players": {},
        "revision": 0,
    }
    return world


class SandboxStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.world = None
        self.load_notice = ""
        if self.path.exists():
            try:
                world = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(world, dict) or not isinstance(world.get("players"), dict):
                    raise ValueError("not a sandbox world")
            except (ValueError, UnicodeDecodeError) as exc:
                # A damaged file (e.g. the phone died while saving): keep it, start a new world.
                backup = self.path.with_name(f"{self.path.stem}.damaged-{int(time.time())}.json")
                os.replace(self.path, backup)
                self.load_notice = f"The sandbox file was damaged ({exc}); it was kept as {backup.name} and a new sandbox was started."
                world = None
            if world is not None and world.get("schema") != SCHEMA:
                # Older practice data (placeholder cards): keep a copy, start a new world.
                os.replace(self.path, self.path.with_name(self.path.stem + f".v{world.get('schema', 1)}.json"))
                world = None
            self.world = world
        if self.world is None:
            self.reset()
            if self.load_notice:
                self.world["notices"].append(self.load_notice)
                self._save()
        else:
            self._sync_catalog()

    def _sync_catalog(self):
        """After an app update brings a corrected card list, bring this saved world up to date:
        renamed cards keep their owner's level and copies; cards no longer listed are removed
        from collections, decks and battles, with a notice."""
        if self.world.get("catalog_fingerprint") == catalog_fingerprint():
            return
        with self._lock:
            data = json.loads(catalog.DATA_FILE.read_text(encoding="utf-8"))
            renamed = data.get("renamed", {})
            fresh = catalog.load_catalog(self.world["settings"]["max_card_level"])
            by_id = catalog.index(fresh["cards"])
            dropped = set()
            for player in self.world["players"].values():
                kept = []
                for entry in player["cards"]:
                    entry["card_id"] = renamed.get(entry["card_id"], entry["card_id"])
                    card = by_id.get(entry["card_id"])
                    if card is None or not card.get("collectible", True):
                        dropped.add(entry["card_id"])
                    else:
                        kept.append(entry)
                player["cards"] = kept
                for deck in player["decks"]:
                    ids = [renamed.get(c, c) for c in deck["card_ids"]]
                    dropped.update(c for c in ids if c not in by_id or not by_id[c].get("collectible", True))
                    deck["card_ids"] = [c for c in ids if c in by_id and by_id[c].get("collectible", True)]
                battle = player.get("battle")
                if battle and any(renamed.get(c, c) not in by_id
                                  for c in battle["hand"] + battle["queue"] + [u["card_id"] for u in battle["field"]]):
                    player["battle"] = None
            self.world["card_catalog"] = fresh["cards"]
            self.world["card_source"] = f"{fresh['source']} Fetched {fresh['fetched']}."
            self.world["catalog_fingerprint"] = catalog_fingerprint()
            note = f"The card list was updated ({len(fresh['cards'])} entries)."
            if dropped:
                note += " Removed from collections and decks (no longer collectible cards): " + ", ".join(sorted(dropped)) + "."
            self.world.setdefault("notices", []).append(note)
            self._save()

    # Persistence --------------------------------------------------------------------------

    def reset(self):
        with self._lock:
            self.world = new_world()
            self._create_player(DEFAULT_PLAYER, "Test Player")
            self._save()

    def _save(self):
        self.world["revision"] = self.world.get("revision", 0) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.world, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def revision(self) -> int:
        return self.world.get("revision", 0)

    # Admin API operations -----------------------------------------------------------------

    def capabilities(self) -> list:
        return sorted(self._ops())

    def _ops(self) -> dict:
        return {
            "server.info": self._server_info,
            "players.list": self._players_list,
            "player.get": self._player_get,
            "player.create": self._player_create,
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
            try:
                return copy.deepcopy(handler(params))
            except catalog.RuleError as exc:
                raise OpError("bad_request", str(exc))

    def _player(self, params_or_id):
        player_id = params_or_id if isinstance(params_or_id, str) else _require(params_or_id, "player_id")
        player = self.world["players"].get(player_id)
        if player is None:
            raise OpError("not_found", f"no player '{player_id}'")
        return player

    def _card(self, card_id: str) -> dict:
        card = catalog.index(self.world["card_catalog"]).get(card_id)
        if card is None:
            raise OpError("not_found", f"no card '{card_id}' in the catalogue")
        return card

    def effective_rules(self, player) -> dict:
        return rules.effective(self.world["rules"], player.get("rules"))

    def _create_player(self, player_id: str, name: str) -> dict:
        name = str(name)[:60]
        if player_id in self.world["players"]:
            raise OpError("bad_request", f"player '{player_id}' already exists")
        s = self.world["settings"]
        player = {
            "profile": {"player_id": player_id, "name": name, "level": 1},
            "cards": [],
            "decks": [],
            "resources": {r: int(s["starting_resources"].get(r, 0)) for r in self.world["resource_types"]},
            "energy": dict(s["starting_energy"]),
            "rules": {},
            "battle": None,
        }
        self.world["players"][player_id] = player
        return player

    def _server_info(self, params):
        return {**self.world["server"], "card_source": self.world.get("card_source", "")}

    def _players_list(self, params):
        return [p["profile"] for p in self.world["players"].values()]

    def _player_get(self, params):
        return self._player(params)["profile"]

    def _player_create(self, params):
        player = self._create_player(_require_id(params, "player_id"), str(params.get("name") or "Test Player"))
        self._save()
        return player["profile"]

    def _cards_catalog(self, params):
        return self.world["card_catalog"]

    def _player_cards_get(self, params):
        return self._player(params)["cards"]

    def _player_cards_set(self, params):
        player = self._player(params)
        card = self._card(_require(params, "card_id"))
        entry = next((c for c in player["cards"] if c["card_id"] == card["card_id"]), None)
        if params.get("remove") is True:
            if entry is not None:
                player["cards"].remove(entry)
                self._remove_from_decks(player, card["card_id"])
                self._save()
            return {"card_id": card["card_id"], "removed": True}
        level = copies = None
        if "level" in params:
            level = _require(params, "level", int)
            if not 1 <= level <= card["max_level"]:
                raise OpError("bad_request", f"level must be between 1 and {card['max_level']}")
        if "copies" in params:
            copies = _require(params, "copies", int)
            if copies < 0:
                raise OpError("bad_request", "copies cannot be negative")
        if entry is None:
            entry = {"card_id": card["card_id"], "level": 1, "copies": 0}
            player["cards"].append(entry)
        if not card.get("collectible", True) and (copies or 0) > 0:
            raise OpError("bad_request", f"{card['name']} is a summoned unit created by other cards; "
                                         "it cannot be collected")
        if level is not None:
            entry["level"] = level
        if copies is not None:
            entry["copies"] = copies
        self._save()
        return entry

    @staticmethod
    def _remove_from_decks(player, card_id):
        for deck in player["decks"]:
            if card_id in deck["card_ids"]:
                deck["card_ids"].remove(card_id)

    def _player_decks_get(self, params):
        return self._player(params)["decks"]

    def _player_decks_set(self, params):
        player = self._player(params)
        deck_id = _require_id(params, "deck_id")
        card_ids = _require(params, "card_ids", list)
        if not all(isinstance(c, str) for c in card_ids):
            raise OpError("bad_request", "card_ids must be a list of card ids")
        by_id_all = catalog.index(self.world["card_catalog"])
        summons = [by_id_all[c]["name"] for c in card_ids if c in by_id_all and not by_id_all[c].get("collectible", True)]
        if summons:
            raise OpError("bad_request", "summoned units cannot be put in a deck: " + ", ".join(summons))
        s = self.world["settings"]
        by_id = catalog.index(self.world["card_catalog"])
        if s.get("enforce_deck_rules", True):
            warnings = catalog.check_deck(card_ids, by_id, s["deck_size"], s["max_themes"])
        else:
            unknown = [c for c in card_ids if c not in by_id]
            if unknown:
                raise OpError("bad_request", f"unknown card ids: {', '.join(map(str, unknown))}")
            warnings = []
        if not self.effective_rules(player)["allow_any_card_in_decks"]:
            owned = {c["card_id"] for c in player["cards"] if c.get("copies", 0) > 0}
            missing = [c for c in card_ids if c not in owned]
            if missing:
                raise OpError("bad_request", f"the player does not own: {', '.join(missing)} "
                                             "(turn on the rule allow_any_card_in_decks to skip this check)")
        deck = next((d for d in player["decks"] if d["deck_id"] == deck_id), None)
        if deck is None:
            deck = {"deck_id": deck_id}
            player["decks"].append(deck)
        deck["name"] = str(params.get("name", deck.get("name", deck_id)))[:60]
        deck["card_ids"] = list(card_ids)
        deck["warnings"] = warnings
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
        economy.check_balance(resource, amount, self.world["settings"]["resource_caps"])
        player["resources"][resource] = amount
        self._save()
        return self._player_resources_get(params)

    def _player_energy_get(self, params):
        return self._player(params)["energy"]

    def _player_energy_set(self, params):
        """In the sandbox, energy means battle energy: `current` is what a battle starts with,
        `max` the capacity, `regen_seconds` the seconds per energy point. A running battle is
        updated at once."""
        player = self._player(params)
        new = dict(player["energy"])
        for key in ENERGY_KEYS:
            if key in params:
                value = _require(params, key, int)
                if value < 0:
                    raise OpError("bad_request", f"{key} cannot be negative")
                new[key] = value
        if new["regen_seconds"] < 1:
            raise OpError("bad_request", "regen_seconds must be at least 1")
        new["current"] = min(new["current"], new["max"])
        player["energy"] = new
        if player.get("battle"):
            energy.set_energy(player["battle"], maximum=new["max"], regen_seconds=new["regen_seconds"],
                              current=params["current"] if "current" in params else None)
        self._save()
        return new

    def _rules_get(self, params):
        return self.world["rules"]

    def _rules_set(self, params):
        rule = _require(params, "rule")
        if rule not in rules.RULE_NAMES:
            raise OpError("bad_request", f"unknown rule '{rule}'")
        self.world["rules"][rule] = _require(params, "value", bool)
        self._save()
        return self.world["rules"]

    def _player_rules_get(self, params):
        player = self._player(params)
        return {**self.effective_rules(player), "account_only": dict(player.get("rules") or {})}

    def _player_rules_set(self, params):
        player = self._player(params)
        rule = _require(params, "rule")
        if rule not in rules.RULE_NAMES:
            raise OpError("bad_request", f"unknown rule '{rule}'")
        player.setdefault("rules", {})[rule] = _require(params, "value", bool)
        self._save()
        return self._player_rules_get(params)

    # Owner actions for the sandbox page ----------------------------------------------------

    def owner_actions(self) -> dict:
        return {
            "card.unlock": self._own_unlock, "card.remove": self._own_remove,
            "card.set": self._player_cards_set, "card.upgrade": self._own_upgrade,
            "deck.save": self._player_decks_set, "deck.delete": self._own_deck_delete,
            "wallet.adjust": self._own_wallet_adjust, "wallet.set": self._player_resources_set,
            "player.reset": self._own_player_reset, "player.create": self._player_create,
            "rules.player": self._player_rules_set, "rules.server": self._rules_set,
            "energy.set": self._player_energy_set,
            "settings.set": self._own_settings_set, "world.reset": self._own_world_reset,
            "battle.start": self._own_battle_start, "battle.play": self._own_battle_play,
            "battle.defeat": self._own_battle_defeat, "battle.refill": self._own_battle_refill,
            "battle.overtime": self._own_battle_overtime, "battle.end": self._own_battle_end,
            "notices.clear": self._own_notices_clear,
        }

    def owner_action(self, action: str, params: dict):
        handler = self.owner_actions().get(action)
        if handler is None:
            raise OpError("unknown_op", f"unknown sandbox action '{action}'")
        if not isinstance(params, dict):
            raise OpError("bad_request", "parameters must be an object")
        with self._lock:
            try:
                handler(params)
            except catalog.RuleError as exc:
                raise OpError("bad_request", str(exc))
            return self.view(params.get("player_id") or DEFAULT_PLAYER)

    def _own_unlock(self, params):
        copies = params.get("copies", 1)
        if isinstance(copies, bool) or not isinstance(copies, int) or copies < 1:
            raise OpError("bad_request", "copies must be a whole number of at least 1")
        return self._player_cards_set({**params, "copies": copies})

    def _own_remove(self, params):
        return self._player_cards_set({**params, "remove": True})

    def _own_upgrade(self, params):
        player = self._player(params)
        card = self._card(_require(params, "card_id"))
        entry = next((c for c in player["cards"] if c["card_id"] == card["card_id"] and c["copies"] > 0), None)
        if entry is None:
            raise OpError("bad_request", f"{card['name']} is not unlocked")
        if entry["level"] >= card["max_level"]:
            raise OpError("bad_request", f"{card['name']} is already at the maximum level {card['max_level']}")
        cost = economy.upgrade_cost(card, entry["level"], self.world["settings"]["upgrade_costs"])
        if not self.effective_rules(player)["ignore_resource_costs"]:
            economy.pay(player["resources"], cost)
        entry["level"] += 1
        self._save()

    def _own_deck_delete(self, params):
        player = self._player(params)
        deck_id = _require(params, "deck_id")
        player["decks"] = [d for d in player["decks"] if d["deck_id"] != deck_id]
        self._save()

    def _own_wallet_adjust(self, params):
        player = self._player(params)
        resource = _require(params, "resource")
        current = player["resources"].get(resource, 0)
        self._player_resources_set({"player_id": player["profile"]["player_id"], "resource": resource,
                                    "amount": current + _require(params, "delta", int)})

    def _own_player_reset(self, params):
        player_id = _require(params, "player_id")
        name = self._player(player_id)["profile"]["name"]
        del self.world["players"][player_id]
        self._create_player(player_id, name)
        self._save()

    def _own_settings_set(self, params):
        s = self.world["settings"]
        values = params.get("values")
        if not isinstance(values, dict):
            raise OpError("bad_request", "parameter 'values' must be an object")
        for key, value in values.items():
            if key not in s:
                raise OpError("bad_request", f"unknown setting '{key}'")
            if isinstance(s[key], bool):
                if not isinstance(value, bool):
                    raise OpError("bad_request", f"{key} must be true or false")
            elif isinstance(s[key], int):
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise OpError("bad_request", f"{key} must be a whole number of at least 1")
            elif isinstance(s[key], dict):
                if not isinstance(value, dict):
                    raise OpError("bad_request", f"{key} must be an object")
                value = self._check_mapping(key, value)
            s[key] = value
        if "resource_caps" in values:
            # A new limit also applies to balances already above it.
            for player in self.world["players"].values():
                for r, cap in s["resource_caps"].items():
                    if cap > 0 and player["resources"].get(r, 0) > cap:
                        player["resources"][r] = cap
        if "max_card_level" in values:
            for card in self.world["card_catalog"]:
                card["max_level"] = s["max_card_level"]
            for player in self.world["players"].values():
                for entry in player["cards"]:
                    entry["level"] = min(entry["level"], s["max_card_level"])
        self._save()

    def _check_mapping(self, key, value):
        def whole(v, what):
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise OpError("bad_request", f"{what} must be a whole number of at least 0")
            return v
        if key in ("starting_resources", "resource_caps"):
            unknown = [r for r in value if r not in self.world["resource_types"]]
            if unknown:
                raise OpError("bad_request", f"unknown resources: {', '.join(unknown)}")
            return {r: whole(v, r) for r, v in value.items()}
        if key == "starting_energy":
            out = {k: whole(value.get(k, self.world["settings"]["starting_energy"][k]), k) for k in ENERGY_KEYS}
            if out["regen_seconds"] < 1:
                raise OpError("bad_request", "regen_seconds must be at least 1")
            return out
        if key == "upgrade_costs":
            return {rarity: {k: whole(row.get(k, 0), f"{rarity} {k}") for k in ("coins",) + economy.MATERIAL_TIERS}
                    for rarity, row in value.items() if rarity in catalog.RARITIES}
        return value

    def _own_notices_clear(self, params):
        self.world["notices"] = []
        self._save()

    def _own_world_reset(self, params):
        self.reset()

    # Battle simulation

    def _own_battle_start(self, params):
        player = self._player(params)
        deck = next((d for d in player["decks"] if d["deck_id"] == _require(params, "deck_id")), None)
        if deck is None:
            raise OpError("not_found", "no such deck")
        e = player["energy"]
        player["battle"] = energy.new_battle(deck["deck_id"], deck["card_ids"], e["current"], e["max"],
                                             e["regen_seconds"], self.world["settings"]["hand_size"])
        self._save()

    def _battle(self, player):
        if not player.get("battle"):
            raise OpError("bad_request", "no battle is running")
        return player["battle"]

    def _own_battle_play(self, params):
        player = self._player(params)
        battle = self._battle(player)
        card = self._card(_require(params, "card_id"))
        cost = 0 if self.effective_rules(player)["ignore_energy_costs"] else catalog.energy_cost(card)
        energy.play(battle, card, cost, catalog.is_spell(card))
        self._save()

    def _own_battle_defeat(self, params):
        energy.defeat(self._battle(self._player(params)), _require(params, "uid", int))
        self._save()

    def _own_battle_refill(self, params):
        energy.refill(self._battle(self._player(params)))
        self._save()

    def _own_battle_overtime(self, params):
        energy.set_energy(self._battle(self._player(params)), overtime=_require(params, "value", bool))
        self._save()

    def _own_battle_end(self, params):
        self._player(params)["battle"] = None
        self._save()

    # Read model for the sandbox page -----------------------------------------------------

    def view(self, player_id: str = DEFAULT_PLAYER) -> dict:
        with self._lock:
            player = self.world["players"].get(player_id)
            out = {
                "revision": self.revision,
                "server": self._server_info({}),
                "settings": copy.deepcopy(self.world["settings"]),
                "resource_types": self.world["resource_types"],
                "resource_labels": self.world["resource_labels"],
                "theme_colors": catalog.THEME_COLORS,
                "server_rules": dict(self.world["rules"]),
                "players": self._players_list({}),
                "player": None,
                "now": time.time(),
                "notices": list(self.world.get("notices", [])),
            }
            if player is not None:
                p = copy.deepcopy(player)
                p["effective_rules"] = self.effective_rules(player)
                p["battle"] = energy.snapshot(player["battle"]) if player.get("battle") else None
                by_id = catalog.index(self.world["card_catalog"])
                costs = self.world["settings"]["upgrade_costs"]
                p["upgrade_costs"] = {c["card_id"]: economy.upgrade_cost(by_id[c["card_id"]], c["level"], costs)
                                      for c in player["cards"] if c["card_id"] in by_id}
                out["player"] = p
            return out


# One store per file, shared by the plugin connection and the sandbox page.
_stores = {}
_stores_lock = threading.Lock()


def get_store(path: Path) -> SandboxStore:
    key = str(Path(path).resolve())
    with _stores_lock:
        if key not in _stores:
            _stores[key] = SandboxStore(Path(path))
        return _stores[key]
