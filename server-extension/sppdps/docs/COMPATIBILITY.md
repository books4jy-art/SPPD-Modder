# SPPDPS compatibility record

Last checked: **December 2026** against upstream [NOTPIES/SPPDPS](https://github.com/NOTPIES/SPPDPS),
commit **`137fae9`** (2025-06-15, the newest commit at the time of checking). Re-run the check
any time with `tools/check-upstream.sh` (it clones upstream, or takes a path to your own checkout).

## What upstream SPPDPS contains (verified by reading every file)

```
.env.example          SANDBOX_IDS, ENVIRONMENT, UBI_APPID (no PORT)
package.json          express ^5.1.0, typeorm ^0.3.24 (declared, not used), zod, dotenv, ts-node, typescript ^5.8.3
tsconfig.json         strict, CommonJS, ESNext, outDir bin/
Source/index.ts       loads .env, Modules/Extensions, Handlers/Server
Source/Handlers/Server.ts   Express app; loads every .ts/.js file in Source/Routes (bin/Routes when built)
Source/Modules/Constants.ts PORT (default 80), ENDPOINT_AUTHENTICATION, ENVIRONMENT, ...
Source/Modules/Errors.ts    Ubisoft-style error bodies (E_ResourceNotFound, E_MissingHeader)
Source/Modules/Extensions.ts  res.error(...)
Source/Modules/Logger.ts
```

- **There are no game routes.** No login, profile, collection, deck, shop or battle handlers.
- **There is no player storage.** No player model, file, database or in-memory store. `typeorm` is
  listed as a dependency and `*.db` files are git-ignored, which *suggests* a database is planned
  [assumption]. Nothing uses it.
- `package-lock.json` is git-ignored, so the exact package versions are decided at install time.

## Incompatibilities and gaps found, and what we changed

| # | Finding | Verified how | Effect | Our change |
|---|---|---|---|---|
| 1 | `Source/Routes` does not exist upstream, but `Handlers/Server.ts` reads it at start-up. | Ran stock upstream: it crashes with `ENOENT: scandir 'Source/Routes'`. | Stock upstream does not start at all. | Install step 1 now says to create the folder, and explains why. The extension's route file is what makes the folder non-empty. |
| 2 | `Source/Tools` does not exist upstream. | File listing. | Nothing breaks. `tsc` compiles it into `bin/Tools`. | Documented: create it. |
| 3 | No `.env` in the repository. `.env.example` has no `PORT` or `CANVAS_*` lines. | File listing. | "Add to .env" was misleading because the file has to be created first. | Install says: copy `.env.example` to `.env`, then add lines. |
| 4 | Default port is 80. | `Constants.ts`. | On Linux and macOS, ports below 1024 need extra privileges for a normal user. | Install recommends `PORT=8080`. |
| 5 | `ENDPOINT_AUTHENTICATION=Name:value` gates **all** routes, the admin API included. A request without the header gets 404 in Ubisoft error format. | Ran it: no header gives 404, with the header it works. | Canvas needs the header too. | Documented. Canvas's *Extra header* setting sends it. |
| 6 | A malformed JSON body is answered by Express itself: HTTP 400 as an **HTML page**, including a stack trace unless `NODE_ENV=production`. Upstream's last handler has 3 arguments, so it is not an error handler. Express 5 does not pass the error into a mounted router either. | Ran it. Also covered by a test (`tests/route.test.ts`). | Nothing changes server-side (400 before our code runs). It can leak file paths in development. Canvas never sends malformed bodies. | Documented. Operator option: run with `NODE_ENV=production`. We do **not** patch upstream's files. |
| 7 | No lockfile, so dependency versions float. | `.gitignore`. | A future Express or TypeScript release could change behaviour. | The compatibility record lists the versions tested. `tools/check-upstream.sh` prints them. |
| 8 | Upstream's `.gitignore` does not cover `canvas-data/`. | `.gitignore`. | Tester token hashes, the change log, the standalone file and the bridge journal could be committed to git by mistake. | Install step adds `canvas-data/` and `canvas-bridge.json` to `.gitignore`. |
| 9 | No player records exist (see above). | Read every file. | Nothing for Canvas to change that the game would see. | The standalone store now says so in `server.info` (`data_source: "standalone"`), and Canvas shows a warning. The bridge is ready for records an operator adds; it does not pretend they exist. |
| 10 | The admin API's "this computer only" check uses the TCP peer address. Behind a reverse proxy on the same machine, every request looks local. | Code reading. Express does not use `X-Forwarded-For` unless `trust proxy` is set; upstream does not set it. | With a same-host proxy, `CANVAS_ADMIN_ALLOW_REMOTE=false` no longer limits who can reach the API. Tokens are still required. | Documented in SECURITY_AND_ROLLBACK.md. |

## Verified working (tools/check-upstream.sh on a clean checkout of 137fae9)

Environment: Node 22, Express 5.3.0, TypeScript 5.9.3, ts-node 10.9.2.

```
PASS  upstream has no Source/Routes (the extension creates it)
PASS  type-checks with SPPDPS's own tsconfig
PASS  starts with the extension (standalone)
PASS  route loaded
PASS  capabilities answer, data_source standalone
PASS  starts with the bridge on mock records
PASS  capabilities answer, data_source bridge
PASS  reads a mapped value
PASS  writes one value and journals it
PASS  bridge tool: check
PASS  bridge tool: rollback
PASS  builds with npm run build (bin/Routes)
ALL PASSED
```

Also checked by hand: the tester-token tool (`CanvasTesters.ts add/list`), and `ENDPOINT_AUTHENTICATION`
with and without the header.

**Not verified:** any operator's *fork* of SPPDPS, any real player record, any real game client.
Those need the operator (see OPERATOR_QUESTIONS.md).
