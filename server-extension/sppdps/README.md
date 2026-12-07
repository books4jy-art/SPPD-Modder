# Canvas admin API for SPPDPS

Two files that add the Canvas admin API (see `../../docs/ADMIN_API.md`) to an
[SPPDPS](https://github.com/NOTPIES/SPPDPS) server. Tested with SPPDPS `main` (Express 5,
TypeScript 5.8): type-checks under its strict settings, loads through its route loader, and
passes the Canvas plugin checks end to end.

| File | Goes to | What it is |
|---|---|---|
| `Source/Routes/CanvasAdmin.ts` | `SPPDPS/Source/Routes/` | The admin API, mounted at `/admin`. |
| `Source/Modules/CanvasStore.ts` | `SPPDPS/Source/Modules/` | A player store (cards, decks, currencies, energy, development rules) kept in a JSON file. |
| `Source/Modules/CanvasAccess.ts` | `SPPDPS/Source/Modules/` | Admin and tester tokens, limits, change log. |
| `Source/Tools/CanvasTesters.ts` | `SPPDPS/Source/Tools/` | Command to create and manage tester tokens. |

## Install

1. Copy the four files into your SPPDPS folder at the places shown above. (Create `Source/Routes` and
   `Source/Tools` if they do not exist.)
2. Add to SPPDPS's `.env` file:
   ```
   CANVAS_ADMIN_TOKEN=put-a-long-random-text-here
   ```
   Without this line (and without tester tokens) the admin API stays switched off.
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

## Tester tokens: limited access for one tester

A tester token lets someone use Canvas on **their own test account only**, within limits you set.
They cannot see or change other players, cannot change server-wide rules and cannot create
accounts. You do not need to give anyone the admin token.

Create one (run in the SPPDPS folder):

```bash
npx ts-node Source/Tools/CanvasTesters.ts add alice --player test-player-1 --limit max_resource_amount=50000 --limit resource.cash=500 --limit max_card_level=5 --limit max_energy=10 --limit min_regen_seconds=60 --expires 2027-01-31
```

The token is printed **once**; give it to the tester privately. Only a hash of it is stored.
The tester enters it as the token in Canvas's Connection dialog.

| Option | Meaning |
|---|---|
| `--player <id>` | An account the token may use. Repeat for more. Required. |
| `--allow <groups>` | What it may do: `cards`, `decks`, `resources`, `energy`, `rules` (this account's development rules), `profile`. Default: all. |
| `--limit key=value` | `max_resource_amount`, `resource.<name>` (one resource), `max_card_level`, `max_card_copies`, `max_energy`, `min_regen_seconds`, `max_regen_seconds`. Unset limits use safe defaults (see `list`). |
| `--expires YYYY-MM-DD` | Last day the token works. |
| `--note <text>` | A reminder for you. |

Other commands: `list`, `disable <name>`, `enable <name>`, `new-token <name>` (the old token stops
working), `remove <name>`. They take effect immediately; no restart needed.

**Change log:** every change request, allowed or refused, is written to `canvas-data/changes.log`
(one JSON line each: time, who, operation, parameters, result). Read-only requests are not logged.

**Per-account rules:** a tester with `rules` can switch `ignore_resource_costs`,
`ignore_energy_costs` and `allow_any_card_in_decks` for their own account only. Game routes should
call `effectiveRules(world, player)` from `CanvasStore.ts` so these take effect.

Testers usually connect from another machine, so this needs `CANVAS_ADMIN_ALLOW_REMOTE=true`. Put
the server behind HTTPS first: over plain HTTP anyone on the network path can read the token.

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `CANVAS_ADMIN_TOKEN` | (empty) | The admin token (everything). The API is off if this is empty and there are no testers. |
| `CANVAS_TESTERS_FILE` | `canvas-data/testers.json` | Tester tokens (hashes) and their limits. |
| `CANVAS_CHANGE_LOG` | `canvas-data/changes.log` | Where change requests are logged. |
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
