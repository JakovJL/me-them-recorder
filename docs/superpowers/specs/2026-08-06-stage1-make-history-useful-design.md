# Stage 1 — Make History Useful

**Project:** Me/Them Recorder
**Version:** v0.1.0-alpha.101+
**Date:** 2026-08-06
**Status:** Approved design, ready for implementation plan

## Goal

Turn the recording history from a bare file list into a reliable, searchable,
exportable archive. Four deliverables: automatic transcript saving, fixed
metadata search, Markdown export, and global recording hotkeys.

## Scope

In scope:
1. Auto-save transcript (enable by default, save draft on failure)
2. Search by metadata (title, speakers, date, excerpt)
3. One-click Markdown export
4. Global hotkeys (Alt+R start, Alt+S stop)

Out of scope (deferred):
- SQLite FTS5 / full-text search over segment content
- Tags and collections
- Q&A across meetings
- Actions board
- Project digest
- Local MCP / read-only API

## 1. Auto-save transcript

### Current state

- `Settings.auto_save_transcript` exists, defaults to `False`.
- `_auto_save_transcript(put)` in `web_api.py` calls `write_both()` after
  successful final transcription.
- If final transcription fails, live draft segments are held in RAM only
  (`_last_segments`) and lost on app close.
- No UI indicator that saving happened or failed.

### Changes

#### 1.1 Enable by default

- `Settings.auto_save_transcript` default → `True`.
- Existing users with `settings.json` keep their saved value (load merges over
  defaults; only new installs get `True`).

#### 1.2 Save draft on transcription failure

- If final transcription fails (engine error, timeout, cancellation) and live
  draft segments exist (`_live_segments` or `_last_segments` with
  `_last_transcript_is_draft == True`), auto-save them as a draft.
- `output.py:write_json` — add `"draft": true` field to the JSON schema when
  saving a draft. Regular saves omit the field (or set `false`).
- `output.py:write_text` — prepend `[DRAFT]` marker to the first line.
- Draft files use the same stem as the recording: `<stem>.json`, `<stem>.txt`.
- If a draft already exists for the same stem and a new draft is saved,
  overwrite (last attempt wins).
- When a successful final transcription completes, it overwrites the draft
  (same stem, `"draft": false` or omitted).

#### 1.3 UI indicator

- After Stop → final transcription completes:
  - Success: status message "Транскрипт сохранён" (existing `status.savedFile`).
  - Draft saved: status message "Сохранён черновик транскрипции" (new key
    `status.draftSaved`).
  - Save error: existing `error.saveFailed` message + retry button
    (`transcribe_last`).
- Frontend: `MeetingWorkspace.svelte` or `TranscriptView.svelte` shows a
  small badge "Черновик" when `draft == true` in the loaded transcript.

#### 1.4 Edge cases

- No segments at all (live never ran, no final): do not save anything. Status:
  "Нет транскрипта для сохранения".
- Groq engine without API key, live not attempted: no draft, no auto-save.
- App closes during transcription: draft is not saved (this is the existing
  bug 1.1 from UNHANDLED_USE_CASES.md; not in scope for this fix — only
  in-flight failure is handled, not process kill).

### Files touched

- `settings.py` — default value
- `output.py` — `write_json`, `write_text` draft support
- `gui/web_api.py` — `_auto_save_transcript`, draft detection, status messages
- `frontend/src/components/TranscriptView.svelte` — draft badge
- `frontend/src/lib/i18n/*.json` — new keys (`status.draftSaved`,
  `status.noTranscriptToSave`)

## 2. Search by metadata

### Current state

- `HistoryView.svelte` filters by `stem` (e.g. `meeting_2026-07-29_14-30-00`)
  and `excerpt` (first 180 chars of first segment).
- `title` is returned by `list_saved_meetings` but **not used in filter**.
- Speaker names are not returned at all.
- Date search doesn't work ("июль" finds nothing; `07` is in stem but not
  matched as a month name).

### Changes

#### 2.1 Backend: add speakers to meeting list

`output.py:list_saved_meetings` — collect unique `speaker_name` (or
`speaker` if `speaker_name` is null) values from segments and add as
`speakers` field (list of strings) to each meeting dict.

Example:
```json
{
  "stem": "meeting_2026-07-29_14-30-00",
  "saved_at": "2026-07-29T14:30:00",
  "segment_count": 42,
  "duration": 1830.5,
  "excerpt": "Привет, давай обсудим...",
  "has_analysis": true,
  "title": "Разговор с Машей",
  "speakers": ["me", "Маша"]
}
```

#### 2.2 Frontend: extend filter

`HistoryView.svelte` — search query matches case-insensitively against:
- `title` (user-friendly meeting name)
- `stem` (technical filename — still useful for power users)
- `excerpt` (first segment preview)
- `saved_at` (ISO date string — e.g. "2026-07-29" matches "июль" if we also
  check a localized month name)
- `speakers` (each speaker name in the list)

Date matching strategy:
- Parse `saved_at` into a `Date` object.
- Build a search string that includes both ISO format (`2026-07-29`) and
  localized format (e.g. "29 июля 2026" in Russian locale, using existing
  `formatDateTime` helper).
- Match query against this combined string.
- This avoids needing a DB or FTS — it's a computed string per meeting.

#### 2.3 No backend search endpoint

All filtering happens client-side in the frontend. `list_saved_meetings`
already returns all meetings; the filter is pure JS. No new API method needed.

### Files touched

- `output.py` — `list_saved_meetings` (add `speakers` field)
- `frontend/src/components/HistoryView.svelte` — filter logic
- `frontend/src/lib/format.js` — ensure `formatDateTime` works for search
  string building (may already be sufficient)

## 3. Markdown export

### Current state

- No export functionality. `.txt` and `.json` are the only output formats.
- `.summary.md` exists when analysis has been run, but it's analysis-only,
  not a full meeting export.

### Changes

#### 3.1 New method: `export_meeting(stem)`

Add to `gui/web_api.py`:

```python
def export_meeting(self, stem: str) -> dict:
    """Export a saved meeting as a single Markdown file."""
    # Load transcript + analysis via output.load_saved_meeting
    # Format as Markdown (see structure below)
    # Save as <stem>.export.md in OUTPUT_DIR
    # Return {"ok": True, "path": str(export_path)}
```

#### 3.2 Markdown structure

```markdown
# <title or stem>

**Date:** 2026-07-29 14:30
**Duration:** 30:30
**Speakers:** me, Маша

---

## Transcript

[00:00:03] **me:** Привет, давай обсудим...
[00:00:12] **Маша:** Да, конечно. Я думаю...

---

## Summary

<summary text from analysis, if present>

## Decisions

- Decision 1
- Decision 2

## Tasks

- [ ] Task 1
- [ ] Task 2

## Key Questions

- Question 1

## Chapters

[00:00:00] Introduction
[00:05:30] Project X discussion
```

- Sections without data are omitted (no empty "## Tasks" headers).
- If no analysis exists, only the Transcript section is exported.
- Timestamps in `[HH:MM:SS]` format, consistent with existing `_hhmmss`.
- Speaker names use `speaker_name` if available, fall back to `speaker`.

#### 3.3 UI

- Button "Экспорт в Markdown" in `MeetingWorkspace.svelte` (near existing
  copy-transcript button) or in `HistoryView.svelte` per-meeting card.
- Calls `call('export_meeting', stem)`.
- On success: toast "Экспортировано: <filename>".
- On error: toast with error message.

#### 3.4 File location

- Saved in `OUTPUT_DIR` as `<stem>.export.md`.
- Not auto-deleted when meeting is deleted — `delete_saved_meeting` should
  add `.export.md` to its suffix list.

### Files touched

- `gui/web_api.py` — new `export_meeting` method
- `output.py` — add `.export.md` to `delete_saved_meetings` suffix list
- `frontend/src/components/MeetingWorkspace.svelte` — export button
- `frontend/src/lib/i18n/*.json` — export button label, success/error toasts

## 4. Global recording hotkeys

### Current state

- No global hotkeys. Recording can only be started from the main window.
- Tray icon exists: click to restore, right-click for Exit.
- `app.py` starts the webview window; no hotkey registration.

### Changes

#### 4.1 Settings

Two new fields in `Settings`:
- `global_hotkey_start: str = "alt+r"`
- `global_hotkey_stop: str = "alt+s"`

Empty string = hotkey disabled. Both configurable in Settings → Application.

#### 4.2 Registration

In `app.py` (or a new `hotkey.py` module):
- Use WinAPI `RegisterHotKey` / `UnregisterHotKey` (no external dependencies).
- Register on app start, unregister on exit.
- Re-register when settings change (if user edits the hotkey).
- Hotkey IDs: `1` for start, `2` for stop.
- Listen via a hidden window's `WNDPROC` or a dedicated thread with
  `GetMessage` loop.

#### 4.3 Behavior

- `Alt+R` (start): if no active recording, start Call-mode recording with
  current settings (mic + loopback devices, engine, model). If recording
  already active — ignore.
- `Alt+S` (stop): if recording active, trigger `stop_recording` (same as
  clicking Stop in UI). If no recording — ignore.
- Window is **not** restored automatically. If hidden in tray, recording
  runs in background. User restores via tray click.
- Tray tooltip updates: "Готово" / "Запись..." (with timer) / "Сохранение..." /
  "Транскрипция...".

#### 4.4 Conflict handling

- `RegisterHotKey` returns `False` if the hotkey is already registered by
  another app. Log a warning and show a toast on app start: "Не удалось
  зарегистрировать горячую клавишу <key> — возможно, она занята другим
  приложением".
- Settings UI: text input with current value + "Применить" button. No
  hotkey capture widget in this iteration — user types the combination
  as text (e.g. "alt+r", "ctrl+shift+s"). Simple validation: non-empty
  string, parseable into modifier+key.

#### 4.5 Platform note

- `RegisterHotKey` is Windows-only. On non-Windows (not currently supported,
  but for code cleanliness), hotkeys are simply not registered. No `try/
  except ImportError` needed if we use `ctypes.windll.user32` directly
  (will fail on non-Windows, but app is Windows-only).

### Files touched

- `settings.py` — two new fields
- `app.py` or new `hotkey.py` — registration + message loop
- `gui/web_api.py` — wire hotkey events to `start_recording` / `stop_recording`,
  tray tooltip updates
- `frontend/src/components/SettingsDialog.svelte` — hotkey input fields
- `frontend/src/lib/i18n/*.json` — labels for hotkey settings, conflict toast

## Testing

### Unit tests

- `output.py`:
  - `write_json` with `draft=True` produces `"draft": true` in JSON.
  - `write_text` with `draft=True` prepends `[DRAFT]`.
  - `list_saved_meetings` includes `speakers` field.
  - `delete_saved_meetings` removes `.export.md`.
- `settings.py`:
  - Default `auto_save_transcript` is `True`.
  - Default hotkeys are `alt+r` / `alt+s`.
- `web_api.py`:
  - `export_meeting` returns valid Markdown with transcript + analysis.
  - `export_meeting` omits empty sections.
  - Draft auto-save triggers on transcription failure with live segments.
  - Draft auto-save does not trigger when no segments exist.

### Manual tests

- Start recording, Stop, wait for transcription → verify auto-save happened
  and status message appeared.
- Start recording, kill transcription (disconnect engine), verify draft
  saved with `[DRAFT]` marker.
- Search "июль" in HistoryView → finds July meetings.
- Search by speaker name → finds meetings with that speaker.
- Export a meeting with and without analysis → verify Markdown structure.
- Press `Alt+R` with window minimized → recording starts, tray tooltip
  updates.
- Press `Alt+S` during recording → recording stops.
- Change hotkey in Settings → old unregistered, new registered.

## Versioning

Per AGENTS.md SemVer rules:
- Auto-save default change: **MINOR** (behavior change, backward-compatible —
  old settings still load).
- Draft saving: **MINOR** (new capability).
- Search fix: **PATCH** (bug fix, no new API).
- Markdown export: **MINOR** (new feature).
- Global hotkeys: **MINOR** (new feature).
- Combined: bump prerelease counter. `0.1.0-alpha.101` → `0.1.0-alpha.102`
  (or higher if multiple commits land).

## Implementation order

1. **Auto-save** (settings default + draft saving + UI indicator)
2. **Search fix** (backend speakers field + frontend filter)
3. **Markdown export** (new method + UI button)
4. **Global hotkeys** (registration + settings UI + tray tooltip)

Each item is independently shippable. Auto-save first because it's the
foundation — without reliable saving, search and export have nothing to
work with.
