"""Card Lab: card catalogue, collection editing, upgrade levels and test decks."""

from canvas.plugin_api import ActionError, CanvasPlugin


class Plugin(CanvasPlugin):
    # Helpers --------------------------------------------------------------------------------

    def _player(self, params=None) -> str:
        player_id = ((params or {}).get("player_id") or "").strip() or self.ctx.server.player_id
        if not player_id:
            raise ActionError("Choose a test player under Connection, or enter a player ID.")
        return player_id

    def _catalog(self) -> list:
        catalog = self.ctx.server.call("cards.catalog")
        return catalog if isinstance(catalog, list) else []

    def _card_def(self, card_id: str) -> dict:
        for card in self._catalog():
            if card.get("card_id") == card_id:
                return card
        raise ActionError(f"'{card_id}' is not in the server's card catalogue.")

    @staticmethod
    def _parse_ids(text: str) -> list:
        return [part.strip() for part in text.replace("\n", ",").split(",") if part.strip()]

    # Page -----------------------------------------------------------------------------------

    def panel(self):
        server = self.ctx.server
        catalog = self._catalog()
        theme = self.ctx.settings["theme_filter"]
        shown = [c for c in catalog if theme == "all" or str(c.get("theme", "")).lower() == theme]
        owned = {}
        blocks = []
        if server.player_id:
            owned = {c["card_id"]: c for c in server.call("player.cards.get", player_id=server.player_id)}
        else:
            blocks.append({"type": "notice", "level": "info",
                           "text": "Choose a test player under Connection to see which cards they own."})
        rows = []
        for card in shown:
            mine = owned.get(card.get("card_id"))
            rows.append([
                card.get("card_id", ""), card.get("name", ""), card.get("rarity", ""), card.get("theme", ""),
                card.get("cost", ""), card.get("max_level", ""),
                mine["level"] if mine else "–", mine.get("copies", 0) if mine else 0,
            ])
        blocks.append({"type": "table", "title": f"Card catalogue ({len(shown)} of {len(catalog)})",
                       "columns": ["Card ID", "Name", "Rarity", "Theme", "Cost", "Max level", "Owned level", "Copies"],
                       "rows": rows})
        if server.player_id and server.has("player.decks.get"):
            decks = server.call("player.decks.get", player_id=server.player_id)
            blocks.append({"type": "table", "title": "Decks", "columns": ["Deck ID", "Name", "Cards"],
                           "rows": [[d.get("deck_id"), d.get("name"), ", ".join(d.get("card_ids", []))] for d in decks]})
        return blocks

    # Actions --------------------------------------------------------------------------------

    def actions(self):
        player = {"key": "player_id", "type": "string", "label": "Player ID (empty = test player)", "default": ""}
        card = {"key": "card_id", "type": "string", "label": "Card ID", "default": ""}
        actions = [
            {"id": "give", "label": "Give card", "description": "Add a card to the player's collection.",
             "params": [card, {"key": "copies", "type": "int", "label": "Copies", "default": 1, "min": 1, "max": 100000},
                        {"key": "level", "type": "int", "label": "Level (0 = setting default)", "default": 0, "min": 0, "max": 99},
                        player]},
            {"id": "set_level", "label": "Set upgrade level", "description": "Change the level of a card the player owns.",
             "params": [card, {"key": "level", "type": "int", "label": "Level", "default": 1, "min": 1, "max": 99}, player]},
            {"id": "remove", "label": "Remove card", "description": "Take a card out of the player's collection.",
             "params": [card, player], "confirm": "Remove this card from the player's collection?"},
            {"id": "give_all", "label": "Give every card",
             "description": "Give the player one copy of every collectible card in the catalogue (cards they own keep their level).",
             "params": [{"key": "max_level", "type": "bool", "label": "Also raise every card to its maximum level",
                         "default": False}, player],
             "confirm": "Change every card in the player's collection?" if self.ctx.settings["confirm_bulk"] else None},
        ]
        if self.ctx.server.has("player.decks.set"):
            actions.append({
                "id": "save_deck", "label": "Save test deck",
                "description": "Create or replace a deck. Card IDs separated by commas.",
                "params": [{"key": "deck_id", "type": "string", "label": "Deck ID", "default": "test-deck-1"},
                           {"key": "name", "type": "string", "label": "Deck name", "default": "Test deck"},
                           {"key": "card_ids", "type": "string", "label": "Card IDs", "default": ""}, player],
            })
        return actions

    def _level_cap(self) -> int:
        """The highest level the connection allows (a tester token can set a limit)."""
        cap = self.ctx.server.limit("max_card_level")
        return cap if cap is not None else 10**9

    def run_action(self, action_id, params):
        server = self.ctx.server
        player_id = self._player(params)

        if action_id == "give":
            card_def = self._card_def(params["card_id"].strip())
            level = params["level"] or self.ctx.settings["default_level"]
            level = min(level, card_def.get("max_level", level), self._level_cap())
            owned = {c["card_id"]: c for c in server.call("player.cards.get", player_id=player_id)}
            copies = owned.get(card_def["card_id"], {}).get("copies", 0) + params["copies"]
            entry = server.call("player.cards.set", player_id=player_id, card_id=card_def["card_id"],
                                copies=copies, level=level)
            return [{"type": "kv", "title": f"Given to {player_id}", "items": entry}]

        if action_id == "set_level":
            card_def = self._card_def(params["card_id"].strip())
            max_level = card_def.get("max_level")
            if max_level and params["level"] > max_level:
                raise ActionError(f"{card_def['card_id']} goes up to level {max_level}.")
            if params["level"] > self._level_cap():
                raise ActionError(f"Your tester token allows card levels up to {self._level_cap()}.")
            entry = server.call("player.cards.set", player_id=player_id, card_id=card_def["card_id"], level=params["level"])
            return [{"type": "kv", "title": "Level changed", "items": entry}]

        if action_id == "remove":
            server.call("player.cards.set", player_id=player_id, card_id=params["card_id"].strip(), remove=True)
            return [{"type": "notice", "level": "info", "text": f"Removed {params['card_id']} from {player_id}."}]

        if action_id == "give_all":
            owned = {c["card_id"]: c for c in server.call("player.cards.get", player_id=player_id)}
            changed = 0
            for card in self._catalog():
                if card.get("collectible") is False:
                    continue  # summoned units (catalogues that say so) cannot be owned
                cid = card.get("card_id")
                current = owned.get(cid)
                level = card.get("max_level", 1) if params["max_level"] else (
                    current["level"] if current else min(self.ctx.settings["default_level"], card.get("max_level", 99)))
                level = min(level, self._level_cap())
                copies = max(1, current.get("copies", 0)) if current else 1
                server.call("player.cards.set", player_id=player_id, card_id=cid, copies=copies, level=level)
                changed += 1
            return [{"type": "notice", "level": "info", "text": f"Updated {changed} cards for {player_id}."}]

        if action_id == "save_deck":
            card_ids = self._parse_ids(params["card_ids"])
            if not card_ids:
                raise ActionError("Enter at least one card ID.")
            deck = server.call("player.decks.set", player_id=player_id, deck_id=params["deck_id"].strip(),
                               name=params["name"], card_ids=card_ids)
            return [{"type": "kv", "title": "Deck saved",
                     "items": {"Deck ID": deck.get("deck_id"), "Name": deck.get("name"),
                               "Cards": ", ".join(deck.get("card_ids", []))}}]

        raise ActionError(f"unknown action '{action_id}'")
