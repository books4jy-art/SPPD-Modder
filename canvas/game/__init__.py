"""Game systems for SPPD Modder, independent of any user interface or storage.

Every function here works on plain JSON-style data (dicts and lists), so the same logic can run
in the local sandbox, behind a private server's admin API, or inside a future authorised
in-game host. Nothing in this package reads files (except loading the bundled card list),
opens network connections or draws anything.

- catalog: card database, themes, rarities, deck rules
- economy: currencies, starting balances, limits, upgrade costs
- energy:  battle energy and the hand/deck cycle while playing cards
- rules:   development rules (server-wide and per account)
"""
