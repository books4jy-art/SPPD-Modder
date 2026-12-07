# Integration simulator (mock environment)

A local stand-in for an authorised SPPDPS server, used to try the whole Canvas integration
before an operator is involved. **Everything in it is fictional.** It is not a game server,
it has no game endpoints, it listens on 127.0.0.1 only, and it never contacts another server.

## Start it

```bash
cd server-extension/sppdps && npm install && npm run mock-env
```

It prints `PORT n` and `TOKEN mock_…`. In Canvas, open Connection, choose "Private server
admin API", enter `http://127.0.0.1:<n>` and the `mock_…` token, and set the test player to
`mock-alice`. Then open **Diagnostics** (`/integration`).

## What it contains

| Part | File | Real or mock |
|---|---|---|
| Admin route, token checks, tester limits | `Source/Routes/CanvasAdmin.ts` | real extension code |
| Bridge, journal, rollback | `Source/Modules/CanvasBridge.ts` | real extension code |
| Player records | `mock-env/MockDatabase.ts`, `accounts.json`, `catalog.json` | mock: 4 fictional accounts and 8 fictional cards, in memory; record layout invented |
| Field mapping | `mock-env/bridge.json` | mock layout |
| Simulated game clients | `MockDatabase.ts` | test models only |
| Control API `/mock/v1` | `mock-env/MockControl.ts` | mock only; needs the `mock_` token |

`server.info` reports `mock: true`, `environment: "mock"` and a "not a game server" name.
Canvas shows a striped MOCK banner and refuses mock controls for any server that is not the
mock on this computer.

## Change status in Canvas

Every change a plugin makes is recorded with a status (Diagnostics page, and under each action):

| Status | Meaning |
|---|---|
| simulated | Nothing reached game data: local sandbox, bridge dry run, or a standalone file |
| pending | The server accepted it, but Canvas could not read it back (no read operation, or the read failed) |
| confirmed | Canvas read the value back from the server's data source and it matched |
| mismatch | Accepted, but the read-back returned another value |
| failed | Refused or failed |
| changed | A later recheck found another value (changed again, rolled back, or overwritten) |

"Confirmed" means stored on the server, not shown by the game. Changes made through the
bridge carry their journal ids (admin API: optional `journal` field in the response), so the
mock can roll them back.

## Client behaviours (simulation, not SPPD behaviour)

| Behaviour | Model | When a stored change shows |
|---|---|---|
| `login` | reads at login only | after logging out and in again |
| `per_request` | re-reads on every request | after the client's next request |
| `session_cache` | keeps a copy and writes the whole copy back at logout | never, if the client changed its copy: logout overwrites the change (a "lost update", which a recheck reports as **changed**) |

Nobody knows which of these Phone Destroyer does (OPERATOR_QUESTIONS.md). By default the bridge refuses writes while a
simulated player is logged in; the "allow writes while logged in" switch shows what happens otherwise.

## Verified by tests

`tests/test_integration_mock.py` (Python, 11 tests) and `server-extension/sppdps/tests/mock-env.test.ts` (5 tests):

- the four plugins (Card Lab, Test Resources, Energy Lab, Server Inspector) read and change mock values, confirmed by read-back;
- refused changes (new cards, levels above the maximum, accounts outside the bridge) fail and change nothing;
- a dry run is reported as simulated; read-only removes write operations, and Test Resources becomes incompatible instead of using local values;
- the three client behaviours, including the session-cache overwrite found by recheck;
- tester tokens: player and amount limits, disable, enable, expire, remove;
- rollback, double rollback refused, conflict detection, and forced rollback;
- no game endpoints; control API refused without the mock token or for non-local servers.

## What the simulator cannot tell you

The record format, where SPPDPS (or a fork) keeps players, when the real client reads its data, whether a
session caches and writes back, and whether writes while online are safe. All of these need the operator.
See the list in `server-extension/sppdps/docs/OPERATOR_QUESTIONS.md`.
