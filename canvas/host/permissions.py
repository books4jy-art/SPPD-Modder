"""Plugin permissions for the host API.

A plugin declares the permissions it wants in plugin.json ("host_permissions"). Reading is
granted when the plugin is declared; anything that changes the game or starts/stops it must
also be granted by the user, per plugin. An undeclared permission is never usable, whatever
the user granted.
"""

# permission -> (level, what it allows, host capability it needs)
PERMISSIONS = {
    "game.info":        ("normal", "see which game is hosted, its version and the session state", None),
    "game.state.read":  ("normal", "read game state", "game.state.read"),
    "game.events":      ("normal", "receive game events", "game.events"),
    "game.state.write": ("sensitive", "change game state", "game.state.write"),
    "game.actions":     ("sensitive", "run game actions", "game.actions"),
    "game.lifecycle":   ("sensitive", "launch, close and restart the game", "game.launch"),
}


def check_declared(values) -> list:
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        return ["'host_permissions' must be a list of permission names"]
    unknown = [v for v in values if v not in PERMISSIONS]
    return [f"'host_permissions': unknown permission(s) {', '.join(unknown)}"] if unknown else []


def effective(declared, granted) -> set:
    """What a plugin may use: declared normal permissions, plus declared sensitive ones the user granted."""
    out = set()
    for name in declared or []:
        level = PERMISSIONS.get(name, (None,))[0]
        if level == "normal" or (level == "sensitive" and name in (granted or [])):
            out.add(name)
    return out


def describe(declared, granted) -> list:
    eff = effective(declared, granted)
    return [{"permission": n, "level": PERMISSIONS[n][0], "what": PERMISSIONS[n][1], "granted": n in eff}
            for n in declared or [] if n in PERMISSIONS]
