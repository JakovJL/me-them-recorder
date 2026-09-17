# Models Tab Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn Settings → Models into an honest, compact inventory: every engine's models always visible, one row per model family with a quant control, the compute device and what it enables at the top, a usable selection action, and no duplicated or technical text.

**Architecture:** The Models and AI bodies leave the 2591-line `SettingsDialog.svelte` for their own section components (removing the `{#if activeSection === 'models' || 'ai'}` + `hidden=` coupling). All naming/grouping/hardware decisions move into one pure module, `frontend/src/lib/models-view.js`, which the tab, the history chips, and the sidebar option builders share. Selection reuses the existing `selectTranscriptionModel(option)` flow and the atomic `set_engine(engine, model)` bridge call — no new public `WebApi` method. The backend gains only a read-only hardware probe (`gpu_name`, `gpu_vram_bytes`) in `runtime_manager.runtime_snapshot()`.

**Tech Stack:** Python 3.12, pytest, pywebview bridge, Svelte 5 + Vite, `node --test`, Windows registry / `nvidia-smi` probing.

**Spec:** `docs/superpowers/specs/2026-09-16-models-tab-redesign-design.md`

## Global Constraints

- The sidebar (`Sidebar.svelte`, the Type/Model toggle and the live module) is **not** touched. Every change is inside the Settings dialog and shared pure helpers.
- Version bump happens only in Task 9: `config.APP_VERSION`
  `0.1.0-alpha.227` → `0.1.0-alpha.228`; sync the README "Current release"
  line and the `AGENTS.md` release note in the same commit.
- `FRONTEND.md`'s Models-tab paragraph is updated in the **same commit** as the
  markup change (Task 6); `README.md`/`AGENTS.md` feature text and any test-count
  changes land in Task 9.
- TDD: write the failing test, run it to see RED, then implement. Backend tests
  run from the repo root with the virtualenv:
  `.venv\Scripts\python.exe -m pytest tests/<file> -v`.
- Frontend tests run from `frontend/`:
  `node --test --test-concurrency=1 tests/models.test.mjs tests/primitives.test.mjs tests/transcription.test.mjs tests/live-sidebar.test.mjs tests/i18n.test.mjs`
  and the full suite before the final commit (see Task 8).
- Run `cd frontend && npm run build` after every task that touches `frontend/`.
- Every new UI string is added in all 15 locale dictionaries through the shared
  block `frontend/src/lib/i18n/locales/models-feature.js` (one object per locale,
  imported and spread by each dictionary, exactly like `nemotron-feature.js`).
- Windows: bash on this box may be WSL; run `tools/review.sh` from PowerShell
  (or reproduce its prompt with `cmdc -p`) once per diff before committing.
  Exit 2 findings are advisory — fix only real ones, then commit.
- Commit messages are English, conventional, no AI/tool attribution.

---

### Task 1: Hardware probe in the backend

**Status:** ✅ implemented 2026-09-16 (uncommitted). Real-machine check:
`gpu_info()` → `{'name': 'NVIDIA GeForce RTX 3050 Ti Laptop GPU', 'vram_bytes': 4294967296}`.

**Files:**
- Modify: `runtime_manager.py` (`has_nvidia_gpu` ~189, `runtime_snapshot` ~377)
- Test: `tests/test_runtime_manager.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `runtime_manager.gpu_info() -> dict` with
  `{"name": str, "vram_bytes": int | None}` and
  `reset_gpu_info_cache() -> None`; `runtime_snapshot()` gains the keys
  `gpu_name` (str, `""` when unknown) and `gpu_vram_bytes` (int or `None`).
  Tasks 2/6 read `modelsState.runtime.gpu_name` / `.gpu_vram_bytes`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_runtime_manager.py`:

```python
def test_gpu_info_parses_nvidia_smi(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(
        runtime_manager, "_nvidia_smi_rows", lambda: "NVIDIA GeForce RTX 3050, 4096"
    )

    assert runtime_manager.gpu_info() == {
        "name": "NVIDIA GeForce RTX 3050",
        "vram_bytes": 4096 * 1024**2,
    }


def test_gpu_info_falls_back_to_the_display_class_registry(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", lambda: "")
    monkeypatch.setattr(
        runtime_manager,
        "_nvidia_registry_adapter",
        lambda: ("NVIDIA GeForce RTX 3050 Laptop GPU", 4 * 1024**3),
    )

    assert runtime_manager.gpu_info() == {
        "name": "NVIDIA GeForce RTX 3050 Laptop GPU",
        "vram_bytes": 4 * 1024**3,
    }


def test_gpu_info_degrades_without_tools_or_registry(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", lambda: "")
    monkeypatch.setattr(runtime_manager, "_nvidia_registry_adapter", lambda: None)

    assert runtime_manager.gpu_info() == {"name": "", "vram_bytes": None}


def test_gpu_info_never_raises_when_probing_fails(monkeypatch):
    runtime_manager.reset_gpu_info_cache()

    def boom():
        raise OSError("no nvidia-smi")

    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", boom)

    assert runtime_manager.gpu_info() == {"name": "", "vram_bytes": None}


def test_runtime_snapshot_exposes_adapter_and_vram(monkeypatch, tmp_path):
    monkeypatch.setattr(
        runtime_manager,
        "gpu_info",
        lambda: {"name": "NVIDIA GeForce RTX 3050", "vram_bytes": 4096},
    )

    snapshot = runtime_manager.runtime_snapshot(tmp_path)

    assert snapshot["gpu_name"] == "NVIDIA GeForce RTX 3050"
    assert snapshot["gpu_vram_bytes"] == 4096
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime_manager.py -v -k gpu_info or snapshot_exposes_adapter`

Expected: FAIL — `AttributeError: module 'runtime_manager' has no attribute 'gpu_info'`.

- [ ] **Step 3: Implement the probe**

In `runtime_manager.py`, next to `_nvidia_in_pci_registry` (both helpers must
swallow every OS error and never raise):

```python
_GPU_INFO_CACHE: dict | None = None


def _nvidia_smi_rows() -> str:
    """``nvidia-smi`` first line as ``"<name>, <MiB>"``, or ``""``.

    The driver tool ships with every NVIDIA driver, so this is the cheapest
    accurate source for both the adapter name and its VRAM; the console window
    is suppressed on Windows.
    """
    # subprocess.run(..., capture_output=True, timeout=5, creationflags=...)
    # -- parse "name, memory.total [MiB]" from --format=csv,noheader,nounits.


def _nvidia_registry_adapter() -> tuple[str, int] | None:
    """Adapter description + VRAM from the display class key.

    ``HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-...}\0000`` holds
    ``DriverDesc`` (name) and ``HardwareInformation.qwMemorySize`` (a 64-bit
    REG_BINARY), the reliable >4 GB VRAM source when ``nvidia-smi`` is absent.
    """


def gpu_info() -> dict:
    """``{"name": str, "vram_bytes": int | None}``, cached for the session."""
    global _GPU_INFO_CACHE
    if _GPU_INFO_CACHE is not None:
        return dict(_GPU_INFO_CACHE)
    info = {"name": "", "vram_bytes": None}
    try:
        rows = _nvidia_smi_rows()
        ...
    except Exception:  # noqa: BLE001 - a probe must never break the app
        info = {"name": "", "vram_bytes": None}
    _GPU_INFO_CACHE = dict(info)
    return dict(info)


def reset_gpu_info_cache() -> None:
    """Forget the cached adapter probe (tests, device hot-plug diagnostics)."""
    global _GPU_INFO_CACHE
    _GPU_INFO_CACHE = None
```

Then in `runtime_snapshot()` add to the returned dict (next to `"nvidia_gpu"`):

```python
        **_gpu_snapshot_fields(),
```

or, explicitly:

```python
        "gpu_name": gpu_info()["name"],
        "gpu_vram_bytes": gpu_info()["vram_bytes"],
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime_manager.py -v`

Expected: PASS, including the existing `has_nvidia_gpu` tests.

- [ ] **Step 5: Commit**

```bash
git add runtime_manager.py tests/test_runtime_manager.py
git commit -m "feat: expose the detected adapter and its VRAM"
```

---

### Task 2: One pure module for names, families, and hardware

**Status:** ✅ implemented 2026-09-16 (uncommitted).

**Contract correction (applied):** `computeView` returns `runtimeReady`
(`runtime.installed`) instead of the planned `liveAvailable` — live readiness is
the Live Runtime's own flag (`live_streaming.runtime.ready`), which the section
already holds, and conflating the two would have made the compute card claim a
capability the install state does not back. The plan's test snippet was updated
in the same pass.

**Files:**
- Create: `frontend/src/lib/models-view.js`
- Modify: `frontend/src/lib/transcription.js` (`nemotronQuant`, `nativeModelLabel`)
- Modify: `frontend/src/lib/local-models.js` (`nemotronModelOptions`, `nativeModelLabel`)
- Test: `frontend/tests/models.test.mjs`, `frontend/tests/transcription.test.mjs`

**Interfaces:**
- Consumes: `modelsState.models` (Whisper/pyannote), `modelsState.live_streaming.models` (streaming + offline catalog), `modelsState.runtime` (Task 1), `settings.local_device`.
- Produces (used by Tasks 4–7):
  - `quantShort(quant) -> 'Q4' | 'Q5' | 'Q8' | ''`
  - `nativeModelLabel(model) -> string`
  - `nemotronFamilyLabel(model) -> string`
  - `languageSummary(languages) -> '' | 'EN' | 'RU' | 'multilingual'` (drives the row badge)
  - `modelFamilies(models, { streaming }) -> Family[]` where
    `Family = { key, label, activeId, quants: [{ id, quant, short, downloaded, downloading, percent, downloadBytes, languages }] }`
  - `familyForModel(families, modelId) -> Family | null`
  - `computeView(runtime, settings) -> { device, adapterName, vramBytes, runtimeReady, modes: { call, room, online }, liveAvailable }`
  - `filterFamilies(families, filter)` with `filter ∈ {'all','whisperx','nemotron','native','pyannote'}`
  - `missingRequirements(input) -> [{ groupKey, reasonKey, params }]`

- [ ] **Step 1: Write the failing tests**

In `frontend/tests/models.test.mjs`, add a `describe('models view')` block:

```js
  describe('models view', () => {
    const streaming = [
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q4_K_M', downloaded: true, download_bytes: 495, languages: ['auto', 'en'] },
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q5_K_M', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q5_K_M', downloaded: false, download_bytes: 559, languages: ['auto', 'en'] },
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q8_0', downloaded: false, download_bytes: 751, languages: ['auto', 'en'] },
    ];
    const offline = [
      { id: 'parakeet-tdt-0.6b-v3-Q5_K_M', display_name: 'Parakeet TDT 0.6B v3', quant: 'Q5_K_M', downloaded: true, download_bytes: 548, languages: ['en', 'ru'] },
      { id: 'parakeet-tdt-0.6b-v3-Q8_0', display_name: 'Parakeet TDT 0.6B v3', quant: 'Q8_0', downloaded: false, download_bytes: 739, languages: ['en', 'ru'] },
      { id: 'gigaam-v3-e2e-rnnt-Q8_0', display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0', downloaded: false, download_bytes: 273, languages: ['ru'] },
    ];

    test('one family per model with its quants in catalog order', () => {
      const families = modelFamilies(streaming, { streaming: true });
      assert.equal(families.length, 1);
      assert.equal(families[0].label, 'Nemotron 3.5 0.6B');
      assert.deepEqual(families[0].quants.map((q) => q.short), ['Q4', 'Q5', 'Q8']);
      assert.equal(families[0].quants[0].downloaded, true);
      assert.equal(families[0].quants[1].downloadBytes, 559);
    });

    test('offline families group by display name, never by family prefix', () => {
      const families = modelFamilies(offline, { streaming: false });
      assert.deepEqual(families.map((f) => f.label), ['Parakeet TDT 0.6B v3', 'GigaAM v3 e2e-RNNT']);
      assert.deepEqual(families[1].quants.map((q) => q.short), ['Q8']);
    });

    test('familyForModel locates the active quant family or nothing', () => {
      const families = modelFamilies(streaming, { streaming: true });
      assert.equal(familyForModel(families, 'nemotron-3.5-asr-streaming-0.6b-Q8_0'), families[0]);
      assert.equal(familyForModel(families, 'parakeet-tdt-0.6b-v3-Q5_K_M'), null);
    });

    test('quantShort and languageSummary drive the row badges', () => {
      assert.equal(quantShort('Q4_K_M'), 'Q4');
      assert.equal(quantShort('Q8_0'), 'Q8');
      assert.equal(quantShort(''), '');
      assert.equal(languageSummary(['en']), 'EN');
      assert.equal(languageSummary(['ru']), 'RU');
      assert.equal(languageSummary(['en', 'ru']), 'multilingual');
      assert.equal(languageSummary(null), '');
    });

    test('computeView reports what the chosen device enables', () => {
      const cuda = computeView({ nvidia_gpu: true, device: 'cuda', installed: true, gpu_name: 'NVIDIA GeForce RTX 3050', gpu_vram_bytes: 4096 }, { local_device: 'auto' });
      assert.equal(cuda.device, 'cuda');
      assert.equal(cuda.adapterName, 'NVIDIA GeForce RTX 3050');
      assert.deepEqual(cuda.modes, { call: true, room: true, online: true });
      assert.equal(cuda.liveAvailable, true);

      const cpu = computeView({ nvidia_gpu: false, device: 'cpu', installed: true, gpu_name: '', gpu_vram_bytes: null }, { local_device: 'cpu' });
      assert.equal(cpu.device, 'cpu');
      assert.deepEqual(cpu.modes, { call: true, room: false, online: false });
      assert.equal(cpu.liveAvailable, true, 'the streaming engine runs on processor too');
    });

    test('filterFamilies narrows to one group without reordering', () => {
      const all = [
        ...modelFamilies(streaming, { streaming: true }),
        ...modelFamilies(offline, { streaming: false }),
      ];
      assert.equal(filterFamilies(all, 'all').length, 3);
      assert.deepEqual(filterFamilies(all, 'native').map((f) => f.label), ['Parakeet TDT 0.6B v3', 'GigaAM v3 e2e-RNNT']);
      assert.deepEqual(filterFamilies(all, 'nemotron').map((f) => f.label), ['Nemotron 3.5 0.6B']);
    });

    test('missingRequirements lists only what is actually absent', () => {
      const reasons = missingRequirements({
        settings: { engine: 'local', analysis_provider: 'openrouter', live_transcription: false },
        state: {
          models: [
            { kind: 'whisper', size_id: 'medium', name: 'Whisper medium', downloaded: true },
            { kind: 'pyannote', downloaded: false },
          ],
          active_whisper: 'medium',
          live_streaming: { models: [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', downloaded: false }], runtime: { ready: false } },
        },
        credentials: { openrouter: true },
      });
      assert.deepEqual(reasons.map((r) => r.reasonKey), ['settings.modelsReasonSpeakersMissing']);
    });
  });
```

In `frontend/tests/transcription.test.mjs`, add:

```js
    test('history chips decode nemotron and native ids through the shared helpers', () => {
      assert.equal(
        transcriptionModelLabel({ engine: 'nemotron', model_id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0' }),
        'Nemotron 3.5 0.6B · Q8',
      );
      assert.equal(
        transcriptionModelLabel({ engine: 'native', model_id: 'parakeet-tdt-0.6b-v3-Q5_K_M' }),
        'Parakeet TDT 0.6B v3 · Q5',
      );
    });
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`): `node --test --test-concurrency=1 tests/models.test.mjs tests/transcription.test.mjs`

Expected: FAIL — `models-view.js` does not exist.

- [ ] **Step 3: Implement the module**

`frontend/src/lib/models-view.js`:

```js
// Pure model-view helpers: naming, quant families, and hardware capability.
// Kept free of store/Svelte imports so every decision here is Node-testable
// and shared by the Settings tab, the history chips, and the sidebar options.

export function quantShort(quant) {
  return String(quant || '').replace('_K_M', '').replace('_0', '');
}

export function nativeModelLabel(model) { /* display_name || id + · Q5 */ }
export function nemotronFamilyLabel() { return 'Nemotron 3.5 0.6B'; }
export function languageSummary(languages) { /* one → code, many → 'multilingual' */ }

export function modelFamilies(models, { streaming }) {
  // group by (streaming ? model.family : model.display_name || model.id),
  // preserve catalog order, map each entry to a quant descriptor.
}

export function familyForModel(families, modelId) { /* find owning family */ }

export function computeView(runtime, settings) {
  // device = runtime.device ('cuda'|'cpu'); modes.room/online = device === 'cuda';
  // liveAvailable = runtime.installed; adapterName = runtime.gpu_name || ''.
}

export function filterFamilies(families, filter) { /* 'all' passes everything */ }

export function missingRequirements({ settings, state, credentials }) {
  // The same rules as modelCapabilityReadiness, returned as reason keys with
  // params so the attention card and the group headers share one source.
}
```

Then delete the duplicated decoders: `transcription.js` imports `quantShort`
and `nativeModelLabel` from `./models-view.js` (the hardcoded `gigaam-`/
`parakeet-` prefix table moves there), and `local-models.js` imports them for
`nemotronModelOptions` / `nativeModelLabel` instead of re-implementing the
`.replace('_K_M', '').replace('_0', '')` chain. `modelCapabilityReadiness` stays
exported and unchanged in shape; `missingRequirements` is built on the same
inputs.

- [ ] **Step 4: Run the tests to verify they pass**

Run (from `frontend/`): `node --test --test-concurrency=1 tests/models.test.mjs tests/transcription.test.mjs tests/live-sidebar.test.mjs`

Expected: PASS.

- [ ] **Step 5: Build and commit**

```bash
cd frontend && npm run build
cd .. && git add frontend/src/lib/models-view.js frontend/src/lib/transcription.js frontend/src/lib/local-models.js frontend/tests/models.test.mjs frontend/tests/transcription.test.mjs
git commit -m "refactor: one module owns model naming and hardware capability"
```

---

### Task 3: i18n block for the new tab

**Status:** ✅ implemented 2026-09-16 (uncommitted).

**Scope correction (applied):** this task only **adds** `models-feature.js`
(31 keys × 15 locales) plus two parity tests in `tests/i18n.test.mjs`. Retiring
the superseded keys moved to Task 6: deleting them while `SettingsModelsSection`
still referenced them would have rendered raw key strings in the running app.
Retire each key in the same commit as the markup that stops using it.

**Files:**
- Create: `frontend/src/lib/i18n/locales/models-feature.js`
- Modify: all 15 `frontend/src/lib/i18n/locales/<lang>.js` (import + spread)
- Modify: `frontend/src/lib/i18n/locales/en.js` and the other 14 dictionaries (delete retired keys)
- Test: `frontend/tests/i18n.test.mjs`

**Interfaces:**
- Produces: every key below, present in all 15 locales; the retired keys are gone
  from all dictionaries.

- [ ] **Step 1: Add the block and wire it in**

Create `models-feature.js` following the `nemotron-feature.js` shape
(`const feature = { en: {...}, ru: {...}, ... }; export default feature;`) with
these keys in all 15 locales (English values shown — translate the rest,
matching each locale's tone):

```js
    'settings.modelsComputeTitle': 'Compute',
    'settings.modelsComputeAdapterNone': 'Processor only — no NVIDIA GPU detected',
    'settings.modelsComputeVram': '{{size}} VRAM',
    'settings.modelsComputeCuda': 'NVIDIA GPU runtime: Call, Room, and Online room are available.',
    'settings.modelsComputeCpu': 'CPU runtime: Call only. Room and Online room need an NVIDIA GPU.',
    'settings.modelsComputeNoRuntime': 'Local inference is not installed yet.',
    'settings.modelsFilterLabel': 'Show',
    'settings.modelsFilterAll': 'All',
    'settings.modelsFilterWhisperx': 'WhisperX',
    'settings.modelsFilterNemotron': 'Nemotron',
    'settings.modelsFilterNative': 'Parakeet/GigaAM',
    'settings.modelsFilterSpeakers': 'Speakers',
    'settings.modelsAttentionTitle': 'Needs attention',
    'settings.modelsReasonNothingInstalled': 'No speech model is downloaded yet. Pick one below.',
    'settings.modelsReasonRecognitionMissing': '{{name}} is not downloaded.',
    'settings.modelsReasonStreamingMissing': 'The streaming model is not downloaded.',
    'settings.modelsReasonRuntimeMissing': 'Streaming needs the Live Runtime.',
    'settings.modelsReasonSpeakersMissing': 'Speaker separation needs a pyannote model.',
    'settings.modelsReasonGroqKey': 'Add a Groq key to use cloud recognition.',
    'settings.modelsReasonAiProvider': 'No AI provider is ready for summaries and Q&A.',
    'settings.modelsUse': 'Use',
    'settings.modelsActive': 'Active',
    'settings.modelsRecommended': 'Recommended',
    'settings.modelsMultilingual': 'Multilingual',
    'settings.modelsQuantLabel': 'Quantization',
    'settings.modelsLiveOnly': 'Live streaming only',
    'settings.modelsOfflineFinal': 'Offline final only',
    'settings.modelsAdvanced': 'Advanced',
    'settings.modelsAdvancedDisk': 'On this computer: {{bytes}}',
    'settings.modelsAdvancedRuntime': 'Live Runtime: {{version}}',
    'settings.modelsRowsAria': '{{name}} models',
```

Add `import modelsFeature from './models-feature.js';` and
`...modelsFeature.<lang>,` to each of the 15 dictionaries.

- [ ] **Step 2: Retire the dead keys**

Delete from every dictionary that carries them:
`settings.statusRecognition`, `settings.statusLive`, `settings.statusSpeakers`,
`settings.statusAI`, `settings.liveDisabledInModels`, `settings.liveResources`,
`settings.liveResourcesDesc`, `settings.liveModelsHint`,
`settings.localModels`, `settings.localModelsDesc`,
`settings.localModelsWhisperHint`, `settings.localModelsAutoNote`,
`settings.localDeviceDesc`, `settings.localModelsTotal`.
Keep `settings.liveRuntime`, `settings.localDevice*` (device/detected/auto/cuda/
cpu/warning), `settings.localModelsWhisperGroup`, `settings.localModelsPyannoteGroup`,
`settings.localModelsOnDisk`, `settings.localModelsNotDownloaded`,
`settings.localModelsDownload`, `settings.localModelsDelete`,
`settings.localModelsCancel`, `settings.localModelsRetry`,
`settings.localModelsProgress`, `settings.localModelsMeterSpeed/Accuracy`,
`settings.localModelsHfGate*`, `settings.localModelsDescWhisper*`,
`settings.localModelsDescPyannote`, `settings.localModelsClearAll`,
`settings.badgeRecognition`, `settings.badgeLive`,
`settings.localModelsDeleteActiveTip`.

- [ ] **Step 3: Verify parity**

Run (from `frontend/`): `node --test --test-concurrency=1 tests/i18n.test.mjs`

Expected: PASS (the suite asserts every key resolves in every locale).

- [ ] **Step 4: Grep for stragglers**

Run: `grep -rn "statusRecognition\|liveDisabledInModels\|liveResourcesDesc\|liveModelsHint\|localModelsAutoNote\|statusAI" frontend/src`

Expected: no matches.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/i18n
git commit -m "feat: add the models-tab i18n block for all 15 locales"
```

---

### Task 4: Split the settings dialog sections (mechanical)

**Status:** ✅ implemented 2026-09-16 (uncommitted). `SettingsAiSection.svelte`
(989 lines) now holds the provider accordions, the Open Router catalogue, the
data-training consent card, and the custom-key row plus their state; the dialog
(2591 → 1187 lines after both splits) renders one branch per section and every
`hidden={activeSection === …}` attribute and the
`.pref-group[hidden], .status-strip[hidden]` rule are gone. Two deviations:
(1) provider metadata was lifted into a new `lib/analysis-providers.js` so the
dialog's readiness strip and the section label providers identically, and
(2) the 680px `.model-toolbar` rule travels with the AI markup it styles. The
section's own CSS was cut from the dialog in the same edit — shared selectors
(`.btn-icon.reveal`, `.key-card`, `.preference-card`, `.row`, `label`,
`button:disabled`) were kept on both sides, moved-only ones dropped.

**Files:**
- Create: `frontend/src/components/SettingsAiSection.svelte`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Test: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: the AI body currently inline at `SettingsDialog.svelte:1198–1598` and the state it reads.
- Produces: `activeSection === 'ai'` renders `<SettingsAiSection />` with props
  `providers`, `credentials` (`{openrouter, groq, cerebras, custom}` saved flags)
  and events `goKeys` (switch the dialog to the `keys` section).

- [ ] **Step 1: Move the AI body verbatim**

Cut the `pref-group` that begins at `SettingsDialog.svelte:1198`
(`<span class="eyebrow strong pref-group-label">{$t('settings.aiModels')}</span>`)
and everything through its closing `</div>` before the models-local group
(≈1598), along with the AI-only script state (`providers`, `activeProvider`,
`toggleProvider`, OpenRouter catalogue loading, Groq/Cerebras/Custom panels and
their helpers, `groqModels`, `cerebrasModels`, `customModels`, `openrouterModels`,
`visibleModels`, `modelLabel`, `formatPrice`, `RANDOM_MODEL`, `CUSTOM_MODEL`).
Paste them into `SettingsAiSection.svelte` unchanged, receiving the credential
flags as props and emitting `goKeys`.

- [ ] **Step 2: Replace the shared branch with two independent branches**

In `SettingsDialog.svelte`:

```svelte
          {#key activeSection}
          {#if activeSection === 'models'}
            <SettingsModelsSection … />
          {:else if activeSection === 'ai'}
            <SettingsAiSection … on:goKeys={() => (activeSection = 'keys')} />
          {:else if activeSection === 'keys'}
```

For this task keep the models body inline (Task 5 extracts it) and delete every
`hidden={activeSection === 'ai'}` / `hidden={activeSection === 'models'}`
attribute plus the `.pref-group[hidden], .status-strip[hidden] { display: none; }`
rule.

- [ ] **Step 3: Update the primitives map**

In `frontend/tests/primitives.test.mjs`, move the AI-side entries of `SURFACES`
/`NOTICES` (e.g. `choice-card`, `coming-soon`, `provider-*`) to
`'SettingsAiSection.svelte'` and add that file to the compile list if the test
enumerates components (see the `SettingsDialog.svelte` entries at ~589, ~900,
~945).

- [ ] **Step 4: Verify behavior is unchanged**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/primitives.test.mjs tests/models.test.mjs && npm run build`

Expected: PASS, zero build errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/SettingsAiSection.svelte frontend/src/components/SettingsDialog.svelte frontend/tests/primitives.test.mjs
git commit -m "refactor: give the AI-models section its own component"
```

---

### Task 5: Extract the models section

**Status:** ✅ implemented 2026-09-16 (uncommitted). `SettingsModelsSection.svelte`
(549 lines) owns the readiness strip, the streaming/Live Runtime groups, and the
whole local inventory; the dialog passes the saved-credential flags and handles
`goKeys`/`goAi`. The moved markup uses `$t`/`$msg`, so the component imports
`t`/`msg` from `i18n.svelte.js`. `primitives.test.mjs` moved
`device-card`/`model-card`/`status-item`/`privacy-card`/`coming-soon` and the two
`notice` entries to the new files, and the responsibility test
(`activate_model`, `set_live_transcription`, `setLiveMethod`,
`setLiveStreamingModel`) now covers all three settings components. 491 node
tests pass, `npm run build` is clean. One extraction bug found and fixed here:
Task 4's cut also removed the dialog's `modelsLocked` while the retained
Transcription tab still reads it in eight places (an undeclared identifier
compiles fine and only throws at render), so the dialog re-derives it from
`recState`/`transcriptionState`/`analysisState`/`questionState`/`modelDownload`
and `modelsState.live_streaming.download`.

**Files:**
- Create: `frontend/src/components/SettingsModelsSection.svelte`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Test: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: `modelsState`, `modelDownload`, `settings`, `recState`,
  `transcriptionState`, `analysisState`, `questionState`, and the saved-credential
  flags; `modelCapabilityReadiness`, `missingRequirements`, `models-view.js`.
- Produces: `<SettingsModelsSection credentials={…} on:goKeys on:goAi />`
  rendering the complete tab body.

- [ ] **Step 1: Move the models body and its state**

Cut the models groups (current 1037–1197 and 1599–1739) plus every models-only
script symbol (`activeSection`-independent): `modelsLocked`, `activeDownload`,
`downloadError`, `runtimeInfo`, `liveStreaming`, `liveDownload`, `liveModels`,
`streamingLiveModels`, `nativeLiveModels`, `activeWhisper`, the readiness labels,
`meterDots`, `downloadSpeedText`, `downloadLocalModel`, `setLocalDevice`,
`cancelLocalModelDownload`, `downloadLiveRuntime`, `downloadLiveModel`,
`cancelLiveDownload`, `deleteLocalModel`, `clearAllLocalModels`, `goToKeys`,
`scrollToGroup`. Keep them behavior-identical in this task — this commit is a
move, not a redesign.

- [ ] **Step 2: Wire it into the dialog**

```svelte
          {#if activeSection === 'models'}
            <SettingsModelsSection
              credentials={{
                openrouter: Boolean(openrouterReal),
                groq: Boolean(groqReal),
                cerebras: Boolean(cerebrasReal),
                custom: Boolean(customApiKeyReal),
              }}
              on:goKeys={() => (activeSection = 'keys')}
              on:goAi={() => (activeSection = 'ai')}
            />
```

- [ ] **Step 3: Update the primitives map**

Move `panel: ['device-card', 'model-card', 'status-item']` from
`'SettingsDialog.svelte'` to `'SettingsModelsSection.svelte'` in `SURFACES`, and
the `notice` entry in `NOTICES` likewise; keep `privacy-card` / `key-card` /
`preference-card` / `style-card` / `choice-card` mapped to whichever component now
owns them.

- [ ] **Step 4: Verify the move is behavior-neutral**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/primitives.test.mjs tests/models.test.mjs tests/live-sidebar.test.mjs && npm run build`

Expected: PASS. The tab looks exactly as before; `SettingsDialog.svelte` is now
under ~1000 lines.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/SettingsModelsSection.svelte frontend/src/components/SettingsDialog.svelte frontend/tests/primitives.test.mjs
git commit -m "refactor: extract the models section from the settings dialog"
```

---

### Task 6: The new tab — compute first, families, filters, attention

**Files:**
- Create: `frontend/src/components/ComputeCard.svelte`, `frontend/src/components/ModelGroup.svelte`, `frontend/src/components/ModelFamilyRow.svelte`
- Modify: `frontend/src/components/SettingsModelsSection.svelte`
- Modify: `FRONTEND.md` (Models-tab paragraph, ~1054–1110)
- Test: `frontend/tests/models.test.mjs`, `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: Task 2 helpers, Task 3 keys, `modelsState.runtime.gpu_name/gpu_vram_bytes` (Task 1).
- Produces: the layout in the spec — compute card, attention card (conditional),
  filter chips, five groups, Advanced disclosure.

- [ ] **Step 1: Build the three components**

`ComputeCard.svelte`: adapter line (`runtime.gpu_name` + localized VRAM, or
`settings.modelsComputeAdapterNone`), the availability line from
`computeView(...)` (`.modes`, `.liveAvailable`, `.runtimeReady`), the existing
`local_device` dropdown wired to `set_local_device` (moved from the old
`.device-card`), and the runtime download action when `!runtimeReady`. No cache
path, no `protocol 1` string.

`ModelGroup.svelte`: header (group label + state dot from the readiness input +
at most one reason line), a slot for rows, `aria-label` from
`settings.modelsRowsAria`.

`ModelFamilyRow.svelte`: one row per family — name, badges
(`settings.modelsRecommended`, `settings.modelsActive`,
`languageSummary(...)`, `settings.modelsLiveOnly` / `settings.modelsOfflineFinal`),
size, inline speed/accuracy meters, quant chips
(`settings.modelsQuantLabel` as the group label), an icon action
(download / delete / progress + cancel), and a per-row `Expandable` with the
model description (`settings.localModelsDescWhisper*`,
`settings.localModelsDescPyannote`). All surfaces compose the shared `panel`
recipe; the class names stay `model-card`, `model-size`, `model-meters`, `dots`,
`model-actions` so the primitives map keeps its meaning.

- [ ] **Step 2: Rebuild the section body**

Order: compute card → attention card (only when `missingRequirements(...)` is
non-empty; each entry is a row with the reason and a button that sets the filter
and scrolls to its group) → filter chips
(`settings.modelsFilterAll|Whisperx|Nemotron|Native|Speakers`) → the five groups
(`WhisperX`, `Nemotron`, `Parakeet/GigaAM`, `Speakers`, plus the Compute group's
runtime action) rendered unconditionally → Advanced disclosure
(`settings.modelsAdvanced` with `settings.modelsAdvancedDisk`,
`settings.modelsAdvancedRuntime`, the cache paths, and the existing Clear-all).

Delete: `.status-strip` markup and CSS, `scrollToGroup`, the
`{#if live_transcription || nativeEngine}` guard, both raw cache-path lines, the
duplicated group hints, and the `protocol 1` fallback text.

- [ ] **Step 3: Write the failing source-level tests**

In `frontend/tests/models.test.mjs` add a guard that the tab can no longer hide
models behind the live toggle, and that the retired chrome is gone:

```js
  describe('models tab source contract', () => {
    const source = readFileSync(
      join(__dirname, '..', 'src', 'components', 'SettingsModelsSection.svelte'), 'utf8');

    test('the inventory is never gated by the live toggle', () => {
      assert.doesNotMatch(source, /live_transcription\s*\|\|\s*nativeEngine/);
      assert.doesNotMatch(source, /liveDisabledInModels/);
    });

    test('the status strip and its anchor jumps are gone', () => {
      assert.doesNotMatch(source, /status-strip/);
      assert.doesNotMatch(source, /scrollToGroup/);
    });

    test('no raw paths or protocol strings render by default', () => {
      assert.doesNotMatch(source, /protocol 1/);
      assert.match(source, /modelsAdvanced/);
    });
  });
```

- [ ] **Step 4: Run the tests and the build**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/models.test.mjs tests/primitives.test.mjs tests/contrast.test.mjs && npm run build`

Expected: PASS, zero build errors.

- [ ] **Step 5: Update the docs in the same commit**

Rewrite the `FRONTEND.md` Models-tab paragraph: compute block first with adapter
and VRAM, never-gated inventory, filter chips, quant families, attention card,
Advanced disclosure, and the fact that the tab can now select (replacing the
"management-only" sentence — keep a note that the Sidebar remains the quick path).

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components frontend/tests/models.test.mjs FRONTEND.md
git commit -m "feat: rebuild the models tab around the inventory and the hardware"
```

---

### Task 7: Make the tab select

**Files:**
- Modify: `frontend/src/components/ModelFamilyRow.svelte`, `frontend/src/components/SettingsModelsSection.svelte`
- Modify: `frontend/src/lib/local-models.js` (`selectTranscriptionModel` unchanged, but export a quant-aware option builder)
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- Consumes: `selectTranscriptionModel(option)`, `modelDownloadRelevant`,
  `settings.engine` / `.model` / `.native_model` / `.live_streaming_model`.
- Produces: `familyRowOption(family, quantId, models)` → the option object
  `selectTranscriptionModel` expects (`engine`, `value`, `label`, `downloaded`,
  `downloadBytes`), derived from the catalog entry's engine.

- [ ] **Step 1: Write the failing test**

```js
  describe('familyRowOption', () => {
    test('maps a family quant to the existing selection option shape', () => {
      const [nemotron] = modelFamilies(
        [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q8_0', downloaded: false, download_bytes: 751 }],
        { streaming: true },
      );
      assert.deepEqual(familyRowOption(nemotron, 'nemotron-3.5-asr-streaming-0.6b-Q8_0'), {
        engine: 'nemotron',
        value: 'nemotron-3.5-asr-streaming-0.6b-Q8_0',
        label: 'Nemotron 3.5 0.6B · Q8',
        downloaded: false,
        downloadBytes: 751,
      });
    });

    test('offline native quants select the native engine', () => {
      const [family] = modelFamilies(
        [{ id: 'gigaam-v3-e2e-rnnt-Q8_0', display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0', downloaded: true, download_bytes: 273 }],
        { streaming: false },
      );
      assert.equal(familyRowOption(family, 'gigaam-v3-e2e-rnnt-Q8_0').engine, 'native');
    });
  });
```

- [ ] **Step 2: Run it to verify it fails**

Run (from `frontend/`): `node --test --test-concurrency=1 tests/models.test.mjs -t familyRowOption`

Expected: FAIL — not exported.

- [ ] **Step 3: Implement the row action**

In `local-models.js` (or `models-view.js` for the pure part):

```js
export function familyRowOption(family, quantId) {
  const quant = family.quants.find((entry) => entry.id === quantId) || family.quants[0];
  return {
    engine: family.engine,          // 'nemotron' | 'native' | 'local'
    value: quant.id,
    label: `${family.label} · ${quant.short}`,
    downloaded: quant.downloaded,
    downloadBytes: quant.downloadBytes,
  };
}
```

Wire it: clicking a row or its `Use` action calls
`selectTranscriptionModel(familyRowOption(family, selectedQuantId))`; clicking a
quant chip first sets the row's selected quant and then runs the same call, so
"choosing a quant means using it" (undownloaded → the existing confirm dialog;
failure rolls the selection back, unchanged). Disable rows while `modelsLocked`;
keep the active badge on `settings.engine`/`.model` (Whisper), `.native_model`
(native), `.live_streaming_model` (Nemotron). WhisperX rows use the existing
`whisperModelOptions` entries so `selectTranscriptionModel` receives identical
data on both surfaces.

- [ ] **Step 4: Run the tests and the build**

Run (from `frontend/`): `node --test --test-concurrency=1 tests/models.test.mjs tests/live-sidebar.test.mjs && npm run build`

Expected: PASS. Selecting from the tab must update the sidebar dropdown (shared
store) — verify by hand as part of Task 8.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components frontend/src/lib/local-models.js frontend/tests/models.test.mjs
git commit -m "feat: select the active model from the settings tab"
```

---

### Task 8: Full verification pass

**The dead `.chev` CSS found during the split is fixed** (separate commit, same
series): Svelte 5 does not put a component's scope class on a `class` prop
passed to a child component, so the plain `.chev` rules were pruned out of the
bundle and neither the provider rows nor the manual-JSON row ever rotated their
chevron. Both now select through `:global(svg.chev)`, `FRONTEND.md` states the
rule and its reason, and the new `component CSS survives the compile` block in
`primitives.test.mjs` compiles both components and fails if the rotation rule
stops being emitted (verified against the pre-fix source: the assertion fails
there). That commit also carries the version bump, so Task 9's Step 1 is already
done.

**Files:** none (verification only; fix what fails).

- [ ] **Step 1: Backend suite**

```bash
.venv\Scripts\python.exe -m pytest tests/ -v
```

Expected: PASS (1174 tests; `gpu_info` tests added in Task 1 may raise the count —
mirror the new number in README/AGENTS in Task 9).

- [ ] **Step 2: Frontend suite**

```bash
cd frontend && node --test --test-concurrency=1 tests/audio.test.mjs tests/calendar.test.mjs tests/compiled-lock.test.mjs tests/contrast.test.mjs tests/dedupe.test.mjs tests/exit-dialog.test.mjs tests/glossary.test.mjs tests/guide.test.mjs tests/i18n.test.mjs tests/live-qa.test.mjs tests/live-sidebar.test.mjs tests/messages.test.mjs tests/models.test.mjs tests/participation.test.mjs tests/phases.test.mjs tests/primitives.test.mjs tests/progress.test.mjs tests/recorder.test.mjs tests/speaker.test.mjs tests/transcription.test.mjs && npm run build
```

- [ ] **Step 3: Manual checklist (Windows, real app)**

- Nothing installed → all groups visible, attention card lists what first run needs.
- Whisper small selected, live off → Nemotron and Parakeet/GigaAM are visible (the reported bug).
- Select `Parakeet TDT 0.6B v3 · Q5` from the tab → sidebar Model shows it, engine becomes native, live is off.
- Force `CPU` → Room/Online are reported unavailable; Nemotron/Parakeet still listed; no crash from the probe.
- Download a quant from a chip → progress + cancel in that row only; other rows stay usable.
- Delete a non-active model → themed confirm dialog, row returns to download.
- All five filters narrow the list; `All` restores it; the attention card never scrolls to a hidden group.
- Both themes + all sections still render (no orphaned CSS after the split).

- [ ] **Step 4: Review gate**

From PowerShell: `tools/review.sh` on the staged diff (or the `cmdc -p` equivalent
from AGENTS.md). Fix real findings; note rejected ones in the commit body.

---

### Task 9: Version, docs, and the closing commit

**Files:**
- Modify: `config.py` (`APP_VERSION`), `README.md`, `AGENTS.md`, `FRONTEND.md` (final pass), `BACKEND.md` (runtime snapshot fields)

- [ ] **Step 1: Bump the version**

`config.APP_VERSION` `0.1.0-alpha.227` → `0.1.0-alpha.228`; update the README
"Current release" line and the AGENTS.md release note in the same commit.

- [ ] **Step 2: Sync docs**

- `FRONTEND.md`: Models-tab paragraph (already rewritten in Task 6 — re-read it
  against the final markup), the component list (four new components), and the
  bridge/store notes for `runtime.gpu_name` / `gpu_vram_bytes`.
- `BACKEND.md`: `runtime_snapshot()` fields (`gpu_name`, `gpu_vram_bytes`) and the
  probe's fallback chain.
- `README.md` / `AGENTS.md`: feature text + the new pytest and node test counts.
- `PLANS.md`: drop this item from the working roadmap, or record the follow-ups
  (catalog additions, per-row hardware grading, unified chooser dialog).

- [ ] **Step 3: Commit**

```bash
git add config.py README.md AGENTS.md FRONTEND.md BACKEND.md PLANS.md
git commit -m "docs: document the models tab redesign

Bump 0.1.0-alpha.227 → 0.1.0-alpha.228"
```
