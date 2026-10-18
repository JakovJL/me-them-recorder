"""Logs domain of the WebApi bridge: the in-app session log viewer.

The buffer itself lives in ``logger.py`` (attached in ``setup()`` before any
other module logs), so this mixin only shapes the snapshot: it pages by a
monotonic cursor, composes the diagnostic header, copies to the clipboard
through the shared Win32 helper, and saves through a native dialog.
"""
from __future__ import annotations

import logging
import platform
from datetime import datetime
from pathlib import Path

import webview

import logger as logger_module
import runtime_manager
from config import APP_VERSION

from gui.webapi._common import msg, set_clipboard_text

log = logging.getLogger(__name__)

_SAVE_DIALOG_FILTER = ("Text files (*.txt)", "All files (*.*)")


class LogsMixin:
    """Session log: incremental snapshot, clipboard copy, save to file."""

    def _session_log_model(self) -> str:
        settings = self.settings
        engine = getattr(settings, "engine", "local")
        if engine == "groq":
            return getattr(settings, "groq_model", "")
        if engine == "nemotron":
            return getattr(settings, "live_streaming_model", "")
        if engine == "native":
            return getattr(settings, "native_model", "")
        return getattr(settings, "whisper_model", "")

    def _session_log_header(self) -> str:
        buffer = logger_module.session_buffer()
        started = buffer.session_started_at if buffer is not None else "-"
        try:
            device = runtime_manager.active_runtime_device() or "-"
        except Exception:  # noqa: BLE001
            device = "-"
        settings = self.settings
        context = (
            f"Mode: {getattr(settings, 'mode', '-')}"
            f" · Engine: {getattr(settings, 'engine', '-')}"
            f" · Model: {self._session_log_model() or '-'}"
            f" · Device: {device}"
            f" · UI language: {getattr(settings, 'ui_language', '-')}"
        )
        return "\n".join(
            [
                f"Me/Them Recorder {APP_VERSION}",
                f"Session log — {started} — {platform.platform()}",
                context,
            ]
        )

    def _session_log_text(self) -> str:
        """Header + every buffered line (+ an honest trim note)."""
        buffer = logger_module.session_buffer()
        if buffer is None:
            entries: list[dict] = []
            trimmed = 0
        else:
            snapshot = buffer.snapshot(0)
            entries = snapshot["entries"]
            trimmed = snapshot["trimmed"]
        lines = [self._session_log_header(), ""]
        if trimmed:
            lines.append(
                f"[{trimmed} earlier entries were trimmed from the session buffer]"
            )
            lines.append("")
        lines.extend(entry["text"] for entry in entries)
        lines.append("")
        return "\n".join(lines)

    def get_session_log(self, since: int = 0) -> dict:
        """Everything after ``seq=since``; the cursor survives trims."""
        try:
            cursor = max(0, int(since))
        except (TypeError, ValueError):
            cursor = 0
        buffer = logger_module.session_buffer()
        if buffer is None:
            return {
                "ok": True,
                "entries": [],
                "next": 0,
                "total": 0,
                "trimmed": 0,
                "session_started_at": "",
            }
        return {"ok": True, **buffer.snapshot(cursor)}

    def copy_session_log(self) -> dict:
        try:
            set_clipboard_text(self._session_log_text())
        except Exception as exc:  # noqa: BLE001
            log.warning("copy session log failed: %s", exc)
            return {"ok": False, "error": msg("error.copyFailed", message=str(exc))}
        return {"ok": True}

    def save_session_log(self) -> dict:
        default_name = (
            f"methem-recorder-logs-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
        )
        try:
            selected = webview.windows[0].create_file_dialog(
                webview.SAVE_DIALOG, "", False, default_name, _SAVE_DIALOG_FILTER
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("session log save picker failed: %s", exc)
            return {"ok": False, "error": msg("logs.saveFailed", message=str(exc))}
        if isinstance(selected, (list, tuple)):
            selected = selected[0] if selected else None
        if not selected:
            return {"ok": True, "cancelled": True}
        path = Path(str(selected))
        try:
            path.write_text(self._session_log_text(), encoding="utf-8")
        except OSError as exc:
            log.warning("session log write failed: %s", exc)
            return {"ok": False, "error": msg("logs.saveFailed", message=str(exc))}
        return {"ok": True, "cancelled": False, "path": str(path)}
