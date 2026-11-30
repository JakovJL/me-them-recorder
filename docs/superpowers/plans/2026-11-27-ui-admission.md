# UI Admission Model Implementation Plan

> **For agentic workers:** Execute the tasks inline in this workspace, one
> writer at a time. No OpenCode/DeepSeek unless the owner says so. Every fact
> the work relies on is either listed as verified below or checked in the task
> that needs it (AGENTS.md "Check facts you are not sure of").

**Goal:** Every user action is allowed or refused by one admission table, each
refusal names the resource it protects and is visible on the disabled control;
the over-locks go away and stay away; the user can start a new recording while
the previous one is still being finalized, and that meeting is finished later
without loading the new recording.

**Architecture:** A pure `admit(action, state)` in `gui/webapi/admission.py`
decides every gated bridge call. All work-state flags change through one
`_set_work_state()` that publishes an `admission` event. The frontend reads
that event through `frontend/src/lib/admission.js` and has no lock predicates
of its own. Source-scan tests keep it that way. Later stages flip table cells,
add "interrupt and start", a deferred final-pass queue bound to each meeting,
and the Improve behavior the owner chose.

**Tech stack:** Python 3.12, Svelte 5, pytest, Node tests. No new dependency.

**Design:** [Required behavior](../specs/2026-11-27-ui-admission-design.md)
(owner decisions in its section 0).
**Covers:** APP-012, REC-006 (new, Task 0); APP-009/AC-APP-006, TRN-007,
OUT-002, NFR-003 (edited, Task 0); BUG-093, BUG-094, BUG-051.
**Baseline:** `0.1.0-alpha.399`; `main` at `28571be`. The spec, this plan and
the BUG-093/094 entries sit uncommitted on `codex/bug-092-qt-abort` (one docs
commit ahead of `main`); agree with the owner how to commit them before
cutting `codex/ui-admission` from `main`.

## Facts this plan relies on

Verified by reading the code on 2026-11-27:

| Fact | Where |
|---|---|
| 76 public bridge methods read work flags or the configuration lock (inventory in the appendix) | AST scan of `gui/web_api.py`, `gui/webapi/*.py` |
| Work flags are assigned in 33 places, `self.session` in 7 | `grep "self\._(transcribing|saving_recording|batch_running|analyzing|asking_question) = "` |
| Events travel `_put(kind, payload)` → queue → `bridge.js` `switch (ev.kind)`; initial state comes from `get_initial_state()` | `gui/web_api.py:580-584`, `frontend/src/lib/bridge.js:1870` |
| `rename_meeting` has no gate; `export_meeting` and `delete_meeting` use `_configuration_locked()` | `gui/webapi/history.py:302-381` |
| `_recording_save_pending(stem)` already protects a meeting whose audio is still being saved | `gui/webapi/recording_saves.py:46` |
| The running summary's meeting is `_analysis_job_stem` | `gui/webapi/analysis.py:795` |
| Applied glossary terms are copies; template store edits do not touch a session | `gui/webapi/glossary.py:276-306` |
| The final pass reads the global glossary at Stop | `gui/web_api.py:1885-1891` |
| Nemotron offline replay and live transcription share one Live Runtime client | `transcribe/offline.py:30,61`, `get_live_runtime_client()` |
| `cancel_transcription` restores the snapshot at once but does not wait for the inference to stop | `gui/webapi/analysis.py:1823-1853` |
| A save error with Retry is shown off the recorder by `RecoveryBanner` | `frontend/src/components/RecoveryBanner.svelte:11` |
| Improve clears summary/Q&A in RAM at pass start; after commit it deletes `.analysis.json`, `.summary.md`, `.export.md` but not `.qa.json` | `gui/web_api.py:3687-3693`, `output.py:467-482`, `output.py:850-851` |

Not verified (each has a task that settles it): when the "after Stop"
settings, hotkeys and batch-import settings are read (Task 6); how long an
interrupted pass keeps the runtime busy (Task 8); the BUG-051 cause (Task 7);
whether the record disc currently shows a reason when disabled (Task 4).

## Global constraints

- No `WebApi` method signature changes, no `settings.json` key or output
  format changes. Existing error keys stay; new user-facing strings go into
  all 15 locales.
- Integrity rules stay: atomic saves, draft recovery, the failed source-audio
  write keeps the RAM session, offers Retry and refuses a normal exit.
- Interview/Ghost and Meet auto-record keep their current admission behavior;
  they move onto `admit()` unchanged.
- Docs in the same commit as code (AGENTS.md table). `npm --prefix frontend
  run build` after frontend changes; `tools/req.py --check` green.
- The app runs from this workspace: before switching branches or rebuilding
  `frontend/dist`, make sure the owner's running app is closed or ask.
- Version: Tasks 1–6 and 10 are fixes/reworks (no bump). Tasks 8, 9 and 11
  each add something the user can do → one prerelease bump each (read the
  current value first). No push, merge, PR or release.

## Order

Task A can go first on its own. Then Tasks 0–5 (stage 1), 6 (stage 2), 7–8
(stage 3), 9 (stage 4), 10–11 (stage 5), 12 (stage 6). Stage 5 does not
depend on stages 3–4 and may be pulled forward if the owner prefers.

## Progress

- 2026-11-27: Task A done (`659c628`). Stage 1 (Tasks 1–5) done: backend
  table `c6cfcba`, frontend and docs in the next commit. Deviations: work
  flags are `WorkFlag` descriptors that publish on assignment instead of a
  `_set_work_state` writer (same guarantee, no edits at ~40 write sites);
  only APP-012 is registered now, REC-006 and the edits to APP-009,
  TRN-007, OUT-002 land with the stage that delivers them. Where the page
  was stricter than the bridge for a real conflict the bridge gained the
  gate (`save_outputs` during a batch); where it was stricter without one
  the page now follows the bridge (History open and rename during a batch,
  rename during recording or a summary). The view-only locks (sidebar and
  Messages navigation, meeting title editing) stay until stage 2.
- 2026-11-27: Stage 2 (Task 6) done. The "не проверено" cells were settled
  in code: after-Stop settings are read at Stop and when a pass result is
  written (editable while recording, locked during saving/pass/batch);
  passes activate the Groq/HF tokens at start (keys locked during a pass,
  batch or setup, free otherwise); the hotkeys stay locked only during
  capture and saving. Rename/delete wait only for `busy_stems`; export,
  navigation, the Settings button, AI/analysis settings and glossary
  templates are never locked; capture settings no longer wait for a summary.
  Meeting title editing keeps its view lock (saving/pass commit the title,
  BUG-001 family) — the only remaining page-side lock.
- 2026-11-27: Task 7 (BUG-051) investigated: not reproducible on α.399
  through the real Stop/save/pass/cancel bridge methods (Interview and Call,
  auto-save on and off, late worker included). No speculative fix; the
  paths stage 3 relies on are pinned by
  `tests/test_history_after_cancelled_transcription.py`. Closing the entry
  waits for the owner.
- 2026-11-27: BUG-051 closed by the owner. Task 8 (stage 3) done, version
  0.1.0-alpha.400: passes carry a kind; a Start refused only by a
  `post_stop` pass is `interruptible`; `interrupt_pass_and_start` cancels,
  keeps the meeting (empty draft if nothing was saved), waits 3 s, retires
  the Live Runtime for a Nemotron/native pass that holds on, refuses a busy
  Local pass with `error.passStillStopping`. Disc, Space and the global
  hotkey ask first (`show_window` for a hidden window); Ghost Start too; Meet
  auto-record never interrupts. Not measured: how long real Nemotron and
  WhisperX passes take to stop after a cancel (TC-REC-009).
- 2026-11-30: Task 9 (stage 4) done, version 0.1.0-alpha.401. The stage-3
  confirmation, `interrupt_pass_and_start` and `show_window` are gone
  (never released): a Start during a `post_stop` or deferred pass is
  allowed with `defers`, and `start_recording` queues the pass
  (`gui/webapi/deferred_passes.py`); Meet auto-record defers it too, since
  nothing is lost. The engine part of the pass worker is shared
  (`_run_pass_engine`). Deviations: a disk failure of a deferred commit
  warns and keeps the quick text (Improve recovers from the source audio)
  instead of a Retry; an auto-applied glossary on a deferred result has no
  Undo; actions that write the open meeting wait while it is queued
  (`error.meetingFinishing`), so no summary or question is made on text
  about to be replaced. Not measured: real stop times (TC-REC-009).
- 2026-11-30: Tasks 10–11 (stage 5) done, version 0.1.0-alpha.402. Only
  passes over the open meeting's final text keep results
  (`invalidate_saved_analysis`, same stem): Improve and Transcribe again;
  new summaries and questions are allowed during Improve only, because
  Transcribe again empties the visible text while it runs. The warning and
  the "Previous text" mark follow one backend flag
  (`results_on_old_text`), so results made before or during the pass carry
  it until the commit and lose it on cancel. Cancel and the late-result
  guard (`_replaced_content`) cover spec items 3 and 4.
- 2026-11-30: Task 12 (stage 6) done, no version bump (a fix). The
  watchdog only reports silence (300 s) with Cancel; it never cancels on its
  own because diarization and model loading send no progress. The worker now
  also catches `BaseException`. Still open from the spec: an inference
  timeout and evicting a poisoned engine (UNHANDLED_USE_CASES 1.4). All
  tasks of this plan are code-complete; manual Windows acceptance
  (TC-APP-009, TC-REC-009, TC-TRN-010) is pending.

## Task A — BUG-094: old questions come back after Improve

Files: `output.py`, `tests/test_output*.py` (pick the file that covers
`delete_saved_analysis`), `docs/plans_bugs.md` → `docs/plans_bugs_archive.md`.

1. Make the content-change cleanup remove `<stem>.qa.json` together with the
   derived files (extend `delete_saved_analysis` or add the deletion next to
   its call in `_delete_stale_analysis_after_write`). Cancel and failure
   paths never reach it — confirm by reading `_delete_stale_analysis_after_write`
   callers.
2. Tests: successful Improve → reopen the meeting → no questions; cancelled
   Improve → `.qa.json` intact; Quick save without content change → intact.
3. Close BUG-094 (move the entry verbatim to the archive with commit/version).

Commit: `fix: drop saved questions when an improved transcript replaces the text`.

## Task 0 — Requirements and roadmap

Files: `docs/requirements/PRODUCT_REQUIREMENTS.md`,
`docs/requirements/ACCEPTANCE_CRITERIA.md`, `docs/testing/MANUAL_SCENARIOS.md`,
`docs/testing/TRACEABILITY.md`, `PLANS.md`.

1. Register APP-012 and REC-006 with acceptance criteria and manual TCs from
   spec sections 7 and 9. Edit APP-009/AC-APP-006 (navigation never locked),
   TRN-007 (Improve behavior), OUT-002 (rename/delete/export during work),
   NFR-003 (points to the admission table).
2. Mark criteria that later tasks deliver as such in TRACEABILITY so the
   register does not claim behavior before it ships.
3. `PLANS.md`: the section «Единая модель допуска действий» and its line in
   «Сейчас» were added with this plan (2026-11-27); keep them in sync as
   stages land, and move the section to `docs/PLANS_ARCHIVE.md` when done.
4. `python tools/req.py --check`.

Commit: `docs: admission model spec, plan and requirements`.

## Task 1 — Pure admission table (stage 1)

Files: `gui/webapi/admission.py` (new), `tests/test_admission_table.py` (new).

1. `Action` (str enum). One value per gated bridge method or settings group
   from the appendix: `start_recording`, `pause_recording`, `load_meeting`,
   `rename_meeting`, `delete_meeting`, `export_meeting`, `clear_recordings`,
   `set_speaker_names`, `improve_transcript`, `transcribe_last`,
   `import_audio`, `save_outputs`, `analyze_transcript`, `ask_transcript`,
   `ask_live_question`, `save_analysis`, `capture_config`,
   `post_stop_config`, `ai_config`, `credentials`, `glossary_global`,
   `glossary_templates`, `hotkeys`, `ghost_settings`, `interview_profile`,
   `interview_check`, `recording_context`, `model_ops`, `install_update`,
   `meet_claim`, `meet_discard`.
2. `AdmissionState` (frozen dataclass) with the inputs of spec 3.2,
   including `transcription_kind`/`transcription_stem`, `summary_stem`,
   `question_stem`, `pending_save_stems`, `deferred_stems` (empty until
   Task 9).
3. `Admission(ok, reason, resource, unblock, cancel)` and
   `admit(action, state, *, stem=None) -> Admission`.
4. Encode the **current** behavior, cell by cell, read from each method in
   the appendix (including the exact error key it returns today). Where two
   gates disagree today (frontend stricter than backend), the table follows
   the backend; the frontend difference is fixed in Task 4 and listed in the
   commit body.
5. `tests/test_admission_table.py`: one parametrized literal table
   (action × state → ok, reason, resource) covering every cell; plus
   per-stem cases for `rename_meeting`/`delete_meeting`.

Commit: `refactor: pure admission table for bridge actions`.

## Task 2 — One writer for work state and the `admission` event

Files: `gui/web_api.py`, `gui/webapi/*.py` (the 33 + 7 assignments),
`tests/test_admission_state.py` (new), `tests/test_admission_source_scan.py`
(new).

1. `AdmissionMixin` with `_admission_state()` (snapshot under
   `_transcribe_state_lock`), `_set_work_state(**changes)` and
   `_publish_admission()`; mixed into `WebApi`.
2. Route every assignment of `_transcribing`, `_saving_recording`,
   `_batch_running`, `_analyzing`, `_asking_question`, `session` and the
   job-stem fields through `_set_work_state`. Reason about lock ordering
   before editing: `_set_work_state` must not take `_transcribe_state_lock`
   when the caller already holds it (re-entrant lock or a `_locked` variant).
3. Event `admission`: `{rev, actions, busy_stems}` (spec 5.3); `rev` is
   monotonic. Add the same payload to `get_initial_state()`.
4. Every worker that sets a flag clears it in `finally` through
   `_set_work_state` (also covers stage 6's sticky-flag case for in-process
   passes).
5. Source-scan test: no assignment to those attributes outside
   `_set_work_state`, no read outside the admission module and an explicit
   allowlist (progress display, `analysis_in_flight`, `prepare_close`).

Commit: `refactor: route work-state changes through one publisher`.

## Task 3 — Bridge gates call `_admit`

Files: every method in the appendix, `tests/test_admission_bridge.py` (new),
existing tests that assert refusals.

1. `_admit(action, stem=None) -> dict | None` returns today's refusal dict
   (`{"ok": False, "error": msg(reason)}`), and for settings groups keeps the
   `warn.settingsLocked` toast.
2. Replace each gate chain with one `_admit` call. `start_recording` keeps
   its non-admission refusals (preflight, models, live setup) after `_admit`.
3. Delete `_configuration_locked` and `_reject_locked_configuration`; grep
   call and test sites and fix them in one pass.
4. `tests/test_admission_bridge.py`: for each appendix method and each state
   from the table, the method refuses exactly when the table says so, with
   the same key as before.
5. Full `pytest`.

Commit: `refactor: bridge methods ask the admission table`.

## Task 4 — Frontend reads admission only

Files: `frontend/src/lib/admission.js` (new), `frontend/src/lib/bridge.js`,
`frontend/src/lib/store.js`, `frontend/src/lib/recorder.js`,
`frontend/src/lib/interview.js`, components: `Sidebar`, `HistoryView`,
`Recorder`, `RightSidebar`, `MeetingHeader`, `TranscriptView`, `GhostPanel`,
`SettingsDialog`, `SettingsModelsSection`, `SettingsAiSection`,
`GlossaryHubDialog`, `MessagesDialog`, `SourceRecordingsCard`,
`AiHelperRow`, `GlossaryRow`; final list = grep of `disabled=`/early
`return` guards built on `$recState`, `$transcriptionState`, `$batch.state`,
`$analysisState`, `$questionState`. Tests: `frontend/tests/admission.test.mjs`
(new), `frontend/tests/admission-source-scan.test.mjs` (new), existing lock
tests updated.

1. `admission` store fed by the event and initial state; `can(action, stem)`,
   `reasonFor(action, stem)`; before the first event everything except view
   navigation is refused with a "loading" reason.
2. Replace each component's lock predicate with `can(...)`. Handlers check
   `can` before any optimistic store change (BUG-006).
3. Disabled controls show `reason` (title + accessible name) and `unblock`;
   when `cancel` is set, the blocker's Cancel is reachable (ActivityCenter /
   BackgroundJobs). Check whether the record disc shows a reason today
   (`Recorder.svelte:530`) and make it do so.
4. A refusal the frontend did not predict is logged as admission drift.
5. Behavior equals stage-1 backend behavior. Frontend-only over-locks that the
   backend never had (rename in History, Messages jump target) now follow the
   backend; list them in the commit body.
6. Node tests: for event fixtures, compiled components disable exactly the
   refused controls and show the reason. Source scan forbids lock conditions
   on the raw state stores (allowlist for presentation).
7. `npm --prefix frontend run build`, all Node tests.

Commit: `refactor: frontend controls follow the admission event`.

## Task 5 — Docs for stage 1

Files: `FRONTEND.md` (bridge contract: `admission` event and store),
`docs/FRONTEND_STRUCTURE.md` (`lib/admission.js`), `BACKEND.md`,
`ARCHITECTURE.md` (admission model, `_set_work_state`), `docs/UX-CONTRACT.md`
(table 4 as the durable contract), `README.md` (test counts).

Fold into the Task 3/4 commits if they land together; otherwise its own
`docs:` commit right after. Full test set + build + `req.py --check`.

## Task 6 — Remove the over-locks (stage 2)

Files: `gui/webapi/admission.py`, `tests/test_admission_table.py`,
`frontend/tests/admission.test.mjs`, requirement/TC docs,
`docs/plans_bugs.md` → archive (BUG-093), `docs/UX-CONTRACT.md`.

1. Settle the "нв" cells first, by reading where each value is consumed:
   `post_stop_transcription`, `auto_save_transcript`, `delete_wav`,
   `glossary_auto_apply` (read only at Stop?), analysis provider/keys inside
   batch import, hotkey re-registration during a pass or batch. A value read
   during a running pass keeps ✗ with its resource.
2. Flip every **▲ (2)** cell of spec table 4: navigation in all states;
   rename/delete/export of meetings not in `busy_stems`; settings dialog,
   theme and UI language always; glossary templates; AI settings and analysis
   keys during save/pass/Improve/batch; capture config during summary/Q&A.
   The global glossary stays locked (owner decision).
3. Update table tests and frontend fixtures; manual TCs for spec scenarios
   1–3 and 5 on Windows with real capture.
4. Close BUG-093.

Commit: `fix: allow actions that do not conflict with running work`.

## Task 7 — BUG-051: cancelled transcription hides the meeting (prerequisite)

Files: per root cause; `docs/plans_bugs.md` → archive.

1. Reproduce: Interview recording → Stop → wait for save → cancel the
   transcription → History. Also Call with Nemotron `auto`. Collect the
   output files and `logs/app.log`.
2. Trace Stop → save → pass start → cancel → `_emit_meeting_history`;
   fix so a saved meeting stays listed with or without a transcript.
3. Regression tests for "pass cancelled" and "pass never started".

Commit: `fix: keep a stopped meeting in history after a cancelled transcription`.

## Task 8 — Interrupt and start (stage 3)

Files: `gui/web_api.py` (`_start_recording`), `gui/webapi/analysis.py`
(`cancel_transcription`), `gui/webapi/admission.py`,
`frontend/src/lib/recorder.js`, `Recorder.svelte`, tray/hotkey path,
locales, tests.

1. Admission: `start_recording` during `transcription_kind == post_stop`
   returns `ok=false, reason=admission.passRunning, cancel=…` plus a flag the
   frontend uses to offer the confirmation instead of a dead button.
2. New bridge method `interrupt_pass_and_start(max_speakers)` (new method, no
   signature change): cancels the pass, makes sure the quick draft is on disk,
   waits for the pass worker with a bounded timeout or retires the runtime
   client the way Ghost does (α.345), then runs `_start_recording`. Measure
   how long an interrupted Nemotron and WhisperX pass hold the runtime to set
   the timeout.
3. Frontend: the disc, hotkey and tray start show the confirmation from spec
   stage 3; a hotkey start brings the window forward for it.
4. Harness test: Stop (Call, Nemotron `auto`) → start during the pass →
   confirm → previous meeting in history with its draft, new recording runs,
   the old pass publishes nothing into the new workspace.
5. Docs (BACKEND, FRONTEND bridge contract), REC-006 traceability, bump.

Commit: `feat: start a new recording while the previous one is finalizing`
(body: `Bump 0.1.0-alpha.N → 0.1.0-alpha.N+1`).

## Task 9 — Deferred final pass (stage 4)

Files: new `gui/webapi/deferred_passes.py` (mixin), `gui/web_api.py`
(Stop chain, `_start_transcription` detached commit), `gui/webapi/history.py`
(label), `gui/webapi/admission.py` (`deferred_stems`), `ActivityCenter.svelte`,
`HistoryView.svelte`, locales, tests.

1. Interrupting a pass (Task 8) queues `{stem, wavs, mode, engine, model,
   language, glossary snapshot, max_speakers}` instead of dropping it; the
   meeting gets a history label "will improve after recording".
2. When no capture is running and the engine is idle (after the new
   recording's own pass), run the queue in order. Each pass works on its
   snapshot and commits to its own files through a detached path that does
   not touch the workspace unless that meeting is the one open (then the
   workspace updates as with Improve). Disk failure → Retry, like the
   source-audio save.
3. Start during a deferred pass re-queues it without a confirmation.
4. Cancel in ActivityCenter removes an item; the meeting keeps its draft and
   the normal Improve button.
5. Queue is in memory only; after restart nothing runs automatically.
6. Admission: Start in the Post column becomes ✓ without the confirmation;
   "open meeting" during a deferred pass ✓ (opens the draft).
7. Tests: two interrupts in a row → both meetings improved in order after the
   last Stop; restart drops the queue; failure path keeps the draft; the
   live engine is never shared with a queued pass while capturing.
8. Docs, traceability, bump.

Commit: `feat: finish interrupted transcriptions after the next recording`.

## Task 10 — Improve keeps old results until the text changes (stage 5, part 1)

Files: `gui/web_api.py` (`_begin_transcription`, commit path),
`gui/webapi/analysis.py` (`_autosave_stale_analysis`,
`_save_background_question_locked`), tests.

1. Move the summary/Q&A reset from pass start to successful commit; the
   cancel snapshot keeps working.
2. On commit: cancel analysis/question jobs started on the old text and
   discard their results by `_content_gen`; they must not autosave into the
   meeting.
3. Tests from spec section 8, stage 5.

Commit: `fix: keep the old summary and questions visible during Improve`.

## Task 11 — Summary and questions during Improve, with a warning (stage 5, part 2)

Files: `gui/webapi/admission.py`, `SummaryView.svelte`, `QuestionsView.svelte`,
locales, tests, docs.

1. Admission: `analyze_transcript`/`ask_transcript` allowed while
   `transcription_kind in (improve, retranscribe)`.
2. Warning line on both tabs while the pass runs; results produced then carry
   a "based on the previous text" mark until the commit clears them.
3. After a successful commit a short message: text improved, summary and
   answers reset.
4. Tests, TRN-007 traceability, bump.

Commit: `feat: run summary and questions while Improve works, with a warning`.

## Task 12 — Sticky transcription flag (stage 6)

Files: `gui/webapi/admission.py`, `ActivityCenter.svelte`, tests.

1. Task 2 already clears flags in `finally`. Add a watchdog: a pass that
   publishes no progress for longer than a threshold surfaces "not
   responding" in ActivityCenter with Cancel + restore draft.
2. Update `docs/UNHANDLED_USE_CASES.md` 1.4 / 2.12 status.

Commit: `fix: offer a way out of a transcription that stopped responding`.

## Done when

- Every gated bridge call goes through `admit()`; the source scans pass.
- The frontend has no lock predicate of its own; every disabled control
  shows why and what unlocks it.
- Spec scenarios 1–5 pass manually on Windows with real capture.
- Full `pytest`, Node tests, frontend build and `req.py --check` green.

## Appendix — gated bridge methods (2026-11-27)

From an AST scan; "gate" = what the method reads today.

| Method | File:line | Gate today | Action |
|---|---|---|---|
| `improve_transcript` | `gui/web_api.py:726` | session, transcribing, saving, batch, analyzing, asking | `improve_transcript` |
| `set_speaker_names` | `gui/web_api.py:1201` | configuration lock | `set_speaker_names` |
| `pause_recording` | `gui/web_api.py:1667` | saving | `pause_recording` |
| `start_recording` → `_start_recording` | `gui/web_api.py:1420` | saving, session, transcribing, batch | `start_recording` |
| `transcribe_last` | `gui/web_api.py:2909` | session (+ `_begin_transcription`) | `transcribe_last` |
| `pick_audio_files`, `transcribe_imported_file`, `transcribe_imported_batch` | `gui/web_api.py:2971, 3008, 3174` | session, transcribing, saving, batch | `import_audio` |
| `save_outputs` | `gui/web_api.py:4620` | session, transcribing | `save_outputs` |
| `set_openrouter_model`, `set_groq_analysis_model`, `set_cerebras_analysis_model`, `set_cerebras_reasoning_effort`, `set_analysis_provider`, `save_custom_profile`, `select_custom_profile`, `delete_custom_profile`, `delete_custom_profile_key`, `set_openrouter_data_collection` | `gui/webapi/analysis.py:74-684` | configuration lock (`ignore_analysis_jobs`, some `ignore_capture`) | `ai_config` |
| `set_analysis_reasoning`, `set_auto_save_analysis` | `gui/webapi/settings.py:584-591` | configuration lock | `ai_config` |
| `analyze_transcript` | `gui/webapi/analysis.py:948` | session, analyzing (+ `_begin_analysis`) | `analyze_transcript` |
| `save_analysis` | `gui/webapi/analysis.py:1317` | configuration lock | `save_analysis` |
| `ask_transcript` | `gui/webapi/analysis.py:1444` | session, asking (+ `_begin_question`) | `ask_transcript` |
| `ask_live_question` | `gui/webapi/analysis.py:1661` | session, asking | `ask_live_question` |
| `set_interview_ghost_setting` | `gui/webapi/ghost.py:150` | configuration lock | `ghost_settings` |
| `set_glossary` | `gui/webapi/glossary.py:58` | configuration lock | `glossary_global` |
| `save/rename/delete_glossary_template` | `gui/webapi/glossary.py:161-248` | configuration lock | `glossary_templates` |
| apply-to-transcript paths | `gui/webapi/glossary.py:~376-390, ~500` | session, transcribing, saving, batch, analyzing, asking | `apply_to_transcript` (add to `Action`) |
| `load_meeting` | `gui/webapi/history.py:63` | saving, session, transcribing (+ analyzing/asking checks inside) | `load_meeting` |
| `delete_meeting` | `gui/webapi/history.py:302` | save pending (stem), configuration lock | `delete_meeting` |
| `rename_meeting` | `gui/webapi/history.py:361` | none | `rename_meeting` |
| `export_meeting` | `gui/webapi/history.py:380` | configuration lock | `export_meeting` |
| `clear_recordings` | `gui/webapi/history.py:417` | configuration lock | `clear_recordings` |
| `set_interview_profile` | `gui/webapi/interview.py:262` | session, transcribing, saving, batch | `interview_profile` |
| `check_interview_preparation` | `gui/webapi/interview_check.py:40` | session, saving | `interview_check` |
| `claim_meet_session` | `gui/webapi/meet_auto.py:255` | session | `meet_claim` |
| `discard_recording` | `gui/webapi/meet_auto.py:356` | session, saving | `meet_discard` |
| `delete_live_model`, `download_local_setup`, `download_model`, `delete_model`, `clear_all_models` | `gui/webapi/models.py:272-1142` | configuration lock + `modelsBusy` | `model_ops` |
| `set_recording_context` | `gui/webapi/recording_context.py:43` | session, saving | `recording_context` |
| `set_mode`, `set_local_device`, `set_engine`, `set_model`, `set_language`, `set_live_transcription`, `set_live_transcription_method`, `set_live_streaming_model`, `set_live_chunk_seconds`, `set_devices`, `list_devices`, `set_recording_audio_format` | `gui/webapi/settings.py:137-958` | configuration lock | `capture_config` |
| `set_delete_wav`, `set_auto_save_transcript`, `set_glossary_auto_apply`, `set_post_stop_transcription` | `gui/webapi/settings.py:558-690` | configuration lock | `post_stop_config` |
| `set_global_hotkey_start`, `set_global_hotkey_stop` | `gui/webapi/settings.py:742-755` | configuration lock | `hotkeys` |
| `save_credentials`, `delete_credential` | `gui/webapi/settings.py:778, 880` | configuration lock | `credentials` |
| `install_update` | `gui/webapi/updates.py:222` | configuration lock | `install_update` |

Not admission gates (stay as they are): `cancel_*`, `analysis_in_flight`,
`prepare_close` (exit protection), `get_initial_state`,
`get_capture_envelope`, worker/progress closures.
