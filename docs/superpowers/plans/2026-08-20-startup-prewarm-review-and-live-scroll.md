# Startup Prewarm Review and Live Scroll Investigation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Review and complete `feat/startup-ready-prewarm`, preserve and harden the confirmed dirty-tree fixes, diagnose live-transcript scroll jank, commit the reviewed scope, and fast-forward it into local `main`.

**Architecture:** Keep the existing startup-prewarm policy as an isolated backend decision, and treat final capture validation, silent-track suppression, draft-language guidance, and the Settings capability map as separate paths that share one release bump. Diagnose scroll performance without folding an unrequested optimization into this branch; use browser evidence to distinguish unstable-tail updates from committed-list reconciliation.

**Tech Stack:** Python 3.12, pytest, Svelte 5, Node test runner, Vite, pywebview bridge, agent-browser/Chromium.

## Global Constraints

- Preserve every pre-existing modified file in the confirmed dirty-tree scope.
- Keep `config.APP_VERSION`, `README.md`, and `AGENTS.md` on the same alpha version.
- Add user-facing strings to all 15 locale dictionaries.
- Update `ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`, and `README.md` wherever the touched behavior is described.
- Run `npm.cmd run build` after frontend edits.
- Run the staged `cmdc` review once, using `deepseek/deepseek-v4-flash` with a bounded maximum of 100 turns; make at most one environment probe on failure.
- Do not push or publish a release; the requested terminal Git operation is a local merge into `main`.

---

### Task 1: Review the committed startup-prewarm branch

**Files:**
- Review: `gui/web_api.py`
- Review: `tests/test_prewarm_policy.py`
- Review: `ARCHITECTURE.md`
- Review: `BACKEND.md`
- Review: `FRONTEND.md`
- Review: `README.md`
- Review: `AGENTS.md`
- Review: `config.py`

**Interfaces:**
- Consumes: `WebApi.get_live_streaming_setup(validate: bool = True) -> dict`
- Produces: evidence that `_prewarm_at_startup()` skips only a ready Streaming + Keep Quick path and that settings changes re-entering a final-engine path call `_prewarm_local_engine()`.

- [x] **Step 1: Compare both branch commits against `main`**

Run: `git diff main...HEAD` and `git show 476559c de44e5c`

- [x] **Step 2: Trace startup and re-warm callers**

Confirm constructor startup, mode changes, live enable/method changes, and post-Stop policy changes reach `_prewarm_if_engine_needed_again()`.

- [x] **Step 3: Run the focused prewarm suite**

Run: `.venv\Scripts\python.exe -m pytest tests\test_prewarm_policy.py -q`
Expected: all prewarm-policy tests pass.

### Task 2: Harden the dirty transcription and capture fixes

**Files:**
- Modify: `transcribe/pipeline.py`
- Modify: `gui/web_api.py`
- Modify: `tests/test_pipeline.py`
- Modify: `tests/test_web_api_recording.py`
- Modify: `frontend/src/lib/i18n/locales/*.js`

**Interfaces:**
- Consumes: `track_has_speech(path: Path) -> bool`, `_stream_health(stream, elapsed) -> dict`, `_draft_language_hint(draft) -> str | None`
- Produces: silent-channel ASR suppression on both Call channels and both Online inputs, a final lost-audio warning based on `duration - last_chunk_end`, and conservative Russian guidance only for the supported Cyrillic incident path.

- [x] **Step 1: Add regression expectations for quiet usable speech and silent Online system audio**

Add a `-45 dBFS` speech fixture that remains transcribable, and assert that a silent Online `them` track never enters `_room_segments()`.

- [x] **Step 2: Align the silence floor with capture health and gate both Online channels**

Use the existing `-50 dBFS` capture-health boundary and return an empty remote segment list when the Online system track has no speech-level windows.

- [x] **Step 3: Make the final capture warning describe missing duration, not necessarily a missing tail**

Keep the `{minutes}` payload, but change all 15 localized messages from “last minutes” to “about N minutes of audio are missing,” because a device can stop and later resume while timestamps remain compact.

- [x] **Step 4: Run focused backend tests**

Run: `.venv\Scripts\python.exe -m pytest tests\test_pipeline.py tests\test_web_api_recording.py tests\test_prewarm_policy.py -q`
Expected: all selected tests pass.

### Task 3: Complete the Settings capability map safely

**Files:**
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/lib/i18n/locales/*.js`
- Modify: `frontend/tests/models.test.mjs`
- Modify: `FRONTEND.md`

**Interfaces:**
- Consumes: settings/model snapshots and masked credential presence already loaded by `SettingsDialog`.
- Produces: separate Local models and AI models sections plus a Models status strip whose readiness icons reflect required credentials without treating an optional Custom API key as mandatory.

- [x] **Step 1: Correct readiness semantics**

Recognition is ready for Groq only when a Groq credential exists; Custom AI is ready when a base URL and selected model exist, even with no API key.

- [x] **Step 2: Add pure readiness regression coverage**

Extract the status semantics into a pure helper and cover Groq-without-key and keyless-Custom readiness states; the mandatory Svelte build validates the component integration.

- [x] **Step 3: Build and run frontend tests**

Run: `npm.cmd run build`

Run: `node --test --test-concurrency=1 tests/calendar.test.mjs tests/compiled-lock.test.mjs tests/contrast.test.mjs tests/dedupe.test.mjs tests/exit-dialog.test.mjs tests/glossary.test.mjs tests/i18n.test.mjs tests/live-qa.test.mjs tests/live-sidebar.test.mjs tests/models.test.mjs tests/primitives.test.mjs tests/progress.test.mjs tests/recorder.test.mjs tests/speaker.test.mjs tests/transcription.test.mjs`

Expected: build exits zero and all 15 frontend test files pass.

### Task 4: Synchronize release documentation and validation

**Files:**
- Modify: `config.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `ARCHITECTURE.md`
- Modify: `BACKEND.md`
- Modify: `FRONTEND.md`

**Interfaces:**
- Produces: `0.1.0-alpha.152` in all canonical locations and current test counts derived from the executed suites.

- [x] **Step 1: Bump and synchronize the prerelease version**

Change `0.1.0-alpha.151` to `0.1.0-alpha.152` in `config.APP_VERSION`, `README.md`, and `AGENTS.md`.

- [x] **Step 2: Document each behavior change**

Describe final capture-gap warnings, silent Call/Online track suppression, draft-assisted Russian Improve, the six Settings sections, and the capability strip.

- [x] **Step 3: Run the complete Python suite and consistency checks**

Run: `.venv\Scripts\python.exe -m pytest tests\ -q`

Run: `git diff --check`

Expected: the full suite passes and the diff check is silent.

### Task 5: Diagnose live-scroll jank and preserve evidence

**Files:**
- Evidence: `C:\Users\Yakau\.codex\visualizations\2026\08\20\01a01ea0-81fd-7250-b9fc-a4d5c38ec9a2\live-scroll-dogfood\report.md`
- Review: `frontend/src/components/LivePanel.svelte`
- Review: `frontend/src/lib/bridge.js`

**Interfaces:**
- Consumes: `live_delta` committed arrays and `liveUnstable` tail replacement.
- Produces: reproducible measurements and a scoped follow-up recommendation without changing shipped scroll behavior in this branch.

- [x] **Step 1: Reproduce with a long live drawer**

Inject 1,000–2,000 stable rows, keep committed events arriving while scrolling upward, and record browser long tasks/frame gaps.

- [x] **Step 2: Run the unstable-tail control**

Update only `liveUnstable` at the same rate and verify recurring long tasks do not reproduce.

- [x] **Step 3: Record the issue evidence**

Save the focused report, screenshots, video, and DevTools trace under the visualization workspace.

### Task 6: Review, commit, and merge

**Files:**
- Stage: every confirmed branch/dirty-tree file plus this plan

**Interfaces:**
- Produces: one reviewed commit on `feat/startup-ready-prewarm`, followed by a fast-forward local merge into `main`.

- [x] **Step 1: Stage the complete confirmed scope**

Run: `git add` with the explicit changed-file list, then inspect `git diff --cached --stat` and `git status --short`.

- [x] **Step 2: Run the one-shot external review gate**

Use the repository PowerShell review prompt with `cmdc -p --model deepseek/deepseek-v4-flash --max-turns 100`; fix only findings reproduced against the code and tests.

Result: the single complete-branch review produced no output for about 150 s
and was stopped. The one allowed `cmdc status` probe immediately confirmed the
Command Code account was authenticated, so the attempt was classified as the
documented non-interactive environment/tool failure rather than a diff verdict;
it was not retried.

- [ ] **Step 3: Commit without attribution trailers**

Commit subject: `fix: harden live recording recovery and model setup`

Commit body includes: `Bump 0.1.0-alpha.151 -> 0.1.0-alpha.152.`

- [ ] **Step 4: Fast-forward local main**

Switch to `main`, run `git merge --ff-only feat/startup-ready-prewarm`, and verify `git status --short --branch` plus `git log --oneline --decorate -5`.
