"""A start without a console: a log line must not break the code around it.

The desktop shortcut (``pythonw``) and the installed build have no standard
streams. pywebview fills the gap on import with ``nul`` in the system code
page, and ``logging`` prints there whatever a broken handler raised, with the
error being handled at that moment. A Russian one did not fit the code page,
so ``log.warning`` itself threw and the AI request was never repeated
(BUG-124).
"""
from __future__ import annotations

import contextlib
import logging
import os
import sys

import logger as logger_module
from analysis import core


@contextlib.contextmanager
def _logging_from_scratch(monkeypatch, tmp_path):
    """Run ``logger.setup()`` anew and put the root logger back afterwards."""
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    monkeypatch.setattr(logger_module, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(logger_module, "_CONFIGURED", False)
    monkeypatch.setattr(logger_module, "_SESSION_BUFFER", None)
    try:
        logger_module.setup()
        yield tmp_path / "app.log"
    finally:
        for handler in list(root.handlers):
            if handler not in before:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(level)


@contextlib.contextmanager
def _started_without_a_console(monkeypatch, tmp_path):
    """``app.main()`` up to the GUI import. Entered in the test body: pytest
    puts its own streams back between a fixture and the test."""
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    with _logging_from_scratch(monkeypatch, tmp_path) as log_file:
        # webview/http.py on import, on a system with a Western code page.
        for name in ("stderr", "stdout"):
            if getattr(sys, name) is None:
                setattr(sys, name, open(os.devnull, "w", encoding="cp1252"))
        try:
            yield log_file
        finally:
            sys.stdout.close()
            sys.stderr.close()


def test_a_warning_while_a_russian_error_is_handled_only_logs(monkeypatch, tmp_path):
    with _started_without_a_console(monkeypatch, tmp_path) as log_file:
        try:
            raise core.AnalysisError("Модель вернула невалидный JSON")
        except core.AnalysisError as exc:
            logging.getLogger("analysis.core").warning("adapting request: %s", exc)
        assert not [h for h in logging.getLogger().handlers if type(h) is logging.StreamHandler]

    text = log_file.read_text(encoding="utf-8")
    assert "adapting request: Модель вернула невалидный JSON" in text


def test_an_invalid_reply_is_requested_again(monkeypatch, tmp_path):
    replies = [
        {"choices": [{"message": {"content": "не JSON"}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": '{"answer": "да"}'}, "finish_reason": "stop"}]},
    ]
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *_args: None)

    with _started_without_a_console(monkeypatch, tmp_path):
        result = core._request_validated(
            {"model": "m", "messages": [{"role": "user", "content": "?"}]},
            "key",
            core._json_from_response,
            request_json=lambda _payload, _key: replies.pop(0),
        )

    assert result[0] == {"answer": "да"}
    assert replies == [], "the second attempt was made"


def test_a_print_of_any_text_survives_without_a_console(monkeypatch, tmp_path):
    with _started_without_a_console(monkeypatch, tmp_path):
        # A lone surrogate (Windows allows it in a file name) is no UTF-8 either.
        for stream in (sys.stdout, sys.stderr):
            stream.write("Пользователь 会議 \udcff\n")
            stream.flush()


def test_a_console_still_gets_the_warnings(monkeypatch, tmp_path, capsys):
    with _logging_from_scratch(monkeypatch, tmp_path):
        logging.getLogger("console-probe").warning("shown in the console")
        assert "shown in the console" in capsys.readouterr().err
