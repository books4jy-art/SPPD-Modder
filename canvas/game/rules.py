"""Development rules: switches that lift normal game restrictions for testing.

A rule applies to a player when it is on server-wide OR for that player's account.
"""

RULE_NAMES = ("ignore_resource_costs", "ignore_energy_costs", "allow_any_card_in_decks")
DEFAULT_RULES = {name: False for name in RULE_NAMES}


def effective(server_rules: dict, account_rules: dict = None) -> dict:
    out = {name: bool(server_rules.get(name)) for name in RULE_NAMES}
    for name, value in (account_rules or {}).items():
        if name in out:
            out[name] = out[name] or bool(value)
    return out
