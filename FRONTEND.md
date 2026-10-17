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
  (removing its taskbar button) without stopping recording or workers;
  Open restores it; Exit performs `prepare_close`, stops the tray loop, and
  destroys the window. Global start/stop hotkeys are registered by the
  host; the tooltip reflects the idle/recording/saving state. If tray setup
  fails, close falls back to the normal safe shutdown.

### Layout

```
TopBar                                    (title + window controls: drag/min/fullscreen/hide-to-tray)
┌──────────┬────────────────────────┬──────────┐
│ Sidebar  │  content               │ Right    │
│          │   ├─ Recorder (view)   │ Sidebar  │
│          │   ├─ HistoryView       │          │
│          │   └─ MeetingWorkspace  │          │
│          │      ├─ Transcript tab │          │
│          │      ├─ Summary tab    │          │
│          │      └─ Questions tab  │          │
└──────────┴────────────────────────┴──────────┘
SettingsDialog / UpdateDialog / MessagesDialog / LocalSetupDialog / FirstRunGuide (modal overlays)
Toasts (global feedback layer above dialogs)
```

`App.svelte` mounts the shell; the `view` store toggles `content` between
`Recorder`, `HistoryView`, and `MeetingWorkspace`; the separate `meetingTab`
store switches transcript / summary / Q&A / participation without mixing
their content; the right sidebar is hidden on the history screen.
SettingsDialog's nav sections: models, ai, transcription, appearance, keys,
MCP (per-client registration cards + manual JSON copy), general.

### Bridge contract

Two directions, both thread-safe. **No `evaluate_js` from background
threads** — all state flows through the `poll()` queue.

**JS → Python (user actions):** Svelte calls `await api.<method>(...)`.
The complete method list (grouped; every name is a real `WebApi` method):

- **Session:** `get_initial_state`, `poll`, `start_recording(max_speakers?)`,
  `pause_recording`, `stop_recording`, `transcribe_last`,
  `cancel_transcription`, `save_outputs`, `copy_transcript`.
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
  live_transcription_method}` (the frontend merges these, so one pick can
  never leave a stale live mode), or in installed builds
  `{ok: false, needs_local_setup: true, local_setup}` without changing the
  selection. That consent response is skipped only when an explicit `model`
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
  `download_local_setup`, `cancel_local_setup`, `defer_local_setup`.
- **Glossary:** `set_glossary`, `set_meeting_glossary`,
  `save_glossary_template`,
  `rename_glossary_template`, `delete_glossary_template`,
  `apply_glossary_template`, `apply_template_to_transcript`,
  `undo_template_apply`,
  `get_glossary_draft_state()` (→ `{ok, ready, provider}` gating the hub's
  AI Generate button), `generate_glossary_draft(description, target,
  existing?)` (→ `{ok, entries}` or `{ok: false, error}`; sends only the
  description, never persists), `get_glossary_draft_prompt` (the
  paste-ready prompt for the external-AI flow), `import_glossary_draft`
  (offline parse of the external AI's JSON answer), `set_glossary_auto_apply`.
- **Meeting meta:** `set_me_name`, `set_them_name` / `set_meeting_title`
  (meeting context, accepted even while recording; return
  `{ok, …}` or a localized validation error), `set_speaker_names` (a
  `{speaker_id: custom_name}` mapping for finalized Room/import/Online-room
  voices).
- **Analysis / Q&A:** `analyze_transcript`, `cancel_analysis`,
  `save_analysis`, `set_analysis_focus_default`,
  `set_analysis_reasoning`, `ask_transcript` (→ `{ok, recent_questions}` on
  admission — the freshly updated ring the caller folds into the settings
  store), `cancel_question`, `ask_live_question`, `cancel_live_question`.
- **Interview (INT-001..007):** `set_interview_profile(profile, enabled)`
  (explicit preparation save; over-limit text / unknown language rejected,
  never clipped; the scenario toggle refused while capture/save/
  transcription/batch owns the workspace), `get_interview_session()`,
  `ask_interview_answer(question="")` (one-click conversation mode: empty
  means the model finds the latest interviewer request in the frozen
  full conversation — no separate extraction call; only non-blank
  explicit clarification, ≤4 000 chars, travels as `current_question`
  while a long automatic turn never blocks; one press freezes
  question/profile/full-conversation snapshot; a second press while
  running admits nothing),
  `retry_interview_answer()` (re-runs the frozen failed snapshot),
  `cancel_interview_answer()` (frees the slot, history survives),
  `save_interview_session()` (retries a failed sidecar write, RAM
  survives). Every reply is `{ok, error?, session?}` with the full
  snapshot (`enabled, session_id, active, profile, state
  idle/running/ready/error, question, submitted_question, job_id,
  draft{answer,details}, history, error, save_error`); even a synchronous
  refusal carries the snapshot so it has a visible place. Errors are the
  same locale-agnostic `{key, params}` payloads (`error.interview*` /
  `warn.interviewSidecarIgnored`, new keys translated in all 15 locales).
  Requires the Nemotron streaming engine — on every other engine the setup
  row is hidden and Start is never blocked (the session simply never opens;
  the enabled flag waits for the next Nemotron session); on Nemotron it
  further requires Call mode with live transcription on — never an
  automatic switch, download, or provider change. The thin wrappers live
  in `lib/interview.js` with one shared in-flight job promise, so a
  double press of Get answer / Retry creates exactly one backend job
  (Cancel always passes through).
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
- **History / meetings:** `list_meetings`, `load_meeting`, `delete_meeting`,
  `rename_meeting`, `copy_saved_meeting`, `export_meeting`,
  `get_meeting_audio` (→ `{ok, tracks: [{label, url}]}` media-server URLs
  for the open meeting's existing source tracks; drives the right-sidebar
  player), `clear_recordings(maxAgeDays?)` (the sidebar picks the scope:
  everything or older than 7/30/90 days; draft-retry audio is always kept
  and reported as `protected_drafts` in the result).
- **Improve:** `improve_transcript(glossary_mode, template_name,
  with_diarization, engine=None, model=None)` — the trailing pair is the
  one-off Improve-picker override (`local` + a Whisper size, `groq`,
  `nemotron` + a downloaded quant that replays the saved tracks offline and
  refuses `with_diarization=True` with `error.nemotronNoDiarization`, or
  `native` + a downloaded Parakeet/GigaAM quant; the frontend disables the
  glossary choice on a native pass). No override runs the configured engine.
- **Updates / window / tray / MCP / contact / first-run:**
  `check_for_updates`, `download_update`, `cancel_update_download`,
  `install_update`, `set_automatic_update_checks`, `minimize_window`,
  `close_window`, `set_fullscreen(enabled)` (expands the window over the
  monitor work area — the taskbar stays visible — persists
  `window_fullscreen`, and returns `{ok, fullscreen}`; a matching request is
  a no-op, and `{ok: false}` before the host attaches the window placement),
  `configure_tray`, `cancel_exit_confirm`,
  `notify_exit_confirm` (opens the exit-confirm modal), `exit_now`,
  `exit_wait_and_save`, `prepare_close`, `analysis_in_flight()` (bool:
  background analysis or question still running; host/tray query),
  `get_mcp_state()` (→ `{clients, manual_json}`), `connect_mcp_client` /
  `disconnect_mcp_client`, `open_folder`, `open_openrouter_privacy`,
  `copy_telegram_contact` / `copy_email_contact` (allowlisted copy of only
  the configured contacts), `set_theme`, `set_theme_style`,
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
  `set_ui_language`, `complete_first_run_guide` (persists
  `first_run_guide_done` + `local_runtime_prompt_seen`),
  `test_microphone_start(device=None)` / `test_microphone_stop()` (a
  non-recording probe; RMS arrives as `mic_test_level` events 0..1; failure
  → `error.micTestFailed`), and the host-side `set_tray_controller`
  (wiring, not called from JS).

**Python → JS (state/events):** `bridge.js` polls `api.poll()` on a ~120 ms
timer; each item is `{"kind": ..., "payload": ...}`. Kinds: `status`,
`timer`, `level`, `channel_health`, `capture_warning`, `devices`, `state`,
`progress`, `warn`, `error`, `has_wav`, `has_transcript`,
`transcription_state`, `transcription_stage`, `transcription_warning`,
`storage`, `batch`, `batch_progress`, `theme`, `theme_style`, `settings`,
`done`, `partial`, `live_delta`, `live_state`, `live_lag`, the
`live_question_state` / `live_question_progress` / `live_question_error` /
`live_question_reset` / `live_question_done` family, `analysis_state`,
`analysis_progress`, `analysis_phase`, `analysis_error`, `analysis_done`,
`analysis_saved`, `analysis_job`,
`question_state`, `question_progress`, `question_error`, `question_done`,
`question_reset`, `question_restore`, `interview_session`,
`interview_delta`, `interview_question`, `meeting_history`, `meeting_loaded`,
`meeting_context`, `transcript_draft`, `draft_saved`, `transcript_quality`,
`glossary_auto_applied`, `update`, `models_state`, `model_download`,
`live_download`, `local_setup`, `glossary_templates`, `mic_test_level`,
`exit_confirm`. The dispatcher is exported as `applyEvent` for Node tests.

Load-bearing event semantics (exact shapes live in `bridge.js` /
`gui/web_api.py`):

- `progress` feeds only the `transcriptionProgress` store — the right stage
  card owns processing narration. `transcription_stage` carries the coarse
  phase (`loading_model` / `transcribing` / `diarizing`) and makes the stage
  meter indeterminate between measured ticks, so an in-flight cloud chunk
  cannot look frozen at its last percentage. `transcription_warning` is the
  persistent payload when text succeeded but the speaker-separation pass
  failed (also part of initial state).
- `transcription_state` describes the **final** transcription pass only
  (running/ready/error for retries and post-Stop finals). Live recording has
  its own `live_state` / `live_delta`; the live worker never marks
  `transcription_state=running`, so the meeting-meta fields and view
  navigation stay available for the whole live recording (only the actual
  final pass hides the fields and locks the views).
- `live_lag` (streaming worker only): seconds of captured audio awaiting
  processing/text — the worst started channel's own captured-audio backlog
  (captured-but-not-yet-processed, with gated quiet counted as processed so
  skipping silence never fabricates lag; never-started channels ignored).
  Each reference is the newest captured chunk end, capped at the
  pause-excluded recording clock: an idle loopback freezes it and resumed
  compact timestamps leave no permanent offset. The backlog is added to
  definite voiced audio fed without text back (the stronger RMS speech
  threshold, separately from the conservative silence gate), so low-level
  room tone does not accumulate as missing speech. This is an input-backlog /
  no-text-stall estimate, not measured per-word acoustic latency: native live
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
- `analysis_saved` (bool): whether the summary currently in `$analysis` is
  already on disk. The backend seeds it on meeting load, on a successful
  manual save, and with the fresh-run autosave outcome (so auto-save-on
  with an unsaved transcript honestly reads unsaved). A workspace clear resets
  it to `false`; a refresh keeps the previous result's saved flag until success.
  The Summary actions row disables with a **Saved** label on `true`.
- `analysis_job` (bool) / `analysisJobRunning`: whether a summary job is
  running anywhere, independent of `analysis_state` — `load_meeting`
  re-points that state at the opened meeting, which must not make a
  background summary invisible. With it the sidebar chip upholds the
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
  until its durable segment arrives.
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
  `local_setup` mirrors the consent-dialog job (`idle` / `running` /
  `cancelled` / `error` / `complete`) and `prompt_on_start` opens it
  exactly when an installed build has not recorded a first-run choice.
- `meeting_context` carries `{meeting_glossary, them_name, meeting_title,
  loaded, mode}` — the sidebar distinguishes pending context for the next
  recording (`loaded` false) from editing the open saved meeting
  (prefilled, persisted straight into it). The bridge also records the
  pushed `meeting_title`/`them_name` into `meetingTitlePushed` /
  `themNamePushed`, and `RightSidebar` suppresses its `set_meeting_title` /
  `set_them_name` echo for a value that equals that reference
  (BUG-001a: a backend-authored empty value — a cancel-restore boundary —
  echoed back would erase the stored title/name of the open meeting; only
  user-authored changes are sent). The reference stays honest in both
  directions: a successful send records the backend-acknowledged value as
  the new reference (so a later user revert to it is correctly recognized
  as already saved), and a suppressed value cancels the pending debounced
  send of an intermediate keystroke (the field has moved past it).
  `exit_confirm` opens the
  exit-confirm modal while analysis or Q&A runs.
- `interview_session` replaces the whole `interviewSession` store
  (`lib/interview.js:normalizeInterviewSnapshot` accepts the direct
  snapshot or the `{ok, session}` wrapper; unknown states fall back to
  `idle`). `interview_delta` (`{session_id, job_id, draft}`) only fills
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
interview preparation (`interview_enabled`, `interview_profile` with
`cv_text`/`position`/`instructions`/`language`) and the full
`interview_session` snapshot (direct snapshot or `{ok, session}`
wrapper); the fixed
public `contact` payload; `transcript_is_draft`; `first_run_offer`
(`"fresh"` / `"stuck"` / `null`, mapped by `bridge.applyFirstRunOffer`
onto `guideState`); `glossary_templates`; `settings.recent_questions`; and
the pending `themName` / `meetingTitle`. A `them_name` that is literally
`them`/`me` is the frozen role token for "no name was set" (see
`diarize/assign.py`): the bridge sanitizes it for the sidebar field
(`sanitizeRoleName`) so the placeholder shows, while transcripts keep the
role token as the visible label by design.

User-facing events (`status`, `warn`, `error`, `capture_warning`) and
method-error returns (`{"ok": False, "error": ...}`) carry
**locale-agnostic payloads** `{"key": "<i18n key>", "params": {...}}`;
persistent state retains the raw payload and components unwrap it through
`$msg` only while rendering, so already-visible messages follow a locale
switch immediately. Raw string payloads (dev API / legacy) pass through
untouched. The backend never performs translation.

## `frontend/` structure

### `src/App.svelte`

Layout shell: `TopBar` + flex `layout` (`Sidebar` + `content` +
`RightSidebar`) + the dialogs + the single global `Toasts` layer above
modal dialogs. A skip-to-content button is the document's first tab
stop — off-screen until focused, then a real pill; it is a button (not
an anchor) so its handler never touches `location.hash`, which carries
the boot theme/locale fragment, and it focuses the programmatically
focusable `main`. Every view owns an `h2` (History and the meeting
workspace render their own; the recorder's is screen-reader-only via
`recorder.ariaRecord`). The Space-bar start/stop shortcut is suppressed while the
first-run guide is open. Switching `view` replays the shared `.mount-fade`
quiet entrance (killed by `motion-off` and `prefers-reduced-motion`).

### `src/lib/` modules

- `bridge.js` — wraps `window.pywebview.api`: the `poll()` loop and event
  dispatch into stores; `showToast(message, kind, target)` (the
  banner with four seconds of unpaused reading time; `error`/`warn` also record into the session message
  log via `pushMessage`; `target` = `{view, meetingTab}` jump for the
  log); theme/style/motion/locale application; startup waits for the real
  `pywebviewready` event before reading initial settings. The fake browser
  API exists only behind Vite's compile-time `DEV` flag, so it never ships
  in production bundles.
- `feedback.js` — independent polite/urgent announcement queues, latest pending
  stage per operation channel, locale-at-delivery translation, and pauseable
  toast lifetime (independent pointer/focus reasons). Bridge events announce
  coarse state changes, not token/clock/byte ticks; terminal summary/Q&A statuses
  distinguish actual completion from replaying a saved meeting. Inline errors
  remain readable but do not repeat the shared alert. No focus is moved by speech.
- `i18n/` — **single source of truth** for all UI text: `index.js` (public
  API: `messages`, `UI_LANGUAGES`, `translate`, `translatePlural`,
  `translateMsg`), `interpolate.js` (`{{param}}`, numeric `{{#if n > 1}}`,
  and plain truthiness `{{#if param}}`), `plural.js` (locale plural rules;
  East Asian, Indonesian, Vietnamese → `other`), and one flat key-value
  dictionary per locale under `locales/`. Feature-scoped blocks
  (`nemotron-feature.js`, `native-feature.js`, `messages-feature.js`,
  `live-feature.js`, `glossary-feature.js`, …) spread into all 15 locale
  dictionaries so a feature's cross-locale contract stays reviewable in
  one file (`interview-feature.js` spreads the whole interview contract
  into all 15 dictionaries). Adding a language = a dictionary + a plural rule +
  `UI_LANGUAGES` + the matching backend `config.UI_LANGUAGES` entry.
- `i18n.svelte.js` — reactive wrapper: the `locale` writable store and the
  `$t` / `$nt` / `$msg` derived translators (imperative modules use
  `tNow` / `msgNow`), initialized from `get_initial_state().ui_language`
  and updated by `api.set_ui_language`.
- `store.js` — the writable stores (`settings`, `status`, `transcript`,
  `level`, `channelHealth`, `captureWarning`, `recState`,
  `recordingElapsed`, `transcriptionState`, `hasWav`, `hasTranscript`,
  `transcriptDraft`, `transcriptSaveState`, `analysis`, `analysisSaved`,
`analysisJobRunning`, `analysisState`,
  `analysisError`, `analysisProgress`, `analysisPhase`,
  `transcriptionProgress`, `storage`, `meetings`, `currentMeeting`,
  `questionState`, `questionError`, `questionProgress`, `questionHistory`,
  `meetingTab`, `transcriptFocus`, `view`, `fullscreen`, `settingsOpen`,
  `liveTranscript`, `liveUnstable`, `liveLag` / `liveLagKnown`,
  `modelsState`, `modelDownload`, `localSetup`, `localSetupDialog`,
  `glossaryTemplates`, `themName`, `guideState`, `micTestLevel`, the
  ephemeral `meetingGlossary`, …); the `displayDuration` derived store
  (the open meeting's duration when one exists, else the capture timer);
  the durable message log (`messages` newest-first, `messagesUnread`,
  `messagesOpen`, `MESSAGE_LIMIT`, `pushMessage` / `markMessagesRead` /
  `clearMessages` — deliberately survives `resetRecordingUi`, so a new
  recording never discards an unread warning); and `resetRecordingUi()`
  (the explicit **New recording** reset: clears timer, levels, warning,
  transcript, analysis/Q&A, save flags, and the current-meeting identity
  plus the ephemeral meeting glossary and them name — persisted history
  and source files are not deleted; `bridge.js` mirrors `meetingGlossary`
  edits and resets to the backend via `set_meeting_glossary`). An
  unsaved interview session (`save_error`) survives this reset — wiping
  it would discard the in-memory session the SaveRetry action still has
  to persist; the authoritative Start clear (bridge `state: recording`)
  owns the fresh-session reset, and a running interview job blocks the
  reset like any other worker. Interview stores add
  `getInterviewRevision` / `bumpInterviewRevision`: the authoritative
  `interview_session` event, the accepted-Start clear, the `meeting_loaded`
  clear, an explicit clean recording reset, and init hydration bump the revision, so an older API reply that
  captured a prior revision is dropped instead of restoring a stale view.
- `interview.js` — the interview scenario's pure contract next to thin
  API wrappers (`setInterviewProfile`, `refreshInterviewSession`,
  `askInterviewAnswer`, `retryInterviewAnswer`, `cancelInterviewAnswer`,
  `saveInterviewSession`, `resetManualEdit`), so Node tests drive it
  without a window: `INTERVIEW_LIMITS` (cv 40000 / position 2000 /
  instructions 4000 / question 4000, mirrored from the backend —
  over-limit rejected, never clipped), `validateProfile`,
  `normalizeInterviewSnapshot` (history REPLACED wholesale, never
  appended), `matchInterviewDelta` / `matchInterviewQuestion` (session+job
  epoch guards: a delta never revives a cancelled task, a question event
  never touches the manual edit), `effectiveQuestion` (legacy preview helper:
  manual text or `session.question`; the ordinary request sends `""`),
  `resetManualEdit` (drops the correction to
  `null`: blank closed editor, conversation mode again),
  `latestThemBlock` (readiness / empty-state fallback with the backend's
  15 s-gap rule: committed `them` text owns Get readiness, never the
  editable manual value), `applyReply` revision guard (a reply that captured an
  older `getInterviewRevision` is dropped once an authoritative event,
  accepted-Start clear, meeting restore, clean recording reset, or hydration bumped it; the
  settings mirror still applies on successful profile saves) with one
  shared in-flight job promise (double Get/Retry admits one job; Cancel
  always passes through), `interviewVisible` (a merely toggled-on scenario stays
  hidden until the recording produces something to show),
  `interviewConfigLocked` (scenario toggle locked while capture/save/
  transcription/batch runs), `interviewReadiness` (Nemotron engine, else
  `{reason: 'engine'}` and the row hides; then `call` + live on). Stores: `interviewSession` (full
  snapshot), `interviewEdit` (`null` = conversation mode, a
  string = the explicit manual clarification, blank until typed), `interviewPending` (local admission
  guard: profile save / job admission in flight). The DEV browser mock in
  `bridge.js` (`set_interview_profile`, `ask/retry/cancel/save`,
  `__interview_demo` strip) is synthetic-data only and never a
  production fallback.
- `recorder.js` — recording-control wrappers (`start` / `stop` /
  `retrySave` / `pause` / `transcribe` / `save` / `analyze` /
  `saveAnalysis` / `askQuestion` / `askLiveQuestion`; the ask wrappers fold
  the returned `recent_questions` ring into the settings store). `start` /
  `stop` take an explicit origin (`'mouse'` / `'keyboard'` / `'hotkey'`)
  for the once-per-session hotkey-hint toasts (retired for good the first
  time the user acts from the keyboard). Concurrent button, Space-key, and
  hotkey starts share one in-flight bridge promise; the backend
  independently rejects concurrent admission. Save reports `saved` only
  after the bridge confirms both output files. A retryable source-write
  failure moves to `save_error`; `retrySave` calls `stop_recording` again
  without resuming capture, and start/import/reset/navigation guards
  include that state so nothing can replace the backend-owned RAM session.
  Elapsed time comes from backend `timer` events — frozen when capture
  closes, reset only by a new Start or the explicit reset.
- `speaker.js` — pure speaker resolver: a custom `speaker_name` wins;
  Room/import `speaker_id` values fall back to localized `Speaker N`;
  Call segments keep the live `meName` / `themName` fallback. Internal
  role keys are never renamed.
- `format.js` — `_hhmmss`, `recordingReadout` (floors while capturing and
  rounds after, so the readout and the sidebar duration never differ by a
  second), `formatDateTime`, `formatDuration`, `displayModel`
  (human-friendly model name with `fallbackKey`), `mask`, and the
  locale-number helpers: `formatBytes(value, translate, activeLocale)`
  keeps the binary KiB/MiB/GiB units and the historical precision (2/1/0
  digits) while the digits follow the interface language;
  `formatUsd(value, activeLocale)` renders provider cost as USD — never
  converted — with three decimals below a cent and two otherwise;
  `formatCompactThousands` localizes the "12.3k" token bucket;
  `localeLower(text, activeLocale)` folds search text with the interface
  locale (query and haystack both, so Turkish "İlk" matches "ilk").
- `clipboard.js` — `buildTranscriptText(segments, {withTimestamp})` (the
  one `speaker: text` / `[HH:MM:SS] speaker: text` assembly) and
  `copyText` (clipboard write with a hidden-textarea fallback: the
  helper textarea is `aria-hidden` and never tabbable, and the caller's
  focus is restored after the copy — `select()` moves focus in
  Chromium, which a modal caller must not lose).
- `meeting.js` — timestamp normalization + navigation from a summary item
  or Q&A evidence back to the highlighted transcript segment.
- `audio.js` — player helpers: `seekRequest` / `requestAudioSeek`
  (a fresh request object per call, so seeking twice to the same second
  still fires), the shared playback clock `playbackPosition` (published by
  the player on every timeupdate/scrub/seek/reset so other views can mark
  where playback stands) and `formatPlaybackTime`.
- `calendar.js` — pure history helpers: `meetingDay` / `meetingsByDay`
  heat counts, Monday-start `monthGrid`, fixed month-independent
  `dayHeat` buckets, localized `weekdayLabels` (narrow glyphs with a
  `short` fallback when the seven collide) / `monthLabel` / `dateLabel`;
  the rolling recency filter `periodStartKey` / `meetingInPeriod`
  (`week`/`month`/`quarter` = the last 7/30/90 local days, undated
  records pass only `all`); and the grouped-list partition
  `meetingRecencyBucket` / `meetingRecencyGroups` (Today / Yesterday /
  This week / This month / Earlier, first matching bucket wins, undated →
  Earlier).
- `transcription.js` — `decodeTranscriptionProgress` (phase + one global
  percent from the backend's per-phase 1000-unit pairs — the bar spans all
  phases, so multi-track runs never spike to 100% per track),
  `transcriptionLabelKey` (stage i18n keys), `transcriptionModelLabel`
  (provenance chip labels like `WhisperX · large-v3-turbo` or
  `Parakeet TDT 0.6B v3 · Q5`; derives the engine from `method` /
  `model_id` for meetings saved before provenance existed, `''` when
  nothing can be named), and `effectivePostStopChoice`.
- `transcription-presentation.js` — one post-capture session per actual worker,
  including optimistic single-file admission and a separate session per current
  batch file. Its seed, elapsed-clock origin and decorative transport position
  survive workspace remounts, locale/theme changes and resize. Live capture and
  source saving do not start this clock. Shared predicates decide when the
  main scene owns the sidebar's progress feedback.
- `tape-mechanics.js` — pure cassette geometry and an unbounded transport cycle.
  A single Archimedean ribbon conserves material across both packs and the
  exposed span; the capstan controls transport, with coherent reel rotation,
  acceleration/braking and ordered cassette exchange (fling out, decelerating
  seat with one bounded settle rebound before the pinch closes). Three seeded
  constructions share the same drive socket. This clock never estimates job
  progress. `rotationFade` turns per-paint rotation into an honest motion blur:
  periodic details that would alias (read as false slow/reverse spin) fade to
  ghosts right at their aliasing threshold.
- `tape-deck.js` — the SVG action rendering two cassette bodies (current/incoming),
  continuous film, moving guides and fixed deck hardware. Ejection carries the
  complete ribbon out with its casing. Localized engraving wraps at a fixed type
  size. A geometry world bounded at 660 px scales the complete mechanism and
  engraving together in wider presentations. Instance-specific gradient IDs
  avoid collisions. The capstan/pinch turning basis accumulates across cycles
  so no exchange teleports their rotation; the read head follows the pinch arm
  with a short mechanical lag. Material-anchored texture (fine grain plus two
  long-period sheen bands wider than the per-paint tape advance) makes the
  ribbon flow readable without strobing. At most 30 paints/s;
  hidden panes/documents, zero-width scenes, OS reduced motion, Animations off
  and non-recognition stages park the loop. Unmount removes all observers,
  listeners and frames; returning never catches up for hidden time.
- `analysisPhases.js` — the pure phase reducer behind the Summary loading
  card: canonical `PHASES` order, `visiblePhases` (merge only for
  multi-part), `createPhaseState` (stamps `startedAt`, the clock origin the
  card resumes from after a workspace remount), and `applyPhaseEvent`
  (folds one `analysis_phase` payload per the contract above; unknown
  values are ignored for forward compatibility).
- `analysis-providers.js` — `ANALYSIS_PROVIDERS`, the one provider list
  for the AI-models section (product labels untranslated by design so
  surfaces cannot drift).
- `summary-connections.js` — SVG connection geometry and the scene action:
  both endpoints and curve tangents follow the cards' and sheet's actual
  transform matrices. Six paths and their signal overlays update in the same
  animation frame as CSS motion, without Svelte state writes. The frame loop
  stops on unmount, document/scene hiding, OS reduced motion and app Animations
  off; static phase changes and returning to the pane refresh its connections.
- `models-view.js` — the one store-free module deciding what a model is
  called and how models are grouped (Models tab, history chips, and
  sidebar builders all import from here): `quantShort` /
  `quantFromModelId`, `nativeNameFromId` / `nativeModelLabel`,
  `nemotronModelLabel`, `languageSummary`, `modelFamilies`,
  `familyForModel` / `familyDefaultQuant`, `computeView` (resolved device,
  adapter, VRAM, Call/Room/Online availability — Room/Online need CUDA),
  `recommendQuant` (the largest quant whose working set — download size ×
  a 1.25 residency factor — fits the detected VRAM; null without a VRAM
  reading, on CPU, or when nothing fits), `filterMatches` /
  `filterFamilies`, and `missingRequirements` (the attention card's
  reasons as i18n keys with jump targets).
- `local-models.js` — the model-selection flow: pure option builders for
  the sidebar's grouped dropdown (`whisperModelOptions`,
  `liveModelOptions`, `nativeModelOptions`, `groqModelOptions` — streaming
  and offline catalogs never leak across groups; `modelEngineFor`,
  `singleLanguageBadge`); `selectTranscriptionModel` (the one async pick:
  localized name/size-aware confirmation for a missing model → atomic
  `set_engine(engine, model)` → `mergeEngineSelection` merges the coupled
  `local_engine`/live fields and remembers `native_model` → explicit
  `download_model` / `download_live_model` after consent → rollback on
  failure); `selectWhisperModel` / `offerActiveWhisperDownload` /
  `whisperModelEntry` for the recorder's direct missing-Whisper offer and
  the guide's promised size; `modelDownloadRelevant` (a download/prewarm
  blocks recording/final passes only when it belongs to the selected
  engine/mode, so Groq/Call records at once while a local model warms);
  `modelSelectionLocked` (a running download locks the Model picker, a
  prewarm never does — the backend re-warms the newly chosen size when the
  current load lands);
  `modelCapabilityReadiness` (the Settings status strip);
  `improveOptions` / `defaultImproveChoice` / `improveChoiceCapabilities`
  (a Nemotron Improve choice disables glossary and diarization, a native
  choice disables the glossary only).
- `glossary.js` — `normalizeGlossary` (trim, whitespace collapse, caps,
  case-insensitive dedupe — the stored value always matches the backend)
  with the limits mirrored from `transcribe/glossary.py` (`MAX_TERMS`
  250, `MAX_TERM_CHARS`, `MAX_VARIANTS`, `MAX_PROMPT_CHARS` 1024);
  structured-template helpers (`normalizeTemplateEntries`,
  `templateCanonicalTerms`, `mergeTemplateTerms`, `flattenTemplateEntries`
  / `flattenAllTerms` skipping flag-excluded entries, `entryExcluded`);
  the pure editor transforms behind `GlossaryEditor`
  (`filterGlossaryEntries`, `addGlossaryEntry`, `setGlossaryEntry`,
  `removeGlossaryEntry`, `moveGlossaryEntry` — position is prompt
  priority —, `toggleGlossaryPrompt`); `glossaryBudget` (the counter's
  backend-mirroring readout: `promptChars`, `included` / `excluded` term
  lists, the simulated prompt, per-term `boundaries`) with
  `entryOutOfBudget`; `draftIsDirty`; and `glossaryAutoApplyVisible`
  (the auto-apply card renders only for the current meeting stem with no
  pass running and at least one reported replacement).
- `guide.js` — the pure first-run step machine (`GUIDE_STEPS`: `mic` →
  `path` → `personalize`; `nextStep`; `canAdvance` gates mic on `micSeen`
  and path on `pathReady` — personalize never gates) plus the
  hardware-matched local-card facts (`guideLocalCardKind`: whisper on
  NVIDIA, nemotron otherwise; `guideNemotronQuant` keeps an
  already-downloaded quant).
- `confirm.js` — the programmatic themed confirm (`confirmDialog(options)`
  stores a request and returns a promise; the global `ConfirmHost`
  renders and settles it — see `src/components/ConfirmHost.svelte`).
- `motion.js` — `motionReduced()`: the reactive combination of
  `prefers-reduced-motion` and the persisted `settings.animations`
  preference.
- `fullscreen.js` — the pure keyboard gate behind the title-bar toggle:
  F11 toggles (even with a dialog open); Escape leaves full screen only
  while no dialog owns the key.
- `sound.js` — completion sounds synthesized with Web Audio (no assets):
  `SOUND_MOTIFS` (three distinct short variants per event, keys
  `SOUND_VARIANTS` 1..3; `normalizeVariant` / `resolveMotif` fall back to
  variant 1 for anything else), `shouldPlaySound` (the pure gate: master
  switch, per-event flag, window focus, non-zero volume),
  `soundEventForBridgeEvent` (maps only real completions: `analysis_done`
  with a payload, `done` without `finalizing`, `question_done` /
  `live_question_done`), and `createSoundPlayer` (injectable
  `AudioContext` factory / focus probe / clock; lazily creates and
  resumes the context, selects the persisted `sound_<event>_variant`,
  enforces a 2 s cooldown so simultaneous jobs produce one signal, and
  exposes `preview` for the settings ▶ buttons — bypassing switches,
  focus, and cooldown while still honoring the volume). The bridge holds
  one shared player, calls it at the top of `applyEvent`, and exports
  `previewCompletionSound(kind, variant)`.
- `focus-trap.js` — the shared modal stack: available/tabbable controls,
  radio-group order, initial focus, topmost Escape, background `inert`, and
  restoration. A mutation observer keeps focus inside when a control is
  removed, hidden or disabled; a modal with no available controls owns focus.
  `subscribeModal` moves global feedback into the active dialog before its
  background becomes inert, then restores it through the nested lifecycle.
- `popup.js` — shared viewport placement for Dropdown and transcript actions:
  flips above the trigger, clamps width/height to the viewport, tracks resize
  and scrolling. Native manual popovers preserve DOM/AT ancestry while escaping
  clipping; older runtimes fall back to a portal in the owning modal layer
  (with `aria-owns`) or body.
- `shortcuts.js`, `settings-nav.js`, `talktime.js` — the pure
  `spaceShortcutAllowed` gate (any open modal, text field, contenteditable or
  native interactive control owns Space, including its icon descendants);
  the Settings nav row order; Participation analytics (pure, frontend-only).

### `src/components/`

**Shell and navigation**

- `TopBar.svelte` — frameless title bar: the app identity (title, version),
  the persistent update badge, the message-log
  chip (shown once the log is non-empty; opens `MessagesDialog`), native
  drag / minimize / × (× hides to tray; it never stops work), and the
  full-screen toggle (F11; Escape leaves full screen while no dialog owns
  the key; the state persists as `window_fullscreen`). The tally
  lamp renders only while a session is actually live — and only outside the
  recorder view, where the central transport is the single recording signal
  (on the recorder screen the tally and the sidebar recording plate would be
  duplicate announcements of the same state).
- `Sidebar.svelte` — nav + mode/language and mic/loopback selectors (all
  themed `Dropdown`s, an explicit Auto system-output option; the mode rows
  use short `mode.*` labels and a «!» hint from `mode.*.hint`) + the
  source-audio storage gauge (hue interpolates indigo → amber → red
  toward the 5 GiB warning, one border pulse over it; confirmed cleanup).
  Transcription selection is one flow: the **Type** segment (`.type-seg`,
  Local/Cloud) + a single grouped **Model** dropdown; every pick goes
  through `selectTranscriptionModel` → `set_engine`. A missing model
  shows a download arrow (inline spinner + percent while downloading), a
  single-language model carries a short badge, a missing local pick asks
  the localized name/size-aware confirmation, and only a missing
  Room/pyannote bundle opens Settings via `desiredSettingsSection`.
  `needs_local_setup` responses keep the previous selection and open the
  consent dialog — no silent auto-download path. The selector lock uses
  `modelSelectionLocked`: a running download locks the picker, while a
  model prewarm does not, so the user can switch models while one is still
  loading into memory (the backend warms the new pick after the current
  load lands). A running summary/Q&A does not lock the Type, Model, or
  language selectors either — the pick only shapes the NEXT transcription
  and the job snapshots its provider/model/key at admission; mode, devices,
  and Settings keep the full lock (`selectionLocked` vs `locked`).
  Nemotron/native engines carry their own hints
  and Model groups; the live section shows Off | By chunks for
  Whisper/Groq, states always-on for Nemotron, and final-only for native.
  Room/Online options are disabled with a hint when the runtime is the
  CPU variant. Scrolls on the shared 6px hairline rail.
- `RightSidebar.svelte` — the **Meeting details** block (meeting-title
  input and, in Call mode, the interlocutor input; editable while idle /
  recording / paused, hidden during saving, `save_error`, and the final
  transcription pass; for an open saved meeting the fields edit that
  meeting with debounced persistence and restore the backend value on
  write failure) + the single context **stage panel** (one card whose
  body cross-fades idle → recording → paused → saving → save-error →
  model download → download error → prewarm → transcribing (+ Cancel) →
  error → result passport → source-ready; `modelDownload`/`modelPrewarm`
  stages are `modelDownloadRelevant`-gated; on the recorder view the
  recording/paused branch hides entirely — the central transport already
  shows it and the branch has no actions; the transcribing branch also hides
  while `TranscriptionProgress` is visible on Recorder or the active Transcript
  tab. Other tabs retain the sidebar progress/Cancel fallback; download failures,
  prewarm, source-save errors and result passports keep their existing owners)
  + the per-channel download
  plates (see the styling note below: one running plate per channel, plus
  a live-failure plate with Retry, all muted while Settings is open; a
  running plate is text + percent + bar, no spinner, and an unknown total
  renders the shared indeterminate shimmer without a fake 0%) + the
  compact source-audio
  player (`AudioPlayer.svelte`, fed by `get_meeting_audio`; the Call
  me/them tracks play in sync; hidden once the audio is gone; the scrub
  slider announces its position as human time through
  `aria-valuetext={formatPlaybackTime(current)}`) + the
  background-job chip: the summary chip and the question chip both appear
  only once the user is actually away from their tab (the workspace is the
  active view AND the tab is selected) — except that a summary job running
  for another meeting keeps its chip even on the Summary tab, whose phase
  card covers only its own meeting's run (`analysis_job` signal). Each
  running chip is text + a progress bar only (no spinner icon): determinate
  at the backend ratio with the percent kept in the text, the shared
  indeterminate shimmer while a single-request job has no meaningful
  percent. An
  answer landing unseen turns the
  question chip into an
  **answer ready** jump that reopens the meeting on the Questions tab.
  Recording transport lives ONLY in `Recorder.svelte`; a completed
  transcript can be saved while analysis/Q&A runs.

**Recorder and workspace**

- `Recorder.svelte` — the tape-transport record button: a dark standby
  lens (amber dot idle) and a red transport while capturing; one rAF loop
  drives the capstan arc and the level ring from a low-pass-filtered mic
  level; the engraved dial spools up on hover and the tick ring is an
  ambient attention meter; the mechanical latch snap and all decorative
  motion are disabled under `prefers-reduced-motion`, and the loop parks
  entirely while idle under reduced motion. **Red strictly means
  capturing** — prewarm keeps the standby lens with a spinner; post-Stop and
  single-file processing replace that transport with `TranscriptionProgress`.
  The old dial loop parks while the cassette scene owns the screen. Batch
  processing shows the same scene for the current file, with cancellation owned
  by the existing queue card. The button is disabled (with loader) only
  while a `modelDownloadRelevant` download/prewarm runs. A source-save
  failure replaces the lens with retry and mounts the `status.saveError`
  alert; it never relights the recording controls. While live
  transcription is active the centered UI collapses into a compact top
  transport and the `LivePanel` drawer fills the rest. With the interview
  scenario on, transcript and `InterviewPanel` sit in a bounded
  `.interview-live-row` grid (`auto-fit, minmax(min(100%, 340px), 1fr)`)
  inside `recorder.live` (`flex: 1 1 0`, `min-height: 0`,
  `overflow: hidden`, implicit rows `minmax(0, 1fr)`): wide panes side by
  side; narrow panes stack, and a Recorder `inline-size` container query
  at `width < 692px` sets the stacked rows to `minmax(0, 1fr)
  minmax(0, 2fr)` so the answer pane takes 2/3 of the available stacked
  height; the row itself never
  scrolls, each pane's list/body scrolls on its own, and live-off keeps its
  natural height. Idle state: one shared center-column width
  (`min(480px, 86%)`) across the interview card, the per-meeting glossary
  row (quick add, Edit → `GlossaryHubDialog` meeting
  mode, shared counter), and the **Transcribe audio files** action (single or
  multi-select picker; an inline card with the optional "Separate
  speakers" toggle — shown only when diarization is available; the chosen
  file is copied into `recordings/` as `import_<unix_ts>_me.<ext>` so
  retry/save/cleanup match the normal flow; the batch card adds per-file
  progress, Stop, and an Open link per saved result); the Room/Online
  preflight **Maximum speakers** selector (Auto or 2–10, frozen into the
  recording at start from button, Space-key, and hotkey alike) joins the
  same column.
- `LivePanel.svelte` — the live drawer over the Recorder: the accumulating
  me/them transcript (labels resolved against the `liveThemName` snapshot
  frozen at recording start — a name typed mid-call never rewrites shown
  lines), auto-follow that pauses when the user scrolls up and resumes at
  the bottom, dimmed `aria-hidden` streaming tails from `liveUnstable`, a
  header copy button, and the continuous lag readout (warning tone past
  5 s). Auto-follow takes the scroll intent synchronously — `wheel`-up and a
  scrollbar/touch `pointerdown` flip `following` off before the async scroll
  event and the next `afterUpdate` could re-pin the list, so manual
  scrolling works while lines keep arriving. The composer is the Questions
  recipe (a bordered footer holding a rounded `focus-halo` field, so the
  halo is never sliced by the drawer's `overflow: hidden`; both the
  Questions and live composers carry `aria-label` from their placeholder
  key, so the name survives typing); the retired
  draft note is gone. A failed live question renders a `notice danger`
  card in the thread with Retry (re-asks the last submitted question).
  The transcript/lag/clock are not a live region; the bridge announces job
  changes and Q&A errors through global feedback. Real processed-part counts
  expose a named progressbar, without repeatedly speaking the transcript.
  Rendered only while `liveActive`, in normal flex flow; no
  separate recording indicator. Mounted by `Recorder.svelte`. While the
  interview scenario is enabled the ordinary drawer composer is replaced
  by the one-click interview answer flow (`InterviewPanel` below).
- `InterviewSetup.svelte` — the compact scenario card on the idle
  recorder: one row with the Interview toggle on the left and the
  always-visible **Prepare…** button on the right (opens the preparation
  dialog: CV /
  position / answer preferences / response language, explicit Save —
  never autosaved per keystroke; a failed save keeps the draft). The next
  preparation draft always starts from the saved settings profile
  (`$settings.interview_profile`), never from an old archived frozen
  session profile. Toggling
  never mutates mode, live transcription, provider, engine, or downloads.
  Readiness is computed live (`interviewReadiness`: Nemotron engine — on
  any other engine the whole row hides, no notice — plus Call mode and
  live transcription, each with its own hint and a jump to transcription
  settings); the scenario switch locks while capture/save/transcription/
  batch runs. All strings in all 15 locales.
- `InterviewPanel.svelte` — the one-click answer, the first-person
  suggestion, and the suggestion history. Live on the recorder in the
  bounded `.interview-live-row` grid next to the transcript (wide panes
  adjacent; narrow panes stack with the answer taking 2/3 of the
  available stacked height via the Recorder `width < 692px` container
  query `minmax(0, 1fr) minmax(0, 2fr)` on `.with-interview` rows only;
  ordinary live recording keeps a single full-height transcript pane; answer more
  prominent than details). Exactly one default primary action lives in
  `.interview-controls` (`flex: 0 0 auto`, non-shrinking) outside the
  `.interview-body` scroller: Get answer / Cancel share one stable
  `.ask-slot`, plus the short transcript hint and the optional
  clarification. The clarification is a blank closed
  `details.manual-block` titled Clarify the question (optional) —
  never auto-filled from speech; empty/whitespace falls back to
  conversation mode; only typed text is an override. Scroll ownership is per-pane: the `LivePanel`
  `.live-list` and the `InterviewPanel` `.interview-body` scroll
  independently, headers never shrink (`flex-shrink: 0`, body `flex: 1`),
  and the row itself does not scroll; read-only (`readonly`) in the workspace Interview
  tab after Stop / history restore (that tab exists only while the
  session owns history). The typed clarification survives snapshots,
  transcript lines, errors, closing the details, and remount; "Use conversation" shows
  only while a manual edit exists and resets the store to `null`
  (blank/closed editor, conversation mode again). Get answer readiness
  follows committed interviewer speech (`session.question`, falling back
  to `latestThemBlock`) or a typed manual override — empty is refused
  only with neither; over-4 000-char manual input blocks with an error
  that stays visible even when the details block is closed, while a long
  automatic turn never blocks; empty/whitespace manual text sends `""`;
  double press admits one job; error cards are local with Retry reusing
  the frozen snapshot; a sidecar-save failure renders its own SaveRetry
  card distinct from provider errors, and SaveRetry stays available in
  the read-only view too (the RAM session survives there). The saved draft
  is labelled with the frozen `submitted_question` while the automatic
  choice already advances to the next turn. History rows use a stable key
  with the backend-order index (`id/question@index`), so duplicate or
  missing ids can never break the list; answers carry the real
  provider usage/cost footer. After Stop the panel turns
  read-only even on the recorder (only a live session accepts jobs).
  Streaming fills the draft without resetting scroll or text selection;
  job changes and errors announce through global feedback. All 15 locales
  carry `transcriptHint` / `manualQuestion` / `manualHint` plus the
  updated placeholder / wait / useLatest copy; both themes/styles. A DEV-only demo strip
  (`INTERVIEW_DEMO_STRIP`, Vite dev only) drives the empty / running /
  delta / error / ready / cancel / retry / save-fail states against the
  synthetic browser mock — never shipped, never a production fallback.
- `HistoryView.svelte` — searchable, newest-first ledger: text/date
  search with the shared `focus-halo` wrapper, provenance chips (`transcriptionModelLabel`, omitted without
  provenance), excerpt and badges, copy/rename/delete revealed on row
  hover or keyboard focus, themed `ConfirmDialog` for rename (prompt) and
  delete (danger). Each row is a plain card: one native **open** button
  (named `aria-labelledby` the title-or-date heading, metadata and excerpt
  via `aria-describedby`, disabled while busy/opening so Enter/Space are
  platform-native and fire exactly once) with copy/rename/delete as
  SIBLING icon buttons — never nested interactives. The calendar panel and the rolling recency segment
  compose with the text search as AND; every entry into the view starts
  on `week` (the view remounts per `{#key $view}`), so a long history
  renders in full only when the user picks «Всё»; a picked calendar day
  outside the window, or a search that would truncate, widens the window
  back to «Всё» instead of dead-ending or silently dropping matches.
  Rows group under mono
  silk-screen recency heads (with counts) that scroll in flow —
  deliberately not sticky, so a bordered card is never sliced at a group
  boundary. Copy loads and formats the full transcript in Python (no
  large bridge payload); malformed files are omitted without breaking
  the list.
- `MeetingsCalendar.svelte` — the month heat plate: fixed
  month-independent buckets, a warm digit plus a faint same-hue tint,
  Monday-start grid, localized labels, month navigation, `.mount-fade`
  on month change. APG day grid (`grid`/`row`/`gridcell` with a button
  per day, `aria-selected` on the selected cell and `aria-current="date"`
  on today): one roving tab stop (selected day, else today, else the
  1st), Arrow keys step a day/week and Home/End jump to the week's
  edges — crossing a month edge switches the month and refocuses the
  same date in the remounted grid, while the nav buttons keep focus on
  themselves and the month heading is `aria-live` so the switch is
  announced. "Today" follows the wall clock (`watchTodayKey`: refreshed
  at each local midnight and on visibility return; cleaned up on
  unmount) instead of freezing at the mount-time key.
- `MeetingWorkspace.svelte` — the persistent tab shell (transcript /
  summary / questions / participation). Tabs follow the APG pattern:
  tab↔panel ids are wired through `aria-controls`/`aria-labelledby`, one
  roving tab stop, and Arrow/Home/End move focus with automatic
  activation (every pane stays mounted, so switching never loses
  scroll/search/selection; hidden panes are `display:none` and out of the
  focus/AT tree). Readiness is the label color, not
  a badge — the row never shifts; the participation tab turns ready once
  the transcript carries any speaker separation. Markdown export includes the current
  generated analysis even before its separate save (the one-file
  `.export.md`); the actions also open the results folder containing it.
- `TranscriptView.svelte` — the transcript view: search, copy, native
  text selection, the unified Room/import speaker-naming editor (every
  detected `speaker_id` as localized `Speaker N` with sample turn and
  custom name; one field + an explicit whole-transcript warning when
  diarization is absent), the persistent `transcriptionWarning`, draft
  badge and live-draft banners, timestamp seek: every `[HH:MM:SS]` chip
  is a native button (Enter/Space, one `requestAudioSeek` per
  activation; disabled without source audio) → player seek
  (only while source audio exists), speaker colors keyed off the stable
  role while the displayed name follows `speakerLabel`, decision/task
  segment accents, the glossary-template apply preview with one-level
  Undo, the `glossary_auto_applied` card (per-term counts, same Undo),
  and the provenance tiers: `quality=quick` explains and offers
  **Improve** (on Nemotron: **Decode offline** while source audio
  exists), `quality=final` is explained at the moment of decision inside
  `ImproveTranscriptDialog` (`improve.finalDraftHint`) with no persistent
  card, and improved is head-row only. Controls disable during
  recording/transcription/save and while analysis or Q&A runs. More actions
  is a disclosure (`aria-expanded`/`aria-controls`) containing a named group
  of ordinary buttons: Tab navigation, Escape/outside dismissal, viewport
  placement via `popup.js`. Opening a picker restores its trigger first, so
  closing the picker returns to More actions.
- `SummaryView.svelte` — empty / loading / ready states. Empty: title +
  description + one icon-free action row (the **Reasoning: on/off**
  toggle persisting `analysis_reasoning`, and Create). Loading: the live
  `SummaryProgress` scene (described below), with a stable **Cancel** button
  (backend frees the slot at once and emits `analysis_state=idle` + cancellation
  status). Ready: one continuous
  document with inline timestamp links; the focus panel (`Expandable`)
  with sections/emphasis/instructions saved via
  `set_analysis_focus_default`; the footer shows the human-friendly model
  name and, when the pipeline reported it, the real token usage and cost,
  plus a chip naming the Custom API profile that produced the summary
  (`summary.profile`, rendered only when the result recorded
  `profile_name` — old saved analyses and other providers show the model
  line alone). The actions row's primary button reads the `analysisSaved`
  store: enabled **Save** while the shown summary is not on disk, disabled
  **Saved** once it is (the providers' active-button pattern) — the
  backend reports this via explicit `analysis_saved` events (autosave
  outcome, manual save, loaded meeting), never inferred from statuses.
  Create, Refresh, and Save stay enabled while a parallel question runs
  (the two jobs no longer block each other, policy 2026-09-30).
  The parts meter uses `ProgressBar`; a single request or unknown total is
  indeterminate. Clock, reasoning and prose are outside live regions. After a
  failed refresh the previous result appears with a compact Retry/error notice;
  cancellation restores the previous result without an error.
- `TranscriptionProgress.svelte` — one open cassette/progress scene for post-Stop,
  single-file/current-batch import and a compact variant beside an existing
  draft or quick transcript. The normal scene has a centered status above the
  enlarged mechanism and progress/time/Cancel below, without an outer card or
  duplicate Transcript/Audio tape captions. The compact scene retains a smaller
  height and left-aligned status. Loading a model and separating speakers park the
  deck; only recognition winds the tape. Real stage labels and the shared
  `ProgressBar` use bridge progress; unknown work never shows a fabricated ratio.
  Engraving uses all 15 locales. The illustrative SVG
  and elapsed clock are outside AT; central feedback remains the only live
  announcer. Cancel uses the existing bridge, blocks repeats while accepted,
  and recovers from refusal; a batch keeps its existing queue Cancel control.
  Worker completion/error/cancellation removes the scene immediately, without
  waiting for an exchange or implying that restored text is a new result.
  The existing draft remains searchable/copyable. The compact scene shares its
  existing text scroller, preserving usable height in small windows; the search
  and action row stays outside it. The scene cannot flex-shrink; Recorder scrolls
  oversized content and keeps batch queue cancellation reachable throughout
  admission/processing. Cassette material roles (`--tape-*`) are one `theme.css`
  recipe derived from existing surfaces/ink in studio and indigo, dark/light.
- `SummaryProgress.svelte` — an original SVG/CSS conversation-to-document scene:
  fragments, signal paths and a central sheet reflect actual send/reason/write/
  merge/finalize phases. The scene and Cancel keep their DOM identity across
  token updates. Phase changes orchestrate a fragment fan-out, a working sheet,
  a three-sheet merge and a local outline pulse; no full-screen flashes.
  Connections follow both paper transforms, including rotation and scaling.
  A bounded drift keeps reasoning alive after
  its entrance. Finished pose animations release their transforms (`backwards`
  fill), allowing the next CSS transition to move the fragments smoothly.
  Writing keeps the source cards visible, with flowing signals and repeated
  line reveals, so a provider without reasoning also gets continuous activity.
  Successful results unfold over 1.8 seconds with a perspective entrance and section
  reveals; controls, captions and the clock stay outside the large movement.
  A recorded clock origin survives remounts; reasoning is selectable and follows
  the newest lines unless the user scrolls back. Accepted characters and part
  counts use existing localized strings; the scene label exists in all 15 locales.
  The shared `ProgressBar` exposes only real multi-part progress; its unknown
  track is subdued and static because the scene already conveys activity.
  No fabricated completion percentage, text or minimum waiting time. Motion
  pauses when the document is hidden and stops under OS reduced motion or
  app Animations off. The result enters once for a successful replacement in
  the same meeting; opening saved results, cancellation and failure do not
  trigger that effect. Its 2-second lifetime is consumed even in a hidden pane,
  preventing a replay on tab return. The scene cannot flex-shrink into clipped
  content; the hosting view scrolls, and summary action rows wrap in small windows.
  All illustrative SVG content is hidden from AT; phase
  announcements still come from the central feedback channel.
- `QuestionsView.svelte` — chat-style grounded Q&A: the user's own recent
  questions as suggestions (`settings.recent_questions`, seeded at
  startup and folded after each ask) — only in the fully clean empty
  state, never inside a conversation; a chip click refills the composer,
  never sends. Fixed composer (blocked only by its own running question or
  a draft transcript — a parallel summary no longer freezes it), retry
  state, per-answer model metadata,
  clickable evidence excerpts (`speakerLabel`), Cancel. Loading uses
  `QuestionProgress`; a user's new submission reveals its card in the scrollable
  conversation once, while progress updates preserve the reading position and
  focused Cancel. A newly completed supported answer unfolds over 1.8 seconds,
  with sources and model metadata appearing in sequence. Only a real ready
  result for the same meeting qualifies; history restore, cancellation, error
  and not-found remain still. The 2-second completion window expires even
  while hidden/off, preventing a later tab return from replaying it.
  Focusing evidence consumes the reveal immediately so the source remains
  fully visible and stationary for keyboard interaction.
- `QuestionProgress.svelte` — the optical search scene: a magnifying lens passes
  over illustrative transcript strips; signals travel along fixed attached
  curves into a reply bubble, whose lines appear continuously. All geometry
  keeps its DOM identity across progress updates; no RAF/canvas loop or new
  dependency. Existing strings cover all 15 locales. The shared `ProgressBar`
  reports only real multi-part percentages; unknown/single requests use a
  neutral rail. SVG is hidden from AT and announcements stay in `feedback.js`.
  OS reduced motion/app Animations off give static poses without light signals;
  hidden/offscreen scenes pause CSS cycles. Visibility subscriptions and the
  intersection observer are cleaned up on unmount. Cancel stays outside the
  movement, using the shared button recipe and a 32px minimum height.
- `ParticipationView.svelte` — talk-time analytics computed
  purely in the frontend by `lib/talktime.js`: a speech/silence headline,
  a "moments" row of honest derived records (longest monologue — same-
  speaker reliable spans merged across gaps ≤2 s —, longest pause between
  reliable spans, overlapping speech = per-speaker sum minus the
  wall-clock union, hidden per record when inapplicable), large speaker
  shares alongside a multi-lane conversation score on one
  real time axis, then a full-width semantic metrics table (share, talk time,
  words, words/min, phrase count, average phrase length). Percentages/counts use
  the active locale; timestamps keep their existing digital format.
  Every score block, moment card and interval row is one jump affordance:
  with saved source audio it calls `requestAudioSeek` on the shared
  player; without it `goToTranscript` opens the transcript tab on the
  matching highlighted line (same reveal the summary/Q&A evidence rows
  use). Blocks are native buttons with speaker/range/duration labels; the
  block under the shared `playbackPosition` clock lights up and one accent
  playhead sweeps the score while audio plays (plain state styling — no
  animation loop, works under every motion switch). Long
  names wrap; the inline-size query container explicitly flexes to fill the
  workspace's horizontal pane (containment removes its intrinsic width).
  Container queries stack the charts on narrow panels, with a
  keyboard-scrollable table region. A native speech-interval disclosure
  lazily renders a chronological text equivalent including unreliable spans;
  Space scrolls both readouts without reaching the recording shortcut.
  A 2.4-second entrance runs on the first visible visit to each meeting,
  not hidden mounting: score unfolds, each lane reveals its real intervals,
  and the share bars fill. One clip per lane avoids a layer per segment.
  Data/numbers are final immediately; tab changes, document hiding, OS reduced
  motion and Animations off settle the scene. Returns/renames/locale changes
  do not replay it; a bounded 32-meeting session set is never persisted.
  Timer/media/visibility listeners are cleaned up. Only the decorative
  rulers (grid lines, time axis) are hidden from AT; the score itself with
  its buttons stays in the tree,
  names and metrics remain in native row/column headers, without live regions.
  Long low-density fragments (≥60 s under 30 words/min) are excluded as
  unreliable. Every diarized `speaker_id` takes its own stable palette
  hue (`participationColor` in `talktime.js`, checked before the role so
  a diarized voice never collapses into the shared them-blue); role-only
  buckets keep the transcript colors, with contrast outlines in light themes.
  Unreliable spans have their own hatched lane and translated explanation;
  an all-unreliable transcript has no invented share bars or moments.
  Speakerless data
  uses the shared EmptyState. Nothing is written to disk, sent
  over the bridge, or included in analysis prompts/exports by
  construction.
  `tools/check_participation_layout.ps1` checks actual `frontend/dist` geometry
  through an isolated fake bridge in Chromium: three window widths, all four
  style/theme combinations and long names. It requires PowerShell 7,
  `agent-browser` and a
  loopback Vite dev server (`npm run dev -- --host 127.0.0.1`); run the script
  after `npm run build`, optionally passing `-BaseUrl http://127.0.0.1:PORT`.
  This supplements jsdom tests, which cannot detect collapsed flex geometry;
  it does not replace live WebView2/NVDA acceptance.

**Dialogs**

- `Dialog.svelte` — the shared modal shell (title/subtitle, icon, footer
  slots). The shell owns initial focus, Tab/Shift+Tab, topmost Escape,
  background/lower-dialog `inert`, and focus restoration through
  `focus-trap.js`. Layers mount under `body`, outside scrolling/transformed
  ancestors; only the newest layer is interactive. `initialFocus` accepts a
  modal-local selector or an element getter; otherwise the first available
  control (or the modal itself) receives focus. `returnFocus` optionally
  supplies an element getter; the default is the opener, then the parent's
  last control, then a useful control in main. Disconnected/hidden/disabled
  targets are ignored. `onClose`, `closeDisabled`, `backdropClickable`,
  `bind:modalEl`, `modalTabindex` and `onModalKeydown` remain supported;
  the latter is an optional extra handler, not a second Tab trap.
  `closeDisabled` guards every dismissal path. Backdrops are pointer-only;
  close names fall back to localized Cancel and subtitles describe the dialog.
  An empty footer slot renders no strip.
- `ConfirmDialog.svelte` + `ConfirmHost.svelte` — the themed replacements
  for `window.confirm` / `window.prompt` (shared `Dialog` shell, optional
  prompt input, danger variant, shared focus lifecycle). Prompts initially
  focus their named input; other confirmations start on Cancel. Busy states
  retain focus even when every button is disabled. The history view
  drives it through component state; the programmatic `confirmDialog()`
  (via `lib/confirm.js`) renders above every other modal and backs all
  remaining confirms — model-download suggestions, source-audio cleanup,
  Settings' delete-model / clear-all / paid-model / data-training
  consents. Generic `dialog.*` i18n keys supply the labels.
- `SettingsDialog.svelte` — six tabs: **Models**, **AI models**,
  **Transcription**, **Appearance**, **API keys**, **General** (the
  Models and AI bodies live in their own section components, fed the
  saved-credential readiness). The nav is a channel-strip patch bay:
  silk-screen mono labels with a lamp LED and one sliding accent plate
  over the rows (`lib/settings-nav.js`). Tracked controls compose the
  shared `.seg-control` / `.choice-chip` primitives; section switches
  replay `.mount-fade`; the header is a bare title (no section subtitle).
  **Transcription** is management-only: the global glossary summary card
  (shared counter + `glossary.manage` → `GlossaryHubDialog`, the
  `glossary.autoApply` toggle), the "me" display-name input, per-model
  notes, the chunk cadence (warning below 30 s), and the post-Stop policy
  (nothing highlighted for the `auto` sentinel on `nemotron`/`native`).
  Live on/off, method, and streaming-model selection live in the Sidebar,
  not here. **Appearance**: the style picker (`theme_style`), dark/light,
  the interface-language chip grid, the "Animations" toggle
  (`set_animations` → the global `motion-off` kill-list; spinners keep
  spinning), and the update card. **API keys**: per-key cards with verify
  (empty field resolves to the stored token; the stored key is only
  revealed on eye-click). **General**: Recording (format, deletion,
  auto-save), Notifications (the completion-sound master switch; one row
  per event with its switch, a ▶ audition button, and three variant chips
  — picking a variant selects and auditions it; plus the volume slider —
  the dependent controls are disabled while the master is off, the slider
  previews while dragged and persists on release, and ▶ always plays so a
  signal can be heard before the feature is enabled), Hotkeys, Updates,
  and Support groups (allowlisted contact copies), plus **Run setup again** (`settings.runSetupAgain` re-opens
  the first-run guide with `variant: 'settings'`, wizard above the
  dialog).
- `SettingsModelsSection.svelte` (+ `ComputeCard.svelte`,
  `ModelGroup.svelte`, `ModelFamilyRow.svelte`) — the inventory-first
  Models tab: the compute card (detected adapter + VRAM, what
  Call/Room/Online the resolved device enables, the Auto/NVIDIA/CPU
  preference, the Live Runtime install action), the conditional attention
  card (reasons jump to the fixing group or tab), filter chips, and the
  five always-rendered groups (never gated by the live toggle) built on
  the pure helpers in `lib/models-view.js`. Family rows carry badges,
  size, speed/accuracy meters, quant chips (a chip click = use; the
  `recommendQuant`-graded chip is starred "fits your GPU"), per-row
  progress with cancel, retry, and delete with active-Whisper protection;
  single-model rows (Whisper, pyannote) render Use/Download buttons.
  Rows select through the shared `selectTranscriptionModel`, so the tab
  is a full selection surface while the Sidebar stays the quick path.
- `SettingsAiSection.svelte` — the provider accordions: Open Router (the
  searchable catalogue with free/paid filter, sorting, per-million
  prices, random/manual choice, compatibility notices, explicit
  provider-data consent), Groq (reuses the transcription key, curated
  catalog, strict-TPM warning), Cerebras (own key card, curated catalog,
  reasoning-effort dropdown, gpt-oss cannot-disable-reasoning hint), and
  Custom API (a chip row of named profiles + Add; name, base URL, optional
  key, and model for the selected profile; "Load models" fills a catalogue
  from the live server but the model ID can also be typed by hand; profile
  deletion goes through `confirmDialog`, never `window.confirm`; a saved
  model stays visible during an outage).
  OpenAI / DeepSeek API / Ollama are "coming soon" notes. Provider
  metadata comes from `lib/analysis-providers.js`. The header pill of the
  active provider names the serving Custom API profile
  (`settings.activeProfile`, falling back to the plain
  `settings.activeProvider` label for the other providers, for a profile
  without a name, and while the panel is collapsed; the full name stays in
  the pill's `title` when it is ellipsized). All four panels share one
  activation button — "Save and use" while inactive (it saves everything
  belonging to the provider, then switches), "Provider active" and disabled
  while active with nothing unsaved — and one success toast
  (`settings.providerSelected`, `{{provider}}` = the panel's product name).
  A model pick persists the moment it is chosen (`set_groq_analysis_model`,
  `set_cerebras_analysis_model`, `set_cerebras_reasoning_effort`,
  `set_openrouter_model`), which is what keeps the button purely about
  activation; the Custom panel's button stays enabled while its form differs
  from the stored profile — a Custom configuration must always be saveable (a
  rotated key, a corrected URL) — and also while the active profile is still
  incomplete: the profile is what serves requests, so a draft without a base
  URL or model must not read as "Provider active".
- `UpdateDialog.svelte` — plain-text release notes (never rendered as
  HTML), version/date/size metadata, SHA-256 and unsigned-SmartScreen
  notices, resumable download progress/cancel, explicit
  install-and-restart. `ProgressBar` exposes real download percentages only
  when the total is known; unknown totals are indeterminate. Phase/error
  announcements are shared with toasts, with inline error text kept for recovery.
- `ExitConfirmDialog.svelte` — Keep working / Exit now / Wait and save,
  with initial focus on Keep working, focus trap, Escape, and focus
  restore.
- `LocalSetupDialog.svelte` — the mandatory icon-free component-and-size
  consent (text-only rows, one size line):
  missing components, combined sizes, local-privacy and Groq-upload
  disclosures, HF-token notes, stage progress, cancellation, localized
  errors. First-run **Later** calls `defer_local_setup`, switches to
  Call + Groq, and opens API-key settings when no Groq key exists;
  dismissing a repeat prompt preserves the working selection; a failed
  settings persist restores the previous engine/mode and reports the
  error instead of claiming success.
  Stage changes use the shared announcer; byte ticks do not. Named download
  progress is indeterminate until the backend reports a total.
- `FirstRunGuide.svelte` — the icon-free mic → path → personalize wizard
  on the pure `lib/guide.js` machine, framed by a "Step N of 3" counter
  with a three-segment track and a Back button (returning never clears
  `micSeen`/`pathReady`, so moving forward again is instant; a return to
  the mic step restarts the probe). Mic step: the `test_microphone_*`
  probe with a live meter, `micSeen` at the first level above 0.02. The
  path step is hardware-matched: NVIDIA machines get the Whisper-small
  card (a title + size line; its "Download" consent performs
  `set_engine('local', 'small')` — selecting and persisting the promised
  size before any plan is built — then `set_model('small')` +
  `download_model('whisper-small')`); processor-only machines get the
  light Nemotron card (~570 MB, no Torch, no keys), keeping an
  already-downloaded quant (`guideNemotronQuant`); a reveal link swaps
  either way, and a finished path shows a ready line instead of a
  vanishing button. The footer language dropdown applies and persists
  the UI language immediately. Needs-local-setup responses close the
  guide first, then fall back to the shared `LocalSetupDialog`. The
  personalize step never gates: theme swatches (applied live), summary
  auto-save, source-audio keep/delete, and the "me" display name.
  Finishing calls `complete_first_run_guide` and sets the Recorder
  hand-off.
- `ImproveTranscriptDialog.svelte` — keeps Quick visible while the user
  chooses no glossary / meeting glossary / template, optional supported
  diarization, and the **Improve with** picker (cards: every downloaded
  Whisper size, Nemotron quant, and native offline model, plus Groq with
  a key — `improveOptions`; the default follows the effective
  engine/model via `defaultImproveChoice`). A Nemotron choice disables
  and annotates glossary and diarization (the replay cannot apply terms
  or split one mixed track); a native choice disables the glossary only.
  The choice passes as the one-off `engine`/`model` overrides and never
  mutates settings; a failed or cancelled pass cannot erase Quick or the
  source audio.
- `GlossaryHubDialog.svelte` — the one glossary hub: `mode="hub"`
  (Settings) is the master-detail manager (pinned global list +
  searchable templates with create/rename/delete, the selected list
  edited by `GlossaryEditor` under its `GlossaryCounter`); `mode=
  "meeting"` (Recorder) edits the ephemeral per-meeting list. Mutations
  use the existing bridge methods; destructive actions use the global
  confirm host; editing locks while recording or any worker runs. AI
  drafting: `generate_glossary_draft(description, target, existing)` —
  `target` is the 10–250 slider, **Generate more…** passes the existing
  terms and appends with dedupe (disabled once the list overflows the
  prompt budget). The result is a local **unsaved** draft pane (the same
  editor; the template name prefills from the description; Save lives in
  the pane header) — a draft becomes a template only through that
  explicit Save; regeneration and closing with unsaved edits require a
  confirm (`draftIsDirty`). The **Via external AI** button opens the
  external-draft dialog.
- `GlossaryExternalDraftDialog.svelte` — the fully offline external-AI
  flow: `get_glossary_draft_prompt` builds the paste-ready prompt, a
  copy button and paste field, `import_glossary_draft` parses locally
  (fences/prose tolerated); a failed parse keeps the dialog open and
  shows the raw `detail` with its own copy button, so the error can be
  pasted back into the external AI with the answer. Import emits
  `imported`; the hub creates or appends-and-dedupes a draft.
- `GlossaryEditor.svelte` — the one structured editor shared by the
  global list, templates, and the per-meeting list: search field, one row
  per term, variants expanded on demand (Enter/blur commits; commas split
  several variants; × removes; clearing a term removes the row), a
  drag-to-reorder grip (position = prompt priority), and the
  exclude-from-prompt eye that shows state. Rows beyond the prompt cut
  line (`entryOutOfBudget`, fed by the parent's `includedTerms`) render
  dimmed with a disabled toggle. Controlled through a `values` prop in
  the mixed string/`{term, variants, prompt?}` wire shape; emits `change`
  with the full normalized list; a `disabled` prop locks it during
  recording/transcription/analysis/Q&A.
- `GlossaryCounter.svelte` — the read-only budget readout rendered by
  every glossary surface: `Terms N/250 · Prompt M/1024 · Reach the model:
  X/Y`, switching to the warning tone + truncation sentence once the
  1024-character budget drops terms, plus `Excluded: K`. A `compact` prop
  (the recorder panel's right-aligned one-liner) moves the fraction and
  the sentence into the `title` tooltip — the fraction measures the
  already-truncated prompt, so inline it always reads as "fits". Consumes
  `glossaryBudget`; never mutates the list.
- `TemplatePickerDialog.svelte` — the shared searchable picker for prompt
  seeding, transcript apply, and source-audio re-transcription.
- `MessagesDialog.svelte` / `Toasts.svelte` — the durable message log
  (newest-first, per-kind coloring, empty state, Clear — clearing the
  whole durable log goes through the themed confirm first
  (`messages.clearConfirm`), click-through to
  the entry's `{view, meetingTab}`; navigation obeys the capture/transcription
  lock; reachable from every view including History) and the four-second
  transient toast layer. Toasts have localized severity text plus icons, wrap
  long content within the viewport, pause their timer on hover/focus, and dismiss
  by ID without clearing the log. Dismissal preserves keyboard focus. Two empty
  announcement regions mount before events; only the changed message is spoken.
  The feedback host follows the active modal's DOM/AT subtree, while a native
  manual popover keeps visible toasts above clipping and modal layers (fixed
  positioning fallback on older runtimes). The log remains session-only.
- `ProgressBar.svelte` — shared named `progressbar`, 0–100 range and a clamped
  value only for known totals; unknown progress omits `aria-valuenow`. Uses the
  `theme.css` progress recipe with OS/app reduced-motion support.
- `EmptyState.svelte`, `Expandable.svelte`, `Dropdown.svelte` — shared
  primitives: the tinted-icon empty state; the reduced-motion-safe
  `grid-rows` collapsible (its clip hides overflow only while
  animating — once the expand settles it releases to `overflow: visible`,
  and collapse re-arms the clip; its grid column is
  `minmax(0, 1fr)`, so a wide min-content child — the long unbreakable path
  in the manual-setup JSON `<pre>` — cannot inflate the track past the
  container and push panels/buttons out of the dialog); and the themed listbox
  that replaces every
  native `<select>` (options carry `icon` (download / spinner), `badge`,
  `percent`, `hint`; a hint renders a right-aligned «!» with a hover title
  plus a clipped text twin wired through `aria-describedby`, so keyboard and
  screen-reader users get it too; grouped options, the chosen row accented by
  color + weight (no check glyph), rotating chevron, a `title` tooltip on
  the trigger). Each Dropdown has stable generated IDs when no `id` is
  provided. The named listbox owns focus and `aria-activedescendant`;
  arrows/Home/End/typeahead skip headers and disabled options. Native
  Enter/Space opens once, Enter/Space selects, Tab closes and advances,
  Escape closes only the list and restores the trigger. Outside pointer or
  focus dismissal preserves the next control's focus. `popup.js` keeps the
  list visible at window edges and inside scrolling dialogs; option text
  wraps and scrolling stays within the list. `logo.ico` in
  `src/assets/` remains the multi-resolution Windows window/shortcut/tray
  icon; the in-app brand mark component is gone (removed from the UI).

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
  grounded Q&A answer, the per-channel `.download-plate` panels and the
  `.background-job` chips in `RightSidebar.svelte` (progress updates mutate
  the mounted node and never replay), and the active `MeetingWorkspace.svelte`
  pane — a permanent class whose animation restarts when `display:none` flips
  to `flex`, so tab switches preserve scroll, search, and selection without a
  remount; history rows stay unanimated because every filter keystroke would
  replay them. **Text rows never blink:** newly committed live rows
  (`LivePanel.svelte`, only rows the keyed `{#each}` creates) and published
  transcript rows (`TranscriptView.svelte`) settle with `.line-settle` — a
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
  than wrapping (a wrapped row would park the open-bottom active plate
  away from the pane edge); ellipsized names get a `title` (or keyboard
  focus, for batch rows) so truncation is never silent. Motion census:
  every decorative keyframe carries its own OS `prefers-reduced-motion`
  static state or sits under the global kill — the typing dots freeze at
  their dim base, the live-drawer slide-in renders its settled layout,
  and the sidebar stage chip stops; custom loaders compose the shared
  `.spin` recipe (re-enabled by the app-wide Animations-off kill) instead
  of private keyframes that would freeze into an unreadable state.
- Workspace tabs mark readiness with the label color (`.tabs
  button.ready`), never badges — the row never shifts. The right sidebar
  renders one `.download-plate` per download channel (the Whisper/pyannote
  and live-catalog channels hold independent locks and can run at once) and
  mutes both while the settings dialog is closed; a failed live download
  gets a danger `.download-plate.error` with Retry and the ✕ dismiss that
  clears it backend-side — the Models tab is not always on screen and a
  toast does not persist; a plate whose model name has not resolved yet
  says `rightbar.downloadingGeneric`/`rightbar.downloadErrorGeneric`
  instead of interpolating an empty name. On the Models tab the quant track composes
  the shared `.seg-control` (amber highlight following the click —
  `mergeEngineSelection` carries the quant id), deletion is one
  hover-revealed gesture (`.chip-x` corner ✕ on quant chips,
  `.row-delete` row-edge trash on single-model cards; the backend
  refuses protected models by message), and download progress renders
  once — one bar with the percent to its right; a missing channel speed
  renders as nothing, never NaN.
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
  description) and a toggling yes/no label keeps its text in a fixed
  `.check-state` slot so the box cannot shift under the pointer.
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
- The recorder is a two-channel console: segmented VU strips for ME and
  THEM flank the transport, the timecode is mono, and the top rail tally
  lamp renders only while a session is live. `color-scheme` is declared
  per theme for native menus.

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
  events (paused time excluded). `level` drives the record-button ring,
  `channel_health` drives both channel meters (plus the persistent
  `capture_warning` banner); Room mode hides the system meter, Online room
  shows it.
- Full screen is a window state, never a recording mode: capture, timer,
  channel indicators, and workers are untouched by the toggle. It is a
  work-area expansion, not a monitor-covering full screen — the Windows
  taskbar stays visible: the host attaches a `WorkAreaMaximizer`
  (`gui/window_placement.py`) to the window handle once it is shown, and
  `set_fullscreen` resizes to the current monitor's work area, restoring the
  exact saved rectangle on exit. The persisted `window_fullscreen` state is
  applied through the same path after the window is shown — never at create
  time, where pywebview's full screen would cover the taskbar and restore the
  native border (two title bars) on exit. Native dragging stays on the
  existing pywebview title-bar path with an unchanged public API:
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
