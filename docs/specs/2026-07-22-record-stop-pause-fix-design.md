# Design: Fix record Stop + Paused-label bug (red button = Stop, "Paused" shows correctly)

- **Date:** 2026-07-22
- **Status:** Approved (design)
- **Affected area:** `gui/web_api.py` (`pause_recording`, possibly `stop_recording`), `audio/capture.py` (`stop`), tests.
- **Version impact:** Backward-compatible bug fix of existing UX → bump prerelease counter (0.1.0-alpha.62 → 0.1.0-alpha.63) per `AGENTS.md`. No bridge API change, no new i18n keys, no UI layout change (button placement was fixed in the prior "single recording entry point" task).

## Problem

After the previous task made the centered red button the only transport (idle→Start; recording/paused→Stop; small Pause/Resume beside it), two defects remain:

1. **"On pause it still says Recording."** When the user pauses, the UI label/state does not reflect `paused`.
2. **"We can only pause, we cannot stop."** Pressing the red button during a recording does not stop it.

### Verified root cause (read from source)

- `gui/web_api.py` `pause_recording` (lines ~1335-1348):
  ```python
  if self.session.state == SessionState.RECORDING:
      self.session.pause()
      self._put("state", "paused")
      self._put("status", _msg("status.paused"))
  elif self.session.state == SessionState.PAUSED:
      self.session.resume()
      self._put("state", "recording")
  self._put("status", _msg("status.recording"))   # BUG: unconditional
  ```
  The final unconditional `_put("status", ...)` (and the paired `state` write in the `PAUSED` branch) overwrite the `paused` state/status immediately after pausing. The frontend's `recState` flips to `paused` then back to `recording`, so the label shows "Recording" and the red button (gated on `recording || paused ? stop : start`) visually stays in "stop" mode but the session never actually reaches a clean paused/stopped transition.

- Frontend is already correct: `bridge.js` sets `recState` from the `state` event payload; `Recorder.svelte` hint already uses `recorder.paused` when `paused`; the red button already calls `stop` when `recording || paused`. So the fix is backend-side, not UI.

## Goal

Make the centered red button a reliable **Stop** during recording AND paused, and make the **Paused** state display correctly (label "Paused", not "Recording").

## Desired behavior (approved: Variant A)

- `idle` → red button = **Start** (`start`).
- `recording` → red button = **Stop** (`stop`); small **Pause** beside it.
- `paused` → red button = **Stop**; small **Resume** beside it; hint under timer = **"Paused"** (not "Recording").
- Stop must work both from `recording` and from `paused`.

## Non-goals (YAGNI)

- Do NOT change button placement / layout (done in prior task).
- Do NOT add/remove i18n keys; reuse `status.paused`, `status.recording`, `status.savingWav`, etc.
- Do NOT change the bridge API surface (`pause_recording`, `stop_recording`, `start_recording` signatures unchanged).
- Do NOT touch `Recorder.svelte` / `RightSidebar.svelte` unless the investigation proves a frontend bug (it currently does not).

## Design

### 1. Fix `pause_recording` in `gui/web_api.py`

Remove the unconditional trailing status/state write. Emit state/status only inside each branch:

```python
def pause_recording(self) -> None:
    if getattr(self, "_saving_recording", False):
        return
    if self.session is None:
        return
    from audio.capture import SessionState
    if self.session.state == SessionState.RECORDING:
        self.session.pause()
        self._put("state", "paused")
        self._put("status", _msg("status.paused"))
    elif self.session.state == SessionState.PAUSED:
        self.session.resume()
        self._put("state", "recording")
        self._put("status", _msg("status.recording"))
    # IDLE / STOPPED: emit nothing.
```

This guarantees that after pausing, the last `state` event the frontend sees is `"paused"`, so the label shows "Paused" and the red button keeps its Stop affordance.

### 2. Verify / fix Stop path

Before editing, confirm:
- `stop_recording` (web_api.py ~1350+) is not blocked for a direct stop from `recording` (the `_saving_recording` guard should only guard re-entry, not the first stop).
- `audio/capture.py` `stop()` (~397) sets `session.state = SessionState.STOPPED` and freezes the timer.

If Stop is found broken, apply the minimal fix in the same task (backend only). If Stop actually works and the "cannot stop" symptom was a side effect of the `paused` state never settling / the button being effectively stuck, then fixing `pause_recording` is sufficient and no Stop change is needed. The implementer must verify by reading the code and (if a test harness exists) exercising it; document the finding in the commit message.

### 3. Frontend: no change

`Recorder.svelte` and `bridge.js` already handle `paused` correctly. Only confirm after the backend fix that the label and Stop behavior are correct (manual/visual check or existing recorder test).

### 4. Tests

Add a backend pytest that drives `pause_recording` from a `RECORDING` session and asserts:
- `session.state == SessionState.PAUSED`
- the last emitted `state` event equals `"paused"` (i.e. NOT followed by a `"recording"` state event from the same call).

This locks in the fix and prevents regression of bug #1.

## Implementation boundary

- Files touched: `gui/web_api.py` (pause_recording; possibly stop_recording), `audio/capture.py` only if Stop is broken, `tests/` (new pytest). Frontend components unchanged unless investigation proves otherwise (it currently does not).
- `frontend/src` is present and tracked.

## Testing & verification

- New pytest: `pause_recording` from RECORDING → PAUSED, last `state` event is `"paused"`.
- Run: `pytest tests/ -q` — all green (repo states 258; note 6 groq tests may fail in envs without the `groq` package — that is pre-existing infra, not this fix).
- Manual: launch app, start recording, confirm red button stops it; pause, confirm label shows "Paused" and Resume appears; stop from paused also stops.

## Success criteria

1. During recording, the red button stops the recording (both from `recording` and `paused`).
2. After pausing, the UI shows "Paused" (not "Recording") and offers Resume.
3. No `state="recording"` event is emitted after a `state="paused"` within the same `pause_recording` call.
4. Bridge API unchanged; frontend components unchanged; pytest added and passing.
5. Version bumped 0.1.0-alpha.62 → 0.1.0-alpha.63 with docs synced (release lines in config.py / README.md / AGENTS.md).
