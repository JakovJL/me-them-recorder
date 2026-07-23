# Design: Single recording entry point (remove duplicate start button)

- **Date:** 2026-07-22
- **Status:** Approved (design)
- **Affected area:** `frontend/` — `Recorder.svelte`, `RightSidebar.svelte`; docs `FRONTEND.md`, `AGENTS.md`, `README.md`
- **Version impact:** No user-facing behavior change beyond the control relocation; no settings/bridge/output-format change. Per `AGENTS.md` SemVer, this is a backward-compatible UX change → `MINOR`-equivalent prerelease bump (0.1.0-alpha.N). No new bridge methods, no removed methods.

## Problem

The main window presents **two** ways to start a recording:

1. The large centered red button (`Recorder.svelte`, label "Нажмите, чтобы записать" / start).
2. A "Запуск" (Start) button in the right workflow panel (`RightSidebar.svelte`, first card: Запуск / Пауза / Стоп).

Verified in the built bundle (`frontend/dist/assets/index-*.js`): `start_recording` is invoked **exactly once** in the whole frontend (guarded by `if (state === "running") return`), and both buttons resolve to that single call. The duplicate is real and is even documented in `FRONTEND.md` ("RightSidebar ... three numbered cards: recording (start/pause/stop) ...").

This is a mental-model conflict for new users: which button do I press? Do they do different things? It adds avoidable cognitive load at first run.

## Goal

Establish **one** obvious entry point for starting/stopping/pausing a recording (the centered control), and turn the right panel into a pure post-processing panel (transcribe / save / open folder). Remove the duplicate start control.

## Non-goals (YAGNI)

- Do NOT change the bridge API (`start_recording`, `pause_recording`, `stop_recording` stay as-is).
- Do NOT touch live transcription, channel-health meters, history, analysis/Q&A, theming, i18n catalog (reuse existing keys).
- Do NOT change capture behavior, WAV saving, or output formats.
- Do NOT remove the Pause feature — it moves to the center control.

## Design

### 1. Center control becomes the only transport (`Recorder.svelte`)

Render by `recState` (`idle` | `running` | `paused`) plus `liveActive`:

| State | Center shows |
|---|---|
| `idle` | Large red **Start** button + timer `00:00:00` + hint "Нажмите, чтобы записать" |
| `running` | Large **Stop** button + **Pause** button beside it; timer runs |
| `paused` | Large **Stop** button + **Resume** button beside it |
| `running` + `liveActive` | Compact top bar (existing morph): pulsing dot + timer + two mini meters **+ Stop + Pause** |

- Start → `api.start_recording()`
- Stop → `api.stop_recording()`
- Pause/Resume → the existing `api.pause_recording()` toggle (already in the bridge contract)
- Keep the existing `recording` pulse-ring animation and `level`-driven ring.

No behavior change — same bridge calls, just invoked from the center instead of the right panel.

### 2. Right panel = post-processing only (`RightSidebar.svelte`)

Remove the **first card** (Запуск / Пауза / Стоп) entirely. Remaining two cards:

1. **Processing** — "Транскрибировать последнюю запись" (`transcribeLast`), plus "Перетранскрибировать" variant when a completed transcript already exists (reuses existing save/transcribe state).
2. **Results** — "Сохранить транскрипт" (`saveOutputs`) + "Открыть папку" (`openFolder`).

During `running`/`transcribing`/`analyzing`/`questioning` these cards stay disabled (already enforced by `recState` in current code). No separate status badge is added (rejected approach B). Right panel is not hidden during recording (rejected approach C) — it simply stays inert until Stop.

### 3. Documentation sync (required by `AGENTS.md` "Documentation currency")

In the **same commit** as the code:

- `FRONTEND.md` → `RightSidebar.svelte` description: drop `start/pause/stop`; state it holds transcript-processing and saved-results actions only.
- `FRONTEND.md` → Layout diagram / `Recorder` line: note `start/pause/stop` are states of the center control.
- `FRONTEND.md` → Bridge contract methods list: unchanged (no add/remove), but confirm `start_recording`/`pause_recording`/`stop_recording` remain the only transport calls.
- `AGENTS.md` / `README.md`: fix any wording that describes right-sidebar start/pause/stop (scan for "RightSidebar", "Запуск", "start/pause/stop").

### 4. i18n

No new keys. Reuse existing:
- `startRecording` ("Начать запись" / "Start recording")
- `stopRecording`
- `pauseRecording` / `resumeRecording`
- `transcribeLast`, `saveTranscript`, `openFolder`

## Implementation boundary

- Files touched: `frontend/src/components/Recorder.svelte`, `frontend/src/components/RightSidebar.svelte`, `docs/FRONTEND.md`, `docs/AGENTS.md` (and `README.md` if it references the right-panel controls).
- `frontend/src` IS present and tracked in git (verified: `frontend/src/components/Recorder.svelte`, `RightSidebar.svelte` exist on disk). No recovery step needed.
- **Code reality (verified in source):** The centered button already calls `start()` and becomes `disabled` while recording (`disabled={recording || paused || saving || transcribing}`), showing a Mic icon. Stop and Pause live ONLY in `RightSidebar.svelte` (first card, lines 29-52). `stop()` and `pause()` already exist in `lib/recorder.js` and call `stop_recording` / `pause_recording`. Therefore the work is: (a) move the Stop + Pause buttons into `Recorder.svelte`, (b) remove the entire first `record-card` from `RightSidebar.svelte`, (c) keep bridge API unchanged.
- i18n: reuse existing keys `recorder.recording`, `recorder.paused`, `recorder.pressToRecord`, `rightbar.pause`, `rightbar.resume`, `rightbar.stop`. No new keys required.

## Testing & verification

- Extend `frontend/tests/recorder.test.mjs` (pattern already exists for "immediate Stop state"):
  - `idle` → only Start control active.
  - `running` → Stop + Pause active; no Start.
  - `paused` → Stop + Resume active.
  - `RightSidebar` in `running` renders no start/pause/stop controls.
- Static check: `grep` the built bundle — `start_recording` must be called from **exactly one** place (the center control), confirming the duplicate is gone.
- Visual: launch via `launch.bat` (or `python app.py`), screenshot main window idle + running; confirm single start control and right panel shows only post-processing.
- Regression: full `pytest tests/ -v` (258 tests) must stay green (backend untouched, but run to be safe).

## Success criteria

1. Exactly one visible way to start a recording (centered red button).
2. Pause/Resume and Stop live only in the center control.
3. Right panel contains only transcribe / save / open-folder actions.
4. Docs reflect the new layout; no stale "right-sidebar start/pause/stop" text.
5. No bridge API change; `pytest` + frontend recorder test pass.
