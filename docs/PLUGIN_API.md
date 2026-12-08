# Plugin API reference (api_version 1)

This is the contract between SPPD Modder and its plugins. A plugin written against it works
unchanged in every front end: the browser page, the Android app, the Android overlay, and any
future host (see [HOST_API.md](HOST_API.md)). A walkthrough for a first plugin is in
[WRITING_PLUGINS.md](WRITING_PLUGINS.md).

## Design rules

1. **Plugins never draw UI.** They return *data*: panels made of blocks, and actions with typed
   parameters. Each host decides how to show them. This is what lets the same plugin run in a
   web page today and inside a different host later.
2. **Plugins never talk to a server directly.** They call named operations through
   `self.ctx.server.call(op, ...)`. The framework checks the operation was declared, passes it to
   the active connection (local sandbox or a private server's admin API), and that connection
   applies the token's permissions and limits.
3. **Game rules live in `canvas/game/`, not in plugins or the UI.** Cards, decks, currencies and
   battle energy are plain Python modules with no UI or network code.

## Stability

| Thing | Promise within api_version 1 |
|---|---|
| `CanvasPlugin` methods, `PluginContext` attributes below | Kept. New ones may be added. |
| Block types and action/field formats below | Kept. New block types may be added; hosts show unknown blocks as JSON. |
| Operation names (see [ADMIN_API.md](ADMIN_API.md)) | Kept. New operations may be added. |
| Anything not listed here (`canvas.plugin_manager`, `canvas.web`, …) | Internal: may change. |

A breaking change raises `api_version`; plugins declaring an older version are then shown as
*incompatible* with the reason, never loaded half-working.

## Manifest (`plugin.json`)

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Equals the folder name; `a-z`, `0-9`, `_`. |
| `name`, `version`, `author`, `description` | yes / yes / no / no | Shown in the list. `version` is `MAJOR.MINOR.PATCH`. |
| `api_version` | yes | `1`. |
| `framework` | no | SPPD Modder versions supported, e.g. `">=0.1.0, <1.0"`. |
| `game_versions` | no | Game versions supported, e.g. `["5.4.2"]` or `[">=5.4.0, <5.5"]`. |
| `entry`, `class` | no | Python file (default `plugin.py`) and class name (default `Plugin`). |
| `requires_capabilities` | no | Operations the plugin cannot work without. |
| `optional_capabilities` | no | Operations it uses when present (`ctx.server.has(op)`). |
| `settings` | no | List of fields (see *Fields*). Values persist in `data/config.json`. |
| `host_permissions` | no | Game host permissions (`game.info`, `game.state.read`, `game.events`, `game.state.write`, `game.actions`, `game.lifecycle`). See GAME_HOST.md. |
| `requires_host` | no | Host capabilities the plugin cannot work without, e.g. `["game.state.read"]`. |
| `games` | no | Pin to specific game adapters and versions, e.g. `{"testgame": ">=1.0.0"}`. Leave it out to work with any game offering `requires_host`. |
| `isolation` | no | `"process"`: always run in its own worker process (desktop). Default `"any"`. |
| `limits` | no | Lower the worker limits: `memory_mb`, `cpu_seconds`, `call_seconds`, `file_mb`, `open_files`, `ctx_calls_per_call`, `max_reply_kb`. |
| `network` | no | `"host:port"` addresses a process-isolated plugin may connect to directly. Server access goes through `ctx.server` and needs no entry. |

## The plugin class

```python
from canvas.plugin_api import ActionError, CanvasPlugin

class Plugin(CanvasPlugin):
    def on_enable(self): ...
    def on_disable(self): ...
    def on_settings_changed(self, old: dict, new: dict): ...
    def on_connection_changed(self): ...
    def panel(self) -> list: ...                      # blocks
    def actions(self) -> list: ...                    # action descriptions
    def run_action(self, action_id, params): ...      # returns blocks or any JSON value
```

All methods are optional. An exception in any of them is caught: it is written to the error
log, and a plugin that fails while starting is switched off. `raise ActionError("text")` shows
a plain message instead.

## `self.ctx` (PluginContext)

| Attribute | Type | Meaning |
|---|---|---|
| `plugin_id`, `manifest` | str, dict | The plugin's id and its parsed `plugin.json`. |
| `settings` | dict | Current setting values, validated against the manifest. Updated before `on_settings_changed`. **Persistent.** |
| `storage` | PluginStorage | The plugin's own saved state: `get(key, default)`, `set(key, value)`, `delete(key)`, `all()`. JSON values; saved to `data/plugins/<id>/storage.json` at once. **Persistent.** |
| `data_dir` | Path | Folder for the plugin's own files: `data/plugins/<id>/`. |
| `server` | ServerAccess | See below. |
| `game` | dict | `{"version": "5.4.2", "files_dir": "..."}` from *Game settings*. |
| `log(text)`, `warn(text)` | | Log line; entry in the error list. |

Use `settings` for what the user chooses in the form, `storage` for what the plugin remembers
(favourite decks, last profile used, …). Both survive restarts, plugin reloads and app updates.

## `self.ctx.server` (ServerAccess)

| Member | Meaning |
|---|---|
| `call(op, **params)` | Run an operation. Raises `MissingCapability` if not declared, `ConnectorError` (with `.code`: `forbidden`, `unauthorized`, `not_found`, `bad_request`, `unknown_op`, …) if refused. |
| `has(op)` | Declared *and* supported by the current connection *and* allowed by its token. |
| `connected` | A connection is up. |
| `player_id` | The test player chosen under *Connection*. |
| `access` | What the token allows: `{"role", "players", "groups", "limits", "authority", …}`. |
| `limit(name)`, `resource_limit(resource)` | A numeric limit, or `None`. Plugins use these to keep forms inside what will be accepted. |

## Blocks (returned by `panel()` and `run_action()`)

```
{"type": "text",   "text": "..."}
{"type": "notice", "level": "info" | "warning" | "error", "text": "..."}
{"type": "kv",     "title": "...", "items": {"Label": value}}
{"type": "table",  "title": "...", "columns": ["A", "B"], "rows": [[1, 2]]}
{"type": "json",   "title": "...", "value": anything}
```

## Actions and fields

An action: `{"id", "label", "description"?, "confirm"?: "question", "params"?: [fields]}`.

A field: `{"key", "type", "label"?, "default"?, "help"?, ...}` with `type` one of `bool`, `int`
(`min`, `max`), `float` (`min`, `max`), `string` (`max_length`), `choice` (`choices`: list).
Hosts build their forms from fields and the framework converts and checks the values before
`run_action` sees them.

## Game systems a plugin (or a host) may import

| Module | Contents |
|---|---|
| `canvas.game.catalog` | Card database (178 cards: name, theme, class, rarity, cost, source), themes and colours, deck rules (`check_deck`). |
| `canvas.game.economy` | Currencies and materials, starting balances, upgrade costs, `pay`, caps. |
| `canvas.game.energy` | Battle energy: start, max, regeneration, overtime, hand/queue, `play`, `refill`. |
| `canvas.game.rules` | Rule switches (`ignore_resource_costs`, …) and how server and account rules combine. |

These are pure functions over plain dictionaries, so they can be tested alone and reused by a
different host or server.
