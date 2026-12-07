# Canvas operator package for SPPDPS

Server-side files that give an [SPPDPS](https://github.com/NOTPIES/SPPDPS) server the Canvas admin
API (`../../docs/ADMIN_API.md`), tester tokens, and a **player-data bridge** to the server's own
player records. This package is for **server operators**. It never touches the game client.

> **Status (December 2026).** Verified to load and work on upstream SPPDPS commit `137fae9` (Node 22,
> Express 5.3, TypeScript 5.9): see [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).
> **Upstream SPPDPS stores no player data and has no game routes.** With the default *standalone*
> data source, Canvas changes are kept in a separate file that **the game does not read**. For a
> change to reach a real client, the operator must connect the *bridge* to the server's real player
> records. That needs the operator's storage and answers to
> [docs/OPERATOR_QUESTIONS.md](docs/OPERATOR_QUESTIONS.md).

| Document | For |
|---|---|
| [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) | Upstream structure, every incompatibility found, the verification record |
| [docs/BRIDGE_DESIGN.md](docs/BRIDGE_DESIGN.md) | How the bridge connects plugins to real records, and what cannot be verified without you |
| [docs/PERMISSIONS.md](docs/PERMISSIONS.md) | What the server and the tester need |
| [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md) | Fields and interfaces, with a table for you to fill in |
| [docs/SECURITY_AND_ROLLBACK.md](docs/SECURITY_AND_ROLLBACK.md) | Safe operation, logs, rollback, uninstall |
| [docs/TEST_PLAN.md](docs/TEST_PLAN.md) | The first test: one player, one value (coins) |
| [docs/OPERATOR_QUESTIONS.md](docs/OPERATOR_QUESTIONS.md) | What you need to answer first |

## Contents

| File | Goes to (in SPPDPS) | What it is |
|---|---|---|
| `Source/Routes/CanvasAdmin.ts` | `Source/Routes/` | The admin API, mounted at `/admin` by SPPDPS's route loader. |
| `Source/Modules/CanvasAdapter.ts` | `Source/Modules/` | Chooses the data source (standalone or bridge). |
| `Source/Modules/CanvasStore.ts` | `Source/Modules/` | The standalone data source (its own JSON file). |
| `Source/Modules/CanvasBridge.ts` | `Source/Modules/` | The bridge: mapping, modes, allowlist, journal, rollback. |
| `Source/Modules/CanvasAccess.ts` | `Source/Modules/` | Admin and tester tokens, limits, change log. |
| `Source/Tools/CanvasTesters.ts` | `Source/Tools/` | Create and manage tester tokens. |
| `Source/Tools/CanvasBridgeTool.ts` | `Source/Tools/` | Check the mapping, show records, journal, rollback. |
| `canvas-bridge.example.json` | SPPDPS folder, as `canvas-bridge.json` | A read-only, coins-only starting mapping. |
| `mock/`, `tests/`, `tools/`, `package.json`, `tsconfig.json` | **stay here** | Mock records and tests for developing the package; `tools/check-upstream.sh`. |

## Install

Run everything in your SPPDPS folder. Back up first (docs/SECURITY_AND_ROLLBACK.md).

1. **Create the folders.** Upstream SPPDPS has no `Source/Routes` and does not even start without
   it (`ENOENT: scandir 'Source/Routes'`):
   ```bash
   mkdir -p Source/Routes Source/Tools
   ```
2. **Copy the files** from this package's `Source/` into the same places (table above).
3. **Create `.env`** (it isn't in the repository) and add:
   ```bash
   cp .env.example .env
   ```
   ```
   PORT=8080
   CANVAS_ADMIN_TOKEN=put-a-long-random-text-here
   ```
   `PORT=8080` because the default port, 80, needs extra privileges on Linux and macOS.
   Without `CANVAS_ADMIN_TOKEN` (and without tester tokens) the admin API stays off.
4. **Keep secrets out of git:**
   ```bash
   printf 'canvas-data/\ncanvas-bridge.json\n' >> .gitignore
   ```
5. **Start** SPPDPS as usual (`npm run dev:watch`, or `npm start` for the built version). The log shows
   `Loaded route CanvasAdmin.ts!` (`.js` when built).
6. **In Canvas:** Connection → *Private server admin API*. Address `http://127.0.0.1:8080`, token from
   `.env`. If SPPDPS runs with `ENDPOINT_AUTHENTICATION=Name:value`, enter `Name: value` as
   **Extra header**: that gate covers `/admin` too.

At this point the data source is **standalone**. Canvas shows "server data: standalone file (the game
does not see changes)".

### Connecting the bridge (operator)

1. Answer [docs/OPERATOR_QUESTIONS.md](docs/OPERATOR_QUESTIONS.md) and fill in
   [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md).
2. Write a `RecordBackend` for your storage (interface in `Source/Modules/CanvasBridge.ts`), e.g.
   `Source/Modules/MyRecordBackend.ts` exporting `createBackend(options)`.
3. Copy `canvas-bridge.example.json` to `canvas-bridge.json`. Set `players` to the test account and
   `fields.resources.coins.path` to the real path. Keep `mode: "read_only"`.
4. Check it without writing anything:
   ```bash
   npx ts-node Source/Tools/CanvasBridgeTool.ts check
   ```
5. Add `CANVAS_DATA_SOURCE=bridge` to `.env` and restart. Then follow [docs/TEST_PLAN.md](docs/TEST_PLAN.md).

## Developing and testing this package

```bash
npm install
npm run typecheck    # same strict settings as SPPDPS
npm test             # bridge and route tests on mock records (no server, no network)
tools/check-upstream.sh [path/to/SPPDPS]   # install into a real SPPDPS checkout and probe it on 127.0.0.1
```

The mock records (`mock/`) are invented, and deliberately unlike Canvas's own format. They are
**not** the SPPDPS format (there is none) or the game's.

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
| `CANVAS_DATA_SOURCE` | `standalone` | `standalone`: Canvas's own file (the game does not read it). `bridge`: the server's real player records (docs/BRIDGE_DESIGN.md). |
| `CANVAS_BRIDGE_CONFIG` | `canvas-bridge.json` | The bridge mapping (bridge only). |
| `CANVAS_DATA_FILE` | `canvas-data/world.json` | The standalone file (standalone only). |
| `CANVAS_GAME_VERSION` | `5.4.2` | Reported to Canvas, which warns on a mismatch. |

