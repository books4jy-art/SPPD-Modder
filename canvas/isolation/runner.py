"""Host side of plugin process isolation.

IsolatedPlugin stands in for a CanvasPlugin instance inside the PluginManager: it has the same
methods (on_enable, panel, actions, run_action, ...), but each one runs in the plugin's own
worker process (worker.py). The plugin's ctx calls come back here and run against the host's
real PluginContext, so every permission check (declared server operations, host permissions,
user grants) is exactly the same as for an in-process plugin, and the worker never holds a
server token, the host's config or another plugin's data.

Failure handling:
  * a call that exceeds its time limit kills the worker;
  * a worker that dies (crash, kill, out of memory, CPU limit) is restarted on the next call;
  * three crashes within five minutes stop the plugin (PluginCrashed with final=True), and the
    manager puts it in the "error" state.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..connectors.base import ConnectorError, MissingCapability
from ..plugin_api import ActionError
from . import policy

ROOT = Path(__file__).resolve().parent.parent.parent
CRASH_WINDOW, CRASH_BUDGET = 300.0, 3

# What a worker may reach through ctx. Anything else is refused.
ALLOWED = {
    "server": {"call", "has", "connected", "access", "limit", "resource_limit", "player_id"},
    "host": {"can", "info", "capabilities", "state", "set_state", "run", "events", "launch", "close",
             "disconnect", "attach", "restart"},
    "storage": {"get", "set", "delete", "all"},
    "ctx": {"log", "warn"},
}


class PluginCrashed(Exception):
    """The plugin's worker died or was stopped. final: it will not be restarted again."""

    def __init__(self, message, final=False):
        super().__init__(message)
        self.final = final


class PluginFault(Exception):
    """The plugin raised an ordinary exception inside its worker (the worker is still fine)."""


def available() -> tuple:
    """(True, "") if this platform can run plugin workers, else (False, why)."""
    if hasattr(sys, "getandroidapilevel"):
        return False, "Android (Chaquopy) cannot start a second Python process"
    if not sys.executable or not os.path.exists(sys.executable):
        return False, "no Python executable to start a worker with"
    return True, ""


def _rebuild(err: dict):
    """The plugin's exception, as the class the manager (and plugin code) expects."""
    from ..host.runtime import HostAccessError
    kind, msg, code = err.get("type"), err.get("message", ""), err.get("code")
    if kind == "HostAccessError":
        return HostAccessError(msg, code=code or "refused")
    if kind == "ActionError":
        return ActionError(msg)
    if kind == "MissingCapability":
        return MissingCapability(msg)
    if kind == "ConnectorError":
        return ConnectorError(msg, code=code or "connection_error")
    return PluginFault(f"{kind}: {msg}")


class IsolatedPlugin:
    def __init__(self, ctx, folder: Path, limits: dict, errors):
        self.ctx = ctx                      # the host-side PluginContext (permission checks live here)
        self.folder = Path(folder)
        self.limits = policy.effective_limits(limits)
        self.errors = errors
        self.proc = None
        self.pid = None
        self.crashes = []
        self.restarts = 0
        self.dead_for_good = False
        self.limits_not_applied = []
        self._lines = None
        self._lock = threading.RLock()

    # --- process -----------------------------------------------------------------------------

    def _spawn(self):
        data_dir = Path(self.ctx.data_dir)
        log = data_dir / "worker.log"
        if log.exists() and log.stat().st_size > 1024 * 1024:
            log.unlink()
        env = {"PYTHONIOENCODING": "utf-8"}  # nothing inherited: no tokens, no host settings
        if os.name == "nt" and "SYSTEMROOT" in os.environ:
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        code = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from canvas.isolation.worker import main; main()"
        with open(log, "ab") as err:
            self.proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", code], cwd=data_dir, env=env,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
        self._lines = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self._lines), daemon=True,
                         name=f"plugin-{self.ctx.plugin_id}").start()
        reply = self._exchange({"op": "init", "plugin_id": self.ctx.plugin_id, "manifest": self.ctx.manifest,
                                "folder": str(self.folder), "data_dir": str(data_dir), "canvas_dir": str(ROOT / "canvas"),
                                "settings": dict(self.ctx.settings), "limits": self.limits, "game": self.ctx.game})
        self.pid = reply["pid"]
        self.limits_not_applied = reply.get("limits_not_applied") or []

    def _read(self, proc, lines):
        limit = int(self.limits["max_reply_kb"]) * 1024
        try:
            while True:
                line = proc.stdout.readline(limit + 1)
                if not line:
                    break
                if len(line) > limit and not line.endswith(b"\n"):
                    lines.put(("too_large", None))
                    return
                lines.put(("line", line))
        except (OSError, ValueError):
            pass
        lines.put(("eof", None))

    def _kill(self):
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except (OSError, ValueError):
                pass

    def _crashed(self, why):
        self._kill()
        now = time.monotonic()
        self.crashes = [t for t in self.crashes if now - t < CRASH_WINDOW] + [now]
        final = len(self.crashes) >= CRASH_BUDGET
        self.dead_for_good = final
        self.errors.record(self.ctx.plugin_id, f"plugin process stopped: {why}"
                           + ("; too many crashes, the plugin is switched off" if final else "; it restarts on next use"),
                           level="error")
        return PluginCrashed(why, final=final)

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    # --- one exchange --------------------------------------------------------------------------

    def _send(self, obj):
        try:
            self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            raise self._crashed("the plugin process is gone")

    def _exchange(self, msg):
        self._send(msg)
        deadline = time.monotonic() + float(self.limits["call_seconds"])
        ctx_calls = 0
        while True:
            try:
                kind, line = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise self._crashed(f"no answer within {self.limits['call_seconds']} s (stopped)")
            if kind == "too_large":
                raise self._crashed(f"sent a message over {self.limits['max_reply_kb']} KB (stopped)")
            if kind == "eof":
                code = self.proc.wait(timeout=5) if self.proc else None
                raise self._crashed(f"the plugin process exited (code {code})")
            try:
                reply = json.loads(line)
            except ValueError:
                raise self._crashed("the plugin process sent something unreadable")
            if "ctx" in reply:
                ctx_calls += 1
                if ctx_calls > self.limits["ctx_calls_per_call"]:
                    raise self._crashed(f"more than {self.limits['ctx_calls_per_call']} host calls in one call (stopped)")
                self._send(self._serve_ctx(reply))
                continue
            if "done" in reply:
                return reply["done"]
            if "error" in reply:
                err = reply["error"] or {}
                if err.get("trace"):
                    self.errors.record(self.ctx.plugin_id, f"in the plugin process: {err.get('type')}: {err.get('message')}\n"
                                       f"{err['trace']}", level="error")
                raise _rebuild(err)
            raise self._crashed("the plugin process sent an unknown message")

    def _serve_ctx(self, req):
        from ..host.runtime import HostAccessError
        path = str(req.get("ctx", ""))
        scope, _, name = path.partition(".")
        if name not in ALLOWED.get(scope, ()):
            return {"ctx_error": {"type": "PermissionError", "message": f"ctx.{path} is not available to plugins", "code": None}}
        target = self.ctx if scope == "ctx" else getattr(self.ctx, scope)
        try:
            value = getattr(target, name)
            args, kwargs = req.get("args") or [], req.get("kwargs") or {}
            result = value(*args, **kwargs) if callable(value) else value
            json.dumps(result)
            return {"ctx_result": result}
        except HostAccessError as exc:
            return {"ctx_error": {"type": "HostAccessError", "message": str(exc), "code": exc.code}}
        except (ActionError, ConnectorError, TypeError, ValueError, KeyError) as exc:
            return {"ctx_error": {"type": type(exc).__name__, "message": str(exc), "code": getattr(exc, "code", None)}}
        except Exception as exc:  # noqa: BLE001 - a host-side failure must not kill the worker
            return {"ctx_error": {"type": "ActionError", "message": f"host error: {exc}", "code": None}}

    # --- lifecycle and the CanvasPlugin surface ------------------------------------------------------

    def start(self):
        with self._lock:
            self._spawn()

    def _invoke(self, method, *args, restart=True):
        with self._lock:
            if self.dead_for_good:
                raise PluginCrashed("the plugin crashed too often and was switched off", final=True)
            if not self.alive:
                if not restart:
                    return None
                self.restarts += 1
                self.errors.record(self.ctx.plugin_id, "restarting the plugin process", level="warning")
                self._spawn()
                self._exchange({"op": "call", "method": "on_enable", "args": []})
            return self._exchange({"op": "call", "method": method, "args": list(args)})

    def on_enable(self):
        return self._invoke("on_enable")

    def on_disable(self):
        return self._invoke("on_disable", restart=False)

    def on_settings_changed(self, old, new):
        with self._lock:
            if self.alive:
                self._exchange({"op": "settings", "settings": dict(new)})
            return self._invoke("on_settings_changed", old, new)

    def on_connection_changed(self):
        return self._invoke("on_connection_changed")

    def actions(self):
        return self._invoke("actions")

    def run_action(self, action_id, params):
        return self._invoke("run_action", action_id, params)

    def panel(self):
        return self._invoke("panel")

    def shutdown(self):
        with self._lock:
            if self.alive:
                try:
                    self._send({"op": "exit"})
                    self.proc.wait(timeout=2)
                except (PluginCrashed, subprocess.TimeoutExpired):
                    pass
            self._kill()

    def status(self) -> dict:
        return {"mode": "process", "pid": self.pid if self.alive else None, "alive": self.alive,
                "restarts": self.restarts, "recent_crashes": len(self.crashes), "limits": self.limits,
                "limits_not_applied": self.limits_not_applied}
