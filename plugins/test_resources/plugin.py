"""Test Resources: configurable test currency, presets and resource-cost rules."""

from canvas.plugin_api import ActionError, CanvasPlugin

RULE_HELP = {
    "player": "Only for this player account. The server must apply the rule for it to matter.",
    "server": "Server-wide: affects every player. Rules are enforced by the server; the sandbox only stores them.",
}


def rule_scope(server):
    """'player' if per-account rules are available, else 'server', else None."""
    if server.has("player.rules.set"):
        return "player"
    if server.has("server.rules.set"):
        return "server"
    return None


def rules_block(server):
    if server.has("player.rules.get") and server.player_id:
        rules = server.call("player.rules.get", player_id=server.player_id)
        own = rules.pop("account_only", {}) or {}
        return {"type": "kv", "title": f"Development rules for {server.player_id}",
                "items": {k: ("on" if v else "off") + (" (this account)" if own.get(k) else "") for k, v in rules.items()}}
    if server.has("server.rules.get"):
        rules = server.call("server.rules.get")
        return {"type": "kv", "title": "Server development rules (all players)",
                "items": {k: ("on" if v else "off") for k, v in rules.items()}}
    return None


def set_rule(server, player_id, rule, value):
    if rule_scope(server) == "player":
        rules = server.call("player.rules.set", player_id=player_id, rule=rule, value=value)
        rules.pop("account_only", None)
        title = f"Rules for {player_id} now"
    else:
        rules = server.call("server.rules.set", rule=rule, value=value)
        title = "Server rules now (all players)"
    return {"type": "kv", "title": title, "items": {k: ("on" if v else "off") for k, v in rules.items()}}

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

    def _check(self, resource, amount):
        if amount < 0:
            raise ActionError("Amounts cannot be negative.")
        if amount > self.ctx.settings["max_amount"]:
            raise ActionError(f"{amount} is above the safety limit set in this plugin's settings.")
        server_max = self.ctx.server.resource_limit(resource)
        if server_max is not None and amount > server_max:
            raise ActionError(f"Your tester token allows at most {server_max} {resource}.")

    def _set(self, player_id, resource, amount) -> dict:
        self._check(resource, amount)
        return self.ctx.server.call("player.resources.set", player_id=player_id, resource=resource, amount=amount)

    def panel(self):
        server = self.ctx.server
        blocks = []
        if server.player_id:
            blocks.append({"type": "kv", "title": f"Resources of {server.player_id}", "items": self._resources(server.player_id)})
        else:
            blocks.append({"type": "notice", "level": "info", "text": "Choose a test player under Connection."})
        rules = rules_block(server)
        if rules:
            blocks.append(rules)
        else:
            blocks.append({"type": "notice", "level": "info",
                           "text": "This connection cannot read development rules, so resource costs cannot be "
                                   "lifted from here."})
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
        if rule_scope(self.ctx.server):
            actions.append({"id": "rule", "label": "Switch a development rule",
                            "description": RULE_HELP[rule_scope(self.ctx.server)],
                            "params": [{"key": "rule", "type": "string", "label": "Rule", "default": RESOURCE_RULES[0]},
                                       {"key": "value", "type": "bool", "label": "On", "default": True}]
                            + ([player] if rule_scope(self.ctx.server) == "player" else [])})
        return actions

    def run_action(self, action_id, params):
        player_id = self._player(params)
        if action_id == "rule":
            return [set_rule(self.ctx.server, player_id, params["rule"].strip(), params["value"])]

        if action_id == "set":
            result = self._set(player_id, params["resource"].strip(), params["amount"])
        elif action_id == "add":
            current = self._resources(player_id).get(params["resource"].strip(), 0)
            result = self._set(player_id, params["resource"].strip(), current + params["delta"])
        elif action_id == "preset":
            amount = {"small": self.ctx.settings["preset_small"], "large": self.ctx.settings["preset_large"],
                      "zero": 0}[params["preset"]]
            # A preset is capped at the tester token's limit for each resource (explicit amounts are not).
            targets = {}
            for name in self._resources(player_id):
                server_max = self.ctx.server.resource_limit(name)
                targets[name] = min(amount, server_max) if server_max is not None else amount
                self._check(name, targets[name])  # check all first, so a refused one changes nothing
            result = {}
            for name, value in targets.items():
                result = self._set(player_id, name, value)
            capped = [f"{n} ({v})" for n, v in targets.items() if v < amount]
            if capped:
                return [{"type": "kv", "title": f"Resources of {player_id} now", "items": result},
                        {"type": "notice", "level": "info",
                         "text": "Capped at your tester token's limit: " + ", ".join(capped)}]
        else:
            raise ActionError(f"unknown action '{action_id}'")
        return [{"type": "kv", "title": f"Resources of {player_id} now", "items": result}]
