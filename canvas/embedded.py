"""Start Canvas inside another program (used by the Android app).

The web page runs in a background thread on 127.0.0.1 and a free port. Every request must
carry `access_key`, so other apps on the same device cannot use the page.
"""

import threading
from pathlib import Path

from .app import ROOT, build
from .web import CanvasWebServer

_running = {}


def start(data_dir: str, access_key: str, plugins_dir: str = None, port: int = 0, host_bridge=None) -> int:
    """Start Canvas once and return the port the web page listens on."""
    if "server" in _running:
        return _running["server"].port
    if not access_key or len(access_key) < 16:
        raise ValueError("access_key must be at least 16 characters")
    platform = None
    if host_bridge is not None:
        # The Android app's GameHostBridge: launch games and open GameLink connections.
        from .host.platforms import AndroidPlatform
        platform = AndroidPlatform(host_bridge)
    config, errors, manager = build(Path(data_dir), Path(plugins_dir) if plugins_dir else ROOT / "plugins", platform)
    server = CanvasWebServer(manager, errors, "127.0.0.1", int(port), access_key=access_key)
    thread = threading.Thread(target=server.serve_forever, name="canvas-web", daemon=True)
    thread.start()
    _running.update(server=server, manager=manager, thread=thread)
    return server.port


def stop() -> None:
    server = _running.pop("server", None)
    manager = _running.pop("manager", None)
    _running.clear()
    if server:
        server.shutdown()
    if manager:
        manager.shutdown()
