"""Test Game Lab: the host API (ctx.host) against whichever game is hosted.

It never names a game or a protocol. It asks the host what the game offers (capabilities and
the game's description) and builds its panel and actions from that, so the same plugin works
with the GameLink test game and with Pocket Orchard, and degrades where a capability is missing.
"""

from canvas.plugin_api import ActionError, CanvasPlugin


class Plugin(CanvasPlugin):
    def _offers(self, capability):
        c = self.ctx.host.capabilities().get(capability)
        return bool(c and c["supported"] and c["available"])

    def panel(self):
        host = self.ctx.host
        info = host.info()
        game = info["game"] or {}
        blocks = [{"type": "kv", "title": "Hosted game", "items": {
            "Game": info["name"], "Installed version": info["installed_version"] or "not installed",
            "Session": info["session"], "Integration": game.get("protocol") or info["integration"] or "none"}}]
        caps = host.capabilities()
        blocks.append({"type": "table", "title": "What this game offers plugins", "columns": ["Capability", "Status", "Why"],
                       "rows": [[n, "available" if c["available"] else ("supported" if c["supported"] else "not offered"),
                                 c["reason"]] for n, c in caps.items()]})
        if info["session"] != "connected":
            blocks.append({"type": "notice", "level": "info", "text": "Launch or attach the game to read it."})
            return blocks
        blocks.append({"type": "kv", "title": "Game state (through the host API)", "items": host.state()})
        if host.can("game.events") and self._offers("game.events"):
            events = host.events(0)["events"][-8:]
            blocks.append({"type": "table", "title": "Recent game events", "columns": ["#", "Event", "Data"],
                           "rows": [[e["seq"], e["type"], e["data"]] for e in reversed(events)]})
        missing = [p for p in ("game.state.write", "game.actions", "game.lifecycle") if not host.can(p)]
        if missing:
            blocks.append({"type": "notice", "level": "warning",
                           "text": "Not granted yet (Diagnostics page, Game host): " + ", ".join(missing)})
        return blocks

    def actions(self):
        acts = [{"id": a, "label": a.capitalize() + " game"} for a in ("launch", "attach", "disconnect", "close", "restart")]
        try:
            game = self.ctx.host.info()["game"] or {}
        except ActionError:
            return acts
        if game.get("writable") and self._offers("game.state.write"):
            keys = sorted(game["writable"])
            acts.append({"id": "set", "label": "Set a value", "params": [
                {"key": "key", "type": "choice", "label": "Value", "choices": keys, "default": keys[0]},
                {"key": "value", "type": "int", "label": "New value", "default": 0, "min": 0}]})
        if game.get("actions") and self._offers("game.actions"):
            acts.append({"id": "run", "label": "Run a game action", "params": [
                {"key": "name", "type": "choice", "label": "Action", "choices": game["actions"], "default": game["actions"][0]}]})
        return acts

    def run_action(self, action_id, params):
        host = self.ctx.host
        if action_id in ("launch", "attach", "disconnect", "close", "restart"):
            status = getattr(host, action_id)()
            return [{"type": "kv", "title": "Session", "items": {"state": status["state"]}}]
        if action_id == "set":
            return [{"type": "kv", "title": "Changed in the game", "items": host.set_state(params["key"], params["value"])}]
        if action_id == "run":
            result = host.run(params["name"])
            return [{"type": "kv", "title": f"After '{params['name']}'",
                     "items": result if isinstance(result, dict) else {"result": result}}]
        raise ActionError(f"unknown action '{action_id}'")
