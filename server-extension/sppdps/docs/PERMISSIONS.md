# Required permissions

## On the server (the operator's decision)

| Permission | Needed for | Can be avoided by |
|---|---|---|
| Add files to the server's source (`Source/Routes`, `Source/Modules`, `Source/Tools`) and restart it | Loading the extension | — |
| Write a `RecordBackend` for the server's storage (read **and**, later, write player records) | The bridge | Running `mode: "read_only"`: the backend's `update` is then never called |
| Read access to the test accounts' records | `read_only` and `dry_run` | — |
| Write access to the test accounts' records | `write` mode only | Staying in `dry_run` |
| A writable folder for `canvas-data/` (journal, change log, tester hashes) | Every mode | — |
| Network: the admin API on `127.0.0.1`, or remote behind HTTPS (`CANVAS_ADMIN_ALLOW_REMOTE=true`) | Testers on other machines | Testing on the server machine itself |

The bridge **never needs**: credentials for anything other than the server's own storage, access
to accounts outside its `players` list, the ability to create or delete accounts, or any change to
the game client.

## For the tester (issued by the operator)

A **tester token** made with `Source/Tools/CanvasTesters.ts`:

| Setting | Recommended for the first test |
|---|---|
| `--player` | the one test account, also listed in the bridge's `players` |
| `--allow` | `resources` only (later `energy`, `cards`, `decks`) |
| `--limit` | `resource.coins=<a small ceiling>` |
| `--expires` | the end of the test window |

The tester never receives the admin token, never needs administrator credentials, and can only
reach operations that are both allowed by the token and offered by the bridge mapping.

## Two independent layers of restriction

```
request ─► token check ─► tester scope (accounts, operations, limits) ─► bridge allowlist + mapping + mode ─► record
```

Both layers must allow an operation. Removing a tester (`CanvasTesters.ts disable <name>`) takes
effect at once. Switching the bridge to `read_only` needs a restart.
