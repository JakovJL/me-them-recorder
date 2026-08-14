# Retry Failed Recording Save Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent loss of the only in-memory recording when Stop cannot persist source audio, and let the user retry the same frozen recording safely.

**Architecture:** Treat a failed source-audio save as a recoverable lifecycle state instead of completing Stop. `RecordingSession` remains frozen in memory, the backend emits `save_error`, and a second `stop_recording()` call retries the atomic save before the normal Quick/final pipeline continues. The frontend exposes that retry explicitly, while application close is refused if the retained recording still cannot be persisted.

**Tech Stack:** Python 3.12, pytest, Svelte 5, JavaScript Node tests, pywebview bridge, sounddevice/PyAudio capture.

## Global Constraints

- Preserve every unrelated dirty worktree change; use scoped edits only.
- Keep source-audio writes atomic through the existing `.part` plus `os.replace` path.
- Do not resume capture after Stop; retry only the frozen `RecordingSession` buffers.
- Do not begin Quick/final transcription until every required source track has saved successfully.
- Keep existing public bridge signatures; `stop_recording() -> dict` gains only backward-compatible result fields/state values.
- Bump the user-visible alpha version from `0.1.0-alpha.134` to `0.1.0-alpha.135` and synchronize `config.py`, `README.md`, and `AGENTS.md`.
- Update `ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`, and `README.md` in the same change.
- Do not create a commit unless the user explicitly requests one.

---

### Task 1: Preserve Completed Tracks and Report Partial Save Context

**Files:**
- Modify: `audio/io.py:168-193`
- Test: `tests/test_audio_io.py:111-135`

**Interfaces:**
- Consumes: `save_stream_audio(stream, path, audio_format) -> Path`.
- Produces: `SessionSaveError(completed_paths: dict[str, Path], failed_label: str, cause: Exception)` and unchanged success result `save_session(...) -> dict[str, Path]`.

- [ ] **Step 1: Replace the destructive regression expectation with a failing preservation test**

```python
def test_save_session_preserves_completed_track_when_later_track_fails(monkeypatch, tmp_path):
    # Arrange two streams; make `me` save and `them` raise OSError("disk full").
    with pytest.raises(SessionSaveError) as caught:
        save_session(streams, "meeting", "wav")
    me_path = tmp_path / "meeting-me.wav"
    assert me_path.exists()
    assert caught.value.completed_paths == {"me": me_path}
    assert caught.value.failed_label == "them"
    assert isinstance(caught.value.__cause__, OSError)
```

- [ ] **Step 2: Run the focused test and verify the old cleanup behavior fails it**

Run: `.venv\Scripts\python.exe -m pytest tests/test_audio_io.py::test_save_session_preserves_completed_track_when_later_track_fails -v`

Expected: FAIL because the current exception handler unlinks the completed `me` file and exposes no partial-save context.

- [ ] **Step 3: Add the typed failure and stop deleting successfully persisted tracks**

```python
class SessionSaveError(RuntimeError):
    def __init__(self, completed_paths: dict[str, Path], failed_label: str, cause: Exception):
        super().__init__(str(cause) or cause.__class__.__name__)
        self.completed_paths = dict(completed_paths)
        self.failed_label = failed_label


def save_session(...):
    paths: dict[str, Path] = {}
    for stream in streams:
        try:
            paths[stream.label] = save_stream_audio(stream, output_path, audio_format)
        except Exception as exc:
            raise SessionSaveError(paths, stream.label, exc) from exc
    return paths
```

- [ ] **Step 4: Run all audio I/O tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_audio_io.py -v`

Expected: PASS; a late-track error leaves earlier atomically completed files intact.

### Task 2: Retain the Frozen Session and Make Stop Retryable

**Files:**
- Modify: `gui/web_api.py:3649-3745`
- Modify: `gui/web_api.py:7189-7225`
- Modify: `gui/tray.py:108-174`
- Test: `tests/test_web_api_recording.py`
- Test: `tests/test_web_api_analysis.py:1112-1130`
- Test: `tests/test_web_api_misc.py:1027-1060`

**Interfaces:**
- Consumes: `audio.io.save_session(...)`, including `SessionSaveError.completed_paths`.
- Produces: failed `stop_recording()` result `{"ok": False, "error": str, "retryable": True, "completed_tracks": list[str]}`; backend event `state="save_error"`; `prepare_close(force=False) -> bool` where `False` means a retained recording could not be saved and the caller must not destroy the process.

- [ ] **Step 1: Add a failing Stop-to-retry lifecycle test**

```python
def test_failed_source_save_retains_stopped_session_for_retry(monkeypatch):
    api, session, events = recording_api_fixture()
    monkeypatch.setattr(audio_io, "save_session", Mock(side_effect=[OSError("disk full"), saved_paths]))

    first = api.stop_recording()
    assert first["ok"] is False
    assert first["retryable"] is True
    assert api.session is session
    assert session.state is RecordingState.STOPPED
    assert events[-1] == ("state", "save_error")

    second = api.stop_recording()
    assert second["ok"] is True
    assert api.session is None
    assert api._last_wavs == saved_paths_as_strings
    assert transcription_start.call_count == 1
```

- [ ] **Step 2: Run the lifecycle test and verify current cleanup fails it**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_recording.py -k "failed_source_save_retains" -v`

Expected: FAIL because the current `finally` block always assigns `session = None`, emits `idle`, and loses the buffers.

- [ ] **Step 3: Split Stop finalization into failure and success branches**

```python
if save_error:
    self.session = session
    self._saving_recording = False
    self._emit("recording_state", {"state": "save_error"})
    self._emit("status", {"text": _msg("status.saveError"), "level": "error"})
    return {
        "ok": False,
        "error": save_error,
        "retryable": True,
        "completed_tracks": sorted(completed_tracks),
    }

self._last_wavs = paths
self.session = None
self._saving_recording = False
self._live_attempted = False
self._emit("recording_state", {"state": "idle"})
```

Keep `_recording_stem`, `_recording_mode`, `_recording_max_speakers`, `_live_segments`, and `_live_attempted` untouched on failure so the successful retry follows the same Quick/final route exactly once.

- [ ] **Step 4: Add failing close-safety tests**

```python
def test_prepare_close_refuses_exit_when_retained_recording_still_cannot_save(monkeypatch):
    api.session = stopped_session
    monkeypatch.setattr(api, "stop_recording", lambda: {"ok": False, "retryable": True, "error": "disk full"})
    assert api.prepare_close(force=True) is False
    assert api._closing is False


def test_tray_does_not_destroy_window_when_prepare_close_refuses():
    api.prepare_close.return_value = False
    tray.exit_application(force=True)
    window.destroy.assert_not_called()
    window.show.assert_called_once()
```

- [ ] **Step 5: Run close-safety tests and verify they fail before the guard**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_analysis.py tests/test_web_api_misc.py -k "prepare_close or exit" -v`

Expected: FAIL because `prepare_close()` currently has no refusal result and tray destruction is unconditional.

- [ ] **Step 6: Make close callers honor a failed final save**

```python
def prepare_close(self, force: bool = False) -> bool:
    self._closing = True
    if self.session is not None and self.session.state in {
        RecordingState.RECORDING,
        RecordingState.PAUSED,
        RecordingState.STOPPED,
    }:
        result = self.stop_recording()
        if not result.get("ok"):
            self._closing = False
            return False
    self._shutdown_background_work()
    return True


allowed = self._api.prepare_close(force=True)
if allowed is False:
    self._exit_requested = False
    self.show_window()
    return
self._window.destroy()
```

- [ ] **Step 7: Run backend lifecycle, tray, and live-worker regression suites**

Run: `.venv\Scripts\python.exe -m pytest tests/test_audio_io.py tests/test_web_api_recording.py tests/test_web_api_analysis.py tests/test_web_api_misc.py tests/test_live_worker.py -v`

Expected: PASS; retry does not duplicate transcription, and close cannot discard the retained buffers.

### Task 3: Expose the Retry State in the Recorder UI

**Files:**
- Modify: `frontend/src/lib/recorder.js:51-70`
- Modify: `frontend/src/components/Recorder.svelte:1-30`
- Modify: `frontend/src/components/Recorder.svelte:721-760`
- Modify: `frontend/src/lib/store.js:300-330`
- Test: `frontend/tests/recorder.test.mjs`

**Interfaces:**
- Consumes: backend `state === "save_error"` event and `stop_recording()` result field `retryable`.
- Produces: `retrySave() -> Promise<void>`; central recorder action retries while state is `save_error`; existing localized keys `status.saveError` and `recorder.retry` provide all visible copy.

- [ ] **Step 1: Add failing JavaScript state tests**

```javascript
test('failed Stop enters retryable save_error instead of resuming capture', async () => {
  recState.set('recording');
  bridge.call = async () => ({ ok: false, retryable: true, error: 'disk full' });
  await stop();
  assert.equal(get(recState), 'save_error');
});

test('retrySave calls stop_recording again for the frozen session', async () => {
  recState.set('save_error');
  bridge.call = async (method) => {
    assert.equal(method, 'stop_recording');
    return { ok: true };
  };
  await retrySave();
  assert.equal(get(recState), 'saving');
});
```

- [ ] **Step 2: Run recorder tests and verify the retry behavior is absent**

Run: `node --test frontend/tests/recorder.test.mjs`

Expected: FAIL because `stop()` restores `recording` and `retrySave` is not exported.

- [ ] **Step 3: Implement the shared save attempt and explicit retry action**

```javascript
async function persistStoppedRecording(fallbackState) {
  recState.set('saving');
  const result = await call('stop_recording');
  if (!result.ok) {
    recState.set(result.retryable ? 'save_error' : fallbackState);
    showToast(result.error, 'error');
  }
}

export async function retrySave() {
  if (get(recState) !== 'save_error') return;
  await persistStoppedRecording('save_error');
}
```

Keep the successful state event backend-owned; the wrapper remains `saving` until `recording_state: idle` arrives.

- [ ] **Step 4: Render the recovery state without adding untranslated copy**

```svelte
<script>
  import { RotateCcw } from 'lucide-svelte';
  import { start, stop, retrySave, pause } from '../lib/recorder.js';
  $: saveError = $recState === 'save_error';
</script>

{#if saveError}
  <div class="save-recovery" role="alert">
    <span>{$t('status.saveError')}</span>
    <button type="button" on:click={retrySave}>
      <RotateCcw size={15} /> {$t('recorder.retry')}
    </button>
  </div>
{/if}
```

The main record action must not start a new session while `saveError` is true; route it to `retrySave` or disable it while the explicit retry button remains available. Include `save_error` in shared busy guards so imports/settings cannot replace the retained session.

- [ ] **Step 5: Run frontend tests and production build**

Run: `node --test --test-concurrency=1 frontend/tests/*.test.mjs`

Expected: every frontend test passes without shared Svelte compiler-cache races.

Run: `npm run build` from `frontend/`

Expected: Vite/Svelte build completes with zero errors and refreshes `frontend/dist/`.

### Task 4: Synchronize Documentation, Version, and Verification Evidence

**Files:**
- Modify: `config.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `ARCHITECTURE.md`
- Modify: `BACKEND.md`
- Modify: `FRONTEND.md`

**Interfaces:**
- Consumes: finalized backend `save_error` lifecycle and frontend retry behavior.
- Produces: canonical version `0.1.0-alpha.135` and current architecture/user documentation.

- [ ] **Step 1: Document the lifecycle invariant in backend and architecture docs**

Add this exact behavior to the Stop pipeline descriptions: capture freezes immediately; atomic source save may enter `save_error`; the stopped RAM session and live/finalization metadata remain owned by the backend; Retry reruns only persistence; transcription/autosave begin only after complete save; close is refused while a retry still fails.

- [ ] **Step 2: Document the visible recovery control and bridge state**

Add `save_error` and the localized Retry control to `FRONTEND.md`, and add the recovery behavior to the recording section of `README.md`.

- [ ] **Step 3: Bump and synchronize the alpha version**

```python
APP_VERSION = "0.1.0-alpha.135"
```

Replace only the matching current-release strings in `README.md` and `AGENTS.md`; preserve all other dirty documentation edits.

- [ ] **Step 4: Update test totals after the final collected suite**

Run: `.venv\Scripts\python.exe -m pytest tests/ --collect-only -q`

Use the reported test count in both `README.md` and `AGENTS.md`. Keep the frontend file count and command aligned with every `frontend/tests/*.test.mjs` file.

- [ ] **Step 5: Run the complete test suites after the last behavior change**

Run: `.venv\Scripts\python.exe -m pytest tests/ -q`

Expected: all Python tests pass.

Run: `node --test --test-concurrency=1 frontend/tests/*.test.mjs`

Expected: all frontend tests pass.

- [ ] **Step 6: Run one bounded Command Code review of the final diff**

Run the repository review prompt once with model `deepseek/deepseek-v4-flash` and `--max-turns 100`. If the command fails for environment/auth reasons, make one bounded `cmdc status` probe and report the unavailable gate instead of retrying indefinitely.

- [ ] **Step 7: Inspect the scoped diff and report without committing**

Run: `git diff -- audio/io.py gui/web_api.py gui/tray.py frontend/src/lib/recorder.js frontend/src/components/Recorder.svelte frontend/src/lib/store.js tests/test_audio_io.py tests/test_web_api_recording.py tests/test_web_api_analysis.py tests/test_web_api_misc.py frontend/tests/recorder.test.mjs config.py README.md AGENTS.md ARCHITECTURE.md BACKEND.md FRONTEND.md docs/superpowers/plans/2026-08-13-retry-failed-recording-save.md`

Confirm no unrelated user change was reverted, summarize passing evidence, and leave the worktree uncommitted.

## Self-Review

- Spec coverage: session retention, retry UI, partial-track preservation, no premature transcription, safe close, docs, version, frontend build, Python/Node tests, and bounded review gate are all assigned to concrete tasks.
- Placeholder scan: the plan contains no deferred implementation markers or unspecified error-handling steps.
- Type consistency: `SessionSaveError.completed_paths`, `stop_recording().retryable`, `state = "save_error"`, `retrySave()`, and `prepare_close() -> bool` match across backend, frontend, tests, and documentation.

## Execution Results

- [x] Completed-track preservation and `SessionSaveError` implemented.
- [x] Frozen-session Retry lifecycle and safe-close refusal implemented.
- [x] Localized `save_error` recorder and stage-panel actions implemented.
- [x] Version and architecture/frontend/backend/user documentation synchronized.
- [x] 720 Python tests, 244 frontend tests, and the production frontend build passed.
- [ ] Command Code review unavailable: the single bounded `cmdc --help` environment probe timed out, so repository policy forbids retry loops.
