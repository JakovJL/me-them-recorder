"""Rotating file + console logging (plan item 20).

All application logs go to logs/app.log with rotation so a long-running
session can't fill the disk. A lightweight console handler is attached for
development; the GUI may add its own handler to mirror logs into a status
panel.
"""
from __future__ import annotations

import logging
import os
import sys
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from threading import Lock

from config import LOGS_DIR

_CONFIGURED = False

# Same line format as the file handler so the in-app session log viewer shows
# exactly what logs/app.log holds.
_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"

# Entries kept in memory for the session log viewer. About 1 MB at ~200 bytes
# a line; the oldest fall off first and ``trimmed`` counts every dropped one,
# so the viewer can admit the trim instead of silently hiding history.
SESSION_LOG_CAPACITY = 5000

_SESSION_BUFFER: "SessionLogBuffer | None" = None


class SessionLogBuffer(logging.Handler):
    """In-memory mirror of this session's log records for the in-app viewer.

    Entries are pre-formatted with the file handler's format (so what the
    user copies is what ``logs/app.log`` would hold), carry a monotonic
    ``seq`` that stays valid across trims, and live in a bounded deque with
    an honest ``trimmed`` counter. Thread-safe: logging serialises ``emit``
    calls, and ``emit`` and ``snapshot`` share one lock.
    """

    def __init__(self, capacity: int = SESSION_LOG_CAPACITY) -> None:
        super().__init__()
        self.setFormatter(logging.Formatter(fmt=_LOG_FORMAT, datefmt=_LOG_DATEFMT))
        self._lock = Lock()
        self._entries: deque[dict] = deque()
        self._capacity = capacity
        self._seq = 0
        self._trimmed = 0
        self.session_started_at = datetime.now().strftime(_LOG_DATEFMT)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
        except Exception:  # noqa: BLE001
            self.handleError(record)
            return
        entry = {
            "seq": 0,
            "t": getattr(record, "asctime", ""),
            "level": record.levelname,
            "logger": record.name,
            "text": text,
        }
        with self._lock:
            self._seq += 1
            entry["seq"] = self._seq
            if len(self._entries) >= self._capacity:
                self._entries.popleft()
                self._trimmed += 1
            self._entries.append(entry)

    def snapshot(self, since: int = 0) -> dict:
        """Every entry after ``seq=since`` plus the buffer's honest state."""
        with self._lock:
            entries = [entry for entry in self._entries if entry["seq"] > since]
            return {
                "entries": entries,
                "next": self._seq,
                "total": len(self._entries),
                "trimmed": self._trimmed,
                "session_started_at": self.session_started_at,
            }


def install_session_buffer(level: int = logging.INFO) -> SessionLogBuffer:
    """Create (once) and attach the session buffer to the root logger."""
    global _SESSION_BUFFER
    if _SESSION_BUFFER is None:
        _SESSION_BUFFER = SessionLogBuffer()
        _SESSION_BUFFER.setLevel(level)
        logging.getLogger().addHandler(_SESSION_BUFFER)
    return _SESSION_BUFFER


def session_buffer() -> "SessionLogBuffer | None":
    return _SESSION_BUFFER


def reset_session_buffer() -> None:
    """Detach and drop the buffer (tests only)."""
    global _SESSION_BUFFER
    if _SESSION_BUFFER is not None:
        logging.getLogger().removeHandler(_SESSION_BUFFER)
        _SESSION_BUFFER = None


def _fill_missing_streams() -> bool:
    """Give a start without a console streams that take any text.

    A shortcut (``pythonw``) and the installed build start with both streams
    ``None``. pywebview would fill them with ``nul`` in the system code page,
    and a print of text outside that page (``logging`` printing the error being
    handled, say) then throws into the caller (BUG-124). Returns whether there
    is a console.
    """
    console = sys.stderr is not None
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(
                os.devnull, "w", encoding="utf-8", errors="backslashreplace",
            ))
    return console


def setup(level: int = logging.INFO) -> logging.Logger:
    """Configure the root logger once and return it.

    Safe to call repeatedly: subsequent calls are no-ops (idempotent), so
    modules can call setup() at import time without duplicating handlers.
    """
    global _CONFIGURED
    root = logging.getLogger()

    if _CONFIGURED:
        return root

    console = _fill_missing_streams()

    fmt = logging.Formatter(
        fmt="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Rotating file: 5 MB per file, 3 backups kept -> 20 MB worst case.
    file_handler = RotatingFileHandler(
        LOGS_DIR / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    file_handler.setLevel(level)

    root.setLevel(level)
    root.addHandler(file_handler)
    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(fmt)
        console_handler.setLevel(logging.WARNING)  # quiet unless warned
        root.addHandler(console_handler)
    # In-memory session mirror for the in-app log viewer. Everything logs
    # through the root logger and ``app.py`` calls ``setup()`` first, so the
    # buffer captures the session from start whether the window is open or
    # not; the rotating file keeps being the full history.
    install_session_buffer(level)

    _CONFIGURED = True
    return root
