# Ghost Stop and Preparation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Stop → Start restart the Interview/Ghost engine promptly and restore saved preparation after Interview → Call → Interview.

**Architecture:** Keep the normal Call/Room Stop path. Interview/Ghost Stop invalidates its streaming generation and retires its own runtime client without the final drain/offline replay. Frozen source audio saves in a background job with retry and exit/deletion protection; the existing quick-text/Interview archive remains the short foreground commit. Preparation follows saved settings only while its local draft still equals its saved baseline.

**Tech Stack:** Python 3.12, pywebview/Qt, Svelte 5, Node tests, pytest.

## Global Constraints

- Use only `D:\PROGS\proj\me-them-recorder`; preserve unrelated dirty files.
- Keep materials saving on by default (INT-013); saving off writes no materials.
- No live models, recording, heavy benchmarks, push, PR, release or deployment.
- Use existing tokens, Dialog, Dropdown, messages and all-locale message keys.
- Execute inline in this chat; OpenCode owns only the explicitly delegated Prepare files. No automatic commits before owner verification.
- Bump `0.1.0-alpha.344` to `0.1.0-alpha.345`; synchronize contract docs, counts, requirements and release delta.

### Task 1: Preparation draft ownership (BUG-033)

**Files:** `frontend/src/components/InterviewSetup.svelte`, `frontend/tests/interview-ui.test.mjs`.

**Interfaces:** Persisted truth is `settings.interview_profile`; `draftBaseline` identifies whether a draft has user changes. `interview-prepare` opens the global `dialogOnly` instance.

- [x] OpenCode: add component regressions and observe stale empty/populated drafts fail.
- [x] OpenCode: refresh clean drafts from saved settings on reopen/hydration; retain dirty/rejected drafts.
- [x] Codex: verify the actual global event path with two instances and the mode round trip after saving.
- [x] Run `node --test --test-concurrency=1 frontend/tests/interview-ui.test.mjs`.

### Task 2: Runtime retirement and fast Stop (BUG-032)

**Files:** `live_runtime_client.py`, `gui/web_api.py`, new `gui/webapi/recording_saves.py`, `gui/webapi/history.py`; tests in `tests/test_live_runtime_client.py` and new `tests/test_ghost_recording_stop.py`.

**Interfaces:** `retire_live_runtime_client(client=None)` detaches/poisons the old client so late unload/finalize cannot start a process or touch the next client. `retry_recording_save(stem)` restarts one failed immutable source job. `recording_saves` snapshots contain only stem/title/state/error, never audio/profile data.

- [x] Add failing regressions for blocked audio save, immediate next Start, saving off, failed save/retry, close/deletion protection and old client retirement.
- [x] Capture session/generation/event/client in the streaming thread's launch closure. Drop discarded generations even while no newer worker is running.
- [x] Route Interview/Ghost Stop to immediate runtime retirement, committed-text archive and background source save; retain ordinary routing.
- [x] Retain failed jobs in RAM. Retry has one admission lock; exit and destructive cleanup respect pending stems.
- [x] Run `pytest tests/test_ghost_recording_stop.py tests/test_live_runtime_client.py tests/test_live_worker.py tests/test_nemotron_stop.py tests/test_interview_tiers.py tests/test_web_api_recording.py -q` in `.venv`.

### Task 3: Honest transport and background-save feedback

**Files:** new `frontend/src/components/RecordingSaveStatus.svelte`, `GhostPanel.svelte`, `App.svelte`, `lib/store.js`, `lib/bridge.js`, existing `ghost-ui.test.mjs`.

**Interfaces:** `recordingSaves` follows initial hydration and the `recording_saves` event. Shared inline status uses existing `status.savingWav`, `error.saveFailed`, `interview.retrySave`. Pending source saves never disable Start.

- [x] Mount one shared saving/retry notice in Ghost and normal presentation.
- [x] Keep Start disabled during actual stop or an independently running final transcription; expose the reason.
- [x] Test delayed save completion, retry admission, errors, current capture preservation and transport state.
- [x] Run focused frontend tests and `npm --prefix frontend run build`.

### Task 4: Verification and documentation

**Files:** `config.py`, `AGENTS.md`, `README.md`, `release-notes.md`, `BACKEND.md`, `ARCHITECTURE.md`, `FRONTEND.md`, `docs/FRONTEND_STRUCTURE.md`, requirements/acceptance/manual/traceability, `docs/UX-CONTRACT.md`, `PLANS.md`, bug register and verification report.

- [x] Update behavior/version/test counts; preserve release scope and other roadmap entries.
- [x] Run requirement check, premium static audit and applicable browser checks with synthetic data.
- [ ] Receive an independent review verdict: the bounded OpenCode/DeepSeek read-only run timed out at 300 s after 45 reads/searches, without findings or a final verdict. Code hashes were unchanged; no repeat run is planned.
- [x] Report source/build/shortcut evidence and clearly separate simulated checks from live device acceptance.
