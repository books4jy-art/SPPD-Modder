"""Called by the Android app: put the unpacked Canvas on the import path and start it."""

import sys


def start(app_dir: str, data_dir: str, access_key: str, host_bridge=None) -> int:
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    from canvas import embedded

    return embedded.start(data_dir, access_key, plugins_dir=app_dir + "/plugins", host_bridge=host_bridge)
