"""Error reporting: keeps recent problems in memory for the UI and writes them all to a log file."""

import datetime
import logging
import threading
import traceback
from collections import deque
from pathlib import Path


class ErrorLog:
    """Collects errors and warnings from the framework and from plugins.

    Every entry is written to data/logs/canvas.log. The most recent entries are also kept in
    memory so the web interface can show them.
    """

    def __init__(self, log_dir: Path, keep: int = 200):
        log_dir.mkdir(parents=True, exist_ok=True)
        self._entries = deque(maxlen=keep)
        self._lock = threading.Lock()
        self._next_id = 1
        self.logger = logging.getLogger("canvas")
        if not self.logger.handlers:
            self.logger.setLevel(logging.INFO)
            handler = logging.FileHandler(log_dir / "canvas.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            self.logger.addHandler(handler)
            console = logging.StreamHandler()
            console.setFormatter(logging.Formatter("[canvas] %(levelname)s %(message)s"))
            self.logger.addHandler(console)

    def record(self, source: str, message: str, level: str = "error", exc: BaseException = None) -> dict:
        details = ""
        if exc is not None:
            details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        with self._lock:
            entry = {
                "id": self._next_id,
                "time": datetime.datetime.now().isoformat(timespec="seconds"),
                "level": level,
                "source": source,
                "message": message,
                "details": details,
            }
            self._next_id += 1
            self._entries.append(entry)
        log_level = {"error": logging.ERROR, "warning": logging.WARNING}.get(level, logging.INFO)
        self.logger.log(log_level, "[%s] %s%s", source, message, ("\n" + details) if details else "")
        return entry

    def info(self, source: str, message: str):
        self.logger.info("[%s] %s", source, message)

    def entries(self) -> list:
        with self._lock:
            return list(self._entries)

    def clear(self):
        with self._lock:
            self._entries.clear()
