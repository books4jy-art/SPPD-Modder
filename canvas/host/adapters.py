"""Game adapters: everything game-specific, kept apart from the plugin runtime.

An adapter says which host capabilities a game supports, how sure we are of each, and how to
use them. Plugins never talk to an adapter directly; they use ctx.host (runtime.HostAccess),
which checks their permissions first.

Evidence for each capability:
  documented           part of a documented interface: Android APIs, the GameLink contract a
                       game embeds, or the admin API of a server whose operator agreed
  unverified           might be possible, nobody has checked; never used until verified
  needs_authorization  only with permission from the rights holder (client) or the server
                       operator (server data); not built for Phone Destroyer
"""

from dataclasses import asdict, dataclass

from .. import versioning

DOCUMENTED, UNVERIFIED, NEEDS_AUTH = "documented", "unverified", "needs_authorization"

# The host API surface. Plugins name these in "requires_host" and the permission system maps
# them to permissions (permissions.py).
HOST_CAPABILITIES = {
    "game.version": "installed game version",
    "game.launch": "start the game",
    "game.close": "close the game",
    "game.foreground": "whether the game is on screen",
    "game.state.read": "read game state",
    "game.state.write": "change game state",
    "game.actions": "run game actions",
    "game.events": "receive game events",
    "player.data": "player account data through the server",
}


@dataclass
class Capability:
    name: str
    supported: bool        # the adapter can provide it at all (compatibility)
    evidence: str          # documented | unverified | needs_authorization
    via: str               # gamelink | android | server | none
    reason: str = ""
    available: bool = False  # usable right now (set by the runtime)

    def to_json(self):
        return dict(asdict(self), description=HOST_CAPABILITIES.get(self.name, ""))


class GameAdapter:
    id = ""
    name = ""
    package = ""
    supported_versions = ""   # a versioning spec, e.g. ">=1.0.0, <2.0.0"
    uses_gamelink = False

    def capabilities(self, platform, hello=None) -> dict:
        raise NotImplementedError

    def version_supported(self, version: str):
        """(ok, text)."""
        if not version:
            return False, f"{self.name} is not installed (or its version cannot be read)"
        try:
            ok = versioning.satisfies(version, self.supported_versions)
        except ValueError:
            return False, f"cannot read version '{version}'"
        return ok, (f"version {version} is supported" if ok
                    else f"version {version} is not supported (this adapter supports {self.supported_versions})")


class TestGameAdapter(GameAdapter):
    """The SPPD Modder Test Game: a game we wrote, which embeds the GameLink SDK."""

    id = "testgame"
    name = "SPPD Modder Test Game"
    package = "io.github.sppdmodder.testgame"
    supported_versions = ">=1.0.0, <2.0.0"
    uses_gamelink = True

    def capabilities(self, platform, hello=None) -> dict:
        link = "declared by the game through GameLink (link.hello)"
        caps = {
            "game.version": Capability("game.version", True, DOCUMENTED, platform.kind, "read from the installed package"),
            "game.launch": Capability("game.launch", True, DOCUMENTED, platform.kind, "explicit launch intent / process start"),
            "game.close": Capability("game.close", True, DOCUMENTED, "gamelink", "the game closes itself on request (game.close)"),
            "game.foreground": Capability("game.foreground", platform.kind == "android", DOCUMENTED, platform.kind,
                                          "Android usage access" if platform.kind == "android"
                                          else "not tracked on a computer"),
        }
        for name, ok in (("game.state.read", True), ("game.state.write", bool(hello and hello.get("writable"))),
                         ("game.actions", bool(hello and hello.get("actions"))), ("game.events", bool(hello and hello.get("events")))):
            supported = ok if hello is not None else True
            caps[name] = Capability(name, supported, DOCUMENTED, "gamelink", link if supported else "the game does not offer it")
        caps["player.data"] = Capability("player.data", False, DOCUMENTED, "none", "the test game has no server accounts")
        return caps


class SppdAdapter(GameAdapter):
    """South Park: Phone Destroyer. The client has no extension interface, so only Android-level
    facts about the app and (with an operator's permission) server data are available."""

    id = "sppd"
    name = "South Park: Phone Destroyer"
    package = "com.ubisoft.dragonfire"
    supported_versions = ">=5.4.2, <5.4.3"  # the only version this project has looked at

    NO_INTERFACE = ("Phone Destroyer offers no SDK, intent, content provider or service for other apps "
                    "(nothing documented, nothing in its declared manifest metadata). Reaching its internal "
                    "state would mean modifying or injecting code into the client: only with the rights "
                    "holder's permission, and excluded by this project.")

    def __init__(self, server_capabilities=lambda: set()):
        self._server_capabilities = server_capabilities

    def capabilities(self, platform, hello=None) -> dict:
        android = platform.kind == "android"
        server_ops = {op for op in self._server_capabilities() if op.startswith("player.")}
        return {
            "game.version": Capability("game.version", True, DOCUMENTED, platform.kind,
                                       "PackageManager (package declared in <queries>)"),
            "game.launch": Capability("game.launch", android, DOCUMENTED, platform.kind,
                                      "its normal launcher intent, exactly as the home screen starts it"
                                      if android else "the game only runs on Android"),
            "game.close": Capability("game.close", False, DOCUMENTED, "none",
                                     "Android does not let one app close another; the user closes it"),
            "game.foreground": Capability("game.foreground", android, DOCUMENTED, platform.kind,
                                          "Android usage access (UsageStatsManager), if the user grants it"),
            "game.state.read": Capability("game.state.read", False, NEEDS_AUTH, "none", self.NO_INTERFACE),
            "game.state.write": Capability("game.state.write", False, NEEDS_AUTH, "none", self.NO_INTERFACE),
            "game.actions": Capability("game.actions", False, NEEDS_AUTH, "none", self.NO_INTERFACE),
            "game.events": Capability("game.events", False, UNVERIFIED, "none",
                                      "no documented events; whether the game exposes any (deep links, broadcasts) "
                                      "has not been checked, and nothing is used until it is"),
            "player.data": Capability("player.data", bool(server_ops), NEEDS_AUTH, "server",
                                      ("through the private server's admin API, with the operator's tester token: "
                                       + ", ".join(sorted(server_ops))) if server_ops else
                                      "needs a private server with the SPPD Modder extension and its operator's token"),
        }


def default_adapters(server_capabilities):
    return {a.id: a for a in (TestGameAdapter(), SppdAdapter(server_capabilities))}
