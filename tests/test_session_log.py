"""Tests for the in-app session log viewer (APP-011).

Covers the in-memory SessionLogBuffer, the logs bridge mixin
(get/copy/save) and the secrets regression: API keys never appear in the
session buffer or in a copied/saved log.
"""
from __future__ import annotations

import logging
import queue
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


# ---------------------------------------------------------------------------
# LogsMixin (get/copy/save through the bridge)
# ---------------------------------------------------------------------------


from gui.web_api import WebApi  # noqa: E402
from gui.webapi import logs as logs_module  # noqa: E402
from settings import Settings  # noqa: E402


class _FakeWindow:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create_file_dialog(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _logs_api(monkeypatch, buffer=None, dialog_result=None):
    api = WebApi.__new__(WebApi)
    api.settings = Settings(engine="nemotron", mode="call", ui_language="ru")
    if buffer is not None:
        monkeypatch.setattr(logger_module, "_SESSION_BUFFER", buffer)
    window = _FakeWindow(dialog_result)
    monkeypatch.setattr(
        logs_module,
        "webview",
        SimpleNamespace(windows=[window], SAVE_DIALOG=30),
    )
    api._test_window = window
    return api


def test_get_session_log_empty_without_a_buffer(monkeypatch):
    api = _logs_api(monkeypatch)
    monkeypatch.setattr(logger_module, "_SESSION_BUFFER", None)

    result = api.get_session_log(0)

    assert result["ok"] is True
    assert result["entries"] == []
    assert result["next"] == 0
    assert result["total"] == 0


def test_get_session_log_pages_by_cursor(monkeypatch):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "one"))
    api = _logs_api(monkeypatch, buffer=buf)

    first = api.get_session_log(0)
    assert [e["text"].split(": ")[-1] for e in first["entries"]] == ["one"]
    buf.emit(_record(logging.INFO, "two"))

    second = api.get_session_log(first["next"])
    assert [e["text"].split(": ")[-1] for e in second["entries"]] == ["two"]
    assert second["total"] == 2
    assert second["trimmed"] == 0


def test_get_session_log_tolerates_a_bad_cursor(monkeypatch):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "one"))
    api = _logs_api(monkeypatch, buffer=buf)

    result = api.get_session_log("not-a-number")

    assert result["ok"] is True
    assert len(result["entries"]) == 1


def test_session_log_header_names_version_and_context(monkeypatch):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "hello"))
    api = _logs_api(monkeypatch, buffer=buf)
    monkeypatch.setattr(
        logs_module.runtime_manager, "active_runtime_device", lambda: "vulkan"
    )

    text = api._session_log_text()

    from config import APP_VERSION

    assert f"Me/Them Recorder {APP_VERSION}" in text
    assert "Session log — " in text
    assert "Mode: call" in text
    assert "Engine: nemotron" in text
    assert "Model: " in text
    assert "Device: vulkan" in text
    assert "UI language: ru" in text
    assert "hello" in text


def test_session_log_text_notes_trimmed_entries(monkeypatch):
    buf = SessionLogBuffer(capacity=2)
    for index in range(4):
        buf.emit(_record(logging.INFO, f"line-{index}"))
    api = _logs_api(monkeypatch, buffer=buf)

    text = api._session_log_text()

    assert "2 earlier entries were trimmed" in text
    assert "line-1" not in text
    assert "line-3" in text


def test_copy_session_log_uses_the_clipboard(monkeypatch):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "copy-me"))
    api = _logs_api(monkeypatch, buffer=buf)
    captured = {}
    monkeypatch.setattr(
        logs_module, "set_clipboard_text", lambda text: captured.setdefault("text", text)
    )

    result = api.copy_session_log()

    assert result == {"ok": True}
    assert "copy-me" in captured["text"]
    assert "Session log" in captured["text"]


def test_copy_session_log_reports_a_busy_clipboard(monkeypatch):
    buf = SessionLogBuffer()
    api = _logs_api(monkeypatch, buffer=buf)

    def refuse(text):
        raise OSError("clipboard busy")

    monkeypatch.setattr(logs_module, "set_clipboard_text", refuse)

    result = api.copy_session_log()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.copyFailed"
    assert "clipboard busy" in result["error"]["params"]["message"]


def test_save_session_log_writes_the_file(monkeypatch, tmp_path):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "save-me"))
    target = tmp_path / "logs.txt"
    api = _logs_api(monkeypatch, buffer=buf, dialog_result=str(target))

    result = api.save_session_log()

    assert result["ok"] is True
    assert result["cancelled"] is False
    assert result["path"] == str(target)
    content = target.read_text(encoding="utf-8")
    assert "save-me" in content
    assert "Session log" in content
    # The dialog is offered with a default file name and a .txt filter.
    args, _kwargs = api._test_window.calls[0]
    assert "methem-recorder-logs-" in args[3]
    assert ".txt" in args[4][0]


def test_save_session_log_cancel_is_silent(monkeypatch):
    buf = SessionLogBuffer()
    api = _logs_api(monkeypatch, buffer=buf, dialog_result=None)

    result = api.save_session_log()

    assert result == {"ok": True, "cancelled": True}


def test_save_session_log_picker_failure_is_reported(monkeypatch):
    buf = SessionLogBuffer()
    api = _logs_api(
        monkeypatch, buffer=buf, dialog_result=OSError("no dialog here")
    )

    result = api.save_session_log()

    assert result["ok"] is False
    assert result["error"]["key"] == "logs.saveFailed"


def test_save_session_log_write_failure_is_reported(monkeypatch, tmp_path):
    buf = SessionLogBuffer()
    api = _logs_api(
        monkeypatch, buffer=buf, dialog_result=str(tmp_path / "missing" / "x.txt")
    )

    result = api.save_session_log()

    assert result["ok"] is False
    assert result["error"]["key"] == "logs.saveFailed"


def test_session_buffer_never_holds_api_keys(monkeypatch, tmp_path):
    """A sentinel token passed through the real credential-save path and the
    credential verify path must never show up in the buffer or in the text a
    user would copy/save out."""
    import credentials

    sentinel = "sk-sentinel-0000-SECRET-VALUE"
    monkeypatch.setattr(credentials, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("GROQ_API_KEY", "")
    for name in (
        "verify_groq",
        "verify_hf",
        "verify_openrouter",
        "verify_cerebras",
    ):
        monkeypatch.setattr(credentials, name, lambda *args, **kwargs: {"ok": True})

    buf = SessionLogBuffer()
    buf.setLevel(logging.INFO)
    root = logging.getLogger()
    root.addHandler(buf)
    api = _logs_api(monkeypatch, buffer=buf)
    api._events = queue.Queue()
    try:
        saved = api.save_credentials(sentinel, "", "", "")
        assert saved["ok"] is True
        api.verify_credentials(sentinel, "", "", "")
    finally:
        root.removeHandler(buf)

    collected = "\n".join(entry["text"] for entry in buf.snapshot()["entries"])
    assert sentinel not in collected
    assert sentinel not in api._session_log_text()
