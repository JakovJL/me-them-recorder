# Streaming Live Transcription Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a user-controlled quick-transcript lifecycle to the existing chunk method, then add a crash-isolated `transcribe.cpp` Live Runtime with selectable Nemotron 3.5 streaming quantizations for sub-1.5-second Call transcripts, while retaining optional Whisper/Groq improvement with glossary and diarization.

**Architecture:** Deliver the work in two independently testable milestones. Milestone A changes the existing chunk flow into a complete quick transcript that the user may keep or improve later. Milestone B adds a native JSON-lines sidecar, verified GGUF model catalog, two Call stream states (`me`/`them`), and delta events for committed text plus a mutable tail. The stable transcript array remains unchanged; provenance lives in the existing meeting metadata sidecar.

**Tech Stack:** Python 3.12, pywebview, Svelte 5/Vite, pytest/node:test, C++17, CMake, transcribe.cpp, GGUF, Inno Setup, PyInstaller, 15 UI locales.

## Global Constraints

- Work only on `codex/streaming-live-transcription`; stage explicit paths only and never use `git add -A`.
- The approved behavior is defined in `docs/design/STREAMING_LIVE_TRANSCRIPTION.md`; any changed decision must update that document before code.
- Preserve `live_transcription: bool` and `live_chunk_seconds`; add fields instead of renaming existing `settings.json` keys.
- Preserve the finalized transcript JSON array schema. Store quick/improved provenance in `<stem>.meta.json`.
- Never send audio to Groq without the existing explicit credential/provider choice and a visible cloud notice.
- Never delete source audio while meeting quality is `quick` unless the user explicitly confirms losing later improvement.
- A Live Runtime failure cannot stop capture, block Stop indefinitely, or remove the last committed quick text.
- One transcribe.cpp model instance serves two Call streams. Do not load two model copies.
- Unload the Live model before local WhisperX prewarm/final inference to fit the supported 4 GB GPU class.
- All user-facing strings must be added to all 15 locale dictionaries; `frontend/tests/i18n.test.mjs` enforces parity.
- Every frontend change requires `cd frontend && npm run build` after the last frontend edit.
- Any user-visible implementation change increments `config.APP_VERSION` from the then-current alpha number and synchronizes `README.md` plus `AGENTS.md`.
- Update `ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`, and `README.md` in the same implementation commit(s) that change their documented contracts.
- Run the staged `cmdc` review exactly once per diff, reconcile real findings, and do not loop for LGTM.

---

## Milestone A — quick transcript lifecycle on the existing chunk engine

### Task 1: Add backward-compatible live and post-Stop settings

**Files:**
- Modify: `config.py`
- Modify: `settings.py`
- Modify: `gui/web_api.py`
- Test: `tests/test_settings.py`
- Test: `tests/test_web_api_settings.py`

**Interfaces:**
- Produces `LIVE_TRANSCRIPTION_METHODS = ("chunked", "streaming")`.
- Produces `POST_STOP_TRANSCRIPTION_ACTIONS = ("ask", "auto_improve", "keep_quick")`.
- Produces `Settings.live_transcription_method: str = "chunked"`.
- Produces `Settings.live_streaming_model: str = "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"`.
- Produces `Settings.post_stop_transcription: str = "ask"`.
- Produces setters `set_live_transcription_method`, `set_live_streaming_model`, and `set_post_stop_transcription` using the existing persist-and-emit pattern.

- [ ] **Step 1: Write migration and validation tests**

Append focused tests that assert this exact matrix:

```python
def test_new_live_settings_defaults():
    value = Settings()
    assert value.live_transcription_method == "chunked"
    assert value.live_streaming_model == (
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    )
    assert value.post_stop_transcription == "ask"


def test_existing_settings_preserve_automatic_final_pass(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"live_transcription": True, "live_chunk_seconds": 30}),
        encoding="utf-8",
    )
    value = load(path)
    assert value.live_transcription_method == "chunked"
    assert value.post_stop_transcription == "auto_improve"
```

Also assert invalid method/action/model types normalize to their safe defaults
and `validate()` reports direct-constructor invalid values.

- [ ] **Step 2: Run the focused tests and confirm they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py tests/test_web_api_settings.py -k "live or post_stop" -v`

Expected: FAIL because the new fields and bridge setters do not exist.

- [ ] **Step 3: Implement constants, fields, migration, and bridge setters**

During `settings.load`, distinguish a new install from an existing file before
merging defaults:

```python
if "post_stop_transcription" not in raw:
    merged["post_stop_transcription"] = "auto_improve"
```

New installs return `Settings()` before this branch and therefore retain
`"ask"`. Validate all catalog IDs through a small pure helper rather than
accepting arbitrary file paths.

- [ ] **Step 4: Run the focused tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py tests/test_web_api_settings.py -v`

Expected: PASS.

- [ ] **Step 5: Commit the settings contract**

```powershell
git add config.py settings.py gui/web_api.py tests/test_settings.py tests/test_web_api_settings.py
git commit -m "feat: add live draft and post-stop processing preferences"
```

### Task 2: Persist quick/improved provenance without changing transcript JSON

**Files:**
- Modify: `output.py`
- Test: `tests/test_output.py`

**Interfaces:**
- Produces `save_transcription_metadata(stem, quality, method, model_id, language, out_dir=OUTPUT_DIR) -> Path`.
- Produces `load_transcription_metadata(stem, out_dir=OUTPUT_DIR) -> dict`.
- `quality` accepts only `"quick"` or `"improved"`.
- `load_saved_meeting` returns `transcription: {quality, method, model_id, language}`.
- Old/missing/corrupt metadata returns `{quality: "improved", method: "", model_id: "", language: ""}`.
- `save_meeting_title` preserves the nested `transcription` object and the transcription writer preserves `title`.

- [ ] **Step 1: Write round-trip and compatibility tests**

```python
def test_transcription_metadata_shares_meta_sidecar_with_title(tmp_path):
    save_meeting_title("meeting_x", "Weekly", out_dir=tmp_path)
    save_transcription_metadata(
        "meeting_x", "quick", "chunked", "whisper-medium", "en",
        out_dir=tmp_path,
    )
    payload = json.loads((tmp_path / "meeting_x.meta.json").read_text("utf-8"))
    assert payload["title"] == "Weekly"
    assert payload["transcription"] == {
        "quality": "quick", "method": "chunked",
        "model_id": "whisper-medium", "language": "en",
    }
```

Add cases for old meetings, corrupt nested metadata, invalid quality, and
atomic-write failure preserving the previous sidecar.

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_output.py -k "transcription_metadata or meta_sidecar" -v`

Expected: FAIL because the helpers do not exist.

- [ ] **Step 3: Implement normalized sidecar helpers**

Use `_safe_stem`, `_atomic_write_text`, and a single read/merge/write function
so title and transcription fields cannot erase each other. Do not wrap normal
transcript JSON arrays.

- [ ] **Step 4: Run output tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_output.py -v`

Expected: PASS.

- [ ] **Step 5: Commit provenance storage**

```powershell
git add output.py tests/test_output.py
git commit -m "feat: persist quick transcript provenance"
```

### Task 3: Stop with a complete quick transcript instead of forcing finalization

**Files:**
- Modify: `gui/web_api.py`
- Modify: `output.py`
- Test: `tests/test_web_api_recording.py`
- Test: `tests/test_web_api_transcription_cancel.py`
- Test: `tests/test_output.py`

**Interfaces:**
- Produces `_commit_quick_transcript(segments, stem, wavs, method, model_id) -> bool`.
- Produces public `improve_transcript(glossary_mode="meeting", template_name="", with_diarization=True) -> dict`.
- `glossary_mode` accepts `"none"`, `"meeting"`, or `"template"`; template mode requires a valid `template_name`.
- Reuses the existing `_start_transcription` worker and engine selection; it does not create a second finalization implementation.
- `post_stop_transcription=auto_improve` preserves the current automatic final pass.
- `ask` and `keep_quick` commit a non-draft quick transcript and do not start final ASR.

- [ ] **Step 1: Write Stop lifecycle regressions**

Cover this state table with parameterized tests:

```text
quick segments + auto_improve -> quick remains visible, final worker starts
quick segments + ask         -> quick saved, no final worker
quick segments + keep_quick  -> quick saved, no final worker
no quick segments + ask      -> source retained, Improve action enabled
Stop then Cancel improvement -> quick segments restored
improvement error            -> quick TXT/JSON and source audio unchanged
```

The cancellation assertion must compare segment payload, stem, quality metadata,
source paths, and `transcription_state`, not only the UI event kind.

- [ ] **Step 2: Run the lifecycle tests and confirm they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_recording.py tests/test_web_api_transcription_cancel.py -k "quick or improve or stop" -v`

Expected: FAIL because Stop always begins the full-source pass.

- [ ] **Step 3: Implement quick commit and unified improvement**

Build improvement on the existing re-transcription path:

```python
def improve_transcript(
    self,
    glossary_mode: str = "meeting",
    template_name: str = "",
    with_diarization: bool = True,
) -> dict:
    ...
```

Snapshot the complete quick workspace before `_begin_transcription`; pass that
snapshot into the existing cancellation restore path. Commit improved metadata
only after the transcript files succeed. Delete stale analysis, summary, export,
and Q&A sidecars only after the improved transcript commit.

- [ ] **Step 4: Suppress automatic source deletion for quick quality**

At every automatic/manual save call site, resolve deletion as:

```python
delete_source = requested_delete and transcript_quality == "improved"
```

An explicit clear-recordings flow keeps its existing confirmation but gains a
localized warning when it removes the current meeting’s improvement source.

- [ ] **Step 5: Run focused backend suites**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_recording.py tests/test_web_api_transcription_cancel.py tests/test_output.py tests/test_web_api_glossary.py -v`

Expected: PASS.

- [ ] **Step 6: Commit the quick/improve lifecycle**

```powershell
git add gui/web_api.py output.py tests/test_web_api_recording.py tests/test_web_api_transcription_cancel.py tests/test_output.py tests/test_web_api_glossary.py
git commit -m "feat: let users keep or improve quick transcripts"
```

### Task 4: Add the post-Stop card and unified Improve dialog

**Files:**
- Create: `frontend/src/components/ImproveTranscriptDialog.svelte`
- Modify: `frontend/src/components/TranscriptView.svelte`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/lib/store.js`
- Modify: `frontend/src/lib/bridge.js`
- Modify: `frontend/src/lib/recorder.js`
- Modify: all 15 files under `frontend/src/lib/i18n/locales/`
- Test: `frontend/tests/recorder.test.mjs`
- Test: `frontend/tests/transcription.test.mjs`
- Test: `frontend/tests/i18n.test.mjs`

**Interfaces:**
- Store gains `transcriptQuality` with values `"quick" | "improved" | ""`.
- The `done` event metadata gains optional `quality`, defaulting to
  `"improved"` for old backends/events.
- `ImproveTranscriptDialog` emits exactly
  `{glossaryMode, templateName, withDiarization}`.
- The existing deterministic “Apply template” action remains separate.

- [ ] **Step 1: Write frontend state tests**

Assert that `done` with `quality: "quick"` exposes the action card, old `done`
defaults to improved, improvement-running keeps transcript lines present, and
missing source audio disables Improve without hiding it.

- [ ] **Step 2: Implement the settings controls**

Render three radio choices for live mode and three radio choices for post-Stop
behavior. Show the chunk interval only for `chunked`; show live model and
download state only for `streaming`.

- [ ] **Step 3: Implement the action card and dialog**

The card is non-modal and does not block copy/search/export/Q&A. The dialog
lists the active final engine/model, language, glossary modes, and diarization
availability. It must display cloud transfer text whenever engine is Groq.

- [ ] **Step 4: Add all locale keys and run parity tests**

Run: `node --test frontend/tests/i18n.test.mjs frontend/tests/recorder.test.mjs frontend/tests/transcription.test.mjs`

Expected: PASS in all 15 locales.

- [ ] **Step 5: Build the frontend**

Run: `cd frontend; npm run build`

Expected: Vite completes with zero errors.

- [ ] **Step 6: Commit the user-control UI**

```powershell
git add frontend/src/components/ImproveTranscriptDialog.svelte frontend/src/components/TranscriptView.svelte frontend/src/components/SettingsDialog.svelte frontend/src/lib/store.js frontend/src/lib/bridge.js frontend/src/lib/recorder.js frontend/src/lib/i18n/locales frontend/tests/recorder.test.mjs frontend/tests/transcription.test.mjs frontend/tests/i18n.test.mjs
git commit -m "feat: add quick transcript and improvement controls"
```

### Task 5: Document, version, and release-gate Milestone A

**Files:**
- Modify: `config.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `ARCHITECTURE.md`
- Modify: `BACKEND.md`
- Modify: `FRONTEND.md`
- Modify: `docs/requirements/PRODUCT_REQUIREMENTS.md`
- Modify: `docs/requirements/ACCEPTANCE_CRITERIA.md`
- Modify: `docs/testing/TEST_PLAN.md`
- Modify: `docs/testing/MANUAL_SCENARIOS.md`
- Modify: `docs/testing/TRACEABILITY.md`

- [ ] **Step 1: Add stable requirement and acceptance IDs**

Add one requirement family covering quick acceptance, later improvement,
glossary choice, source retention, cancellation, and cloud disclosure. Link each
criterion to the exact automated test or mark the installed UI checks manual.

- [ ] **Step 2: Synchronize technical contracts and counts**

Document new settings, bridge methods/events, metadata, Stop flow, and test
counts. Bump the alpha counter because this is user-visible.

- [ ] **Step 3: Run the relevant full suites**

```powershell
.venv\Scripts\python.exe -m pytest tests/ -v
node --test frontend/tests/calendar.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/i18n.test.mjs frontend/tests/models.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs
```

Expected: all tests pass and documented counts match output.

- [ ] **Step 4: Run the review gate once and commit**

Stage only the Milestone A paths, run the native PowerShell `cmdc` prompt from
`AGENTS.md`, reconcile real correctness findings, then commit with a `feat:`
subject and a version-bump body. Do not publish a release in this task.

---

## Milestone B — native streaming runtime and selectable models

### Task 6: Complete the Nemotron PoC and record the go/no-go evidence

**Files:**
- Create: `tools/live_benchmark.py`
- Create: `docs/audits/live-streaming-2026-08-12/README.md`
- Create: `docs/audits/live-streaming-2026-08-12/results.json`
- Create: `docs/audits/live-streaming-2026-08-12/reconciliation.md`
- Test: `tests/test_live_benchmark.py`

**Interfaces:**
- `tools/live_benchmark.py --manifest <jsonl> --model <gguf> --backend <cpu|vulkan> --out <json>` emits per-sample latency, WER input/output references, peak RSS/VRAM when available, duration, language, and runtime exit status.
- The manifest uses `{"audio", "reference", "language", "mode", "channel"}` per line.
- The reconciliation explicitly evaluates every gate in section 13 of the design document.

- [ ] **Step 1: Write parser/metric tests before the harness**

Use two tiny generated PCM fixtures and a fake CLI output fixture; assert p50,
p95, RTF, crash classification, and that paths outside the manifest directory
are rejected.

- [ ] **Step 2: Implement and test the harness**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_benchmark.py -v`

Expected: PASS.

- [ ] **Step 3: Run the consented corpus and write reconciliation**

Never commit private audio or raw transcripts. Commit only aggregate results,
fixture hashes, runtime/model hashes, and the pass/fail decision. If Q4 fails
quality, repeat once with Q5 and Q8 and select the smallest passing quant.

- [ ] **Step 4: Stop Milestone B on a failed mandatory gate**

Do not implement production downloads/UI when stability, data-integrity, or
primary-language quality fails. The committed audit is still a valid outcome.

### Task 7: Add verified Live Runtime and model catalogs

**Files:**
- Create: `live_runtime_manager.py`
- Create: `live_model_manager.py`
- Modify: `config.py`
- Modify: `gui/web_api.py`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/lib/store.js`
- Modify: all 15 locale files
- Test: `tests/test_live_runtime_manager.py`
- Test: `tests/test_live_model_manager.py`
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- `live_runtime_manager.snapshot/install/cancel/validate` mirrors the safety
  semantics of `runtime_manager` but owns `live-runtimes/` only.
- `live_model_manager.catalog/scan/download/cancel/delete` owns
  `models/live/` only.
- `LiveModelInfo` includes `id`, `family`, `quant`, `url`, `sha256`,
  `download_bytes`, `languages`, `streaming`, `timestamps`, `runtime_protocol`,
  `license`, `speed`, and `accuracy`.
- Public bridge methods are `download_live_runtime`, `download_live_model`,
  `cancel_live_download`, and `delete_live_model`.

- [ ] **Step 1: Write malicious-manifest and interrupted-download tests**

Cover path traversal, HTTP redirect downgrade, size mismatch, SHA mismatch,
disk full, cancellation, resume, atomic install, active-model deletion, and a
stale `.part` file. Reuse the local-runtime test style but never let one manager
delete the other manager’s directory.

- [ ] **Step 2: Implement the catalogs and managers**

Pin Q4/Q5/Q8 URLs and hashes from the approved benchmark revision. Do not query
an unversioned remote model catalog at runtime.

- [ ] **Step 3: Add model cards to Settings → Models**

Group them under “Live transcription”. Selecting an absent model opens a
size/license confirmation; activation occurs only after manifest validation.

- [ ] **Step 4: Run manager/UI tests and frontend build**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_live_runtime_manager.py tests/test_live_model_manager.py -v
node --test frontend/tests/models.test.mjs frontend/tests/i18n.test.mjs
cd frontend; npm run build
```

Expected: PASS.

### Task 8: Build the crash-isolated C++ Live Runtime

**Files:**
- Create: `live-runtime/CMakeLists.txt`
- Create: `live-runtime/src/main.cpp`
- Create: `live-runtime/src/protocol.cpp`
- Create: `live-runtime/src/protocol.h`
- Create: `live-runtime/src/recognizer.cpp`
- Create: `live-runtime/src/recognizer.h`
- Create: `live-runtime/tests/protocol_test.cpp`
- Create: `tools/build_live_runtime.ps1`
- Create: `BuildLiveRuntime.cmd`
- Modify: `packaging/README.md`
- Modify: `requirements-build.txt` only if the build script adds a pinned packaging tool

**Interfaces:**
- The process reads one bounded JSON object per stdin line and reserves stdout
  for protocol JSON; diagnostics go to stderr.
- `Recognizer` owns one transcribe.cpp model/context and a map of two stream
  handles maximum.
- `feed` accepts base64 PCM16, validates decoded length/sample rate, and emits
  committed plus unstable text with monotonic timestamps.
- `unload_model` destroys every stream before releasing the model/backend.
- Every error response is `{id, ok:false, error:{code,message}}`.

- [ ] **Step 1: Write protocol parser and state-machine tests**

Test hello-before-load, feed-before-begin, duplicate stream IDs, oversized
messages, invalid base64, finalize idempotence, unload with active streams,
shutdown, and stderr-only diagnostics.

- [ ] **Step 2: Implement protocol framing and limits**

Set `MAX_LINE_BYTES = 1_048_576`, accept protocol version 1 only, and reject
model paths that do not resolve below the supplied live-model root.

- [ ] **Step 3: Implement transcribe.cpp stream calls**

Map commands to `transcribe_stream_begin`, `transcribe_stream_feed`, and
`transcribe_stream_finalize`. Use the model card’s supported 16 kHz PCM contract
and return word timestamps when the selected model advertises them.

- [ ] **Step 4: Produce a deterministic manifest**

`tools/build_live_runtime.ps1` pins the transcribe.cpp commit, builds Release,
copies only required binaries/licenses, computes SHA-256 and byte sizes, and
writes `runtime-manifest.json` with `protocol_version: 1` and capabilities
`["streaming", "pcm16", "word_timestamps", "backend:cpu", "backend:vulkan"]`.

- [ ] **Step 5: Run native tests and clean-machine smoke**

Build with `BuildLiveRuntime.cmd`; run CTest; start the frozen worker, execute
hello/load/two-stream/feed/finalize/unload/shutdown, and verify no console noise
appears on stdout.

### Task 9: Add the Python Live Runtime client and two-stream coordinator

**Files:**
- Create: `live_runtime_client.py`
- Create: `transcribe/streaming.py`
- Modify: `audio/io.py`
- Modify: `gui/web_api.py`
- Test: `tests/test_live_runtime_client.py`
- Test: `tests/test_live_streaming.py`
- Test: `tests/test_web_api_recording.py`

**Interfaces:**
- `LiveRuntimeClient.load_model/unload_model/begin/feed/finalize/close/shutdown`.
- `StreamingCoordinator` owns `me` and `them` stream state, resampling, 320 ms
  PCM batches, committed segments, unstable tails, generation, and event rate
  limiting.
- A runtime reader thread is the sole parser of worker stdout.
- A worker exit fails pending calls, emits one warning, and leaves capture alive.

- [ ] **Step 1: Write a fake-worker protocol suite**

Test fragmented stdout lines, unsolicited deltas between responses, response ID
matching, stderr draining, timeout, process exit, restart, unload-before-final,
and shutdown during app exit.

- [ ] **Step 2: Implement the client**

Follow `local_runtime_client.py` lifecycle patterns but use a distinct process,
locks, paths, and timeout constants. Never reuse the heavyweight runtime client.

- [ ] **Step 3: Write coordinator state tests**

Assert two independent tails, timestamp merge, simultaneous speech, pause (no
PCM fed), resume, final drain, generation suppression, four-events-per-second
limit, constant audio-buffer memory, and worker-crash recovery.

- [ ] **Step 4: Connect recording start/Stop**

Start streaming only for Call initially. Validate runtime/model before capture;
if missing, offer a download or chunk mode. At Stop, close capture first, final
drain, save quick/source, unload model, then apply the post-Stop preference.

- [ ] **Step 5: Run backend suites**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_runtime_client.py tests/test_live_streaming.py tests/test_web_api_recording.py tests/test_web_api_transcription_cancel.py -v`

Expected: PASS.

### Task 10: Render committed text plus mutable tails

**Files:**
- Modify: `frontend/src/components/LivePanel.svelte`
- Modify: `frontend/src/lib/store.js`
- Modify: `frontend/src/lib/bridge.js`
- Modify: `frontend/src/lib/recorder.js`
- Modify: all 15 locale files
- Test: `frontend/tests/recorder.test.mjs`
- Test: `frontend/tests/transcription.test.mjs`

**Interfaces:**
- Store gains `liveUnstable = {me: null, them: null}`.
- `live_delta` appends committed segments once and replaces only the named
  stream’s unstable tail when generation matches.
- Existing chunk `partial` events remain supported unchanged.

- [ ] **Step 1: Write reducer tests**

Cover commit-once semantics, tail replacement, interleaved me/them events,
generation reset, Stop suppression, and coexistence with old `partial` events.

- [ ] **Step 2: Implement the reducer and UI**

Render the unstable segment after committed lines with a dim style and
`aria-label` identifying live text. Do not announce every 250 ms mutation via
`aria-live`; announce committed lines only to avoid screen-reader flooding.

- [ ] **Step 3: Run frontend tests and build**

```powershell
node --test frontend/tests/recorder.test.mjs frontend/tests/transcription.test.mjs frontend/tests/i18n.test.mjs
cd frontend; npm run build
```

Expected: PASS and zero Vite errors.

### Task 11: Package, document, version, and release-gate Call streaming

**Files:**
- Modify: `packaging/MeThemRecorder.spec`
- Modify: `packaging/installer.iss`
- Modify: `tools/build_release.ps1`
- Modify: `packaging/README.md`
- Modify: `config.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `ARCHITECTURE.md`
- Modify: `BACKEND.md`
- Modify: `FRONTEND.md`
- Modify: product/acceptance/test/traceability docs under `docs/`

- [ ] **Step 1: Keep the base Setup independent of model weights**

Package only the manager/client UI in the main app. Publish the Live Runtime and
GGUF models as separately versioned, SHA-verified assets. Preserve the current
Inno Setup AppId and updater asset naming.

- [ ] **Step 2: Update all contracts and bump the alpha version**

Document the new top-level `BuildLiveRuntime.cmd` in the repository maps, sync
test counts, model licenses, settings, bridge/events, failure semantics, and
installed layout.

- [ ] **Step 3: Run full automated and installed smoke gates**

Run the complete Python and Node commands from Task 5, `BuildRelease.cmd`, the
Live Runtime CTest suite, Setup install/uninstall smoke, and a real Windows
message-loop recording with two channels.

Installed acceptance sequence:

```text
install/update -> download Live Runtime -> download Q4 -> start Call
-> see interleaved Me/Them partials -> pause/resume -> Stop
-> keep quick -> reload history -> Improve with glossary
-> cancel once -> quick survives -> improve successfully -> metadata changes
```

- [ ] **Step 4: Run one staged review and commit**

Run the required `cmdc` review once, reconcile real findings, then commit with a
`feat:` subject and exact version-bump body. Building and committing do not
authorize pushing, publishing, or creating a GitHub Release.

---

## Milestone C — Online mode and measured language expansion

### Task 12: Enable streaming for Online mode with an aggregated remote side

**Files:**
- Modify: `gui/web_api.py`
- Modify: `transcribe/streaming.py`
- Modify: `frontend/src/components/LivePanel.svelte`
- Modify: `frontend/src/components/ImproveTranscriptDialog.svelte`
- Modify: all 15 locale files
- Test: `tests/test_live_streaming.py`
- Test: `tests/test_web_api_recording.py`
- Test: `frontend/tests/transcription.test.mjs`

**Interfaces:**
- Online maps microphone to stable role `me` and the complete loopback stream to
  stable role `them`; it never invents per-person IDs in the quick transcript.
- Quick Online metadata includes `remote_speakers_combined: true`.
- The Improve dialog defaults `with_diarization` on when pyannote and a non-CPU
  Local Runtime are available, and explains when they are not.

- [ ] **Step 1: Write Online role and warning tests**

Assert that two or more remote voices remain `them` during live processing,
simultaneous local/remote timestamps merge correctly, Keep Quick persists the
combined-remote warning, and successful improvement replaces it with the
existing stable `speaker_1..N` identifiers.

- [ ] **Step 2: Enable Online admission and provenance**

Reuse the same two-stream coordinator as Call. Add no live diarization code.
Persist and load `remote_speakers_combined` through the transcription metadata
normalizer from Task 2.

- [ ] **Step 3: Add the user-facing warning and improvement default**

Show “Remote participants are combined as Them” on a quick Online transcript.
Remove it only after an improved diarized result commits.

- [ ] **Step 4: Run focused tests and the frontend build**

```powershell
.venv\Scripts\python.exe -m pytest tests/test_live_streaming.py tests/test_web_api_recording.py -k "online or remote" -v
node --test frontend/tests/transcription.test.mjs frontend/tests/i18n.test.mjs
cd frontend; npm run build
```

Expected: PASS.

### Task 13: Expand transcription languages through measured catalog gates

**Files:**
- Modify: `config.py`
- Modify: `settings.py`
- Modify: `gui/web_api.py`
- Modify: `live_model_manager.py`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/components/Sidebar.svelte`
- Modify: all 15 locale files
- Modify: `docs/audits/live-streaming-2026-08-12/results.json`
- Modify: `docs/audits/live-streaming-2026-08-12/reconciliation.md`
- Test: `tests/test_settings.py`
- Test: `tests/test_live_model_manager.py`
- Test: `frontend/tests/i18n.test.mjs`
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- Primary production codes are `en`, `es`, `de`, `fr`, `pt`, and `ru` after
  each code has passed the documented corpus gate.
- Beta production codes are `ja` and `zh`; each is visibly marked beta and is
  absent when its gate has not passed.
- `auto` stays available only for a model whose catalog declares language
  detection; incompatible installed models remain visible but cannot be
  activated for the current language.

- [ ] **Step 1: Record per-language benchmark decisions**

Add aggregate WER/latency/stability rows and one explicit `pass`, `beta`, or
`blocked` decision for every candidate. Do not expose a code marked blocked.

- [ ] **Step 2: Write settings and compatibility tests**

Assert old `auto`/`ru`/`en` settings still load, each passing code round-trips,
Nemotron catalog filtering rejects unsupported codes, and `auto` cannot select
a model without language detection.

- [ ] **Step 3: Add passing languages and beta labels**

Use native language names in the selector, keep UI strings localized in all 15
locale dictionaries, and show the selected Live model’s limitations before
recording.

- [ ] **Step 4: Run tests, build, version, and document the rollout**

Run settings/model/i18n suites plus the full frontend build. Increment the alpha
counter, update root technical docs and product traceability, and run the staged
review once before the release commit. Do not publish without a separate user
request.

---

## Plan self-review result

- Specification coverage: all approved UX choices, chunk preservation, model
  selection, Me/Them behavior, glossary options, audio retention, failure
  recovery, languages, packaging, and migration have an owning task.
- Placeholder scan: passed; every error path and test action has an owner.
- Contract consistency: settings, quality values, glossary modes, event names,
  runtime commands, stream IDs, and model IDs use one spelling throughout.
- Deliberate split: Milestone A is independently shippable with the existing
  chunk engine; Milestone B starts only after benchmark approval.
