# Writing a plugin

A plugin is a folder inside `plugins/`. The fastest start is to copy `plugins/_template`,
rename the copy (for example `plugins/test_currency`), and edit the two files in it.
Folders whose names start with `_` are ignored, so the template itself never loads.

## 1. `plugin.json` — what the plugin is

```json
{
  "id": "test_currency",
  "name": "Test Currency",
  "version": "0.1.0",
  "author": "you",
  "description": "Set test currency amounts for the test player.",
  "api_version": 1,
  "framework": ">=0.1.0",
  "game_versions": ["5.4.2"],
  "entry": "plugin.py",
  "requires_capabilities": ["player.resources.get", "player.resources.set"],
  "optional_capabilities": [],
  "settings": [
    {"key": "default_amount", "type": "int", "label": "Default amount", "default": 1000, "min": 0, "max": 100000000}
  ]
}
```

| Field | Meaning |
|---|---|
| `id` | Must equal the folder name. Lowercase letters, digits, `_`. |
| `api_version` | Plugin interface version. Currently `1`. |
| `framework` | Optional Canvas version requirement, e.g. `">=0.1.0, <1.0"`. |
| `game_versions` | Optional. Game versions the plugin works with: exact (`"5.4.2"`) or ranges (`">=5.4.0, <5.5"`). Leave it out if the plugin does not depend on the game version. |
| `requires_capabilities` | Server operations the plugin cannot work without. If the server lacks one, the plugin is shown as *incompatible*. |
| `optional_capabilities` | Operations the plugin uses when available. Check with `self.ctx.server.has("op")`. |
| `settings` | Settings shown in the page. Types: `bool`, `int`, `float`, `string`, `choice` (with `choices`). Options: `label`, `default`, `min`, `max`, `max_length`, `help`. |

## 2. `plugin.py` — what the plugin does

```python
from canvas.plugin_api import ActionError, CanvasPlugin

class Plugin(CanvasPlugin):
    def panel(self):
        resources = self.ctx.server.call("player.resources.get", player_id=self.ctx.server.player_id)
        return [{"type": "kv", "title": "Current resources", "items": resources}]

    def actions(self):
        return [{
            "id": "set", "label": "Set amount",
            "params": [
                {"key": "resource", "type": "string", "label": "Resource", "default": "coins"},
                {"key": "amount", "type": "int", "label": "Amount",
                 "default": self.ctx.settings["default_amount"], "min": 0},
            ],
        }]

    def run_action(self, action_id, params):
        if action_id != "set":
            raise ActionError("unknown action")
        result = self.ctx.server.call("player.resources.set", player_id=self.ctx.server.player_id,
                                      resource=params["resource"], amount=params["amount"])
        return [{"type": "kv", "title": "Resources now", "items": result}]
```

What you can use:

| | |
|---|---|
| `self.ctx.server.call(op, **params)` | Run a server operation (only declared ones). |
| `self.ctx.server.has(op)` | Is an optional operation available? |
| `self.ctx.server.player_id` | The test player chosen under *Connection*. |
| `self.ctx.settings` | Current settings (dictionary). |
| `self.ctx.game` | `{"version": "5.4.2", "files_dir": "..."}` from *Game settings*. |
| `self.ctx.storage` | The plugin's own saved state: `get`, `set`, `delete`, `all` (kept between sessions). |
| `self.ctx.data_dir` | A folder for the plugin's own files (`data/plugins/<id>/`). |
| `self.ctx.log(text)` / `self.ctx.warn(text)` | Write to the log / the error list. |
| `raise ActionError("text")` | Show a plain message to the user. |

Optional methods: `on_enable`, `on_disable`, `on_settings_changed(old, new)`,
`on_connection_changed`.

### Blocks for `panel()` and action results
```
{"type": "text", "text": "..."}
{"type": "notice", "level": "info" | "warning" | "error", "text": "..."}
{"type": "kv", "title": "...", "items": {"Label": value}}
{"type": "table", "title": "...", "columns": ["A", "B"], "rows": [[1, 2]]}
{"type": "json", "title": "...", "value": anything}
```

## 3. Try it

1. Start Canvas (`python canvas.py`). It uses the **sandbox** connection by default, which
   supports every operation in `ADMIN_API.md` with the SPPD Sandbox's card database
   ([SANDBOX.md](SANDBOX.md)).
2. Press **Rescan plugins**. Your plugin appears in the list.
3. Switch it on. If something is wrong, the reason is shown on its page and in the error log.
4. After editing your files, press **Reload plugin**.

To reset the sandbox data, use *Sandbox settings → Reset whole sandbox* or delete `data/sandbox/`.

The full reference, with what stays stable between versions, is [PLUGIN_API.md](PLUGIN_API.md).
