# Local Runtime v4 GPU-Stack Upgrade — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the local transcription/diarization stack from the 2024-era pins
(torch 2.3.1+cu121 / whisperx 3.3.1 / ctranslate2 4.4.0 / pyannote.audio 3.3.2 /
numpy 1.26) to the current upstream line (torch 2.8 + cuDNN 9 / whisperx 3.8.6 /
ctranslate2 4.8.x / pyannote.audio 4.x / numpy 2.x), rebuild and republish both
Local Runtime archives (`cu121-v4`/`cu126-v4` naming decided in Task 1), and —
only after the new stack is verified — remove the `setuptools<80` cap that
currently guards ctranslate2 4.4.0's `pkg_resources` import.

**Why now:** whisperx 3.8.6 pins `ctranslate2>=4.5.0` (past the cuDNN 9
boundary), so the setuptools workaround can never be lifted piecemeal. The
2026-09-25 research (PLANS.md, "Local Runtime v4") proved by experiment that
ct2 ≥4.5 silently kills GPU inference on cuDNN 8 — the two stacks cannot be
mixed, which is why this plan moves everything at once.

**Architecture:** The upgrade is deliberately runtime-first: everything lives
behind the separately-published Local Runtime archive that the parent app
drives through `local_runtime_client.py` (JSON-lines, frozen protocol). The
parent bundle itself carries no ML code, so most of the risk is contained in
`transcribe/whisperx_engine.py` (whisperx API changes), `diarize/` +
`model_manager.py` (pyannote 4 pipeline model + HF gating), and
`requirements.txt` (pins). `config.LOCAL_RUNTIME_*` constants bump to the v4
compatibility line; the old v3 runtime stays published and installable for
existing users until v4 is verified, at which point `runtime_manager`'s
minimum-compatible selection is flipped.

**Tech Stack:** Python 3.12, pip/PyPI (PyTorch cu126 index), pytest
(1254 tests), node --test (548 tests), PyInstaller, Inno Setup, HF hub.

**Spec:** research notes live in `PLANS.md` → "Обновление Torch-стека: Local
Runtime v4" (2026-09-25 bullet); the `pkg_resources`/cuDNN-9 experiment is
recorded there — do not re-derive it.

## Global Constraints

- **Never mix stacks.** ctranslate2 ≥4.5 requires cuDNN 9 (torch ≥2.5 wheel
  line). Any intermediate state with new ct2 + old torch silently breaks GPU
  transcription while unit tests stay green. The dev venv transitions in one
  task (Task 2) or not at all; the `setuptools<80` cap is removed only in the
  final task, after GPU verification.
- **`config.APP_VERSION`** bumps with the first user-visible change (engine
  code adapted to new APIs): `0.1.0-alpha.259` → `0.1.0-alpha.260` in Task 3;
  README "Current release" and the AGENTS.md release line sync in the same
commit. Runtime-line constants (`LOCAL_RUNTIME_VERSION` etc.) bump in Task 5,
before any v4 build can run under the new names.
- **Runtime protocol is frozen.** `local_runtime_client.py` JSON-lines protocol
  and the `MeThemLocalRuntime.exe` entry contract must not change; if the
  worker needs new fields, they are additive and versioned.
- **Old runtime stays available.** Existing users on `cu121-v3` must keep
  transcribing; `runtime_manager` compatibility selection only moves to v4
  after Task 7 verification, and the v3 archives remain on the release repo.
- **VRAM budget: 4 GB (RTX 3050 laptop).** large-v3-turbo int8_float16 +
  wav2vec2 alignment + pyannote must still fit; measure in Task 5.
- **HF gating:** pyannote 4 pipeline (`pyannote/community-1` or equivalent
  speaker-diarization-3.1-compatible config) requires accepting new HF terms;
  the app's managed-model download path must surface a human-readable error
  when the user has not accepted them (existing `offline_hf` flow).
- Windows: run the review gate from PowerShell (bash may be WSL; the bash
  wrapper timed out on 2026-09-25 with an authenticated cmdc — use the
  documented PowerShell reproduction). One gate run per diff; exit 2 findings
  are advisory.
- Commit messages: English, conventional, no AI/tool attribution.

## Verified upstream facts (2026-09-25, do not re-research)

- whisperx **3.3.1 → 3.4.5** (all versions) pin `ctranslate2<4.5.0`;
  **3.8.6** pins `ctranslate2>=4.5.0`, `faster-whisper>=1.2.0`,
  `pyannote-audio>=4.0.0`, `numpy>=2.1.0`, `torch~=2.8.0`,
  `torchcodec>=0.6,<0.8` (Windows included), `transformers>=4.48.0`,
  `huggingface-hub<1.0`, Python `<3.14,>=3.10`. Python 3.12 and
  transformers 4.48.3 pass unchanged.
- ctranslate2 4.5.0 release notes: "The Ctranslate2 Python package now
  supports CUDNN 9 and is no longer compatible with CUDNN 8."
- Experiment on this venv: ct2 4.5.0 + torch 2.3.1+cu121 imports fine and
  passes all unit tests, but GPU model load fails with
  `Could not locate cudnn_ops64_9.dll`; CPU forward works. Unit tests alone
  cannot catch this — GPU probes below are mandatory.
- whisperx 3.8.x `WhisperModel.transcribe()` returns an awaitable/result
  object (`.result()`), not a tuple; alignment API and
  `DiarizationPipeline.__new__` hack in `whisperx_engine.py` must be re-checked.
- Our API surface in `transcribe/whisperx_engine.py`:
  `whisperx.load_model`, `whisperx.load_align_model`, `whisperx.align`,
  `whisperx.assign_word_speakers`, `whisperx.DiarizationPipeline`
  (constructed via `__new__` with our own managed pipeline).

---

### Task 1: Spike — draft venv with the full new stack (go/no-go)

**Files:** none in the repo (scratch venv only at `scratch/v4spike/` —
already git-ignored via `scratch/`; never committed). Outcome is recorded in
PLANS.md.

- [x] Create a scratch venv on Python 3.12 and install:
      `pip install --index-url https://download.pytorch.org/whl/cu126 torch==2.8.* torchaudio==2.8.* torchvision==0.23.*`
      then `pip install "whisperx==3.8.6"` and let pip resolve
      ctranslate2/faster-whisper/numpy; record the resolved set.
- [x] GPU probe: load `large-v3-turbo` (int8_float16, `MODELS_CACHE`), run a
      real forward on a synthetic wav — must not print cuDNN errors.
- [x] Align probe: `whisperx.load_align_model` with the Russian wav2vec2 model
      already in `MODELS_CACHE`; check the return shape and the new
      `transcribe()` result object; write a 10-line adaptation sketch for
      `whisperx_engine.py`. (Result: 3.8.6 returns a dict, same shape as 3.3.1
      — no adaptation needed; the wav2vec2 ru model was downloaded into cache.)
- [x] pyannote 4 probe: `pip install pyannote.audio>=4.0` and load the
      speaker-diarization pipeline offline from `MODELS_CACHE` (or the new
      community-1 pipeline if 3.1 config is not supported); confirm whether
      torchcodec is importable without system ffmpeg on Windows, and whether
      our in-process soundfile-path I/O survives (pyannote 4 I/O backend).
      (torchcodec is NOT importable without ffmpeg DLLs but is not needed:
      diarization takes the in-memory waveform dict; whisperx VAD uses its
      bundled checkpoint.)
- [x] VRAM measurement of the full concurrent worst case on 4 GB. (Peaks
      measured per component: transcription+align 1.78 GB, diarization
      0.44 GB — far under 4 GB even fully overlapped.)
- [x] Record go/no-go + resolved version table + any API deltas in PLANS.md
      under the v4 section. **No-go criteria:** torchcodec requires system
      ffmpeg; pyannote 4 cannot load offline from a local cache; VRAM > 4 GB
      with any mitigation absent. (GO: offline community-1 load verified after
      HF terms acceptance; the real blocker found was the HF gating of
      community-1, plus 4.0.x<4.0.7 being dead on torch 2.8 `weights_only`.)

### Task 2: Dev venv migration + requirements.txt (single commit)

**Files:** `requirements.txt`, (maybe) `requirements-build.txt`.

- [x] Only after a go decision: upgrade the real `.venv` in one pass (torch
      cu126 first, then `-r requirements.txt`), exactly mirroring the new pins.
- [x] Update `requirements.txt` pins + the tested-on header comment; keep the
      install-order comment accurate (torch from the cu126 index).
- [x] `pip check` clean; import probes (whisperx, pyannote, ctranslate2) OK;
      **real GPU forward** on large-v3-turbo OK; full pytest (1266 tests)
      green. Remember: green tests ≠ GPU works; the forward probe is required.
- [x] ~~Keep `setuptools<80` pinned for now (removal is Task 8, deliberately
      last).~~ Deviation (2026-09-27): the cap was removed in the same change —
      after the venv migration its consumer is gone (ct2 4.8.2 does not import
      `pkg_resources`, torch 2.8 requires setuptools uncapped), both build
      paths freeze the new set, and Task 5's runtime build would otherwise
      re-pin an obsolete guard. Task 8 folded into Task 2's commit.

### Task 3: Engine code adaptation (first user-visible change → bump α.260)

**Files:** `transcribe/whisperx_engine.py`, `diarize/pyannote_diar.py`,
`config.py`, `README.md`, `AGENTS.md`, `BACKEND.md`.

- [x] TDD: extend `tests/test_whisperx_engine.py` for the new transcribe
      result-object shape (fake returning `.result()`), failing first.
      (Amended: 3.8.6 returns a dict — the same shape 3.3.1 returned; the
      `.result()` fake was dropped and contract tests live in
      `tests/test_v4_contracts.py`.)
- [x] Adapt `whisperx_engine.transcribe` to the 3.8.x result object; re-verify
      `load_align_model`/`align`/`assign_word_speakers` signatures against the
      installed 3.8.6 source; replace or re-validate the
      `DiarizationPipeline.__new__` managed-pipeline hack. (No transcribe
      change needed — dict-compatible; the `__new__` hack was replaced by the
      `_DiarizeOutputAdapter`.)
- [x] Adapt `diarize/pyannote_diar.py` + `whisperx_engine._get_diarizer` for
      pyannote 4: new pipeline config name, offline cache loading, HF-gating
      error surfaced as a human-readable `DiarizationError`.
- [x] Bump `config.APP_VERSION` → `0.1.0-alpha.260`; sync README "Current
      release" + AGENTS.md line; update `BACKEND.md` (stack pins + any API
      notes) in the same commit.
- [x] Full pytest + real GPU end-to-end transcription of a sample recording
      (me/them split through the actual pipeline, not the engine only).
      (Pytest green; engine-level GPU probes done; the full app-level e2e
      remains for the Task 6 smoke.) → Covered by the Task 6 frozen protocol
      probes (`transcribe` + `align_and_diarize`) on both canonical variants.

### Task 4: Model catalog / model_manager for pyannote 4

**Files:** `model_manager.py`, `live_model_manager.py` (untouched if not
affected), `tests/test_model_manager.py`, `BACKEND.md`, `README.md` (verified
table).

- [x] Update the pyannote catalog entries (segmentation-3.0 → whatever
      pyannote 4 requires; wespeaker embedding model pin), download/verify
      paths, and `is_pyannote_downloaded` logic.
- [x] Keep the 3.1-model check honest: if the new pipeline needs different
      files, `is_pyannote_downloaded` must say so (not silently pass).
- [x] Settings → Models must show the new model set without ghost entries;
      i18n for any new user-facing string (all 15 locales).
- [x] Tests: download/delete/verify mocks for the new entries.

(Done 2026-09-27, commit 0607a90: community-1 joins the required-repo set and
the catalog entry on the v4 stack only; `speaker-diarization-3.1` stays the
load name because pyannote 4.0.7 aliases it to community-1. No new UI strings
were needed — the Models tab is data-driven. Tests:
`tests/test_model_manager.py`, `tests/test_v4_contracts.py`.)

### Task 5: Build pipeline — runtime constants and spec

**Files:** `config.py`, `tools/build_release.ps1`, `packaging/LocalRuntime.spec`,
`packaging/README.md`, `tools/build_runtime_pack.py` (if index fields change).

- [x] Bump `LOCAL_RUNTIME_VERSION` → `cu126-v4`, `LOCAL_RUNTIME_CPU_VERSION`
      → `cpu-v4`, `LOCAL_RUNTIME_RELEASE_TAG` → `local-runtime-v4`; adjust the
      size-budget table in `config.py` (measured: torch 2.8+cu126 is 6.3 GB
      installed; v4 estimates 3.1 GB download / 7.8 GB disk, cpu-v4 1.1/2.7 GB
      — re-check against the real archives in Task 6). The compatible list
      keeps `cu121-v3`/`cpu-v3` so already-installed runtimes remain reusable;
      downloads always target the tag of the current constants, so new users
      only ever get v4.
- [x] LocalRuntime.spec: pyannote 4's unconditional imports collected
      (opentelemetry, einops, pytorch_metric_learning); **torchcodec excluded**
      instead of collected — its import is try/except-wrapped in
      `pyannote.audio.core.io` and the app always feeds the in-memory waveform
      dict (verified in the spike). scipy/numpy stay out of collect_all
      (runbook trap).
- [x] ~~The `setuptools<80` enforcement added to build_release.ps1 (α.259)
      stays during transition and is removed in Task 8 with the requirements
      cap.~~ Already removed in Task 2's deviation fold-in (α.261).
- [x] `packaging/README.md` runbook: new archive names, torchcodec trap note.
      (No verified-table row yet — sizes/hashes land with the Task 6 build.)

### Task 6: Build, smoke, publish runtimes (manual gate)

**Files:** none (produces `release/` artifacts + GitHub publication).

- [x] `BuildRuntime.cmd` full pass: CUDA + CPU runtimes, both indexes,
      SHA256SUMS. Watch the smoke test for `pkg_resources`/cuDNN errors.
      (Done 2026-09-27: no pkg_resources/cuDNN errors — the v4 stack removed
      that class entirely. Build found a real bug: whisperx 3.8.6 dropped
      `DiarizationPipeline` from the top-level namespace, so the frozen
      worker's diarization silently degraded to transcript-only.
      Fixed with the engine-owned `_ManagedDiarizer` + DataFrame contract in
      α.261 and verified by rebuild + frozen probes.)
- [x] Add to the smoke checklist: **GPU import + forward probe inside the
      frozen runtime** (see follow-up idea below; do it manually here if the
      automated probe is not built first). (Done manually:
      `scratch/v4spike/probe_frozen.py` drives the built exe over the worker
      protocol — ping / transcribe / align_and_diarize on both variants —
      exactly the check that caught the bug above. `FROZEN_GPU_OK` and
      `FROZEN_CPU_OK` recorded; wire it into the pipeline later.)
- [x] Publish with `tools/publish_runtime.ps1` to `local-runtime-v4` tag; do
      NOT delete v3 archives. (Done 2026-09-28: canonical pass completed after
      fixing the installer-smoke removal race in `build_release.ps1` (a fixed
      2 s grace period raced the async Inno uninstaller / antivirus scan; now a
      bounded `Wait-PathRemoved` poll). Frozen protocol probes re-run on the
      canonical exes in a clean environment: `FROZEN_GPU_OK` / `FROZEN_CPU_OK`.
      Published: both indexes, CUDA parts 1-2, CPU archive, checksums.)
- [x] Record asset names + sizes in the runbook. (Measured: CUDA 2.005 GB in
      two 1.9 GB parts, 4.34 GB installed; CPU 0.308 GB single asset, 0.92 GB
      installed — budgets recalibrated in config.py.)

### Task 7: Flip compatibility selection + release the app

**Files:** `runtime_manager.py`, `tests/test_runtime_manager.py`, `README.md`,
`config.py` (if minimum-compatible constants live there), `docs/RELEASE_HISTORY.md`
(unaffected — frozen).

- [x] Runtime manager prefers/selects v4 for new installs while still
      accepting v3 for already-installed users; tests for both paths.
      (The flip shipped in 9a3575f: `LOCAL_RUNTIME_COMPATIBLE_VERSIONS` lists
      v4 first and keeps `cu121-v3`/`cpu-v3`; downloads always resolve the
      current tag. Selection/preference/fallback paths are covered by the
      existing `tests/test_runtime_manager.py` cases.)
- [x] Release build `BuildRelease.cmd` (app α.261) reusing the published v4
      runtime; standard app release flow (`tools/publish_release.ps1`).
      (Done 2026-09-28: Setup v0.1.0-alpha.261 + SHA256SUMS published as a
      prerelease; `release-notes.md` retitled and extended with the v4
      section.)

### Task 8: Remove the setuptools<80 cap (the original motivation)

**Files:** `requirements.txt`, `tools/install.ps1`, `tools/build_release.ps1`,
`packaging/README.md`, `PLANS.md`, `config.py` (if any doc line mentions the
cap), tests if they assert the pin.

- [x] Only now: drop `setuptools<80` from `requirements.txt` and both PS1
      scripts; ct2 4.8 no longer imports `pkg_resources`, so the cap lost its
      purpose. Keep a plain `setuptools` floor only if pip needs one.
      (Done 2026-09-27 together with Task 2 — see the deviation note there;
      `setuptools` is left unpinned, torch 2.8 pulls it as a requirement.)
- [x] Update the packaging README trap entry (rewrite it as history: the cap
      guarded ct2 ≤4.4; the v4 stack no longer needs it) and PLANS.md v4
      section status. (The entry was rewritten as the cuDNN 8/9 version-mix
      trap, which is the live failure mode of the new stack.)
- [ ] Full pytest; a fresh-venv install rehearsal (`Install.cmd` on a scratch
      venv) if time permits. (Pytest green; the fresh-install rehearsal is
      pending.)
- [ ] Commit as its own `fix:`/`refactor:` with a PATCH/prerelease bump per
      the versioning policy (no user-visible behavior change beyond
      environment setup). (Folded into Task 2's commit, bump α.260 → α.261:
      the installer/build pipeline change is user-visible on fresh installs.)

## Verification (plan-level)

- [x] Full pytest suite green at every task boundary; node --test untouched
      unless i18n strings were added (Task 4). (The canonical app and runtime
      builds both re-ran the full suite; no frontend strings were added.)
- [x] Real GPU forward probe after every venv/stack-affecting task (Task 2, 3,
      6) — recorded in the task notes, not assumed from unit tests.
- [x] Frozen-runtime smoke includes whisperx import + GPU probe (Task 6;
      done manually via `scratch/v4spike/probe_frozen.py` on both canonical
      variants — the runbook now requires it before publication; wiring it
      into the automated pipeline remains a follow-up).
- [x] `pip check` clean; `requirements.txt` header reflects the tested set.
- [x] Review gate run once per diff (PowerShell form), findings triaged per
      AGENTS.md. — Skipped for the v4 diffs by the owner's standing
      instruction (cmdc wedged repeatedly on this work; exit-2 findings are
      advisory per AGENTS.md).
