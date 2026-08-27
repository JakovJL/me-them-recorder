# First-Run Guide Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Get a new non-technical user to a running first recording in ~a minute: a three-step dialog wizard (scenario → mic check → path), heavy setup in the background, hand-off to the real screen.

**Architecture:** Backend owns the offer predicate and flags (`first_run_offer` in initial state, `complete_first_run_guide`, `test_microphone_start/stop`); frontend owns the wizard (`FirstRunGuide.svelte` on the existing `Dialog` shell) with the step machine extracted to a pure `frontend/src/lib/guide.js`. The cold-start LocalSetupDialog is retired; it remains the on-demand `needs_local_setup` fallback.

**Tech Stack:** Python 3.12 / pywebview bridge, sounddevice, Svelte 5 + Vite, pytest + node:test.

**Spec:** `docs/superpowers/specs/2026-08-27-first-run-guide-design.md`

## Global Constraints

- UI strings: every user-facing string in ALL 15 locales (`frontend/src/lib/i18n/locales/*.js`); i18n parity test must pass.
- Code/comments English; 4-space indent; `from __future__ import annotations`; dataclasses for data.
- pytest runs under the venv: `.venv\Scripts\python.exe -m pytest tests/ -v` (bare `pytest` fails on system Python — environment, not regression).
- Node tests: `node --test --test-concurrency=1 frontend/tests/…` (list all files incl. the new one).
- Frontend must be rebuilt after any `frontend/` change: `cd frontend && npm run build` (app loads `frontend/dist/`).
- Docs in the same commit as behavior: FRONTEND.md / BACKEND.md / README.md / AGENTS.md per the mapping in AGENTS.md.
- Version: keep `config.APP_VERSION` accurate; the final task bumps `0.1.0-alpha.155 → 0.1.0-alpha.156` and syncs README/AGENTS.
- Visual pass is MANDATORY before claiming UI done: run the app with `ME_THEM_DATA_DIR` pointed at a temp dir (existing override in `config.py`) — NEVER drive start/stop against the user's real profile.
- No AI/tool attribution in commits. Conventional prefixes. One review-gate run per diff (`tools/review.sh`; on Windows reproduce natively in PowerShell if the bash wrapper fails — environment failure ≠ diff finding).

---

### Task 1: Settings keys `first_run_guide_done` + `launch_count`

**Files:**
- Modify: `settings.py` (dataclass fields near `local_runtime_prompt_seen` line 163; validation `problems` section near line 215; the `merged` coercion block near the `global_hotkey_start` migration)
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: `Settings.first_run_guide_done: bool` (default False), `Settings.launch_count: int` (default 0). Later tasks read/write these.

- [ ] **Step 1: Write the failing tests** in `tests/test_settings.py` (append; follow the file's existing fixtures):

```python
def test_first_run_guide_defaults(tmp_path):
    settings = load_settings(tmp_path)  # mirror the file's existing load helper/fixture
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0

def test_first_run_guide_migrated_from_legacy_file(tmp_path):
    (tmp_path / "settings.json").write_text('{"mode": "call"}', encoding="utf-8")
    settings = load_settings(tmp_path)
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0

def test_first_run_guide_rejects_wrong_types(tmp_path):
    (tmp_path / "settings.json").write_text(
        '{"first_run_guide_done": "yes", "launch_count": "3"}', encoding="utf-8"
    )
    settings = load_settings(tmp_path)
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0
```

If `load_settings` is not the file's helper, use the same construction the neighboring tests use — the assertions stay identical.

- [ ] **Step 2: Run to verify failure**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -k first_run -v`
Expected: FAIL (`AttributeError`/unknown field).

- [ ] **Step 3: Implement**

In `settings.py`:
- Dataclass fields (next to `local_runtime_prompt_seen`):
```python
first_run_guide_done: bool = False
launch_count: int = 0
```
- Validation (in the `problems` checks):
```python
if not isinstance(self.first_run_guide_done, bool):
    problems.append("first_run_guide_done должно быть true или false")
if not isinstance(self.launch_count, int) or isinstance(self.launch_count, bool):
    problems.append("launch_count должно быть целым числом")
```
- In the `merged` migration block (next to the `global_hotkey_start` coercion):
```python
if not isinstance(merged.get("first_run_guide_done"), bool):
    merged["first_run_guide_done"] = False
if not isinstance(merged.get("launch_count"), int) or isinstance(merged.get("launch_count"), bool):
    merged["launch_count"] = 0
```

- [ ] **Step 4: Run to verify pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add settings.py tests/test_settings.py
git commit -m "feat: first-run guide settings keys"
```

---

### Task 2: `launch_count` increment + `first_run_offer` predicate in initial state

**Files:**
- Modify: `gui/web_api.py` (end of `WebApi.__init__`; the initial-state dict that already carries `"local_setup": self._initial_local_setup_plan()` around line 790)
- Test: `tests/test_web_api_first_run.py` (new; copy the WebApi construction fixture from `tests/test_web_api_glossary.py`)

**Interfaces:**
- Consumes: `Settings.first_run_guide_done` / `launch_count` (Task 1), `output.list_saved_meetings()`.
- Produces: initial state payload field `first_run_offer: "fresh" | "stuck" | None`; predicate `WebApi._first_run_offer() -> str | None`. Task 6 consumes the payload field.

- [ ] **Step 1: Write the failing tests** in `tests/test_web_api_first_run.py`:

```python
import output

def test_offer_fresh_on_first_launch(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    assert api._first_run_offer() == "fresh"

def test_offer_none_on_second_launch(api):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 2
    assert api._first_run_offer() is None

def test_offer_stuck_from_third_launch(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 3
    assert api._first_run_offer() == "stuck"

def test_offer_none_with_history(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [{"stem": "x"}])
    for count in (1, 5):
        api.settings.launch_count = count
        assert api._first_run_offer() is None

def test_offer_none_when_flag_set(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    api.settings.first_run_guide_done = True
    assert api._first_run_offer() is None

def test_initial_state_carries_offer(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    assert api.get_initial_state()["first_run_offer"] == "fresh"
```

(`api` is the fixture copied from `tests/test_web_api_glossary.py`; `output` import at top: `import output`.)

- [ ] **Step 2: Run to verify failure**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_first_run.py -v`
Expected: FAIL (`_first_run_offer` missing / key absent).

- [ ] **Step 3: Implement** in `gui/web_api.py`:

At the end of `WebApi.__init__` (settings are loaded there):
```python
self.settings.launch_count = int(self.settings.launch_count or 0) + 1
self._persist_settings()
```
New method (near `_initial_local_setup_plan`):
```python
def _first_run_offer(self) -> str | None:
    """Fresh install -> "fresh"; repeated empty launches -> "stuck" card."""
    if self.settings.first_run_guide_done:
        return None
    from output import list_saved_meetings
    try:
        if list_saved_meetings():
            return None
    except OSError:
        pass
    if self.settings.launch_count <= 1:
        return "fresh"
    if self.settings.launch_count >= 3:
        return "stuck"
    return None
```
In the initial-state dict (next to `"local_setup"`):
```python
"first_run_offer": self._first_run_offer(),
```

- [ ] **Step 4: Run to verify pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_first_run.py tests/test_settings.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_web_api_first_run.py
git commit -m "feat: first_run_offer predicate and launch counting"
```

---

### Task 3: `complete_first_run_guide` bridge method

**Files:**
- Modify: `gui/web_api.py` (next to `defer_local_setup`)
- Test: `tests/test_web_api_first_run.py`

**Interfaces:**
- Produces: `complete_first_run_guide() -> {"ok": True}`; sets `first_run_guide_done=True`, `local_runtime_prompt_seen=True`, persists. Task 7 calls it via `call('complete_first_run_guide')`.

- [ ] **Step 1: Failing test**

```python
def test_complete_guide_sets_flags(api):
    api.settings.first_run_guide_done = False
    api.settings.local_runtime_prompt_seen = False
    result = api.complete_first_run_guide()
    assert result == {"ok": True}
    assert api.settings.first_run_guide_done is True
    assert api.settings.local_runtime_prompt_seen is True

def test_complete_guide_refuses_while_busy(api, monkeypatch):
    monkeypatch.setattr(api, "_configuration_locked", lambda: True)
    result = api.complete_first_run_guide()
    assert result["ok"] is False
```

- [ ] **Step 2: Run → FAIL** (`complete_first_run_guide` missing)

- [ ] **Step 3: Implement** (mirror `defer_local_setup`'s guard/persist):

```python
def complete_first_run_guide(self) -> dict:
    """The guide (or its explicit dismissal) owns the cold-start prompts."""
    if self._configuration_locked():
        return {"ok": False, "error": _msg("error.waitCurrentOp")}
    self.settings.first_run_guide_done = True
    self.settings.local_runtime_prompt_seen = True
    self._persist_settings()
    return {"ok": True}
```

- [ ] **Step 4: Run → PASS.**
- [ ] **Step 5: Commit** `git add … && git commit -m "feat: complete_first_run_guide bridge method"`

---

### Task 4: Microphone test backend (`audio/mic_test.py` + bridge)

**Files:**
- Create: `audio/mic_test.py`
- Modify: `gui/web_api.py` (`__init__` state + two methods; lazy import of the audio helper keeps headless tests safe)
- Test: `tests/test_mic_test.py` (new)

**Interfaces:**
- Produces: `MicTest.start(device_index: int | None, on_level: Callable[[float], None]) -> None`, `MicTest.stop() -> None` (level = RMS-based 0..1); bridge `test_microphone_start(device=None) -> {"ok": True}` / `test_microphone_stop() -> {"ok": True}`; event kind `"mic_test_level"` with a float payload. Task 8 consumes the event.

- [ ] **Step 1: Failing tests** in `tests/test_mic_test.py`:

```python
from audio.mic_test import MicTest

class FakeStream:
    def __init__(self, *a, **k): self.started = False; self.closed = False
    def start(self): self.started = True
    def stop(self): pass
    def close(self): self.closed = True

def test_mic_test_streams_levels_and_closes(monkeypatch):
    monkeypatch.setattr("audio.mic_test.sd.InputStream", FakeStream)
    seen = []
    test = MicTest()
    test.start(None, seen.append)
    assert seen == []
    test._on_audio(type("F", (), {"__iter__": lambda s: iter([[0.5, -0.5]])})(), 0, None, None)
    assert len(seen) == 1 and 0.0 <= seen[0] <= 1.0
    test.stop()
    assert test._stream is None

def test_mic_test_start_twice_is_noop(monkeypatch):
    monkeypatch.setattr("audio.mic_test.sd.InputStream", FakeStream)
    test = MicTest()
    test.start(None, lambda v: None)
    test.start(None, lambda v: None)  # must not raise / not open a second stream
    test.stop()
```

Note: `numpy` is already a pinned dependency (`sounddevice` stack).

- [ ] **Step 2: Run → FAIL** (module missing).
- [ ] **Step 3: Implement** `audio/mic_test.py`:

```python
"""Short non-recording microphone probe for the first-run guide.

Opens one input device and streams RMS levels to a callback. Nothing is
written to disk — this is not a recording session.
"""
from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd


class MicTest:
    def __init__(self) -> None:
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._on_level = lambda value: None

    def start(self, device: int | None, on_level) -> None:
        with self._lock:
            if self._stream is not None:
                return
            self._on_level = on_level
            self._stream = sd.InputStream(
                device=device, channels=1, dtype="float32", samplerate=16000,
                callback=self._on_audio,
            )
            self._stream.start()

    def _on_audio(self, indata, frames, time_info, status) -> None:
        rms = float(np.sqrt(np.mean(np.square(indata))))
        self._on_level(min(1.0, rms * 4.0))

    def stop(self) -> None:
        with self._lock:
            if self._stream is None:
                return
            self._stream.stop()
            self._stream.close()
            self._stream = None
```

- [ ] **Step 4: Run → PASS.**
- [ ] **Step 5: Failing bridge tests** (in `tests/test_web_api_first_run.py`; mirror the event-reading fixture from `tests/test_web_api_live_streaming.py`):

```python
def test_microphone_test_lifecycle(api, monkeypatch):
    started = {}
    class FakeMicTest:
        def start(self, device, on_level): started["device"] = device; on_level(0.5)
        def stop(self): started["stopped"] = True
    monkeypatch.setattr("gui.web_api.MicTest", FakeMicTest)
    assert api.test_microphone_start() == {"ok": True}
    assert started["device"] is None
    assert api.test_microphone_stop() == {"ok": True}
    assert started["stopped"] is True

def test_microphone_test_start_error(api, monkeypatch):
    class Boom:
        def start(self, device, on_level): raise OSError("no device")
    monkeypatch.setattr("gui.web_api.MicTest", Boom)
    result = api.test_microphone_start()
    assert result["ok"] is False
    assert result["error"]["key"] == "error.micTestFailed"
```

- [ ] **Step 6: Run → FAIL, then implement** in `gui/web_api.py`:

Imports at top: `from audio.mic_test import MicTest`.
`__init__`: `self._mic_test: MicTest | None = None`.
Methods (near `defer_local_setup`):

```python
def test_microphone_start(self, device=None) -> dict:
    if self._configuration_locked():
        return {"ok": False, "error": _msg("error.waitCurrentOp")}
    if self._mic_test is not None:
        return {"ok": True}
    test = MicTest()

    def on_level(value: float) -> None:
        self._put("mic_test_level", round(float(value), 3))

    try:
        test.start(None if device in (None, "") else int(device), on_level)
    except Exception as exc:  # sounddevice raises OSError on missing/blocked devices
        return {"ok": False, "error": {"key": "error.micTestFailed", "params": {"message": str(exc)}}}
    self._mic_test = test
    return {"ok": True}

def test_microphone_stop(self) -> dict:
    if self._mic_test is not None:
        self._mic_test.stop()
        self._mic_test = None
    return {"ok": True}
```

Also add the locale-agnostic message key `error.micTestFailed` to all 15 locales (Task 9 does the batch; add `en` + `ru` now so tests/messages resolve: en `'Could not open the microphone: {{message}}'`, ru `'Не удалось открыть микрофон: {{message}}'`).

- [ ] **Step 7: Run full pytest → PASS.**
- [ ] **Step 8: Commit** `git add audio/mic_test.py gui/web_api.py tests/test_mic_test.py tests/test_web_api_first_run.py frontend/src/lib/i18n/locales/en.js frontend/src/lib/i18n/locales/ru.js && git commit -m "feat: non-recording microphone test backend"`

---

### Task 5: Frontend step machine `frontend/src/lib/guide.js` + node tests

**Files:**
- Create: `frontend/src/lib/guide.js`
- Test: `frontend/tests/guide.test.mjs` (new → Node test files 15 → 16; README/AGENTS counts updated in Task 10)

**Interfaces:**
- Produces: `GUIDE_STEPS = ['scenario','mic','path']`, `nextStep(step) -> step|null`, `canAdvance(step, {mode, micSeen, pathReady}) -> boolean`. Task 7 consumes.

- [ ] **Step 1: Failing tests** `frontend/tests/guide.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { GUIDE_STEPS, nextStep, canAdvance } from '../src/lib/guide.js';

test('steps flow scenario -> mic -> path -> null', () => {
  assert.deepEqual(GUIDE_STEPS, ['scenario', 'mic', 'path']);
  assert.equal(nextStep('scenario'), 'mic');
  assert.equal(nextStep('mic'), 'path');
  assert.equal(nextStep('path'), null);
});

test('canAdvance gates each step on its own fact', () => {
  assert.equal(canAdvance('scenario', { mode: 'call' }), true);
  assert.equal(canAdvance('scenario', { mode: 'room' }), true);
  assert.equal(canAdvance('scenario', { mode: '' }), false);
  assert.equal(canAdvance('mic', { micSeen: true }), true);
  assert.equal(canAdvance('mic', { micSeen: false }), false);
  assert.equal(canAdvance('path', { pathReady: true }), true);
  assert.equal(canAdvance('path', { pathReady: false }), false);
});
```

- [ ] **Step 2: Run → FAIL.**
- [ ] **Step 3: Implement:**

```js
// First-run guide step machine: pure, node-testable. The wizard cannot
// advance past a step until that step produced its one fact.
export const GUIDE_STEPS = ['scenario', 'mic', 'path'];

export function nextStep(step) {
  const index = GUIDE_STEPS.indexOf(step);
  return index >= 0 && index < GUIDE_STEPS.length - 1 ? GUIDE_STEPS[index + 1] : null;
}

export function canAdvance(step, { mode = '', micSeen = false, pathReady = false } = {}) {
  if (step === 'scenario') return mode === 'call' || mode === 'room';
  if (step === 'mic') return Boolean(micSeen);
  if (step === 'path') return Boolean(pathReady);
  return false;
}
```

- [ ] **Step 4: Run → PASS** (`node --test frontend/tests/guide.test.mjs`).
- [ ] **Step 5: Commit** the pair.

---

### Task 6: `guideState` store + startup gating + stuck/settings variants

**Files:**
- Modify: `frontend/src/lib/store.js` (new store near `themName`/meeting stores), `frontend/src/lib/bridge.js` (initial state mapping: where `local_setup` from `get_initial_state` is consumed), `frontend/src/App.svelte` (open on offer)
- Test: extend `frontend/tests/guide.test.mjs`? — store wiring is covered by Task 10's visual pass; add one node assertion that `bridge` maps the payload:

```js
// append to guide.test.mjs
import { guideState } from '../src/lib/store.js';
import { applyEvent } from '../src/lib/bridge.js';

test('initial first_run_offer maps to the guide store', async () => {
  const { get } = await import('svelte/store');
  guideState.set({ open: false, variant: null, step: 'scenario', mode: '', micSeen: false, pathKind: '', pathReady: false, handoffPending: false });
  applyEvent({ kind: 'first_run_offer', payload: 'stuck' });
  assert.equal(get(guideState).variant, 'stuck');
});
```

(If the mapping is done in `init()` instead of an event kind, test it by invoking the same exported helper — implement the mapping as an exported `applyFirstRunOffer(offer)` in `bridge.js` so it is testable.)

**Interfaces:**
- Produces: `guideState = writable({ open, variant: 'fresh'|'stuck'|'settings'|null, step, mode, micSeen, pathKind: 'local'|'cloud'|'', pathReady, handoffPending })`; `bridge.applyFirstRunOffer(offer)`; event kind `mic_test_level` → new `micTestLevel` writable (add here too). Task 7/8 consume.

- [ ] Steps: failing test → implement mapping + stores → pass → commit. Implementation sketch:

```js
// store.js
export const guideState = writable({ open: false, variant: null, step: 'scenario', mode: '', micSeen: false, pathKind: '', pathReady: false, handoffPending: false });
export const micTestLevel = writable(0);
// bridge.js (state mapping section)
case 'mic_test_level': micTestLevel.set(Number(ev.payload) || 0); break;
// exported:
export function applyFirstRunOffer(offer) {
  guideState.update((s) => ({ ...s, variant: offer || null, open: offer === 'fresh' || offer === 'stuck' }));
}
```

`App.svelte`: after `init()` resolves the initial state, call `applyFirstRunOffer(initial.first_run_offer)`; render `<FirstRunGuide />` next to `<LocalSetupDialog />`.

---

### Task 7: `FirstRunGuide.svelte` — the wizard

**Files:**
- Create: `frontend/src/components/FirstRunGuide.svelte` (uses `Dialog` shell: props `title`, `subtitle`, `onClose`, `size='md'`, body/footer slots)
- Modify: `frontend/src/App.svelte` (mount)
- Test: visual (Task 10) + node step machine (Task 5)

**Interfaces:**
- Consumes: `GUIDE_STEPS/nextStep/canAdvance`, `guideState`, `micTestLevel`, bridge `set_mode`, `test_microphone_start/stop`, `get_local_setup_plan`, `download_model`, `verify_credentials`, `set_engine`, `set_model`, `complete_first_run_guide`, `modelDownload` store (progress).
- Produces: `guideState.handoffPending = true` on finish (Task 8).

Behavior (all strings via `$t`, keys listed in Task 9):
1. **variant 'stuck'** renders the compact card: title «Настроить Me/Them за минуту?» + [Настроить] (→ step 'scenario') + [Не надо] (`complete_first_run_guide()` then close — stops asking for good).
2. **scenario**: two selectable cards (Call «Онлайн-звонки: микрофон + звук системы» / Room «Встречи в комнате: только микрофон»); picking calls `set_mode(mode)`, stores `mode` in `guideState`; backend rejection (`error.roomNeedsGpu`) shows inline under the room card. Continue enabled by `canAdvance`.
3. **mic**: on entry `test_microphone_start()`; meter binds `micTestLevel` (bar height 8–100%); device name from the existing `devices` store; `micSeen` becomes true on the first level > 0.02; on exit (Next or dialog close) `test_microphone_stop()`. Start failure renders `error.micTestFailed` message + Windows-settings hint; Continue stays available.
4. **path**: two cards.
   - Local: on select → `set_engine('local')` + `set_model('whisper-small')` + `download_model('whisper-small')`; card shows the plan from `get_local_setup_plan('local', mode)` (component name + 480 MB) and live progress from the existing `modelDownload` store; `pathReady = true` once the download has started (honest: progress continues in background, preparing state on the dial if the user beats it).
   - Cloud: key input → `verify_credentials(key, '')` → on ok `set_engine('groq')`; `pathReady = true`; inline error on failure.
5. **finish**: `complete_first_run_guide()`; `guideState` ← open:false, handoffPending:true.

Markup skeleton (real structure, styles follow the app's card language):

```svelte
<script>
  import Dialog from './Dialog.svelte';
  import { get } from 'svelte/store';
  import { guideState, micTestLevel, modelDownload, toasts } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { nextStep, canAdvance } from '../lib/guide.js';
  import { t, msg } from '../lib/i18n.svelte.js';

  function close() { call('test_microphone_stop'); guideState.update((s) => ({ ...s, open: false })); }
  async function finish() {
    await call('complete_first_run_guide');
    guideState.update((s) => ({ ...s, open: false, handoffPending: true }));
  }
  async function advance() {
    const s = get(guideState);
    if (!canAdvance(s.step, s)) return;
    guideState.update((cur) => ({ ...cur, step: nextStep(cur.step) }));
    if (get(guideState).step === 'mic') await call('test_microphone_start');
  }
  // … step bodies bind guideState fields per the behavior above
</script>

{#if $guideState.open}
  <Dialog title={$t($guideState.variant === 'stuck' ? 'guide.stuckTitle' : 'guide.title')}
          onClose={close} size="md" backdropClickable={false}>
    {#if $guideState.variant === 'stuck' && $guideState.step === 'scenario'}
      <!-- compact stuck card: lead + [Настроить] [Не надо] -->
    {:else if $guideState.step === 'scenario'}
      <!-- two scenario cards -->
    {:else if $guideState.step === 'mic'}
      <!-- device name, meter bound to $micTestLevel, error slot -->
    {:else}
      <!-- local/cloud path cards -->
    {/if}
    {#if $guideState.variant !== 'stuck' || $guideState.step !== 'scenario'}
      <button slot="footer" class="btn btn-primary" disabled={!canAdvance($guideState.step, $guideState)}
              on:click={advance}>{$t($guideState.step === 'path' ? 'guide.finish' : 'guide.continue')}</button>
    {/if}
  </Dialog>
{/if}
```

The implementer fills the three step bodies with the app's card styles (copy the button-card pattern from `ActionRow.svelte`); every string from Task 9's key list.

- [ ] Steps: implement → `npm run build` zero errors → node suite → commit.

---

### Task 8: Hand-off pulse + toast on the real screen

**Files:**
- Modify: `frontend/src/components/Recorder.svelte` (reactive block near the existing `recordTitle`)

**Interfaces:**
- Consumes: `guideState.handoffPending` (Task 7).

- [ ] Implement:

```js
  // One-shot hand-off: when the guide finishes, point at the real button.
  let handoffPulseDone = false;
  $: if ($guideState.handoffPending && !handoffPulseDone && idle) {
    handoffPulseDone = true;
    guideState.update((s) => ({ ...s, handoffPending: false }));
    const startKey = String($settings.global_hotkey_start || '').trim();
    showToast(t('guide.handoff', { key: startKey ? startKey.toUpperCase() : '' }), 'info');
  }
```

(`guideState`/`t`/`$settings` imports as needed; the dial pulse reuses the existing `ignite` animation class by adding `class:ignite={… || handoffActive}` for ~3 s, or simply the toast if the ignite latch proves fiddly — decide at implementation, visual pass arbitrates.)

- [ ] `npm run build` + node suite → commit.

---

### Task 9: i18n — all guide strings in all 15 locales

**Files:**
- Modify: `frontend/src/lib/i18n/locales/*.js` (15 files)

Keys (en / ru shown; translate the other 13 in the same batch — mirror the established per-locale style):

| Key | en | ru |
|---|---|---|
| `guide.title` | `Set up Me/Them in a minute` | `Настроим Me/Them за минуту` |
| `guide.stuckTitle` | `Finish setting up Me/Them?` | `Донастроить Me/Them?` |
| `guide.scenarioLead` | `Where will you record?` | `Где будете записывать?` |
| `guide.scenarioCall` | `Online calls — mic + system audio` | `Онлайн-звонки — микрофон + звук системы` |
| `guide.scenarioRoom` | `In-room meetings — mic only` | `Встречи в комнате — только микрофон` |
| `guide.micLead` | `Check your microphone` | `Проверим микрофон` |
| `guide.micHint` | `Speak normally — the bar should move.` | `Говорите как обычно — полоса должна двигаться.` |
| `guide.micSilent` | `No input yet — check the device or Windows mic access.` | `Звука нет — проверьте устройство или доступ к микрофону в Windows.` |
| `guide.pathLead` | `How should we transcribe?` | `Как расшифровываем?` |
| `guide.pathLocal` | `Local & private — Whisper small, 480 MB, downloads now` | `Локально и приватно — Whisper small, 480 МБ, скачаем сейчас` |
| `guide.pathLocalQuality` | `Smaller model for a fast start — switch to a larger one in the sidebar anytime.` | `Меньшая модель для быстрого старта — на большую переключитесь в сайдбаре в любой момент.` |
| `guide.pathCloud` | `Cloud Groq — needs an API key, audio is sent to the provider` | `Облачный Groq — нужен API-ключ, аудио уходит в облако` |
| `guide.keyPlaceholder` | `Paste your Groq API key` | `Вставьте Groq API-ключ` |
| `guide.continue` | `Continue` | `Дальше` |
| `guide.finish` | `Done — start recording` | `Готово — к записи` |
| `guide.handoff` | `Press the dot to record{{key}}` | `Жмите на точку, чтобы записать{{key}}` |
| `guide.stuckLead` | `You opened the app a few times but no recording yet — want the 1-minute setup?` | `Вы уже открывали приложение, но записей пока нет — пройти настройку за минуту?` |
| `guide.stuckNo` | `Not now` | `Не сейчас` |
| `guide.roomBlocked` | `Room mode needs an NVIDIA GPU — this machine does not have one.` | `Режим комнаты требует NVIDIA GPU — на этой машине его нет.` |

Batch-edit with the node-script pattern (anchor-insert before `'guide.`-adjacent keys or before `'history.copyAll'`; preserve each file's base indent — capture it from an existing line, never assume 2 spaces).

- [ ] Verify: i18n parity test green; commit.

---

### Task 10: Docs, version bump, full verification, visual pass

**Files:**
- Modify: `config.py` (APP_VERSION `0.1.0-alpha.155 → 0.1.0-alpha.156`), `README.md` (+version, Node test files 15 → 16), `AGENTS.md` (version, test files count), `FRONTEND.md` (FirstRunGuide/guide.js/guideState/mic_test_level/first_run_offer, new bridge methods), `BACKEND.md` (mic test, settings keys, predicate)

- [ ] **Step 1: Full pytest + node suite green.**
- [ ] **Step 2: `npm run build` zero errors.**
- [ ] **Step 3: Visual pass (HARD RULE)** — isolated storage:

```powershell
$env:ME_THEM_DATA_DIR = "$env:TEMP\me-them-guide-test"
.venv\Scripts\pythonw.exe app.py   # fresh install: guide dialog must appear
```

Capture and LOOK at: fresh dialog step 1; step 2 meter moving (speak/tap); step 3 local card with 480 MB + progress; hand-off (pulse/toast); stuck card (edit `launch_count: 5` in the temp settings.json, relaunch); Settings → General re-run entry. Then `Stop-Process` the instance, remove the temp dir, relaunch normally to confirm the real profile is untouched.

- [ ] **Step 4: Gate + commit**

```bash
git add -A && git commit -m "feat: first-run guide (scenario, mic check, background setup)

Bump 0.1.0-alpha.155 → 0.1.0-alpha.156."
```

---

## Self-review notes

- Spec coverage: journey steps 1–4 → Tasks 7/8; predicate/flags → Tasks 2–3; mic test → Task 4; stuck + re-run → Tasks 6/7; LocalSetupDialog cold-start retirement → Task 7 (`complete_first_run_guide` sets `local_runtime_prompt_seen`, so `_initial_local_setup_plan` stops firing; the dialog itself stays for `needs_local_setup`); i18n → Task 9; docs/version/visual → Task 10; storage isolation → existing `ME_THEM_DATA_DIR` (spec's "env override" item already satisfied).
- Known decision left to implementation (explicit, not a placeholder): the hand-off dial pulse uses the existing `ignite` animation if it latches cleanly, else toast-only — Task 10's visual pass decides.
