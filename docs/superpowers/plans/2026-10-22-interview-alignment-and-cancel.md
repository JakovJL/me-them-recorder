# Interview Alignment and Real Cancel Implementation Plan

**Goal:** Fix BUG-034..038 in one alpha.346 change: question focus with `resolved_question`, Quick→Full chaining, draft ownership, a local Interview trace, provider requests that really close on Cancel, and background-job Cancel reachable from every screen.

**Spec:** `../specs/2026-10-22-interview-alignment-and-cancel-design.md` (decisions and deviations from the owner draft are in §9).

**Tech Stack:** Python 3.12, urllib/http.client, pywebview/Qt, Svelte 5, Node tests, pytest.

## Global Constraints

- Use only `D:\PROGS\proj\me-them-recorder`; preserve the uncommitted alpha.345 work and unrelated dirty files. No worktrees, no parallel writers.
- No commits, push, PR, release or deployment without the owner's explicit command.
- No live provider calls, recordings or heavy benchmarks; `tools/interview_replay.py --send` runs only on the owner's request.
- Tasks run in order; each ends with its targeted tests green before the next starts.
- One version bump at the end: `0.1.0-alpha.345` → `0.1.0-alpha.346`.

### Task 1: Cancellable provider transport (BUG-037)

**Files:** `analysis/core.py`, `analysis/openrouter.py`, `analysis/groq.py`, `analysis/cerebras.py`, `analysis/custom_api.py`, `gui/webapi/analysis.py`; tests `tests/conftest.py`, new `tests/test_transport_cancel.py`, adjusted transport tests.

**Interfaces:** `core.open_url(request, timeout, *, cancel=None, direct=False)` — context manager. Without `cancel` it is the plain `urllib.request.urlopen` (direct: a no-proxy opener). With `cancel` it opens through `core._cancellable_open(request, timeout, scope, direct)` whose HTTP/HTTPS connection classes register their socket in a `_CancelScope`; a watcher polls the event every 0.1 s and aborts with `shutdown` + `detach` + `socket.close(fd)`. Any exception raised after the event fired becomes `AnalysisCancelled`.

- [x] Add failing tests against a local socket server: silent headers, trickling body, SSE stream, non-SSE body, Custom `force_blocking`, retry backoff — worker must exit ≤ 1 s after cancel; per-part `_request_validated` must see the cancel.
- [x] Implement `_CancelScope`, `open_url`, `_cancellable_open` in core; idempotent abort, close under one lock, registration after cancel aborts at once.
- [x] Route every transport request branch through `open_url`; replace retry `time.sleep` with `core._interruptible_sleep(delay, cancel)`; add cancel checkpoints to the non-SSE degrade join.
- [x] Pass `cancel` into `_analyze_part` / `_answer_part`; give every provider's `answer_question` a cancel-aware `request_json`.
- [x] Log cancel requests and worker exit (provider, elapsed) in `gui/webapi/analysis.py`.
- [x] Update `install_urlopen` to also patch `core._cancellable_open`; fix fakes that must accept new keyword arguments.
- [x] Run `pytest tests/test_transport_cancel.py tests/test_analysis_cancel.py tests/test_openrouter_stream.py tests/test_analysis_groq.py tests/test_analysis_cerebras.py tests/test_custom_api.py tests/test_analysis.py -q`.

### Task 2: Background Cancel everywhere (BUG-038)

**Files:** `gui/webapi/analysis.py`, `gui/webapi/history.py`, `gui/web_api.py`, `frontend/src/lib/store.js`, `frontend/src/lib/bridge.js`, new `frontend/src/components/BackgroundJobs.svelte`, `RightSidebar.svelte`, `HistoryView.svelte`, locales; tests in `tests/` and `frontend/tests/`.

**Interfaces:** event `question_job` (bool) mirrors `analysis_job` at every emission point; store `questionJobRunning`.

- [x] Backend: emit `question_job` on start, finish, error, cancel, meeting load, refresh and recording start; test the sequence.
- [x] Extract the chips into `BackgroundJobs.svelte` with Cancel buttons calling `cancelAnalysis` / `cancelQuestion`; Q&A chip follows `questionJobRunning` like the summary chip.
- [x] Render it in `RightSidebar` and on History; new labels in all 15 locales.
- [x] Compiled-component tests: other meeting, recording started, History view, Cancel calls the bridge.

### Task 3: Draft ownership (BUG-036)

**Files:** `gui/webapi/interview_tiers.py`, `frontend/src/lib/ghost.js`, `frontend/src/components/GhostAnswer.svelte`, `frontend/src/lib/ghost-demo.js`, locales; tests `tests/test_interview_tiers*.py`, `frontend/tests/ghost-ui.test.mjs`.

**Interfaces:** slot adds `attempt_id`, `draft_owner {request_id, attempt_id}`, `draft_complete`, `draft_version`, `phase`, `resolved_question`, `full_basis`, `revises_quick`; history entries add `attempt_id`. Deltas carry `attempt_id` and `draft_version`.

- [x] Backend regressions: ready(Q1) → running(Q2) keeps D1 owned by Q1; first nonempty Q2 delta switches owner; error/cancel keep `draft_complete=false`; retry keeps request id with a new attempt.
- [x] Implement in `_interview_tier_begin_locked`, `on_delta`, finish/error/cancel paths; normalize the new fields in `ghost.js`.
- [x] `GhostAnswer.svelte`: main card only for the current attempt; one labeled previous card (answer vs attempt), no duplicate history card; "incomplete" label; Copy copies the card it sits on.
- [x] Compiled-component tests for Q1 → waiting Q2 → first Q2 text → final, retry, error.

### Task 4: Question focus, `resolved_question`, prompt policy (BUG-034, BUG-035)

**Files:** `analysis/interview.py`, `gui/webapi/interview.py`, `gui/webapi/interview_tiers.py`, `output.py`, `mcp/queries.py`, `frontend/src/components/GhostPanel.svelte`, `frontend/src/lib/interview.js`; tests `tests/test_interview*.py`, `tests/test_mcp*.py`, frontend tests.

**Interfaces:** `select_focus(segments) -> InterviewFocus(interviewer, tail, related, hint)`; provisional tail keeps `source_start`. Schema: `resolved_question` first; Full adds `revises_quick`. Result adds `resolved_question`, `resolved_question_source`.

- [x] Anonymized regression cases from the 2026-10-21 rehearsal: `scratch`, `work`, `cases`/`project` fragments, overlapping candidate speech, backchannel in a pause, new question after an answer, manual clarification, long automatic question.
- [x] Implement `select_focus` (15 s gap, ≥ 4 words or ≥ 2.5 s breaking candidate turn) and keep `select_question` returning the focus hint for legacy callers.
- [x] Rewrite `build_messages` focus/clarification blocks and the system policy (§3 of the spec); per-tier schema; tolerant normalization with focus fallback.
- [x] Store `resolved_question` in slots and history; sidecar normalization keeps it; MCP whitelist adds the new safe fields; Ghost question line prefers the resolved question.
- [x] Update INT-002 / INT-004 wording with the code.

### Task 5: Quick → Full chaining (INT-009)

**Files:** `gui/webapi/interview_tiers.py`, `analysis/interview.py`, `GhostAnswer.svelte`, locales; tests `tests/test_interview_tiers*.py`, frontend tests.

**Interfaces:** group gains `admitted_at`, `quick_settled` (Event) and `quick_outcome`; Full job gains `basis`. `FULL_WAIT_FOR_QUICK_S = 5.0`. `generate_interview_answer(..., basis=None)` adds the `<quick_draft>` block for Full.

- [x] Tests with deferred threads and a fake clock: Quick done < 5 s; Quick error; Quick cancel; deadline; deadline racing Quick finish (exactly one Full request); late Quick; cancel waiting Full; new Quick press; Stop/new Start; Full-only without autostart; Retry Full keeps basis; Retry Quick leaves Full alone.
- [x] Full worker waits (0.1 s polls on its cancel and `quick_settled`), then decides basis under the lock and records `full_basis`; Quick success/error/cancel settle the group once.
- [x] Full prompt basis block and `revises_quick`; UI shows "waiting for Quick" and "Refined answer" through existing compact status slots.

### Task 6: Interview trace (INT-014)

**Files:** new `gui/webapi/interview_trace.py`, `gui/webapi/interview.py`, `gui/webapi/interview_tiers.py`, `gui/webapi/ghost.py`, `gui/webapi/history.py`, `analysis/interview.py`, `output.py`, `frontend/src/lib/ghost.js`, `frontend/src/lib/bridge.js`, `GhostAnswer.svelte`, `GhostPanel.svelte`, new `tools/interview_replay.py`; tests new `tests/test_interview_trace.py`, frontend tests.

**Interfaces:** `ask/retry/cancel_interview_answer(..., context=None)` (optional; old calls unchanged); `note_interview_ui_event(event)` records view/open-Full/Copy/draft-applied and never starts generation; `generate_interview_answer(..., on_event=None)` reports request messages and first delta.

- [x] Writer: one daemon thread, RAM buffer, append flush ≤ 1 s, immediate flush for actions and completions, system prompt by hash, prefix-append draft versions, tombstones on delete, RAM-only when saving is off, failure → RAM + warning + shared Retry.
- [x] Wire backend events (admission, focus, request, first delta, versions, finish/error/cancel/superseded, Full decision) and UI events (context from buttons and hotkeys, applied draft acks, Copy owner).
- [x] `delete_saved_meeting` removes the trace; history/search/export ignore it; malformed lines are skipped.
- [x] `tools/interview_replay.py` dry-run over a saved meeting; test it on a synthetic sidecar.
- [x] Tests: chain reconstruction, saving off, write failure, deletion race, corrupt trace.

### Task 7: Docs, version, verification

**Files:** `config.py`, `README.md`, `AGENTS.md`, `release-notes.md`, `ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`, `docs/FRONTEND_STRUCTURE.md`, `docs/requirements/*`, `docs/testing/*`, `docs/plans_bugs.md`, `PLANS.md`.

- [x] Bump to alpha.346; README Status and AGENTS version line; release notes keep the alpha.345 delta and add this one (base stays alpha.344).
- [x] Bridge contract, pipeline and component docs; INT-002/004/005/009, new INT-014, ANA-006; acceptance criteria, manual scenarios, traceability; BUG-034..038 "fixed locally, live acceptance pending".
- [x] `pytest tests/ -q`, `node --test --test-concurrency=1 frontend/tests/*.test.mjs`, `cd frontend && npm run build`, `python tools/req.py --check`; update test counts.
- [x] One bounded OpenCode review if the CLI is available; verify each finding against the code. Done: fixed both chips visible together, background Q&A answer saved to its meeting, trace flush outside the interview lock; kept Q&A streaming (existing cancel-selects-streaming contract, documented) and forget-before-delete (prevents the trace file reappearing).
