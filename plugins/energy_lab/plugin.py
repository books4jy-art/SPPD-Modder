"""Energy Lab: configurable energy limits and regeneration for the test player."""

from canvas.plugin_api import ActionError, CanvasPlugin

PROFILES = {"Fast testing": "profile_1", "Normal": "profile_2", "Scarce": "profile_3"}


def _parse_profile(text: str):
    try:
        max_energy, regen = (int(part.strip()) for part in text.split(","))
    except ValueError:
        raise ActionError(f"Profile '{text}' must look like  max,regen_seconds  e.g. 3,3600")
    if max_energy < 0 or regen < 0:
        raise ActionError("Profile values cannot be negative.")
    return max_energy, regen


def _describe(energy: dict) -> dict:
    regen = energy.get("regen_seconds")
    items = dict(energy)
    if isinstance(regen, int):
        items["regen_readable"] = f"{regen // 3600}h {regen % 3600 // 60}m {regen % 60}s per point"
    return items


class Plugin(CanvasPlugin):
    def on_settings_changed(self, old, new):
        for key in PROFILES.values():
            _parse_profile(new[key])  # report a bad profile as soon as it is saved

    def _player(self, params=None) -> str:
        player_id = ((params or {}).get("player_id") or "").strip() or self.ctx.server.player_id
        if not player_id:
            raise ActionError("Choose a test player under Connection, or enter a player ID.")
        return player_id

    def panel(self):
        server = self.ctx.server
        if not server.player_id:
            return [{"type": "notice", "level": "info", "text": "Choose a test player under Connection."}]
        energy = server.call("player.energy.get", player_id=server.player_id)
        return [{"type": "kv", "title": f"Energy of {server.player_id}", "items": _describe(energy)}]

    def actions(self):
        player = {"key": "player_id", "type": "string", "label": "Player ID (empty = test player)", "default": ""}
        actions = [
            {"id": "set", "label": "Set energy values", "description": "-1 leaves a value unchanged.", "params": [
                {"key": "current", "type": "int", "label": "Current energy", "default": -1, "min": -1},
                {"key": "max", "type": "int", "label": "Maximum energy", "default": -1, "min": -1},
                {"key": "regen_seconds", "type": "int", "label": "Seconds to regain one point", "default": -1, "min": -1},
                player]},
            {"id": "refill", "label": "Refill to maximum", "params": [player]},
            {"id": "profile", "label": "Apply profile", "params": [
                {"key": "profile", "type": "choice", "label": "Profile", "choices": list(PROFILES), "default": "Fast testing"},
                {"key": "refill", "type": "bool", "label": "Also refill", "default": True}, player]},
        ]
        if self.ctx.server.has("server.rules.set"):
            actions.append({"id": "free_energy", "label": "Energy costs (server rule)",
                            "description": "Switch the server's ignore_energy_costs development rule.",
                            "params": [{"key": "value", "type": "bool", "label": "Ignore energy costs", "default": True}]})
        return actions

    def run_action(self, action_id, params):
        server = self.ctx.server
        if action_id == "free_energy":
            rules = server.call("server.rules.set", rule="ignore_energy_costs", value=params["value"])
            return [{"type": "kv", "title": "Rules now", "items": {k: ("on" if v else "off") for k, v in rules.items()}}]

        player_id = self._player(params)
        if action_id == "set":
            changes = {k: params[k] for k in ("current", "max", "regen_seconds") if params[k] >= 0}
            if not changes:
                raise ActionError("Enter at least one value (or leave -1 to keep it).")
            energy = server.call("player.energy.set", player_id=player_id, **changes)
        elif action_id == "refill":
            current = server.call("player.energy.get", player_id=player_id)
            energy = server.call("player.energy.set", player_id=player_id, current=current.get("max", 0))
        elif action_id == "profile":
            max_energy, regen = _parse_profile(self.ctx.settings[PROFILES[params["profile"]]])
            changes = {"max": max_energy, "regen_seconds": regen}
            if params["refill"]:
                changes["current"] = max_energy
            energy = server.call("player.energy.set", player_id=player_id, **changes)
        else:
            raise ActionError(f"unknown action '{action_id}'")
        return [{"type": "kv", "title": f"Energy of {player_id} now", "items": _describe(energy)}]
