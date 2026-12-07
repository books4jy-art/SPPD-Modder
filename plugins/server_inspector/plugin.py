"""Server Inspector: a read-only example plugin.

It shows the pieces most plugins use: declared capabilities, settings, a page (panel) and
actions with parameters.
"""

from canvas.plugin_api import ActionError, CanvasPlugin

# Read-only operations this plugin can show, with a friendly title for each.
VIEWS = {
    "player.get": "Profile",
    "player.cards.get": "Cards owned",
    "player.decks.get": "Decks",
    "player.resources.get": "Resources",
    "player.energy.get": "Energy",
}


class Plugin(CanvasPlugin):
    def on_enable(self):
        self.ctx.log("Server Inspector ready")

    # Page -----------------------------------------------------------------------------------

    def panel(self):
        server = self.ctx.server
        info = server.call("server.info")
        blocks = [{"type": "kv", "title": "Server", "items": info if isinstance(info, dict) else {"info": info}}]
        access = server.access
        if access.get("role") == "tester":
            limits = access.get("limits") or {}
            items = {"token": access.get("name", ""), "players": ", ".join(map(str, access.get("players") or []))}
            items.update({k: v for k, v in limits.items() if k != "resource_limits"})
            for res, value in (limits.get("resource_limits") or {}).items():
                items[f"max {res}"] = value
            blocks.append({"type": "kv", "title": "What your tester token allows", "items": items})
        elif access.get("role") == "admin":
            blocks.append({"type": "notice", "level": "info", "text": "Connected with the server's admin token: no limits."})
        if not server.player_id:
            blocks.append({"type": "notice", "level": "info",
                           "text": "No test player is chosen. Set 'Test player ID' under Connection, "
                                   "or use 'List players' below."})
        return blocks

    # Actions --------------------------------------------------------------------------------

    def actions(self):
        server = self.ctx.server
        actions = []
        if server.has("players.list"):
            actions.append({"id": "list_players", "label": "List players",
                            "description": "Players known to the server."})
        if server.has("cards.catalog"):
            actions.append({"id": "card_catalog", "label": "Card catalogue",
                            "description": "Every card the server defines."})
        views = [op for op in VIEWS if server.has(op)]
        if views:
            actions.append({
                "id": "view_player", "label": "View player data",
                "description": "Read one part of a player's data. Leave the player empty to use the test player.",
                "params": [
                    {"key": "what", "type": "choice", "label": "What to show",
                     "choices": [VIEWS[op] for op in views], "default": VIEWS[views[0]]},
                    {"key": "player_id", "type": "string", "label": "Player ID", "default": "", "max_length": 128},
                ],
            })
        return actions

    def run_action(self, action_id, params):
        server = self.ctx.server
        if action_id == "list_players":
            return self._show("Players", server.call("players.list"))
        if action_id == "card_catalog":
            return self._show("Card catalogue", server.call("cards.catalog"))
        if action_id == "view_player":
            player_id = params["player_id"].strip() or server.player_id
            if not player_id:
                raise ActionError("Enter a player ID, or set a test player under Connection.")
            op = next(op for op, title in VIEWS.items() if title == params["what"])
            return self._show(f"{params['what']} of {player_id}", server.call(op, player_id=player_id))
        raise ActionError(f"unknown action '{action_id}'")

    # Display --------------------------------------------------------------------------------

    def _show(self, title, value):
        if self.ctx.settings["show_raw_json"]:
            return [{"type": "json", "title": title, "value": value}]
        if isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
            columns = []
            for row in value:
                columns += [k for k in row if k not in columns]
            limit = self.ctx.settings["max_rows"]
            rows = [[row.get(c, "") for c in columns] for row in value[:limit]]
            blocks = [{"type": "table", "title": title, "columns": columns, "rows": rows}]
            if len(value) > limit:
                blocks.append({"type": "text", "text": f"Showing {limit} of {len(value)} rows."})
            return blocks
        if isinstance(value, dict):
            return [{"type": "kv", "title": title, "items": value}]
        if isinstance(value, list) and not value:
            return [{"type": "notice", "level": "info", "text": f"{title}: nothing to show."}]
        return [{"type": "json", "title": title, "value": value}]
