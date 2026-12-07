# Canvas admin API, version 1

This is what a private server must offer for Canvas's "Private server admin API" connection.
It is deliberately small: two URLs. A complete working example is
`tools/reference_admin_server.py` (Python, ~100 lines).

The admin API is for the people who run the server. Keep it switched off unless needed, only
reachable from trusted machines, and protected by a long random token.

## Authentication

Every request carries `Authorization: Bearer <token>`. A wrong or missing token gets HTTP 401
with error code `unauthorized`.

A server may offer two kinds of token:

- **Admin token**: everything. For the server's operator.
- **Tester token**: limited by the operator to named player accounts, a set of operations and
  maximum amounts. A request outside those limits gets HTTP 403 with error code `forbidden` and
  changes nothing. The SPPDPS extension implements this (see `server-extension/sppdps/README.md`).

## `GET /admin/v1/capabilities`

```json
{
  "ok": true,
  "result": {
    "admin_api_version": 1,
    "server": {"name": "My SPPD server", "version": "0.3", "environment": "development", "game_version": "5.4.2"},
    "capabilities": ["server.info", "players.list", "player.get", "player.resources.get", "player.resources.set"],
    "access": {"role": "tester", "name": "alice", "players": ["test-player-1"],
               "limits": {"max_resource_amount": 50000, "resource_limits": {"cash": 500}, "max_card_level": 5}}
  }
}
```

List only the operations you actually implement, and for a tester token only the ones it may use.
`access` is optional. When present, Canvas shows it, warns if the chosen test player is not in
`players`, and the plugins stay within `limits` (`max_resource_amount`, `resource_limits`,
`max_card_level`, `max_card_copies`, `max_energy`, `min_regen_seconds`, `max_regen_seconds`). Canvas switches off plugins that need others.
`game_version` is optional; Canvas warns if it differs from the version set in Canvas.

Optional, also in `server`: `data_source` says where the server keeps what Canvas changes:
`"standalone"` means a separate store that the game does not read, so Canvas warns that changes won't reach
the game; `"bridge"` means the server's real player records. With `"bridge"`, `bridge_mode` is
`read_only`, `dry_run` or `write`. Servers that omit these fields work as before.

## `POST /admin/v1/op/<operation>`

Body: a JSON object of parameters. Success:

```json
{"ok": true, "result": <any JSON>}
```

Failure (any HTTP 4xx/5xx status):

```json
{"ok": false, "error": {"code": "bad_request", "message": "amount cannot be negative"}}
```

Error codes: `unauthorized` (401), `forbidden` (403), `bad_request` (400), `not_found` (404), `unknown_op` (404),
`server_error` (500). The message is shown to the user as written.

## Journal ids (optional)

A server that journals changes (the SPPDPS bridge) may add `"journal": ["<id>", ...]` next to
`result` or `error` in an operation's response. Canvas shows these ids with the change and uses
them for rollback in the mock environment. Servers without a journal leave it out.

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
| `player.rules.get` | `player_id` | the rules that apply to this player, plus `account_only: {rule: true/false}` |
| `player.rules.set` | `player_id, rule, value` | as `player.rules.get`, after the change |
| `server.rules.get` | – | `{rule_name: true/false}` |
| `server.rules.set` | `rule, value` (true/false) | all rules after the change |

Development rules used by the included plugins: `ignore_resource_costs`, `ignore_energy_costs`,
`allow_any_card_in_decks`. A rule applies to a player if it is on server-wide (`server.rules.*`,
every player) **or** for that account (`player.rules.*`, one player). The plugins use the
per-account form when the server offers it. The server decides what the rules do; the sandbox
only stores them (and respects `allow_any_card_in_decks` when saving decks).

Field names in results may include extra fields; plugins show what they receive. Resource and
theme names are whatever your server uses (the game files use theme codes `Adv`, `Fan`, `Mys`,
`Sci`, `Sup`, `Gen`).

New operations can be added at any time without changing Canvas: a plugin declares them in
its `plugin.json` and the server lists them in `capabilities`. Use dotted lowercase names.

## Adding it to SPPDPS

A tested implementation is in `server-extension/sppdps/` with install steps, compatibility record,
player-data bridge and an operator test plan. If SPPDPS
runs with `ENDPOINT_AUTHENTICATION`, enter that header under *Extra header* in Canvas's
Connection dialog.
