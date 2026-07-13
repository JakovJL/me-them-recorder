"""Rotating file + console logging (plan item 20).

All application logs go to logs/app.log with rotation so a long-running
session can't fill the disk. A lightweight console handler is attached for
development; the GUI may add its own handler to mirror logs into a status
panel.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from config import LOGS_DIR

_CONFIGURED = False


def setup(level: int = logging.INFO) -> logging.Logger:
    """Configure the root logger once and return it.

    Safe to call repeatedly: subsequent calls are no-ops (idempotent), so
    modules can call setup() at import time without duplicating handlers.
    """
    global _CONFIGURED
    root = logging.getLogger()

    if _CONFIGURED:
        return root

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

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    console_handler.setLevel(logging.WARNING)  # console stays quiet unless warned

    root.setLevel(level)
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    _CONFIGURED = True
    return root
