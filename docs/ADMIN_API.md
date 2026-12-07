# Canvas admin API, version 1

This is what a private server must offer for Canvas's "Private server admin API" connection.
It is deliberately small: two URLs. A complete working example is
`tools/reference_admin_server.py` (Python, ~100 lines).

The admin API is for the people who run the server. Keep it switched off unless needed, only
reachable from trusted machines, and protected by a long random token.

## Authentication

Every request carries `Authorization: Bearer <token>`. A wrong or missing token gets HTTP 401
with error code `unauthorized`.

## `GET /admin/v1/capabilities`

```json
{
  "ok": true,
  "result": {
    "admin_api_version": 1,
    "server": {"name": "My SPPD server", "version": "0.3", "environment": "development", "game_version": "5.4.2"},
    "capabilities": ["server.info", "players.list", "player.get", "player.resources.get", "player.resources.set"]
  }
}
```

List only the operations you actually implement. Canvas switches off plugins that need others.
`game_version` is optional; Canvas warns if it differs from the version set in Canvas.

## `POST /admin/v1/op/<operation>`

Body: a JSON object of parameters. Success:

```json
{"ok": true, "result": <any JSON>}
```

Failure (any HTTP 4xx/5xx status):

```json
{"ok": false, "error": {"code": "bad_request", "message": "amount cannot be negative"}}
```

Error codes: `unauthorized` (401), `bad_request` (400), `not_found` (404), `unknown_op` (404),
`server_error` (500). The message is shown to the user as written.

## Operations

All `player.*` operations take `player_id` (text).

| Operation | Parameters | Result |
|---|---|---|
| `server.info` | – | `{name, version, environment, game_version?}` |
| `players.list` | – | `[{player_id, name, level}]` |
| `player.get` | `player_id` | `{player_id, name, level, ...}` |
| `cards.catalog` | – | `[{card_id, name, rarity, theme, cost, max_level, ...}]` |
| `player.cards.get` | `player_id` | `[{card_id, level, copies}]` |
| `player.cards.set` | `player_id, card_id, level?, copies?, remove?` | the updated `{card_id, level, copies}` |
| `player.decks.get` | `player_id` | `[{deck_id, name, card_ids}]` |
| `player.decks.set` | `player_id, deck_id, name?, card_ids` | the updated deck |
| `player.resources.get` | `player_id` | `{resource_name: amount}` |
| `player.resources.set` | `player_id, resource, amount` | all resources after the change |
| `player.energy.get` | `player_id` | `{current, max, regen_seconds}` |
| `player.energy.set` | `player_id, current?, max?, regen_seconds?` | energy after the change |
| `player.create` | `player_id, name?` | the new profile |
| `server.rules.get` | – | `{rule_name: true/false}` |
| `server.rules.set` | `rule, value` (true/false) | all rules after the change |

Development rules used by the included plugins: `ignore_resource_costs`, `ignore_energy_costs`,
`allow_any_card_in_decks`. The server decides what they do; the sandbox only stores them (and
respects `allow_any_card_in_decks` when saving decks).

Field names in results may include extra fields; plugins show what they receive. Resource and
theme names are whatever your server uses (the game files use theme codes `Adv`, `Fan`, `Mys`,
`Sci`, `Sup`, `Gen`).

New operations can be added at any time without changing Canvas: a plugin declares them in
its `plugin.json` and the server lists them in `capabilities`. Use dotted lowercase names.

## Adding it to SPPDPS

A finished, tested implementation is in `server-extension/sppdps/` with install steps. If SPPDPS
runs with `ENDPOINT_AUTHENTICATION`, enter that header under *Extra header* in Canvas's
Connection dialog.
