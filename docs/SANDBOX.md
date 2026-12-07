# SPPD Sandbox

A local, isolated practice world for testing plugins and ideas. It never contacts any server:
everything is stored in `data/sandbox/` on your computer or phone. Open it with the
**Sandbox** button in the header (or `/sandbox`).

## What it simulates

| System | Details |
|---|---|
| Cards | 174 collectible cards and 4 summoned units (listed, never collectible) with name, theme, class, rarity, energy cost and wiki link. Unlock, remove, set level and copies, upgrade (costs coins and theme materials). |
| Decks | 12 cards, at most 2 themes plus Neutral, no duplicates. Rules can be switched off. |
| Currencies | Cartman Coins, Cartman Cash, PvP Tickets and bronze/silver/gold materials for each theme. Starting balances and caps are configurable; values persist. |
| Battle energy | Starts at 8, maximum 10, one point every 3 s, double speed in overtime. Hand of 5; spells return to the deck at once, characters when defeated. Refill, overtime, profiles (Energy Lab). |
| Rules | `ignore_resource_costs`, `ignore_energy_costs`, `allow_any_card_in_decks`, … per server and per player. |
| Players | Several test players; reset one to the starting state. |

The page updates live: when a plugin (Card Lab, Test Resources, Energy Lab) changes the sandbox,
the sandbox page shows it within a second, and the other way round.

## Where the data comes from

- Card list: the South Park: Phone Destroyer fan wiki (CC BY-SA), card infobox fields only,
  fetched with `tools/fetch_wiki_cards.py` into `canvas/data/sppd_cards.json`. Each card links
  to its wiki page. It describes the game as the wiki documents it, which may differ in places
  from 5.4.2.
- **Assumptions, not taken from the game** (all changeable under *Sandbox settings*): maximum
  card level 7, energy regeneration 3 s, upgrade costs (placeholder table per rarity).
- No game files, artwork or encrypted configuration are used.

## Documented, assumed, configurable

The **About the data** tab lists every mechanic with its status (also in
`canvas/game/facts.py`, checked by the tests against the values the code uses):

- **Documented** on the fan wiki, with a link: 12-card decks, 2 themes + Neutral, hand of 5,
  start 8 / max 10 energy, double energy in the last minute and overtime, spells and characters
  returning to the deck, currencies and theme materials, card facts.
- **Assumed** (not documented anywhere available): maximum level 7, 3 s regeneration, upgrade
  costs, starting balances, each card at most once per deck. Settings show a **WIKI** or
  **ASSUMED** tag next to these values.
- **Not simulated**: combat, abilities, card stats, the match clock, ranks, packs.

Cards whose wiki infobox leaves a field empty or "TBA" carry an `uncertain` list in
`canvas/data/sppd_cards.json` and show a **?** (19 collectible cards, mostly unknown unlock
rank). *Unconfirmed only* in the collection filter lists them.

### Catalogue review

`tools/fetch_wiki_cards.py` reads the six theme categories, keeps pages with a valid rarity,
marks the wiki's *Summon Cards* as not collectible, uses the page title where the infobox name
is censored ("The C***" → The Coon), and checks coverage against every page that uses the card
infobox. Pages left out on purpose: campaign-only enemies and totems, unreleased "TBA" cards,
boss-only spells, a few non-card pages (listed as `not_imported` in the data file). The tests
check there are no duplicate ids, names or pages and that every missing value is flagged.

When an app update brings a corrected card list, saved sandboxes are updated on start: renamed
cards keep their level and copies, cards that are no longer collectible leave collections and
decks, and a notice says what changed. A damaged sandbox file is kept aside and a new one is
started, with a notice.

## Local tester tokens

The sandbox checks plugin requests the same way an operator's server checks a tester token:

- On first start a tester identity (`local-tester`) and a token starting `sbx_` are created and
  the sandbox connection uses it automatically.
- The **Access** tab issues more tokens with chosen permission groups (`profile`, `cards`,
  `decks`, `resources`, `energy`, `rules`), players and limits (`max_resource_amount`, per
  resource limits, `max_card_level`, `max_card_copies`, `max_energy`, regeneration range,
  expiry date); regenerates or revokes them. A revoked token stops working on the next request.
- Only a hash of each token is stored (`authority.json`); the token in use is kept separately
  in `credentials.json`, never in `config.json` beside real server credentials.
- Every request is logged (Access tab, and Server Inspector shows the token's permissions).
- **A sandbox token only works in this sandbox.** SPPD Modder refuses to send an `sbx_` token
  to a server (or save it as a server token), and a server that is sent one anyway refuses it;
  both are tested.
- Expiry: a token works up to and including its expiry date. An unreadable or damaged access
  file refuses every request instead of guessing.
- Sandbox actions only ever touch `data/sandbox/`: a test confirms that, while plugins are
  connected to a server, using the sandbox page sends nothing to that server.

For a third-party server, keep using a tester token issued by its operator
([../server-extension/sppdps/README.md](../server-extension/sppdps/README.md)).

## Files

```
data/sandbox/world.json        cards, wallets, decks, battles, settings (schema 2)
data/sandbox/authority.json    tester identities and token hashes
data/sandbox/credentials.json  the token the sandbox connection uses
data/sandbox/changes.log       one JSON line per request
```

Delete the folder (or use *Sandbox settings → Reset whole sandbox*) to start again.
