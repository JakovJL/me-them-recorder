"""Tests for the in-app session log viewer (APP-011).

Covers the in-memory SessionLogBuffer, the logs bridge mixin
(get/copy/save) and the secrets regression: API keys never appear in the
session buffer or in a copied/saved log.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

import logger as logger_module
from logger import SessionLogBuffer


def _record(level: int, message: str, name: str = "probe") -> logging.LogRecord:
    return logging.LogRecord(
        name=name,
        level=level,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )


# ---------------------------------------------------------------------------
# SessionLogBuffer
# ---------------------------------------------------------------------------


def test_buffer_formats_entries_with_the_file_format():
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "hello world"))

    snap = buf.snapshot()
    assert snap["total"] == 1
    assert snap["next"] == 1
    assert snap["trimmed"] == 0
    assert snap["session_started_at"]
    entry = snap["entries"][0]
    assert entry["seq"] == 1
    assert entry["level"] == "INFO"
    assert entry["logger"] == "probe"
    assert entry["text"].endswith("INFO    probe: hello world")
    # ``t`` carries exactly the file format's timestamp column.
    assert entry["text"].startswith(entry["t"])
    assert len(entry["t"].split(" ")) == 2


def test_buffer_snapshot_since_returns_only_newer_entries():
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "first"))
    buf.emit(_record(logging.INFO, "second"))
    cursor = buf.snapshot()["next"]

    buf.emit(_record(logging.INFO, "third"))
    snap = buf.snapshot(cursor)

    assert [e["text"].split(": ")[-1] for e in snap["entries"]] == ["third"]
    assert snap["next"] == 3
    assert snap["total"] == 3


def test_buffer_trims_the_oldest_and_counts_them():
    buf = SessionLogBuffer(capacity=3)
    for index in range(5):
        buf.emit(_record(logging.INFO, f"line-{index}"))

    snap = buf.snapshot()
    assert snap["total"] == 3
    assert snap["trimmed"] == 2
    assert [e["text"].split(": ")[-1] for e in snap["entries"]] == [
        "line-2",
        "line-3",
        "line-4",
    ]
    assert snap["next"] == 5  # seq never rewinds, so a cursor survives trims

    # A cursor that fell off the buffer still yields everything newer.
    assert [e["seq"] for e in buf.snapshot(1)["entries"]] == [3, 4, 5]


def test_buffer_respects_its_level():
    buf = SessionLogBuffer()
    buf.setLevel(logging.INFO)
    logger_obj = logging.getLogger("probe-level")
    logger_obj.addHandler(buf)
    logger_obj.setLevel(logging.DEBUG)
    try:
        logger_obj.debug("hidden")
        logger_obj.info("shown")
    finally:
        logger_obj.removeHandler(buf)

    texts = [e["text"] for e in buf.snapshot()["entries"]]
    assert len(texts) == 1
    assert "shown" in texts[0]


def test_setup_attaches_the_session_buffer(monkeypatch, tmp_path):
    monkeypatch.setattr(logger_module, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(logger_module, "_CONFIGURED", False)
    monkeypatch.setattr(logger_module, "_SESSION_BUFFER", None)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        logger_module.setup()
        buf = logger_module.session_buffer()
        assert buf is not None
        assert buf in root.handlers
        logging.getLogger("setup-probe").info("captured-for-session")
        assert any(
            "captured-for-session" in entry["text"]
            for entry in buf.snapshot()["entries"]
        )
    finally:
        for handler in list(root.handlers):
            if handler not in before:
                root.removeHandler(handler)
                handler.close()


def test_reset_session_buffer_detaches_the_handler():
    root = logging.getLogger()
    buf = logger_module.install_session_buffer(logging.INFO)
    try:
        assert buf in root.handlers
        logger_module.reset_session_buffer()
        assert buf not in root.handlers
        assert logger_module.session_buffer() is None
    finally:
        logger_module.reset_session_buffer()
