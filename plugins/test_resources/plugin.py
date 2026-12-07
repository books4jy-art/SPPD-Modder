"""Test Resources: configurable test currency, presets and resource-cost rules."""

from canvas.plugin_api import ActionError, CanvasPlugin

RESOURCE_RULES = ("ignore_resource_costs",)


class Plugin(CanvasPlugin):
    def _player(self, params=None) -> str:
        player_id = ((params or {}).get("player_id") or "").strip() or self.ctx.server.player_id
        if not player_id:
            raise ActionError("Choose a test player under Connection, or enter a player ID.")
        return player_id

    def _resources(self, player_id) -> dict:
        result = self.ctx.server.call("player.resources.get", player_id=player_id)
        return result if isinstance(result, dict) else {}

    def _set(self, player_id, resource, amount) -> dict:
        if amount < 0:
            raise ActionError("Amounts cannot be negative.")
        if amount > self.ctx.settings["max_amount"]:
            raise ActionError(f"{amount} is above the safety limit set in this plugin's settings.")
        return self.ctx.server.call("player.resources.set", player_id=player_id, resource=resource, amount=amount)

    def panel(self):
        server = self.ctx.server
        blocks = []
        if server.player_id:
            blocks.append({"type": "kv", "title": f"Resources of {server.player_id}", "items": self._resources(server.player_id)})
        else:
            blocks.append({"type": "notice", "level": "info", "text": "Choose a test player under Connection."})
        if server.has("server.rules.get"):
            rules = server.call("server.rules.get")
            blocks.append({"type": "kv", "title": "Server development rules",
                           "items": {k: ("on" if v else "off") for k, v in rules.items()}})
        else:
            blocks.append({"type": "notice", "level": "info",
                           "text": "The server does not offer development rules (server.rules.*), so resource "
                                   "costs cannot be lifted from here."})
        return blocks

    def actions(self):
        player = {"key": "player_id", "type": "string", "label": "Player ID (empty = test player)", "default": ""}
        resource = {"key": "resource", "type": "string", "label": "Resource name", "default": "coins"}
        actions = [
            {"id": "set", "label": "Set amount", "params": [
                resource, {"key": "amount", "type": "int", "label": "Amount", "default": self.ctx.settings["preset_small"],
                           "min": 0}, player]},
            {"id": "add", "label": "Add or subtract", "description": "Use a negative number to subtract.", "params": [
                resource, {"key": "delta", "type": "int", "label": "Change by", "default": 100}, player]},
            {"id": "preset", "label": "Apply preset to every resource", "params": [
                {"key": "preset", "type": "choice", "label": "Preset", "choices": ["small", "large", "zero"],
                 "default": "small"}, player]},
        ]
        if self.ctx.server.has("server.rules.set"):
            actions.append({"id": "rule", "label": "Switch a development rule",
                            "description": "Rules are enforced by the server; the sandbox only stores them.",
                            "params": [{"key": "rule", "type": "string", "label": "Rule", "default": RESOURCE_RULES[0]},
                                       {"key": "value", "type": "bool", "label": "On", "default": True}]})
        return actions

    def run_action(self, action_id, params):
        if action_id == "rule":
            rules = self.ctx.server.call("server.rules.set", rule=params["rule"].strip(), value=params["value"])
            return [{"type": "kv", "title": "Rules now", "items": {k: ("on" if v else "off") for k, v in rules.items()}}]

        player_id = self._player(params)
        if action_id == "set":
            result = self._set(player_id, params["resource"].strip(), params["amount"])
        elif action_id == "add":
            current = self._resources(player_id).get(params["resource"].strip(), 0)
            result = self._set(player_id, params["resource"].strip(), current + params["delta"])
        elif action_id == "preset":
            amount = {"small": self.ctx.settings["preset_small"], "large": self.ctx.settings["preset_large"],
                      "zero": 0}[params["preset"]]
            result = {}
            for name in self._resources(player_id):
                result = self._set(player_id, name, amount)
        else:
            raise ActionError(f"unknown action '{action_id}'")
        return [{"type": "kv", "title": f"Resources of {player_id} now", "items": result}]
