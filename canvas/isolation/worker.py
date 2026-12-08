"""A plugin worker process. Started by runner.IsolatedPlugin as

    python -I -c "import sys; sys.path.insert(0, ROOT); from canvas.isolation.worker import main; main()"

with an empty environment. It talks JSON lines over its own copies of stdin/stdout; anything the
plugin prints goes to stderr instead. Messages:

  host -> worker  {"op": "init", plugin_id, manifest, folder, data_dir, settings, limits, game}
                  {"op": "call", "method": name, "args": [...]}      run a CanvasPlugin method
                  {"op": "settings", "settings": {...}}               new settings values
                  {"op": "exit"}
  worker -> host  {"ctx": "host.state", "args": [...], "kwargs": {...}}   use ctx (answered with
                  {"ctx_result": ...} or {"ctx_error": {"type", "message", "code"}})
                  {"done": result}   |   {"error": {"type", "message", "code", "trace"}}
"""

import io
import json
import os
import sys
import traceback

PROTO_IN = PROTO_OUT = None


def _send(obj):
    PROTO_OUT.write(json.dumps(obj, default=str) + "\n")
    PROTO_OUT.flush()


def _recv():
    line = PROTO_IN.readline()
    if not line:
        sys.exit(0)  # the host went away
    return json.loads(line)


def _exc_info(exc, crash=False):
    info = {"type": type(exc).__name__, "message": str(exc), "code": getattr(exc, "code", None)}
    if crash:
        info["trace"] = "".join(traceback.format_exception(exc)[-6:])
    return info


class _Remote:
    """ctx.server / ctx.host / ctx.storage in the worker: every call runs in the host, which
    applies the same permission checks as for an in-process plugin."""

    PROPERTIES = {"server": {"connected", "access", "player_id"}}

    def __init__(self, prefix, errors):
        object.__setattr__(self, "_prefix", prefix)
        object.__setattr__(self, "_errors", errors)

    def _call(self, _name, /, *args, **kwargs):
        _send({"ctx": f"{self._prefix}.{_name}", "args": list(args), "kwargs": kwargs})
        while True:
            msg = _recv()
            if "ctx_result" in msg:
                return msg["ctx_result"]
            if "ctx_error" in msg:
                e = msg["ctx_error"]
                cls = self._errors.get(e["type"])
                if cls is None:
                    raise RuntimeError(f"{e['type']}: {e['message']}")
                exc = cls(e["message"])
                if e.get("code") is not None:
                    exc.code = e["code"]
                raise exc

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self.PROPERTIES.get(self._prefix, ()):
            return self._call(name)
        return lambda *a, **k: self._call(name, *a, **k)


class WorkerContext:
    """Looks like canvas.plugin_api.PluginContext to plugin code."""

    def __init__(self, init, errors):
        self.plugin_id = init["plugin_id"]
        self.manifest = init["manifest"]
        self.data_dir = init["data_dir"]
        self.settings = dict(init["settings"])
        self._game = init.get("game") or {}
        self.server = _Remote("server", errors)
        self.host = _Remote("host", errors)
        self.storage = _Remote("storage", errors)
        self._ctx = _Remote("ctx", errors)

    @property
    def game(self):
        return dict(self._game)

    def log(self, message):
        self._ctx._call("log", str(message))

    def warn(self, message):
        self._ctx._call("warn", str(message))


def _load(init):
    import importlib.util
    from canvas.plugin_api import CanvasPlugin
    folder = init["folder"]
    entry = os.path.join(folder, init["manifest"].get("entry", "plugin.py"))
    spec = importlib.util.spec_from_file_location("canvas_plugin_" + init["plugin_id"], entry,
                                                  submodule_search_locations=[folder])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    cls = getattr(module, init["manifest"].get("class", "Plugin"), None)
    if not (isinstance(cls, type) and issubclass(cls, CanvasPlugin)):
        raise TypeError(f"{os.path.basename(entry)} must define a class based on CanvasPlugin")
    return cls


def main():
    global PROTO_IN, PROTO_OUT
    # Keep the protocol on private descriptors; point fd 0/1 elsewhere so print() cannot corrupt it.
    PROTO_IN = io.TextIOWrapper(io.FileIO(os.dup(0), "r"), encoding="utf-8")
    PROTO_OUT = io.TextIOWrapper(io.FileIO(os.dup(1), "w"), encoding="utf-8", write_through=True)
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    os.dup2(2, 1)
    sys.stdin = open(os.devnull)
    sys.stdout = sys.stderr

    init = _recv()
    try:
        from canvas.connectors.base import ConnectorError, MissingCapability
        from canvas.host.runtime import HostAccessError
        from canvas.plugin_api import ActionError
        from . import policy
        errors = {"ActionError": ActionError, "HostAccessError": HostAccessError, "ConnectorError": ConnectorError,
                  "MissingCapability": MissingCapability, "PermissionError": PermissionError,
                  "KeyError": KeyError, "ValueError": ValueError, "TypeError": TypeError}
        limits = init["limits"]
        unset = policy.apply_os_limits(limits)
        os.chdir(init["data_dir"])
        pol = policy.Policy(init["folder"], init["data_dir"], init["canvas_dir"], init["manifest"].get("network") or ())
        pol.install()
        cls = _load(init)
        ctx = WorkerContext(init, errors)
        plugin = cls(ctx)
    except BaseException as exc:  # noqa: BLE001
        _send({"error": _exc_info(exc, crash=True)})
        return
    _send({"done": {"pid": os.getpid(), "limits_not_applied": unset}})

    while True:
        msg = _recv()
        op = msg.get("op")
        if op == "exit":
            return
        if op == "settings":
            ctx.settings.clear()
            ctx.settings.update(msg["settings"])
            _send({"done": None})
            continue
        if op != "call":
            _send({"error": {"type": "ProtocolError", "message": f"unknown op {op}", "code": None}})
            continue
        try:
            result = getattr(plugin, msg["method"])(*msg.get("args", []))
            _send({"done": result})
        except (ActionError, ConnectorError) as exc:
            _send({"error": _exc_info(exc)})
        except MemoryError as exc:
            _send({"error": dict(_exc_info(exc, crash=True), type="MemoryError")})
        except Exception as exc:  # noqa: BLE001
            _send({"error": _exc_info(exc, crash=True)})


if __name__ == "__main__":
    main()
