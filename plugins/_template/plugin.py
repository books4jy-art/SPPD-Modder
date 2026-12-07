"""Starting point for a new plugin. See docs/WRITING_PLUGINS.md."""

from canvas.plugin_api import ActionError, CanvasPlugin


class Plugin(CanvasPlugin):
    def on_enable(self):
        self.ctx.log("enabled")

    def panel(self):
        return [{"type": "text", "text": f"{self.ctx.settings['greeting']}! This is my plugin."}]

    def actions(self):
        return [{
            "id": "say",
            "label": "Say something",
            "params": [{"key": "name", "type": "string", "label": "Name", "default": "world"}],
        }]

    def run_action(self, action_id, params):
        if action_id == "say":
            return [{"type": "notice", "level": "info", "text": f"{self.ctx.settings['greeting']}, {params['name']}!"}]
        raise ActionError(f"unknown action '{action_id}'")
