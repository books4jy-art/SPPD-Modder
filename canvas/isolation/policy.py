"""What a plugin worker may do, enforced inside the worker before any plugin code runs.

Two layers:
  * operating-system limits (resource.setrlimit): memory, CPU time, file size, open files, no
    core dumps. These are real limits enforced by the kernel. They are not available on Windows.
  * a Python audit hook (PEP 578): file access confined to the plugin's folder (read) and its data
    folder (read/write) plus the Python and Canvas code needed to run; no direct network unless
    the manifest lists the address; no new processes, signals or native code (ctypes).
    Audit hooks are defense in depth, NOT a security boundary: CPython documents that code in
    the same interpreter can get around them. They stop accidents and casual misuse. A hostile
    plugin needs an OS sandbox (see docs/GAME_HOST.md).
"""

import os
import sys
import sysconfig

DEFAULT_LIMITS = {"memory_mb": 512, "cpu_seconds": 120, "call_seconds": 10, "file_mb": 16, "open_files": 64,
                  "ctx_calls_per_call": 1000, "max_reply_kb": 1024}
# A manifest may ask for less, never for more, than these.
MAX_LIMITS = {"memory_mb": 1024, "cpu_seconds": 600, "call_seconds": 60, "file_mb": 64, "open_files": 256,
              "ctx_calls_per_call": 5000, "max_reply_kb": 4096}

BLOCKED_MODULES = {"ctypes", "_ctypes", "cffi", "_posixsubprocess", "multiprocessing", "_multiprocessing",
                   "pty", "resource"}
BLOCKED_EVENTS = {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
                  "os.forkpty", "os.kill", "os.killpg", "signal.pthread_kill", "ctypes.dlopen", "ctypes.dlsym",
                  "ctypes.cdata", "ctypes.call_function", "os.startfile", "webbrowser.open", "sys.remote_exec"}
PATH_WRITE_EVENTS = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime",
                     "os.link", "os.symlink", "os.truncate", "os.chflags", "os.lchflags", "shutil.rmtree",
                     "shutil.move", "shutil.copyfile", "shutil.copytree", "shutil.chown"}
PATH_READ_EVENTS = {"os.listdir", "os.scandir", "glob.glob", "os.walk"}
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def effective_limits(requested: dict) -> dict:
    out = dict(DEFAULT_LIMITS)
    for k, v in (requested or {}).items():
        if k in out and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            out[k] = min(v, MAX_LIMITS[k])
    return out


def apply_os_limits(limits: dict) -> list:
    """Kernel limits for this process. Returns the ones that could not be set."""
    try:
        import resource
    except ImportError:
        return ["all (no resource module on this platform)"]
    failed = []
    mb = 1024 * 1024
    for name, value in (("RLIMIT_AS", limits["memory_mb"] * mb), ("RLIMIT_CPU", int(limits["cpu_seconds"])),
                        ("RLIMIT_FSIZE", limits["file_mb"] * mb), ("RLIMIT_NOFILE", int(limits["open_files"])),
                        ("RLIMIT_CORE", 0)):
        rl = getattr(resource, name, None)
        if rl is None:
            failed.append(name)
            continue
        try:
            soft, hard = resource.getrlimit(rl)
            new = value if hard == resource.RLIM_INFINITY else min(value, hard)
            # Soft = hard, so the plugin cannot raise them again (unless it runs as root, which can).
            # CPU: SIGXCPU at the soft limit, a hard kill a few seconds later.
            top = new + 5 if name == "RLIMIT_CPU" else new
            if hard != resource.RLIM_INFINITY:
                top = min(top, hard)
            resource.setrlimit(rl, (min(new, top), top))
        except (ValueError, OSError):
            failed.append(name)
    # Forget the module: importing it again (to raise the limits) then goes through the audit hook.
    sys.modules.pop("resource", None)
    return failed


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def _under(path, roots):
    return any(path == r or path.startswith(r + os.sep) for r in roots)


class Policy:
    def __init__(self, plugin_dir, data_dir, canvas_dir, network=()):
        self.data = [_norm(data_dir)]
        code = {sysconfig.get_paths().get(k) for k in ("stdlib", "platstdlib", "purelib", "platlib")}
        code |= {os.path.join(sys.base_prefix, "lib"), os.path.dirname(os.__file__)}
        self.read = self.data + [_norm(plugin_dir), _norm(canvas_dir)] + [_norm(p) for p in code if p]
        self.network = {self._addr(a) for a in network or ()}
        self.violations = []

    @staticmethod
    def _addr(a):
        host, _, port = str(a).rpartition(":")
        return host, int(port) if port.isdigit() else -1

    def _deny(self, what):
        self.violations.append(what)
        del self.violations[:-20]
        raise PermissionError(f"plugin sandbox: {what} is not allowed")

    def _path(self, p):
        if isinstance(p, bytes):
            p = os.fsdecode(p)
        if not isinstance(p, (str, os.PathLike)):
            return None
        return _norm(os.fspath(p))

    def check_open(self, path, mode, flags):
        if isinstance(path, int):
            return  # an already open descriptor
        p = self._path(path)
        if p is None:
            return
        writing = any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & _WRITE_FLAGS)
        if writing and not _under(p, self.data):
            self._deny(f"writing {p} (only the plugin's data folder is writable)")
        if not writing and not _under(p, self.read):
            self._deny(f"reading {p}")

    def hook(self, event, args):
        if event == "open":
            self.check_open(args[0], args[1] if len(args) > 1 else "r", args[2] if len(args) > 2 else 0)
        elif event == "import":
            if args and str(args[0]).split(".")[0] in BLOCKED_MODULES:
                self._deny(f"importing {args[0]}")
        elif event in BLOCKED_EVENTS:
            self._deny(event)
        elif event in PATH_WRITE_EVENTS:
            for a in args[:2]:
                p = self._path(a)
                if p is not None and not _under(p, self.data):
                    self._deny(f"{event} on {p}")
        elif event in PATH_READ_EVENTS:
            p = self._path(args[0]) if args else None
            if p is not None and not _under(p, self.read):
                self._deny(f"{event} on {p}")
        elif event in ("socket.connect", "socket.sendto", "socket.bind"):
            addr = args[1] if len(args) > 1 else None
            key = (addr[0], addr[1]) if isinstance(addr, tuple) and len(addr) >= 2 else None
            if event == "socket.bind" or key is None or (key not in self.network and (key[0], -1) not in self.network):
                self._deny(f"network access ({event} {addr}); list it under \"network\" in plugin.json")

    def install(self):
        sys.addaudithook(self.hook)
