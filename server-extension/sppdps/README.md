# Canvas admin API for SPPDPS

Two files that add the Canvas admin API (see `../../docs/ADMIN_API.md`) to an
[SPPDPS](https://github.com/NOTPIES/SPPDPS) server. Tested with SPPDPS `main` (Express 5,
TypeScript 5.8): type-checks under its strict settings, loads through its route loader, and
passes the Canvas plugin checks end to end.

| File | Goes to | What it is |
|---|---|---|
| `Source/Routes/CanvasAdmin.ts` | `SPPDPS/Source/Routes/` | The admin API, mounted at `/admin`. |
| `Source/Modules/CanvasStore.ts` | `SPPDPS/Source/Modules/` | A player store (cards, decks, currencies, energy, development rules) kept in a JSON file. |

## Install

1. Copy both files into your SPPDPS folder at the places shown above. (Create `Source/Routes` if
   it does not exist.)
2. Add to SPPDPS's `.env` file:
   ```
   CANVAS_ADMIN_TOKEN=put-a-long-random-text-here
   ```
   Without this line the admin API stays switched off.
3. Start SPPDPS as usual:
   ```bash
   npm run dev:watch
   ```
   The log shows `Loaded route CanvasAdmin.ts!`.
4. In Canvas: **Connection** → *Private server admin API*. Address: your server, e.g.
   `http://127.0.0.1` (SPPDPS uses port 80 unless `PORT` is set). Token: the same text as in
   `.env`. Test player ID: `test-player-1` (created automatically).
   If SPPDPS runs with `ENDPOINT_AUTHENTICATION=Name:value`, enter `Name: value` as
   **Extra header**.

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `CANVAS_ADMIN_TOKEN` | (empty = off) | Token Canvas must send. |
| `CANVAS_ADMIN_ALLOW_REMOTE` | `false` | `true` accepts admin requests from other machines. Only do this on a private network or behind HTTPS. |
| `CANVAS_DATA_FILE` | `canvas-data/world.json` | Where player data is kept. |
| `CANVAS_GAME_VERSION` | `5.4.2` | Reported to Canvas, which warns on a mismatch. |

## Important: connecting this data to the game

SPPDPS has no game routes yet, so **nothing in the game reads this data today**. When game
routes are written (login, profile, collection, decks, shop, energy), they should load and save
players through `getPlayerStore()` from `CanvasStore.ts`. Then a change made in Canvas is what
the game receives. The development rules (`ignore_resource_costs`, `ignore_energy_costs`,
`allow_any_card_in_decks`) must be checked by those routes too; the admin API only stores them,
except `allow_any_card_in_decks`, which deck saving already respects.

The card catalogue starts with four placeholder cards. Replace `card_catalog` in the data file
with your server's real cards (`card_id`, `name`, `rarity`, `theme`, `cost`, `max_level`).
