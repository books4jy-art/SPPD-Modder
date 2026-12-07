# Test plan: first authorised real-client integration

**Scope:** one test account, one value (coins), on a private server whose operator has agreed in
writing. The game client is used as the operator distributes it and **is not modified by us**.
No official servers or accounts are involved.

**Pass criteria for the whole plan:** a coins change made with Canvas's Test Resources plugin is
shown by the real client. It is journalled with before/after values, it can be rolled back, and no
other field or account changes.

## Stage 0: off-line checks (no operator data yet)

| # | Step | Expected |
|---|---|---|
| 0.1 | `npm install && npm test && npm run typecheck` in `server-extension/sppdps` | 20 tests pass, no type errors |
| 0.2 | `python -m unittest` in the repository root | all pass (includes the end-to-end bridge tests on mock records) |
| 0.3 | `tools/check-upstream.sh` (or with the path to the operator's SPPDPS checkout) | ALL PASSED |

## Stage 1: read-only on the operator's server

| # | Step | Who | Expected / record |
|---|---|---|---|
| 1.1 | Operator answers OPERATOR_QUESTIONS.md | Operator | Written answers |
| 1.2 | Back up the test account's record | Operator | Backup exists |
| 1.3 | Write the `RecordBackend` and a mapping with **only** `resources.coins`, `writable: false`, `mode: "read_only"`, `players: [test account]` | Operator (we can help) | Reviewed by both |
| 1.4 | `CanvasBridgeTool.ts check` | Operator | "All mapped fields were found" |
| 1.5 | Note the coins shown in the client | Tester | value A |
| 1.6 | Canvas → Private server admin API (tester token, `--allow resources`). Server Inspector reads coins. | Tester | Shows A. Header says "real player records (bridge, read only)". Test Resources cannot be enabled (no `.set`). |

**Stop if** the value differs from the client's: the mapping or record path is wrong.

## Stage 2: dry run

| # | Step | Expected |
|---|---|---|
| 2.1 | Set `writable: true`, `mode: "dry_run"`, restart | Capabilities include `player.resources.set` |
| 2.2 | Test Resources: set coins to A + 100 | Error "Dry run (nothing was changed): would set …coins: A → A+100". The client still shows A. Journal has `dry_run`. |

## Stage 3: the single-value change

| # | Step | Expected / record |
|---|---|---|
| 3.1 | Tester logs out of the game (if the server caches sessions) | — |
| 3.2 | `mode: "write"`, restart | Header says "bridge, write" |
| 3.3 | Test Resources: set coins to A + 100 | Success. Journal has `intent` + `applied` with before A, after A+100. |
| 3.4 | `CanvasBridgeTool.ts show <id>` and compare the record with the backup | Only the coins value differs |
| 3.5 | Open the game client | Shows A+100. **Record when:** at once / after a refresh / after re-login. |
| 3.6 | Rollback: `CanvasBridgeTool.ts rollback <change_id>` | Record back to A. The client shows A (again note when). |
| 3.7 | Negative checks: set coins above the tester limit; other account; wrong token | 403 / 403 / 401. Nothing changes. |

## Stage 4: widen one step at a time (each repeats stages 1–3)

1. Another resource. 2. Energy. 3. A card's level (existing card only). 4. A deck's card list.

## Results to record for each stage

Date, server commit, extension commit, mapping (without secrets), values before and after, when
the client showed the change, journal ids, and anything unexpected.
