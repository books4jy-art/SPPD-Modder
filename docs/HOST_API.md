# Host API (host_api_version 1)

A **host** is anything that shows SPPD Modder to the user. Today there are three:

| Host | What it shows |
|---|---|
| Browser (computer) | `http://127.0.0.1:8765/` |
| Android app | The same pages in a full-screen WebView, plus native Android settings. |
| Android overlay | A menu button over Phone Destroyer that opens the same pages in a compact panel. |

None of them contains game logic or plugin code: they load pages or call the JSON API below.
The overlay is therefore **one interchangeable front end, not the final interface.** If a
compatible in-game extension environment ever exists (for example one the game's developer or
the server operator provides), it can become a fourth host by implementing one of the two
integration levels below, with no change to plugins or game systems.

## Access

The core listens on 127.0.0.1 only and refuses other `Host` headers.

- **Key** (Android): every request needs the per-process key, given once as `?key=...` on the
  first page and then kept as the `canvas_key` cookie. The computer version has no key.
- **Session secret**: every POST needs the header `X-Canvas-Secret`. Pages get it from
  `<meta name="canvas-secret">`; native hosts get it from `GET /api/host`.

## Level 1: show pages (what the Android app and overlay do)

| Page | Address |
|---|---|
| Plugin list | `/` |
| One plugin | `/#plugin=<id>` |
| Compact (small panels: no side list, no header extras) | add `&compact=1`, e.g. `/#plugin=card_lab&compact=1` |
| Sandbox | `/sandbox#tab=<tab>`, tabs: `collection`, `decks`, `battle`, `energy`, `settings`, `access` |

Changing the fragment of an open page switches page without reloading.

## Level 2: render natively

A host that cannot show web pages uses the JSON API and draws the blocks and forms itself.

| Request | Answer |
|---|---|
| `GET /api/host` | `host_api_version`, `framework`, `plugins` (id, name, state), `pages`, `sandbox_groups`, `session_secret`. |
| `GET /api/state` | Plugins with settings schema and values, connection status, game settings. |
| `GET /api/plugins/<id>/page` | `{"actions": [...], "panel": [blocks]}` (formats in [PLUGIN_API.md](PLUGIN_API.md)). |
| `POST /api/plugins/<id>/actions/<action>` `{"params": {...}}` | `{"result": blocks or JSON}`. |
| `POST /api/plugins/<id>/enable` / `disable` / `reload` | Plugin state. |
| `POST /api/plugins/<id>/settings` `{"values": {...}}` | Validated, saved settings. |
| `GET /api/sandbox/state?player=<id>` | Full sandbox view: wallet, cards, decks, battle, rules, settings, testers. |
| `GET /api/sandbox/revision` | A number that changes on every sandbox change (poll it to refresh). |
| `GET /api/sandbox/catalog` | The card database. |
| `POST /api/sandbox/action` `{"action", "params"}` | Sandbox owner actions (`card.unlock`, `battle.play`, …); returns the new view. |
| `POST /api/sandbox/authority` `{"action": "issue"|"regenerate"|"revoke"|"remove", ...}` | Local tester tokens. |
| `GET /api/errors` | Error log. |

Errors are `{"error": "text"}` with a 4xx status.

## Versioning

`host_api_version` rises only for breaking changes; hosts should check it. New pages, fields
and requests may be added within a version.
