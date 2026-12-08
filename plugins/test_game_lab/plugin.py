"""Test Game Lab: shows the host API (ctx.host) working against the SPPD Modder Test Game."""

from canvas.plugin_api import ActionError, CanvasPlugin


class Plugin(CanvasPlugin):
    def panel(self):
        host = self.ctx.host
        info = host.info()
        blocks = [{"type": "kv", "title": "Hosted game", "items": {
            "Game": info["name"], "Installed version": info["installed_version"] or "not installed",
            "Session": info["session"]}}]
        if info["session"] != "connected":
            blocks.append({"type": "notice", "level": "info", "text": "Launch the test game to read and change it."})
            return blocks
        blocks.append({"type": "kv", "title": "Game state (read through GameLink)", "items": host.state()})
        if host.can("game.events"):
            events = host.events(0)["events"][-8:]
            blocks.append({"type": "table", "title": "Recent game events", "columns": ["#", "Event", "Data"],
                           "rows": [[e["seq"], e["type"], e["data"]] for e in reversed(events)]})
        missing = [p for p in ("game.state.write", "game.actions", "game.lifecycle") if not host.can(p)]
        if missing:
            blocks.append({"type": "notice", "level": "warning",
                           "text": "Not granted yet (Diagnostics page, Game host): " + ", ".join(missing)})
        return blocks

    def actions(self):
        return [
            {"id": "launch", "label": "Launch test game"},
            {"id": "close", "label": "Close test game"},
            {"id": "restart", "label": "Restart test game"},
            {"id": "set", "label": "Set a value", "params": [
                {"key": "key", "type": "choice", "label": "Value", "choices": ["coins", "energy"], "default": "coins"},
                {"key": "value", "type": "int", "label": "New value", "default": 500, "min": 0}]},
            {"id": "play", "label": "Play one round (game action)"},
            {"id": "pause", "label": "Pause or resume", "params": [
                {"key": "paused", "type": "bool", "label": "Paused", "default": True}]},
        ]

    def run_action(self, action_id, params):
        host = self.ctx.host
        if action_id in ("launch", "close", "restart"):
            status = getattr(host, action_id)()
            return [{"type": "kv", "title": "Session", "items": {"state": status["state"]}}]
        if action_id == "set":
            return [{"type": "kv", "title": "Changed in the game", "items": host.set_state(params["key"], params["value"])}]
        if action_id == "play":
            return [{"type": "kv", "title": "After one round", "items": host.run("play")}]
        if action_id == "pause":
            return [{"type": "kv", "title": "Game", "items": host.run("pause" if params["paused"] else "resume")}]
        raise ActionError(f"unknown action '{action_id}'")
