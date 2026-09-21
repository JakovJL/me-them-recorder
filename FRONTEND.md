# FRONTEND.md — Web UI layer

Scope: `frontend/` (Vite + Svelte 5) and `gui/` (pywebview host + bridge).
The old CustomTkinter `app.py` GUI was replaced; `app.py` is now a thin entry
that calls `gui.host.run()`.

> ⚠️ **UI strings are localized in 15 languages.** All user-facing labels,
> status messages, and dialogs are stored as i18n message keys in
> `frontend/src/lib/i18n/locales/*.js` (one file per language) and rendered through
> the reactive stores in `frontend/src/lib/i18n.svelte.js` (`$t` / `$nt` / `$msg`).
> When adding UI text, add the key in **all** files under `locales/`; never
> hardcode a translated string in a component. The backend emits
> only locale-agnostic `{key, params}` message payloads and never translates. Code
> identifiers and comments are English.

## Architecture

```
Python (gui/)                         Web (frontend/)
─────────────                         ────────────────
WebApi (js_api)  ── poll() events ──▶  bridge.js → Svelte stores
   │                                      │
   └── method calls ◀── api.<method>() ──┘  TopBar / Sidebar / Recorder / ...
```

- **`gui/web_api.py`** — a `pywebview` `js_api` object. It ports the former
  `App` GUI logic (device pickers, recording, transcription/analysis/Q&A workers,
  generation token, credentials, remap, settings persistence). Since the
  bridge was split by domain, the module is the composition root: it keeps
  `__init__`, the event pump, and cross-domain plumbing, and inherits the
  domain mixins from `gui/webapi/` (`HistoryMixin`, `UpdatesMixin`,
  `ModelsMixin`, `GlossaryMixin`, `SettingsMixin`, `AnalysisMixin`; shared
  helpers live in `gui/webapi/_common.py`). The public js_api contract is
  unchanged — every method stays reachable on the same `WebApi` object, so the
  frontend, the tray, and the tests are unaffected. Every successful
  preference setter writes `settings.json` immediately, while an actual app exit
  from the tray is a final persistence checkpoint. A write failure is logged and
  shown as a warning without interrupting the in-session UI update. No tkinter. State/events are
  pushed onto `self._events` (a `queue.Queue`).
- **`gui/host.py`** — builds the `pywebview` window (frameless, custom title
  bar), loads `frontend/dist/` (or the Vite dev server when `ME_THEM_DEV=1`),
  registers `WebApi`, and wires native close events through the tray controller.
  Frozen builds resolve the compiled frontend and icon from the immutable
  PyInstaller resource root, independently of the per-user writable data root.
  On Windows it assigns the stable `MeThemRecorder.Desktop` AppUserModelID and
  replaces pywebview's inherited Python icon on the native window with
  `src/assets/logo.ico`.
- **`gui/tray.py`** — owns the Windows system-tray icon. Once the frontend sends
  localized Open/Exit labels, × and Alt+F4 hide the window (removing its taskbar
  button) without stopping recording or workers. Left-click/default Open
  restores it; Exit performs `prepare_close`, stops the tray loop, and destroys
  the window. The native global start/stop hotkeys are registered by the host
  and the tray tooltip reflects the current idle/recording/saving state. If tray
  setup fails, close falls back to the normal safe shutdown.

### Layout

```
TopBar                                    (title + window controls: drag/min/hide-to-tray)
┌──────────┬────────────────────────┬──────────┐
│ Sidebar  │  content               │ Right    │
│          │   ├─ Recorder (view)   │ Sidebar  │
│          │   ├─ HistoryView       │          │
│          │   └─ MeetingWorkspace  │          │
│          │      ├─ Transcript tab │          │
│          │      ├─ Summary tab    │          │
│          │      └─ Questions tab  │          │
└──────────┴────────────────────────┴──────────┘
SettingsDialog / UpdateDialog / MessagesDialog / LocalSetupDialog / FirstRunGuide (modal overlays;
SettingsDialog's nav sections: models, ai, transcription, appearance, keys,
MCP (per-client registration for Claude Desktop, Cursor, ZCode, OpenCode,
Codex CLI + manual JSON copy; each client renders as a card row with a
green/gray connection LED, a primary Connect or ghost Disconnect button with
plug/unplug glyphs and a per-row spinner, all reusing the shared .btn
variants from theme.css; the manual-JSON entry is its own card whose header
toggles an expandable panel with the raw JSON and a labeled Copy button with
inline copied feedback), general)
Toasts (global feedback layer above dialogs)
```

`App.svelte` mounts `TopBar` + a flex `layout` (`Sidebar` + `content` +
`RightSidebar`) + the three dialogs + the global `Toasts` layer. The `view`
store toggles `content` between
`Recorder`, `HistoryView`, and `MeetingWorkspace`; the right workflow sidebar
is hidden on the history screen. The separate `meetingTab` store switches
between transcript, summary, Q&A, and participation without mixing their content.

### Bridge contract

Two directions, both thread-safe:

- **JS → Python (user actions):** Svelte calls `await api.<method>(...)`.
  Methods: `get_initial_state`, `poll`, `set_mode`, `set_engine`, `set_model`, `set_glossary`, `set_meeting_glossary`,
   `list_glossary_templates`, `save_glossary_template`,
   `rename_glossary_template`, `delete_glossary_template`,
   `apply_glossary_template`, `apply_template_to_transcript`,
   `undo_template_apply`, `re_transcribe_with_template`,
   `cancel_transcription`,
   `set_me_name`, `set_them_name` (returns a localized validation error or
   `{ok, them_name}`; meeting context, so it is accepted even while recording),
   `set_meeting_title` (same lifecycle, returns `{ok, meeting_title}`),
   `set_speaker_names` (accepts a
   `{speaker_id: custom_name}` mapping for finalized Room/import/Online-room voices),
   `set_openrouter_model`, `list_openrouter_models`,
  `set_openrouter_data_collection`, `list_custom_models`, `save_custom_api`,
  `set_groq_analysis_model`, `list_groq_analysis_models` (curated catalog
  with `strict_tpm` + `max_chunk_chars` per model),
  `set_cerebras_analysis_model`, `list_cerebras_analysis_models` (curated
  catalog with `strict_tpm`, `max_chunk_chars`, and `reasoning_off`),
  `set_cerebras_reasoning_effort` (`low`/`medium`/`high`; the Summary
  reasoning toggle still owns on/off),
  `set_analysis_provider`, `set_animations`, `set_language`, `set_local_device`,
  `set_theme`, `set_theme_style`, `set_recording_audio_format`, `set_delete_wav`,
  `set_auto_save_transcript`, `set_auto_save_analysis`, `set_glossary_auto_apply`,
  `set_analysis_reasoning`,
  `get_glossary_draft_state()` (→ `{ok, ready, provider}` gating the hub's
  AI "Generate" button; OpenRouter ready ⇔ key saved, Custom ⇔ model + base
  URL, key optional, Groq ⇔ the shared Groq key saved, Cerebras ⇔ its own
  key saved), `generate_glossary_draft(description)` (→
  `{ok, entries}` or `{ok: false, error}`; sends only the description, never
  persists),
  `list_devices`, `set_devices`,
  `save_credentials`, `verify_credentials`, `get_credentials`,
  `delete_credential`, `start_recording(max_speakers?)`, `pause_recording`,
  `stop_recording`, `transcribe_last`, `pick_audio_file`,
  `transcribe_imported_file(path, with_diarization, max_speakers?)`,
  `pick_audio_files`, `transcribe_imported_batch(paths, with_diarization, max_speakers?)`,
  `cancel_batch`,
   `save_outputs`, `analyze_transcript`, `cancel_analysis`,
  `get_analysis_estimate` (kept on the bridge; the Summary UI no longer calls it), `save_analysis`, `set_analysis_focus_default`,
  `ask_transcript` (→ `{ok, recent_questions}` on admission — the freshly
  updated ring the caller folds into the settings store), `cancel_question`,
  `list_meetings`, `load_meeting`, `delete_meeting`, `rename_meeting`,
  `copy_saved_meeting`, `export_meeting`,
  `get_meeting_audio` (→ `{ok, tracks: [{label, url}]}` with loopback
  media-server URLs for the open meeting's existing source tracks; drives the
  right-sidebar player),
  `clear_recordings(maxAgeDays?)` (optional age filter in days — the sidebar
  picks the scope from a selector above the cleanup button: everything or
  recordings older than 7/30/90 days), `open_folder`, `open_openrouter_privacy`,
  `copy_telegram_contact`, `copy_email_contact`, the backward-compatible
  `open_telegram_contact` / `open_email_contact` aliases, `copy_transcript`,
  `remap_speakers`,
  `get_mcp_state()` (→ `{clients, manual_json}`), `connect_mcp_client(client)`
  / `disconnect_mcp_client(client)` (→ `{ok, clients}` or
  `{ok: false, error}`),
  `improve_transcript(glossary_mode, template_name, with_diarization,
  engine=None, model=None)` (the trailing pair is a one-off engine/model
  override from the Improve dialog's picker — `local` + Whisper size, `groq`,
  `nemotron` + a downloaded quant that replays the saved tracks offline, or
  `native` + a downloaded Parakeet/GigaAM quant that re-runs the offline
  pipeline; no override runs the configured engine, a Nemotron pass refuses
  `with_diarization=True` with `error.nemotronNoDiarization`, and the frontend
  disables the glossary choice on a native pass),
  `minimize_window`, `close_window`, `configure_tray`,
  `cancel_exit_confirm`, `exit_now`, `exit_wait_and_save`, `prepare_close`,
   `set_live_transcription`, `set_live_transcription_method`,
   `set_live_streaming_model`, `set_post_stop_transcription`,
   `set_live_chunk_seconds`, `set_global_hotkey_start`,
   (the post-Stop choice has a method-aware default: the store seeds
   `post_stop_transcription` as `"auto"`, and `SettingsDialog` highlights the
   radio that matches the active live method — streaming → keep quick,
   chunked → ask — until the user picks one explicitly, except on the
   `nemotron` engine whose `auto` runs the offline final and on the `native`
   engine whose `auto` runs its single automatic offline pass (no visible
   radio: nothing is highlighted, via `effectivePostStopChoice` from
   `lib/transcription.js`, which mirrors the backend's
   `config.resolve_post_stop_action` sentinel resolution)),
   `set_global_hotkey_stop`, `set_ui_language`,
   `check_for_updates`, `download_update`, `cancel_update_download`,
   `install_update`, `set_automatic_update_checks`,
   `get_models_state`, `download_model`, `cancel_model_download`,
   `delete_model`, `clear_all_models`, `activate_model`,
   `get_live_streaming_setup`, `download_live_runtime`, `download_live_model`,
   `cancel_live_download`, `delete_live_model`,
   `get_local_setup_plan`, `download_local_setup`, `cancel_local_setup`,
   `defer_local_setup`, and `complete_first_run_guide` (sets
   `first_run_guide_done` and `local_runtime_prompt_seen`, persisting both).
   The first-run guide's mic-check step uses `test_microphone_start(device=None)`
   / `test_microphone_stop()`: a non-recording probe whose RMS levels arrive as
   `mic_test_level` events (float 0..1); a start failure returns the
   locale-agnostic `error.micTestFailed` payload.
- **Python → JS (state/events):** `bridge.js` polls `api.poll()` on a ~120 ms
  timer, which drains the queue and returns a list of
  `{"kind": ..., "payload": ...}`. Events: `status`, `timer`, `level`,
  `channel_health`, `capture_warning`, `devices`, `state`, `progress`, `warn`,
  `error`, `has_wav`, `has_transcript`, `transcription_state`, `transcription_stage`,
  `transcription_warning`, `storage`, `batch`, `batch_progress`,
   `theme`, `settings`, `done`, `partial`, `live_delta`, `live_state`, `live_lag`, `analysis_state`,
  `analysis_progress`, `analysis_phase`,
  `analysis_error`, `analysis_done`, `question_state`, `question_progress`,
  `question_error`, `question_done`, `question_reset`, `question_restore`, `meeting_history`,
   `meeting_loaded`, `meeting_context`, `transcript_draft`, `draft_saved`, `update`,
   `models_state`, `model_download`, `live_download`, `local_setup`,
   `glossary_templates`, `mic_test_level`, and
   `exit_confirm`. The frontend
   applies them to Svelte stores (`frontend/src/lib/store.js`). The dispatcher
   is exported as `applyEvent` for
  Node tests; `progress` updates the dedicated
  `transcriptionProgress` store only — the titlebar line deliberately stays
  out of transcription (the right stage card owns it; a repeating percent at
   the very top was a duplicate).
   `transcription_stage` carries the coarse pipeline phase (`loading_model` /
   `transcribing` / `diarizing`) that granular progress cannot express. Each
   stage transition clears the previous numeric progress and marks the stage
   meter indeterminate until the next measured progress event; this
   prevents a long in-flight cloud chunk from looking frozen at its last
   completed-chunk percentage.
   `transcription_warning` is the persistent payload published when text
   succeeded but the requested speaker-separation pass failed (also part of
   initial state). `live_state` toggles `streaming` / `processing` so the live
   drawer can time a window's inference. `live_lag` carries how many seconds of
   speech the streaming drawer has no text for yet (the streaming worker only);
   the bridge stores it in `liveLag` and records that a reading arrived in
   `liveLagKnown` — the chunked worker never sends one, so that flag is what
   lets the drawer tell "caught up" from "not measured" — warns once per
   recording through the message log past 10 s, and the drawer shows the reading
   continuously, switching its strip to a warning tone past 5 s. The worker also
   logs one line per session
   (`live: streaming lag peak=… final=…`), which is how the reading is checked
   against what the user saw. Initial
   state also seeds
   `glossary_templates`; its event replaces that store snapshot after CRUD.
   Initial state's `first_run_offer` (`"fresh"` / `"stuck"` / `null`, absent in
   the dev mock) is mapped by the exported `bridge.applyFirstRunOffer(offer)`
   onto `guideState`: an offer opens the first-run guide wizard with that
   variant, anything else leaves it closed.
   `exit_confirm` asks the frontend to
   open the exit-confirm modal while analysis or Q&A is running.
   `analysis_phase` carries the live summary-generation phase for the Summary
   tab's loading card in two payload shapes: coarse phase dicts
   `{"phase": "send", "part": i, "parts": n}` (before each part request),
   `{"phase": "merge"}` (before the merge), `{"phase": "finalize"}` (after
   the result assembles), and `{"phase": "idle"}` (every exit path); and
   streaming delta dicts `{"type": "reasoning", "text": window}` (the full
   ≤350-char reasoning window, replaced each time, not a delta),
   `{"type": "content", "written": n, "part": i, "parts": n}` (cumulative
   accepted characters), and `{"type": "reset"}` (a retry attempt restarted —
   discard the tail; the counter is recomputed by the bridge, which keeps it
   cumulative across parts and the merge pass). Delta emissions are throttled
   to four per
   second by the bridge; `src/lib/analysisPhases.js` folds them into the
   `analysisPhase` store and ignores unknown `type`/`phase` values.
   `update` is a single structured state with `idle` / `checking` /
   `up_to_date` / `available` / `downloading` / `ready` / `error` /
   `unsupported`, release metadata, byte progress, localized error payload,
   and the installer-verification flag.
   `models_state` carries the full local-model snapshot (catalog with
   downloaded/disk_bytes per entry, `total_bytes`, `cache_path`,
   `active_whisper`, `has_hf_token`, and the current `download` object or
   `null`), plus the selected runtime's `version`, `preferred_version`,
   `installed` state, advertised protocol `capabilities`, setup size estimates,
   and `device`, `device_preference`, `nvidia_gpu`, and `active_device`; it is
   also part of `get_initial_state()`. `settings.local_device` is `auto`,
   `cuda`, or `cpu`; `set_local_device` returns the saved preference and mode.
   Switching to CPU while Room is active returns `mode: "call"` and emits a
   warning. `model_download` is a
   progress tick `{model_id, done_bytes, total_bytes, speed_bps, eta_seconds,
   state, error}` emitted at most 4×/second during an active download.
   `local_setup` carries the requested engine/mode, missing component list,
   combined download/disk sizes, credential flags, and its cancellable job
   state (`idle` / `running` / `cancelled` / `error` / `complete`). The same
   object is returned in initial state; `prompt_on_start` opens the consent
   dialog exactly when an installed build has not recorded a first-run choice.
   `models_state.live_streaming` contains the separately installed native
   runtime, Q4/Q5/Q8 GGUF catalog, active model, language/capability metadata,
    disk usage, and live component download state. The sibling
    `diarization_available` flag is the backend's exact pyannote/runtime/device
    check and therefore remains true for a Groq final engine when local speaker
    separation is available. `live_download` is its
   rate-limited progress event; runtime and models remain independent downloads.
   Initial state also exposes the fixed public `contact` display payload
   (`name`, `telegram`, `email`). The allowlisted contact bridge methods copy
   only the configured Telegram username and email address to the clipboard,
   so the frontend cannot pass an arbitrary value.
   The legacy `has_wav` event/key means “retryable source audio exists” and
   remains unchanged for bridge compatibility; it covers WAV, FLAC, and Opus.
   The recording `state` event additionally uses `save_error` when Stop froze
   capture but could not persist every source track. The failed
   `stop_recording` result carries `retryable: true` and `completed_tracks`;
   Retry calls the same method again for the retained backend session.
   `partial` carries the live (in-recording) transcript during Call/Online-room
   live transcription: `(stem, [segments], "call")` — the same three base
   items as `done`. Each payload carries only the newly transcribed
   window's segments; the dispatcher appends them to the `liveTranscript`
   store and keeps the merged list sorted by `start`, so a long chunked call
   does not re-send the whole draft on every window. The `LivePanel` drawer
   shows it without touching the final `transcript` store. `done` accepts an
   optional fourth metadata item `{draft, finalizing, duration}`; final
   transcription includes the new segment-end duration so a re-transcribed
   saved meeting replaces its previous duration instead of displaying the old
   one. Legacy three-item
   payloads are final. The initial bridge state includes
   `transcript_is_draft`. A draft save emits `draft_saved`; loading a saved
   transcript emits `transcript_draft` so the badge survives app restarts.
   True streaming instead emits `live_delta` with `generation`, channel,
   append-only `committed` segments, and a replaceable `unstable` tail. The
   dispatcher ignores stale generations, appends committed text once, and stores
   tails separately so corrected native hypotheses never duplicate words; a
   delta whose generation is *newer* than the adopted one supersedes it and
   clears the drawer, so a stale old-recording event drained right after a
   fast Stop→Start cannot deafen the new recording (generations are monotonic).
   The live list rows use stable per-segment keys, so an insert does not
   re-key every line below it. The
   backend may expose an unpunctuated committed prefix through that tail while
   it is still buffered; the prefix stays in the gray line alongside the
   replaceable suffix until a sentence/pause/final flush, so it cannot disappear
   in the gap before its durable segment arrives.
  No `evaluate_js` from background threads → no threading hazards.

The `level` event carries mic RMS (0–1) from the latest callback metadata; it
remains for compatibility and drives the record-button ring. `channel_health`
adds log-scaled `me` / `them` levels plus `ok` / `silent` / `missing` states.
`capture_warning` is a persistent banner. Its payload is either the empty string
or a non-empty list of locale-agnostic messages, one per failed channel; empty
lists are normalized away and `$msg` joins real messages for display. `devices`
refreshes the selectors when Auto resolves a new Windows output.

### Initial state & payload shapes

`get_initial_state()` returns the full UI state. Mode and engine are returned as
**keys** (`mode` = `"call"`/`"room"`/`"online"`,
`engine` = `"local"`/`"groq"`/`"nemotron"`/`"native"`), and the
selectable options are **key lists** (`mode_values`, `engine_values`, plus
`groq_model_values` for the Cloud half of the sidebar's grouped model list);
`local_engine` (`"local"`/`"nemotron"`/`"native"`) is the remembered local
engine the sidebar Type toggle restores after a Cloud session, and the set of
selectable models follows the engine (`model_values`: Whisper sizes for local,
Groq models for cloud, Nemotron quants or Parakeet/GigaAM quants for their
native engines; the persisted `native_model` catalog id is part of initial
state). Device
lists are arrays of objects `{name, automatic}` (`mic_values` / `loopback_values`),
with the currently chosen device name in `mic` / `loopback` and an Auto flag in
`loopback_auto`. The active interface locale is in `ui_language`
(`"en"`, `"ru"`, `"de"`, `"es"`, `"fr"`, `"pt"`, `"zh"`, `"ja"`, `"ko"`,
`"tr"`, `"it"`, `"pl"`, `"uk"`, `"id"`, or `"vi"`); both the initial client
state and document language default to English until the backend supplies an
explicitly saved choice. `animations` (default `true`) is the persisted
Settings → Appearance "Animations" preference: when `false`, decorative motion
is disabled app-wide via a `motion-off` class on `<html>` (the OS
`prefers-reduced-motion` signal still applies independently). Spinners,
progress indicators, live meters, and state colors always keep working.
Analysis state
includes `analysis_provider`, `openrouter_model`, `custom_api_base_url`,
`custom_api_model`, and `analysis_focus` (the saved section/emphasis default);
`local_setup` describes optional local requirements, and
`get_credentials()` separately returns the masked-field
sources including optional `CUSTOM_API_KEY`. `CEREBRAS_API_KEY` is a
first-class key card too; `save_credentials` / `verify_credentials` accept an
optional `cerebras` argument next to `groq`/`hf`/`openrouter`. `set_mode` / `set_engine` take a
**key**; `set_engine` additionally accepts an optional second `model`
argument — a validated model for the *target* engine (the first-run guide's
`set_engine('local', 'small')`), selected and persisted before the readiness
plan is built, so the returned dialog and its installer price the promised
model; invalid values are ignored and `needs_local_setup` never switches the
engine. `set_engine` is the one atomic model-selection call behind the
sidebar's Type + Model flow: it applies the model-responsibility coupling (a
local engine updates `local_engine`; `nemotron` forces
`live_transcription=true` + `live_transcription_method="streaming"`;
`native` forces `live_transcription=false` +
`live_transcription_method="chunked"`; `local`/`groq` coerce `streaming` to
`chunked`), emits the changed fields, and
returns `{ok, engine, model, local_engine, live_transcription,
live_transcription_method}` (the frontend merges those, so one pick can never
leave a stale live mode). `set_live_transcription` is a no-op while the engine
is `nemotron` or `native`, and `set_live_transcription_method("streaming")` on
`local`/`groq`/`native` returns the locale-agnostic
`{ok: false, error: {key: "error.streamingNotSupported"}}` payload. In
installed builds they may return
`{ok: false, needs_local_setup: true, local_setup}` without changing the
current selection. `get_local_setup_plan(engine, mode, whisper_model?)`
prices an optional explicit Whisper size in its disclosure without
persisting it (the guide's card promises whisper-small while the settings
default is large-v3-turbo). `set_ui_language` takes a locale key and persists it. The
initial state also returns the configured global hotkeys
(`global_hotkey_start` and `global_hotkey_stop`; an empty value disables that
action), the global `glossary` list and the ephemeral,
non-persisted per-meeting `meeting_glossary` list; the bridge mirrors any change
to the latter through `set_meeting_glossary` so the transcription prompt always
reflects the current chips. Pending glossary, `themName`, and `meetingTitle` values survive the
start of recording/import and are cleared by `meeting_context` after successful
final transcription or when a different saved meeting is loaded; the event
payload carries the three values (`meeting_glossary`, `them_name`,
`meeting_title`) plus `loaded` (bool) and `mode` (`call`/`room`/`online`), so
`meetingMetaLoaded` / `meetingMetaMode` let the sidebar tell "editing pending
context for the next recording" from "editing the saved meeting that is open":
for a loaded meeting the fields are prefilled from the saved files and each
change is persisted straight into that meeting (`set_them_name` rewrites the
saved Call "them" role segments; `set_meeting_title` writes the
`.meta.json`). A `them_name` that is literally `them`/`me` is the frozen role
token for "no name was set" (see `diarize/assign.py`); the bridge sanitizes it
to an empty value (`sanitizeRoleName`) so the sidebar field shows its
placeholder instead of reading as if the interlocutor is named "Them".
Transcripts keep the role token as their visible label by design.

User-facing events (`status`, `warn`, `error`, `capture_warning`) and method-error
returns (`{"ok": False, "error": ...}`) carry **locale-agnostic message payloads**
of the shape `{"key": "<i18n key>", "params": {...}}`. Persistent state retains
the raw payload and components unwrap it through `$msg` only while rendering, so
already-visible statuses, warnings, and errors immediately follow a locale
switch. Raw string payloads (dev API / legacy) pass through untouched.
`channel_health` events contain the same `{key, params}` message on each channel's
`message` field. The backend never performs translation — every human-readable
string lives in the frontend dictionary.

## `frontend/` structure

- `src/App.svelte` — layout: `TopBar` + `Sidebar` + `content` (`Recorder` /
  `HistoryView` / `MeetingWorkspace`, toggled by the `view` store) + `RightSidebar` +
  `SettingsDialog`, `UpdateDialog`, `MessagesDialog`, `LocalSetupDialog`,
  `FirstRunGuide`, and the
  single global `Toasts` feedback layer above modal dialogs. The Space-bar
  start/stop shortcut is suppressed while the first-run guide is open. Switching `view` replays a
  quiet 180 ms fade-and-rise on the content via the shared `.mount-fade`
  utility; it is killed by the `motion-off` kill-list and
  `prefers-reduced-motion`.
- `src/lib/bridge.js` — wraps `window.pywebview.api`, poll loop, and toast
   helper. `showToast(message, kind, target)` shows the four-second banner and,
   for `error` / `warn`, also records the same payload in the session message log
   (`pushMessage`); `target` is an optional `{view, meetingTab}` the log uses to
   jump back. Backend `warn` / `error` events and the component-level history
   toasts all flow through it, so every problem reaches the log without editing
   each call site. Startup waits for the real `pywebviewready` event before reading
   initial settings. The fake browser API exists only behind Vite's compile-time
   `DEV` flag after a short grace period, so it is removed from production
   bundles and cannot replace restored preferences with development defaults.
 - `src/lib/i18n/` — **single source of truth** for all UI text, split into:
   `index.js` (public API: `messages`, `UI_LANGUAGES`, `translate`, `translatePlural`,
   `translateMsg`), `interpolate.js` (`{{param}}`, `{{#if n > 1}}…{{/if}}`
   numeric comparison, and a plain truthiness `{{#if param}}…{{/if}}` whose
   body renders only when the param is present and non-empty — used for
   optional trailing segments such as the summary footer's usage label), `plural.js` (locale-specific plural rule table), and one flat
   key-value dictionary per supported locale under `locales/`. Feature-scoped
   blocks keep cross-locale contracts reviewable in one file — the
   Nemotron-engine strings (engine label, guide hardware detection/card,
   offline-final status/provenance, room-fallback warning, improve-picker and
   setup-component keys) live in `locales/nemotron-feature.js` and spread into
   all 15 locale dictionaries, the native offline-engine strings (engine
   label, Parakeet/GigaAM model group, final-only notes, setup component, and
   the unsupported-language fallback warning) live in
   `locales/native-feature.js` the same way, the message-log strings
   (`messages.title`/`hint`/`empty`/`clear`/`open`/`close`) live in
   `locales/messages-feature.js` the same way, the live lag strings
   (`live.behind`, `live.behindHint`) in the `resources` block of
   `locales/live-feature.js` — the same block that already carries the live
   start/warning messages — and the glossary counter/hub/editor strings
   (`glossary.counterTerms`/`counterPrompt`/`counterTruncated`,
   `glossary.manage`/`search`/`addTerm`/`edit`/`empty`) live in
   `locales/glossary-feature.js` the same way. Pluralization
   covers the supported one/few/many/other rules; East Asian, Indonesian, and
   Vietnamese use `other`. Adding a language requires a dictionary, a plural
   rule, `UI_LANGUAGES`, and the matching backend `config.UI_LANGUAGES` entry.
 - `src/lib/i18n.svelte.js` — reactive locale wrapper over `i18n/index.js`. Exposes the
   active `locale` writable store and the `t`, `nt`, and `msg` derived translator
   stores, consumed in Svelte templates as `$t`, `$nt`, and `$msg`. Plain
   imperative modules use `tNow` / `msgNow` for short-lived text. The locale is
   initialized from `get_initial_state().ui_language` and updated by the Settings
   language selector (which calls `api.set_ui_language`); the Vite development
   bridge mirrors that setter so local browser testing exercises the same flow.
 - `src/lib/focus-trap.js` — pure first-control, Tab-cycle, and focus-restore
   helpers used by the exit-confirm and message-log dialogs.
 - `src/lib/shortcuts.js` — pure `spaceShortcutAllowed(target, modalOpen)` gate
   for the global Space start/stop shortcut: any open modal, text field, or
   contenteditable target owns the key instead.
 - `src/lib/analysisPhases.js` — pure reducer for the live summary-generation
   phases. `PHASES` is the canonical `['send', 'reason', 'write', 'merge',
   'finalize']` order; `visiblePhases(parts)` hides `merge` for single-part
   runs; `createPhaseState(parts)` seeds `{parts, phase: 'send', part: 1,
   tail: '', written: 0}`; `applyPhaseEvent(state, event)` folds one bridge
   `analysis_phase` payload into a new state — `send` sets phase/part/parts,
   `reasoning` sets phase `reason` and REPLACES the ≤350-char tail (the
   bridge sends the full window each time, never a delta), `content` sets
   phase `write` plus the cumulative `written` counter, `merge`/`finalize`
   set their phase, `reset` discards the tail (the counter stays — the
   bridge emits cumulative totals across parts and the merge pass and
   restarts it only on a true retry), `idle` returns `null`, and unknown
   `type`/`phase` values are ignored (forward compatibility); reasoning and
   content deltas arriving during the merge pass refresh tail/counter
   without pulling the stepper back from Merging.
 - `src/lib/store.js` — writable Svelte stores (`settings`, `status`,
   `transcript`, `level`, `channelHealth`, `captureWarning`, `recState`,
   `recordingElapsed`, `transcriptionState`, `hasWav`, `hasTranscript`,
   `transcriptDraft`,
   `transcriptSaveState`, `analysis`, `analysisState`, `analysisError`,
   `analysisProgress`, `analysisPhase` (the live summary-generation state
   folded from `analysis_phase` events — `{parts, phase, part, tail,
   written}` or `null`; cleared on `idle`, on `analysis_state` leaving
   `running`, and on `analysis_done`), `transcriptionProgress`, `storage`, `meetings`, `currentMeeting`,
   `questionState`, `questionError`, `questionProgress`, `questionHistory`,
    `meetingTab`, `transcriptFocus`, `view`, `settingsOpen`, `liveTranscript`,
    `liveUnstable`,
    `liveLag` (seconds of speech the streaming drawer has no text for yet; fed by
    the `live_lag` event, reset to 0 when a measured session ends, and a start
    that fails before its first sample publishes no reading at all) and
    `liveLagKnown` (whether this recording is measured at all),
    `modelsState`, `modelDownload`, `localSetup`, `localSetupDialog`,
    `glossaryTemplates`,
    `themName`, `guideState`, `micTestLevel`, …),
    plus the `displayDuration` derived store (the open meeting's own duration
    when one exists, otherwise the capture timer) that both the recorder readout
    and the right-sidebar result meta read, the session message log
    (`messages` newest-first, `messagesUnread`, `messagesOpen`, `MESSAGE_LIMIT`)
    with its `pushMessage` / `markMessagesRead` / `clearMessages` helpers, and
    `resetRecordingUi()`. The message log is the durable counterpart of the
    four-second toast — see `MessagesDialog` — and deliberately survives
    `resetRecordingUi`, so starting a new recording does not discard a warning
    the user has not read. The
    explicit **New recording** action calls this
    reset to clear the previous timer, levels, warning, transcript, analysis/Q&A,
    save flags, and current-meeting identity before returning to the recorder.
    Persisted history and source files are not deleted. It also clears the
    ephemeral `meetingGlossary` writable (the per-meeting term list) and the
    `themName` writable (the per-meeting "them" display name); `bridge.js`
    seeds it from `get_initial_state().meeting_glossary` and, once the bridge is
    ready, subscribes to it so every edit and every reset is mirrored to the
    backend via `set_meeting_glossary` — keeping the prompt in sync without a
    store→bridge import cycle or a readiness race. The `settings` default
    includes `me_name: ''` (global "me" display name). `guideState` drives the
    first-run guide wizard (`open`, `variant` fresh/stuck/settings, the
    mic → path step-machine fields of `lib/guide.js`, and the
    local/cloud path choice); `bridge.applyFirstRunOffer(offer)` maps
    `get_initial_state().first_run_offer` onto it at startup, and `micTestLevel`
    mirrors the mic probe's `mic_test_level` RMS events for the mic-check step.
 - `src/lib/speaker.js` — pure speaker resolver: a custom `speaker_name` wins;
   Room/import `speaker_id` values fall back to `Speaker N` (localized by the
   transcript component), and Call segments retain the live `meName` /
   `themName` fallback. Internal role keys are never renamed.
- `src/lib/recorder.js` — recording-control wrappers (`start` / `stop` /
  `retrySave` / `pause` / `transcribe` / `save` / `analyze` / `saveAnalysis` /
  `askQuestion`). `askQuestion` / `askLiveQuestion` fold the bridge's
  `recent_questions` payload back into the settings store so the
  suggestion chips react without a full settings reload. `start` / `stop`
  take an explicit origin (`'mouse'` record
  button / `'keyboard'` in-app Space / `'hotkey'` global hotkey): a mouse
  start shows the start-hotkey toast, a mouse stop the stop-hotkey toast
  (`recorder.hotkeyStartHint` / `recorder.hotkeyStopHint`, the user's actual
  binding), each capped once per session and retired for good the first time
  the user acts from the keyboard; skipped while either hotkey is disabled.
  Transcript saving exposes `idle` / `saving` / `saved` UI
  feedback and reports `saved` only after the bridge confirms both output
  files. Concurrent button, Space-key, and global-hotkey starts share one
  in-flight bridge promise; the backend independently rejects a concurrent
  admission before capture or native Streaming state is created. Stop mirrors
  `saving` immediately before awaiting the bridge. A normal
  rejection restores the previous capture state; a retryable source-write
  failure moves to `save_error`, and `retrySave` calls `stop_recording` again
  without resuming capture. Start, import, UI reset, navigation, and
  configuration guards include that state, so no action can replace the
  backend-owned RAM session. The authoritative elapsed time comes from backend
  `timer` events, freezes when capture closes, and is only reset by a new Start
  (the backend's `timer` 0.0) or the explicit **New recording** reset — a
  transcription start no longer clears it. The readout and the right-sidebar
  result meta both render `displayDuration` (the open meeting's `duration` when
  one exists, else the frozen capture timer), so the two never disagree about
  which meeting they describe — and the readout's `recordingReadout` rounding
  keeps them agreeing to the second.
- `src/lib/format.js` — shared formatting helpers: `_hhmmss`, `recordingReadout`
  (the recorder readout as `HH:MM:SS`; floors while capturing so a live second
  is never shown ahead, and rounds like `formatDuration` once capture closes so
  the readout and the sidebar duration cannot differ by a second),
  `formatDateTime`
  (localized date/time), `formatDuration`, `displayModel` (human-friendly model
  name with `fallbackKey`), `formatBytes` (localized units, takes a `translate`
  fn), and `mask` (credential masking).
- `src/lib/clipboard.js` — `buildTranscriptText(segments, { withTimestamp })`
  (single source for `speaker: text` / `[HH:MM:SS] speaker: text` assembly) and
  `copyText(text)` (clipboard write with a hidden-textarea fallback).
- `src/lib/meeting.js` — shared timestamp normalization and navigation from a
  summary item or Q&A evidence back to the highlighted transcript segment.
- `src/lib/audio.js` — playback helpers for the source-audio player:
  `seekRequest` + `requestAudioSeek(seconds)` (a fresh request object per call,
  so seeking twice to the same second still fires) and `formatPlaybackTime`
  ("1:23" / "1:23:45"; invalid input clamps to "0:00").
- `src/lib/calendar.js` — pure calendar helpers for the history view:
  `meetingDay` / `meetingsByDay` (per-day heat counts), `monthGrid` (Monday-start
  grid), `dayHeat` (fixed month-independent heat buckets), and localized
  `weekdayLabels` / `monthLabel` / `dateLabel`. `weekdayLabels` prefers the
  compact `narrow` glyphs but falls back to `short` forms (пн, Mon) whenever
  the seven narrow labels collide (ru п/в/с, en T/S); CJK narrow sets such as
  月火水木金土日 are distinct and stay. The history recency filter also lives
  here: `periodStartKey` / `meetingInPeriod` implement the rolling
  `week`/`month`/`quarter` windows (the last 7/30/90 local days, today
  included); records without a usable date pass only `all`. The grouped list
  partition lives here too: `meetingRecencyBucket` / `meetingRecencyGroups`
  sort the filtered rows under Today / Yesterday / This week / This month /
  Earlier (first matching bucket wins, so on a Monday "yesterday" still
  claims Sunday; undated records land in "Earlier").
- `src/lib/transcription.js` — pure helpers for the processing UI:
  `decodeTranscriptionProgress` (phase + one global percent from the backend's
  per-phase 1000-unit progress pairs — the bar spans all phases, reaching
  100% only at the end of the last phase, so multi-track runs never spike to
  100% per track), `transcriptionLabelKey` (i18n key for
  the loading-model / diarizing / mic-then-system stages), and
  `transcriptionModelLabel` (names the engine + model that produced a
  transcript for the history chip — `Nemotron 3.5 0.6B · Q4`,
  `WhisperX · large-v3-turbo`, `Groq · …`, and native names like
  `Parakeet TDT 0.6B v3 · Q5`; for a meeting saved before the
  `engine` field existed it derives the engine from `method`/`model_id` — an
  `offline` method is Nemotron unless the id is a `parakeet-`/`gigaam-` native
  one — rather than guessing, and returns `''` when nothing can be named).
- `src/lib/analysis-providers.js` — the one provider list for the AI-models
  section: `ANALYSIS_PROVIDERS` (product label per provider key, untranslated
  by design so the surfaces that read it cannot drift). The AI section's
  accordions read it.
- `src/lib/models-view.js` — the one module allowed to decide what a model is
  called and how models are grouped, kept store-free so the models tab, the
  history chips, and the sidebar option builders cannot drift apart:
  `quantShort` / `quantFromModelId` (`Q4_K_M` → `Q4`),
  `nativeNameFromId` / `nativeModelLabel` (offline names, from `display_name` or
  the id prefix), `nemotronModelLabel`,
  `languageSummary` (one language → `EN`/`RU`, several → `multilingual`, a lone
  `auto` → no badge), `modelFamilies(models, {streaming, download})` (one entry
  per model family with its quants in catalog order, streaming families keyed by
  `family`, offline ones by `display_name`), `familyForModel`,
  `familyDefaultQuant`, `computeView(runtime, settings)` (resolved device, adapter
  name, VRAM, `runtimeReady`, and Call/Room/Online availability — Room and Online
  need a CUDA runtime), `recommendQuant(quants, vramBytes, {device})` (the
  per-family hardware grading: the largest quant whose working set — download
  size × a 1.25 residency factor — fits the VRAM; null without a VRAM reading,
  on a CPU device, or when nothing fits), `filterMatches` / `filterFamilies`
  for the tab's filter chips, and `missingRequirements(...)` (the "needs
  attention" reasons as i18n keys with their params and target group).
  `transcription.js` and
  `local-models.js` import their naming from here.
- `src/lib/local-models.js` — unified model-selection helpers. Pure option
  builders feed the sidebar's grouped dropdown: `whisperModelOptions(models,
  download)` (WhisperX sizes with downloaded/downloading state, byte size, and
  a single-language badge), `liveModelOptions(models, download)` (Nemotron
  streaming quants, same shape), `nativeModelOptions(models, download)` (the
  offline `streaming === false` catalog entries, labeled by `nativeModelLabel`
  from `display_name` + shortened quant — the same label the sidebar and
  Settings render), and `groqModelOptions(values)` (Cloud entries, always
  "downloaded"). The streaming builders drop offline entries and the native
  builder drops streaming ones, so the shared catalog never leaks across
  groups. `modelEngineFor(value, liveModels, groqValues, nativeModels)`
  classifies a value and `singleLanguageBadge(languages)` returns `''` unless
  exactly one language is declared. `selectTranscriptionModel(option)` is the
  one async pick flow: for a missing local model it asks the localized
  name/size-aware confirmation, calls the atomic `set_engine(engine, model)`,
  merges the coupled `local_engine`/live fields and remembers a native pick as
  `native_model` (`mergeEngineSelection(state, result)`, pure and unit-tested),
  then starts the explicit
  `download_model` / `download_live_model` (shared by Nemotron and native
  picks) after consent and reverts the selection on failure. `selectWhisperModel` /
  `offerActiveWhisperDownload` remain for the recorder's direct missing-Whisper
  offer, and `whisperModelEntry` prices the first-run guide's promised size.
  `modelDownloadRelevant(download, settings)` decides whether an active
  download/prewarm should block recording and model controls for the
  *currently selected* flow: a Whisper download or prewarm matters only on the
  Local engine, a Nemotron quant only on Nemotron, a native Parakeet/GigaAM
  file only on native, and a pyannote download only in Room/Online room modes.
  This is what lets the user flip to Groq/Call and record at once while a local
  model keeps warming. Its pure `modelCapabilityReadiness` helper also
  derives the Settings status strip from the selected flow, downloaded assets,
  and credential requirements: Groq/OpenRouter require their keys, a native
  flow needs its `native_model` downloaded in the offline catalog, while a
  Custom API may intentionally use a keyless localhost URL/model pair. The
  Improve picker comes from `improveOptions(models, liveModels, hasGroqKey)`
  (downloaded Whisper sizes + downloaded Nemotron quants + downloaded native
  offline models + Groq with a key),
  `defaultImproveChoice(choices, engine, model)` picks the effective default,
  and `improveChoiceCapabilities(choice)` reports that a Nemotron choice
  disables glossary and diarization while a native choice disables the
  glossary only (pyannote diarization still applies).
- `src/lib/glossary.js` — pure `normalizeGlossary(values)` (trim, collapse
  whitespace, per-term and total-count caps, case-insensitive de-duplication)
  shared by every flat glossary consumer so the stored value matches the
  backend. `MAX_TERMS` (250) / `MAX_TERM_CHARS` / `MAX_VARIANTS` /
  `MAX_PROMPT_CHARS` (1024) mirror the limits in `transcribe/glossary.py`.
  Structured-template helpers normalize canonical terms plus variants
  (`normalizeTemplateEntries`, `templateCanonicalTerms`, `mergeTemplateTerms`;
  `entryExcluded` reads the per-entry "exclude from prompt" flag, which
  `normalizeTemplateEntries` carries and only an explicit `false` sets) and
  flatten entries for prompt compatibility (`flattenTemplateEntries`;
  `flattenAllTerms` skips flag-excluded entries).
  `flattenAllTerms` / `glossaryBudget(values, extra, maxChars)` back the
  `GlossaryCounter` budget readout: an uncapped flattened term count plus a
  mirror of the backend `prompt_budget` that reports `promptChars`, the
  `included`/`excluded` term lists, the simulated `prompt` string, and the
  per-term `boundaries` cut line. The editor operations —
  `filterGlossaryEntries`, `addGlossaryEntry`, `setGlossaryEntry`,
  `removeGlossaryEntry`, `moveGlossaryEntry` (position = prompt priority),
  `toggleGlossaryPrompt` (exclude/re-include; re-enabling collapses back to
  the compact shape) — are pure list
  transforms behind `GlossaryEditor`; each returns a normalized mixed
  string/object entry list, so the component only ships the emitted array.
  `glossaryAutoApplyVisible(card, ctx)` gates the transcript workspace's
  auto-apply card: it renders only for the current meeting stem while no
  pass is running and the backend reported at least one replacement.
- `src/lib/guide.js` — pure first-run-guide step machine (mic → path)
  consumed by the first-run wizard: `GUIDE_STEPS` (`mic` → `path` → `personalize`), `nextStep`
  (next step id or `null` past the last), and `canAdvance(step, facts)`
  which gates each step on its own fact — mic needs `micSeen`, path needs
  `pathReady`. It also owns the hardware-matched local card facts:
  `guideLocalCardKind(hasNvidia)` returns `'whisper'` on an NVIDIA machine
  and `'nemotron'` otherwise, while `guideNemotronQuant(current, models)`
  keeps the current quant only when the live-streaming snapshot shows it
  downloaded and otherwise falls back to the Q4_K_M fresh-install default.
  The v1 scenario step is gone: mode stays whatever settings
  saved (call by default), and Room is picked in the sidebar.
- `src/components/TopBar.svelte` — frameless title bar: the single app identity
  (inline theme-aware `Logo.svelte`, title, and compact version), persistent
  available-update badge, and the message-log chip (count + warning-toned
  unread lamp, shown only once the log is non-empty; opens `MessagesDialog`),
  native window drag,
  minimize, and × buttons. The × action hides to the system tray;
  it does not stop an active recording or background operation. The tally lamp
  (`topbar.rec`) renders only while a session is actually live
  (recording/paused/saving) — idle shows no lamp at all. Both the tally and
  unread lamps compose the shared `.lamp` recipe.
- `src/components/Dialog.svelte` — shared modal shell (title/subtitle, icon,
  footer slots, backdrop/close wiring, focus handling); the exit-confirm,
  settings, update, local-setup, and first-run-guide dialogs build on it. An
  empty footer slot renders no footer strip (`:empty`), so conditional
  footer content does not leave a gap.
- `src/components/EmptyState.svelte` — shared tinted-icon empty state with
  title/description and optional extra content; used by history, summary, and
  questions views.
- `src/components/Expandable.svelte` — smooth grid-rows collapsible block
  (with `prefers-reduced-motion` support) used by the analysis-focus panel and
  the questions welcome state.
- `src/components/Sidebar.svelte` — primary nav (icon-only Settings toggle on
  the left, then recording / history items via `sidebar.recording` /
  `sidebar.history`), mode/language and mic/loopback selectors (all themed
  `Dropdown` listboxes), an explicit Auto
  system-output option, and a source-audio storage meter with confirmed
  cleanup. Transcription selection is one flow: a **Type** segment
  (`.type-seg`, Local/Cloud) and a single grouped **Model** dropdown built
  from `whisperModelOptions` + `liveModelOptions` + `nativeModelOptions`
  (Local groups: WhisperX, Nemotron, and the offline Parakeet/GigaAM group)
  or `groqModelOptions` (Cloud). Every pick goes through the atomic
  `selectTranscriptionModel` → `set_engine(engine, model)`; a missing model
  shows a download arrow (an inline spinner while downloading, percent on the
  trigger), a single-language model carries a short badge, and a missing local
  pick asks the localized name/size-aware confirmation before starting the
  explicit download. Switching Type selects Groq for Cloud and the remembered
  `local_engine` (Whisper, Nemotron, or native) for Local; the live section
  below shows only Off | By chunks for Whisper/Groq, while a Nemotron engine
  hides the segment and states that streaming is always on
  (`sidebar.liveAlwaysOn`) and a native engine states that it is final-only
  (`sidebar.nativeFinalOnly`).
  Start offers the same
  direct flow for an already-selected missing Whisper model. Only a missing
  Room/pyannote bundle opens Settings on Models via
  `desiredSettingsSection`. Installed builds await `set_mode` / `set_engine`;
  when the bridge returns `needs_local_setup`, the selector keeps its previous
  value and opens the combined Local Runtime consent dialog. Start uses the
  same structured response. No silent auto-download path remains.
  The model selector's lock (`modelLocked`) also goes through
  `modelDownloadRelevant`, so a background local prewarm never blocks picking a
  Groq model — only a download/prewarm relevant to the selected engine/mode
  locks it, plus a running live download on the Nemotron or native engine.
  It starts directly with controls instead of repeating app branding. The
  gauge fill interpolates hue indigo → amber → red as usage approaches and
  crosses the 5 GiB warning, and the card border gently pulses once over
  the limit. The Room and Online room options are disabled with a localized hint when the active
  runtime reports the CPU variant.
  Nemotron engine coupling: an informational hint
  (`sidebar.nemotronEngineHint`) appears under the Type segment, the Model
  dropdown carries the quants from the live-streaming snapshot (picking one
  calls `set_engine('nemotron', model)`), and missing-runtime/missing-GGUF
  states reuse the existing inline install rows
  behind the shared live-download machinery. The native engine mirrors that
  coupling: its own hint (`sidebar.nativeEngineHint`) and final-only note
  replace the live segment, and its offline Model group picks through
  `set_engine('native', model)`. The panel scrolls on the shared
  thin 6 px hairline rail (the app-wide scrollbar recipe).
- `src/components/Recorder.svelte` — tape-transport record button: a dark
  standby lens with a dim amber dot when idle, a lit red transport with the
  stop square while capturing (and briefly while saving), a mechanical
  two-phase latch snap on start/stop (dip → overshoot, one-shot) plus a
  pointer-down sink on every press, an engraved 60-tick dial bezel inside the
  level ring that is still at rest and smoothly "spools up" (reaching ~95% of
  full speed after ~3 s of hover) to a lively spin (~4 s/revolution) only
  while the pointer is over the button, decelerating back to a complete stop
  over ~10 s when it leaves (a rAF loop integrates the angle with asymmetric
  easing), and
  a capstan arc that sweeps the
  bezel while recording, slows to a crawl in silence and freezes while
  paused. The capstan sweep and the level ring are driven by one rAF loop
  from a low-pass-filtered mic level (LEVEL_TAU 0.18 s), and the reel's
  angular speed eases toward its level target (CAP_TAU 0.4 s) — the arcs
  glide and spool up/down naturally instead of restarting a CSS animation
  on every meter tick. While the pointer (or keyboard focus) stays on the
  lens, the 60 engraved ticks themselves wake in a growing arc: the first
  tick starts blinking immediately, the next neighbour joins every second,
  and so on until after 60 s of continuous attention all of them blink.
  Each awake tick is a sharp neon square wave — saturated amber, hard on/off
  — and the lit band sweeps around the ring, so a bright wave runs through
  the awake arc (an ambient attention meter that decays 3× faster once you
  leave; disabled under prefers-reduced-motion). Red strictly means
  capturing: model prewarm and the
  post-stop final pass keep the dark standby lens with a spinner (never red),
  and the busy transport stays at full opacity instead of the global disabled
  dimming. Plus timer, separate mic/system meters with a slow-decaying peak
  marker per channel (broadcast-style peak hold), persistent capture warning,
  and a one-word stage hint under the button (detailed saving/transcription
  progress and transcription error + Retry live in the right stage panel).
  A source-save failure replaces the lens with a retry icon and mounts a
  localized `status.saveError` alert plus `recorder.retry` action; it never
  relights the recording controls or resumes the meters.
  The record button is disabled and shows its loader only while a model
  download/prewarm is relevant to the selected flow (`modelDownloadRelevant`):
   a Whisper download/prewarm blocks only on Local, a pyannote download only in
   Room/Online room, so Groq/Call unlocks recording immediately even if a local model is
  still warming in the background. `recorder.start()` applies the same
  relevance guard to direct calls.
  The record button's idle breathing runs only before a session starts; once
  recording, the capstan arc is the single motion anchor and the button (and
  the paused state) stay still. In the compact live transport the capstan and
  the dial are hidden (they cannot read at 38 px) and the plain lit button
  remains. Under `prefers-reduced-motion` the latch snap, breathing, and
  capstan sweep are disabled — states stay color- and shape-only.
  The reduced-motion signal is reactive: it combines the OS
  `prefers-reduced-motion` media query with the persisted `settings.animations`
  preference via `motionReduced()` (`frontend/src/lib/motion.js`), and the rAF
  loop parks entirely (no frames scheduled) while idle under reduced motion,
  waking on capture.
   When live transcription is active (`liveActive`), the
   centered record UI morphs into a compact horizontal status bar at the top
   (small static dot + timer + two mini meters) with a smooth transition, and
   the `LivePanel` drawer (in normal flex flow, `flex: 1`) fills the remaining
   space below it. Outside that live layout the recorder owns vertical overflow
   and uses safe flex centering: normal windows keep the controls centered, while
   short windows align an oversized form to the top and make every control in the
   import card reachable by scrolling.
   While idle, a glossary-template picker can replace the visible per-meeting
   structured glossary before recording/import. It is hidden during capture;
   direct backend apply remains safe for the frozen final-pass context.
   In the idle state the recorder also shows a compact per-meeting glossary row
   — a quick-add input, an **Edit** action that opens `GlossaryHubDialog` in
   its meeting mode, and the shared `GlossaryCounter` — backed by the
   `meetingGlossary` store, which the bridge
   mirrors to the backend for the next transcription. The meeting title and
   "them" display-name inputs now live in the right sidebar (see below); a
   `meeting_context` event from Python clears the glossary, name, and title
   after transcription succeeds or when a different saved meeting becomes
   current.
    An idle Room or Online room instead shows a preflight **Maximum speakers** selector with
   Auto and 2–10 options. Its ephemeral `roomMaxSpeakers` store is read by
   button, Space-key, and global-hotkey starts, so the visible choice is frozen
   on the recording before capture begins.
   The idle state also exposes a "Transcribe audio files" action under the glossary
   field. It opens a native multi-select file picker (`pick_audio_files`); on a successful pick
   an inline card shows the chosen filename and (when a downloaded pyannote model
   and a non-CPU runtime make speaker diarization available) a "Separate
   speakers" toggle plus the same Auto/maximum selector, then starts via
   `transcribe_imported_file(path, with_diarization, max_speakers)`. When diarization is
   unavailable the card notes a plain-text transcript and the toggle is hidden —
   including on the Nemotron engine, whose imports decode through the offline
   replay as plain text (the backend also refuses a forced split with
   `error.nemotronNoDiarization`).
   The chosen file is copied into `recordings/` as `import_<unix_ts>_me.<ext>`,
   so retry, save, and cleanup stay compatible with the normal recording flow.
   The same button opens the picker with multi-select: picking several files
   (`pick_audio_files`) shows a **batch card** (`batchChoice` store) with the
   file list and the same split/max-speaker controls applied to the whole
   batch, then starts via `transcribe_imported_batch(paths, with_diarization,
   max_speakers)`. The batch runs as a background job that never touches the
   current workspace; a progress panel (`batch` store) shows the overall bar,
   a per-file status list (pending/running/done/failed/cancelled, live percent
   on the running row, translated error on failed rows), a "Stop batch" button
   (`cancel_batch`), and — once `ready` — a summary plus an "Open" link per
   saved result that loads that meeting via `load_meeting(stem)`. Each result
   is auto-saved to `output/` under a filename-derived stem and appears in the
   meeting history immediately.
- `src/components/HistoryView.svelte` — searchable, newest-first list of saved
  transcript JSON files with title/date/text/speaker/model search, date,
  duration, segment count, excerpt, summary badge, a direct copy action, plus
  delete, rename, and refresh controls. Each row also shows the engine and model
  that produced its transcript (a quiet mono chip from
  `transcription.js:transcriptionModelLabel`, omitted when a meeting carries no
  provenance). Delete and rename go through themed
  `ConfirmDialog` instances (state-driven targets) instead of the OS-drawn
  `window.confirm` / `window.prompt`, which ignored the app's CSS theme. A
  per-day heat **calendar panel**
  (`MeetingsCalendar.svelte`, driven by `calendar.js`) filters the list to the
  selected day (combined with text search as AND). A rolling recency segment
  (**All / Week / Month / 3 months** — the last 7/30/90 local days,
  `calendar.js:periodStartKey`/`meetingInPeriod`) sits in the same row as the
  calendar toggle and composes with the day and the search as AND; records
  without a usable date are excluded from an active period. The list renders
  as recency groups under mono silk-screen heads (Today / Yesterday /
  This week / This month / Earlier, each with a count from
  `calendar.js:meetingRecencyGroups`) that scroll in flow with the ledger —
  deliberately not sticky, so a bordered card is never sliced mid-air on a
  group boundary; copy, rename, and delete reveal on row
  hover or keyboard focus, so the rest state carries no repeated icons. Copy loads
  and formats the full saved transcript in Python, avoiding a large text payload
  over the JS bridge. Opening an item restores its transcript and optional
  saved analysis; malformed files are omitted without breaking the list.
- `src/components/ConfirmDialog.svelte` — reusable themed replacement for
  `window.confirm` / `window.prompt`: the shared `Dialog` shell (so it follows
  the studio/indigo style and dark/light theme via CSS variables), a message,
  an optional single-line input (prompt mode), Cancel + Confirm footer buttons
  with a `danger` red variant, focus trapping, and Escape-to-close. Used by the
  history view for rename (prompt) and delete (danger confirm).
- `src/lib/confirm.js` + `src/components/ConfirmHost.svelte` — the programmatic
  side of the same dialog: `confirmDialog(options)` stores a request and
  returns a promise; the global `ConfirmHost` (mounted in App.svelte above
  every other modal) renders it and `resolveConfirm(value)` settles the
  promise. This replaced every remaining `window.confirm` — the sidebar and
  recorder model-download confirmations (`selectTranscriptionModel` /
  `selectWhisperModel` in `lib/local-models.js`),
  the sidebar source-audio cleanup, and Settings' delete-model /
  clear-all-models / paid-model / data-training consents. Generic `dialog.*`
  i18n keys supply the labels.
- `src/components/MeetingsCalendar.svelte` — month heat calendar in the history
  view; each day's intensity reflects the number of meetings saved that day
  (fixed month-independent buckets): a warm digit plus a faint same-hue cell
  tint (8–30%) as a luminance-independent cue, with month navigation and
  localized weekday/month labels. The 340px plate is centered in its column.
  Styled as a desk date plate: engraved module face
  (same as the sidebar racks), IBM Plex Mono day numerals and month readout,
  silk-screen weekday initials, and a `.mount-fade` replayed on month
  changes (killed by `motion-off` / `prefers-reduced-motion`).
- `src/components/RightSidebar.svelte` — a **Meeting details** block plus a
  single context **stage panel**, scrolling on the shared app-wide thin
  hairline rail. The meeting block holds the meeting-name
  input and (Call mode only) the interlocutor-name input; both are editable
  while idle, recording, or paused, hidden during saving, `save_error`, and the
  final transcription pass (the Stop freeze), and cleared via `meeting_context` for
  the next meeting. Each keystroke mirrors to the bridge via `set_meeting_title`
  and `set_them_name`; the title is persisted with the auto-saved or manually
  saved meeting. While a **saved meeting is open** (`meetingMetaLoaded` from
  the `meeting_context` payload) the fields edit that meeting instead: they are
  prefilled with its persisted title and (Call mode, from `meetingMetaMode`)
  frozen "them" name, and changes persist on a short debounce — the backend
  rewrites the transcript / `.meta.json`, emits `meeting_history`, and returns
  the updated segments which the sidebar applies to the workspace transcript;
  on a failed write the field is restored to the backend's value. When the open
  meeting still has source audio, a compact **audio player**
  (`AudioPlayer.svelte`, fed by `get_meeting_audio`) sits under the stage panel:
  play/pause, a clickable scrubber, and a clock, with the Call me/them tracks
  played in sync; a transcript timestamp double-click seeks there and keeps
  playing (`lib/audio.js:requestAudioSeek`). It disappears when the audio is
  gone. The stage panel is one
  card whose body cross-fades between the session stage (idle prompt → live
  recording status → saving → source-save error + Retry → model download
  progress → model download error →
  model prewarming ("Loading … into memory…" while the WhisperX engine
  initialises in VRAM in the background, triggered by the sidebar's model
  picker via `set_model` when the picked Whisper size is already on disk) →
  transcribing progress bar + localized Cancel action → transcription error + Retry → result passport
  with Save / Transcribe-again / Open-folder → source-ready primary transcribe).
  Stage priority: recording > paused > saving > saveError > modelDownload >
  modelDownloadError > modelPrewarm > transcribing > error > ready > wav >
  empty.
  The `modelDownload` / `modelPrewarm` stages are shown only when the active
  download/prewarm is relevant to the selected engine/mode
  (`modelDownloadRelevant`); otherwise — e.g. after switching to Groq/Call — the
  stage skips straight past them so the "Loading …" spinner disappears and the
  center record button is free even while a local model warms in the background.
  `models_state.download.state` can be `"running" | "prewarming" | "error" | null`;
  the matching i18n keys are `rightbar.modelDownloading` / `rightbar.modelPrewarming` /
  `rightbar.modelDownloadError`. It owns the detailed processing status (progress
  + error) that the center used to show, so processing is narrated in exactly
  one place.
  The **background-job chip** pinned at the sidebar's bottom narrates
  analysis/Q&A work: the summary chip shows for the whole analysis run, while
  the question chip appears only once the user is actually away from the
  Questions tab — the meeting workspace is the active view (`view ===
  'transcript'`) AND the tab is selected; leaving through the nav
  (recorder/history) keeps `meetingTab` at `'questions'`, which does not
  count as watching it. When the
  answer lands unseen, the chip turns into an **answer ready** jump: a button
  that reopens the meeting on the Questions tab and retires.
  `questionAnswerSeen` flips to false
  when a question starts and back to true when the Questions tab is on screen
  at ready time or the chip is clicked.
  While transcription is active the panel also exposes a localized Cancel
  action. It calls `cancel_transcription`; the previous transcript and meeting
  context are restored immediately while any late worker result is discarded.
  Its result passport uses the saved meeting duration while idle, shows a
  zeroed duration during re-transcription, and adopts the final `done` duration
  when the new transcript arrives. No numbered section headers, no redundant
  audio badge or always-visible button list; the
  numbered `2`/`3` headers and the static PROCESSING/RESULTS cards are gone.
  Recording transport (start/stop/pause) still lives ONLY in `Recorder.svelte`.
  A completed transcript can be saved while analysis or Q&A runs in the
  background (the background-job strip stays pinned at the bottom), and the Save
  icon turns into a check only after a successful write; draft transcripts keep
  Save disabled with the draft-blocked hint. The source-ready action is a flat row
  inside the stage card, avoiding a redundant nested card frame while retaining
  hover and keyboard-focus feedback. The live-recording indicator is the shared
  large lamp (12px): record-red while capturing, pause-amber on pause,
  static (color alone signals capture) so the recording screen keeps
  a single motion anchor — the capstan arc around the center button.
  - `src/components/MeetingWorkspace.svelte` — persistent tab shell for the
    transcript, summary, question, and participation views; tab badges expose
    summary readiness and question count. A running analysis or Q&A is narrated
    in the right stage panel and the titlebar status line, and is deliberately
    not repeated as a pulsing tab lamp. Workspace actions export the saved
    meeting as one Markdown file (including the current generated analysis even
    before its separate save) and open the results folder containing the
    generated `.export.md` file.
 - `src/components/ParticipationView.svelte` — read-only talk-time analytics
   (the fourth "Participation" tab), computed purely in the frontend by
   `src/lib/talktime.js` from the transcript segments already in memory:
   a speech summary (speech of total, silence), a legend + timeline ribbon,
   and one aligned row per speaker with share of total speech (sums to 100%),
   talk time, words/min, phrase count, and average phrase length. Long
   low-density fragments (≥ 60 s under 30 words/min, e.g. a torn alignment)
   are excluded from every metric, counted in a note, and hatched on the
   ribbon. Nothing is written to disk, sent over the bridge, or included in
   analysis prompts/exports by construction; a transcript without speaker
   labels shows an explanatory empty card.
 - `src/components/TranscriptView.svelte` — focused transcript with search,
   copy, explicitly enabled native text selection, and one unified Room/import
   naming editor. It lists every detected `speaker_id` separately as localized
   `Speaker 1`, `Speaker 2`, ... with a sample turn and optional custom name.
   When diarization is absent it shows one field plus an explicit whole-
   transcript warning; the separate "Who is who" control has been removed.
   It also renders `transcriptionWarning` persistently when text succeeded but
   the requested speaker-separation pass failed or returned no labeled turns.
   a **New recording** action that clears the workspace draft, persistent
   incomplete-capture warning, a persistent Draft badge, live-draft banners
   for finalizing and final-pass failure, and temporary source
   highlighting after a timestamp jump. A double-click on a transcript
   `[HH:MM:SS]` timestamp asks the right-sidebar player to seek there and keep
   playing (`requestAudioSeek`); the affordance appears only while source audio
   exists. Speaker labels are
   color-coded (indigo for `me`, amber for `them`); the displayed name comes
   from `speakerLabel(...)` (custom display names), while the color class still
   keys off the stable role. Segments whose timestamp
   matches an analysis decision or task carry a colored left border and faint
    tint (indigo for decisions, emerald for tasks) so the transcript visibly
    carries forward from the analysis. Its glossary-template action previews
    canonical-spelling changes, applies them with one-level Undo, or confirms a
    source-audio re-transcription. A `glossary_auto_applied` event (Quick,
    final, or Improved commit rewrote variants through the deterministic post
    pass) surfaces as a card with the per-term ×count line and the same
    one-level Undo; it is cleared when a new capture starts, a new pass runs,
    or the meeting stem changes. A `quality=quick` provenance card explains
    that the text is complete but can be improved, shows its live method/model,
    and opens `ImproveTranscriptDialog` (fed with the downloaded Whisper
    sizes, Nemotron quants, and Groq-with-key choices) while retained source
    audio exists.
    Provenance has three tiers: on the Nemotron engine the quick notice
    instead offers **Decode offline (better draft)** (`quick.runFinal`, shown
    while source audio exists) which triggers the offline final pass. A
    `quality=final` transcript shows no persistent card: the provenance
    explanation lives at the moment of decision — `ImproveTranscriptDialog`
    carries a one-line `improve.finalDraftHint` (the workspace passes
    `finalQuality`) noting the text is an offline decode and that glossary
    Improve reaches reference accuracy; the improved state is head-row-only.
    These controls are disabled during analysis
    or Q&A as well as recording/transcription/save work.
- `src/components/SummaryView.svelte` — dedicated empty/loading/error/ready
  states. The empty state is a title + description plus one icon-free action
  row (`.start-row`): a **Reasoning: on/off** toggle and the Create button.
  The **Reasoning: on/off**
  toggle (in the ready actions and next to the empty-state Create button)
  persists `analysis_reasoning` through `set_analysis_reasoning` — off makes
  the summary request carry the provider's reasoning-off switch so
  hybrid-reasoning models answer in seconds. The loading state is a live
  **phase card** mirroring `mockups/summary-phases.html`: a silk-screen
  stepper (`summary.phaseSend/Reason/Write/Merge/Finalize`; current step
  pulses a dot, passed steps show a tick, and `merge` appears only when
  `parts > 1` via `visiblePhases`), a 56 px icon square crossfading
  `SendHorizontal/Brain/PenLine/GitMerge/ListChecks` (lucide-svelte) with a
  breathing glow while the phase is send/reason/write, the model's live
  reasoning tail (mono, accent left border, top fade, bottom-pinned, shown
  while the tail is non-empty), a shimmer skeleton during the write phase
  with a plural-aware accepted-characters counter (`summary.phaseWritten`
  via `$nt`), and the parts meter (`analysisProgress` fill with a flow
  stripe, 18 % indeterminate hold for single-part runs) plus a 100 ms
  elapsed clock that runs only while `analysisState === 'running'` and is
  cleared on destroy; `prefers-reduced-motion` (and the app-wide
  `motion-off` class) disables the pulse/breath/shimmer/flow/caret
  animations. Before the first `analysis_phase` event the card shows the
  `summary.phaseIdle` "thinking" line. The loading state keeps the **Cancel**
  button that calls `cancel_analysis` (the backend releases the slot
  immediately and emits `analysis_state=idle` + a `status.analysisCancelled`
  toast, so the UI returns to its input-ready state at once and a new summary
  can be started right away; a previously ready summary, if any, re-renders).
  The button is styled with the danger palette (`--danger-border`/text) and a
  hover so it reads as an active action, not an inert label. Ready output is one
  continuous document for the overview, decisions, tasks, questions, and
  chapters; inline timestamp links navigate to the corresponding transcript
  fragment. A focus panel (via `Expandable`) lets the user choose which
  sections to generate, an emphasis level, and free-form instructions; the
  choice can be saved as the default through `set_analysis_focus_default` and
  is persisted as `settings.analysis_focus`. The footer shows the model's
  human-friendly name (`model_name`, e.g. "Cohere: North Mini Code (free)")
  and falls back to the raw `model` id when the name is missing; when the
  analysis pipeline reported provider usage (`usage.total_tokens`, optional
  `cost_usd`), it appends a localized token count (`summary.token` plural) and
  the dollar cost (two decimals, three below $0.01) — old analyses without
  `usage` render the footer exactly as before.
 - `src/components/QuestionsView.svelte` — chat-style grounded Q&A with the
   user's own recent questions as suggestions (`settings.recent_questions`
   — seeded at startup through `get_initial_state`, folded in after each ask
   by the bridge's returned ring — replaces the stock starter prompts, and
   only in the fully clean empty
   state — a conversation never grows suggestion rows; a chip click
   refills the composer, never sends), a fixed composer, per-answer model
   metadata (preferring the friendly
   `model_name` over the raw id), retry state, and clickable evidence excerpts
   (speaker labels resolved via `speakerLabel`).
   Its send action uses an unambiguous upward arrow. The loading-answer row has
   a **Cancel** button that calls `cancel_question` (the backend frees the slot
   at once, the pending answer is discarded, state returns to `idle`, and a
   `status.questionCancelled` toast is shown; styled with the danger palette).
- `src/components/SettingsDialog.svelte` — modal: API-key CRUD with per-key
   verification status (Groq + HF + OpenRouter, plus optional Custom API key),
   organized into six tabs — Models, AI models, Transcription, Appearance, API
   keys, and General. The Models and AI-models bodies live in their own section
   components (`SettingsModelsSection.svelte`, `SettingsAiSection.svelte`): the
   dialog renders one branch per section and passes the saved-credential
   readiness down, so the two tabs no longer share one conditional body kept
   apart by `hidden=` attributes. Models opens with a compute card (detected
   adapter + VRAM, what Call/Room/Online the resolved device enables, the
   Auto/NVIDIA/CPU preference), a conditional "needs attention" card whose
   reasons jump to the group that fixes them (or to the keys/AI tabs), filter
   chips (All / WhisperX / Nemotron / Parakeet-GigaAM / Speakers), and the five
   model groups — always rendered, never gated by the live toggle. Rows select
   through the same `selectTranscriptionModel` flow as the Sidebar. Active
   models carry an Active badge. The dialog is styled as a console
    service panel: the left nav is a channel-strip patch bay where each
    section is a silk-screened mono label (uppercase, tracked) with a lamp
    LED that lights while the section is patched (active). The patched row is
    a single sliding accent plate — the language-chip treatment: accent fill,
    on-accent ink, soft lamp shadow — instead of a per-button accent strip:
    `lib/settings-nav.js` owns the row order and the plate translates by
    `--nav-active` over the 38px row + 4px gap stride (280 ms); the narrow
    horizontal nav drops the plate for a static accent fill. Active model
    cards and Appearance style cards keep the lighter accent hairline + 7%
    tint, without a side strip. The dialog's tracked controls (theme, dark/
    light, recording format, AI-model filter) and the language chips compose
    the shared `.seg-control` / `.choice-chip` primitives instead of local
    copies. The dialog header shows the active section as
    a subtitle (SETTINGS → MODELS). Switching sections replays a quiet 180 ms
    fade-and-rise on the content via the shared `.mount-fade` utility;
    it is killed by the app-wide `motion-off` kill-list and by
    `prefers-reduced-motion` (which also freezes the plate slide). The **Models**
    tab combines the AI-models provider list (below) with a **Local models**
    group. The Transcription tab holds the global structured glossary
    as a compact summary card — the shared `GlossaryCounter` plus a
    `glossary.manage` button that opens `GlossaryHubDialog`, and the
    `glossary.autoApply` toggle persisted via `set_glossary_auto_apply` —
    rather than an
    inline editor, a **Speakers**
    preference group with a "me" display-name input persisted via `set_me_name`
    (empty shows the default "me"), the per-meeting field on the recorder, and
    the **Live transcription** group. It is management-only: a per-model note
    (Nemotron always streams live; Whisper and Groq follow the sidebar's model
    choice), the chunk cadence for every model, and the post-Stop policy (Ask,
    auto-improve, keep Quick — with nothing highlighted for the `auto`
    sentinel on `nemotron` or `native`, whose offline pass is the only
    transcript it has). Live on/off, method, and streaming-model
     selection live in the Sidebar's unified model picker, not here.
     The **Local models** groups render every family unconditionally: Whisper
  sizes and pyannote as single-model rows, the Nemotron family and the offline
  Parakeet/GigaAM families as one row per model with quant chips (choosing a
  chip means using it — the confirm → set_engine → download → rollback flow is
  the Sidebar's). Rows transition through not-downloaded → downloading
  (progress + cancel in the row) → downloaded (delete) → active, with speed
  and accuracy dot meters, an HF-gated notice linking to the API-keys section
  when no token is present, and an Advanced disclosure that folds the combined
  disk total, the Live Runtime version, and the clear-all action. Delete uses
    the themed programmatic `confirmDialog`; individual delete protects the active Whisper size, while
    confirmed clear-all removes every model including the active one. Download,
    delete, and clear controls stay disabled during prewarm and other
    model operations. Provider accordion rows end in a chevron that rotates
    when the panel is open, marking the row as a toggle — and the manual-JSON
    row in the assistants card does the same. Both reach the icon through
    `:global(svg.chev)`: the chevron is a lucide component, Svelte never puts
    the parent's scope class on a child component's root element, and a plain
    `.chev` rule is therefore pruned out of the bundle (which is exactly what
    used to happen — the icons never turned). The
    `primitives.test.mjs` "component CSS survives the compile" block compiles
    both files and fails if that rotation rule stops being emitted. The
   **Appearance** tab also holds the **interface-language selector**
   (`ui_language`: one of the 15 supported locales) — bound to
   `$settings.ui_language`, it is rendered as a responsive chip grid and calls
   `bridge.setUiLanguage(lang.key)`, which invokes `api.set_ui_language`
   and applies the locale reactively through `i18n.svelte.js`. Its application-
   update card keeps the title, description, and current status at full width,
   with the automatic-check toggle and manual-check button in a separate
   wrapping action row so localized labels do not squeeze the explanatory text.
   Within the AI-models section six ordinary provider buttons (Open Router,
   Groq, OpenAI, DeepSeek API, Ollama, Custom API) are stacked vertically, one per
   row, each a self-contained accordion item that starts collapsed. Clicking a
   button unfolds its settings panel DIRECTLY BENEATH that button (not at the
   bottom of the list), and collapses any other open one; clicking the open
   button again collapses it. This keeps the panel next to its trigger even
   with many providers. Open Router, Groq, and Custom API have active panels;
   OpenAI,
   DeepSeek API, and Ollama retain the "coming soon" note.
   The OpenRouter model catalogue lives inside the Open Router item. The model
   section contains the searchable current catalogue, visible free/paid
   filter buttons, name/reliability/context/price sorting, selected-model and
   compatibility notices, per-million-token prices, random/manual choices, and
    explicit provider-data consent. The Groq panel sits between Open Router and
    Custom API: it reuses the transcription Groq key (without one it shows a
    banner linking to the Keys section), serves the curated catalog from
    `list_groq_analysis_models` as a dropdown, and shows a yellow notice when
    the selected model is strict-TPM (gpt-oss/qwen on the free tier's 8K
    tokens-per-minute cap; compound carries no warning). "Use" saves the model
    and activates the provider in one action. The Cerebras panel sits right
    below Groq and uses its own key card (same banner pattern): the curated
    two-model catalog comes from `list_cerebras_analysis_models` (qwen-3.8-27b
    default, gpt-oss-120b with the strict-trial notice), a Reasoning-effort
    dropdown (`set_cerebras_reasoning_effort`, low/medium/high) sits under the
    model picker, and a hint explains that gpt-oss-120b cannot disable
    reasoning (with the Summary toggle off it runs at low effort). The Custom API panel accepts an HTTP(S) API
   root, an optional key, loads `{data: [{id}]}` from `/models`, and activates a
   selected model only after that list succeeds. A saved model remains shown
   during a later outage. Active-provider badges and actions switch summary and
   Q&A together without deleting the other provider's configuration. API keys
   use provider cards that explain each
   key's purpose. The dedicated **Appearance** section holds the visual style
  picker (``studio`` console vs the former ``indigo`` look, persisted as
  `settings.theme_style` via `set_theme_style`), the dark/light toggle, and the
  "Animations" toggle (`set_animations`, default on): turning it off applies a
  global `motion-off` kill-list so decorative CSS animations/transitions freeze
  (`.spin` loaders stay), and the recorder's rAF loop skips its decorative work
  and parks while idle.
  The **General** tab is organized into four labeled
  groups — Recording (source-audio format,
   deletion, transcript and summary auto-save),
  Hotkeys (global start/stop shortcuts), Updates, and Support — each headed by
  a small uppercase group label so the
   flat preference list reads as distinct clusters. The recording-format selector
  offers recommended/default Opus, lossless FLAC, and compatibility WAV for new
  recordings; its explanatory line updates with the current choice, while old
  files remain untouched. The interval control explains that shorter chunks
  reduce recognition quality by giving the model less context, recommends 30–60
  seconds, and shows a warning whenever the configured interval is below 30 seconds.
   It also explains that improving with Groq uploads the saved audio. General
   also contains the automatic
  update toggle, manual check action, and the current update result. A final
  localized Support and feedback card identifies Naliahach Yakau and provides
   consistent copy buttons for Telegram and email through the allowlisted
   bridge methods. Copy success is confirmed by a localized toast; the legacy
   `open_telegram_contact` / `open_email_contact` bridge aliases perform the
   same safe copy operations. A final "Run setup again" card (`settings.runSetupAgain`,
   secondary `btn` style) re-opens the first-run guide in replay mode by resetting
   `guideState` to the exact fresh shape with `variant: 'settings'` and
   `step: 'mic'`; the button fills the card (`run-setup`, full hit area) so
   clicks aimed at the row center land on it, and the wizard (z-index 170)
   renders above the Settings dialog.
  Model, policy, theme, cleanup, and global-hotkey choices persist across app
  restarts as soon
  as they are changed.
- `src/components/SettingsModelsSection.svelte` — the Models tab body, rebuilt
  as an inventory-first tab: the `ComputeCard`, the conditional attention
  card, the filter chips, and the five always-rendered groups (WhisperX,
  Nemotron, Parakeet/GigaAM, Speakers) built on `ModelGroup` +
  `ModelFamilyRow` from the pure helpers in `lib/models-view.js`, plus the
  Advanced disclosure. It takes the saved-credential flags
  (`{openrouter, groq, cerebras}`) as a prop; it emits `goKeys`, `goAi`, and
  `selected` (after a row pick succeeds). Rows select through the shared
  `selectTranscriptionModel`, so the tab is a full selection surface while the
  Sidebar remains the quick path.
- `src/components/ComputeCard.svelte` — the tab's compute block: the detected
  adapter and its VRAM (from `modelsState.runtime.gpu_name`/`gpu_vram_bytes`,
  probed by `runtime_manager.gpu_info()`), the Call/Room/Online availability
  the resolved device enables (pure `computeView`), the Auto/NVIDIA/CPU
  device preference, the CPU warning, and the Live Runtime install action with
  its progress line.
- `src/components/ModelGroup.svelte` — one inventory group header: label, a
  readiness lamp, the group hint, and at most one reason line; rows slot in
  below.
- `src/components/ModelFamilyRow.svelte` — one row per model family: name
  (Whisper/pyannote names carry the model description as a tooltip),
  Active/Recommended/language/Live-only/Offline-final badges, size, speed and
  accuracy meters, quant chips (a chip click = use; the chip graded by
  `recommendQuant` carries a star and the "fits your GPU" hint unless that
  quant is already active), a per-row progress line
  with cancel, retry after failure, and delete with the active-Whisper
  protection; single-model rows (Whisper, pyannote) render Use/Download
  buttons instead of chips.
- `src/components/SettingsAiSection.svelte` — the AI-models body, moved out of
  the dialog verbatim: the provider accordions with their model pickers, the
  Open Router catalogue (search, sort, free/paid filter, custom-model entry),
  and the data-training consent card. It receives the credential readiness
  (`{openrouter, groq, cerebras, customKey}`) and emits `goKeys`, `deleteKey`
  (the custom-key delete) and `credentialsChanged` (so the dialog's API-key
  status stays accurate). Provider metadata comes from
  `lib/analysis-providers.js`.
- `src/components/UpdateDialog.svelte` — localized, plain-text release notes,
  version/date/size metadata, SHA-256 and unsigned-SmartScreen notices,
  resumable download progress/cancel, and the explicit install-and-restart
  action. It never renders release notes as HTML.
- `src/components/ExitConfirmDialog.svelte` — modal exit choices for analysis or
  Q&A, with initial focus on Keep working, Tab/Shift+Tab trapping, Escape
  cancellation, and restoration of focus to the element that opened it.
- `src/components/LocalSetupDialog.svelte` — mandatory first-run choice for an
  installed build whose local components are absent, and a repeat prompt when
   Local, Room, or Online room is selected later. It lists the missing runtime/model/pyannote
  components, combined download and installed sizes, local-privacy and Groq
  upload disclosures, HF-token/Room notes, stage progress, cancellation, and
  localized errors. **Later** on first run calls `defer_local_setup`, switches
  to Call + Groq, and opens API-key settings when no Groq key exists; dismissing
  a repeat prompt preserves the current working selection. If the completed
  setup cannot persist its settings, the previous engine/mode is restored and
  the dialog reports an error instead of claiming success.
- `src/components/FirstRunGuide.svelte` — the first-run guide wizard, mounted in
  `App.svelte` and opened by `guideState` (backend `first_run_offer` mapped at
  startup, or the Settings replay). Three steps driven by the pure machine in
  `src/lib/guide.js` (`GUIDE_STEPS`/`nextStep`/`canAdvance`): the mic step runs
  the `test_microphone_start/stop` probe with a live meter fed
  by `micTestLevel` (`micSeen` unlocks the step at the first level above 0.02;
  the probe stops on advancing past the step *and* on every dismissal), and the
  path step offers Local (clicking the card only selects it and loads the
  `get_local_setup_plan` disclosure with the settings mode and an explicit
  `whisper_model='small'` override, so the priced components match the
  card's promise; the zone's
  "Download" button is the consent and performs `set_engine('local', 'small')`
  — which selects and persists the promised size before any plan is built,
  so the fallback dialog downloads whisper-small even on the fresh-install
  needs_local_setup path — then `set_model('small')` (with the store's
  `settings.model` synced, since
  `set_model` emits no `settings` event; it also prewarms now that the
  engine is local) + `download_model('whisper-small')`,
  `pathReady` once the download starts, live progress from `modelDownload`)
  or Cloud (Groq key saved via
  `save_credentials` — it persists to `.env` and refreshes the backend key, so
  first Stop authenticates; a failed save or an unverified key shows the
  backend's reason inline — then `set_engine('groq')`). The local card is
  hardware-matched: a detection line reads `modelsState.runtime.nvidia_gpu`
  (`guide.detectedGpu` / `guide.detectedCpu`), `guideLocalCardKind` keeps the
  Whisper card on NVIDIA machines and shows the light Nemotron card
  (`guide.nemotronTitle`/`guide.nemotronDesc` — ~570 MB total, no Torch, no
  keys, honest "slower on processor") on processor-only machines, and a
  reveal toggle (`guide.showOtherLocal`) swaps to the other local option
  either way. The Nemotron consent performs `set_engine('nemotron')`, keeps
  an already downloaded quant via `guideNemotronQuant` (a Q8 user re-running
  the guide is not yanked back to the Q4 fresh-install default), applies it
  through `set_live_streaming_model`, and lets the nemotron local-setup
  machinery own the Live Runtime + model downloads (progress from
  `live_download`), marking `pathReady` on start. The v1 scenario step is
  gone: the guide never calls `set_mode`, mode stays whatever settings saved
  (call by default), and Room is picked in the sidebar like any other time.
  A footer language `<select>` applies a UI-language change immediately
  (optimistic store + locale) and persists it via `set_ui_language`, which also
  reconfigures the tray; the choice survives restarts.
  The compact `stuck` variant offers the setup or a permanent "Not now"; both
  it and the finish button call `complete_first_run_guide`, and finishing sets
  `guideState.handoffPending` for the Recorder hand-off. Needs-local-setup
  responses from `set_engine` close the guide first, then fall back
  to the shared LocalSetupDialog (the guide layers above the fallback, so
  opening it underneath would leave it unclickable). The final
  `personalize` step never gates (`canAdvance` is always true): theme
  dark/light swatches applying live (`set_theme` + `applyTheme`), the
  summary auto-save toggle (`set_auto_save_analysis`), source-audio
  keep/delete (`set_delete_wav`, with an honest note that keeping audio is
  what enables Improve), and the "me" display name (`set_me_name`) — every
  control applies immediately through its existing setter, and finishing
  still calls `complete_first_run_guide`.
- `src/components/ImproveTranscriptDialog.svelte` — keeps the Quick transcript
  visible while the user chooses no glossary, current meeting glossary, or a
  template and optional supported diarization, then calls `improve_transcript`.
  It carries an **Improve with** model picker (cards, not a bare select):
  every downloaded Whisper size, every downloaded Nemotron quant, every
  downloaded native offline model, and Groq
  when a key exists (`improveOptions` from `lib/local-models.js`). The default
  follows the effective current engine/model (`defaultImproveChoice`,
  resolving a nemotron settings engine through its current quant), falling
  back to the first offered choice (a downloaded quant, or Groq when it is the
  only option); an empty option list hides
  the picker and the pass uses the backend's configured engine. Selecting a
  Nemotron choice disables and annotates the glossary fieldset and the
  diarization checkbox (`improveChoiceCapabilities`: the offline replay cannot
  apply terms or split one mixed track — Call/Online keep their channel split
  while a Room meeting cannot regain its speaker identities); a native choice
  disables the glossary fieldset only, annotated with
  `improve.nativeGlossaryNote`, because its offline pass still runs pyannote
  diarization. A native choice also shows its own Parakeet/GigaAM label on the
  engine card instead of the generic engine name. The choice is
  passed as the
  one-off `engine`/`model` override arguments and never mutates settings.
  A failed or cancelled pass cannot erase Quick or the source audio.
- `src/components/LivePanel.svelte` — bottom drawer that slides up over the
   Recorder during a Call/Online-room recording when live transcription is enabled;
  shows the accumulating me/them transcript (indigo/amber speaker colors,
  labels resolved via `speakerLabel` against the `liveThemName` snapshot frozen
  at recording start, so a name typed mid-call never rewrites shown lines) from
  the `liveTranscript` store and auto-scrolls to the newest segment. Streaming
  tails come from `liveUnstable`, render dimmed and `aria-hidden`, and are
  replaced rather than appended until the runtime commits them. It is only
  ever rendered while `liveActive`, sits in normal flex flow with `flex: 1`, and
  fills all space below the compact top controls (no fixed reserve, so it cannot
  collapse). The list scrolls internally (`overflow-y: auto`, text selection
  re-enabled) and follows the latest line until the user scrolls up to read;
  scrolling back to the bottom resumes following. A header copy button
  (localized) copies the full accumulating transcript. The header carries no
  recording indicator (no dot, no LIVE label): the drawer itself is only
  visible while recording, and the streaming text is its own proof of
  liveness — the compact transport, timer and tally lamp already say the
  session is live. For the streaming engine the drawer shows its measured lag
  continuously (one decimal, dim, from `liveLagKnown`), switching to a
  warning-toned strip past 5 s (`live.behind`) so a reading is always verifiable
  instead of appearing only when something is wrong. Hidden on stop.
  Mounted by `Recorder.svelte`.

- `src/components/GlossaryEditor.svelte` — the one glossary editor shared by the
  global list, templates, and the per-meeting list: a search field, one row per
  term, and variants expanded on demand. Enter in the add field saves the typed
  term, and the same field's blur commits too; the variant input splits on
  commas and adds several at once on Enter or blur; × removes a term or a
  variant, and clearing a term field removes the row. Each row also carries a
  drag-to-reorder grip handle (HTML5 DnD on real indices, so it works in the
  filtered view; position is the prompt-priority signal) and an
  exclude-from-prompt toggle whose eye shows the
  state (open = in the prompt, crossed = excluded): an excluded row renders dimmed with
  a "not in the prompt" hint and keeps spelling rewriting while spending no
  budget. When the parent passes `includedTerms` (the Set of terms that made
  it into the prompt, from `glossaryBudget(...).included`), rows beyond the
  cut line (`entryOutOfBudget`) render dimmed with a crossed eye and a
  disabled eye toggle — the prompt cannot take them either way; the hub passes
  it for the draft, global, and template panes (the meeting-mode editor is
  exempt, its real prompt combines both lists). Controlled through a
  `values` prop carrying the
  mixed string/`{term, variants, prompt?}` wire shape; emits `change` with the full
  normalized list, so parents never hand-build the stored format. A `disabled`
  prop locks it during recording/transcription/analysis/Q&A.
- `src/components/GlossaryCounter.svelte` — read-only budget readout rendered by
  every glossary editing surface (Settings global, Recorder meeting, template
  cards): a `hint` span with `Terms N/250 · Prompt M/1024 · Reach the model:
  X/Y` that switches to the
  shared warning tone and appends the truncation sentence once the
  1024-character prompt budget drops terms from what the backend will send,
  plus an `Excluded: K` count when flag-excluded entries exist. It
  consumes `glossaryBudget` and never mutates the entry list.
- `src/components/GlossaryHubDialog.svelte` — the one glossary hub.
  `mode="hub"` (Settings) is a master-detail manager: a pinned global-glossary
  entry first, then the searchable template list with create/rename/delete, the
  selected list edited by `GlossaryEditor` under its `GlossaryCounter`.
  `mode="meeting"` (Recorder) is a single-list editor for the ephemeral
  per-meeting glossary. Mutations go through the existing bridge methods
  (`set_glossary`, `save_glossary_template`, `rename_glossary_template`,
  `delete_glossary_template`); destructive actions use the global confirm host,
  and the dialog locks editing while recording or any worker runs.
  The hub also drafts a new template with AI (`glossary.generate`): the
  description alone goes to `generate_glossary_draft(description, target, existing)`,
  where `target` is the generate panel's "how many terms" slider (10–250,
  default 100) and `existing` is passed by the **Generate more…** flow (a
  mini-dialog bounded by the remaining 250-term budget; the button is
  disabled once the list already overflows the prompt budget) whose fresh entries
  are appended and de-duplicated onto the current draft — the same flow also
  lives in the template pane header, where the template name serves as the
  description and the merged terms persist through the regular template
  save. The result lands in a
  local **unsaved** draft pane (readiness via `get_glossary_draft_state`,
  read fresh on dialog open) rendered by the same editor, the template name
  prefills from the description until the user types one, and Save lives in
  the pane header; the draft becomes a
  template only through that explicit Save. Regeneration and dialog close with
  unsaved draft edits require a confirm (`draftIsDirty` in `lib/glossary.js`);
  a rejected bridge call never leaves the Generate button disabled.
  The **Via external AI** button opens `GlossaryExternalDraftDialog`.
- `src/components/GlossaryExternalDraftDialog.svelte` — the manual
  external-AI draft flow, fully offline: it builds the paste-ready prompt via
  `get_glossary_draft_prompt(description, target)`, offers a copy button and a
  paste field, and imports through `import_glossary_draft(text)` (local
  parsing, fences and surrounding prose tolerated). A failed parse keeps the
  dialog open and shows the localized message plus the raw `detail` text with
  its own copy button, so the user can paste the error back into the external
  AI together with the answer and import the corrected JSON. Import emits
  `imported` with the normalized entries; the hub creates a draft from them
  or appends-and-de-duplicates onto the existing one.
- `src/components/TemplatePickerDialog.svelte` — shared searchable picker for
  prompt seeding, transcript preview/apply, and source-audio re-transcription.
- `src/components/Dropdown.svelte` — reusable themed listbox that replaces the
  native `<select>` for the sidebar mode/model/language and mic/loopback
  pickers. Options may carry `icon` (`'download'` for a missing local model /
  `'spinner'` while it downloads), `badge` (a single-language code), and
  `percent` (download progress); flat options and grouped options
  (`{label, options}`) share that shape, and the trigger renders the selected
  option's icon/percent/badge too. Click to open, check-mark on the chosen
  item, rotating chevron,
  keyboard navigation (arrows/Enter/Escape), disabled options, click-outside dismissal, and a
  reduced-motion-safe pop animation (the spinner is stilled under
  `prefers-reduced-motion`). The trigger carries a `title` tooltip with
  the full selected label, so truncated device names stay readable on hover.
  Emits `change` with the selected value.
- `src/components/Toasts.svelte` — transient notifications. The durable log of
  the same warnings and errors lives in the titlebar chip →
  `src/components/MessagesDialog.svelte` (newest-first list, per-kind coloring,
  empty state, Clear, and a click-through to the `{view, meetingTab}` the entry
  points at; navigation obeys the same lock the left sidebar applies while a
  capture or transcription is running). It is reachable from every view,
  including History, where the right sidebar is not rendered.
- `src/styles/theme.css` — CSS variables for light/dark themes and the shared
  semantic typography scale. Two visual styles share the token names: the
  default **studio console** (`:root`) and the former look
  (`:root[data-style="indigo"]`), so components keep working under either.
  Prose tracking is one ramp — `--tracking-head` (−0.014 em) on the 15–20 px
  prose heads, `--tracking-body` (−0.01 em) on `body` for everything that
  inherits — so large text sets tighter without local letter-spacing rules;
  mono timecodes and silk-screen labels keep their explicit spread.
- `src/components/Logo.svelte` — the in-app brand mark, inlined so it paints
  from live theme tokens (`--accent-ink` waveform, `--them-color` blob,
  `--record-color` dot) on a transparent background — no tile that could
  clash with the light/dark surface or the studio/indigo style.
- `src/assets/logo.svg` — source art for the mark; `logo.ico` is the
  multi-resolution Windows window/shortcut/tray variant (still generated
  from the SVG).

## Theming

- Default theme is **dark**; the Settings **Appearance** section switches
  `data-theme` on `<html>` via `api.set_theme`. The selected `dark` / `light`
  value is persisted in `settings.json` and restored on the next launch; the
  sidebar toggle is gone — Settings is the single home for the theme.
- Two visual **styles** are available: the default studio console (no
  attribute) and the former indigo look (`data-style="indigo"` on `<html>`,
  switched via `api.set_theme_style` and persisted as `settings.theme_style`).
  The style is orthogonal to dark/light, so all four combinations exist.
  The pre-paint script in `index.html` applies the saved look before the
  first paint from two sources, in priority order: the `boot-theme` /
  `boot-style` / `boot-motion` parameters of the URL fragment the host
  process appends to the frontend URL (`_frontend_url` in `gui/host.py` —
  it knows `settings.json` before the window exists, which covers
  private-mode WebView2 sessions where localStorage starts empty). The
  URL keeps its plain local path so pywebview serves the frontend through
  its built-in asset server (a `file://` URL would skip the server, and ES
  modules cannot load across file origins — a white window), and the
  parameters ride in the URL fragment, which passes the server's
  relpath/urljoin resolution untouched and never reaches the asset
  server; then the
  `me-them-theme` / `me-them-theme-style` / `me-them-motion` localStorage
  caches that `bridge.applyTheme` / `applyThemeStyle` / `applyMotion` keep
  in sync. The boot fragment also carries `boot-locale`; `i18n.svelte.js`
  consumes it at module init, so the first render already speaks the saved
  UI language instead of flashing English until the settings arrive.
  All colors are CSS variables in `theme.css`.
- Hover has one discipline: rows, list lines, and quiet buttons highlight
  with the quiet fill (`--hover-quiet` = `--surface-subtle`); chrome
  controls (top bar, tabs, nav, icon buttons) with the strong one
  (`--hover-strong` = `--surface-chip`). Opaque surface colors are never
  hover fills, so daylight themes get no recessed-looking hovers. Framed
  controls highlight through the border: full accent for controls,
  `--accent-border-mid` for large cards and the calendar filter marker,
  `--accent-border-soft` for passive chips.
- Pressed buttons sink one step in place: the primary lamp dims to
  `--accent-active`, the quiet fill deepens to the strong one, the ghost
  fill takes an accent wash, danger one more danger step. Interactive
  durations come from two tokens — `--dur-fast` (0.15 s, all hover /
  focus / press feedback) and `--dur-med` (0.28 s, small layout moves);
  springs, fades, and meter bars keep their own timing. Custom controls
  press through their own one-step-deeper `:active` rules
  (`--hover-pressed` or a stronger tint), keyed to whatever their hover
  does. Danger vocabulary: the record red is transport, the window
  close button, and exit only; everything destructive speaks the
  `--danger-*` tokens.
- Workspace tabs mark readiness with the label color
  (`.tabs button.ready`), not badges — the row never shifts. The right
  sidebar surfaces any running model download (Whisper/pyannote or the
  live catalog) on `.download-plate` only while the settings dialog is
  closed (`settingsOpen`); with it open, the Models tab owns the
  progress.
- On the Models tab the quant track composes the shared
  `.seg-control` (the Local/Cloud language) with the amber highlight
  following the click — `mergeEngineSelection` carries the Nemotron
  quant id from the engine result. Deletion is one hover-revealed
  gesture on every family card: a corner `✕` on quant chips
  (`.chip-x` inside `.chip-wrap`), a row-edge trash (`.row-delete`) on
  single-model cards; the backend refuses a protected model by
  message. Download progress renders once — a bar with the percent to
  its right — and a missing channel speed renders as nothing.
- The design language is a **studio console**: warm instrument panels, a lit
  phosphor-amber action color (`--accent: #f2b34a` with dark ink `--on-accent`),
  record-red transport (`--record-color`), VU-green levels, and cool blue for
  "them". The speaker identities are `--me-color` (warm amber) vs
  `--them-color` (cool blue); decisions reuse the me hue, tasks the VU green.
  Components must use these roles instead of dark-only translucent white/black
  fills so disabled and secondary content keeps sufficient contrast in both
  themes. Selection speaks the lit-lamp language, defined once in
  `theme.css`: `.seg-control` is the track of choose-one segments (theme,
  recording format, live method, model filter, analysis focus) and
  `.choice-chip` the standalone toggle card (interface language, person
  presets) — neutral at rest, accent hairline on hover, accent fill with
  on-accent ink and a soft lamp shadow when picked; the Settings nav slides
  that same fill between rows as one plate. Large cards use an accent hairline
  plus a 7% accent tint instead of a full fill or a left strip, and text
  actions share `.btn-link`, so control chrome lives in the stylesheet rather
  than in per-component copies. Status labels share `.status-pill` with tone
  modifiers (`.ok`, `.warn`, `.danger`, `.accent`) that paint the ink and tint
  the plate with the same role color, plus a `.status-pill-sm` counter size;
  the titlebar keeps its own bordered mono chips because they are interactive
  chrome. Indicator lamps share `.lamp` — one 7px round dot with semantic
  tones (`.ok` connected/ready, `.warn` notice, `.danger` recording/fault,
  `.accent` selected/active, `.pause` paused), one neutral off state, one soft
  glow that daylight themes drop like every other glow, and a `.lamp-lg` 12px
  transport size (the right-panel recording/pause lamp). Settings nav rows,
  MCP connection rows, model badges, the titlebar tally and unread lamps, and
  the calendar filter lamp all compose it; only the transport button's lens and
  the live signal meters keep their own language. Progress bars share `.progress` / `.progress-fill` with
  `.progress-sm` (analysis) and `.progress-lg` (downloads) sizes, used by
  model download, transcription, update, local-setup, and batch meters; live
  signal meters (VU strips, mic level) stay component-local. Every dropdown
  is the shared `Dropdown` component (sidebar mode/model/language,
  model sort, OpenRouter and Custom API pickers, compute device,
  speaker limits, glossary template, guide language) — no native
  `<select>` remains, and grouped options (Free/Paid) render as group
   headers — while text fields compose `.input` with layout-only local hooks,
   and `color-scheme` is declared per theme for native menus. Icon-only
   actions (reveal or delete a key, refresh models) compose the shared
   `.btn btn-icon` recipe with a local dim tone. Checkboxes and
  radios are drawn by the app, not the OS: a 16px squared box with a check
  glyph, or a ring with a lit center for radios, in all four theme
  combinations; rows compose `.check-row` (`.multi` when the label carries a
  description) across Settings, the first-run guide, imports, and the improve
  dialog, and a toggling yes/no label keeps its text in a fixed `.check-state`
  slot so the box cannot shift under the pointer. Focus has two shapes: plain controls keep the single
  `:focus-visible` ring, while text fields and the containers that wrap them
  (search, composers, chip inputs, the dropdown trigger) share the accent
  border and soft halo of `.focus-halo`. The waiting indicator is one
  `.typing` recipe shared by the questions view and the live drawer, and one
  thin 6px hairline scrollbar rail serves every scrollable surface (its thumb
  brightens under the pointer). Section heads, group labels, and
  field labels share the silk-screen `.eyebrow` family (mono, uppercase,
  tracked micro) with a `.strong` group-head weight and an `.accent` tone for
  lit in-content labels (ANSWER, Q&A); the calendar month stays a mono date
  readout. Hint prose shares `.hint` (caption, dim, 1.4 leading) with `.warn`
  and `.danger` tones for warnings and errors; the hardcoded 9px/10px/11px
  one-offs now come from the type scale.
- Daylight surfaces are deliberately flat: in light themes `--panel-bg` and
  `--bar-bg` collapse to `--bg`, so sidebars, titlebar, and the desk share one
  tone and near-identical shades cannot read as smudges. Recessed wells
  (`.primary-nav`, `.seg-control`) become a transparent hairline frame and
  active lamp fills drop their glow; the recessed relief and glows stay in the
  dark themes, where they read as depth. Cards in light themes are frame-only
  (`--card-bg: transparent`), so blocks are read from their hairline border
  instead of a fill.
- Cards and panels come from one level model: `--card-bg` is the Card level
  (a translucent film in dark themes, transparent in light ones), `.panel`
  carries it with the hairline frame, `.panel-well` is the nested recessed
  level used only by the import strips, and `.notice` renders semantic
  notices from `--tone` / `--tone-ink` with accent/success/warn/danger tones.
  In-flow containers carry no shadow (floating surfaces keep `--shadow`); the
  legacy global `.card` rule is retired.
- Typography comes from `theme.css`: **IBM Plex Sans** for display/body and
  **IBM Plex Mono** for silk-screen utility (`--font-mono`), bundled from
  `@fontsource` in `main.js` with full 15-locale coverage. The semantic scale
  is micro metadata `10px`, captions `11px`, controls `12px`, body copy `13px`,
  subheadings `15px`, headings `18px`, page titles `20px`, and the recorder
  timecode `34px`. Components use these variables instead of local one-off
  sizes; body copy shares a `1.5` line height and medium/semibold/bold weights.
- The recorder is a two-channel console: vertical segmented VU strips for ME
  and THEM flank the transport, the timecode is mono, and the top rail carries
  a tally lamp (``topbar.rec``) rendered only while a session is live —
  recording, paused, or saving; idle shows no lamp. The ``eyebrow``/``silkscreen`` utility classes in
  `theme.css` are the shared mono-label language for section heads and
  console markings; ``mount-fade`` is the shared quiet entrance for
  `{#key}`-swapped content (Settings sections, main views), disabled by the
  ``motion-off`` kill-list and `prefers-reduced-motion`.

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
resource tree, generates EXE version metadata from `config.APP_VERSION`, and
runs the completed executable in `--release-smoke-test` mode before Inno Setup
is allowed to package it. The final Setup is then installed under an isolated
smoke AppId, checked from its installed path, and uninstalled. The canonical
wrapper accepts no skip flags; partial `tools/build_release.ps1` invocations are
development diagnostics only.

## Notes / constraints

- The timer uses `RecordingSession.elapsed()` delivered by backend `timer`
  events, so paused time is excluded. `level` drives the SVG ring,
  `channel_health` drives both channel meters, and the `recording` state
  starts the capstan arc sweep (slowed by silence, frozen by pause). Room
  mode hides the system meter; Online room shows it.
- Recording, source-audio saving, retryable `save_error`, transcription,
  analysis, and Q&A are explicit, separate UI states.
  Transcription is exclusive, but analysis and Q&A run in the background: the
  sidebar view navigation (Recorder/History), the Start-recording button, and
  the saved-meeting history stay usable while a summary or answer generates.
  Reopening a meeting whose summary is still generating shows that running state
  and lets it finish live; a job whose transcript the user has left saves its
  result to that meeting and posts a notice (a stale answer is dropped).
  Configuration controls (mode/model/language/devices) and meeting delete
  remain disabled during any active work. Save/cleanup/analysis/Q&A controls
  are also disabled while the visible transcript is a recovery draft. An
  accepted Quick transcript is complete and remains usable for save/export/
  analysis/Q&A; only an active improvement locks conflicting work. A recovery
  draft remains searchable and copyable while finalizing or after an error, and
  retrying does not clear it.
  Persisting an already completed transcript is independent: its Save action
  remains available during analysis and Q&A, whose workers use transcript
  snapshots, but stays disabled during recording and transcription.
  Native exit while analysis or Q&A is running opens an exit-confirm modal with
  Keep working, Exit now, and Wait and save. The latter waits for the backend
  worker's bounded shutdown path, preserving a completed summary on disk;
  questions are joined but never misclassified as analysis autosaves.
- Settings opens with **empty** key fields by design — the stored key is kept
  (shown as a masked hint) and only revealed into the field on eye-click. Both
  "Save" and "Verify" resolve an empty field to the stored token.
- Mode, engines/models, analysis provider, Custom URL/model, language, devices,
  OpenRouter policy, theme, source format, and cleanup preferences are saved
  atomically after each accepted change and are
  restored from the Python bridge after `pywebviewready` on the next launch.
  Hiding the window to the tray does not end the session. The tray's **Exit**
  action performs the same save once more as a final checkpoint. If
  the file cannot be written, the preference still applies for the current
  session and the UI shows a warning.
- OpenRouter provider data collection is disabled by default. Enabling it
  requires a confirmation that free providers may retain the transcript or use
  it for training; account-level `Free model training` must also allow routing.
  Privacy-policy, invalid-result, and truncated-result failures cross the bridge
  as stable message keys, so every locale explains the next action without
  exposing backend/provider wording. The privacy message lists both required
  consent steps and confirms there is no automatic paid-model fallback.
- Custom API has no OpenRouter privacy or paid-model warning. The Summary tab
  no longer shows preflight estimates; real provider usage (tokens, and cost
  when the provider reports one) appears in the result footer after a run.
  Summary
  and Q&A labels are provider-neutral, and connection/auth/catalogue errors use
  the same localized message-key flow in every supported interface language.
- `openrouter/free` remains the no-cost default. Selecting a known paid model
  or entering a manual ID without the `:free` suffix shows a cost warning and
  requires explicit confirmation before it is saved. The catalogue includes all
  text-result models; models without declared strict-JSON support remain selectable
  and display a compatibility warning because a retry may be needed.
- Folder cleanup requires confirmation, deletes only direct WAV/FLAC/Opus
  source files in `recordings/`, and
  is disabled during recording/transcription/analysis/Q&A. Key deletion remains immediate;
  other notices are toasts or persistent state panels.
- Runtime network is used only for selected cloud actions and update checks:
  installed builds check the public GitHub Releases catalogue at most daily
  when enabled (or manually), while source/dev builds do not. Other calls are
  Groq transcription, Groq/HF/OpenRouter verification, loading the current OpenRouter or Custom model
  catalogue when settings open (or when a restored concrete model first needs
  capability resolution), explicit meeting analysis, and transcript questions.
  The logo SVG is bundled by Vite.
