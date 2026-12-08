"""Starts Canvas: loads the configuration, the plugins, the server connection and the web page."""

import argparse
import signal
import sys
import threading
import webbrowser
from pathlib import Path

from . import FRAMEWORK_VERSION
from .config import ConfigStore
from .errors import ErrorLog
from .plugin_manager import PluginManager
from .web import CanvasWebServer

ROOT = Path(__file__).resolve().parent.parent


def build(data_dir: Path = None, plugins_dir: Path = None, host_platform=None):
    data_dir = Path(data_dir or ROOT / "data")
    plugins_dir = Path(plugins_dir or ROOT / "plugins")
    errors = ErrorLog(data_dir / "logs")
    config = ConfigStore(data_dir / "config.json")
    manager = PluginManager(plugins_dir, data_dir, config, errors, host_platform=host_platform)
    manager.start()
    return config, errors, manager


def main(argv=None):
    if sys.version_info < (3, 9):
        print("Canvas needs Python 3.9 or newer. Download it from https://www.python.org/downloads/")
        return 1
    parser = argparse.ArgumentParser(description="Phone Destroyer Canvas plugin manager")
    parser.add_argument("--port", type=int, help="web page port (default from config, 8765)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--data-dir", help="where config, logs and sandbox data are kept (default ./data)")
    args = parser.parse_args(argv)

    config, errors, manager = build(args.data_dir)
    web_cfg = config.data["web"]
    host = web_cfg.get("host", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("For safety Canvas only listens on this computer; ignoring web.host =", host)
        host = "127.0.0.1"
    try:
        server = CanvasWebServer(manager, errors, host, args.port or int(web_cfg.get("port", 8765)))
    except OSError as exc:
        print(f"Could not open the web page port: {exc}\nTry another port, e.g.  python canvas.py --port 8766")
        manager.shutdown()
        return 1

    print(f"Phone Destroyer Canvas {FRAMEWORK_VERSION}")
    print(f"Open {server.url} in your browser. Press Ctrl+C here to stop.")
    if web_cfg.get("open_browser", True) and not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(server.url)).start()

    def _on_terminate(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _on_terminate)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        manager.shutdown()
    return 0
