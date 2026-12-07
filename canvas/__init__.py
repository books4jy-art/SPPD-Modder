"""Phone Destroyer Canvas: a plugin framework for a private South Park: Phone Destroyer server.

The framework runs as its own program, outside the game. It talks to a private server through
an administrative API (see docs/ADMIN_API.md) and never modifies the game client.
"""

# Version of the framework itself. Plugins can require a minimum version in plugin.json.
FRAMEWORK_VERSION = "0.2.0"

# Version of the Python interface plugins are written against (canvas.plugin_api).
# A plugin whose "api_version" differs is reported as incompatible instead of being loaded.
PLUGIN_API_VERSION = 1

# Version of the HTTP admin API contract the framework expects from a server.
ADMIN_API_VERSION = 1

# Game client version this build of Canvas was prepared for. The game files examined while
# designing it (Android package com.ubisoft.dragonfire) are a Unity 2022.3.62f2 build.
# Changeable in data/config.json ("game" -> "version").
DEFAULT_GAME_VERSION = "5.4.2"
