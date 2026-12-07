"""The interface every server connection implements."""


class ConnectorError(Exception):
    """A call to the server failed. `code` follows the error codes in docs/ADMIN_API.md."""

    def __init__(self, message: str, code: str = "connection_error"):
        super().__init__(message)
        self.code = code


class MissingCapability(ConnectorError):
    """The server (or the plugin's manifest) does not provide the requested operation."""

    def __init__(self, message: str):
        super().__init__(message, code="missing_capability")


class Connector:
    """A connection to a server.

    Every server feature is an "operation" with a dotted name such as "player.resources.set".
    The server says which operations it supports (its "capabilities"); the framework uses that
    list to decide which plugins can be enabled.
    """

    type_name = "base"

    def connect(self) -> dict:
        """Open the connection and return server information.

        Must return {"server": {...}, "admin_api_version": int, "capabilities": [op names]}.
        Raises ConnectorError if the server cannot be reached or refuses access.
        """
        raise NotImplementedError

    def call(self, op: str, params: dict):
        """Run one operation and return its result. Raises ConnectorError on failure."""
        raise NotImplementedError

    def describe(self) -> str:
        """A short human-readable description, e.g. 'Sandbox (data/sandbox/world.json)'."""
        return self.type_name

    def close(self):
        pass
