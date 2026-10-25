# Next-meeting metadata Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. The owner has authorized execution in this session; use the existing workspace and sequential writers.

**Goal:** Restore optional title/name preparation before Record without editing a previous meeting (BUG-053).

**Architecture:** Add an independently owned recording context and keep legacy workspace metadata scoped to its stem. Adopt the draft only after successful capture admission; freeze it at Stop and fence stale writes/events by owner, generation and revision. The Svelte form uses its own context, with a flush barrier shared by all Start paths.

**Tech Stack:** Python 3.12, pywebview, Svelte 5, Node/jsdom, pytest.

## Global Constraints

- Covers REC-001, REC-004, OUT-002, APP-004, APP-009, NFR-001, NFR-003, NFR-004, NFR-005.
- One workspace; no extra clones/worktrees. Preserve the baseline dirty work.
- No push, PR, merge, release or deployment. No provider calls or personal audio sent to reviewers.
- Add bridge methods instead of changing existing signatures. Preserve file formats/settings.
- Drafts stay in memory; no new disk-persistence feature. New UI text covers all 15 locales.
- One bounded read-only OpenCode/DeepSeek review of the finished diff.

### Task 1: Owned backend metadata

**Files:** create `gui/webapi/recording_context.py`, `tests/test_recording_context.py`; modify `gui/web_api.py` and `gui/webapi/recording_saves.py`.

**Interfaces:** additive `get_recording_context()`, `set_recording_context(request)`,
`set_workspace_context(stem, field, value)`, `stop_recording_with_context(request)`.
The Stop wrapper submits the latest active form in the same call as Stop,
without waiting for a separate frontend flush round trip. Recording request/snapshot:

```python
{
    "owner": "opaque-token", "generation": 0, "revision": 0,
    "phase": "draft", "meeting_title": "", "them_name": "",
}
```

- [ ] Add regression tests for independent draft writes with a loaded meeting,
  stale owner/revision rejection, active-owner updates, stopped-owner rejection,
  failed Start preservation, correct start adoption and frozen Stop metadata.
  A core assertion is:
  ```python
  draft = api.get_recording_context()
  reply = api.set_recording_context({**draft, "revision": 1, "meeting_title": "Next"})
  assert reply["ok"]
  assert api._loaded_stem == "previous"
  assert api._meeting_title == ""
  assert api.get_recording_context()["meeting_title"] == "Next"
  ```
- [ ] Run the new tests to establish the failing contract.
- [ ] Implement a focused mixin/dataclass. Use its own lock for snapshot state;
  lock ordering is transcription-state lock before recording-context lock when
  copying metadata into active legacy pipeline buffers. Do not recursively
  acquire the existing non-reentrant transcription-state lock.
- [ ] Hook successful capture admission, successful normal/Interview/ephemeral
  Stop and single-import admission/refusal. Copy legacy pipeline metadata only
  for its owning active operation; next-draft edits never alter those buffers.
- [ ] Scope workspace setter routing under the state lock, including the
  loaded-name helper's internal lock. A stale stem must return a stale response
  rather than write into a new capture.
- [ ] Add `recording_context` to initial state and emit only owned transitions.
  Run new tests plus existing recording/history/import/title tests in `.venv`.

### Task 2: Recorder form and flush barrier

**Files:** `frontend/src/lib/store.js`, new `frontend/src/lib/recording-context.js`,
`frontend/src/lib/bridge.js`, `frontend/src/lib/recorder.js`,
`frontend/src/lib/meeting-context.js`, `frontend/src/App.svelte`,
`frontend/src/components/Recorder.svelte`, locale dictionaries and focused tests.

**Interfaces:** `applyRecordingContext(snapshot)`, `startRecordingContextSync()`
and `flushRecordingContext()` in the new frontend module. Context UI state is
separate from `meetingTitle`/`themName` used by the workspace. Workspace writes
call `set_workspace_context(stem, field, value)` and retain existing echo guards.

- [ ] Test a real mounted Recorder/Sidebar with a loaded previous meeting:
  ```js
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call', meeting_title: 'Old', them_name: 'Old person' } });
  await tick();
  assert.equal(document.querySelectorAll('.meeting-fields input').length, 2);
  ```
- [ ] Add tests for local edits surviving late snapshots/old workspace events,
  failed flush/Start, immediate global-hotkey Start, scoped workspace edits,
  normal Stop's new owner and history navigation. Mocks use synthetic values.
- [ ] Implement context validation/merging by generation, owner and revision;
  serialize writes and flush the latest input before calling `start_recording`
  or admitting a single-file import. Disable form edits across Start admission.
- [ ] Keep fields next to Record, with Next/Current meeting context labels and
  all 15 translations; preserve optional fields and existing name suggestions.
- [ ] Run focused frontend tests serially and `npm --prefix frontend run build`.

### Task 3: Integration, docs and native validation

**Files:** `FRONTEND.md`, `docs/FRONTEND_STRUCTURE.md`, `BACKEND.md`,
`ARCHITECTURE.md`, `README.md`, `config.py`, `release-notes.md`, bug/plan archives.

- [ ] Confirm all call sites and event consumers use the new ownership rules;
  inspect import/cancel/retry, background saving and summary-title adoption.
- [ ] Run one bounded read-only DeepSeek review; validate each finding directly.
- [ ] Run relevant Python/frontend tests, production frontend build,
  `tools/req.py --check` and `git diff --check`. Derive changed test counts from
  actual collection/results, not estimates.
- [ ] Validate built UI in a native app window using a separate synthetic data
  profile, with the same source entry as the desktop shortcut. Verify fields
  after opening a prior meeting and history navigation, plus Start failure and
  the actual hotkey path when available. Report hardware/provider limits.
- [ ] Bump alpha.362 to alpha.363 and update current contracts together. Keep
  release notes based on published alpha.349. Close/archive BUG-053 with the
  verified local version; archive this completed plan/spec pair by repo policy.
- [ ] Save only task changes in a local commit if checks are complete; keep
  unrelated baseline changes unstaged. Report results and required restart.
