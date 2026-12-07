"""Card database and deck rules.

Card facts come from the South Park: Phone Destroyer fan wiki (see data/sppd_cards.json and
tools/fetch_wiki_cards.py). Deck rules are from the wiki's "Basics" and "Themes" pages:
a deck has 12 cards from up to 2 themes plus Neutral. The maximum card level is NOT on the
wiki; DEFAULT_MAX_LEVEL is an assumption and can be changed in the sandbox settings.
"""

import json
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "sppd_cards.json"

THEMES = ["Adventure", "Sci-Fi", "Mystical", "Fantasy", "Superheroes", "Neutral"]
NEUTRAL = "Neutral"
# Card colours per theme, as described on the wiki's Themes page.
THEME_COLORS = {"Adventure": "#2f6fd6", "Sci-Fi": "#e8862a", "Mystical": "#3aa655",
                "Fantasy": "#d23a3a", "Superheroes": "#e05aa8", "Neutral": "#8a8a8a"}
RARITIES = ["Common", "Rare", "Epic", "Legendary"]
CLASSES = ["Fighter", "Ranged", "Tank", "Assassin", "Spell", "Totem", "Trap"]

DECK_SIZE = 12          # wiki: "Every deck consists of 12 cards"
MAX_THEMES = 2          # wiki: "up to 2 different themes plus neutral cards"
HAND_SIZE = 5           # wiki: "Both players start the game with 5 cards in their hand"
DEFAULT_MAX_LEVEL = 7   # assumption (not on the wiki)


class RuleError(ValueError):
    """A game rule was broken; the message is shown to the user."""


def load_catalog(max_level: int = DEFAULT_MAX_LEVEL, path: Path = DATA_FILE) -> dict:
    """Returns {"source": str, "fetched": str, "cards": [card, ...]} with max_level filled in."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cards = []
    for card in data["cards"]:
        card = dict(card)
        card.setdefault("max_level", max_level)
        cards.append(card)
    return {"source": data.get("source", ""), "fetched": data.get("fetched", ""), "cards": cards}


def index(cards: list) -> dict:
    return {c["card_id"]: c for c in cards}


def is_spell(card: dict) -> bool:
    return card.get("class") == "Spell"


def energy_cost(card: dict) -> int:
    """The card's energy cost; unknown costs (missing on the wiki) count as 0."""
    cost = card.get("cost")
    return cost if isinstance(cost, int) and cost >= 0 else 0


def check_deck(card_ids: list, cards_by_id: dict, deck_size: int = DECK_SIZE, max_themes: int = MAX_THEMES) -> list:
    """Raises RuleError if the deck breaks the rules. Returns a list of warnings (e.g. not full yet)."""
    unknown = [c for c in card_ids if c not in cards_by_id]
    if unknown:
        raise RuleError("unknown card ids: " + ", ".join(map(str, unknown)))
    dupes = sorted({c for c in card_ids if card_ids.count(c) > 1})
    if dupes:
        raise RuleError("a deck can hold each card only once: " + ", ".join(dupes))
    if len(card_ids) > deck_size:
        raise RuleError(f"a deck holds at most {deck_size} cards (this one has {len(card_ids)})")
    themes = sorted({cards_by_id[c]["theme"] for c in card_ids} - {NEUTRAL})
    if len(themes) > max_themes:
        raise RuleError(f"a deck can use at most {max_themes} themes plus Neutral (this one uses {', '.join(themes)})")
    warnings = []
    if len(card_ids) < deck_size:
        warnings.append(f"the deck has {len(card_ids)} of {deck_size} cards")
    return warnings
