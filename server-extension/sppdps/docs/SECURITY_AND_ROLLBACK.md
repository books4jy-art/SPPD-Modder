# Security and rollback procedures

## Before installing

1. **Back up** the server's player storage, or at least the test accounts' records, plus the server
   source folder. The bridge's journal can undo its own changes. It is not a backup.
2. Use a **test account** that no real player uses. List only that account in `players`.
3. Keep secrets out of git: add `canvas-data/`, `canvas-bridge.json` and `.env` to `.gitignore`
   (upstream already ignores `.env`).

## Running safely

- **Mode progression:** `read_only` → `dry_run` → `write`. Change the mode only between test
  steps, then restart the server.
- **Admin token:** long and random (e.g. `openssl rand -hex 32`), only in `.env`. Testers get tester
  tokens instead.
- **Network:** keep `CANVAS_ADMIN_ALLOW_REMOTE=false` unless testers connect remotely. In that case
  use HTTPS or a private network. **Reverse-proxy warning:** behind a proxy on the same machine,
  every request comes from `127.0.0.1`, so the local-only check no longer limits who can reach the
  API. Tokens are still required. Restrict `/admin` in the proxy as well.
- **Error pages:** run with `NODE_ENV=production`. Otherwise Express shows stack traces on malformed
  requests (upstream behaviour, see COMPATIBILITY.md #6).
- **Endpoint gate:** if you use `ENDPOINT_AUTHENTICATION`, it applies to `/admin` too. Testers set
  it as *Extra header* in Canvas.
- **Online players:** implement `isOnline` if your server caches player data during a session.
  Writes are then refused while the test account is playing.

## What is logged

| File | Contents |
|---|---|
| `canvas-data/changes.log` | Every change request to the admin API, allowed or refused: who, operation, parameters, result. |
| `canvas-data/bridge-journal.jsonl` | Bridge changes, with `intent`, `applied`/`failed`, `dry_run`, `rollback`/`rollback_failed`, and **before and after values**. |
| `canvas-data/testers.json` | Tester names, **hashes** of tokens (never the tokens), scope, limits. |

## Rolling back one change

```bash
npx ts-node Source/Tools/CanvasBridgeTool.ts journal --player <id> --last 20
npx ts-node Source/Tools/CanvasBridgeTool.ts rollback <change_id>
```

- Rollback restores the "before" values of that change only.
- It **refuses** if any of those values changed afterwards (by a later change or by the game).
  Then look at the journal and decide. `--force` overwrites anyway.
- Rolling back several changes: go **newest first**.
- A rollback is journalled. A second rollback of the same change is refused.

## Emergency stop

| Situation | Action | Takes effect |
|---|---|---|
| A tester misbehaves | `CanvasTesters.ts disable <name>` | at once |
| Stop all changes | set `"mode": "read_only"`, restart | at restart |
| Turn the admin API off | remove `CANVAS_ADMIN_TOKEN`, disable all testers, restart | at restart |
| Remove the extension | delete the copied files (list in README), restart | at restart |

## Full rollback (uninstall)

1. Stop the server.
2. Delete `Source/Routes/CanvasAdmin.ts`, `Source/Modules/Canvas*.ts`, `Source/Tools/Canvas*.ts`,
   your `RecordBackend` module, and `canvas-bridge.json`. Delete `Source/Routes` only if it is now
   empty. **Note:** upstream SPPDPS does not start without that folder (COMPATIBILITY.md #1), so
   keep it empty instead.
3. Remove the `CANVAS_*` lines from `.env`.
4. If records were changed: roll back the journal entries (newest first), or restore the backup.
5. Keep `canvas-data/` until you have reviewed it, then delete it.
