#!/usr/bin/env python3
"""Build the sandbox card database from the South Park: Phone Destroyer fan wiki.

    python tools/fetch_wiki_cards.py            (writes canvas/data/sppd_cards.json)

Only facts from each card page's {{CardInfo}} box are kept: name, theme, class, rarity,
energy cost, unlock rank and the short effect line. No images or article text are copied.
The wiki is community-written (CC BY-SA) and may not match game version 5.4.2 exactly.
"""

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://southparkphonedestroyer.fandom.com/api.php"
SITE = "https://southparkphonedestroyer.fandom.com/wiki/"
THEMES = ["Adventure", "Sci-Fi", "Mystical", "Fantasy", "Superheroes", "Neutral"]
OUT = Path(__file__).resolve().parent.parent / "canvas" / "data" / "sppd_cards.json"
USER_AGENT = "SPPD-Modder-card-import/1.0 (sandbox test data)"


def api(**params):
    params.update(format="json", formatversion="2")
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def pages_in_category(category):
    titles, cont = [], {}
    while True:
        data = api(action="query", list="categorymembers", cmtitle="Category:" + category,
                   cmtype="page", cmlimit="500", **cont)
        titles += [m["title"] for m in data["query"]["categorymembers"]]
        if "continue" not in data:
            return titles
        cont = {"cmcontinue": data["continue"]["cmcontinue"]}


def wikitext(titles):
    """Returns {title: wikitext} for up to 50 titles per request."""
    out = {}
    for i in range(0, len(titles), 50):
        data = api(action="query", prop="revisions", rvprop="content", rvslots="main",
                   titles="|".join(titles[i:i + 50]))
        for page in data["query"]["pages"]:
            revs = page.get("revisions")
            if revs:
                out[page["title"]] = revs[0]["slots"]["main"]["content"]
        time.sleep(0.5)
    return out


CLASSES = {"Fighter", "Ranged", "Tank", "Assassin", "Spell", "Totem", "Trap"}
RARITIES = {"Common", "Rare", "Epic", "Legendary"}


def card_info(text):
    m = re.search(r"\{\{\s*CardInfo(.*?)\}\}", text, re.S)
    if not m:
        return None
    fields = {}
    for part in m.group(1).split("|"):
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key.strip().lower()] = clean(value)
    return fields


def clean(value):
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", value)  # [[link|text]] -> text
    value = re.sub(r"'{2,}", "", value)
    return " ".join(value.split())


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def to_int(value):
    m = re.match(r"\d+", value or "")
    return int(m.group()) if m else None


def main():
    titles = {}
    for theme in THEMES:
        for title in pages_in_category(theme):
            titles.setdefault(title, theme)
    texts = wikitext(sorted(titles))
    cards, skipped = [], []
    for title, text in sorted(texts.items()):
        info = card_info(text)
        rarity = (info or {}).get("rarity", "").capitalize()
        if rarity not in RARITIES:
            skipped.append(title)  # theme pages, other non-card pages, unreleased "TBA" cards
            continue
        theme = info.get("theme") if info.get("theme") in THEMES else titles[title]
        cls = info.get("class", "").capitalize()
        cls = {"Range": "Ranged"}.get(cls, cls)
        card = {
            "card_id": slug(info.get("title1") or title),
            "name": info.get("title1") or title,
            "theme": theme,
            "class": cls if cls in CLASSES else "",
            "rarity": rarity,
            "cost": to_int(info.get("energy_cost")),
            "unlocked_at_rank": to_int(info.get("unlocked_at_rank")),
            "effect": info.get("effect", ""),
            "source": SITE + urllib.parse.quote(title.replace(" ", "_")),
        }
        cards.append(card)
    seen = set()
    cards = [c for c in cards if not (c["card_id"] in seen or seen.add(c["card_id"]))]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "source": "South Park: Phone Destroyer Wiki (" + SITE + "), community content under CC BY-SA. "
                  "Facts from each card's info box only; may differ from game version 5.4.2.",
        "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "cards": cards,
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(cards)} cards written to {OUT}; skipped {len(skipped)} non-card pages: {', '.join(skipped)}")


if __name__ == "__main__":
    sys.exit(main())
