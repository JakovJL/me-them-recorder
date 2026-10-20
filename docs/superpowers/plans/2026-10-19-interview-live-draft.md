# Interview Live Draft Answers Implementation Plan

> **For agentic workers:** Execute this plan inline with the executing-plans workflow. Keep each step scoped to the current Interview/Ghost request path and do not commit or publish.

**Goal:** Let the user request an interview answer as soon as an interviewer utterance is visible in the gray live draft.

**Architecture:** The backend snapshots the current `them` unstable tail together with committed live segments at click time. It adds that tail only to the frozen in-memory provider request and retry snapshot; the persistent interview archive continues to contain committed segments only. The Interview and Ghost frontends use the same helper to enable their existing answer actions from that tail without sending requests automatically.

**Tech Stack:** Python WebApi mixins, Svelte 5 stores/components, pytest, Node test runner, Vite.

## Global Constraints

- Preserve the public `ask_interview_answer(question="", tier="")` bridge signature.
- Never persist or append the unstable tail to saved transcript segments or the `.interview.json` segment archive.
- Keep the clicked request and retry snapshot immutable while recording continues.
- Do not stop, restart, or alter the user's active recording or audio devices.
- Bump the alpha counter for this user-visible behavior and synchronize `config.py`, `README.md`, and `AGENTS.md`.
- Update the requirement, acceptance criteria, traceability, manual scenario, and backend/frontend architecture docs in the same change.

---

### Task 1: Freeze the current interviewer draft for an answer request

**Files:**
- Modify: `gui/web_api.py` to capture each current `live_delta` draft by stream.
- Modify: `gui/webapi/interview.py` to build a request-only snapshot from committed segments plus the current `them` draft.
- Modify: `gui/webapi/interview_tiers.py` to use that same snapshot for Quick and Full requests and their shared retry group.
- Test: `tests/test_interview_bridge.py`, `tests/test_interview_tiers.py`.

**Interfaces:**
- `InterviewMixin._interview_note_live_delta(event, generation)` records the current `me`/`them` draft under the live-segments lock and rejects stale generations.
- `InterviewMixin._interview_request_snapshot_locked()` returns `(segments, question)`; its `them` draft is provisional, ordered after committed segments, and absent from the persistent archive.
- `InterviewTiersMixin._interview_tier_freeze_locked(question, question_override, segments)` freezes the same request-only segments for both tiers.

- [x] Add tests proving an unstable interviewer tail enables an empty-question request, reaches the provider snapshot and submitted-question metadata, and remains absent from the saved `segments` archive.
- [x] Add a retry test proving the exact original provisional snapshot is reused after newer live speech arrives.
- [x] Add a Ghost Quick/Full test proving both tiers receive the same provisional snapshot.
- [x] Run the focused Python tests and confirm the tests fail before implementation and pass afterward.

### Task 2: Make the existing answer controls ready from the live interviewer draft

**Files:**
- Modify: `frontend/src/lib/interview.js` to export a helper combining the latest committed interviewer block with the current live `them` tail.
- Modify: `frontend/src/components/InterviewPanel.svelte` and `frontend/src/components/GhostPanel.svelte` to use that helper for readiness.
- Test: `frontend/tests/interview-ui.test.mjs`, `frontend/tests/ghost-ui.test.mjs`.

**Interfaces:**
- `latestLiveThemBlock(segments, unstable)` returns the current interviewer block when `unstable.them.text` is non-empty, otherwise it preserves `latestThemBlock(segments)` behavior.
- Transcript updates only enable the existing control; they never send an AI request without the user's click/hotkey.

- [x] Test that a gray `them` tail alone enables Get answer in Interview and Quick/Full in Ghost.
- [x] Test that the tail itself never triggers a provider request and that an empty tail preserves committed-only behavior.
- [x] Run the focused compiled UI tests and the full frontend test suite.
- [x] Run the required frontend production build.

### Task 3: Update requirement and technical documentation

**Files:**
- Modify: `docs/requirements/PRODUCT_REQUIREMENTS.md`, `docs/requirements/ACCEPTANCE_CRITERIA.md`, `docs/testing/TRACEABILITY.md`, `docs/testing/MANUAL_SCENARIOS.md`, and create `docs/testing/2026-10-19-interview-live-draft.md` for fresh evidence.
- Modify: `FRONTEND.md`, `BACKEND.md`, `ARCHITECTURE.md`, `docs/FRONTEND_STRUCTURE.md`, `docs/UX-CONTRACT.md`, `PLANS.md`.
- Modify: `config.py`, `README.md`, `AGENTS.md` for the alpha version and final test counts.

- [x] Replace the old “unstable tails excluded” rule for answer readiness with the request-only live-draft behavior and its non-persistence boundary.
- [x] Document the manual check (gray-line click, immediate request, committed-only archive) and mark physical acceptance pending.
- [x] Bump `0.1.0-alpha.341` to `0.1.0-alpha.342` and synchronize the visible version lines.
- [x] Run `python tools/req.py --check`, `git diff --check`, and report live GPU/call acceptance as pending because the current recording must remain untouched.
