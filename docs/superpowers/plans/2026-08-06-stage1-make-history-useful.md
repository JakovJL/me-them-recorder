# Stage 1 — Make History Useful: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable reliable auto-save with draft fallback, fix metadata search, add Markdown export, and add global recording hotkeys.

**Architecture:** All changes are in the existing Python backend (`output.py`, `settings.py`, `gui/web_api.py`, new `hotkey.py`) and Svelte frontend (`HistoryView.svelte`, `MeetingWorkspace.svelte`, `TranscriptView.svelte`, `SettingsDialog.svelte`, i18n locales). No new dependencies. No database. No restructuring of existing files beyond targeted additions.

**Tech Stack:** Python 3.12, Svelte 5, pywebview, pystray, WinAPI ctypes, pytest

## Global Constraints

- Version: `config.APP_VERSION` is the single source of truth. Bump per SemVer rules in AGENTS.md.
- Platform: Windows 11. `ctypes.windll.user32` is safe to use directly.
- Tests: pytest, existing patterns in `tests/`. Use `conftest.ImmediateThread` and `_api_with_initial_state` helpers.
- i18n: All user-facing strings go into all 15 locale files (`frontend/src/lib/i18n/locales/*.js`). English is the fallback. Russian is the primary user language.
- Settings field names are stable JSON keys — new fields need defaults so old `settings.json` files load.
- File sandbox: file tools (`read`, `write`, `edit`) cannot access `D:\PROGS\proj\me-them-recorder\` directly. Use `exec` for all file reads/writes in that directory.

---

## File Structure

**Backend (Python):**
- `settings.py` — add `auto_save_transcript` default flip, two new hotkey fields
- `output.py` — draft support in `write_json`/`write_text`/`write_both`, `speakers` in `list_saved_meetings`, `.export.md` in `delete_saved_meetings`, new `export_markdown` function
- `gui/web_api.py` — draft auto-save logic in `_auto_save_transcript`, new `export_meeting` method, hotkey wiring to `start_recording`/`stop_recording`
- `hotkey.py` (new) — WinAPI `RegisterHotKey` registration and message loop
- `gui/host.py` — start hotkey listener, pass callbacks
- `gui/tray.py` — tooltip status updates
- `config.py` — version bump

**Frontend (Svelte):**
- `frontend/src/components/HistoryView.svelte` — extended filter logic
- `frontend/src/components/MeetingWorkspace.svelte` — export button
- `frontend/src/components/TranscriptView.svelte` — draft badge
- `frontend/src/components/SettingsDialog.svelte` — hotkey input fields
- `frontend/src/lib/store.js` — new `draftSaved` store, hotkey settings
- `frontend/src/lib/i18n/locales/*.js` — 15 files, new keys
- `frontend/src/lib/bridge.js` — dev API defaults for new fields

**Tests:**
- `tests/test_output_draft.py` (new) — draft writing, speakers field, export markdown
- `tests/test_web_api_misc.py` — extend with export_meeting tests
- `tests/test_hotkey.py` (new) — hotkey registration logic

---

## Task 1: Enable auto-save by default

**Files:**
- Modify: `settings.py` (line with `auto_save_transcript: bool = False`)
- Modify: `frontend/src/lib/store.js` (default `auto_save_transcript: false`)
- Modify: `frontend/src/lib/bridge.js` (dev API default `auto_save_transcript: false`)
- Test: `tests/test_web_api_misc.py`

**Interfaces:**
- Produces: `Settings.auto_save_transcript` defaults to `True`. Frontend store default matches.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_web_api_misc.py — add to existing file
def test_auto_save_transcript_defaults_true():
    from settings import Settings
    s = Settings()
    assert s.auto_save_transcript is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_web_api_misc.py::test_auto_save_transcript_defaults_true -v`
Expected: FAIL — `assert False is True`

- [ ] **Step 3: Change the default in settings.py**

In `settings.py`, change `auto_save_transcript: bool = False` to `auto_save_transcript: bool = True`.

- [ ] **Step 4: Update frontend defaults**

In `frontend/src/lib/store.js`, change `auto_save_transcript: false` to `auto_save_transcript: true`.
In `frontend/src/lib/bridge.js`, in `installDevApi()` state object, change `auto_save_transcript: false` to `auto_save_transcript: true`.

- [ ] **Step 5: Run test to verify it passes**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_web_api_misc.py::test_auto_save_transcript_defaults_true -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add settings.py frontend/src/lib/store.js frontend/src/lib/bridge.js tests/test_web_api_misc.py
git commit -m "feat: enable auto_save_transcript by default"
```

---

## Task 2: Draft support in output.py

**Files:**
- Modify: `output.py` — `write_json`, `write_text`, `write_both`, `_segments_from_payload`, `load_saved_meeting`
- Create: `tests/test_output_draft.py`
- Test: `tests/test_output_draft.py`

**Interfaces:**
- Produces: `write_both(segments, stem, out_dir, wav_paths, delete_wav, draft=False)` — when `draft=True`, JSON gets `{"draft": true, "segments": [...]}` wrapper, `.txt` gets `[DRAFT]` prefix on first line.
- Produces: `load_saved_meeting` returns `"draft": bool` field.

- [ ] **Step 1: Write failing tests for draft JSON schema**

```python
# tests/test_output_draft.py
"""Tests for draft transcript saving and speakers field in list_saved_meetings."""
import json
from pathlib import Path

import pytest

from output import write_both, write_json, write_text, load_saved_meeting, list_saved_meetings
from transcribe.types import Segment


def _seg(start=0.0, end=1.0, text="hello", speaker="me", speaker_name=None, confidence=None):
    return Segment(start=start, end=end, text=text, speaker=speaker,
                   speaker_name=speaker_name, confidence=confidence)


def test_write_both_draft_adds_draft_flag_to_json(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    paths = write_both(segments, stem="test_draft", out_dir=tmp_path, draft=True)
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["draft"] is True
    assert isinstance(data["segments"], list)
    assert len(data["segments"]) == 1


def test_write_both_non_draft_omits_draft_flag(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    paths = write_both(segments, stem="test_normal", out_dir=tmp_path)
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    if isinstance(data, dict):
        assert "draft" not in data or data["draft"] is False
    else:
        assert isinstance(data, list)  # legacy schema, no draft


def test_write_text_draft_prepends_marker(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    txt_path = tmp_path / "test_draft.txt"
    write_text(segments, txt_path, draft=True)
    first_line = txt_path.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("[DRAFT]")


def test_write_text_non_draft_no_marker(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    txt_path = tmp_path / "test_normal.txt"
    write_text(segments, txt_path)
    first_line = txt_path.read_text(encoding="utf-8").splitlines()[0]
    assert not first_line.startswith("[DRAFT]")


def test_load_saved_meeting_returns_draft_flag(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    write_both(segments, stem="test_load", out_dir=tmp_path, draft=True)
    loaded = load_saved_meeting("test_load", out_dir=tmp_path)
    assert loaded["draft"] is True


def test_load_saved_meeting_draft_false_for_normal(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    write_both(segments, stem="test_load_normal", out_dir=tmp_path)
    loaded = load_saved_meeting("test_load_normal", out_dir=tmp_path)
    assert loaded["draft"] is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py -v`
Expected: FAIL — `write_both() got an unexpected keyword argument 'draft'`

- [ ] **Step 3: Update write_json to support draft schema**

In `output.py`, replace `write_json`:

```python
def write_json(segments: Iterable[Segment], path: Path, *, draft: bool = False) -> Path:
    """Write the machine-readable transcript with the fixed schema.

    Non-draft (legacy/default): a JSON array of segment objects.
    Draft: a JSON object with ``"draft": true`` and ``"segments": [...]``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "start": float(seg.start),
            "end": float(seg.end),
            "speaker": seg.speaker or "unknown",
            "speaker_name": seg.speaker_name,
            "text": seg.text,
            "confidence": (None if seg.confidence is None else float(seg.confidence)),
        }
        for seg in segments
    ]
    if draft:
        wrapper = {"draft": True, "segments": payload}
        path.write_text(
            json.dumps(wrapper, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    else:
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    log.info("output: wrote %s (%d segments, draft=%s)", path, len(payload), draft)
    return path
```

- [ ] **Step 4: Update write_text to support draft marker**

In `output.py`, replace `write_text`:

```python
def write_text(segments: Iterable[Segment], path: Path, *, draft: bool = False) -> Path:
    """Write the human-readable me/them transcript.

    Format:
      [DRAFT] [00:00:03] Alice: Привет, как дела?    (when draft=True, first line only)
      [00:00:03] Alice: Привет, как дела?
      [00:00:07] Bob:   Хорошо, спасибо.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for i, seg in enumerate(segments):
        label = seg.speaker_name or seg.speaker or "unknown"
        prefix = "[DRAFT] " if (draft and i == 0) else ""
        lines.append(f"{prefix}{_hhmmss(seg.start)} {label}: {seg.text}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    log.info("output: wrote %s (%d lines, draft=%s)", path, len(lines), draft)
    return path
```

- [ ] **Step 5: Update write_both to pass draft through**

In `output.py`, replace `write_both`:

```python
def write_both(
    segments: list[Segment],
    stem: str,
    out_dir: Path = OUTPUT_DIR,
    wav_paths: dict[str, Path] | None = None,
    delete_wav: bool = False,
    *,
    draft: bool = False,
) -> dict[str, Path]:
    """Write .txt + .json and optionally delete the source audio.

    Returns a dict {"txt": ..., "json": ...} (source audio is removed only
    AFTER both writes succeed, so a write failure never loses the audio).
    """
    txt_path = out_dir / f"{stem}.txt"
    json_path = out_dir / f"{stem}.json"
    write_text(segments, txt_path, draft=draft)
    write_json(segments, json_path, draft=draft)

    if delete_wav and wav_paths:
        for label, wav in wav_paths.items():
            try:
                wav.unlink()
                log.info("output: deleted source audio %s (%s)", wav, label)
            except OSError as exc:
                log.warning("output: couldn't delete %s: %s", wav, exc)
    return {"txt": txt_path, "json": json_path}
```

- [ ] **Step 6: Update _segments_from_payload for draft wrapper**

In `output.py`, update `_segments_from_payload` — add at the top of the function body:

```python
    if isinstance(payload, dict) and "segments" in payload:
        # Draft wrapper: {"draft": true, "segments": [...]}
        payload = payload["segments"]
```

- [ ] **Step 7: Update load_saved_meeting to detect draft**

In `output.py`, in `load_saved_meeting`, after parsing raw JSON, add:

```python
    is_draft = isinstance(raw, dict) and raw.get("draft") is True
    segments = _segments_from_payload(raw)
```

And in the return dict, add `"draft": is_draft,`.

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py -v`
Expected: all PASS

- [ ] **Step 9: Run existing tests for regression**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/ -v --tb=short`
Expected: all PASS

- [ ] **Step 10: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add output.py tests/test_output_draft.py
git commit -m "feat: draft transcript support in output.py"
```

---

## Task 3: Draft auto-save logic in web_api.py

**Files:**
- Modify: `gui/web_api.py` — add `_auto_save_draft` method, wire into failure path
- Modify: `frontend/src/lib/i18n/locales/en.js`, `ru.js` (+ 13 others)
- Test: `tests/test_web_api_misc.py`

**Interfaces:**
- Consumes: `write_both(..., draft=True)` from Task 2.
- Produces: `_auto_save_draft(put)` method that saves live draft segments as draft.

- [ ] **Step 1: Write failing test for draft auto-save**

```python
# tests/test_web_api_misc.py — add
def test_auto_save_draft_saves_live_segments(monkeypatch, tmp_path):
    """When final transcription fails and live segments exist, save them as draft."""
    import config
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)

    from gui.web_api import WebApi, _msg
    from settings import Settings
    from transcribe.types import Segment
    import queue

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.settings.delete_wav_after = False
    api._events = queue.Queue()
    api._last_segments = [Segment(0, 5, "Hello", "me", "Я")]
    api._last_stem = "test_draft_meeting"
    api._last_wavs = {}
    api._last_transcript_is_draft = True
    api._them_name = ""
    api._meeting_history = lambda: []

    api._auto_save_draft(put=lambda kind, payload: None)

    import json
    json_path = tmp_path / "test_draft_meeting.json"
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["draft"] is True


def test_auto_save_draft_no_segments_does_nothing(monkeypatch, tmp_path):
    """When no segments exist, do not save anything."""
    import config
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)

    from gui.web_api import WebApi
    from settings import Settings
    import queue

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._last_segments = []
    api._last_stem = "test_empty"
    api._last_wavs = {}

    api._auto_save_draft(put=lambda kind, payload: None)

    assert not (tmp_path / "test_empty.json").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_web_api_misc.py::test_auto_save_draft_saves_live_segments -v`
Expected: FAIL — `AttributeError: 'WebApi' object has no attribute '_auto_save_draft'`

- [ ] **Step 3: Add _auto_save_draft method to WebApi**

In `gui/web_api.py`, after the existing `_auto_save_transcript` method, add:

```python
    def _auto_save_draft(self, put) -> None:
        """Save live draft segments as a draft transcript after transcription failure."""
        segments = getattr(self, "_last_segments", None) or []
        if not segments:
            return
        stem = getattr(self, "_last_stem", None) or "meeting"
        wav_paths = {k: Path(v) for k, v in getattr(self, "_last_wavs", {}).items()}
        try:
            from diarize.assign import apply_display_names
            apply_display_names(
                segments,
                self.settings.me_name,
                getattr(self, "_them_name", ""),
                preserve_existing=True,
            )
            from output import write_both
            paths = write_both(
                segments, stem=stem,
                wav_paths=wav_paths,
                delete_wav=self.settings.delete_wav_after,
                draft=True,
            )
            put("status", _msg("status.draftSaved", name=paths["txt"].name))
            put("draft_saved", True)
            self._emit_meeting_history()
        except Exception as exc:  # noqa: BLE001
            log.warning("auto-save draft failed: %s", exc)
```

- [ ] **Step 4: Wire draft saving into transcription failure path**

In `gui/web_api.py`, in `_finish_transcription`, in the error/failure branch, add before the final state emit:

```python
            if getattr(self, "_last_transcript_is_draft", False) and self._last_segments:
                self._auto_save_draft(put)
```

Place this in the failure path where transcription did not succeed.

- [ ] **Step 5: Add i18n keys for draft status**

In `en.js` after `'status.savedFile'`:
```javascript
  'status.draftSaved': 'Draft saved: {{name}}',
  'status.noTranscriptToSave': 'No transcript to save',
```

In `ru.js` after `'status.savedFile'`:
```javascript
  'status.draftSaved': 'Сохранён черновик: {{name}}',
  'status.noTranscriptToSave': 'Нет транскрипта для сохранения',
```

Other 13 locales: English fallback for both keys.

- [ ] **Step 6: Run tests**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_web_api_misc.py -v --tb=short`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add gui/web_api.py frontend/src/lib/i18n/locales/*.js tests/test_web_api_misc.py
git commit -m "feat: auto-save draft on transcription failure + i18n keys"
```

---

## Task 4: Draft badge in TranscriptView

**Files:**
- Modify: `frontend/src/components/TranscriptView.svelte`
- Modify: `gui/web_api.py` — emit `transcript_draft` event in `load_meeting`
- Modify: `frontend/src/lib/bridge.js` — handle `transcript_draft` event

**Interfaces:**
- Consumes: `transcriptDraft` store (already exists in `store.js`).

- [ ] **Step 1: Add draft badge to TranscriptView**

In `frontend/src/components/TranscriptView.svelte`, in the template near the search bar, add:

```svelte
{#if $transcriptDraft}
  <span class="draft-badge" title={$t('workspace.draftTooltip')}>
    {$t('workspace.draft')}
  </span>
{/if}
```

Add CSS:
```css
.draft-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 0.75rem;
  font-weight: 600;
  background: var(--warn-bg, #f59e0b20);
  color: var(--warn-fg, #f59e0b);
  border: 1px solid var(--warn-border, #f59e0b40);
}
```

- [ ] **Step 2: Emit transcript_draft event in load_meeting**

In `gui/web_api.py`, in `load_meeting`, after `loaded = load_saved_meeting(stem)`, add:

```python
        self._put("transcript_draft", bool(loaded.get("draft", False)))
```

- [ ] **Step 3: Handle transcript_draft in bridge.js**

In `frontend/src/lib/bridge.js`, in the event handler, ensure `transcript_draft` events set the `transcriptDraft` store. If no handler exists, add:

```javascript
    case 'transcript_draft':
      transcriptDraft.set(payload);
      break;
```

- [ ] **Step 4: Add i18n keys**

`en.js`:
```javascript
  'workspace.draft': 'Draft',
  'workspace.draftTooltip': 'This transcript is a draft saved after a transcription failure. Re-run transcription for a complete version.',
```

`ru.js`:
```javascript
  'workspace.draft': 'Черновик',
  'workspace.draftTooltip': 'Этот транскрипт — черновик, сохранённый после сбоя транскрипции. Запустите транскрипцию заново для полной версии.',
```

Other 13 locales: English fallback.

- [ ] **Step 5: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add frontend/src/components/TranscriptView.svelte frontend/src/lib/bridge.js frontend/src/lib/i18n/locales/*.js gui/web_api.py
git commit -m "feat: draft badge in TranscriptView + draft event wiring"
```

---

## Task 5: Speakers field in list_saved_meetings

**Files:**
- Modify: `output.py` — `list_saved_meetings`
- Test: `tests/test_output_draft.py`

**Interfaces:**
- Produces: `list_saved_meetings()` returns dicts with `"speakers": list[str]` field.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_output_draft.py — add
def test_list_saved_meetings_includes_speakers(tmp_path):
    segments = [
        _seg(0, 5, "Hello", "me", "Я"),
        _seg(5, 10, "Hi", "them", "Маша"),
        _seg(10, 15, "Bye", "me", "Я"),
    ]
    write_both(segments, stem="test_speakers", out_dir=tmp_path)
    meetings = list_saved_meetings(out_dir=tmp_path)
    assert len(meetings) == 1
    assert "speakers" in meetings[0]
    speakers = meetings[0]["speakers"]
    assert "Я" in speakers
    assert "Маша" in speakers
    assert len(speakers) == 2  # unique only


def test_list_saved_meetings_speakers_fallback_to_role(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", None)]
    write_both(segments, stem="test_no_name", out_dir=tmp_path)
    meetings = list_saved_meetings(out_dir=tmp_path)
    assert "me" in meetings[0]["speakers"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py::test_list_saved_meetings_includes_speakers -v`
Expected: FAIL — `KeyError: 'speakers'`

- [ ] **Step 3: Update list_saved_meetings**

In `output.py`, in `list_saved_meetings`, after computing `segments` and before building the meeting dict, add speaker collection:

```python
            seen = set()
            speakers = []
            for seg in segments:
                name = seg.speaker_name or seg.speaker or "unknown"
                if name not in seen:
                    seen.add(name)
                    speakers.append(name)
```

Then add `"speakers": speakers,` to the meeting dict.

- [ ] **Step 4: Run tests**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add output.py tests/test_output_draft.py
git commit -m "feat: speakers field in list_saved_meetings"
```

---

## Task 6: Fix search filter in HistoryView

**Files:**
- Modify: `frontend/src/components/HistoryView.svelte`

**Interfaces:**
- Consumes: `speakers` field (Task 5), existing `title`, `stem`, `saved_at`, `excerpt`, `formatDateTime` helper.

- [ ] **Step 1: Replace the filter logic**

In `frontend/src/components/HistoryView.svelte`, replace:

```javascript
  $: filtered = $meetings.filter((meeting) => !query
    || meeting.stem.toLocaleLowerCase().includes(query)
    || (meeting.excerpt || '').toLocaleLowerCase().includes(query));
```

With:

```javascript
  $: filtered = $meetings.filter((meeting) => {
    if (!query) return true;
    const haystack = [
      meeting.stem || '',
      meeting.title || '',
      meeting.excerpt || '',
      meeting.saved_at || '',
      formatDateTime(meeting.saved_at, $locale),
      ...(meeting.speakers || []),
    ].join(' ').toLocaleLowerCase();
    return haystack.includes(query);
  });
```

- [ ] **Step 2: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add frontend/src/components/HistoryView.svelte
git commit -m "fix: search by title, speakers, date, and excerpt in HistoryView"
```

---

## Task 7: Markdown export — output.py

**Files:**
- Modify: `output.py` — new `export_markdown` function, `.export.md` in `delete_saved_meetings`
- Test: `tests/test_output_draft.py`

**Interfaces:**
- Produces: `export_markdown(stem, out_dir=OUTPUT_DIR) -> Path`.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_output_draft.py — add
def test_export_markdown_basic(tmp_path):
    segments = [
        _seg(0, 5, "Hello world", "me", "Я"),
        _seg(5, 10, "Hi there", "them", "Маша"),
    ]
    write_both(segments, stem="test_export", out_dir=tmp_path)
    from output import export_markdown
    md_path = export_markdown("test_export", out_dir=tmp_path)
    assert md_path.exists()
    content = md_path.read_text(encoding="utf-8")
    assert "[00:00:00]" in content
    assert "**Я:**" in content
    assert "**Маша:**" in content


def test_export_markdown_with_analysis(tmp_path):
    import json
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_export_an", out_dir=tmp_path)
    analysis = {
        "summary": "Test summary",
        "decisions": [{"text": "Decided X"}],
        "tasks": [{"text": "Do Y", "assignee": "Я", "deadline": "tomorrow"}],
        "questions": [{"text": "Why?"}],
        "chapters": [{"title": "Intro", "timestamp": 0}],
    }
    (tmp_path / "test_export_an.analysis.json").write_text(
        json.dumps(analysis, ensure_ascii=False), encoding="utf-8"
    )
    from output import export_markdown
    md_path = export_markdown("test_export_an", out_dir=tmp_path)
    content = md_path.read_text(encoding="utf-8")
    assert "## Summary" in content
    assert "Test summary" in content
    assert "## Decisions" in content
    assert "Decided X" in content
    assert "## Tasks" in content
    assert "Do Y" in content
    assert "## Key Questions" in content
    assert "Why?" in content


def test_export_markdown_omits_empty_sections(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_export_empty", out_dir=tmp_path)
    from output import export_markdown
    md_path = export_markdown("test_export_empty", out_dir=tmp_path)
    content = md_path.read_text(encoding="utf-8")
    assert "## Summary" not in content
    assert "## Decisions" not in content


def test_delete_saved_meeting_removes_export_md(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_del", out_dir=tmp_path)
    from output import export_markdown
    export_markdown("test_del", out_dir=tmp_path)
    assert (tmp_path / "test_del.export.md").exists()
    from output import delete_saved_meeting
    delete_saved_meeting("test_del", out_dir=tmp_path)
    assert not (tmp_path / "test_del.export.md").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py::test_export_markdown_basic -v`
Expected: FAIL — `ImportError: cannot import name 'export_markdown' from 'output'`

- [ ] **Step 3: Implement export_markdown in output.py**

In `output.py`, after `write_analysis`, add `export_markdown` function (see spec section 3.2 for full implementation — combines transcript with timestamps + speaker names, optional analysis sections: summary, decisions, tasks, questions, chapters; empty sections omitted).

- [ ] **Step 4: Add .export.md to delete_saved_meetings suffixes**

In `output.py`, in `delete_saved_meeting`, change suffix tuple to include `".export.md"`.

- [ ] **Step 5: Run tests**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/test_output_draft.py -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add output.py tests/test_output_draft.py
git commit -m "feat: export_markdown function + .export.md in delete suffixes"
```

---

## Task 8: Export meeting — web_api + frontend

**Files:**
- Modify: `gui/web_api.py` — new `export_meeting` method
- Modify: `frontend/src/components/MeetingWorkspace.svelte` — export button
- Modify: `frontend/src/lib/i18n/locales/*.js` — export labels

**Interfaces:**
- Produces: `WebApi.export_meeting(stem) -> {"ok": bool, "path": str}` bridge method.

- [ ] **Step 1: Add export_meeting to WebApi**

In `gui/web_api.py`, after `rename_meeting`, add:

```python
    def export_meeting(self, stem: str) -> dict:
        """Export a saved meeting as a single Markdown file."""
        try:
            from output import export_markdown
            path = export_markdown(stem)
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        return {"ok": True, "path": str(path)}
```

- [ ] **Step 2: Add export button to MeetingWorkspace**

In `frontend/src/components/MeetingWorkspace.svelte`, add an export button in the header and a handler function calling `call('export_meeting', stem)`.

- [ ] **Step 3: Add i18n keys**

`en.js`: `'workspace.export': 'Export Markdown'`, `'workspace.exportSuccess': 'Exported: {{name}}'`, `'workspace.exportFailed': 'Export failed: {{error}}'`
`ru.js`: `'workspace.export': 'Экспорт в Markdown'`, `'workspace.exportSuccess': 'Экспортировано: {{name}}'`, `'workspace.exportFailed': 'Ошибка экспорта: {{error}}'`
Other 13 locales: English fallback.

- [ ] **Step 4: Commit**

```bash
cd D:\PROGS\proj\me-them-recorder
git add gui/web_api.py frontend/src/components/MeetingWorkspace.svelte frontend/src/lib/i18n/locales/*.js
git commit -m "feat: Markdown export button in MeetingWorkspace"
```

---

## Task 9: Hotkey settings fields

**Files:**
- Modify: `settings.py` — two new fields
- Modify: `frontend/src/lib/store.js` — defaults
- Modify: `frontend/src/lib/bridge.js` — dev API defaults
- Test: `tests/test_web_api_misc.py`

**Interfaces:**
- Produces: `Settings.global_hotkey_start: str = "alt+r"`, `Settings.global_hotkey_stop: str = "alt+s"`.

- [ ] **Step 1: Write failing test**

```python
# tests/test_web_api_misc.py — add
def test_hotkey_defaults():
    from settings import Settings
    s = Settings()
    assert s.global_hotkey_start == "alt+r"
    assert s.global_hotkey_stop == "alt+s"
```

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL — `AttributeError`

- [ ] **Step 3: Add fields to Settings**

In `settings.py`, after `live_chunk_seconds`, add:
```python
    global_hotkey_start: str = "alt+r"
    global_hotkey_stop: str = "alt+s"
```

Add validation in the merge/validate method:
```python
        if not isinstance(merged.get("global_hotkey_start"), str):
            merged["global_hotkey_start"] = "alt+r"
        if not isinstance(merged.get("global_hotkey_stop"), str):
            merged["global_hotkey_stop"] = "alt+s"
```

- [ ] **Step 4: Update frontend defaults**

In `store.js` and `bridge.js`, add `global_hotkey_start: 'alt+r'` and `global_hotkey_stop: 'alt+s'`.

- [ ] **Step 5: Run test**

Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add settings.py frontend/src/lib/store.js frontend/src/lib/bridge.js tests/test_web_api_misc.py
git commit -m "feat: global_hotkey_start/stop settings fields"
```

---

## Task 10: Hotkey registration module

**Files:**
- Create: `hotkey.py`
- Create: `tests/test_hotkey.py`

**Interfaces:**
- Produces: `HotkeyManager(callbacks, hotkeys)` with `.start()`, `.stop()`, `.reregister(hotkeys)`, `.registered` property.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_hotkey.py
def test_hotkey_manager_can_be_imported():
    from hotkey import HotkeyManager
    assert HotkeyManager is not None

def test_hotkey_manager_empty_hotkeys_does_not_register():
    from hotkey import HotkeyManager
    mgr = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "", "stop": ""},
    )
    assert mgr.registered == set()

def test_hotkey_manager_parse_hotkey():
    from hotkey import HotkeyManager
    mgr = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "alt+r", "stop": "alt+s"},
    )
    mods_start, vk_start = mgr._parse("alt+r")
    assert mods_start is not None
    assert vk_start is not None
```

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement hotkey.py**

Create `hotkey.py` with `HotkeyManager` class using WinAPI `RegisterHotKey`/`UnregisterHotKey`, hidden message-only window, and `GetMessageW` loop. See spec section 4 for full implementation.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add hotkey.py tests/test_hotkey.py
git commit -m "feat: HotkeyManager — WinAPI global hotkey registration"
```

---

## Task 11: Wire hotkeys into app + tray tooltip

**Files:**
- Modify: `gui/host.py` — start/stop HotkeyManager
- Modify: `gui/web_api.py` — `set_global_hotkey_start`/`set_global_hotkey_stop`, tray tooltip
- Modify: `gui/tray.py` — `update_tooltip` method
- Modify: `frontend/src/components/SettingsDialog.svelte` — hotkey input fields
- Modify: `frontend/src/App.svelte` — hotkey event listeners
- Modify: `frontend/src/lib/i18n/locales/*.js` — labels

- [ ] **Step 1: Add tray tooltip update method**

In `gui/tray.py`, add `update_tooltip(self, text: str)` to `TrayController`.

- [ ] **Step 2: Add hotkey setter methods to WebApi**

In `gui/web_api.py`, add `set_global_hotkey_start(value)` and `set_global_hotkey_stop(value)` that update settings, persist, and call `self._hotkey_mgr.reregister(...)`.

- [ ] **Step 3: Add tray tooltip updates on recording state change**

In `start_recording`: `self._tray.update_tooltip("Me/Them Recorder — Recording...")`
In `stop_recording`: `self._tray.update_tooltip("Me/Them Recorder — Saving...")`
In `_finish_transcription`: `self._tray.update_tooltip(f"Me/Them Recorder {APP_VERSION}")`

- [ ] **Step 4: Start HotkeyManager in host.py**

In `gui/host.py` `run()`, after `api.set_tray_controller(tray)`, create `HotkeyManager` with callbacks that dispatch JS events `hotkey-start`/`hotkey-stop` to the webview window. Start it and store on `api._hotkey_mgr`. Stop in `finally` block.

- [ ] **Step 5: Handle hotkey events in frontend**

In `frontend/src/App.svelte`, add `window.addEventListener('hotkey-start', ...)` and `'hotkey-stop'` that call `call('start_recording')` and `call('stop_recording')`.

- [ ] **Step 6: Add hotkey settings UI**

In `frontend/src/components/SettingsDialog.svelte`, in Application section, add two text inputs for `global_hotkey_start` and `global_hotkey_stop` with `on:change` handlers calling the bridge methods.

- [ ] **Step 7: Add i18n keys**

`en.js`: `'settings.sectionHotkeys': 'Hotkeys'`, `'settings.hotkeyStart': 'Start recording hotkey'`, `'settings.hotkeyStop': 'Stop recording hotkey'`
`ru.js`: `'settings.sectionHotkeys': 'Горячие клавиши'`, `'settings.hotkeyStart': 'Горячая клавиша начала записи'`, `'settings.hotkeyStop': 'Горячая клавиша остановки записи'`
Other 13 locales: English fallback.

- [ ] **Step 8: Commit**

```bash
git add gui/host.py gui/web_api.py gui/tray.py frontend/src/components/SettingsDialog.svelte frontend/src/App.svelte frontend/src/lib/i18n/locales/*.js
git commit -m "feat: wire global hotkeys into app + tray tooltip + settings UI"
```

---

## Task 12: Version bump + final regression

**Files:**
- Modify: `config.py` — `APP_VERSION`
- Modify: `README.md` — version reference
- Modify: `AGENTS.md` — version reference

- [ ] **Step 1: Bump version**

`config.py`: `APP_VERSION = "0.1.0-alpha.102"`

- [ ] **Step 2: Update README.md and AGENTS.md**

Update all `0.1.0-alpha.101` references to `0.1.0-alpha.102`.

- [ ] **Step 3: Run full test suite**

Run: `cd D:\PROGS\proj\me-them-recorder; .venv\Scripts\python.exe -m pytest tests/ -v --tb=short`
Expected: all PASS

- [ ] **Step 4: Commit**

```bash
git add config.py README.md AGENTS.md
git commit -m "chore: bump 0.1.0-alpha.101 -> 0.1.0-alpha.102 (Stage 1)"
```

- [ ] **Step 5: Push**

```bash
git push origin main
```
