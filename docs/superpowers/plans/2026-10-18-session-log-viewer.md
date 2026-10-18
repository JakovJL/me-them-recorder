# Просмотр логов сессии — план реализации (Session Log Viewer Implementation Plan)

> **Для агентов-исполнителей:** REQUIRED SUB-SKILL: superpowers:executing-plans,
> шаги отмечаются чекбоксами. Владелец выдал задачу 2026-10-18 и уехал;
> исполняет тот же агент в этой сессии — вопросы про approval не задавать,
> решения по открытым вопросам зафиксированы ниже.

**Goal:** Кнопка «Логи» в шапке рядом с версией открывает окно со всем логом
текущей сессии (живое обновление, пока окно открыто), с Copy в буфер и Save
в текстовый файл; лог собирается с запуска приложения независимо от того,
открыто ли окно; перезапуск — чистая сессия; полная история остаётся в
`logs/app.log`.

**Architecture:** `SessionLogBuffer(logging.Handler)` в `logger.py` копит
форматированные записи (deque 5000 + монотонный `seq` + счётчик `trimmed`),
подключается в `setup()` (INFO+, как файловый обработчик). Бридж — новый
`gui/webapi/logs.py` (`LogsMixin`: `get_session_log`/`copy_session_log`/
`save_session_log`), регистрируется в композиционном корне `gui/web_api.py`.
Фронтенд — стор `logsOpen`, три обёртки в `bridge.js`, компонент
`LogsDialog.svelte` (поллинг 600 мс по курсору `seq`, follow-скролл как в
`LivePanel`), кнопка `ScrollText` в `TopBar.svelte`; строки во всех 15
локалях одним блоком `logs-feature.js`.

**Tech Stack:** Python 3.12, pywebview (`SAVE_DIALOG` через
`create_file_dialog`, WinForms возвращает `str | None`), Svelte 5 (текущий
синтаксис компонентов), pytest + Node test runner/jsdom
(`svelte-components.mjs`), никаких новых зависимостей.

Covers: APP-011, SET-002, NFR-005, APP-008 (окно — существующий `Dialog`).

**Spec:** `docs/superpowers/specs/2026-10-17-session-log-viewer-design.md`
(принята к работе 2026-10-18 поручением владельца; строка `Covers:` в спеке
добавляется вместе с регистрацией ID).

**Registers:** APP-011 в `docs/requirements/PRODUCT_REQUIREMENTS.md`,
AC-APP-008 в `docs/requirements/ACCEPTANCE_CRITERIA.md`,
TC-APP-008 в `docs/testing/MANUAL_SCENARIOS.md`, строка traceability в
`docs/testing/TRACEABILITY.md` — в коммите фронтенда; после —
`python tools/req.py --check` (61/36/43 → 62/37/44 счётчики меняются на +1).

**Base version:** `config.APP_VERSION = 0.1.0-alpha.326` → `0.1.0-alpha.327`
(user-facing фича). `release-notes.md` — по процессу релиза, не трогаем.

**Решения по открытым вопросам (владелец отсутствует):**
- №8 (подчёркивание) — не в этом плане, отдельная ветка.
- Формат строки хедера диагностики: `Mode: … · Engine: … · Model: … ·
  Device: … · UI language: …` (метки английские — диагностика для триажа).
- `zIndex` окна — `130` (семейство `MessagesDialog`; одновременное открытие
  двух этих окон практически исключено, при коллизии побеждает позднее в DOM).

---

## Global Constraints

- Строки UI — во всех 15 локалях (`en ru de es fr pt zh ja ko tr it pl uk id vi`),
  никаких хардкодов в компонентах.
- Код английский; комментарии английские.
- Словарь локалей: ключи добавляются через feature-файл
  `logs-feature.js` + импорт/спред в каждый из 15 языковых файлов
  (существующий паттерн `messages-feature.js`); гвард
  «all locales have identical key sets» в `frontend/tests/i18n.test.mjs`.
- Общие контракты бриджа: `{"ok": True, ...}` / `{"ok": False, "error": msg(...)}`;
  строки локализует фронтенд, бэкенд отдаёт ключи.
- Клипборд-фейл: ключ `error.copyFailed` (существующий сценарий Win32,
  как `copy_transcript`).
- Тестовый прогон: `.venv\Scripts\python.exe -m pytest tests/`,
  `node --test --test-concurrency=1 frontend/tests/*.test.mjs`,
  `cd frontend && npm run build`.
- Доки обновляются в том же коммите, что и код (см. задачи).

---

## File Structure

| Файл | Роль |
|---|---|
| `logger.py` (modify) | `SessionLogBuffer`, `install_session_buffer`, `session_buffer`, `reset_session_buffer` |
| `gui/webapi/logs.py` (create) | `LogsMixin`: три публичных метода + хедер/текст |
| `gui/web_api.py` (modify) | импорт + базовый класс `LogsMixin` |
| `tests/test_session_log.py` (create) | pytest: буфер, миксин, секрет-регресс |
| `frontend/src/lib/i18n/locales/logs-feature.js` (create) | 12 ключей × 15 локалей |
| `frontend/src/lib/i18n/locales/{en,ru,de,es,fr,pt,zh,ja,ko,tr,it,pl,uk,id,vi}.js` (modify) | импорт + спред |
| `frontend/src/lib/store.js` (modify) | `logsOpen` |
| `frontend/src/lib/bridge.js` (modify) | `getSessionLog`, `copySessionLog`, `saveSessionLog` |
| `frontend/src/components/LogsDialog.svelte` (create) | окно, поллинг, follow, Copy/Save |
| `frontend/src/components/TopBar.svelte` (modify) | кнопка «Логи» |
| `frontend/src/App.svelte` (modify) | монтирование `<LogsDialog />` |
| `frontend/tests/logs.test.mjs` (create) | store/mount/source-scan тесты |
| `frontend/tests/i18n.test.mjs` (modify) | гвард «logs-feature keys exist in all 15 locales» |
| docs/registers/version (modify) | FRONTEND.md, BACKEND.md, docs/FRONTEND_STRUCTURE.md, README.md, AGENTS.md, PLANS.md, спека, 4 реестра, `config.py` |

---

### Task 1: Бэкенд — буфер сессии (`logger.py`) + pytest

**Files:**
- Modify: `logger.py`
- Test: `tests/test_session_log.py` (создание)

**Interfaces:**
- Produces: `SessionLogBuffer(capacity=5000)`; методы `emit(record)`,
  `snapshot(since=0) -> {"entries": [{seq,t,level,logger,text}], "next": int,
  "total": int, "trimmed": int, "session_started_at": str}`;
  атрибут `session_started_at`;
  модульные `install_session_buffer(level) -> SessionLogBuffer`,
  `session_buffer() -> SessionLogBuffer | None`,
  `reset_session_buffer() -> None`.

- [ ] **Step 1: Написать падающие тесты буфера**

`tests/test_session_log.py` (первая часть):

```python
"""Tests for the in-app session log viewer (APP-011).

Covers the in-memory SessionLogBuffer, the logs bridge mixin
(get/copy/save) and the secrets regression: API keys never appear in the
session buffer or in a saved log.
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


def test_buffer_formats_entries_with_the_file_format():
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "hello world"))

    snap = buf.snapshot()
    assert snap["total"] == 1
    assert snap["next"] == 1
    assert snap["trimmed"] == 0
    entry = snap["entries"][0]
    assert entry["seq"] == 1
    assert entry["level"] == "INFO"
    assert entry["logger"] == "probe"
    assert entry["text"].endswith("INFO    probe: hello world")
    assert "2026-" in entry["t"] or entry["t"][:2].isdigit()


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
        "line-2", "line-3", "line-4",
    ]
    assert snap["next"] == 5  # seq never rewinds, so a cursor survives trims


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
    assert buf in root.handlers
    logger_module.reset_session_buffer()
    assert buf not in root.handlers
    assert logger_module.session_buffer() is None
```

- [ ] **Step 2: Прогнать — падает**

Run: `.venv\Scripts\python.exe -m pytest tests/test_session_log.py -q`
Expected: FAIL — `ImportError: cannot import name 'SessionLogBuffer'`.

- [ ] **Step 3: Реализация `logger.py`**

Добавить после существующих импортов и вокруг `setup()` (полный новый вид
файла — существующие части не меняются, кроме указанных вставок):

```python
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from threading import Lock

from config import LOGS_DIR

_CONFIGURED = False

# Same line format as the file handler so the in-app viewer shows exactly
# what logs/app.log holds.
_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"

# Entries kept in memory for the session log viewer. ~1 MB at 200 bytes a
# line; the oldest fall off first and ``trimmed`` counts every dropped one
# so the viewer can admit the trim instead of hiding history.
SESSION_LOG_CAPACITY = 5000

_SESSION_BUFFER: "SessionLogBuffer | None" = None


class SessionLogBuffer(logging.Handler):
    """In-memory mirror of this session's log records for the in-app viewer.

    Entries are pre-formatted with the file handler's format, carry a
    monotonic ``seq`` (cursor-safe across trims) and the logger name, and
    live in a bounded deque with an honest ``trimmed`` counter.
    Thread-safe: logging serialises ``emit`` calls, and both ``emit`` and
    ``snapshot`` share one lock.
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
```

В `setup()` после `root.addHandler(console_handler)` добавить:

```python
    # In-memory session mirror for the in-app log viewer (processing sources
    # log through the root logger, so it captures the whole session).
    install_session_buffer(level)
```

- [ ] **Step 4: Прогнать — зелено**

Run: `.venv\Scripts\python.exe -m pytest tests/test_session_log.py -q`
Expected: PASS (6 passed).

- [ ] **Step 5: Коммит**

```bash
git add logger.py tests/test_session_log.py
git commit -m "feat: buffer the session log in memory for the in-app viewer"
```

---

### Task 2: Бридж — `LogsMixin` + регистрация + pytest

**Files:**
- Create: `gui/webapi/logs.py`
- Modify: `gui/web_api.py` (импорт после `gui.webapi.interview` + базовый класс)
- Test: `tests/test_session_log.py` (дописать)

**Interfaces:**
- Consumes: `logger.session_buffer()`, `logger.reset_session_buffer()`
  (Task 1); `gui.webapi._common.set_clipboard_text`, `msg`.
- Produces (публичный js_api): `get_session_log(since=0) -> dict`,
  `copy_session_log() -> dict`, `save_session_log() -> dict`.

- [ ] **Step 1: Дописать падающие тесты миксина**

Добавить в `tests/test_session_log.py`:

```python
import json
import threading
import queue

from gui.web_api import WebApi
from gui.webapi import logs as logs_module
from settings import Settings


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
    api._events = queue.Queue()
    if buffer is not None:
        monkeypatch.setattr(logger_module, "_SESSION_BUFFER", buffer)
    if dialog_result is not None or dialog_result is None:
        window = _FakeWindow(dialog_result)
        monkeypatch.setattr(logs_module, "webview", SimpleNamespace(windows=[window]))
        api._test_window = window
    return api


def test_get_session_log_empty_without_a_buffer(monkeypatch):
    api = _logs_api(monkeypatch)
    monkeypatch.setattr(logger_module, "_SESSION_BUFFER", None)

    result = api.get_session_log(0)

    assert result["ok"] is True
    assert result["entries"] == []
    assert result["next"] == 0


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


def test_session_log_header_names_version_and_context(monkeypatch):
    buf = SessionLogBuffer()
    buf.emit(_record(logging.INFO, "hello"))
    api = _logs_api(monkeypatch, buffer=buf)
    monkeypatch.setattr(
        logs_module.runtime_manager, "active_runtime_device", lambda: "vulkan"
    )

    text = api._session_log_text()

    assert "Me/Them Recorder" in text
    from config import APP_VERSION

    assert APP_VERSION in text
    assert "Session log" in text
    assert "Mode: call" in text
    assert "Engine: nemotron" in text
    assert "Device: vulkan" in text
    assert "UI language: ru" in text
    assert "hello" in text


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
    # The save dialog is offered with a default file name and a .txt filter.
    (args, kwargs) = api._test_window.calls[0]
    assert "methem-recorder-logs-" in args[3]
    assert ".txt" in args[4][0]


def test_save_session_log_cancel_is_silent(monkeypatch):
    buf = SessionLogBuffer()
    api = _logs_api(monkeypatch, buffer=buf, dialog_result=None)

    result = api.save_session_log()

    assert result == {"ok": True, "cancelled": True}


def test_save_session_log_write_failure_is_reported(monkeypatch, tmp_path):
    buf = SessionLogBuffer()
    api = _logs_api(
        monkeypatch, buffer=buf, dialog_result=str(tmp_path / "missing" / "x.txt")
    )

    result = api.save_session_log()

    assert result["ok"] is False
    assert result["error"]["key"] == "logs.saveFailed"


def test_session_buffer_never_holds_api_keys(monkeypatch, tmp_path):
    """A sentinel token passed through credentials save/verify stays out."""
    import credentials

    monkeypatch.setattr(credentials, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr(credentials, "_ensure_env_dir", lambda: None)
    buf = SessionLogBuffer()
    buf.setLevel(logging.INFO)
    probe_logger = logging.getLogger("credentials")
    probe_logger.addHandler(buf)
    try:
        sentinel = "sk-sentinel-0000-SECRET"
        credentials.save_token("GROQ_API_KEY", sentinel)
        credentials.load_tokens()
    finally:
        probe_logger.removeHandler(buf)
    collected = "\n".join(e["text"] for e in buf.snapshot()["entries"])
    assert sentinel not in collected
```

> Примечание исполнителю: точные имена в `credentials.py` (`ENV_PATH`,
> функции сохранения/загрузки) сверить по файлу перед запуском; если
> save-функция пишет в реальный `.env` без `ENV_PATH`-сноски —
> перенаправить monkeypatch'ем все используемые пути.

- [ ] **Step 2: Прогнать — падает**

Run: `.venv\Scripts\python.exe -m pytest tests/test_session_log.py -q`
Expected: FAIL — `ModuleNotFoundError: gui.webapi.logs`.

- [ ] **Step 3: Создать `gui/webapi/logs.py`**

```python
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
            lines.append(f"[{trimmed} earlier entries were trimmed from the session buffer]")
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
```

- [ ] **Step 4: Зарегистрировать миксин в `gui/web_api.py`**

Строку после `from gui.webapi.interview import InterviewMixin` (строка ~157):

```python
from gui.webapi.logs import LogsMixin  # noqa: E402,F401
```

И в списке базовых классов `class WebApi(` добавить `LogsMixin,` после
`InterviewMixin,`.

- [ ] **Step 5: Прогнать — зелено**

Run: `.venv\Scripts\python.exe -m pytest tests/test_session_log.py -q`
Expected: PASS.

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_import.py tests/test_interview.py -q`
Expected: PASS (композиция WebApi не сломана).

- [ ] **Step 6: Коммит**

```bash
git add gui/webapi/logs.py gui/web_api.py tests/test_session_log.py
git commit -m "feat: expose the session log through the bridge (get/copy/save)"
```

---

### Task 3: i18n — `logs-feature.js` + 15 языковых файлов + гвард

**Files:**
- Create: `frontend/src/lib/i18n/locales/logs-feature.js`
- Modify: 15 × `frontend/src/lib/i18n/locales/<lang>.js`
- Modify: `frontend/tests/i18n.test.mjs` (добавить гвард)

**Interfaces:**
- Produces: ключи `logs.open`, `logs.title`, `logs.empty`, `logs.copy`,
  `logs.copied`, `logs.copyFailed`, `logs.save`, `logs.saved`,
  `logs.saveFailed`, `logs.close`, `logs.trimmed`, `logs.count` во всех
  15 локалях.

- [ ] **Step 1: Создать `logs-feature.js`** (полный файл; `{{path}}`/`{{count}}`
  — единый синтаксис интерполяции)

```js
// Session-log-viewer strings grouped so all 15 locale dictionaries receive
// the same contract in one reviewable block.
const feature = {
  en: {
    'logs.open': 'Show session log',
    'logs.title': 'Session log',
    'logs.empty': 'No log entries yet.',
    'logs.copy': 'Copy',
    'logs.copied': 'Log copied',
    'logs.copyFailed': 'Could not copy the log',
    'logs.save': 'Save',
    'logs.saved': 'Log saved to {{path}}',
    'logs.saveFailed': 'Could not save the log',
    'logs.close': 'Close',
    'logs.trimmed': 'Earlier entries trimmed: {{count}}',
    'logs.count': 'Entries: {{count}}',
  },
  ru: {
    'logs.open': 'Показать лог сессии',
    'logs.title': 'Лог сессии',
    'logs.empty': 'Записей пока нет.',
    'logs.copy': 'Копировать',
    'logs.copied': 'Лог скопирован',
    'logs.copyFailed': 'Не удалось скопировать лог',
    'logs.save': 'Сохранить',
    'logs.saved': 'Лог сохранён: {{path}}',
    'logs.saveFailed': 'Не удалось сохранить лог',
    'logs.close': 'Закрыть',
    'logs.trimmed': 'Ранние записи обрезаны: {{count}}',
    'logs.count': 'Записей: {{count}}',
  },
  de: {
    'logs.open': 'Sitzungsprotokoll anzeigen',
    'logs.title': 'Sitzungsprotokoll',
    'logs.empty': 'Noch keine Einträge.',
    'logs.copy': 'Kopieren',
    'logs.copied': 'Protokoll kopiert',
    'logs.copyFailed': 'Protokoll konnte nicht kopiert werden',
    'logs.save': 'Speichern',
    'logs.saved': 'Protokoll gespeichert unter {{path}}',
    'logs.saveFailed': 'Protokoll konnte nicht gespeichert werden',
    'logs.close': 'Schließen',
    'logs.trimmed': 'Frühere Einträge gekürzt: {{count}}',
    'logs.count': 'Einträge: {{count}}',
  },
  es: {
    'logs.open': 'Mostrar registro de sesión',
    'logs.title': 'Registro de sesión',
    'logs.empty': 'Aún no hay entradas.',
    'logs.copy': 'Copiar',
    'logs.copied': 'Registro copiado',
    'logs.copyFailed': 'No se pudo copiar el registro',
    'logs.save': 'Guardar',
    'logs.saved': 'Registro guardado en {{path}}',
    'logs.saveFailed': 'No se pudo guardar el registro',
    'logs.close': 'Cerrar',
    'logs.trimmed': 'Entradas anteriores recortadas: {{count}}',
    'logs.count': 'Entradas: {{count}}',
  },
  fr: {
    'logs.open': 'Afficher le journal de session',
    'logs.title': 'Journal de session',
    'logs.empty': 'Aucune entrée pour le moment.',
    'logs.copy': 'Copier',
    'logs.copied': 'Journal copié',
    'logs.copyFailed': 'Impossible de copier le journal',
    'logs.save': 'Enregistrer',
    'logs.saved': 'Journal enregistré dans {{path}}',
    'logs.saveFailed': 'Impossible d’enregistrer le journal',
    'logs.close': 'Fermer',
    'logs.trimmed': 'Entrées plus anciennes tronquées : {{count}}',
    'logs.count': 'Entrées : {{count}}',
  },
  pt: {
    'logs.open': 'Mostrar registro da sessão',
    'logs.title': 'Registro da sessão',
    'logs.empty': 'Ainda não há entradas.',
    'logs.copy': 'Copiar',
    'logs.copied': 'Registro copiado',
    'logs.copyFailed': 'Não foi possível copiar o registro',
    'logs.save': 'Salvar',
    'logs.saved': 'Registro salvo em {{path}}',
    'logs.saveFailed': 'Não foi possível salvar o registro',
    'logs.close': 'Fechar',
    'logs.trimmed': 'Entradas antigas removidas: {{count}}',
    'logs.count': 'Entradas: {{count}}',
  },
  zh: {
    'logs.open': '显示会话日志',
    'logs.title': '会话日志',
    'logs.empty': '暂无日志。',
    'logs.copy': '复制',
    'logs.copied': '日志已复制',
    'logs.copyFailed': '无法复制日志',
    'logs.save': '保存',
    'logs.saved': '日志已保存至 {{path}}',
    'logs.saveFailed': '无法保存日志',
    'logs.close': '关闭',
    'logs.trimmed': '较早的条目已被截断：{{count}}',
    'logs.count': '条目数：{{count}}',
  },
  ja: {
    'logs.open': 'セッションログを表示',
    'logs.title': 'セッションログ',
    'logs.empty': 'まだログはありません。',
    'logs.copy': 'コピー',
    'logs.copied': 'ログをコピーしました',
    'logs.copyFailed': 'ログをコピーできませんでした',
    'logs.save': '保存',
    'logs.saved': 'ログを {{path}} に保存しました',
    'logs.saveFailed': 'ログを保存できませんでした',
    'logs.close': '閉じる',
    'logs.trimmed': '古いエントリを切り捨てました：{{count}}',
    'logs.count': 'エントリ数：{{count}}',
  },
  ko: {
    'logs.open': '세션 로그 보기',
    'logs.title': '세션 로그',
    'logs.empty': '아직 로그가 없습니다.',
    'logs.copy': '복사',
    'logs.copied': '로그를 복사했습니다',
    'logs.copyFailed': '로그를 복사하지 못했습니다',
    'logs.save': '저장',
    'logs.saved': '로그를 {{path}}에 저장했습니다',
    'logs.saveFailed': '로그를 저장하지 못했습니다',
    'logs.close': '닫기',
    'logs.trimmed': '이전 항목 잘림: {{count}}',
    'logs.count': '항목 수: {{count}}',
  },
  tr: {
    'logs.open': 'Oturum günlüğünü göster',
    'logs.title': 'Oturum günlüğü',
    'logs.empty': 'Henüz kayıt yok.',
    'logs.copy': 'Kopyala',
    'logs.copied': 'Günlük kopyalandı',
    'logs.copyFailed': 'Günlük kopyalanamadı',
    'logs.save': 'Kaydet',
    'logs.saved': 'Günlük {{path}} konumuna kaydedildi',
    'logs.saveFailed': 'Günlük kaydedilemedi',
    'logs.close': 'Kapat',
    'logs.trimmed': 'Eski kayıtlar kırpıldı: {{count}}',
    'logs.count': 'Kayıt sayısı: {{count}}',
  },
  it: {
    'logs.open': 'Mostra registro di sessione',
    'logs.title': 'Registro di sessione',
    'logs.empty': 'Ancora nessuna voce.',
    'logs.copy': 'Copia',
    'logs.copied': 'Registro copiato',
    'logs.copyFailed': 'Impossibile copiare il registro',
    'logs.save': 'Salva',
    'logs.saved': 'Registro salvato in {{path}}',
    'logs.saveFailed': 'Impossibile salvare il registro',
    'logs.close': 'Chiudi',
    'logs.trimmed': 'Voci precedenti troncate: {{count}}',
    'logs.count': 'Voci: {{count}}',
  },
  pl: {
    'logs.open': 'Pokaż dziennik sesji',
    'logs.title': 'Dziennik sesji',
    'logs.empty': 'Brak wpisów.',
    'logs.copy': 'Kopiuj',
    'logs.copied': 'Dziennik skopiowany',
    'logs.copyFailed': 'Nie udało się skopiować dziennika',
    'logs.save': 'Zapisz',
    'logs.saved': 'Dziennik zapisany w {{path}}',
    'logs.saveFailed': 'Nie udało się zapisać dziennika',
    'logs.close': 'Zamknij',
    'logs.trimmed': 'Wcześniejsze wpisy obcięto: {{count}}',
    'logs.count': 'Wpisy: {{count}}',
  },
  uk: {
    'logs.open': 'Показати журнал сесії',
    'logs.title': 'Журнал сесії',
    'logs.empty': 'Записів поки немає.',
    'logs.copy': 'Копіювати',
    'logs.copied': 'Журнал скопійовано',
    'logs.copyFailed': 'Не вдалося скопіювати журнал',
    'logs.save': 'Зберегти',
    'logs.saved': 'Журнал збережено: {{path}}',
    'logs.saveFailed': 'Не вдалося зберегти журнал',
    'logs.close': 'Закрити',
    'logs.trimmed': 'Ранні записи обрізано: {{count}}',
    'logs.count': 'Записів: {{count}}',
  },
  id: {
    'logs.open': 'Tampilkan log sesi',
    'logs.title': 'Log sesi',
    'logs.empty': 'Belum ada entri.',
    'logs.copy': 'Salin',
    'logs.copied': 'Log disalin',
    'logs.copyFailed': 'Tidak dapat menyalin log',
    'logs.save': 'Simpan',
    'logs.saved': 'Log disimpan ke {{path}}',
    'logs.saveFailed': 'Tidak dapat menyimpan log',
    'logs.close': 'Tutup',
    'logs.trimmed': 'Entri lama dipangkas: {{count}}',
    'logs.count': 'Entri: {{count}}',
  },
  vi: {
    'logs.open': 'Hiện nhật ký phiên',
    'logs.title': 'Nhật ký phiên',
    'logs.empty': 'Chưa có mục nào.',
    'logs.copy': 'Sao chép',
    'logs.copied': 'Đã sao chép nhật ký',
    'logs.copyFailed': 'Không thể sao chép nhật ký',
    'logs.save': 'Lưu',
    'logs.saved': 'Đã lưu nhật ký vào {{path}}',
    'logs.saveFailed': 'Không thể lưu nhật ký',
    'logs.close': 'Đóng',
    'logs.trimmed': 'Các mục cũ đã bị cắt: {{count}}',
    'logs.count': 'Số mục: {{count}}',
  },
};

export default feature;
```

- [ ] **Step 2: Подключить в 15 языковых файлах**

В каждом из `en|ru|de|es|fr|pt|zh|ja|ko|tr|it|pl|uk|id|vi.js`:
1) после строки `import messagesFeature from './messages-feature.js';` добавить
```js
import logsFeature from './logs-feature.js';
```
2) в объекте `export default { ... }` после строки `...messagesFeature.<lang>,`
добавить `...logsFeature.<lang>,` (например, в `ru.js` — `...logsFeature.ru,`).

Механически: скриптом-одноразовиком (Python) с проверкой, что каждая
замена произошла ровно один раз в каждом файле; после — `git diff` глазами.

- [ ] **Step 3: Гвард в `frontend/tests/i18n.test.mjs`**

После блока `describe('dictionary completeness', ...)` теста
`'native-feature keys exist in all 15 locales'` добавить по образцу:

```js
  test('logs-feature keys exist in all 15 locales', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = [
      'logs.open',
      'logs.title',
      'logs.empty',
      'logs.copy',
      'logs.copied',
      'logs.copyFailed',
      'logs.save',
      'logs.saved',
      'logs.saveFailed',
      'logs.close',
      'logs.trimmed',
      'logs.count',
    ];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, key);
        assert.notEqual(out, key, `${locale}: ${key} must be defined`);
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
      }
    }
    assert.match(
      translate('en', 'logs.saved', { path: 'C:/tmp/a.txt' }),
      /C:\/tmp\/a\.txt/,
      'the saved toast must show the path',
    );
    assert.match(
      translate('ru', 'logs.trimmed', { count: 3 }),
      /3/,
      'the trim note must show the count',
    );
  });
```

- [ ] **Step 4: Прогнать i18n-гварды**

Run: `node --test --test-concurrency=1 frontend/tests/i18n.test.mjs`
Expected: PASS (гвард «identical key sets» доказывает полноту 15 таблиц).

- [ ] **Step 5: Коммит**

```bash
git add frontend/src/lib/i18n/locales frontend/tests/i18n.test.mjs
git commit -m "feat: add logs-viewer strings in all 15 locales"
```

---

### Task 4: Стор и обёртки бриджа

**Files:**
- Modify: `frontend/src/lib/store.js` (после `messagesOpen`, строка ~308)
- Modify: `frontend/src/lib/bridge.js` (в конец файла)

- [ ] **Step 1: `store.js`** — после `export const messagesOpen = writable(false);`:

```js
// Session-log-viewer window: polling runs only while it is open, so the
// frontend stays silent when the user never looks at the log.
export const logsOpen = writable(false);
```

- [ ] **Step 2: `bridge.js`** — в конец файла:

```js
// Session log viewer: thin wrappers over the logs bridge methods. The cursor
// is the backend's monotonic seq — it survives buffer trims.
export const getSessionLog = (since = 0) => call('get_session_log', since);
export const copySessionLog = () => call('copy_session_log');
export const saveSessionLog = () => call('save_session_log');
```

- [ ] **Step 3: Коммит** (вместе с Task 5 — файлы мелкие, см. Task 5 Step 5).

---

### Task 5: Фронтенд — `LogsDialog`, кнопка в `TopBar`, монтирование

**Files:**
- Create: `frontend/src/components/LogsDialog.svelte`
- Modify: `frontend/src/components/TopBar.svelte`
- Modify: `frontend/src/App.svelte`

- [ ] **Step 1: Создать `LogsDialog.svelte`**

```svelte
<script>
  import { afterUpdate } from 'svelte';
  import { ScrollText, Copy, Save } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { logsOpen } from '../lib/store.js';
  import { getSessionLog, copySessionLog, saveSessionLog, showToast } from '../lib/bridge.js';
  import Dialog from './Dialog.svelte';

  // Poll only while the window is open; the cursor is the backend's seq.
  const POLL_MS = 600;
  // Mirror of the backend's buffer cap so a long-open window cannot grow
  // without bound even if the viewer outlives several trims.
  const BUFFER_LIMIT = 5000;
  const FOLLOW_PX = 24;

  let entries = [];
  let total = 0;
  let trimmed = 0;
  let next = 0;
  let timer = null;
  let opening = false;
  let wasOpen = false;
  let listEl;
  // Auto-follow the newest line until the user scrolls up to read; scrolling
  // back to the bottom re-enables following (same recipe as LivePanel).
  let following = true;
  let lastPinned = -1;

  $: if ($logsOpen && !wasOpen) {
    wasOpen = true;
    openLog();
  }
  $: if (!$logsOpen && wasOpen) {
    wasOpen = false;
    stopPolling();
  }

  async function openLog() {
    opening = true;
    entries = [];
    total = 0;
    trimmed = 0;
    next = 0;
    lastPinned = -1;
    following = true;
    const res = await getSessionLog(0);
    opening = false;
    if (!res?.ok || !$logsOpen) return;
    applySnapshot(res);
    pollIfOpen();
  }

  function applySnapshot(res) {
    if (Array.isArray(res.entries) && res.entries.length) {
      entries = [...entries, ...res.entries].slice(-BUFFER_LIMIT);
    }
    total = Number.isInteger(res.total) ? res.total : entries.length;
    trimmed = Number.isInteger(res.trimmed) ? res.trimmed : 0;
    next = Number.isInteger(res.next) ? res.next : next;
  }

  function pollIfOpen() {
    if (timer || opening || !$logsOpen) return;
    timer = setInterval(pump, POLL_MS);
  }

  function stopPolling() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  async function pump() {
    const res = await getSessionLog(next);
    if (!res?.ok || !$logsOpen) return;
    applySnapshot(res);
  }

  function onScroll() {
    if (!listEl) return;
    const distance = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
    following = distance <= FOLLOW_PX;
    if (following) listEl.scrollTop = listEl.scrollHeight;
  }

  function onWheel(event) {
    // The scroll event arrives asynchronously while new lines land; wheel-up
    // is the synchronous "I want to read" signal (same as the live draft).
    if (event.deltaY < 0) following = false;
  }

  function onPointerDown(event) {
    if (event.pointerType === 'touch' || event.target === listEl) following = false;
  }

  afterUpdate(() => {
    if ($logsOpen && following && listEl && entries.length !== lastPinned) {
      lastPinned = entries.length;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });

  function levelClass(level) {
    if (level === 'ERROR' || level === 'CRITICAL') return 'error';
    if (level === 'WARNING') return 'warn';
    return '';
  }

  function close() {
    logsOpen.set(false);
  }

  async function onCopy() {
    const res = await copySessionLog();
    if (res?.ok) showToast($t('logs.copied'), 'ok');
    else showToast($t('logs.copyFailed'), 'warn');
  }

  async function onSave() {
    const res = await saveSessionLog();
    if (!res || res.ok === false) {
      showToast($t('logs.saveFailed'), 'warn');
      return;
    }
    if (res.cancelled) return;
    showToast($t('logs.saved', { path: res.path || '' }), 'ok');
  }
</script>

{#if $logsOpen}
  <Dialog
    title={$t('logs.title')}
    onClose={close}
    zIndex={130}
    size="xl"
    closeAriaLabel={$t('logs.close')}
    backdropAriaLabel={$t('logs.close')}
  >
    <div class="meta">
      <span class="count">{$t('logs.count', { count: total })}</span>
      {#if trimmed > 0}
        <span class="trimmed">{$t('logs.trimmed', { count: trimmed })}</span>
      {/if}
    </div>
    <div
      class="stream"
      bind:this={listEl}
      on:scroll={onScroll}
      on:wheel={onWheel}
      on:pointerdown={onPointerDown}
      tabindex="0"
      aria-label={$t('logs.title')}
    >
      {#if entries.length === 0}
        <p class="empty">{$t('logs.empty')}</p>
      {:else}
        {#each entries as entry (entry.seq)}
          <div class="line {levelClass(entry.level)}">{entry.text}</div>
        {/each}
      {/if}
    </div>

    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={onCopy}>
        <Copy size={15} />{$t('logs.copy')}
      </button>
      <button class="btn btn-ghost" on:click={onSave}>
        <Save size={15} />{$t('logs.save')}
      </button>
      <button class="btn btn-ghost" on:click={close}>{$t('logs.close')}</button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .meta {
    display: flex;
    align-items: baseline;
    gap: 12px;
    padding: 10px 20px 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .trimmed { color: var(--warning-text); }
  .stream {
    flex: 1;
    min-height: 0;
    margin-top: 8px;
    padding: 10px 20px;
    overflow: auto;
    overscroll-behavior: contain;
    border-top: 1px solid var(--border);
    background: var(--surface-subtle);
    color: var(--text);
    font-family: var(--font-mono);
    font-size: var(--font-size-caption);
    line-height: 1.45;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .stream:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .line.warn { color: var(--warning-text); }
  .line.error { color: var(--danger-text); }
  .empty { margin: 6px 0; color: var(--text-dim); }
</style>
```

- [ ] **Step 2: Кнопка в `TopBar.svelte`**

Импорты: в строку from `'../lib/store.js'` добавить `logsOpen`; в строку
from `'lucide-svelte'` добавить `ScrollText`.

После `<span class="version">v{$settings.version}</span>` (строка ~61):

```svelte
    <button
      class="logs"
      on:mousedown|stopPropagation
      on:click={() => logsOpen.set(true)}
      title={$t('logs.open')}
      aria-label={$t('logs.open')}
    >
      <ScrollText size={11} />
    </button>
```

Стиль: в `<style>` рядом с `.log { ... }` добавить (такой же тихий чип,
но без счётчика — кнопка всегда видима):

```css
  .logs { display: inline-flex; align-items: center; padding: 3px 7px; border: 1px solid var(--border); border-radius: var(--radius-full); color: var(--text-dim); background: var(--surface-subtle); }
  .logs:hover { color: var(--text); border-color: var(--accent); }
```

- [ ] **Step 3: Монтирование в `App.svelte`**

- импорт после `import MessagesDialog from './components/MessagesDialog.svelte';`:
```js
  import LogsDialog from './components/LogsDialog.svelte';
```
- рендер после `<MessagesDialog />`:
```svelte
  <LogsDialog />
```

- [ ] **Step 4: Коммит** (вместе с Task 4 и версией из Task 7 — см. Task 7 Step 4).

---

### Task 6: Node-тесты `frontend/tests/logs.test.mjs`

**Files:**
- Create: `frontend/tests/logs.test.mjs`

Покрытие (по образцу `messages.test.mjs` + mount из
`settings-dialog-mount.test.mjs`):

- [ ] **Step 1: Store-контракт и source-scan гварды**

```js
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

let entriesCalls;
const dom = setupJsdom();
dom.window.pywebview = {
  api: {
    get_session_log: async (since) => {
      entriesCalls.push(since);
      return {
        ok: true,
        entries: since === 0
          ? [
              { seq: 1, t: '2026-10-18 10:00:00', level: 'INFO', logger: 'gui', text: '2026-10-18 10:00:00 INFO    gui: started' },
              { seq: 2, t: '2026-10-18 10:00:01', level: 'WARNING', logger: 'gui', text: '2026-10-18 10:00:01 WARNING gui: wobbly' },
              { seq: 3, t: '2026-10-18 10:00:02', level: 'ERROR', logger: 'gui', text: '2026-10-18 10:00:02 ERROR   gui: exploded' },
            ]
          : [
              { seq: 4, t: '2026-10-18 10:00:03', level: 'INFO', logger: 'gui', text: '2026-10-18 10:00:03 INFO    gui: fresh' },
            ],
        next: since === 0 ? 3 : 4,
        total: since === 0 ? 3 : 4,
        trimmed: 0,
        session_started_at: '2026-10-18 10:00:00',
      };
    },
    copy_session_log: async () => ({ ok: true }),
    save_session_log: async () => ({ ok: true, cancelled: true }),
  },
};

const { logsOpen } = await import('../src/lib/store.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/LogsDialog.svelte',
    'components/Dialog.svelte',
  ]);
});

describe('logs window', () => {
  test('the store starts closed and opens on demand', () => {
    assert.equal(get(logsOpen), false);
    logsOpen.set(true);
    assert.equal(get(logsOpen), true);
    logsOpen.set(false);
  });

  test('opening loads the whole session and renders level tones', async () => {
    entriesCalls = [];
    logsOpen.set(false);
    await tick();
    const target = dom.window.document.createElement('div');
    dom.window.document.body.appendChild(target);
    const app = mount(components.LogsDialog, { target });
    logsOpen.set(true);
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));
    await tick();

    assert.deepEqual(entriesCalls, [0], 'first load starts from cursor 0');
    const lines = target.querySelectorAll('.line');
    assert.equal(lines.length, 3);
    assert.match(lines[0].textContent, /started/);
    assert.ok(lines[1].classList.contains('warn'));
    assert.ok(lines[2].classList.contains('error'));

    logsOpen.set(false);
    await tick();
    unmount(app);
    assert.equal(target.querySelector('.stream'), null, 'closing removes the window');
  });
});

describe('logs wiring guards', () => {
  const source = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');

  test('TopBar carries the always-visible logs button', () => {
    const src = source('../src/components/TopBar.svelte');
    assert.match(src, /ScrollText/);
    assert.match(src, /logs\.open/);
    assert.match(src, /logsOpen\.set\(true\)/);
  });

  test('LogsDialog polls only while open and cleans the interval up', () => {
    const src = source('../src/components/LogsDialog.svelte');
    assert.match(src, /const POLL_MS = 600;/);
    assert.match(src, /setInterval\(pump, POLL_MS\)/);
    assert.match(src, /clearInterval\(timer\)/);
    assert.match(src, /getSessionLog\(0\)/, 'opening reloads the whole session');
    assert.match(src, /class:error|levelClass/, 'level tones exist');
  });

  test('the follow recipe matches the live draft', () => {
    const src = source('../src/components/LogsDialog.svelte');
    assert.match(src, /deltaY < 0/, 'wheel-up pauses following');
    assert.match(src, /pointerType === 'touch'/, 'touch drags pause following');
    assert.match(src, /scrollTop = listEl\.scrollHeight/, 'returns pin to the bottom');
  });
});
```

- [ ] **Step 2: Прогнать**

Run: `node --test --test-concurrency=1 frontend/tests/logs.test.mjs`
Expected: PASS (5 tests). Если mount падает на отсутствии `window.pywebview`
до `setupJsdom()` — проверить порядок (mock ставится до импорта bridge через
`LogsDialog`; при проблеме вынести mock в `before`).

- [ ] **Step 3: Коммит** — в Task 7.

---

### Task 7: Сборка, полные прогоны, версия, доки, коммит

- [ ] **Step 1: Сборка фронтенда**

Run: `cd frontend && npm run build`
Expected: 0 ошибок.

- [ ] **Step 2: Полные прогоны**

Run: `.venv\Scripts\python.exe -m pytest tests/ -q`
Expected: все зелёные (было 1637 → станет ~1653: +16 новых).

Run: `node --test --test-concurrency=1 frontend/tests/*.test.mjs`
Expected: все зелёные (было 41 файл / 891 → 42 файла / ~897).

Run: `python tools/req.py --check`
Expected: после регистрации (Step 3) — без ошибок.

- [ ] **Step 3: Регистры требований**

1) `docs/requirements/PRODUCT_REQUIREMENTS.md` — после строки APP-010:

```
| APP-011 | P2 | The user can open a session-log window from the title bar (next to the version) that shows the whole log of the current app session live, with Copy and Save; the log is collected from app start whether or not the window is open, a restart starts a clean session, and the full history stays in `logs/app.log`. |
```

2) `docs/requirements/ACCEPTANCE_CRITERIA.md` — новый блок `AC-APP-008`
(формат как AC-APP-007, `**Covers:** APP-011.`):

```
### AC-APP-008 — Session log window
**Covers:** APP-011.

- **Given** the app has been running for a while (any recorder/analysis work)
- **Then** the title bar shows a Logs button next to the version, always visible
- **When** the user opens it
- **Then** the window lists the whole session log from app start, newest at the
  bottom, live-updating while open, with ERROR lines in the danger tone,
  WARNING lines in the warning tone, and honest "earlier entries trimmed" note
  once the buffer cap was reached
- **And** closing the window stops frontend polling; reopening shows the whole
  session again; a restart starts a clean session while `logs/app.log` keeps
  the full history
- **And** Copy puts the header + full log on the clipboard, Save writes the
  same text through a native save dialog (default name
  `methem-recorder-logs-<timestamp>.txt`), and a cancelled dialog stays
  silent; a clipboard/file failure surfaces a localized warning
- **And** no API key ever appears in the buffer, copy, or saved text.
```

3) `docs/testing/TRACEABILITY.md` — строка после APP-010:

```
| APP-011 | AC-APP-008 | TC-APP-008 | Automated: session-buffer and logs-bridge tests (`tests/test_session_log.py`), secrets regression, and frontend store/mount/guard tests (`frontend/tests/logs.test.mjs`); manual live WebView2 open/close/copy/save pass required |
```

4) `docs/testing/MANUAL_SCENARIOS.md` — строка `TC-APP-008` (4 столбца,
формат как TC-APP-007):

```
| TC-APP-008 | A long session with recording, transcription and analysis messages (some warnings/errors), plus a meeting with a long log | Open Logs from the title bar; scroll up, wait for live lines, return to the bottom; Copy and paste into Notepad; Save to a file and open it; close and reopen; restart the app | The window opens beside the version, shows the session from start, live-updates, follows the bottom only when not scrolled up; Copy/Save contain the header (version, session start, platform, Mode/Engine/Model/Device/UI language) and the full session; cancel is silent; reopening shows everything; a restart starts clean while `logs/app.log` keeps history; both themes/styles look correct |
```

5) Спека `docs/superpowers/specs/2026-10-17-session-log-viewer-design.md`:
в статус — «принята и реализована 2026-10-18, α.327 (исходник; релиз не
опубликован)», добавить строку `**Covers:** APP-011.`, ссылку на план.
Абзац про `Covers:`-после-регистрации заменить фактом.

6) `PLANS.md` — раздел «Запрос пользователя (2026-10-17, №3)»: статус →
спека принята владельцем 2026-10-18 (автономная работа), реализовано в
α.327 исходника, план: ссылка, тесты; убрать «ждёт ревью пользователя».

7) `FRONTEND.md` — в контракт бриджа добавить `get_session_log`,
`copy_session_log`, `save_session_log`; в компоненты — LogsDialog и кнопку
TopBar (раздел, где перечислены диалоги; сверить с текущим текстом файла).

8) `docs/FRONTEND_STRUCTURE.md` — запись `LogsDialog.svelte` рядом с
`MessagesDialog.svelte`.

9) `BACKEND.md` — раздел логирования: `SessionLogBuffer` (deque 5000,
`seq`/`trimmed`, INFO+, подключён в `setup()`; питает окно логов, файл
`logs/app.log` не меняется).

10) `README.md` — Status: заменить сводку на
`Planned, not yet published: **v0.1.0-alpha.327** — the new Logs window (next to the version) shows the whole current session log live, with Copy and Save for support reports.`;
счётчики тестов (строки ~106–107) — по факту прогона.

11) `AGENTS.md` — версия в шапке (`v0.1.0-alpha.327`), счётчики тестов
(строки ~270–271, ~278, ~324 «Repository map»).

12) `config.py` — `APP_VERSION = "0.1.0-alpha.327"`.

- [ ] **Step 4: Коммит фичи**

```bash
git add frontend/src/lib/store.js frontend/src/lib/bridge.js \
  frontend/src/components/LogsDialog.svelte frontend/src/components/TopBar.svelte \
  frontend/src/App.svelte frontend/tests/logs.test.mjs \
  config.py README.md AGENTS.md FRONTEND.md BACKEND.md docs/FRONTEND_STRUCTURE.md \
  PLANS.md docs/requirements/PRODUCT_REQUIREMENTS.md \
  docs/requirements/ACCEPTANCE_CRITERIA.md docs/testing/TRACEABILITY.md \
  docs/testing/MANUAL_SCENARIOS.md \
  docs/superpowers/specs/2026-10-17-session-log-viewer-design.md
git commit -m "feat: add the in-session log viewer (Logs window with Copy/Save)

Bump 0.1.0-alpha.326 → 0.1.0-alpha.327."
```

- [ ] **Step 5: Push и PR**

```bash
git push -u origin codex/session-log-viewer
gh pr create --title "Session log viewer (APP-011)" --body-file <( ... )
```

Тело PR: цель, ссылки на спеку и план, что покрыто тестами, что честно не
проверено (живой WebView2-прогон, многочасовые сессии), замечание про
параллельную α.327 из ветки studio-wave (при конфликте версии/README —
перебамп при мерже).

---

## Self-Review (выполнен при написании плана)

- **Покрытие спеки:** §3 буфер → Task 1; §4 бридж (три метода, курсор,
  хедер, фильтр SAVE) → Task 2; §5 фронтенд (TopBar, LogsDialog, поллинг
  600 мс, follow, пустое состояние, счётчик+trimmed) → Tasks 4–6; §6 i18n
  12 ключей ×15 → Task 3; §7 приватность (секрет-регресс) → Task 2 Step 1
  (`test_session_buffer_never_holds_api_keys`); §8 проверки → Tasks 1–2, 6–7;
  §9 доки и версия → Task 7. Пропусков нет.
- **Плейсхолдеры:** отсутствуют; единственная «развилка» — примечание к
  секрет-тесту про сверку имён в `credentials.py` (шаг исполнения, не
  заглушка).
- **Согласованность типов:** `snapshot()`-ключи (`entries/next/total/trimmed/
  session_started_at`) совпадают в logger.py, logs.py, фронтенде; поля
  записи (`seq/t/level/logger/text`) — везде одинаковые; `logsOpen` — имя
  стора в store/bridge/TopBar/LogsDialog; `POLL_MS`/`BUFFER_LIMIT` —
  только в компоненте.
