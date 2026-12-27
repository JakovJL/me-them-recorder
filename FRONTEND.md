# FRONTEND.md — Web UI layer

Scope: `frontend/` (Vite + Svelte 5) and `gui/` (pywebview host + bridge).
`app.py` is a thin entry that calls `gui.host.run()`.

> ⚠️ **UI strings are localized in 15 languages.** All user-facing labels,
> status messages, and dialogs are stored as i18n message keys in
> `frontend/src/lib/i18n/locales/*.js` (one file per language) and rendered
> through the reactive stores in `frontend/src/lib/i18n.svelte.js`
> (`$t` / `$nt` / `$msg`). When adding UI text, add the key in **all** files
> under `locales/`; never hardcode a translated string in a component. The
> backend emits only locale-agnostic `{key, params}` message payloads and
> never translates. Code identifiers and comments are English.

## Architecture

```
Python (gui/)                         Web (frontend/)
─────────────                         ────────────────
WebApi (js_api)  ── poll() events ──▶  bridge.js → Svelte stores
   │                                      │
   └── method calls ◀── api.<method>() ──┘  TopBar / Sidebar / Recorder / ...
```

- **`gui/web_api.py`** — the `pywebview` js_api composition root: it keeps
  `__init__`, the event pump, and cross-domain plumbing, and inherits the
  domain mixins from `gui/webapi/` (`HistoryMixin`, `UpdatesMixin`,
  `ModelsMixin`, `GlossaryMixin`, `SettingsMixin`, `AnalysisMixin`,
  `InterviewMixin`; shared
  helpers in `gui/webapi/_common.py`). The public js_api contract is
  unchanged by the split — every method stays reachable on the same
  `WebApi` object, so frontend, tray, and tests are unaffected. Every
  successful preference setter writes `settings.json` immediately; a write
  failure is logged and shown as a warning without reverting the in-session
  update; the tray's Exit is the final persistence checkpoint.
  State/events are pushed onto `self._events` (a `queue.Queue`). No tkinter.
- **`gui/host.py`** — builds the frameless `pywebview` window (custom title
  bar), loads `frontend/dist/` (or the Vite dev server when
  `ME_THEM_DEV=1`), registers `WebApi`, wires native close events through
  the tray controller, and attaches the work-area full-screen expander
  (`gui/window_placement.py`) once the window is shown. It points
  `webview.start(storage_path=…)` at `<data root>/webview`, so the WebView2
  profile never lands next to the installed executable (APP-010). Frozen
  builds resolve the compiled frontend
  and icon from the immutable PyInstaller resource root, independently of
  the writable data root; on Windows it assigns the stable
  `MeThemRecorder.Desktop` AppUserModelID and replaces pywebview's Python
  icon with `src/assets/logo.ico`.
- **`gui/tray.py`** — the Windows tray. × and Alt+F4 hide the window
  (removing its taskbar button) without stopping recording or workers; the
  first such hide shows one Windows notification saying the app keeps
  running in the tray (`tray_hide_hint_seen`, frontend-localized text), and
  every hide closes the recorder's sound check. Open restores it; Exit
  performs `prepare_close`, stops the tray loop, and destroys the window. Global start/stop hotkeys are registered by the
  host; the tooltip reflects the idle/recording/saving state. If tray setup
  fails, close falls back to the normal safe shutdown.

### Layout

```
TopBar                                    (title + version + session-log button + activity pill + window controls: drag/min/fullscreen/hide-to-tray)
┌──────────┬──────────────────────────────────┬───────────┐
│ Sidebar  │  RecoveryBanner (failures only)  │ Interview │
│          │  content                         │ rail      │
│          │   ├─ Recorder (view)             │ (Recorder,│
│          │   ├─ HistoryView                 │  scenario │
│          │   └─ MeetingWorkspace            │  only)    │
│          │      ├─ MeetingHeader            │           │
│          │      ├─ Transcript │ rail: Sum…  │           │
│          │      └─ AudioPlayer (meeting map)│           │
└──────────┴──────────────────────────────────┴───────────┘
SettingsDialog / UpdateDialog / MessagesDialog / LogsDialog / LocalSetupDialog (modal overlays)
Toasts (global feedback layer above dialogs)
```

`App.svelte` mounts the shell; the `view` store toggles `content` between
`Recorder`, `HistoryView`, and `MeetingWorkspace`; the separate `meetingTab`
store switches transcript / summary / Q&A / participation without mixing
their content. A wide workspace is a canvas: the transcript stays on screen
on the left and `meetingTab` drives the side rail (`workspaceSplit` is
true), so jumps from the summary, answers or the map scroll the transcript
instead of switching away; a narrow one keeps a single tab strip. There is no permanent right column: the meeting title and
"them" name live next to the transport in an independent next-recording
draft, even when a previous meeting is open; the workspace header edits
only its own meeting. Result actions live in the header and its
overflow menu, the source player with the meeting map in a bar under the canvas, background work in
the titlebar activity pill, and failures that need a click in the
`RecoveryBanner` above the content. The only right column is the Recorder's
Interview rail, shown while an interview session is visible. The shell
also owns the global keydown handler, where Space is a **Recorder-only**
shortcut: it starts/stops capture only while `view === 'recorder'` (and never
on auto-repeat, during an IME composition, while a modal owns the keyboard,
or with a text field / contenteditable / interactive control focused), so in
History and the transcript workspace Space stays native reader scrolling and
an open meeting is never replaced. F11 (toggle full screen) and Escape
(leave full screen while no dialog owns the key) stay global in every view.
SettingsDialog's nav sections: models (shown as Speech recognition), ai
(shown as AI helper), recording, interview, appearance, keys, MCP (per-client
registration cards + manual JSON copy), general. `desiredSettingsSection`
also takes three anchors: `live` (Speech recognition scrolled to the live-text
block), `live-models` (scrolled to the live-text model table) and `glossary`
(scrolled to the glossary block; the empty template picker's button uses it).

Sidebar's current-meeting action returns to the existing workspace from
Recording or History without `load_meeting`: unsaved transcript, summary,
Q&A and the selected workspace tab stay in memory. It appears only when a
current stem and transcript exist, and follows the navigation lock.

A running batch (multi-file import, `batch.state === 'running'`) is the one
background job that owns the capture chain: the backend refuses every
configuration write while it runs, so the sidebar locks its configuration
controls with it (mode, devices, Settings, live controls, cleanup) and
History locks opening / delete / rename — including a themed confirm dialog
that was already open when the batch started. Navigation, copy, search, the
calendar and plain browsing stay usable, and `analysis`/`question` keep
their existing engine/model/language selection exemption. The titlebar shows
a persistent batch progress action on every view (History included) that
counts the queue position from the real `batch` payload — never an invented
percent — and whose click returns to `view = recorder`, where the queue card
and its Cancel live; it never mutates the queue or calls the backend.

Citation navigation accepts seconds, `MM:SS` and `HH:MM:SS` (optional
brackets). Live Q&A parses the complete clock; workspace citations fall
back to the nearest real segment when the clock spelling or second differs,
highlighting that segment's actual timestamp. Invalid clocks do not seek.

### Bridge contract

Two directions, both thread-safe. **No `evaluate_js` from background
threads** — all state flows through the `poll()` queue.

**JS → Python (user actions):** Svelte calls `await api.<method>(...)`.
The complete method list (grouped; every name is a real `WebApi` method):

- **Session:** `get_initial_state`, `poll`, `start_recording(max_speakers?)`,
  `pause_recording`, `stop_recording`, `transcribe_last`,
  `cancel_transcription`, `cancel_deferred_pass(stem)`, `save_outputs`,
  `copy_transcript`.
- **Import / batch:**
  `transcribe_imported_file(path, with_diarization, max_speakers?)`,
  `pick_audio_files` (the one native picker — single picked file or batch),
  `transcribe_imported_batch(paths, with_diarization, max_speakers?)`,
  `cancel_batch`.
- **Engine / device selection:** `set_mode`, `set_engine(engine, model?)` —
  the one atomic pick behind the sidebar's Type + Model flow: a local
  engine updates `local_engine`; `nemotron` forces live on + streaming;
  `native` forces live off + chunked; `local`/`groq` coerce streaming to
  chunked; returns `{ok, engine, model, local_engine, live_transcription,
  live_transcription_method, mode}` (the frontend merges these, so one pick can
  never leave a stale live mode; `mode` turns `call` and `interview_enabled`
  turns false when a non-streaming pick leaves Interview, announced by
  `warn.interviewModeLeft`, and the `settings` event carries both), or in installed builds
  `{ok: false, needs_local_setup: true, local_setup}` without changing the
  selection. `set_mode` mirrors `interview_enabled` to the chosen mode — the
  scenario is on only in Interview and leaving it clears the flag in the same
  settings event. `set_mode('interview')` on a non-streaming engine first switches to
  Nemotron and adds the same engine fields to `{ok, mode}` (announced by
  `warn.interviewEngineSwitched`), or returns the Nemotron/Interview setup plan
  with `warn.interviewEngineSetup`. The `set_engine` consent response is skipped only when an explicit `model`
  was passed and every missing component is that model's own
  (`whisper-{size}` on Local, the quant id on Nemotron/native; Groq never
  bypasses) — the sidebar confirm already named it and the follow-up
  `download_model` / `download_live_model` fetches exactly it. A call with
  no `model` (the sidebar's Type toggle, which has no confirm behind it)
  therefore keeps the dialog when the remembered model is missing instead of
  silently activating an engine with nothing to run. Picking Groq also fires
  a background cloud probe: next to the `warn.cloudEngine` toast a failed
  probe pushes a second localized `warn` (`error.cloudRegionBlocked` /
  `error.cloudKeyRejected` / `error.cloudUnreachable`), so a region-blocked
  Groq is known at pick time, before any recording — `set_model`,
  `set_language`
  (the **transcription** language;
  `set_ui_language` is the interface locale), `set_local_device`
  (switching to CPU while Room is active returns `mode: "call"` + warning),
  `list_devices`, `set_devices`.
- **Live transcription:** `set_live_transcription` (a no-op while the
  engine is `nemotron` or `native`),
  `set_live_transcription_method` (`"streaming"` off Nemotron returns
  `{ok: false, error: {key: "error.streamingNotSupported"}}`),
  `set_live_streaming_model`, `set_post_stop_transcription` (the store
  seeds the `"auto"` sentinel; `lib/transcription.js:effectivePostStopChoice`
  mirrors the backend's `config.resolve_post_stop_action` — streaming →
  keep quick, chunked → ask, `nemotron`/`native` → their offline pass),
  `set_live_chunk_seconds`.
- **Models / runtime management:** `download_model`,
  `cancel_model_download`, `delete_model`, `clear_all_models`,
  `download_live_runtime`,
  `download_live_model`, `cancel_live_download`, `delete_live_model`,
  `get_local_setup_plan(engine, mode, whisper_model?)` (prices an explicit
  Whisper size in the disclosure without persisting it),
  `download_local_setup`, `cancel_local_setup`,
  `get_record_readiness()` (→ `{ready, engine, mode, reason, error,
  blank_slate, target}`: Start's own preflight in cheap mode; `reason` is
  `interview` / `blocked` / `key` / `setup` / `model` / `live`; `target`
  is the one install the readiness row offers — `{engine, mode, model,
  components, download_bytes, disk_bytes, install: 'setup' | 'model' |
  'none', needs_hf_token}`, the recommended first path on a blank slate or
  for Groq without a key, otherwise the user's own selection).
- **Glossary:** `set_glossary`, `set_meeting_glossary`,
  `save_glossary_template(name, terms, overwrite=True)` (`overwrite=False`
  returns `existing_name` on a normalized-name collision without writing;
  create/draft flows then ask the themed confirmation before retrying with
  `True`),
  `rename_glossary_template`, `delete_glossary_template`,
  `apply_glossary_template`, `apply_template_to_transcript` (preview
  first; the confirmed manual rewrite persists the rewritten transcript,
  the full transcription metadata — quality/engine/method/model/language/
  remote flag/glossary — and the saved Q&A before the workspace and
  `done` update, explicitly even when `auto_save_transcript` is off, so
  the workspace is clean afterwards; source audio is never deleted, and
  the summary/Q&A state survives because spelling is not a new
  conversation; a failed write returns a localized error and keeps the
  previous workspace), `undo_template_apply` (restores pre-apply text,
  persisting an already saved transcript before success and retaining the
  current summary/Q&A; failure keeps the applied workspace and Undo buffer
  for retry; an unsaved auto-apply result stays in RAM),
  `get_glossary_draft_state()` (→ `{ok, ready, provider}` gating the hub's
  AI Generate button), `generate_glossary_draft(description, target,
  existing?)` (→ `{ok, entries}` or `{ok: false, error}`; sends only the
  description, never persists), `get_glossary_draft_prompt` (the
  paste-ready prompt for the external-AI flow), `import_glossary_draft`
  (offline parse of the external AI's JSON answer), `set_glossary_auto_apply`.

  The shared editor merges colliding term renames with both variant lists
  and the old canonical spelling; a merge/paste beyond eight variants is
  refused without clearing typed data. Limits of 250 terms/eight variants
  have visible localized hints. Expanded rows follow their renamed term.
  The hub snapshots the generate-more target and terms before the request,
  locks competing controls while generating/saving, and reports success only
  after the captured template saves. Bridge rejections release pending state
  and surface an error; overwrite cancellation preserves the draft.
- **Recording form:** `get_recording_context()` returns the independent
  `{owner, generation, revision, phase, meeting_title, them_name}` snapshot;
  `set_recording_context(request)` accepts a whole revision for that exact
  owner (draft or active recording), with stale replies carrying
  `{ok: false, stale: true, recording_context}`. Title/name limits are
  120/60 characters. `stop_recording_with_context(request)` commits the
  last active form and performs Stop in the same bridge call; source-save
  Retry still uses `stop_recording`. `set_workspace_context(stem, field,
  value)` edits only that workspace (`meeting_title` or `them_name`) and
  rejects a replaced/active workspace rather than writing into a new draft.
  Existing public method signatures remain unchanged.
- **Meet auto-record (MEET-001…006):** `get_meet_auto_state()` →
  `{ok, settings: {enabled, new_meeting, stop, engine}, rules: [{code,
  record, title, them_name, mode, interview_profile, summary, last_seen}],
  state, available}` (`available` is `null` while off — nothing is read then);
  `set_meet_auto_settings(patch)` (keys `enabled`/`new_meeting`/`stop`/
  `engine`; switching on starts the watcher, off stops it and clears the
  pause); `set_meet_rule(code, patch)` / `delete_meet_rule(code)` (both
  answer with the full state); `answer_meet_prompt(choice)` (`always` /
  `now` / `never`; `never` also discards → `{ok, discarded}`);
  `claim_meet_session(token)` (binds the just-admitted capture to the
  `meet-start` token, one-time); `discard_recording()` (claimed session in its
  first 35 s: no file of it remains, including its Rust spool; cleanup errors
  refuse success and retain the stopped owner for Retry; otherwise
  `error.meetDiscardUnavailable` / `error.meetDiscardExpired`);
  `set_meet_paused(bool)` (session pause, not
  persisted); `configure_tray_meet(label)` (localized tray pause switch,
  shown only while the feature is on); `notify_meet_recording(title,
  message)` (Windows notification from the tray icon for a claimed auto start,
  frontend-localized text cut to 63/255 characters, refused while
  `meet_notify` is off). `set_meet_auto_settings` also takes `notify`
  (bool). The backend dispatches window events `meet-start` (`{token, title,
  them_name, ask, can_remember, notify}`) and `meet-stop` through the hotkey
  queue; `lib/meet-auto.js` fills empty Recorder fields, runs the ordinary
  `start('meet')` (which resolves true only after admission), claims, and —
  when `notify` is on and the window is not focused — plays the `meet_start`
  signal and calls `notify_meet_recording`; or `stop('meet')`.
- **Meeting meta:** `set_me_name` (the global "me" name, ≤60 chars — a
  longer stripped value returns `error.speakerNameTooLong` and nothing is
  saved or emitted), `set_them_name` / `set_meeting_title`
  (meeting context, accepted even while recording; return
  `{ok, …}` or a localized validation error; on a loaded one-sided Call —
  no "them" segment and no `speaker_id` anywhere — `set_them_name` refuses
  with the existing `error.noSegmentsRemap` instead of acknowledging a
  name no segment could carry, while Room/Online meetings with stable ids
  stay a silent `{ok: true, them_name: ""}` no-op), `set_speaker_names` (a
  `{speaker_id: custom_name}` mapping for finalized Room/import/Online-room
  voices; an accepted name edit of either kind is synchronized into the
  glossary Undo snapshot, so Undo restores the pre-apply words while
  keeping the new name).
- **Analysis / Q&A:** `analyze_transcript`, `cancel_analysis`,
  `save_analysis`, `set_analysis_focus_default`,
  `set_analysis_reasoning`, `ask_transcript` (→ `{ok, recent_questions}` on
  admission — the freshly updated ring the caller folds into the settings
  store), `cancel_question`, `ask_live_question`, `cancel_live_question`.
  Summary results also carry `title`; the backend adopts it for a meeting
  without a user-set title and emits `meeting_context`, so the existing title
  stores update without a new bridge method.
  `generate_meeting_title` names the open meeting without a summary (→ `{ok,
  applied, meeting_title}`, answered when the provider replies); the new title
  arrives through `meeting_context`, and the page asks before calling it on a
  meeting that already has a title.
- **Interview (INT-001..013):** `set_interview_profile(profile, enabled, formats?, check_questions?)`
  (explicit preparation save into the active preparation profile; `formats`,
  when given, replaces the answer-format library in the same write and the
  reply returns it; `check_questions` (`""` = the sample questions) replaces
  the Check questions and the reply returns it; over-limit text / unknown
  language rejected, never clipped; `enabled` mirrors the Interview mode and a change is refused
  while capture/save/transcription/batch owns the workspace),
  `check_interview_preparation(profile, formats?, question, routes?)` (trial
  answers for the preparation dialog: one sample question through the real
  Quick and Full requests with the given draft, including its `format_texts`
  as edited on screen; `routes` is `{quick?, full?}` with the provider fields
  of `set_interview_tier` (`provider`, `model`, `fallback_provider`,
  `fallback_model`, `reasoning`) as they are on screen, a missing tier or
  `null` uses the saved one, an invalid value is refused; blocks until both
  are ready and stores nothing; replies
  `{ok, question, quick, full, kb_files}` with `{answer, details,
  resolved_question, seconds, provider, model, fallback_used}` or `{error}`
  per tier, `full.continues` when it only adds to Quick, `full: null` when
  Quick failed, or `{ok: true, cancelled: true}`; refused while a recording
  exists or another check runs) and `cancel_interview_check()`,
  `select_interview_profile(id)`, `create_interview_profile(name, copy)`,
  `rename_interview_profile(id, name)`, `delete_interview_profile(id)`
  (preparation profiles; each replies `{ok, interview_profiles: [{id, name}],
  interview_active_profile, interview_profile, interview_knowledge_dir,
  interview_check_questions}` or `{ok: false, error}` and emits the same keys
  as a `settings` event; create switches to the new profile, a blank one or a
  copy of the saved active one; the last profile cannot be deleted),
  `set_interview_style_templates(templates)` → `{ok, templates}` (kept for
  saved data; the preparation dialog no longer has an answer-style section
  and does not call it),
  Bootstrap includes `interview_answer_presets` (built-in formats) and
  `interview_answer_formats` (the user's own). A format holds `shared`, `quick`,
  `quick_core`, `full` and `full_continue`. Profile saves carry `answer_format`
  and `full_mode` (`auto_continue` / `manual_continue` / `standalone`), plus
  `experience_gap` (`approach` / `own`: what an answer does when the
  preparation is silent about the experience asked). Snapshots
  retain both and Ghost derives behavior from the frozen session profile, not
  later preparation changes.
  `get_interview_session()`,
  `ask_interview_answer(question="", tier="", context=None)` (one-click
  conversation mode: the request carries a `<focus>` block — the related
  committed interviewer speech and the gray tail kept apart — after the full
  conversation (earlier suggestions are not sent), and the model returns the
  `resolved_question` it answered; non-blank explicit clarification takes
  priority. The optional `context` (`action_id`, `source`, `ui_ts` /
  `handler_ts`, `visible_tail`, `visible_block`) feeds only the Interview trace;
  the frozen input is always the backend admission snapshot. The gray tail is marked as possibly
  incomplete and stays out of the committed archive until ASR commits it.
  No separate extraction call is used; the 4 000-char bound applies only
  to manual clarification, so a long automatic turn never blocks; one press freezes
  question/profile/full-conversation snapshot; a second press while
  running admits nothing),
  `retry_interview_answer(tier="", context=None)` (re-runs the frozen failed
  snapshot; a Full keeps its decided basis),
  `cancel_interview_answer(tier="", context=None)` (frees the slot, history
  survives; a waiting Full never starts),
  `note_interview_ui_event(event)` (trace-only: `view`, `open_full`, `copy`
  with the card owner, `draft_applied`; never starts generation),
  `save_interview_session()` (retries a failed sidecar write and any
  trace lines kept in RAM; RAM survives). Every reply is `{ok, error?, session?}` with the full
  snapshot (`enabled, session_id, active, profile, state
  idle/running/ready/error, question, submitted_question, job_id,
  draft{answer,details}, history, error, save_error, tiers,
  knowledge{enabled,status,summary,problems}`); even a synchronous
  refusal carries the snapshot so it has a visible place. Errors are the
  same locale-agnostic `{key, params}` payloads (`error.interview*` /
  `warn.interviewSidecarIgnored`, new keys translated in all 15 locales).
  The raw `knowledge` field is the frozen Start check, initially `checking`
  when a folder is configured; background completion publishes another
  snapshot. Before Start it is `unchecked` or `disabled`; restored meetings
  do not check the current settings folder. Individual selection failures
  go to the trace. A press shares selected file contents across Quick, Full
  and Retry; history entries add relative `kb_files` metadata.
  The preparation card and the session exist only in the Interview mode (the
  same microphone/loopback path as Call). Selecting that mode switches the
  engine to Nemotron with a notice (downloads only after setup consent); a
  non-streaming pick turns the mode back to Call and clears the stored flag,
  so Call/Room/Online never show the card or open a session. The card has no
  scenario checkbox: the mode is the switch, and its only readiness notice is
  live transcription. Start is never blocked on another engine. The thin wrappers live
  in `lib/interview.js` with one shared in-flight job promise, so a
  double press of Get answer / Retry creates exactly one backend job
  (Cancel always passes through).
- **Interview knowledge preparation (INT-015):**
  `choose_interview_knowledge_dir()`, `set_interview_knowledge_dir(path)` and
  `check_interview_knowledge()` return `{ok, dir, report}` or `{ok: false,
  error}`. The native picker cancellation returns `{ok: true, cancelled:
  true, dir, report: null}` and performs no save/check. Setting a string saves
  it verbatim, including empty clearing and missing folders; a save failure
  restores the previous value, while success emits `settings` with
  `interview_knowledge_dir`. Checking reads that saved folder without saving
  or replacing the live session's frozen report/cache. The folder setting
  also arrives in `get_initial_state`; edits during a recording apply to its
  next session. `bridge.js` exports `chooseInterviewKnowledgeDir`,
  `setInterviewKnowledgeDir` and `checkInterviewKnowledge` as thin wrappers;
  settings events remain authoritative, including on failures/cancellation.
- **Ghost / tier extensions (INT-008..013):** empty `tier` preserves the legacy
  single-answer contract above; explicit `quick`/`full` selects independent
  slots, and other nonempty values are rejected. `set_interview_tier(tier,
  provider, model, fallback_provider="", fallback_model="", reasoning=None)`
  atomically saves a primary/reserve pair and, when given, the tier's
  hidden-reasoning level (`off`/`low`/`medium`/`high`) for future requests;
  `GhostSettings` sends it from each tier card's Reasoning dropdown. `get_interview_ghost_state()`,
  `set_interview_ghost_mode(enabled)`, `set_interview_ghost_setting(name,value)`,
  `set_ghost_opacity(value)`, `set_ghost_click_through(enabled)`,
  `toggle_ghost_window()`, `begin_ghost_drag(keyboard=False)`,
  `fit_ghost_height(height, scale=1.0)` and
  `resize_ghost_width(width, scale=1.0)` control native
  presentation. Replies project effective state/settings; `ghost_state` and
  `ghost_action` events update the compact surface. See the Ghost surface below
  for request identities and sound suppression.
- **Independent recording saves:** Interview/Ghost Stop returns
  `{ok:true,saving_in_background:true,paths:{}}` after releasing the streaming
  engine, or `{ok:true,ephemeral:true,paths:{}}` when saving was disabled.
  Initial `recording_saves` and events of the same name contain
  `[{stem,title,state:"saving"|"error",error}]`; `retry_recording_save(stem)`
  retries only that frozen recording. `recordingSaves` survives new Start and
  workspace resets. `RecordingSaveStatus` provides shared pending/error/Retry
  feedback in Ghost and normal presentation; audio saving never disables Start.
  Actual stopping and an independently running final transcription do disable it.
  A late old save refreshes history/storage without navigating or replacing the
  new recording. Prepare instances refresh clean drafts from the persisted
  `settings.interview_profile` on reopen/hydration; dirty/rejected drafts retain
  their user input (BUG-033). The preparation dialog is the
  Settings shell at the size that fills most of the app window
  (`Dialog size="xxl" headless`): a channel-strip nav with eight
  sections (Resume, Vacancy, Knowledge base, Quick and Full, Personal rules,
  Language, Providers, Check; `lib/interview-prep.js`), each setting with a
  status lamp and short meta, and one section editor on the right; all panes
  stay mounted (`hidden`), so the draft and field ids survive switching, and
  a validation error opens the owning section. Every section, the child
  editors included, opens with the same header: a title, one line on what
  the section is for and a rule (`.prep-head` / `.prep-heading` /
  `.prep-hint`, styled once in `InterviewSetup`); field labels are the
  silk-screen `.eyebrow` used in Settings (the experience choice keeps a plain
  heading because it is a sentence), and character counters are mono with
  grouped thousands (`.prep-counter`). Inside preparation the provider tiers
  are named Quick and Full. An empty resume or vacancy
  shows a warning lamp; the knowledge base lamp is lit only when a folder is
  set. Check is an action, not a setting: a rule separates it from the
  settings and it carries an icon instead of a lamp. Personal rules holds
  the free-text rules and, below the field, a two-way `seg-control` for
  experience the preparation does not cover (`experience_gap`: say how I do
  it / answer as my own experience) with a plain hint for the chosen side.
  The
  Language section adds the English level (`normal`/`b2`/`b1`).
  Above the sections, the profile switcher (`InterviewProfileSwitcher.svelte`,
  `lib/interview-profiles.js`) is one button naming the preparation on screen
  («Main preparation» until the first profile is renamed); its menu lists the
  profiles (a check marks the one on screen) and, below a rule, New (blank),
  Copy, Rename and Delete (disabled for the last profile). Arrow keys,
  Home/End and Escape work as in a menu; focus starts on the current profile
  and returns to the button. Switching or creating
  with unsaved edits, including a typed knowledge folder, asks Save / Don't
  save / Cancel first (`confirmDialog` with `extraLabel`); Save writes the
  edits into the profile being left. After a switch the draft, the
  knowledge folder (checked again) and the Check questions show the new
  profile, and earlier check answers are dropped. Rename keeps the draft.
  Check (`InterviewCheck.svelte`, `lib/interview-check.js`) offers sample
  questions, one per line and editable, up to six; they are part of the
  draft and saved with the profile (unchanged samples are stored as `""`). Check sends them one at a
  time through `check_interview_preparation` with the draft as it is on
  screen, saved or not, and shows each question's Quick and Full with their
  word count, time and model, the knowledge files used, or the error. The
  answers use the Ghost answer type in a column as wide as the answer text
  in the Ghost window (`ghostAnswerWidth` from the saved window width). The
  next check keeps the last finished answers and shows them beside the new
  ones (Now / Previous run), matched by question, until the dialog closes.
  The check sends the providers shown in the Providers section, saved or not.
  Stop cancels the running request; a failed request ends the run. The
  answers are not saved, and the button is disabled while a recording is in
  progress.
  Quick and Full shows one list of answer formats, its status (In use / Selected,
  not saved / Edited, not saved), one Full choice with a plain explanation of a
  press without Quick, and three fields that always show the exact text in
  effect: Quick, Full and the common rules. Each field is as tall as its text
  (`field-sizing: content`, `lib/autosize.js` as the fallback), so the section
  is the only scroller. The Full choice switches which two
  tier texts are shown and used. Choosing another format replaces all of them
  and asks first when edits would be lost. Edits, copies, renames and deletions
  stay in the draft and are written by the dialog's Save, so Discard undoes them.
  Saving an edited built-in format asks for a name and creates the user's own
  format; an edited own format updates in place. The session keeps the texts
  frozen at Start. Ghost gets no additional controls. A Full press adds to the
  Quick on screen; with no usable Quick it runs Quick first, and an existing
  matching Full is focused.
  The Providers section reuses the Ghost tier editor (`GhostSettings
  routesOnly`, with the section header and the tiers named Quick and Full)
  without per-tier buttons: the dialog's Save writes each edited
  tier through `set_interview_tier` (`saveRoutes()`, after the format name and
  the knowledge folder, before the profile). A refused tier keeps the dialog
  open on Providers with the reason under that tier and nothing after it is
  written. Unsaved provider edits live in the dialog host (`bind:edits`), so
  they survive closing the dialog like the rest of the draft; Discard drops
  them.
  In the Knowledge base section `InterviewKnowledge` edits the separate
  folder preference:
  Choose/Clear save immediately, Check saves a typed path before checking,
  and Save preparation also awaits an unsaved path. Typing alone saves
  nothing; failed saves keep the input for retry. Opening a configured folder
  checks it with a separate store; cancellation leaves the previous report.
  The completion summary is polite live content; progress is not announced.
  Native disclosures show every problem/recovery and the index-format example
  with UTF-8/character/file limits and relative links within the same Obsidian
  vault. The selected folder still owns index.md; outside-vault links are
  rejected. Preparation remains reachable during
  recording/paused capture, with a CV note that edits apply to the next
  recording. Saving during capture keeps the current window presentation;
  other busy workspace states retain their guard.
- **Providers / credentials:** `set_analysis_provider`,
  `set_openrouter_model`, `list_openrouter_models`,
  `set_openrouter_data_collection`, `list_custom_models`,
  `set_groq_analysis_model`,
  `list_groq_analysis_models` (curated catalog
  with `strict_tpm` + `max_chunk_chars` per model),
  `set_cerebras_analysis_model`, `list_cerebras_analysis_models`,
  `set_cerebras_reasoning_effort` (`low`/`medium`/`high`; the Summary
  reasoning toggle still owns on/off), `save_credentials` /
  `verify_credentials` / `get_credentials` / `delete_credential` (optional
  `cerebras` field beside `groq`/`hf`/`openrouter`). The UI never
  deletes a stored key in one click: the trash buttons are named with
  the action (`settings.deleteApiKey`, not the aftermath toast) and the
  themed confirm (`settings.confirmDeleteKey`) resolves before the
  bridge call.
- **Custom API profiles:** `save_custom_profile(id,
  name, base_url, model, api_key)` (creates when `id` is empty, updates
  otherwise; **no** `/models` request, so the configuration saves with the
  server down; an empty `api_key` keeps the stored key; a validation failure
  returns `{ok: false, field, error}` naming `name`/`base_url`/`model`/`id`,
  and the panel paints that input with a danger border instead of just
  disabling the button), `select_custom_profile(id)`,
  `delete_custom_profile(id)` (also deletes the profile's key),
  `delete_custom_profile_key(id)`. Saving a profile that has both a base URL
  and a model activates the provider (`provider: "custom"` in the payload);
  an incomplete one is saved and selected for editing but leaves the current
  provider alone. `get_credentials()` additionally returns
  `custom_profiles: {id: key}` for the masked placeholder and reveal button.
- **History / meetings:** `list_meetings` (rows carry `summary_excerpt` —
  the summary's first sentence —, `mode`, `participants` — every speaker
  label except the `me` role —, `has_qa`, `has_interview`, `draft`, the
  opening `excerpt`, `transcription` provenance and `print` — who spoke
  when as two strings of 48 digits, `{outer, inner}`), `search_meetings(query)`
  (→ `{ok, query, results: [{stem, count, start, snippet, match_start,
  match_length, clipped_start, clipped_end}]}`: case-insensitive full-text
  search over every saved transcript, first hit per meeting; read-only and
  lock-free), `load_meeting(stem, refresh=false)` (→ `{ok}`, or
  `{ok: true, current: true}` when
  asked for the meeting the running post-Stop pass writes: nothing reloads,
  History shows its workspace; `refresh` is the backend's own reload of the open
  meeting after a background pass: `done` and `meeting_loaded` then carry
  `refresh: true` and the page keeps its view and tab), `delete_meeting`,
  `rename_meeting`, `copy_saved_meeting`, `export_meeting`,
  `get_meeting_audio` (→ `{ok, tracks: [{label, url}]}` media-server URLs
  for the open meeting's existing source tracks; drives the workspace
  player bar; Play restarts finished tracks at zero while explicit timestamp
  seeks keep their requested position), `clear_recordings(maxAgeDays?)` (Settings → Recording → Source recordings picks the scope:
  everything or older than 7/30/90 days; draft-retry audio is always kept
  and reported as `protected_drafts` in the result).
  `export_meeting(stem)` snapshots the matching workspace's RAM transcript,
  summary, Q&A and title under the state lock; it works before transcript
  save and never substitutes stale disk text or derived results. Other
  stems export their saved files. Matching interview history is copied
  under its own lock, without preparation/CV. Export writes only the
  Markdown artifact. Q&A is complete, including evidence; chapter clocks
  appear once, including time zero (BUG-013).
- **Sharing (OUT-008, OUT-009, MEET-006):** `configure_share_labels(labels)`
  (the words of file names and headings in the interface language, sent at
  startup and after a language change; the folder worker starts with the first
  call); `get_share_info(stem)` → `{ok, stem, formats: {mp3|flac|wav: {size,
  ready}}, items: [{kind: summary|transcript|questions, size}], link, folder}`
  (`ready` = the file is already in the folder, otherwise `size` is an estimate;
  `error.shareNotSaved` for an unsaved meeting); `share_meeting(stem, kinds,
  audio_format, action)` → `{ok, job}` at once, with `action` `copy` (the files
  go to the Windows clipboard) or `show` (Explorer opens with the file
  selected); one job runs at a time and a newer one replaces it;
  `cancel_share()`; `set_meeting_link(stem, link)` → `{ok, link}` (`""` forgets
  it, `error.linkInvalid` for anything but a web address);
  `get_meetings_folder_state()` → `{ok, path, auto, waiting, older, error}`, the
  same answer from `set_meetings_folder_auto(bool)`,
  `add_older_meetings_to_folder()` and `choose_meetings_folder()` (plus
  `cancelled`); `open_meetings_folder()`.
- **Improve:** `improve_transcript(glossary_mode, template_name,
  with_diarization, engine=None, model=None)` — the trailing pair is the
  one-off Improve-picker override (`local` + a Whisper size, `groq`,
  `nemotron` + a downloaded quant that replays the saved tracks offline and
  refuses `with_diarization=True` with `error.nemotronNoDiarization`, or
  `native` + a downloaded Parakeet/GigaAM quant; the frontend disables the
  glossary choice on a native pass). No override runs the configured engine.
- **Updates / window / tray / MCP / contact:**
  `check_for_updates`, `download_update`, `cancel_update_download`,
  `install_update`, `set_automatic_update_checks`, `minimize_window`,
  `close_window`, `set_fullscreen(enabled)` (expands the window over the
  monitor work area — the taskbar stays visible — persists
  `window_fullscreen`, and returns `{ok, fullscreen}`; a matching request is
  a no-op, and `{ok: false}` before the host attaches the window placement),
  `configure_tray`, `configure_tray_hint(title, message)` (localized text
  of the one-time hide-to-tray notice), `cancel_exit_confirm`,
  `notify_exit_confirm` (opens the exit-confirm modal), `exit_now`,
  `exit_wait_and_save`, `prepare_close`, `analysis_in_flight()` (bool:
  background analysis or question still running; host/tray query),
  `get_mcp_state()` (→ `{clients, manual_json}`), `connect_mcp_client` /
  `disconnect_mcp_client`, `open_folder`, `open_openrouter_privacy`,
  `copy_telegram_contact` / `copy_email_contact` (allowlisted copy of only
  the configured contacts), `get_session_log(since=0)` (incremental
  session-log snapshot; the cursor is a monotonic `seq` that survives buffer
  trims), `copy_session_log` (header + whole session to the clipboard; a
  busy clipboard returns `error.copyFailed`), `save_session_log` (native
  save dialog, default `methem-recorder-logs-<timestamp>.txt`; cancel is
  `{ok, cancelled: true}`, a write failure `logs.saveFailed`), `set_theme`,
  `set_theme_style`,
  `set_animations`, `set_sound_notifications` (completion-sound master),
  `set_sound_event(event, enabled)` (allowlist `summary` /
  `transcription` / `qa`; `error.invalidSoundEvent` otherwise),
  `set_sound_volume(value)` (0..1, clamps numbers,
  `error.invalidSoundVolume` for junk),
  `set_sound_variant(event, variant)` (per-event motif 1..3;
  `error.invalidSoundVariant` otherwise),
  `set_recording_audio_format`, `set_delete_wav`,
  `set_auto_save_transcript`, `set_auto_save_analysis`,
  `set_global_hotkey_start` / `set_global_hotkey_stop` (empty disables),
  `set_ui_language`, `sound_check_start()` / `sound_check_stop()`
  (non-recording level probes on the devices the next recording would use;
  the microphone opens and reports before system sound is found;
  → `{ok, channels: ['me', 'them']}` listing the probes that opened; levels
  arrive as `sound_check_level` events; failure → `error.micTestFailed`),
  `use_windows_devices()` (leaves the microphone and the system sound to
  Windows again; → `{ok}` and a `devices` event), `get_capture_envelope()`
  (→ `{ok, active, step, me, them}`: the level history of the recording in
  progress, one value 0–100 per `step` seconds), and the host-side
  `set_tray_controller` (wiring, not called from JS).

**Python → JS (state/events):** `bridge.js` polls `api.poll()` every ~120 ms.
During a visible, animated sound check with spectra above level 0.2, the
delay drops to 48 ms so consecutive probe updates can reach separate frames.
Each item is `{"kind": ..., "payload": ...}`. Kinds: `status`,
`timer`, `level`, `channel_health`, `capture_warning`, `devices`, `audio_devices`, `state`,
`progress`, `warn`, `error`, `has_wav`, `has_transcript`,
`transcription_state`, `transcription_stage`, `transcription_warning`,
`storage`, `batch`, `batch_progress`, `theme`, `theme_style`, `settings`,
`done`, `partial`, `live_delta`, `live_state`, `live_lag`, the
`live_question_state` / `live_question_progress` / `live_question_delta` /
`live_question_error` / `live_question_reset` / `live_question_done` family,
`analysis_state`,
`analysis_progress`, `analysis_phase`, `analysis_error`, `analysis_done`,
`analysis_saved`, `analysis_job`, `question_job`, `admission`,
`question_state`, `question_progress`, `question_delta`, `question_error`,
`question_done`, `question_reset`, `question_restore`, `interview_session`,
`interview_delta`, `interview_question`, `meeting_history`, `meeting_loaded`,
`meeting_context`, `recording_context`, `meet_state`, `share_job`, `meetings_folder`,
`transcript_draft`, `draft_saved`, `transcript_quality`,
`glossary_auto_applied`, `update`, `models_state`, `model_download`,
`live_download`, `local_setup`, `glossary_templates`,
`question_delta` / `live_question_delta` (`{text}`: the answer the model
has written so far for the running question, at most four per second;
`''` clears the preview on a new question, a restarted request or Cancel;
silent for screen readers; `question_done` / `live_question_done` stay the
source of truth), `sound_check_level` (`{channel: 'me' | 'them', level}` on the recording
meter's 0..1 scale, plus `digital_silence: true` when the microphone sent
exact zeros). Both `sound_check_level` and each channel of `channel_health`
can include `spectrum`, 24 relative power weights (integers 0–255, low to
high, three bands per octave with 440 Hz at index 7). Missing or null
means level-only motion. An empty array retires a stale input. The disc
uses the probes before Start and `level` / `channel_health.them.level`
during capture. It converts power to amplitude for the contours. Each
bass attack excites the channel's membrane locally. The two surfaces
and their reflections stay on the frontend and never enter the capture
envelope. `audio_devices` is `{worn, boom, me, them, auto, marks}` and comes
only when it changed: `worn` / `boom` say that headphones, and a microphone on
them, are connected; `me` and `them` (`null` for one channel) hold `kind`, the
full `name`, `on` (the headset is really used) and `moving` (Windows moved on,
the channel has not); `auto` says which choices are left to Windows; `marks`
are the seconds at which the recording moved to or from the headset. Other
events include `record_readiness` (a fresh preflight), `key_presence`
(`{groq, openrouter, cerebras, hf}` booleans after a key is saved or
deleted), `window_visibility` (`{visible}` when the host hides, minimizes
or restores the window), `exit_confirm`. A host hide immediately invalidates
the Recorder's open sound check so a quick restore reopens it. Probe RPCs run
in order, with stale replies ignored across device changes, hides, and Start.
The dispatcher is exported as `applyEvent` for Node tests.

Load-bearing event semantics (exact shapes live in `bridge.js` /
`gui/web_api.py`):

- `progress` feeds only the `transcriptionProgress` store — the right stage
  card owns processing narration. `transcription_stage` carries the coarse
  phase (`loading_model` / `transcribing` / `diarizing`) and makes the stage
  meter indeterminate between measured ticks, so an in-flight cloud chunk
  cannot look frozen at its last percentage. `transcription_warning` is the
  persistent payload when text succeeded but the speaker-separation pass
  failed (also part of initial state).
  The shared processing scene displays the cassette for recognition and the
  decorative waveform only for the actual `diarizing` stage; it never derives
  a percentage, speaker identity or frequency measurement from that animation.
- `transcription_state` describes the **final** transcription pass only
  (running/ready/error for retries and post-Stop finals). Live recording has
  its own `live_state` / `live_delta`; the live worker never marks
  `transcription_state=running`, so the meeting-meta fields and view
  navigation stay available for the whole live recording (only the actual
  final pass hides the fields and locks the views).
- `live_lag` (streaming worker only): seconds of captured audio awaiting
  processing — the worst started channel's own captured-audio backlog
  (captured-but-not-yet-processed, with gated quiet counted as processed so
  skipping silence never fabricates lag; never-started channels ignored).
  Each reference is the newest captured chunk end, capped at the
  pause-excluded recording clock: an idle loopback freezes it and resumed
  compact timestamps leave no permanent offset. Loud sound without words
  (music, ringing, noise) is processed audio, so it never reads as lag. This
  is an input backlog, not measured per-word acoustic latency: native live
  uses R=13 on compatible runtimes (1040 ms lookahead), and stable-word /
  sentence commitment can add delay after input is accepted. A slow runtime grows honestly instead
  of resetting on partial updates and a lagging `them` can no longer hide
  behind a caught-up `me`. `liveLag` / `liveLagKnown` distinguish "caught up"
  from "not measured" (the chunked worker never sends one); the drawer warns
  once per recording past 10 s through the message log, shows the reading
  continuously, and switches to a warning tone past 5 s; one summary line
  is logged per session.
- `analysis_phase` (two payload shapes): coarse dicts `{"phase":
  "send"|"merge"|"finalize"|"idle", "part"?, "parts"?}` and streaming
  deltas — `{"type": "reasoning", "text", "part", "parts"}` (the full
  ≤350-char window, replaced each time, never a delta; the part pair lets a
  restored card meter the run before the next coarse event),
  `{"type": "content", "written", "part", "parts"}` (cumulative accepted
  characters), `{"type": "reset"}`
  (a retry restarted: discard the tail; the counter stays cumulative).
  Deltas are throttled to 4/s by the bridge; `lib/analysisPhases.js` folds
  them into the `analysisPhase` store and ignores unknown `type`/`phase`
  values.
- `question_done` appends `{question, answer}` to the 50-entry history. For a
  saved transcript, the backend atomically writes its `.qa.json` before this
  event, independently of summary autosave. Failed writes retain the answer
  and emit localized `warn.questionSaveFailed`; the transcript's Save retries
  the chat write. Reopening reads the latest sidecar under the completion locks.
  Only
  completion of an active request creates the frontend-only `questionCompletion`
  marker `{entry, stem, at}`; it is neither persisted nor a new bridge payload.
  Restore/reset, startup hydration, workspace changes, a new request, error
  and cancellation clear it. The Questions view uses its identity and expiry
  to distinguish a fresh result from saved history without delaying ready.
- `analysis_done` is also a workspace snapshot: `load_meeting` can re-emit
  either null or a previous saved result during a refresh. Neither retires
  `analysisPhase` or its clock origin; terminal paths clear it via `phase:
  idle` / `analysis_state` leaving `running`. Refresh start preserves the
  previous result; success replaces it, error/cancel keeps it available.
- `results_on_old_text` (bool, also in the initial state) →
  `$resultsOnOldText`: Improve is replacing the open meeting's text.
  SummaryView and QuestionsView show the `improve.resultsOnOldText` warning
  and a "Previous text" mark on the summary and answers; Create summary and
  Ask stay available (admission allows them during Improve).
- `transcription_stalled` (`{stalled, seconds}`, also in the initial state)
  → `$transcriptionStalled`: the running pass has sent nothing for 5
  minutes. ActivityCenter lists it as an error entry with Cancel
  (`cancel_transcription`) on every screen, in place of the ordinary
  transcription entry.
- `notice` (`msg` payload): a short informational toast, e.g.
  `notice.resultsReset` after a successful Improve reset the summary and
  answers.
- `deferred_passes` (also in the initial state): the deferred queue,
  `[{id, stem, title, state: 'running'|'queued'|'stopping', progress}]`,
  running first → `$deferredPasses`. ActivityCenter lists each with Cancel
  (`cancel_deferred_pass(stem)`; the meeting keeps its quick text) and
  HistoryView marks those meetings instead of the draft badge. While the open
  meeting's history row says `transcription.incomplete`, TranscriptView shows a
  notice instead of "Quick transcript is ready": its end is on the way (a pass
  for it is listed here) or missing, with Improve as the way out.
- `analysis_saved` (bool): whether the summary currently in `$analysis` is
  already on disk. The backend seeds it on meeting load, on a successful
  manual save, and with the fresh-run autosave outcome (so auto-save-on
  with an unsaved transcript honestly reads unsaved). A workspace clear resets
  it to `false`; a refresh keeps the previous result's saved flag until success.
  The Summary actions row disables with a **Saved** label on `true`.
- `admission` (also `admission` in the initial state): the backend's
  decision for every gated action, `{rev, actions: {<action>: {ok, defers?} |
  {ok:false, reason, resource}}, pending_save_stems, busy_stems,
  deferred_stems}`. `busy_stems` lists the meetings running work writes (a
  pass, a summary, a question, a batch job, an audio save); rename/delete of
  those wait, and of `deferred_stems` (meetings in the deferred queue) too,
  with `error.meetingFinishing`.
  An allowed `start_recording` carries `defers: true` while the previous
  meeting's post-Stop pass or a deferred pass runs (REC-006): the Start
  records at once, without a question, and that pass finishes after the
  recording (`$defers('start_recording')` in `lib/admission.js`). While the
  final pass runs the recorder shows the transcription tape instead of the
  disc, so `TranscriptionProgress` has an `actions` slot and the Recorder
  puts a **New recording** button there beside Cancel.
  An allowed `load_meeting` carries `defers: true` during that post-Stop
  pass (REC-007): opening another meeting sends the pass to the background
  queue (`notice.passInBackground` toast); `deferred_passes` rows carry
  `cause` (`recording` / `open` / `tail`, the end of a text that a fast Stop
  left behind) so the activity row and the History mark say what the pass is
  for and whether it waits for a recording.
  `reason` is the
  message key the bridge method would return, `resource` what the refusal
  protects (`capture`, `unsaved_audio`, `engine`, `runtime_setup`,
  `slot:summary`, `slot:question`, `stem`). It is resent whenever a
  decision changes; `rev` only grows. Action names are
  `gui.webapi.admission.Action` values.
- `question_job` (bool, plus `question_job_running` in the initial state) /
  `questionJobRunning`: the same signal for a transcript Q&A job, so its chip
  and Cancel stay available when another meeting is open (BUG-038).
- `analysis_job` (bool) / `analysisJobRunning`: whether a summary job is
  running anywhere, independent of `analysis_state` — `load_meeting`
  re-points that state at the opened meeting, which must not make a
  background summary invisible. With it the background-job entry upholds the
  invariant "a running summary is narrated by the workspace phase card or
  by this chip, never by neither": the chip hides on the Summary tab only
  while the card actually covers the run (tab open AND `analysis_state`
  running), and shows everywhere else — including the Summary tab of a
  different meeting.
- `done` accepts optional fourth metadata `{draft, finalizing, duration}`
  (legacy three-item payloads are final; the final duration lets a
  re-transcribed meeting replace its previous one). `partial` carries only
  the newly transcribed window's segments; the dispatcher appends and keeps
  the list sorted by `start`. `live_delta` carries `generation`, channel,
  append-only `committed` segments, and a replaceable `unstable` tail; the
  dispatcher ignores stale generations, appends committed text once, stores
  tails separately, and a *newer* generation supersedes and clears the
  drawer — generations are monotonic, so a stale old-recording event
  drained after a fast Stop→Start cannot deafen the new recording. The
  backend may expose an unpunctuated committed prefix through the tail
  until its durable segment arrives. Interview and Ghost readiness also use
  the current gray `them` tail; this only enables the existing answer action,
  and a click/hotkey freezes the backend copy before sending.
- `state` uses `save_error` when Stop froze capture but could not persist
  every source track; the failed `stop_recording` result carries
  `retryable: true` + `completed_tracks`; Retry calls the same method on
  the retained backend session. The legacy `has_wav` event/key means
  "retryable source audio exists" (WAV, FLAC, or Opus).
- `update` is one structured state (`idle` / `checking` / `up_to_date` /
  `available` / `downloading` / `ready` / `error` / `unsupported`, release
  metadata, byte progress, localized error payload, installer-verification
  flag).
- `models_state` carries the full local-model snapshot (catalog with
  downloaded/disk bytes, `total_bytes`, `cache_path`, `active_whisper`,
  `has_hf_token`, the current `download` object or null), the selected
  runtime's `version` / `preferred_version` / `installed` state, advertised
  protocol `capabilities`, size estimates, and `device` /
  `device_preference` / `nvidia_gpu` / `active_device`, plus the
  `live_streaming` sub-object (native runtime, GGUF catalog, active model,
  live download state) and the sibling `diarization_available` flag (true
  for a Groq final engine whenever local speaker separation is available).
  It is also part of `get_initial_state()`. `model_download` /
  `live_download` are rate-limited (≤4×/s) progress ticks;
  `local_setup` mirrors the setup job (`idle` / `running` /
  `cancelled` / `error` / `complete`) that the readiness row and the
  dialog both start; nothing opens it at startup.
- `recording_context` carries `{owner, generation, revision, phase,
  meeting_title, them_name}` in initial state and owned transitions.
  `lib/recording-context.js` preserves raw typing while acknowledgements use
  trimmed values, serializes writes, and ignores old owners/generations/revisions.
  Recorder fields are independent of workspace pushes. All Start origins and
  single-file imports flush the form before admission; failed admission retains
  it. Successful capture adopts a new active owner; successful Stop freezes that
  capture and prepares an empty next draft. A source-save error keeps the frozen
  owner for Retry. Metadata cannot change across Start admission.
- `share_job` carries `{id, stem, action, state: running|done|error|cancelled,
  percent, files: [{kind, name, size}], folder, error}`. `share.applyShareJob`
  ignores events of an older job; without the open window a toast tells the
  result. `meetings_folder` carries the folder state while the worker goes
  through waiting meetings.
- `meet_state` carries the watcher snapshot `{enabled, watching, available,
  paused, phase, code, title, prompt, prompt_seconds, can_remember, claimed,
  discard_seconds, skip}` into the `meetState` store (also seeded once from
  `get_meet_auto_state` at startup). `MeetAutoStrip` (mounted by `App.svelte`
  over every view, outside the layout flow) shows the new-meeting choice or
  "Don't record" with a draining 30-second bar; `MeetAutoCard` shows only the
  idle status line centered below the channel legend on the Recorder. The
  lamp keeps its size and the label uses its full content width, wrapping
  only when the available column width requires it.
- `meeting_context` carries `{meeting_glossary, them_name, meeting_title,
  loaded, mode}` for the open workspace and legacy pipeline buffers. It never
  overwrites the Recorder draft. `lib/meeting-context.js` writes header edits
  with the stem captured at input, retains the 350 ms debounce and echo
  references (`meetingTitlePushed`/`themNamePushed`), and ignores replies after
  the workspace changes. A revert to an acknowledged value cancels an
  intermediate pending edit. Explicit header edits flush before Start/import
  replaces the workspace. The original no-stem setters are a compatibility
  path only for bridges without the additive workspace method. History renames
  push the persisted context only when that meeting is open.
- `exit_confirm` opens the
  exit-confirm modal while analysis or Q&A runs.
- `interview_session` replaces the whole `interviewSession` store
  (`lib/interview.js:normalizeInterviewSnapshot` accepts the direct
  snapshot or the `{ok, session}` wrapper; unknown states fall back to
  `idle`). Its additive `knowledge` field is normalized by
  `lib/interview-knowledge.js`; old snapshots default to disabled. Only the
  frozen Start report drives warnings: disabled/pending/advisory-only reports
  stay quiet, failed bases show at least one issue. Directory settings events
  increment `interviewKnowledgeRevision`, so delayed reports cannot override
  a newer path even when batched events return to the initial value.
  `interview_delta` (`{session_id, job_id, draft}`) only fills
  the draft when it matches the CURRENT running job
  (`matchInterviewDelta`: same session AND job ids while still running —
  a late answer of a cancelled task can never revive it or start a new
  one). `interview_question` (`{session_id, question}`) updates the
  automatic choice for the current session only and never touches the
  manual edit store (`matchInterviewQuestion`); a typed correction
  survives new lines, errors, and stale snapshots until "Use conversation"
  resets it. On `state: recording` the frontend authoritatively clears to
  an empty session (keeping the toggle + saved preparation); a plain
  meeting restore clears the stale tab while a restored interview meeting
  follows with its own `interview_session` event.

### Initial state

`get_initial_state()` returns the full UI state: mode and engine as
**keys** (`mode`, `engine`, the selectable `mode_values` /
`engine_values` / `groq_model_values` / `model_values`, the remembered
`local_engine`, the persisted `native_model`); device lists as
`{name, automatic}` objects (`mic_values` / `loopback_values`) with the
chosen `mic` / `loopback` and `loopback_auto`; `ui_language` (one of the
15 locales — English until an explicitly saved choice exists);
`animations` (default `true`; `false` applies the app-wide `motion-off`
decorative-motion kill — spinners, progress, meters, and state colors
always keep working); `sound_notifications` (master, default `true`),
`sound_summary` / `sound_transcription` / `sound_qa` (per-event, all
default `true`), `sound_volume` (0..1, default `0.6`),
`sound_summary_variant` / `sound_transcription_variant` /
`sound_qa_variant` (per-event motif 1..3, default `1`); analysis fields
(`analysis_provider`,
`openrouter_model`, `custom_api_base_url`, `custom_api_model`,
`custom_api_profiles` + `custom_api_active_id` — the profile list the panel
edits, while the two single fields above remain the ACTIVE profile's
projection — `analysis_focus`); `local_setup`; the global hotkeys; the global
`glossary` and the ephemeral, non-persisted `meeting_glossary`; the
interview preparation (`interview_enabled` — a persisted mirror of the
Interview mode — and `interview_profile` with
`cv_text`/`position`/`instructions`/`language`/`english_level`/
`experience_gap` (plus `style`/`style_template`, empty unless an older
profile's style could not be moved into the rules), `interview_style_templates`
(saved data only), the separate
`interview_knowledge_dir` string, empty by default,
`interview_check_questions`, and the profile list
`interview_profiles: [{id, name}]` with `interview_active_profile`) and the full
`interview_session` snapshot (direct snapshot or `{ok, session}`
wrapper); the fixed
public `contact` payload; `transcript_is_draft`; `record_readiness`
(the `get_record_readiness()` answer, so the disc is right on first paint);
`key_presence`; `glossary_templates`; `settings.recent_questions`; and
the pending `themName` / `meetingTitle`. A `them_name` that is literally
`them`/`me` is the frozen role token for "no name was set" (see
`diarize/assign.py`): the bridge sanitizes it for the "them" fields
(`sanitizeRoleName`) so the placeholder shows, while transcripts keep the
role token as the visible label by design.

User-facing events (`status`, `warn`, `error`, `capture_warning`) and
method-error returns (`{"ok": False, "error": ...}`) carry
**locale-agnostic payloads** `{"key": "<i18n key>", "params": {...}}`;
persistent state retains the raw payload and components unwrap it through
`$msg` only while rendering, so already-visible messages follow a locale
switch immediately. Raw string payloads (dev API / legacy) pass through
untouched. The backend never performs translation.

Interview setup's Live warning opens transcription settings. The card has no
scenario checkbox: the Interview mode owns the enabled flag, so the old
checkbox-recovery path (BUG-018) is gone with it (BUG-049).

Locks on bridge-backed actions come from the backend admission table
(`lib/admission.js`, `$can('<action>')`): the page disables exactly what the
bridge would refuse and shows the refusal reason where it has room (the
record disc and Ghost Start titles). The left sidebar separates navigation
from configuration locks (BUG-006): `capture_config` drives the mode tiles,
devices, Live and Settings controls (the Transcription summary folds behind
a lock glyph and one line says what is busy), `engine_config` the
engine/model/language pick and the glossary row, `ai_switch` the AI-helper
picker, which is never locked. View navigation and the Settings button are
never locked (owner decision 2026-11-27): a save error shows its Retry on
every view, and Settings sections lock their own controls. History rename
and delete pass the row's stem (`$can('delete_meeting', stem)`), so only a
meeting that running work writes waits. Device handlers check the admission
before changing their optimistic store values.

## `frontend/` structure

> Moved on 2026-10-17 to [`docs/FRONTEND_STRUCTURE.md`](./docs/FRONTEND_STRUCTURE.md):
> the full file-by-file walkthrough of `frontend/`. Read it before changing a
> component; keep it in sync in the same commit.

## Theming

- Default theme is **dark**; Settings → Appearance switches `data-theme`
  on `<html>` via `api.set_theme` (persisted; Settings is the single
  home — there is no sidebar toggle). Two visual styles share the token
  names: the default **studio console** (`:root`) and the alternate
  indigo look (`:root[data-style="indigo"]`, switched via
  `api.set_theme_style`, persisted as `settings.theme_style`); the style
  is orthogonal to dark/light, so all four combinations exist.
- **First-paint seeding:** the pre-paint script in `index.html` applies
  the saved theme/style/motion/locale before the first paint from two
  sources, in priority order: (1) the `boot-theme` / `boot-style` /
  `boot-motion` / `boot-locale` parameters of the URL **fragment** the
  host appends to the frontend URL (`_frontend_url` in `gui/host.py`,
  which knows `settings.json` before the window exists — private-mode
  WebView2 starts with empty localStorage; the URL keeps its plain local
  path so pywebview serves through its built-in asset server — a
  `file://` URL would white-window on ES-module CORS — and the fragment
  passes relpath/urljoin untouched); then (2) the `me-them-theme` /
  `me-them-theme-style` / `me-them-motion` localStorage caches kept in
  sync by `bridge.applyTheme` / `applyThemeStyle` / `applyMotion`. The
  boot fragment's locale is consumed by `i18n.svelte.js` at module init,
  so the first render already speaks the saved language.
- **Hover is one vocabulary:** rows and quiet buttons highlight with the
  quiet fill (`--hover-quiet` = `--surface-subtle`); chrome controls
  (top bar, tabs, nav, icon buttons) with the strong one
  (`--hover-strong` = `--surface-chip`). Opaque surface colors are never
  hover fills, so light themes get no recessed-looking hovers. Framed
  controls highlight through the border: full accent for controls,
  `--accent-border-mid` for large cards, `--accent-border-soft` for
  passive chips.
- **Spinners rotate about the glyph center:** `.spin` sets
  `transform-origin: center` and shrink-wraps any non-SVG wrapper
  (`display: inline-flex`), because rotating a wrapper's line box (13×16
  for a 13px icon) swings the glyph on a small orbit. SVG roots are safe
  as-is — their viewBox content is centered in the CSS box.
- **Quiet entrances:** containers use the shared `.mount-fade` (180 ms fade +
  3px rise): dialog panels (`Dialog.svelte`, with the backdrop fading in
  under its own 140 ms keyframe), the ready summary document, each new
  grounded Q&A answer, the titlebar activity popover and the
  `.background-job` chips in `BackgroundJobs.svelte` (progress updates mutate
  the mounted node and never replay), and the active `MeetingWorkspace.svelte`
  pane — a permanent class whose animation restarts when `display:none` flips
  to `flex`, so tab switches preserve scroll, search, and selection without a
  remount; history rows stay unanimated because every filter keystroke would
  replay them. **Text rows never blink:** newly committed live rows
  (`LivePanel.svelte`, only rows the keyed `{#each}` creates) and published
  transcript phrases (`TranscriptView.svelte`) settle with `.line-settle` — a
  150 ms brighten from a dim 0.45 opacity and no movement, because the words
  may already be on screen as the dim still-typing tail when they commit, and
  a rise in a stream of rows would twitch; the tail itself stays unanimated
  and in-place updates never replay. Toasts rise in with a local `toast-in`
  keyframe. New keyframes carry their own `prefers-reduced-motion` guard (the
  OS preference is not folded into `.motion-off`), and all entrances are
  entry-only — a closing animation would need a deferred unmount.
- **Pressed controls sink one step in place:** the primary lamp dims to
  `--accent-active`, the quiet fill deepens to the strong one, ghost
  takes an accent wash, danger one more danger step; custom controls
  press through their own one-step-deeper `:active` rules
  (`--hover-pressed`) keyed to their hover recipe. Interactive durations
  come from two tokens — `--dur-fast` (0.15 s hover/focus/press) and
  `--dur-med` (0.28 s small layout moves). Danger vocabulary: the record
  red is transport / window-close / exit only; everything destructive
  speaks the `--danger-*` tokens. Quiet icon deletes (API keys, Custom
  API profiles, glossary terms) compose the shared `.btn-icon.danger`
  recipe — neutral at rest, danger tone on hover/press — scoped to icon
  buttons so the exit dialog's wide `.btn danger` keeps its own
  transport-red palette; text on solid danger fills reads
  `--on-danger`, and focus rings use `--accent-ink` (the readable ink),
  never bare `--accent`. Long-content discipline: AI prose surfaces
  (summary result, Q&A and interview answers, live question/answer
  bubbles, the external-draft error block) carry `overflow-wrap:
  anywhere` so unbroken URL/token walls break instead of overflowing;
  changing counters (batch percent, history group counts, the glossary
  budget line) pin `tabular-nums` while license/prose text never does;
  the workspace tab strip stays one row and scrolls horizontally rather
  than wrapping (it is a card header that shares its height and hairline
  with the transcript toolbar); ellipsized names get a `title` (or keyboard
  focus, for batch rows) so truncation is never silent. Motion census:
  every decorative keyframe carries its own OS `prefers-reduced-motion`
  static state or sits under the global kill — the typing dots freeze at
  their dim base, the live-drawer slide-in renders its settled layout,
  and the activity ring stops; custom loaders compose the shared
  `.spin` recipe (re-enabled by the app-wide Animations-off kill) instead
  of private keyframes that would freeze into an unreadable state.
- Workspace tabs mark readiness with a small dot drawn out of flow
  (`.tabs button.ready::after`), never badges — the row never shifts. The titlebar
  `ActivityCenter.svelte` pill appears while anything runs in the
  background and opens a popover with one `.activity-item` per download
  channel (the Whisper/pyannote and live-catalog channels hold independent
  locks and can run at once), a relevant model prewarm, a final
  transcription pass the current screen does not show
  (`transcriptionSceneOwnsProgress`), and the `BackgroundJobs` entries; the
  pill counts exactly what the popover lists (`lib/background-jobs.js`). A
  failed download keeps a danger entry with Retry (the live channel also
  gets the ✕ dismiss that clears it backend-side) and turns the pill red —
  Speech recognition is not always on screen and a toast does not persist; an
  entry whose model name has not resolved yet says
  `rightbar.downloadingGeneric`/`rightbar.downloadErrorGeneric` instead of
  interpolating an empty name. In Speech recognition every model or quant
  is one table row (`ModelRow`): Use/Download selects through
  `mergeEngineSelection` (it carries the quant id), deletion is the same
  `.row-delete` trash on every downloaded row (the backend
  refuses protected models by message). The primary action stays anchored
  to the row's right edge in every state; the trash owns a fixed 26px
  track to its left, so a finished download inserts the icon without
  shifting the Use button. Download progress renders
  once under the row — one bar with the percent to its right; a missing
  channel speed renders as nothing, never NaN.
- The per-meeting glossary dialog (`GlossaryHubDialog` meeting mode) uses
  the shared dialog chrome: a BookOpen header, the overlay rule as its
  subtitle, the two budget gauges only once terms exist (`GlossaryBudget`),
  and a ghost Done footer. The shared `GlossaryEditor` hides search while
  the list is empty, leads with an intro plus the composer in that dialog
  (`intro`), and explains a zero-result search. Both changes stay inside
  the existing bridge methods.
- The design language is a **studio console**: warm instrument panels, a
  lit phosphor-amber action color (`--accent: #f2b34a` with dark ink
  `--on-accent`), record-red transport (`--record-color`), VU-green
  levels, cool blue for "them". Speaker identities are `--me-color`
  (warm amber) vs `--them-color` (cool blue); decisions reuse the me
  hue, tasks the VU green. Components must use these roles instead of
  dark-only translucent fills so contrast holds in both themes.
- Shared recipes live in `theme.css`, not per-component copies:
  `.seg-control` (choose-one track: theme, recording format, live
  method, model filter, analysis focus) and `.choice-chip` (standalone
  toggle card: interface language, person presets) — neutral at rest,
  accent hairline on hover, accent fill + on-accent ink + soft lamp
  shadow when picked (the Settings nav slides that same fill as one
  plate); `.status-pill` (+ `.ok`/`.warn`/`.danger`/`.accent` tones,
  `.status-pill-sm`) for status labels; `.lamp` (one 7px dot, `.ok` /
  `.warn` / `.danger` / `.accent` / `.pause` tones, `.lamp-lg` 12px
  transport size) composed by nav rows, MCP rows, model badges, the
  titlebar tally/unread lamps, and the calendar filter; `.progress` /
  `.progress-fill` (+ `.progress-sm` / `.progress-lg`) for model,
  transcription, update, local-setup, and batch meters; `.btn-link` for
  text actions; `.btn btn-icon` for icon-only actions; `.focus-halo`
  (text fields and their wrappers) uses the readable `--accent-ink` border
  and a soft pointer-focus halo. Keyboard focus uses a solid 2px
  `--accent-ink` outline with a 2px offset in all four style/theme
  combinations; a field wrapper owns the outline without a duplicate on
  its inner input. `.typing` (the waiting indicator shared by QuestionsView and the
  live drawer); the thin 6px hairline scrollbar rail; the silk-screen
  `.eyebrow` family (`.strong`, `.accent`) for section/group/field
  labels; `.hint` (+ `.warn` / `.danger`) for caption prose; `.input` for
  text fields (layout-only local hooks, no local chrome). One Svelte
  scoping trap: a CSS rule that names a class handed to a child component
  is pruned from the bundle, so selector rules that must reach inside a
  lucide icon go through `:global(svg.chev)` — the provider accordions'
  rotating chevrons once silently died on a plain `.chev` rule — and the
  "component CSS survives the compile" block in
  `frontend/tests/primitives.test.mjs` compiles those files and fails if
  the rotation rule stops being emitted.
- Checkboxes and radios are drawn by the app, not the OS (16px box; ring
  with lit center), working in all four theme combinations; the check is
  the lucide tick as an SVG stroke mask, so both arms keep one even
  weight at fractional Windows scaling (the former rotated-border L
  rasterized chunky there). Rows compose `.check-row` (`.multi` with
  description). On/off settings are switches: the same checkbox with
  `class="switch" role="switch"` draws a 30×18 track with a sliding knob
  that fills with the accent when on, and no Yes/No caption beside it.
  Native range sliders take the accent (`accent-color`) app-wide. In a
  horizontal card the control keeps its intrinsic width instead of being
  squeezed by the copy beside it, so the boxes of stacked rows share one
  vertical line.
- Daylight surfaces are deliberately flat: in light themes `--panel-bg`
  and `--bar-bg` collapse to `--bg` (no smudge-shades), recessed wells
  (`.primary-nav`, `.seg-control`) become a transparent hairline frame,
  active lamp fills drop their glow, and cards are frame-only
  (`--card-bg: transparent`). The recessed relief and glows stay in dark
  themes, where they read as depth.
- Cards and panels come from one level model: `--card-bg` (translucent
  film in dark, transparent in light) carried by `.panel` with the
  hairline frame; `.panel-well` is the nested recessed level (import
  strips only); `.notice` renders semantic notices from `--tone` /
  `--tone-ink`. In-flow containers carry no shadow (floating surfaces
  keep `--shadow`).
- Typography comes from `theme.css`: **IBM Plex Sans** (display/body) and
  **IBM Plex Mono** (`--font-mono`, silk-screen utility), bundled from
  `@fontsource` with full 15-locale coverage. The semantic scale: micro
  metadata 10px, captions 11px, controls 12px, body 13px, subheadings
  15px, headings 18px, page titles 20px, the recorder timecode 34px —
  components use the variables, never local one-offs; body copy shares a
  1.5 line height. Prose tracking is one ramp — `--tracking-head`
  (−0.014 em) on prose heads, `--tracking-body` (−0.01 em) inherited
  app-wide — so large text sets tighter; mono timecodes and silk-screen
  labels keep their explicit spread.
- The recorder's transport is the conversation disc: ME (warm) grows
  outward and THEM (cool) inward from one baseline. Loudness sets the
  amplitude. Low frequencies excite broad crests and high frequencies
  excite fine ripples on each ring. Bass impulses spread around and
  across a translucent film. Its highlights follow the slopes of the
  moving surface. The vinyl reflection moves under a fixed scale. During
  capture the film dims and tapers along the unused arc ahead of the
  needle. The filled trace behind it holds the meeting.
  Reduced motion keeps the meters and trace active with the plate still.
  Record-red is reserved for the needle and live centre, the timecode is
  mono, and the top rail tally lamp renders only while a session is live.
  `color-scheme` is declared per theme for native menus.

## Build & run

```bash
Install.cmd                                      # full one-click Windows setup
cd frontend && npm install && npm run build   # → dist/
ME_THEM_DEV=1 python app.py                    # dev: loads Vite dev server
python app.py                                  # prod: loads dist/index.html
powershell -ExecutionPolicy Bypass -File tools/create_shortcut.ps1
                                               # branded desktop shortcut
.\BuildRelease.cmd                              # canonical full Windows release
```

The release builder includes `frontend/dist` and `logo.ico` in the frozen
resource tree, generates EXE version metadata from `config.APP_VERSION`,
and runs the completed executable in `--release-smoke-test` mode before
Inno Setup packages it; the Setup is then smoke-installed under an
isolated AppId, checked from its installed path, and uninstalled. The
canonical wrapper accepts no skip flags; partial `tools/build_release.ps1`
invocations are development diagnostics only.

## Notes / constraints

- The timer uses `RecordingSession.elapsed()` delivered by backend `timer`
  events (paused time excluded). `level` supplies microphone amplitude,
  `channel_health` drives both channel meters and live spectra (plus the persistent
  `capture_warning` banner); Room mode hides the system meter, Online room
  shows it. The experimental Rust capture backend preserves these events;
  `channel_health` may additionally carry a technical `capture_error`, mapped
  to the existing localized warning surface. A failed worker enters the normal
  Stop/save-error flow; public recording method signatures are unchanged.
  When one stream's device fails but the other keeps recording, it instead
  carries `stream_errors` (label to reason): the same warning surface shows it
  persistently and the recording continues.
- Full screen is a window state, never a recording mode: capture, timer,
  channel indicators, and workers are untouched by the toggle. It is a
  work-area expansion, not a monitor-covering full screen — the Windows
  taskbar stays visible: the host attaches a `WorkAreaMaximizer`
  (`gui/window_placement.py`) to the window handle once it is shown, and
  `set_fullscreen` resizes to the current monitor's work area, restoring the
  exact saved rectangle on exit. The persisted `window_fullscreen` state is
  applied through the same path after the window is shown — never at create
  time, where pywebview's full screen would cover the taskbar and restore the
  native border (two title bars) on exit. While the window fills the work
  area the title bar does not move it. Window dragging keeps pywebview's
  `pywebviewMoveWindow` move callback, but the title bar and the Ghost header
  start it themselves (`lib/window-drag.js`, primary button only) instead of
  pywebview's `.pywebview-drag-region`, whose listener is bound once at page
  load and is lost when the title bar is rebuilt after Ghost mode.
  `gui/window_placement.py` no longer configures the shared
  `ctypes.windll.user32.SetWindowPos.argtypes` (pywebview drag calls pass
  `None` width/height with `SWP_NOSIZE`, which raised `ArgumentError`);
  it uses cached private `ctypes.WinDLL` user32 handles configured
  64-bit-safe, leaving the shared functions untouched. Tray hiding, minimizing, and
  restoring keep the state, and controls keep their pixel sizes at every
  Windows display scaling — the extra space goes to the content area.
- Recording, source-audio saving, retryable `save_error`, transcription,
  analysis, and Q&A are explicit, separate UI states. Transcription is
  exclusive; analysis and Q&A run in the background — view navigation,
  Start, and history stay usable, and the views stay usable while a
  recording or pause continues too (switching to History or a meeting never
  touches capture; only saving, save-error, and the final transcription
  pass lock the sidebar views, because their retry lives on the recorder
  screen). Reopening a meeting whose summary is
  still generating shows the running state live (a job whose transcript
  the user left saves to that meeting and posts a notice; a stale answer
  is dropped). Configuration controls and meeting delete stay disabled
  during any active work; save/cleanup/analysis/Q&A controls are disabled
  while the visible transcript is a recovery draft (a draft stays
  searchable and copyable; retry does not clear it). An accepted Quick
  transcript is complete and usable for save/export/analysis/Q&A — only
  an active improvement locks conflicting work. Persisting a completed
  transcript stays available during analysis/Q&A (their workers use
  snapshots) but is disabled during recording and transcription. Native
  exit while analysis or Q&A runs opens the exit-confirm modal (Keep
  working / Exit now / Wait and save — the latter waits for the bounded
  backend shutdown, preserving a completed summary on disk).
- Settings opens with **empty** key fields by design: the stored key is
  kept (masked hint) and only revealed on eye-click; empty Save/Verify
  resolves to the stored token.
- Mode/engine/model, provider, language, devices, theme, source format,
  and cleanup preferences persist atomically after each accepted change
  and are restored from the bridge after `pywebviewready`. Hiding to the
  tray does not end the session; the tray's Exit performs one final save.
  If the file cannot be written, the preference still applies for the
  session and the UI warns.
- OpenRouter provider data collection is disabled by default; enabling
  requires the confirmation that free providers may retain or train on
  the transcript (account-level `Free model training` must also allow
  routing). Privacy/invalid/truncated failures cross the bridge as stable
  message keys. `openrouter/free` remains the no-cost default; a known
  paid model or a manual ID without `:free` shows a cost warning and
  requires explicit confirmation. Models without declared strict-JSON
  support stay selectable with a compatibility warning.
- Custom API has no OpenRouter privacy or paid-model warnings. Named
  profiles are a convenience layer over the same single active endpoint:
  selecting a chip switches which profile the (optional) key, base URL, and
  model come from, and the provider is served by whichever profile is
  active. The Summary tab shows no preflight estimates — real provider usage
  (tokens, and cost when reported) appears in the result footer after a run.
- Folder cleanup requires confirmation, deletes only direct WAV/FLAC/Opus
  source files in `recordings/`, and is disabled during recording /
  transcription / analysis / Q&A. Key deletion is immediate.
- Runtime network is used only for: selected cloud actions (Groq
  transcription; Groq/HF/OpenRouter verification; the OpenRouter or
  Custom catalogue when settings open or a restored model first needs
  capability resolution; meeting analysis; transcript questions) and
  update checks (installed builds: the public GitHub Releases catalogue
  at most daily when enabled, or manually; source/dev builds never).

## Interview Ghost surface (INT-008..013)

`App.svelte` selects `GhostPanel.svelte` from `lib/ghost.js:ghostState` while
keeping the global dialogs mounted. The headless `InterviewSetup dialogOnly`
responds to `interview-prepare` and preserves the existing explicit preparation
save flow before entering Ghost. The Sidebar's interview choice retains Call
capture semantics through the backend mode adapter. `liveActive` recognizes
`interview` alongside Call/Online: during Nemotron capture the ordinary window
keeps the live transcript beside Interview answers; only the live-Q&A composer
is hidden.

After Stop, exiting Ghost returns to the ordinary shell without clearing the
interview session, and the Record tab is clean: every way out of Ghost passes
through `applyGhostState`, which then stores that session's id in
`recordTabDismissedInterview` and `Recorder` stops rendering its read-only
`InterviewPanel` (`recordTabHidesInterview`). The Quick/Full history stays in
the session, the meeting workspace, `.interview.json` and the export. A failed
answers save stays visible, the next recording's session shows as usual, and
leaving Ghost mid-recording keeps the live panel.

The document canvas (`html/body/#app`) stays transparent from first paint.
Ordinary opaque background belongs to `.app`; Ghost clears that surface through
`data-ghost-transparent`. An opaque-to-transparent document canvas change failed
the real Qt host despite correct computed CSS.

`GhostPanel` presents live committed conversation and separate unstable tails
beside independent Quick/Full answer sections; the current gray interviewer
tail enables both answer controls. Both are visible by default;
both/quick/full controls change presentation without starting generation.
An active session's Start knowledge issues add one dim, non-animated line in
the existing status area. Its close button stores the dismissed session ID,
so switching presentations/remounting does not bring it back; a new session
can show its own warning. Per-press failures never alter the line. The normal
Interview panel instead links its quiet warning to Preparation's CV section.
All controls, problem statuses and the help example use the 15-locale
`knowledge-feature.js` vocabulary.
Opacity −/percentage/+ and a labelled Hotkeys button showing the actual help
binding (Alt+9 by default) stay on the compact header. Its sheet contains nine
short bindings in two columns, without paragraphs or scrolling. A separate
info icon owns native status, explanations and answer provider/model/question
metadata; preparation/provider editors are absent from the overlay. Natural answer
content drives a debounced `fit_ghost_height(height, devicePixelRatio)` request,
bounded natively by the current monitor. Transcript length never drives height.
A right-edge `separator` handle below the header (pointer drag with capture,
or ArrowLeft/ArrowRight in 40 px steps) sends `resize_ghost_width(width,
devicePixelRatio)`, one request in flight with only the latest width queued.
The transcript column keeps `clamp(180px, 40%, 260px)`, so extra width goes to
the answers and a long answer spreads in width rather than height.
Independent scroll ownership and selection-safe auto-follow retain the LivePanel
contract. The Ghost transcript has a sticky bottom
(`lib/ghost-follow.js`): a scroll into history pauses following only
temporarily. Once the reader has not touched the scroller for 6 s and new text
has arrived meanwhile, it returns to the latest line (smooth unless Animations
are off or the OS prefers reduced motion) and follows again. Silence never
pulls the reader back. A held pointer (scrollbar drag or a selection in
progress, ended by pointerup or by the overlay losing focus) and a live
selection postpone the return. The answer panes keep plain
scrolling. Mouse movement follows pywebview's existing move callback; keyboard
movement uses the native UI thread. `GhostSettings` is embedded in Settings
General and its route editor is reused in preparation; `ghost-feature.js` provides
all new strings for the 15 locales. Existing studio-console tokens remain canonical.
Entry shows a one-second nonblocking confirmation without shifting the panes;
its timer is disposed when the Ghost component unmounts.

`ghost.js` owns native-state hydration and tier actions. It retains
the additive `restoration_pending` flag: a failed exit may return to the
normal shell while an error toast/message-log entry explains the retry path.
Effective capture/input state is not replaced with assumed success. The bridge handles
`ghost_state`, `ghost_action`, and tier-labelled `interview_delta`; stale
session/job/request identities cannot update the current slot. Session snapshot
normalization retains the additional `tiers` dictionary. The ordinary interview
panel keeps its legacy single-answer contract.

A tier slot also carries `phase` (`waiting_quick` while an
auto-started Full waits for Quick, else `generating`), `attempt_id`,
`resolved_question`, `draft_owner {request_id, attempt_id}`,
`draft_complete`, `draft_version`, `full_basis`, `revises_quick` and `lead`
(Full: the Quick answer the draft continues; `draft.answer` then holds only the
continuation); tier deltas add `attempt_id`, `draft_version`, `draft_owner`,
`draft_complete`, `resolved_question` and `lead`, and `applyGhostTierDelta`
takes the owner from the delta
(a question-only update keeps the older draft's owner). `ghostDraftView(slot)`
decides what a card shows: only the current attempt's own text is the main
answer; any other text is shown once as "Previous answer" (earlier request)
or "Previous attempt" (same request), and text left by an error/cancel is
labelled "Not finished". While a tier runs and has no text of its own yet,
that previous answer is a folded `<details>` (`ghostPriorCollapsed`; the
reader's own toggle survives stream updates), so an old Quick lead inside the
Full card never reads as the new answer. Because the native Ghost window fits
its height to the answer pane, `GhostPanel` keeps the pane at the height it had
when a run started (`nextGhostHold`, a `min-height`) until every tier settles
or the view changes, so the window does not shrink to a status line and grow
back. `GhostAnswer` shows "Understood as" with the
attempt's `resolved_question` (never copied), "Waiting for the quick answer"
during `waiting_quick`, and a "Refined answer" flag. `ghostActionContext()`
builds the trace context for button presses, `noteGhostUiEvent()` sends
fire-and-forget UI trace events, and the bridge acknowledges each attempt's
first applied text and its finished text (`ackGhostDraft`).

Completion and preview sounds are suppressed while Ghost is active without
changing stored sound preferences, including entry and pending native restoration.
Opacity affects the background only when the
native capability reports support; otherwise the surface stays readable with
an explicit explanation. Native capture/alpha and restoration passed an isolated
real-host check on Windows 10 22H2; conferencing and NVDA acceptance remain
pending. See [verification](docs/testing/2026-10-18-interview-ghost-mode.md).

Every native help action routes through `bridge.js:applyEvent` to
`ghost.js:applyGhostAction`; `ghostHelpToggle` counts repeated presses without
changing the active answer tier. GhostPanel consumes unhandled requests on mount, remembers consumed counts
across mounts and unsubscribes on unmount. Help received while Ghost is off is
ignored, and already handled requests are not replayed. The shortcut sheet can temporarily raise fitted
height to show every binding, then restores answer-driven compact height. Its
position follows measured header height. Info and shortcuts close on Escape or
outside press and restore trigger focus. `--ghost-text-halo` in theme.css gives
text a theme-matched edge while local button/opacity/view-selector surfaces stay
opaque; the overall panel keeps its chosen alpha. Primary action labels keep
normal control contrast and disabled actions remain legible, visibly neutral.

### Ghost answer copying and shortcut recovery

`GhostAnswer` exposes selectable answer/details prose and per-card Copy for
current, previous and historical output through canonical `copyText`, with
localized success/failure feedback. Answer text (here and in
`InterviewPanel`) goes through `AnswerText.svelte`, which renders the
prompt's light Markdown — bold key phrases, bullet lists, `code` — as text
nodes, never HTML; Copy takes `answerPlainText`, the same text without the
markers, and a continuing Full copies Quick, a blank line and its story. Copy freezes that card at click and never
includes the question/model/control labels or another tier. The optional
click-through native state is not changed by copying.

`retry_interview_ghost_hotkeys()` returns `{ok, state}`. The native manager
retries missing bindings on its owner thread and preserves working shortcuts
and settings. `hotkey_errors` can contain binding strings or `{key, params}`
messages with Windows conflict/error details. `retryGhostHotkeys` feeds the
result into Ghost state; the failure notice offers one busy-safe Retry action.

Quick/Full automatic prompts explicitly place the frozen current question
after the conversation. A provisional THEM tail is the target itself;
its preceding committed speech remains context, without prepending an older
question. Manual clarification retains priority and its own length limit.
