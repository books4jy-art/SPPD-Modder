"""Where each sandbox mechanic comes from, so documented facts and guesses are never confused.

status:
  "documented"     stated on the fan wiki (link in `source`). Not checked against the 5.4.2
                   game files, which are encrypted; the wiki describes the live game over time.
  "assumption"     not documented anywhere available; a value picked so the sandbox works.
  "not_simulated"  a real mechanic the sandbox does not model.
configurable: where the value can be changed in the sandbox (None = fixed in code).
"""

WIKI = "https://southparkphonedestroyer.fandom.com/wiki/"

FACTS = [
    # Decks and hand
    {"id": "deck_size", "topic": "Decks", "text": "A deck has 12 cards.", "value": 12,
     "status": "documented", "source": WIKI + "Basics", "configurable": "Sandbox settings → Deck size"},
    {"id": "deck_themes", "topic": "Decks", "text": "A deck uses up to 2 themes plus Neutral cards.", "value": 2,
     "status": "documented", "source": WIKI + "Basics", "configurable": "Sandbox settings → Themes per deck"},
    {"id": "deck_unique", "topic": "Decks", "text": "Each card appears at most once in a deck.", "value": 1,
     "status": "assumption", "source": "", "configurable": None},
    {"id": "deck_owned", "topic": "Decks", "text": "Only owned, collectible cards can go in a deck.", "value": None,
     "status": "assumption", "source": "", "configurable": "Rule allow_any_card_in_decks"},
    {"id": "hand_size", "topic": "Battle", "text": "Players start with 5 cards in hand.", "value": 5,
     "status": "documented", "source": WIKI + "Basics", "configurable": "Sandbox settings → Hand size"},
    {"id": "card_cycle", "topic": "Battle",
     "text": "Spells go back into the deck at once after being played; characters when they die.",
     "value": None, "status": "documented", "source": WIKI + "Basics", "configurable": None},
    # Energy
    {"id": "energy_start", "topic": "Energy", "text": "Battles start with 8 energy.", "value": 8,
     "status": "documented", "source": WIKI + "Energy", "configurable": "Energy & rules / Energy Lab"},
    {"id": "energy_max", "topic": "Energy", "text": "At most 10 energy can be held.", "value": 10,
     "status": "documented", "source": WIKI + "Energy", "configurable": "Energy & rules / Energy Lab"},
    {"id": "energy_double", "topic": "Energy",
     "text": "Energy production doubles in the last minute and in overtime.", "value": 2,
     "status": "documented", "source": WIKI + "Energy",
     "configurable": "Battle → Overtime button (switched by hand; there is no battle clock)"},
    {"id": "energy_regen", "topic": "Energy", "text": "One energy point every 3 seconds.", "value": 3,
     "status": "assumption", "source": "", "configurable": "Energy & rules / Energy Lab"},
    # Cards and upgrades
    {"id": "card_facts", "topic": "Cards",
     "text": "Card names, themes, classes, rarities, energy costs and unlock ranks.", "value": None,
     "status": "documented", "source": WIKI + "Cards",
     "configurable": None},
    {"id": "card_unknown_fields", "topic": "Cards",
     "text": "Some cards have fields the wiki leaves empty or 'TBA'; they are marked 'unconfirmed' on the card.",
     "value": None, "status": "documented", "source": WIKI + "Cards", "configurable": None},
    {"id": "summons", "topic": "Cards",
     "text": "Summoned units (e.g. Snake) are listed but cannot be collected or put in decks.", "value": None,
     "status": "documented", "source": WIKI + "Category:Summon_Cards", "configurable": None},
    {"id": "max_level", "topic": "Cards", "text": "Cards can be upgraded to level 7.", "value": 7,
     "status": "assumption", "source": "", "configurable": "Sandbox settings → Maximum card level"},
    {"id": "upgrade_costs", "topic": "Cards",
     "text": "Upgrade costs (coins and theme materials, rising with level).", "value": None,
     "status": "assumption", "source": "", "configurable": "Sandbox settings → Upgrade costs"},
    {"id": "card_stats", "topic": "Cards", "text": "Health, attack, speed and how they grow with level.",
     "value": None, "status": "not_simulated", "source": "", "configurable": None},
    # Currencies
    {"id": "currencies", "topic": "Currencies",
     "text": "Cartman Coins, Cartman Cash, PvP Tickets, and bronze/silver/gold upgrade materials per theme.",
     "value": None, "status": "documented", "source": WIKI + "Upgrade_Materials", "configurable": None},
    {"id": "starting_balances", "topic": "Currencies", "text": "Starting balances of a new test player.",
     "value": None, "status": "assumption", "source": "", "configurable": "Sandbox settings → Starting resources"},
    {"id": "resource_caps", "topic": "Currencies", "text": "Highest allowed balance per resource (none by default).",
     "value": None, "status": "assumption", "source": "", "configurable": "Sandbox settings → Resource caps"},
    # Not modelled
    {"id": "combat", "topic": "Battle",
     "text": "Combat, movement, abilities, the 3-minute clock, health bars, PvP and ranks.", "value": None,
     "status": "not_simulated", "source": WIKI + "Basics", "configurable": None},
    {"id": "one_version", "topic": "Battle",
     "text": "Only one version of a character can be on the field at a time.", "value": None,
     "status": "not_simulated", "source": WIKI + "Basics", "configurable": None},
]

STATUSES = ("documented", "assumption", "not_simulated")


def facts() -> list:
    return [dict(f) for f in FACTS]


def card_certainty(card: dict) -> dict:
    """{"uncertain": [...fields...], "label": "..."} for one card."""
    fields = list(card.get("uncertain") or [])
    return {"uncertain": fields,
            "label": ("unconfirmed: " + ", ".join(fields)) if fields else "as documented on the wiki"}
