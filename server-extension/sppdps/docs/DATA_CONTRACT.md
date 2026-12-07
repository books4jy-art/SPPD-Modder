# Data fields and interfaces required

This is what the bridge needs from the server for each Canvas feature. **Fill in the right-hand
columns for your server** before writing the mapping. Nothing here describes SPPDPS or the game:
upstream SPPDPS stores none of it, and we haven't seen the game's own formats.

## Per field

| Canvas field | Type Canvas expects | Needed for | Your record path | Type in your record | Read by the game when? |
|---|---|---|---|---|---|
| player id | text, 1–64 chars `[A-Za-z0-9_.:@-]` | everything | (the key `load` takes) | | |
| profile name | text | display only | | | |
| profile level | whole number | display only | | | |
| **coins** (first test) | whole number ≥ 0 | Test Resources | | | |
| other resources (cash, tickets, materials) | whole number ≥ 0 | Test Resources | | | |
| energy current / max / regen seconds | whole numbers | Energy Lab | | | |
| collection: card id, level, copies | text, whole, whole | Card Lab | | | |
| decks: deck id, name, card ids | text, text, list of text | Card Lab | | | |
| card catalogue: card_id, name, rarity, theme, cost, max_level | list | Card Lab, decks | (`catalog_file`) | | |

"Read by the game when?" is one of: *every request*, *at login*, *cached per session*, *other*. It
decides when a change appears in the client, and whether writes must be refused while a player
is online.

## Interfaces

1. **`RecordBackend`** (see BRIDGE_DESIGN.md): `load(playerId)`, atomic `update(playerId, change)`,
   optional `isOnline(playerId)`.
2. **`canvas-bridge.json`**: the mapping. Start from `canvas-bridge.example.json` (read-only, coins
   only).
3. **`catalog_file`**: the server's real card list in this format:
   ```json
   [{ "card_id": "<server id>", "name": "...", "rarity": "...", "theme": "...", "cost": 3, "max_level": 7 }]
   ```
4. **Admin API v1** (unchanged, `docs/ADMIN_API.md` in the main repository). `server.info` gains
   optional fields: `data_source` (`standalone` | `bridge`), `bridge_mode`, `bridge_backend` and
   `bridge_fields`.

## Value rules applied by the bridge

- Whole numbers only for resources, energy, level and copies. A record holding text, a float or
  nothing is reported, never converted.
- `min` / `max` per field from the mapping. Set them to what your server and the client accept.
- Card levels are at most the smaller of the catalogue's `max_level` and the mapping's `max_level`.
- Deck cards must be in the catalogue and, if the collection is mapped, owned (copies > 0).
