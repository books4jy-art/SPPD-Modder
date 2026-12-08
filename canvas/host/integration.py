"""Integrations: how the host talks to a game, kept behind one neutral interface.

The host core (lifecycle, runtime, ctx.host) only knows GameConnection. Each integration turns
its own protocol into that interface:

  GameLinkIntegration   GameLink v1 (protocol.py): request/response JSON, game-side event log
  OrchardWire           Orchard Wire v2 (orchard_wire.py): authenticated text frames, pushed events

A game that offers neither (Phone Destroyer) has no integration at all; the host can then only
do what the operating system allows from outside.

The neutral game description returned by describe():
  {integration, protocol, game_id, game_name, game_version,
   readable: [keys], writable: {key: {min, max}}, actions: [names], events: bool, can_close: bool}
"""

from .protocol import LinkError, PROTOCOL_VERSION

# Errors that a retry cannot fix: the session gives up at once instead of trying again.
FINAL_CODES = ("unsupported", "incompatible", "forbidden")


class GameConnection:
    """One live connection to one running game. Failures raise protocol.LinkError with a code:
    link_lost, timeout, incompatible, forbidden, unsupported, or whatever the game reported."""

    def describe(self) -> dict:
        raise NotImplementedError

    def read(self, keys=None) -> dict:
        raise NotImplementedError

    def write(self, key, value) -> dict:
        raise LinkError("this integration cannot change game state", code="unsupported")

    def act(self, name, args=None):
        raise LinkError("this integration has no game actions", code="unsupported")

    def events(self, since=0) -> dict:
        raise LinkError("this integration has no events", code="unsupported")

    def request_close(self) -> bool:
        """Ask the game to close itself. False if the integration has no way to ask."""
        return False

    def close(self):
        """Disconnect (the game keeps running)."""

    @property
    def alive(self) -> bool:
        return False


class Integration:
    name = ""          # also the "via" value of the capabilities it provides
    description = ""

    def launch_extras(self) -> dict:
        """Values the platform passes to the game when it starts it (env vars / intent extras)."""
        return {}

    def connect(self, platform, adapter) -> GameConnection:
        raise NotImplementedError


# --- GameLink ------------------------------------------------------------------------------

class GameLinkConnection(GameConnection):
    def __init__(self, link, hello):
        self._link = link
        self._hello = hello

    def describe(self):
        h = self._hello
        return {"integration": GameLinkIntegration.name, "protocol": f"gamelink/{h.get('protocol')}",
                "game_id": h.get("game_id"), "game_name": h.get("game_name"), "game_version": h.get("game_version"),
                "readable": list(h.get("readable") or []), "writable": dict(h.get("writable") or {}),
                "actions": list(h.get("actions") or []), "events": bool(h.get("events")), "can_close": True}

    def read(self, keys=None):
        return self._link.call("state.get", {"keys": list(keys)} if keys else {})

    def write(self, key, value):
        return self._link.call("state.set", {"key": key, "value": value})

    def act(self, name, args=None):
        return self._link.call("action.run", {"name": name, "args": args or {}})

    def events(self, since=0):
        return self._link.call("events.poll", {"since": int(since)})

    def request_close(self):
        self._link.call("game.close")
        return True

    def close(self):
        self._link.close()

    @property
    def alive(self):
        return self._link.alive


class GameLinkIntegration(Integration):
    name = "gamelink"
    description = "GameLink v1: JSON request/response; Android bound service behind a signature permission"

    def connect(self, platform, adapter):
        link = platform.open_link(adapter)
        try:
            hello = link.call("link.hello")
            if not isinstance(hello, dict) or hello.get("protocol") != PROTOCOL_VERSION:
                raise LinkError(f"the game speaks GameLink {hello.get('protocol') if isinstance(hello, dict) else '?'}, "
                                f"the host needs version {PROTOCOL_VERSION}", code="incompatible")
        except LinkError:
            link.close()
            raise
        return GameLinkConnection(link, hello)
