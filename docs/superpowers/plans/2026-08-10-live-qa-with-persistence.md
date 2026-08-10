# Live Q&A ("Ask Ишка about the draft") with Q&A Persistence — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user ask a question about the live draft transcript while a Call/Online recording is in progress (a compact chat at the bottom of the live drawer), carry those questions into the workspace "Questions" tab after Stop, and persist the Q&A chat to disk with the meeting — the same way the summary is saved.

**Architecture:** During capture, `_live_segments` already accumulates the draft; the new bridge method `ask_live_question` snapshots it and answers through the existing `analysis.answer_question` transport, publishing dedicated `live_question_*` events to a composer in `LivePanel.svelte`. At Stop the final pass's `_start_transcription` adopts the live thread into the workspace `_question_history` (entries marked `draft: true`), and a new `<stem>.qa.json` sidecar (written by `output.write_qa_history`, restored by `load_qa_history`) persists the chat like `.analysis.json` does for the summary. Stale answers (recording ended mid-request) are dropped via a per-recording `_live_gen` counter.

**Tech Stack:** Python 3.12 (pytest, no new deps), Svelte 5 + Vite (node:test for frontend unit tests), existing `output.py` atomic-write sidecar pattern, existing `analysis/core.py` Q&A core, 15 i18n locale files.

## Global Constraints

- Work only in branch `feature/live-draft-qa`. The working tree already carries **unrelated in-flight changes** (transcription-cancel feature). Never stage them: each commit below stages **only the explicit paths listed** (`git add <paths>`), never `git add -A`.
- Python tests run with the project venv, POSIX path in Git Bash: `.venv/Scripts/python.exe -m pytest <file> -v`. The system Python lacks pinned deps and fails on import.
- Frontend unit tests: `node --test frontend/tests/<file>.test.mjs` (no venv needed).
- All user-facing backend strings go through `_msg(key, params)` (locale-agnostic `{key, params}`); all frontend strings through `$t`/`$msg`. **Every new i18n key must be added to all 15 locale files** (`frontend/tests/i18n.test.mjs` enforces key parity across locales).
- No new runtime dependencies.
- Preserve existing Q&A semantics: history capped at 50 entries, follow-up context = last 6 exchanges, single global question slot (`_asking_question`).
- Evidence entry schema stays `{"timestamp", "speaker", "excerpt"}`; entries answered against the live draft carry `"draft": true`.
- Windows-first app; write commands POSIX (Git Bash).

---

### Task 1: Q&A sidecar persistence in `output.py`

**Files:**
- Modify: `output.py` — add `write_qa_history`, `load_qa_history` near `write_analysis` (~line 358); extend `load_saved_meeting` (~line 80), `list_saved_meetings` (~line 130), `delete_saved_meeting` (~line 190)
- Test: `tests/test_output.py` (append)

**Interfaces:**
- Produces:
  - `write_qa_history(history: list[dict], stem: str, out_dir: Path = OUTPUT_DIR) -> Path | None` — writes `<stem>.qa.json`, returns the path, or `None` for an empty `history` (never creates a sidecar for an empty chat).
  - `load_qa_history(stem: str, out_dir: Path = OUTPUT_DIR) -> list[dict]` — returns saved entries, `[]` when absent/corrupt.
  - `load_saved_meeting(...)` return dict gains key `"qa_history": list[dict]`.
  - `list_saved_meetings(...)` items gain key `"has_qa": bool`.
  - `delete_saved_meeting(...)` also deletes `<stem>.qa.json`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_output.py`:

```python
def test_write_qa_history_roundtrip(tmp_path):
    from output import load_qa_history, write_qa_history

    history = [{
        "question": "Когда релиз?",
        "answer": {
            "answer": "В пятницу", "evidence": [], "not_found": False,
            "provider": "openrouter", "model_name": "model:free", "parts": 1,
        },
        "draft": False,
    }]
    path = write_qa_history(history, "meeting_x", out_dir=tmp_path)
    assert path is not None and path.name == "meeting_x.qa.json"
    assert path.is_file()
    assert load_qa_history("meeting_x", out_dir=tmp_path) == history


def test_write_qa_history_empty_writes_nothing(tmp_path):
    from output import write_qa_history

    assert write_qa_history([], "meeting_x", out_dir=tmp_path) is None
    assert not (tmp_path / "meeting_x.qa.json").exists()


def test_load_qa_history_missing_returns_empty(tmp_path):
    from output import load_qa_history

    assert load_qa_history("meeting_x", out_dir=tmp_path) == []


def test_load_qa_history_corrupt_returns_empty(tmp_path):
    from output import load_qa_history

    (tmp_path / "meeting_x.qa.json").write_text("{not json", encoding="utf-8")
    assert load_qa_history("meeting_x", out_dir=tmp_path) == []


def test_delete_saved_meeting_removes_qa_sidecar(tmp_path):
    from output import delete_saved_meeting, write_qa_history

    (tmp_path / "meeting_x.txt").write_text("t", encoding="utf-8")
    (tmp_path / "meeting_x.json").write_text("[]", encoding="utf-8")
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    deleted = delete_saved_meeting("meeting_x", out_dir=tmp_path)
    assert any(str(p).endswith(".qa.json") for p in deleted)
    assert not (tmp_path / "meeting_x.qa.json").exists()


def test_list_saved_meetings_reports_has_qa(tmp_path):
    from output import list_saved_meetings, write_qa_history

    (tmp_path / "meeting_x.json").write_text("[]", encoding="utf-8")
    (tmp_path / "meeting_y.json").write_text("[]", encoding="utf-8")
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    by_stem = {m["stem"]: m for m in list_saved_meetings(out_dir=tmp_path)}
    assert by_stem["meeting_x"]["has_qa"] is True
    assert by_stem["meeting_y"]["has_qa"] is False


def test_load_saved_meeting_returns_qa_history(tmp_path):
    from output import load_saved_meeting, write_qa_history

    (tmp_path / "meeting_x.json").write_text(
        '[{"start": 0, "end": 1, "speaker": "me", "text": "hi"}]',
        encoding="utf-8",
    )
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    loaded = load_saved_meeting("meeting_x", out_dir=tmp_path)
    assert loaded["qa_history"] == [{"question": "q", "answer": {"answer": "a"}}]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_output.py -k "qa_history or qa_sidecar or has_qa" -v`
Expected: FAIL — `ImportError`/`AttributeError` ("cannot import name 'write_qa_history'").

- [ ] **Step 3: Implement in `output.py`**

Add near `write_analysis` (after it, before `export_markdown`):

```python
QA_SIDECAR_VERSION = 1


def write_qa_history(
    history: list[dict], stem: str, out_dir: Path = OUTPUT_DIR
) -> Path | None:
    """Persist the workspace Q&A chat as ``<stem>.qa.json``.

    Returns the written path, or ``None`` when ``history`` is empty (an
    empty chat never creates a sidecar). The payload is versioned so a
    future schema change can migrate old files.
    """
    if not history:
        return None
    safe_stem = _safe_stem(stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{safe_stem}.qa.json"
    payload = {"version": QA_SIDECAR_VERSION, "entries": history}
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
    return path


def load_qa_history(stem: str, out_dir: Path = OUTPUT_DIR) -> list[dict]:
    """Return the saved Q&A chat for a meeting, or ``[]`` when absent/corrupt."""
    safe_stem = _safe_stem(stem)
    path = out_dir / f"{safe_stem}.qa.json"
    if not path.is_file():
        return []
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        entries = value.get("entries") if isinstance(value, dict) else None
        if not isinstance(entries, list):
            return []
        return [
            entry for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("question"), str)
        ]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        log.warning("saved Q&A read failed for %s: %s", safe_stem, exc)
        return []
```

In `load_saved_meeting`, add to the returned dict (after `"draft": is_draft,`):

```python
        "qa_history": load_qa_history(safe_stem, out_dir=out_dir),
```

In `list_saved_meetings`, add to the per-meeting dict (after `"has_analysis": ...`):

```python
                "has_qa": (out_dir / f"{path.stem}.qa.json").is_file(),
```

In `delete_saved_meeting`, extend the suffix tuple:

```python
    for suffix in (
        ".json", ".txt", ".analysis.json", ".summary.md", ".meta.json", ".export.md",
        ".qa.json",
    ):
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_output.py -k "qa_history or qa_sidecar or has_qa" -v`
Expected: all new tests PASS.

- [ ] **Step 5: Commit**

```bash
git add output.py tests/test_output.py
git commit -m "feat: persist meeting Q&A chat as a .qa.json sidecar"
```

---

### Task 2: Persist and restore Q&A in WebApi save/load paths

**Files:**
- Modify: `gui/web_api.py` — inside `save_outputs`, `_auto_save_transcript`, `_auto_save_draft` (write), and `load_meeting` (restore via `question_restore`)
- Test: create `tests/test_web_api_qa_persistence.py`

**Interfaces:**
- Consumes: `output.write_qa_history(history, stem)` and `output.load_qa_history(...)` from Task 1; `load_saved_meeting` now returns `qa_history` (read with `.get("qa_history", [])` so existing test fakes without the key keep working).
- Produces: `question_restore` bridge event carries the restored history list. `save_outputs` / `_auto_save_transcript` / `_auto_save_draft` write the sidecar.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_web_api_qa_persistence.py`:

```python
"""Q&A chat persistence wired into WebApi save/load paths."""
from __future__ import annotations

import queue
import threading

from tests.test_web_api_misc import WebApi  # noqa: F401  (imported for clarity)
from settings import Settings
from transcribe.types import Segment


def _make_save_api(monkeypatch, tmp_path, out_dir=None):
    """A save-outputs-ready api with output redirected to a temp dir.

    Mirrors the wrapper pattern from
    ``test_auto_save_transcript_persists_pending_title``: output.py defaults
    are bound at import time, so write functions are wrapped to pass
    ``out_dir`` explicitly.
    """
    import gui.web_api as web_api
    import output as output_module
    from output import write_both as real_write_both
    from output import write_qa_history as real_write_qa

    out_dir = out_dir or (tmp_path / "out")
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})

    def fake_write_both(segments, stem, _out_dir=None, wav_paths=None,
                        delete_wav=False, *, draft=False):
        return real_write_both(segments, stem, out_dir=out_dir,
                               wav_paths=wav_paths, delete_wav=delete_wav,
                               draft=draft)

    def fake_write_qa(history, stem, _out_dir=None):
        return real_write_qa(history, stem, out_dir=out_dir)

    monkeypatch.setattr(output_module, "write_both", fake_write_both)
    monkeypatch.setattr(output_module, "write_qa_history", fake_write_qa)

    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._meeting_title = ""
    api._last_wavs = {}
    api._them_name = ""
    api._meeting_glossary = []
    api._question_history = []
    api._apply_role_display_names = lambda segments, preserve_existing=True: None
    api._emit_meeting_history = lambda: None
    return api, out_dir


def test_save_outputs_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._last_stem = "meeting"
    api._last_segments = [Segment(0, 1, "hi", speaker="me")]
    api._question_history = [
        {"question": "Сроки?", "answer": {"answer": "Пятница"}, "draft": True},
    ]

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is True
    assert (out_dir / "meeting.qa.json").is_file()
    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_auto_save_transcript_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]
    events = queue.Queue()

    ok = api._auto_save_transcript(
        lambda kind, payload: events.put((kind, payload)),
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert ok is True
    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_auto_save_draft_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]
    events = queue.Queue()

    api._auto_save_draft(
        lambda kind, payload: events.put((kind, payload)),
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_load_meeting_restores_question_history(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module

    saved_qa = [{"question": "Сроки?", "answer": {"answer": "Пятница"}, "draft": True}]
    segments = [Segment(0, 5, "текст", speaker="them")]
    meeting = {"stem": "meeting_saved", "saved_at": "2026-07-17T10:00:00+00:00"}
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": segments,
            "analysis": None,
            "saved_at": meeting["saved_at"],
            "draft": False,
            "qa_history": saved_qa,
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._them_name = ""
    api._meeting_glossary = []
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: [meeting]

    result = api.load_meeting("meeting_saved")
    events = api.poll()

    assert result["ok"] is True
    assert api._question_history == saved_qa
    restore = next(
        event for event in events if event["kind"] == "question_restore"
    )
    assert restore["payload"] == saved_qa


def test_load_meeting_without_qa_clears_history(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module

    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": [],
            "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
            "draft": False,
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._them_name = ""
    api._meeting_glossary = []
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._question_history = [{"question": "old"}]
    api._meeting_history = lambda: []

    api.load_meeting("meeting_saved")

    assert api._question_history == []
```

Note: `tests/test_web_api_misc.py` imports `WebApi` at module top; `from tests.test_web_api_misc import WebApi` is only for readability — delete that import line if it causes a circular-import problem and instead do `import gui.web_api as web_api` and use `web_api.WebApi` inside each test (this file already imports `gui.web_api` in the last two tests).

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_web_api_qa_persistence.py -v`
Expected: FAIL — `AttributeError` (`WebApi` has no `_output_lock` / or `write_qa_history` never called → `meeting.qa.json` missing).

- [ ] **Step 3: Implement in `gui/web_api.py`**

(a) `save_outputs` — inside the existing `with self._output_guard():` block, after `self._delete_stale_analysis_after_write(self._last_stem or "meeting")`:

```python
                from output import write_qa_history
                write_qa_history(
                    list(getattr(self, "_question_history", [])),
                    self._last_stem or "meeting",
                )
```

(b) `_auto_save_transcript` — inside the existing `with self._output_guard():` block, after `self._delete_stale_analysis_after_write(stem)`:

```python
                    from output import write_qa_history
                    write_qa_history(
                        list(getattr(self, "_question_history", [])),
                        stem,
                    )
```

(c) `_auto_save_draft` — inside the existing `with self._output_guard():` block, after `paths = write_both(...)`:

```python
                from output import write_qa_history
                write_qa_history(
                    list(getattr(self, "_question_history", [])),
                    stem,
                )
```

(d) `load_meeting` — right after `saved_analysis = loaded["analysis"]` add:

```python
        saved_qa = list(loaded.get("qa_history", []))
```

then replace `self._question_history = []` with:

```python
            self._question_history = list(saved_qa)
```

and replace `self._put("question_reset", None)` with:

```python
            self._put("question_restore", list(self._question_history))
```

(Existing test fakes that monkeypatch `load_saved_meeting` without a `qa_history` key keep working thanks to `.get("qa_history", [])`.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_web_api_qa_persistence.py tests/test_web_api_misc.py -v`
Expected: new tests PASS and existing `load_meeting` tests still PASS (watch for any assertion that expected a `question_reset` event from `load_meeting`; if one exists, update it to expect `question_restore`).

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_web_api_qa_persistence.py
git commit -m "feat: save and restore meeting Q&A chat with the transcript"
```

---

### Task 3: Backend `ask_live_question` / `cancel_live_question`

**Files:**
- Modify: `gui/web_api.py` — new state fields in `__init__`; reset in `_start_live_worker`; gen bump in `stop_recording`; two new methods next to `ask_transcript`
- Test: create `tests/test_live_question.py`

**Interfaces:**
- Produces:
  - `ask_live_question(question: str) -> dict` — `{"ok": True}` or `{"ok": False, "error": {key, params}}`.
  - `cancel_live_question() -> dict` — cancels an in-flight live question.
  - Bridge events: `live_question_state` (`running`|`ready`|`error`|`idle`), `live_question_error`, `live_question_progress` (`[done, total]`), `live_question_done` (entry `{"question", "answer", "draft": True}`), `live_question_reset`.
  - State fields: `_live_question_state`, `_live_question_error`, `_live_question_history: list[dict]`, `_live_question_thread`, `_live_question_cancel`, `_live_gen` (int, bumped at live start and at stop).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_live_question.py`:

```python
"""Tests for asking questions about the live draft transcript."""
from __future__ import annotations

import queue
import threading
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from conftest import ImmediateThread
from settings import Settings
from transcribe.types import Segment


def _make_api(monkeypatch, *, provider="custom", session_attr="session"):
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings(
        analysis_provider=provider,
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = SimpleNamespace() if session_attr == "session" else None
    api._live_attempted = session_attr == "session"
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_job_gen = 0
    api._live_question_state = "idle"
    api._live_question_error = ""
    api._live_question_history = []
    api._live_question_thread = None
    api._live_question_cancel = threading.Event()
    api._live_gen = 1
    api._live_segments = [Segment(1.0, 3.0, "Обсуждаем сроки", speaker="them")]
    api._live_segments_lock = threading.Lock()
    api._last_segments = []
    api._last_stem = ""
    api._custom_api_key = "optional-secret"
    api._openrouter_key = ""
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]
    api._resolve_analysis_model_name = lambda provider, model: model
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    return api


def test_ask_live_question_rejects_when_not_recording(monkeypatch):
    api = _make_api(monkeypatch, session_attr="none")

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.liveNotRecording"


def test_ask_live_question_answers_against_live_segments(monkeypatch):
    api = _make_api(monkeypatch)
    seen = {}

    def fake_answer(segments, key, question, base_url=None, model="",
                    history=None, progress=None, cancel=None):
        seen.update({
            "segments": segments, "key": key, "question": question,
            "base_url": base_url, "model": model, "history": history,
        })
        return {"answer": "В пятницу", "not_found": False, "evidence": [],
                "model": "local-model", "provider": "custom", "parts": 1}

    monkeypatch.setattr(
        "analysis.custom_api.answer_question", fake_answer
    )

    result = api.ask_live_question("Когда релиз?")
    events = api.poll()

    assert result == {"ok": True}
    assert seen["question"] == "Когда релиз?"
    assert seen["segments"][0].text == "Обсуждаем сроки"
    assert seen["history"] == []
    assert api._asking_question is False
    assert api._live_question_state == "ready"
    assert api._live_question_history == [{
        "question": "Когда релиз?",
        "answer": {
            "answer": "В пятницу", "not_found": False, "evidence": [],
            "model": "local-model", "provider": "custom", "parts": 1,
            "model_name": "local-model",
        },
        "draft": True,
    }]
    assert any(e["kind"] == "live_question_done" for e in events)


def test_ask_live_question_rejects_while_question_running(monkeypatch):
    api = _make_api(monkeypatch)
    api._asking_question = True

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.waitCurrentOp"


def test_ask_live_question_requires_segments(monkeypatch):
    api = _make_api(monkeypatch)
    api._live_segments = []

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.noTranscriptForQuestion"


def test_live_question_stale_after_stop_is_dropped(monkeypatch):
    """A response that lands after the recording ended must not be kept."""
    import analysis.custom_api as custom_api

    api = _make_api(monkeypatch)
    captured = {}

    def fake_answer(segments, key, question, base_url=None, model="",
                    history=None, progress=None, cancel=None):
        # Simulate Stop mid-request: session goes away and gen bumps.
        api.session = None
        api._live_gen += 1
        return {"answer": "В пятницу", "not_found": False, "evidence": [],
                "model": "local-model", "provider": "custom", "parts": 1}

    monkeypatch.setattr(custom_api, "answer_question", fake_answer)

    result = api.ask_live_question("Когда релиз?")

    assert result == {"ok": True}
    assert api._live_question_history == []
    assert api._asking_question is False
    assert api._live_question_state == "idle"
    assert not any(
        e["kind"] == "live_question_done"
        for e in list(api._events.queue)
    )


def test_cancel_live_question_releases_slot(monkeypatch):
    api = _make_api(monkeypatch)
    api._asking_question = True
    api._live_question_state = "running"

    result = api.cancel_live_question()
    events = api.poll()

    assert result == {"ok": True}
    assert api._asking_question is False
    assert api._live_question_state == "idle"
    assert any(e["kind"] == "live_question_reset" for e in events)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_question.py -v`
Expected: FAIL — `AttributeError: 'WebApi' object has no attribute 'ask_live_question'`.

- [ ] **Step 3: Implement in `gui/web_api.py`**

(a) In `__init__`, next to the existing question fields (~line 428, after `self._question_history: list[dict] = []`):

```python
        self._live_question_state = "idle"
        self._live_question_error = ""
        self._live_question_history: list[dict] = []
        self._live_question_thread: Optional[threading.Thread] = None
        self._live_question_cancel = threading.Event()
        self._live_gen = 0
```

(b) In `_start_live_worker`, after `self._live_segments = []`:

```python
        self._live_question_state = "idle"
        self._live_question_error = ""
        self._live_question_history = []
        self._live_question_cancel = threading.Event()
        self._live_gen += 1
```

(c) In `stop_recording`, inside the existing `with stop_lock:` block (where `self.session = None` happens), add `self._live_gen += 1`:

```python
            with stop_lock:
                if self.session is session:
                    self.session = None
                self._saving_recording = False
                self._live_gen += 1
```

(d) Add the two methods right after `ask_transcript` (before `cancel_transcription`):

```python
    def ask_live_question(self, question: str) -> dict:
        """Ask the configured provider a question about the live draft.

        The answer is grounded in a snapshot of ``_live_segments`` taken at
        ask time and published to the live drawer. The request shares the
        single question slot with the workspace Q&A (``_asking_question``).
        When the recording ends the answer is dropped: entries already
        answered before Stop survive via ``_adopt_live_questions`` (Task 4).
        """
        if self.session is None or not getattr(self, "_live_attempted", False):
            return {"ok": False, "error": _msg("error.liveNotRecording")}
        provider = self.settings.analysis_provider
        if provider == "openrouter" and not self._openrouter_key:
            return {"ok": False, "error": _msg("error.noOpenrouterKey")}
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": _msg("error.customApiNotConfigured")}
        clean_question = str(question or "").strip()
        if not clean_question:
            return {"ok": False, "error": _msg("error.emptyQuestion")}
        if len(clean_question) > 2_000:
            return {"ok": False, "error": _msg("error.questionTooLong")}
        with self._live_segments_lock:
            segments = copy.deepcopy(list(self._live_segments))
        if not segments:
            return {"ok": False, "error": _msg("error.noTranscriptForQuestion")}
        with self._transcribe_state_lock:
            if (
                getattr(self, "_asking_question", False)
                or getattr(self, "_analyzing", False)
                or self._live_question_state == "running"
            ):
                return {"ok": False, "error": _msg("error.waitCurrentOp")}
            self._asking_question = True
            self._live_question_state = "running"
            self._live_question_error = ""
            live_gen = self._live_gen
            history = copy.deepcopy(self._live_question_history[-6:])
        key = self._openrouter_key if provider == "openrouter" else self._custom_api_key
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else self.settings.custom_api_model
        )
        custom_base_url = self.settings.custom_api_base_url

        self._live_question_cancel = threading.Event()
        cancel = self._live_question_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self.session is not None and self._live_gen == live_gen:
                            self._put("live_question_progress", (done, total))
                if provider == "custom":
                    from analysis.custom_api import answer_question

                    answer = answer_question(
                        segments, key, clean_question,
                        base_url=custom_base_url, model=model, history=history,
                        progress=progress, cancel=cancel,
                    )
                else:
                    from analysis import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                    )
                answer["model_name"] = self._resolve_analysis_model_name(
                    provider, str(answer.get("model") or model)
                )
                entry = {"question": clean_question, "answer": answer, "draft": True}
                with self._transcribe_state_lock:
                    if self.session is None or self._live_gen != live_gen:
                        # The recording ended (or a new one started) while the
                        # request was in flight: drop the answer but free the slot.
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    if cancel.is_set():
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    self._live_question_history.append(entry)
                    self._live_question_history = self._live_question_history[-50:]
                    self._put("live_question_done", entry)
                    self._asking_question = False
                    self._live_question_state = "ready"
            except _AnalysisCancelled:
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "idle"
            except Exception as exc:  # noqa: BLE001
                log.exception("live transcript question failed")
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "error"
                    self._live_question_error = _exception_msg(exc)
                    self._put("live_question_state", "error")
                    self._put("live_question_error", self._live_question_error)
            finally:
                with self._transcribe_state_lock:
                    self._live_question_thread = None

        self._put("live_question_error", "")
        self._put("live_question_progress", (0, 0))
        self._put("live_question_state", "running")
        thread = threading.Thread(target=worker, name="live-question", daemon=True)
        self._live_question_thread = thread
        thread.start()
        return {"ok": True}

    def cancel_live_question(self) -> dict:
        """Cancel an in-flight live-draft question; the drawer resets at once."""
        with self._transcribe_state_lock:
            active = self._live_question_state == "running"
            if active:
                self._asking_question = False
                self._live_question_state = "idle"
                self._live_question_error = ""
                self._live_question_thread = None
            self._live_question_cancel.set()
        if active:
            self._put("live_question_state", "idle")
            self._put("live_question_reset", None)
        return {"ok": True}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_question.py tests/test_live_worker.py -v`
Expected: new tests PASS; existing live-worker tests still PASS (they use `getattr`-free attrs; the new fields are only touched by `_start_live_worker`, which existing tests may call — if an existing fixture lacks `_live_question_state`, use `getattr(self, "_live_question_state", "idle")` style reads only where needed, or set the three fields in that test's fixture).

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_live_question.py
git commit -m "feat: ask a question about the live draft transcript while recording"
```

---

### Task 4: Carry live questions into the workspace Questions tab

**Files:**
- Modify: `gui/web_api.py` — new `_adopt_live_questions` helper; call it in `_start_transcription`
- Test: `tests/test_live_question.py` (append)

**Interfaces:**
- Consumes: `_live_question_history` from Task 3.
- Produces: `_adopt_live_questions() -> None` — moves the live thread into `_question_history` and emits `question_restore`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_live_question.py`:

```python
def test_adopt_live_questions_moves_thread_into_workspace(monkeypatch):
    api = _make_api(monkeypatch)
    live_entry = {"question": "Сроки?", "answer": {"answer": "Пятница"},
                  "draft": True}
    api._live_question_history = [live_entry]
    api._question_history = []

    api._adopt_live_questions()
    events = api.poll()

    assert api._question_history == [live_entry]
    assert api._live_question_history == []
    restore = next(e for e in events if e["kind"] == "question_restore")
    assert restore["payload"] == [live_entry]


def test_adopt_live_questions_noop_without_live_history(monkeypatch):
    api = _make_api(monkeypatch)
    api._live_question_history = []

    api._adopt_live_questions()

    assert api._question_history == []
    assert not any(
        e["kind"] == "question_restore" for e in list(api._events.queue)
    )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_question.py -k adopt -v`
Expected: FAIL — `AttributeError: 'WebApi' object has no attribute '_adopt_live_questions'`.

- [ ] **Step 3: Implement in `gui/web_api.py`**

Add the helper right after `_finish_question` (before `ask_transcript`):

```python
    def _adopt_live_questions(self) -> None:
        """Move questions asked during the just-ended recording into the workspace.

        Called from ``_start_transcription`` after ``_begin_transcription`` has
        reset the workspace history. Entries keep their ``draft: True`` mark so
        the UI can label them as answered against the live draft. A copy is also
        emitted as ``question_restore`` so the Questions tab shows the thread
        even before the final transcript finishes.
        """
        live_questions = list(getattr(self, "_live_question_history", []))
        if not live_questions:
            return
        with self._transcribe_state_lock:
            self._question_history = list(live_questions)
            self._put("question_restore", list(live_questions))
        self._live_question_history = []
```

In `_start_transcription`, immediately after `self._loaded_stem = None` (and before the `with self._gen_lock:` block):

```python
        # Questions asked during the recording (live drawer) become the
        # workspace thread: the auto-save below writes them into .qa.json.
        self._adopt_live_questions()
```

(`question_restore` is already in `_TRANSCRIPTION_CONTROL_EVENTS`, so the queue-clear just above cannot drop it, and it is queued after `_begin_transcription`'s `question_reset`, so the restore wins.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_question.py -k adopt tests/test_live_worker.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_live_question.py
git commit -m "feat: keep live-draft questions in the meeting Questions tab after Stop"
```

---

### Task 5: Frontend stores, bridge events, and recorder API

**Files:**
- Modify: `frontend/src/lib/store.js` (new stores + reset in `resetRecordingUi`), `frontend/src/lib/bridge.js` (new `live_question_*` cases + fake-API `has_qa`), `frontend/src/lib/recorder.js` (`askLiveQuestion`, `cancelLiveQuestion`)
- Test: create `frontend/tests/live-qa.test.mjs`

**Interfaces:**
- Consumes: bridge events from Task 3: `live_question_state`, `live_question_error`, `live_question_progress`, `live_question_done`, `live_question_reset`; backend methods `ask_live_question(question)`, `cancel_live_question()`.
- Produces:
  - Stores: `liveQuestionState` (writable, default `'idle'`), `liveQuestionError` (default `''`), `liveQuestionProgress` (default `[0, 0]`), `liveQuestionHistory` (default `[]`).
  - `askLiveQuestion(question) -> Promise<boolean>` (true on `ok`), `cancelLiveQuestion()`.

- [ ] **Step 1: Write the failing test**

Create `frontend/tests/live-qa.test.mjs`:

```js
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  liveQuestionState, liveQuestionError, liveQuestionProgress, liveQuestionHistory,
} = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

describe('live question events', () => {
  test('live_question_state sets the drawer state', () => {
    applyEvent({ kind: 'live_question_state', payload: 'running' });
    assert.equal(get(liveQuestionState), 'running');
  });

  test('live_question_done appends an entry and marks ready', () => {
    applyEvent({
      kind: 'live_question_done',
      payload: { question: 'Сроки?', answer: { answer: 'Пятница' }, draft: true },
    });
    assert.equal(get(liveQuestionState), 'ready');
    assert.equal(get(liveQuestionHistory).length, 1);
    assert.equal(get(liveQuestionHistory)[0].question, 'Сроки?');
    assert.equal(get(liveQuestionHistory)[0].draft, true);
  });

  test('live_question_reset clears the thread', () => {
    applyEvent({ kind: 'live_question_reset', payload: null });
    assert.deepEqual(get(liveQuestionHistory), []);
    assert.equal(get(liveQuestionState), 'idle');
    assert.equal(get(liveQuestionError), '');
  });

  test('live_question_progress stores the [done, total] pair', () => {
    applyEvent({ kind: 'live_question_progress', payload: [1, 3] });
    assert.deepEqual(get(liveQuestionProgress), [1, 3]);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test frontend/tests/live-qa.test.mjs`
Expected: FAIL — `liveQuestionState` is undefined.

- [ ] **Step 3: Implement**

(a) `frontend/src/lib/store.js` — after the `liveState` store definition add:

```js
// Live-draft Q&A: asking Ишка a question about the transcript while recording.
// Backend mirrors the workspace question contract but scoped to the drawer.
export const liveQuestionState = writable('idle');
export const liveQuestionError = writable('');
export const liveQuestionProgress = writable([0, 0]);
export const liveQuestionHistory = writable([]);
```

In `resetRecordingUi()` (the big reset, near `liveState.set({ phase: 'streaming', at: 0 })`) add:

```js
  liveQuestionState.set('idle');
  liveQuestionError.set('');
  liveQuestionProgress.set([0, 0]);
  liveQuestionHistory.set([]);
```

(b) `frontend/src/lib/bridge.js` — import the new stores (extend the import from `store.js`), then add cases inside the event `switch` (next to the `question_*` cases):

```js
    case 'live_question_state':
      liveQuestionState.set(ev.payload);
      break;
    case 'live_question_error':
      liveQuestionError.set(ev.payload);
      break;
    case 'live_question_progress':
      liveQuestionProgress.set(ev.payload || [0, 0]);
      break;
    case 'live_question_done':
      liveQuestionHistory.update((items) => [...items, ev.payload].slice(-50));
      liveQuestionState.set('ready');
      liveQuestionError.set('');
      break;
    case 'live_question_reset':
      liveQuestionHistory.set([]);
      liveQuestionState.set('idle');
      liveQuestionError.set('');
      break;
```

Also add `has_qa: false` to the two plain-browser fake meeting objects in the dev fake API (~lines 127 and 136) so dev-mode history shapes stay in sync.

(c) `frontend/src/lib/recorder.js` — next to `askQuestion` add:

```js
export async function askLiveQuestion(question) {
  const r = await call('ask_live_question', question);
  if (!r.ok) {
    showToast(r.error, 'error');
    return false;
  }
  return true;
}

export function cancelLiveQuestion() { call('cancel_live_question'); }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test frontend/tests/live-qa.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/store.js frontend/src/lib/bridge.js frontend/src/lib/recorder.js frontend/tests/live-qa.test.mjs
git commit -m "feat: frontend stores and bridge events for live-draft Q&A"
```

---

### Task 6: LivePanel composer and Q&A thread (Granola-style drawer chat)

**Files:**
- Modify: `frontend/src/components/LivePanel.svelte`; all 15 locale files under `frontend/src/lib/i18n/locales/`
- Test: `frontend/tests/i18n.test.mjs` (parity check)

**Interfaces:**
- Consumes: `askLiveQuestion`, `cancelLiveQuestion` (Task 5); stores `liveQuestionState/Error/Progress/History` (Task 5); helpers `speakerLabel`, `itemTimestamp` (from `../lib/meeting.js`), `displayModel` (from `../lib/format.js`).
- Produces: composer pinned at the bottom of the live drawer; question/answer cards inside the same scrollable `.live-list`; evidence buttons scroll to and highlight the matching transcript line.

- [ ] **Step 1: Write the failing tests (i18n parity gate)**

The project's `frontend/tests/i18n.test.mjs` fails automatically if any locale lacks a key that another has. Add the new keys to **en.js first** (Step 3), then run the parity test to see it fail for the other 14 locales before translating them.

- [ ] **Step 2: Run the parity test to verify it fails**

Run: `node --test frontend/tests/i18n.test.mjs`
Expected after en.js is updated: FAIL — missing `live.askPlaceholder` etc. in the other locales. (Before en.js is updated this task's test step is skipped; the parity failure is the signal.)

- [ ] **Step 3: Implement**

(a) `frontend/src/components/LivePanel.svelte`:

Replace the script block additions — extend imports:

```svelte
  import { afterUpdate, onMount, onDestroy } from 'svelte';
  import { ArrowUp, Clock3, Copy, Loader2, MessageCircle, X } from 'lucide-svelte';
  import {
    liveTranscript, liveActive, settings, liveThemName, transcriptionStage, liveState,
    liveQuestionState, liveQuestionError, liveQuestionProgress, liveQuestionHistory,
  } from '../lib/store.js';
  import { askLiveQuestion, cancelLiveQuestion } from '../lib/recorder.js';
  import { itemTimestamp } from '../lib/meeting.js';
  import { displayModel } from '../lib/format.js';
```

Add component state and handlers after the existing `copyLive` function:

```svelte
  let qaText = '';
  let lastSubmitted = '';
  let lastQaCount = 0;
  $: liveAsking = $liveQuestionState === 'running';

  async function submitLiveQuestion() {
    const clean = qaText.trim();
    if (!clean || liveAsking) return;
    lastSubmitted = clean;
    if (await askLiveQuestion(clean)) qaText = '';
  }

  function qaKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submitLiveQuestion();
    }
  }

  function focusEvidence(timestamp) {
    const t = parseFloat(String(timestamp || '').replace(/[\[\]]/g, ''));
    if (!Number.isFinite(t) || !listEl) return;
    const lines = listEl.querySelectorAll('.line[data-start]');
    for (const el of lines) {
      const start = parseFloat(el.dataset.start || '');
      if (Math.abs(start - t) < 1.5) {
        el.scrollIntoView({ block: 'center' });
        el.classList.add('evidence-highlight');
        setTimeout(() => el.classList.remove('evidence-highlight'), 2200);
        following = false;
        return;
      }
    }
  }
```

Update the `afterUpdate` auto-follow to also track the Q&A thread (replace the existing `afterUpdate`):

```svelte
  afterUpdate(() => {
    if (visible && following && listEl &&
        ($liveTranscript.length !== lastCount || $liveQuestionHistory.length !== lastQaCount)) {
      lastCount = $liveTranscript.length;
      lastQaCount = $liveQuestionHistory.length;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });
```

Add `data-start={seg.start}` to the transcript line element:

```svelte
      {#each $liveTranscript as seg, i (i)}
        <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}" data-start={seg.start}>
```

Insert the Q&A thread inside `.live-list`, right after the `{#if $liveTranscript.length === 0 ...}` empty-state block:

```svelte
    {#if $liveQuestionHistory.length || liveAsking}
      <div class="qa-thread">
        {#each $liveQuestionHistory as item}
          <div class="qa-exchange">
            <div class="qa-question">{$t('live.askYou')}: {item.question}</div>
            <div class="qa-answer" class:not-found={item.answer.not_found}>
              <div class="qa-label"><MessageCircle size={13} />{$t('questions.answerLabel')}</div>
              <div class="qa-text">{item.answer.answer}</div>
              {#if item.answer.evidence?.length}
                <div class="qa-evidence">
                  <div class="qa-evidence-title">{$t('questions.evidenceTitle')}</div>
                  {#each item.answer.evidence as source}
                    <button class="qa-source" on:click={() => focusEvidence(source.timestamp)} title={$t('common.openInTranscript')}>
                      <span class="qa-source-time"><Clock3 size={12} />{itemTimestamp(source)}</span>
                      <span class="qa-source-text">{#if source.speaker}<strong>{speakerLabel(source, $settings.me_name, $liveThemName)}:</strong>{/if} «{source.excerpt}»</span>
                    </button>
                  {/each}
                </div>
              {/if}
              <div class="qa-model">{$t('questions.model', {
                model: displayModel(item.answer.model_name, item.answer.model, $t, 'questions.notFound'),
                parts: item.answer.parts,
              })}</div>
            </div>
          </div>
        {/each}
        {#if liveAsking}
          <div class="qa-exchange">
            <div class="qa-question">{$t('live.askYou')}: {lastSubmitted}</div>
            <div class="qa-answer">
              <div class="qa-label">{$t('questions.searching')}</div>
              <div class="typing"><span></span><span></span><span></span></div>
              {#if $liveQuestionProgress[1]}<div class="qa-progress">{$t('questions.processed', { done: $liveQuestionProgress[0], total: $liveQuestionProgress[1] })}</div>{/if}
              <button class="btn btn-danger btn-sm" on:click={cancelLiveQuestion}><X size={13} />{$t('questions.cancel')}</button>
            </div>
          </div>
        {/if}
      </div>
    {/if}
```

Add the composer after the closing `</div>` of `.live-list` (still inside `.live-drawer`):

```svelte
    <div class="qa-composer">
      <textarea
        bind:value={qaText}
        on:keydown={qaKeydown}
        maxlength="2000"
        rows="1"
        placeholder={$t('live.askPlaceholder')}
        disabled={liveAsking}
      ></textarea>
      <button class="btn btn-primary qa-send" on:click={submitLiveQuestion} disabled={liveAsking || !qaText.trim()} aria-label={$t('questions.send')}><ArrowUp size={16} /></button>
    </div>
    <div class="qa-hint">{$t('live.askHint')}</div>
```

Append styles (after the existing `.live-empty` rule):

```css
  .line.evidence-highlight { background: rgba(var(--accent-rgb), 0.16); border-radius: var(--radius-sm); }
  .qa-thread { margin-top: 14px; padding-top: 12px; border-top: 1px dashed var(--border); display: flex; flex-direction: column; gap: 12px; }
  .qa-exchange { display: flex; flex-direction: column; gap: 6px; }
  .qa-question { align-self: flex-end; max-width: 88%; padding: 7px 10px; border-radius: var(--radius-md) var(--radius-md) 3px var(--radius-md); background: var(--accent); color: var(--on-accent); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .qa-answer { max-width: 92%; padding: 10px; border: 1px solid var(--border); border-radius: var(--radius-sm) 12px 12px 12px; background: var(--bg-elev-2); }
  .qa-answer.not-found .qa-text { color: var(--text-dim); }
  .qa-label { display: inline-flex; align-items: center; gap: 5px; color: var(--accent-ink); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); text-transform: uppercase; letter-spacing: 0.04em; }
  .qa-text { margin-top: 6px; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .qa-evidence { margin-top: 9px; padding-top: 8px; border-top: 1px solid var(--border); }
  .qa-evidence-title { margin-bottom: 5px; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .qa-source { width: 100%; margin-top: 4px; padding: 6px 8px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid transparent; border-radius: var(--radius-sm); background: var(--surface-subtle); color: var(--text); text-align: left; }
  .qa-source:hover { border-color: rgba(var(--accent-rgb), 0.35); background: rgba(var(--accent-rgb), 0.08); }
  .qa-source-time { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-ink); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .qa-source-text { min-width: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .qa-source-text strong { color: var(--text); }
  .qa-model { margin-top: 8px; color: var(--text-dim); font-size: var(--font-size-micro); }
  .typing { height: 22px; display: flex; align-items: center; gap: 4px; }
  .typing span { width: 6px; height: 6px; border-radius: 50%; background: var(--text-dim); animation: typing 1s infinite ease-in-out; }
  .typing span:nth-child(2) { animation-delay: 0.15s; }
  .typing span:nth-child(3) { animation-delay: 0.3s; }
  .qa-progress { color: var(--text-dim); font-size: var(--font-size-caption); }
  .qa-composer { display: flex; align-items: flex-end; gap: 7px; padding: 7px 7px 7px 11px; border-top: 1px solid var(--border); background: var(--bg-elev-2); }
  .qa-composer textarea { min-height: 32px; max-height: 84px; flex: 1; resize: none; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .qa-composer textarea:focus { outline: none; }
  .qa-send { width: 32px; height: 32px; flex: 0 0 32px; display: grid; place-items: center; }
  .qa-send:disabled { opacity: 0.42; cursor: default; }
  .qa-hint { padding: 0 12px 7px; color: var(--text-dim); font-size: var(--font-size-caption); text-align: right; }
  @keyframes typing { 0%, 60%, 100% { transform: translateY(0); opacity: 0.45; } 30% { transform: translateY(-3px); opacity: 1; } }
```

(b) i18n — add these six keys to **all 15** files (place `live.*` after the existing `live.empty`; `questions.draftBadge` after `questions.model`; `history.hasQa` after `history.hasSummary`; `error.liveNotRecording` after `error.stopRecordingFirst`):

| key | en | ru | uk | de | es | fr | pt | it | pl | zh | ja | ko | tr | vi | id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `live.askPlaceholder` | Ask about the draft… | Спросите о черновике… | Запитайте про чернетку… | Fragen Sie zum Entwurf… | Pregunte sobre el borrador… | Posez une question sur le brouillon… | Pergunte sobre o rascunho… | Chiedi sulla bozza… | Zapytaj o wersję roboczą… | 询问草稿内容… | 下書きについて質問… | 초안에 대해 질문… | Taslak hakkında sorun… | Hỏi về bản nháp… | Tanyakan tentang draf… |
| `live.askHint` | Draft — recognition may contain errors | Черновик — распознавание может содержать ошибки | Чернетка — розпізнавання може містити помилки | Entwurf — die Erkennung kann Fehler enthalten | Borrador: el reconocimiento puede contener errores | Brouillon — la reconnaissance peut contenir des erreurs | Rascunho — o reconhecimento pode conter erros | Bozza: il riconoscimento può contenere errori | Wersja robocza — rozpoznawanie może zawierać błędy | 草稿——识别可能包含错误 | 下書き — 認識に誤りが含まれる場合があります | 초안 — 인식에 오류가 있을 수 있습니다 | Taslak — tanıma hatalar içerebilir | Bản nháp — nhận dạng có thể chứa lỗi | Draf — pengenalan dapat mengandung kesalahan |
| `live.askYou` | You | Вы | Ви | Sie | Usted | Vous | Você | Lei | Ty | 您 | あなた | 나 | Siz | Bạn | Anda |
| `questions.draftBadge` | Answered from the live draft | Ответ по черновику | Відповідь по чернетці | Aus dem Entwurf beantwortet | Respondido desde el borrador | Répondu depuis le brouillon | Respondido a partir do rascunho | Risposto dalla bozza | Odpowiedź z wersji roboczej | 根据草稿回答 | 下書きから回答 | 초안을 기반으로 답변 | Taslaktan yanıtlandı | Trả lời từ bản nháp | Dijawab dari draf |
| `history.hasQa` | Questions | Вопросы | Питання | Fragen | Preguntas | Questions | Perguntas | Domande | Pytania | 问题 | 質問 | 질문 | Sorular | Câu hỏi | Pertanyaan |
| `error.liveNotRecording` | Live transcription is not active. | Живая транскрипция не активна. | Живу транскрипцію не активовано. | Live-Transkription ist nicht aktiv. | La transcripción en vivo no está activa. | La transcription en direct n’est pas active. | A transcrição ao vivo não está ativa. | La trascrizione live non è attiva. | Transkrypcja na żywo nie jest aktywna. | 实时转录未激活。 | ライブ文字起こしが有効ではありません。 | 실시간 전사가 활성화되지 않았습니다. | Canlı transkripsiyon etkin değil. | Phiên âm trực tiếp không hoạt động. | Transkripsi langsung tidak aktif. |

- [ ] **Step 4: Run tests to verify they pass**

Run: `node --test frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/primitives.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/LivePanel.svelte frontend/src/lib/i18n/locales/
git commit -m "feat: ask Ишка about the live draft from the recorder drawer"
```

---

### Task 7: Draft badge in QuestionsView and Q&A badge in HistoryView

**Files:**
- Modify: `frontend/src/components/QuestionsView.svelte`, `frontend/src/components/HistoryView.svelte`
- Test: `frontend/tests/i18n.test.mjs` (keys added in Task 6 already cover `questions.draftBadge` and `history.hasQa`)

**Interfaces:**
- Consumes: entry field `draft: true` (Tasks 3–4); `list_saved_meetings` field `has_qa` (Task 1).

- [ ] **Step 1: Write the failing checks**

There is no unit test for these two components (they are covered by the i18n parity test and manual smoke). The deliverable is visual: open a saved meeting whose `.qa.json` contains a `draft: true` entry and verify the badge renders; verify a meeting with Q&A shows the "Questions" badge in history. Manual verification is the check for this task.

- [ ] **Step 2: Manual check that the badges are absent**

Current behavior: no draft badge in the Questions tab; no Q&A badge in history. (Nothing to run; proceed to implement.)

- [ ] **Step 3: Implement**

(a) `frontend/src/components/QuestionsView.svelte` — inside the answer card of the history `{#each}` (right after the opening `<div class="answer-card" class:not-found={item.answer.not_found}>`):

```svelte
            {#if item.draft}<span class="draft-badge">{$t('questions.draftBadge')}</span>{/if}
```

Add style next to `.answer-label`:

```css
  .draft-badge { display: inline-block; margin-bottom: 6px; padding: 3px 8px; border: 1px solid rgba(var(--accent-rgb), 0.4); border-radius: 999px; color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); }
```

(b) `frontend/src/components/HistoryView.svelte` — extend the lucide import with `MessageCircle`:

```svelte
    Calendar as CalendarIcon, ChevronRight, Clock3, Copy, FileText, MessageCircle, Pencil, RefreshCw, Search, Sparkles, Trash2,
```

and next to the existing `has_analysis` badge in the meeting `.meta` row:

```svelte
              {#if meeting.has_qa}<span class="summary"><MessageCircle size={12} />{$t('history.hasQa')}</span>{/if}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `node --test frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs`
Expected: PASS. Then run the full frontend suite: `node --test frontend/tests/*.test.mjs`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/QuestionsView.svelte frontend/src/components/HistoryView.svelte
git commit -m "feat: badge live-draft answers in Questions tab and Q&A meetings in history"
```

---

### Task 8: Docs and release notes

**Files:**
- Modify: `ARCHITECTURE.md`, `README.md`, `UNHANDLED_USE_CASES.md`, `release-notes.md`

**Interfaces:**
- Consumes: everything from Tasks 1–7.

- [ ] **Step 1: Write the documentation**

(a) `ARCHITECTURE.md` — in the "Meeting analysis & Q&A" / threading section (around the sentence "Q&A uses the transcript as its only factual source… keeps up to 50 UI entries"), append:

```markdown
Live-draft Q&A: while a Call/Online recording is live, the drawer composer
snapshots `_live_segments` and answers through the same transport; entries are
marked `draft: true` and published as `live_question_*` events. At Stop,
`_start_transcription` adopts the live thread into the workspace question
history (`_adopt_live_questions`), so it appears in the Questions tab and is
persisted. Q&A chat is persisted with the meeting as `<stem>.qa.json`
(`output.write_qa_history` / `load_qa_history`), restored on load via the
`question_restore` event, and deleted with the meeting; unlike analysis it
survives transcript content changes because it is a chat log. History lists
`has_qa` alongside `has_analysis`.
```

(b) `README.md` — in the feature bullet list, after the "Ask your meeting." bullet, add:

```markdown
- **Ask during the call.** While live transcription is running, ask a question
  about the draft right from the recorder drawer; the answer stays in the
  meeting's Questions tab, and the whole Q&A chat is saved with the meeting
  like the summary.
```

(c) `UNHANDLED_USE_CASES.md` — replace the "### 3.5. История Q&A не сохраняется" block with:

```markdown
### 3.5. ~~История Q&A не сохраняется~~ (исправлено)
- **Что сейчас:** Q&A-чат сохраняется рядом со встречей как `<stem>.qa.json`
  и восстанавливается при открытии; вопросы, заданные по живому черновику,
  попадают во вкладку «Вопросы» после Stop.
- **Тяжесть:** LOW.
```

(d) `release-notes.md` — add a bullet under the current in-progress release:

```markdown
- **Ask about the live draft** — ask a question about the transcript while a
  call/online recording is running; questions and answers are now saved with
  the meeting and restored in the Questions tab.
```

- [ ] **Step 2: Verify the whole backend + frontend suite**

Run: `.venv/Scripts/python.exe -m pytest tests/ -v`
Run: `node --test frontend/tests/*.test.mjs`
Expected: all PASS (634 backend + 12 frontend files).

- [ ] **Step 3: Review the staged diff**

Run: `git status` and `git diff --stat`
Expected: only the files listed in Tasks 1–8 are modified; the pre-existing in-flight transcription-cancel changes remain uncommitted and untouched.

- [ ] **Step 4: Commit**

```bash
git add ARCHITECTURE.md README.md UNHANDLED_USE_CASES.md release-notes.md
git commit -m "docs: live draft Q&A and Q&A persistence"
```

---

## Self-Review

**Spec coverage:**
- "Ask a question about the draft transcript while live mode is running" → Task 3 (backend) + Task 6 (drawer composer) + Task 5 (bridge/stores).
- "Field at the very bottom of the live transcript block; expands with the answer; scrollable, like Granola" → Task 6 (composer pinned at the bottom, single shared scroll `.live-list`, auto-follow, evidence scroll-to-line).
- "The question must be saved in the Questions tab (currently answers are not saved at all, like the summary should be)" → Task 4 (adopt into workspace tab) + Task 1/2 (`.qa.json` sidecar written/restored) + Task 7 (draft badge + `has_qa` badge).
- i18n across 15 locales → Task 6 (all six keys × 15 locales, parity test).
- No gaps found.

**Placeholder scan:** every code step contains real code; translations are provided for all 15 locales; no "TBD"/"implement later".

**Type/signature consistency:**
- `write_qa_history` / `load_qa_history` signatures identical in Task 1 and Task 2 wrappers.
- `_live_question_state`, `_live_question_error`, `_live_question_history`, `_live_question_cancel`, `_live_gen` names used identically in Tasks 3–4.
- Bridge event names (`live_question_state/error/progress/done/reset`) match between Task 3 (backend `_put`) and Task 5 (frontend `applyEvent`).
- Stores `liveQuestionState/Error/Progress/History` match Task 5 tests and Task 6 imports.
- i18n keys `live.askPlaceholder`, `live.askHint`, `live.askYou`, `questions.draftBadge`, `history.hasQa`, `error.liveNotRecording` used identically in Tasks 3, 6, 7.
- `draft: true` entry flag defined in Task 3, adopted in Task 4, rendered in Task 7.
- `has_qa` produced by `list_saved_meetings` (Task 1), consumed by HistoryView (Task 7) and the dev fake API (Task 5).

One deliberate deviation: `load_meeting` reads `loaded.get("qa_history", [])` (not `loaded["qa_history"]`) so the existing test fakes that monkeypatch `load_saved_meeting` without that key do not break.
