"""Currencies, balances, limits and card upgrade costs.

Currencies are from the fan wiki: Cartman Coins (basic), Cartman Cash (premium), PvP Tickets,
and Bronze/Silver/Gold upgrade materials for each theme ("Each theme has its own set of
upgrade materials"). The wiki gives NO upgrade cost numbers, so DEFAULT_UPGRADE_COSTS are
placeholders for testing; the sandbox lets you edit them.
"""

import re

from .catalog import THEMES, RuleError

BASE_CURRENCIES = {"coins": "Cartman Coins", "cash": "Cartman Cash", "pvp_tickets": "PvP Tickets"}
MATERIAL_TIERS = ("bronze", "silver", "gold")


def theme_key(theme: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", theme.lower()).strip("_")


def material_id(theme: str, tier: str) -> str:
    return f"{theme_key(theme)}_{tier}"


def resource_types() -> list:
    return list(BASE_CURRENCIES) + [material_id(t, tier) for t in THEMES for tier in MATERIAL_TIERS]


def resource_labels() -> dict:
    labels = dict(BASE_CURRENCIES)
    for theme in THEMES:
        for tier in MATERIAL_TIERS:
            labels[material_id(theme, tier)] = f"{theme} {tier.capitalize()} material"
    return labels


# Sandbox starting balances (a testing choice, not game values).
DEFAULT_STARTING = {"coins": 5000, "cash": 100, "pvp_tickets": 100,
                    **{material_id(t, tier): n for t in THEMES for tier, n in zip(MATERIAL_TIERS, (20, 5, 1))}}

# Placeholder upgrade costs per rarity, multiplied by the card's current level.
DEFAULT_UPGRADE_COSTS = {
    "Common": {"coins": 100, "bronze": 2, "silver": 0, "gold": 0},
    "Rare": {"coins": 200, "bronze": 3, "silver": 1, "gold": 0},
    "Epic": {"coins": 400, "bronze": 4, "silver": 2, "gold": 1},
    "Legendary": {"coins": 800, "bronze": 5, "silver": 3, "gold": 2},
}


def upgrade_cost(card: dict, current_level: int, table: dict) -> dict:
    """Resources needed to raise `card` from `current_level` to the next level."""
    row = table.get(card.get("rarity"), {})
    cost = {}
    if row.get("coins"):
        cost["coins"] = int(row["coins"]) * current_level
    for tier in MATERIAL_TIERS:
        if row.get(tier):
            cost[material_id(card["theme"], tier)] = int(row[tier]) * current_level
    return cost


def missing(balances: dict, cost: dict) -> dict:
    return {r: n - balances.get(r, 0) for r, n in cost.items() if balances.get(r, 0) < n}


def pay(balances: dict, cost: dict) -> None:
    short = missing(balances, cost)
    if short:
        raise RuleError("not enough " + ", ".join(f"{r} (need {n} more)" for r, n in short.items()))
    for r, n in cost.items():
        balances[r] = balances.get(r, 0) - n


def check_balance(resource: str, amount: int, caps: dict) -> None:
    """Raises RuleError if `amount` is negative or above the sandbox limit for `resource`."""
    if amount < 0:
        raise RuleError("amount cannot be negative")
    cap = caps.get(resource)
    if isinstance(cap, int) and cap > 0 and amount > cap:
        raise RuleError(f"{resource} cannot be above {cap} (sandbox resource limit)")
