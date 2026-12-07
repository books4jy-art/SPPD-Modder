"""Battle energy and card cycling while playing a deck.

From the fan wiki: players start a battle with 8 energy and hold at most 10; energy production
doubles in the last minute and overtime; a hand holds 5 cards; spells go straight back into
the deck after being played, characters go back after they die.
The regeneration speed is NOT on the wiki: DEFAULT_REGEN_SECONDS is an assumption.

A battle is a plain dict. Energy is not ticked by a timer: it is worked out from the time of
the last change, so the state can be saved and shown anywhere.
"""

import random
import time

from .catalog import HAND_SIZE, RuleError

DEFAULT_START = 8
DEFAULT_MAX = 10
DEFAULT_REGEN_SECONDS = 3  # assumption
OVERTIME_FACTOR = 2


def _now(now):
    return time.time() if now is None else now


def energy_now(battle: dict, now: float = None) -> float:
    rate = OVERTIME_FACTOR if battle.get("overtime") else 1
    gained = max(0.0, _now(now) - battle["t_ref"]) / max(battle["regen_seconds"], 0.001) * rate
    return min(float(battle["max"]), battle["base"] + gained)


def _rebase(battle: dict, now: float) -> None:
    battle["base"] = energy_now(battle, now)
    battle["t_ref"] = now


def new_battle(deck_id: str, card_ids: list, start: int, maximum: int, regen_seconds: int,
               hand_size: int = HAND_SIZE, seed: int = None, now: float = None) -> dict:
    if not card_ids:
        raise RuleError("the deck is empty")
    order = list(card_ids)
    random.Random(seed).shuffle(order)
    return {
        "deck_id": deck_id, "hand": order[:hand_size], "queue": order[hand_size:], "field": [],
        "base": float(min(start, maximum)), "t_ref": _now(now), "max": maximum,
        "regen_seconds": regen_seconds, "overtime": False, "next_uid": 1,
        "played": 0, "energy_spent": 0, "log": [], "hand_size": hand_size,
    }


def play(battle: dict, card: dict, cost: int, spell: bool, now: float = None) -> None:
    now = _now(now)
    card_id = card["card_id"]
    if card_id not in battle["hand"]:
        raise RuleError(f"{card['name']} is not in your hand")
    available = energy_now(battle, now)
    if available + 1e-9 < cost:
        raise RuleError(f"not enough energy: {card['name']} costs {cost}, you have {int(available)}")
    _rebase(battle, now)
    battle["base"] -= cost
    battle["hand"].remove(card_id)
    if battle["queue"]:
        battle["hand"].append(battle["queue"].pop(0))
    if spell:
        battle["queue"].append(card_id)  # spells go straight back into the deck
    else:
        battle["field"].append({"uid": battle["next_uid"], "card_id": card_id})
        battle["next_uid"] += 1
    battle["played"] += 1
    battle["energy_spent"] += cost
    battle["log"] = (battle["log"] + [f"played {card['name']} for {cost}"])[-20:]


def defeat(battle: dict, uid: int) -> None:
    """A character on the field dies and goes back into the deck."""
    unit = next((u for u in battle["field"] if u["uid"] == uid), None)
    if unit is None:
        raise RuleError("no such unit on the field")
    battle["field"].remove(unit)
    if len(battle["hand"]) < battle.get("hand_size", HAND_SIZE) and not battle["queue"]:
        battle["hand"].append(unit["card_id"])
    else:
        battle["queue"].append(unit["card_id"])


def refill(battle: dict, now: float = None) -> None:
    now = _now(now)
    battle["base"], battle["t_ref"] = float(battle["max"]), now


def set_energy(battle: dict, now: float = None, current: int = None, maximum: int = None,
               regen_seconds: int = None, overtime: bool = None) -> None:
    now = _now(now)
    _rebase(battle, now)
    if maximum is not None:
        battle["max"] = maximum
    if regen_seconds is not None:
        battle["regen_seconds"] = regen_seconds
    if overtime is not None:
        battle["overtime"] = bool(overtime)
    if current is not None:
        battle["base"] = float(current)
    battle["base"] = min(battle["base"], float(battle["max"]))


def snapshot(battle: dict, now: float = None) -> dict:
    now = _now(now)
    out = {k: v for k, v in battle.items() if k not in ("base", "t_ref")}
    out["energy"] = round(energy_now(battle, now), 3)
    out["server_time"] = now
    return out
