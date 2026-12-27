# BACKEND.md — processing layer

Scope: `audio/`, `transcribe/`, `diarize/`, `analysis/`, `output.py`,
`settings.py`, `templates.py`, `credentials.py`, `storage.py`, `updater.py`,
`model_manager.py`, `runtime_manager.py`, `local_runtime_client.py`,
`local_runtime_worker.py`, `live_model_manager.py`, `live_runtime_manager.py`,
`live_runtime_client.py`, `logger.py` (plus `mcp/` below).

## Runtime storage (`config.py`, `storage.py`)

- Source runs keep the project-local `recordings/`, `output/`, `logs/`,
  `models/`, `settings.json`, `templates.json`, and `.env` paths.
- Frozen releases separate immutable resources from writable state: the
  PyInstaller `_internal` tree provides frontend/icon/audio/cloud resources,
  while all writable locations resolve under `%LOCALAPPDATA%/MeThemRecorder`
  (or the explicit `ME_THEM_DATA_DIR` diagnostic override), so upgrades and
  uninstall never touch user data, the optional Local Runtime, or models.
- The frozen bundle embeds the starter `templates.json`. When no writable
  template store exists the starter file is the shared store; an existing
  writable file — including an intentionally empty one — is authoritative.
  `templates.local.json` overlays by case-insensitive name; CRUD updates the
  owning backing store, so a local shadow cannot delete or leak its shared
  counterpart.
- `migrate_legacy_state` performs a best-effort, non-overwriting import of
  settings, credentials, and `meeting_*` outputs from an explicitly selected
  legacy root. Large recordings and model caches never block startup.
- The main frozen process is named `MeThem.exe`. A compatibility copy
  at `MeThemRecorder.exe` forwards to that sibling before importing settings,
  credentials or the GUI, preserving argv, inherited environment and cwd.
  Storage root, WebView2 profile and single-instance identity stay stable;
  registered MCP clients keep their existing `MeThemRecorder-mcp.exe` path.

## Settings (`settings.py`, plus `hotkey.py`)

- `Settings` is the stable schema for `settings.json`: mode; engine
  (`local` | `groq` | `nemotron` | `native`; allowlist in `settings.py` +
  `config.ENGINES` — old files keep their stored engine) and Whisper/Groq
  models; `native_model` (offline Parakeet/GigaAM catalog id, default
  `DEFAULT_NATIVE_MODEL`); `local_engine` (`local` | `nemotron` |
  `native`, `config.LOCAL_ENGINE_KEYS`) — the remembered local engine the
  sidebar Type toggle restores after a Cloud session; analysis fields
  (`analysis_provider`, OpenRouter model + privacy policy, Groq/Cerebras
  models + reasoning effort, Custom API profiles); language; mic/
  loopback identity + Auto; source-audio format/deletion; both auto-save
  flags; theme + `theme_style`; `window_fullscreen` (the frameless window
  opens in the last chosen work-area full-screen state; the taskbar stays
  visible); `ui_language`; `launch_count` (int default 0, counted every
  launch; the writer's guard against a brand-new snapshot overwriting a
  lived-in file reads it); `tray_hide_hint_seen` (bool, false on a fresh
  install, true when an older file without the key has `launch_count > 1`);
  the legacy `local_runtime_prompt_seen` and `first_run_guide_done` (still
  loaded and saved, nothing reads them); `local_device`; the global `glossary` and
  `me_name` (≤60 chars — `set_me_name` rejects a longer stripped name with
  `error.speakerNameTooLong` before mutating settings, persisting, or
  emitting the `settings` event); global hotkeys (empty disables); live
  method/model and post-Stop action; the interview scenario keys below;
  the Meet auto-record keys (`meet_auto_record`, `meet_new_meeting`,
  `meet_stop`, `meet_engine`, `meet_notify`, `meet_rules`; normalized by
  `meet_auto.rules.normalize_meet_settings`, see
  [Meet auto-record](#meet-auto-record-meet_auto)); the meeting-folder keys
  (`meetings_folder`, `meetings_folder_auto`, `meetings_folder_since`, see
  [Sharing](#sharing-and-meeting-folders-meeting_folderpy)).
- **Interview scenario (INT-001)** — additive only: `interview_enabled:
  bool = False` (a persisted mirror of the Interview mode: true only while
  the mode is selected; selecting it starts no cloud request, model download,
  or provider switch, and leaving it clears the flag and closes the session)
  and `interview_profile: dict`
  (`cv_text` up to 40 000 chars; `position` = the vacancy, role/company/job
  description, up to 8 000; `instructions` = the personal rules, up to
  10 000; `language` = `auto` or a `config.SUPPORTED_LANGUAGES` code;
  `english_level` = `normal`/`b2`/`b1`; `answer_format` = a built-in format id
  or `user:<id>`; `full_mode` = `auto_continue`/`manual_continue`/`standalone`;
  `experience_gap` = `approach`/`own`, what an answer does when the
  preparation is silent about the experience asked, garbage resets to
  `approach` on load; `style` up to 4 000 and `style_template` remain for
  older profiles and frozen sessions).
  The preparation dialog has no answer-style section: on load a saved `style`
  is appended to `instructions` after a blank line and both style fields are
  cleared. The limit fits the largest style and rules the former dialog
  could save; only a hand-edited file whose joined rules exceed it keeps both
  fields as they were, and that style is still sent.
  Each session freezes the selected format's five texts at Start as
  `format_texts`, independently of later library changes. Settings also carry
  `interview_style_templates: list` (the user's former answer-style
  templates, `{id, name, text}`, at most 30, names up to 60 chars; saved data
  the dialog no longer edits, still validated by
  `set_interview_style_templates` and `coerce_style_templates`).
  Pre-alpha.351 profiles load unchanged: their
  answer preferences stay in `instructions` (shown as personal rules) and
  the new fields default; garbage `english_level`/`style_template` reset on
  load.
  `interview_answer_formats` stores the user's answer formats as `{id, name,
  shared, quick, quick_core, full, full_continue}`: up to 30, unique names up to
  60 characters and 8 000 characters per text. `set_interview_profile(profile,
  enabled, formats, check_questions)` validates and writes the profile, the
  library and the Check questions together (`interview_check_questions`,
  `""` = the sample questions, up to 25 000 characters), rolls them back on
  failure and refuses a selection whose format is missing.
  Load-grade recovery retains valid formats from a partly malformed library and
  falls back to `spoken-points` when the selected format is gone. A non-default format
  or Full choice, or a saved library, participates in the fresh-settings clobber
  guard. A missing or older `full_mode` is derived on load from the unchanged
  `interview_full_autostart` key; nothing else reads that key.
  `analysis/interview_prompts.py` owns the built-in catalog and validation.
  Bootstrap exposes fresh `interview_answer_presets` and library copies.
  The separate `interview_knowledge_dir: str = ""` stores the knowledge folder
  verbatim, outside `interview_profile`; empty disables it. Missing keys and
  invalid JSON types load as empty, while `validate()` flags a non-string
  value in memory. A nonblank valid folder setting also protects a lived-in
  settings file from a fresh-snapshot overwrite. Existence is checked by the
  knowledge store, never by settings serialization.
  `choose_interview_knowledge_dir` uses the native folder picker;
  `set_interview_knowledge_dir` saves through `_persist_settings`, restores the
  previous path on failure and emits a `settings` event only after success.
  Folder writes/rollbacks are serialized separately from `_interview_lock`;
  checking runs after that serialization is released. Both return a fresh
  report for the saved path (missing folders stay saved). Cancelling the picker
  returns `{ok: true, cancelled: true, dir, report: null}` with no save/read.
  `check_interview_knowledge` only reads the saved folder. All preparation
  checks use a separate store outside the recording lock; unexpected read
  errors become an `error` report without discarding the path. They never
  replace the active session's frozen folder, report or cache. The saved key
  is included in `get_initial_state` for frontend hydration.
  Preparation profiles (`analysis/interview_profiles.py`,
  `gui/webapi/interview_profiles.py`): `interview_profiles` stores
  `[{id, name, profile, knowledge_dir, check_questions}]` (up to 20, unique
  case-insensitive names up to 60 characters) and `interview_active_profile`
  the chosen id. The top-level `interview_profile`,
  `interview_knowledge_dir` and `interview_check_questions` always hold the
  active profile and stay the only keys Start, Check and the answer requests
  read; for the active profile they win over its list entry (`sync_active` on
  load, in `Settings.to_dict` and before every profile action), so a build
  without profiles that edits only those keys loses nothing. With no list the
  saved preparation is shown as profile `main` with an empty name (the
  localized default name) and the first profile action writes the list. Load
  drops non-dict entries, gives a missing or duplicate id a fresh one and
  coerces each stored profile like the top-level one; an active id that names
  no entry gets its own new entry instead of overwriting one. A list with two
  entries or a named one counts as user data for the clobber guard.
  `select_interview_profile(id)`, `create_interview_profile(name, copy)`
  (a blank profile or a copy of the saved active one; switches to it),
  `rename_interview_profile(id, name)` and `delete_interview_profile(id)`
  (never the last one; deleting the active one opens its neighbour above;
  knowledge files are never touched) each make one settings write under the
  profile lock plus the knowledge-folder lock, roll every key back on failure,
  reply `{ok, interview_profiles: [{id, name}], interview_active_profile,
  interview_profile, interview_knowledge_dir, interview_check_questions}` and
  emit the same keys as one `settings` event. A profile naming an own format
  deleted meanwhile opens with `spoken-points`. Switching is allowed during a
  recording: the session keeps the preparation frozen at Start, and the saved
  `.interview.json` records it as additive `preparation_profile: {id, name}`.
  Old files without these keys load with the empty profile; the flag is
  derived from their mode on load, so a stale `true` never arms the scenario
  outside Interview. Wrong types reset to defaults. Over-limit text or an
  unknown language is kept on load but flagged by `validate()` (load never
  destroys user data); the `set_interview_profile` bridge write validates
  via `analysis.interview.normalize_profile` and rejects instead of
  clipping, and a settings-save failure rolls the previous config back.
  An `enabled` change in `set_interview_profile` is refused while a
  recording, a save, a transcription, or a batch owns the workspace
  (`warn.settingsLocked`) — profile text stays editable at any time and
  applies to the next recording; the live session keeps its frozen snapshot
  either way. The mode remains the only switch: `set_mode`, a non-streaming
  engine pick, a deferred setup and load all keep the flag equal to
  `mode == "interview"`.
- **Asked Q&A questions live in their own sidecar `recent_questions.json`
  next to settings.json — deliberately NOT a settings key**: every boot
  saves settings from the process's in-memory snapshot, which would wipe a
  ring stored there. The bridge re-reads, merges, and atomically rewrites
  the sidecar on each ask (newest first, unique by casefolded text, capped
  at 10), and `get_initial_state` carries it.
- Live keys: `live_transcription` is the backward-compatible master switch;
  `live_transcription_method` is `"chunked"` or `"streaming"`;
  `live_streaming_model` is one pinned catalog id; `post_stop_transcription`
  is `"auto"` (fresh-install default), `"ask"`, `"auto_improve"`, or
  `"keep_quick"`. `"auto"` resolves per live method and engine
  (`config.resolve_post_stop_action`): streaming → `keep_quick` (the native
  draft is already complete), chunked → `ask`, `nemotron` → the internal
  `nemotron_final` action (the offline replay, better than the live draft),
  `native` → `native_final` (its offline pass is the only transcript it
  has). Existing files without the action migrate to `auto_improve`; the
  sentinel is never written back by the UI; files without a method remain
  `chunked`.
- **Model-responsibility coupling**, enforced at load time and mirrored by
  the bridge: `engine="nemotron"` → `live_transcription=True` +
  `method="streaming"` + `local_engine="nemotron"`; `engine="native"` →
  live off + `"chunked"` + `local_engine="native"`; `local` records
  `local_engine="local"`; any `local`/`groq` file that stored `"streaming"`
  loads as `"chunked"`. Absent/invalid `local_engine` migrates to `"local"`.
  On the bridge, `_activate_engine_selection` (shared by `set_engine` and
  both local-setup completion paths) updates
  `local_engine` only for a local engine and applies the coupling;
  `set_live_transcription` is a no-op on `nemotron`/`native`;
  `set_live_transcription_method("streaming")` elsewhere returns
  `error.streamingNotSupported`. `set_engine(engine, model=None)` is the one
  atomic selection call: it persists the optional validated target model
  BEFORE the readiness plan is built (so the consent dialog prices the
  promised model), applies the coupling, and returns/emits `local_engine`,
  `live_transcription`, `live_transcription_method` beside `engine`/`model`.
  Interview requires `config.STREAMING_ENGINE_KEYS`: `set_mode('interview')` on
  another engine calls `set_engine('nemotron')` first (or returns the
  Nemotron/Interview setup plan), a non-streaming `set_engine` in Interview
  persists Call, clears `interview_enabled`, closes Ghost and returns `mode`,
  a setup plan for such a pick targets Call, `download_local_setup` coerces
  the pair to Call, a
  completed Nemotron/Interview setup also enables Interview, and `load` turns
  a saved Interview + non-streaming pair into Call and mirrors the flag to the
  mode; every switch emits a `warn.interview*` notice where it applies.
  Its plan consent is skipped only when an explicit `model` was given AND
  every missing component is that model's own component (`whisper-{size}`
  on Local, the quant id on Nemotron/native — Groq never bypasses): the
  Models-tab confirm already named it and the following download call
  fetches exactly it. With no `model` (the sidebar's Type toggle) a missing
  remembered quant or Whisper size keeps the dialog instead of activating
  an engine with nothing to run; the Live Runtime, the Torch runtime,
  pyannote, and any other Whisper size always keep it.
- Every `WebApi` launch increments `launch_count` at the end of `__init__`
  and persists it atomically. A missing `settings.json` loads
  `fresh_install_settings(os_language)`: the OS interface language and the
  first engine it suits (`first_engine_for_language`: Nemotron with live
  streaming for `NEMOTRON_FIRST_LANGUAGES` — en, es, de, fr, pt, ru, ja,
  zh, kept equal to the live catalogue by a test — otherwise Local with
  `whisper_model="small"`). Nothing downloads until the user presses the
  readiness row's button.
- Record readiness (no first-run wizard). `_recording_preflight(validate)`
  is Start's whole refusal chain and returns `(reason, response)` or None:
  Interview without a streaming engine (`interview`), Room/Online on a
  processor-only runtime (`blocked` — checked before any install is
  priced), Groq without a key (`key`: `{needs_key: 'groq',
  error.groqKeyMissing}`, so a cloud capture can no longer record a whole
  meeting and fail after Stop), the setup plan (`setup`), required models
  (`model`) and live streaming setup (`live`). `get_record_readiness()`
  runs it cheaply (`validate=False`: the live model is checked by presence,
  not hashed) and adds `blank_slate` (no local engine could transcribe
  without a download) and `target` — the recommended path
  (`_recommended_path`: Interview → Nemotron, Room → Whisper small,
  otherwise by the transcription language, or the interface language with
  `auto`) on a blank slate or for `key`/`interview`, else the user's own
  selection — priced by `_install_target` (`install`: `setup` via
  `download_local_setup`, `model` for a bare Whisper model on source runs,
  `none` when nothing can be offered). It is part of `get_initial_state()`
  with `key_presence`; the frontend re-asks after settings, model, key and
  setup-job events.
- `auto_save_transcript` (default `true`) and `auto_save_analysis` (default
  `true`): the latter writes a completed summary to the meeting's
  `.summary.md`/`.analysis.json` the moment it completes on the live-publish
  path — under the output lock, only when the transcript pair is already on
  disk; a failed/skipped write keeps `ready` for manual Save; the stale/
  shutdown persist stays unconditional (loss prevention, not convenience);
  a cancelled job persists nothing.
- `analysis_reasoning` (default `true`): off sends the provider's
  reasoning-off switch — `reasoning: {"enabled": false}` on OpenRouter,
  `thinking: {"type": "disabled"}` on GLM endpoints, `reasoning_effort:
  "none"` on qwen (Groq/Cerebras) / `"low"` on the gpt-oss family (compound
  exposes no switch) — with a strip-and-retry fallback for endpoints that
  reject the field. On, Cerebras additionally sends the persisted
  `cerebras_reasoning_effort` (`low`/`medium`/`high`). Q&A always keeps
  reasoning.
- Completion sounds: `sound_notifications` (master, default `true`), one
  flag per finishing event (`sound_summary`, `sound_transcription`,
  `sound_qa`; all default `true`), a per-event motif choice
  (`sound_summary_variant`, `sound_transcription_variant`,
  `sound_qa_variant`; integer 1..3, default `1`; anything else migrates to
  `1`), and `sound_volume` (0..1, default `0.6`, clamped to the range on
  load; unusable values migrate to the default). The frontend owns the Web
  Audio motifs, the focus check (signals play only while the window is
  unfocused), the multi-job cooldown, and the settings ▶ preview (which
  bypasses focus and the switches but honors the volume).
  `set_sound_event` accepts only the three event keys
  (`error.invalidSoundEvent` otherwise); `set_sound_variant` accepts only
  an integer 1..3 (`error.invalidSoundVariant` otherwise);
  `set_sound_volume` clamps numeric input and refuses junk
  (`error.invalidSoundVolume`). Like `set_animations`, these setters
  deliberately skip the work lock — mute UI feedback is not configuration.
- `glossary_auto_apply` (default `false`) runs the deterministic post pass
  (`apply_entries` over the combined entries) right after a Quick/final/
  Improved transcript commits — **before** the auto-save disk write, so the
  workspace, saved files, and history carry the applied text.
  `glossary_auto_applied` (`{applied, stats, stem}`) fires only when at
  least one replacement was made; recovery drafts and loaded saved meetings
  are never rewritten; an explicit Improve "no glossary" skips the pass;
  one-level Undo reuses `undo_template_apply`; an explicit apply/undo on
  a recovery draft is refused with `error.draftNotFinal` (preview stays
  available — it mutates nothing); `saved_after_apply` records
  whether the applied text reached disk. Undo rewrites a saved transcript
  before publishing success; a failed write retains the applied workspace
  and Undo buffer for retry. An unsaved final pass stays in RAM until saved.
- **AI glossary drafting** (`analysis/glossary_draft.py`):
  `generate_glossary_draft(description, target=None, existing=None)` sends
  only the cleaned description (plus UI language name and data-collection
  policy), never persists, and normalizes the strict `{entries: [{term,
  variants}]}` response. `target` is the requested count (10..250, fallback
  100) and travels in the prompt; `existing` lists terms the draft already
  contains so the model returns NEW entries only (the "generate more"
  append). Requests set no `max_tokens` (a fixed cap starves reasoning
  models that spend the budget on hidden reasoning before JSON) and the
  `{entries: [...]}` envelope travels in the prompt in both modes (z.ai
  silently ignores `response_format: json_schema`). Parse failures use the
  shared adaptive retry (`core._request_validated`): truncated → compact
  instruction retry, rejected `response_format` → plain-JSON downgrade,
  every adaptation logged, exhaustion → localized errors. Draft requests
  disable reasoning per provider (same switches as above, stripped and
  retried on a 400). `get_glossary_draft_prompt(description, target)` and
  `import_glossary_draft(text)` (offline parse, fences/prose tolerated,
  failed parse returns the localized message + a copyable raw `detail`) are
  purely local; `get_glossary_draft_state()` reports provider readiness
  (OpenRouter ⇔ key; Custom ⇔ model + base URL, key optional; Groq ⇔ the
  shared transcription key; Cerebras ⇔ its own key) uncached.
- `recording_audio_format` is `"opus"` (recommended/default), `"flac"`, or
  `"wav"`; old source files are neither converted nor hidden. The legacy
  `delete_wav_after` key and `has_wav` event keep their names but apply to
  every source format.
- `ui_language` is `"en"` whenever no explicit preference exists, including
  migrated files. A fresh install seeds it from the Windows display language
  (`settings.detect_os_ui_language`, via `GetUserDefaultUILanguage`) when
  that code is supported; a saved choice always wins.
  `set_ui_language(value)` persists immediately (values from
  `config.UI_LANGUAGES`).
- **i18n contract:** the backend is locale-agnostic. `_msg(key, **params)`
  builds `{"key", "params"}` payloads; every user-facing `status` / `warn` /
  `error` / `capture_warning` event and method-error return uses them
  (credential verification and OpenRouter privacy failures too).
  `get_initial_state()` returns `mode`/`engine`/`ui_language` as keys,
  `mode_values`/`engine_values` as key lists, plus `local_engine` and
  `groq_model_values`; device lists are `[{name, automatic}]`. It carries
  **every** user-facing persisted preference — the frontend replaces its
  settings store with this payload at startup, so a missing key silently
  resets its control on the next launch (`tests/test_web_api_misc.py`
  guards the list). Translation is owned entirely by the frontend.
- `local_device` (`auto`/`cuda`/`cpu`) migrates invalid values to `auto`;
  Auto detects NVIDIA from the Windows PCI registry first (display-device
  API as fallback); accepted preferences save immediately.
- Every accepted preference change performs the atomic temp-file replacement
  under a serialization lock — settings survive restarts even without the
  normal close callback; tray Exit is a final checkpoint; hiding the window
  stops nothing. `settings.save` cleans its temp file and re-raises FS
  errors to the `WebApi` boundary, which logs and warns without raising
  through the bridge. Durability layers: before the
  atomic swap the previous file is copied to `settings.json.bak` and the
  generation before that to `settings.json.bak2` (a no-op save rotates
  nothing, so churn cannot burn the generations); `load` recovers from
  `.bak`/`.bak2` when the live file is missing or damaged; `load` stashes
  keys the current build does not know, which `to_dict` writes back
  unchanged — an older binary saving over a newer file round-trips its
  fields instead of deleting them. Finally, `save` refuses the
  fresh-first-launch-snapshot clobber that twice (2026-09-21/22) deleted
  Custom API profiles: an incoming state with `launch_count <= 1` and
  nothing user-configured over an on-disk file that holds real data raises
  `SettingsClobberError` and keeps the previous file as
  `settings.json.rescued-<timestamp>` (the bridge shows its generic
  save-failed warning; the log carries the details). A snapshot that
  descends from the file now on disk is exempt: `load` and every successful
  `save` record a SHA-256 fingerprint of that file on the instance (never
  written to disk), so the user's own first-launch edits, such as Interview
  on and back off, keep saving, while a fresh `Settings()` or a snapshot
  whose file another writer has since changed is judged as before.
- **One process per data root** (`single_instance.py`): `gui.host.run()`
  claims a named mutex derived from the resolved data root before any
  state loads; a second launch on the same root signals the running
  instance (named activation event → the tray's window-restore path) and
  exits. Different roots (`ME_THEM_DATA_DIR` sandboxes, smoke tests, a dev
  run beside an installed build) never contend.
- **Recording form context** (`gui/webapi/recording_context.py`) separates
  the next capture from any loaded meeting. `get_recording_context` and initial
  state return owner/generation/revision, phase, title and interlocutor;
  `set_recording_context` validates the whole revision and rejects stale owners
  without writing workspace files. Draft writes never modify the previous
  operation's pipeline buffers. Successful capture copies the draft into those
  buffers under the state lock; failed capture leaves it intact. Stop releases
  only its own form owner after metadata is frozen; failed source saves keep
  that owner for Retry. `stop_recording_with_context` includes the last active
  edit in the Stop call. Single-file imports stage and consume only an admitted
  draft. The context uses a separate lock; joint operations take the existing
  non-reentrant state lock first. `recording_context` events cannot be confused
  with old workspace/save events. Drafts stay in memory, not settings.
- **Workspace/pipeline context** (`them_name` ≤60 chars, `meeting_title` ≤120,
  `meeting_glossary`) is ephemeral, not configuration. The original setters
  remain compatible; the Recorder uses the separate owned form above, and
  header edits use `set_workspace_context(stem, field, value)` so they cannot
  fall through into another capture. Active pending values survive recording/import
  start, feed the final transcription, and clear via `meeting_context`
  (`{meeting_glossary, them_name, meeting_title, loaded, mode}`) after a
  successful final transcription or when another saved meeting loads. The
  pending title is consumed **atomically**: `set_meeting_title` decides and
  writes under `_transcribe_state_lock`, and the commit-side take
  (`_mark_saved_meeting_loaded` → `_take_pending_title_locked`) runs under
  the same lock — inside the very lock section that wrote the transcript
  for the final auto-save — so a keystroke landing mid-commit is either
  persisted by the commit or lands on the already-loaded workspace, never
  silently lost and never stranded by a cancel bumping the generation
  between the write and the take. Every successful
  commit (quick stop-commit, final auto-save, manual `save_outputs`) also
  marks the saved stem as the open workspace (`_loaded_stem = stem`,
  `meeting_context.loaded = true`, BUG-001): a title typed on the finished
  result persists into that meeting's meta instead of leaking into the next
  recording's pending buffer. The typed name survives the edge flows too:
  `_auto_save_transcript`/`save_outputs` write it before emitting
  `meeting_history` (the refreshed snapshot — the workspace header's
  fallback — already carries it; `save_outputs` falls back to it on an
  empty frontend title), `_auto_save_draft` peeks it into the draft's meta
  without consuming it (BUG-001c), `prepare_close` flushes a still-pending
  name into the last saved meeting, and `_restore_transcription_snapshot`
  captures the live RAM pending **before** the snapshot overwrites the
  buffer and flushes it into the restored loaded meeting (a name typed
  during a cancelled re-transcription), then pushes the *disk* title /
  segment "them" name via `_loaded_meeting_context_payload` — the same
  payload builder `save_outputs` uses, so a `loaded: true` push always
  carries the persisted values, never the empty RAM buffers (BUG-001a/F3 —
  an empty RAM buffer pushed with `loaded: true` used to blank the field
  and, before the sidebar echo guard, erase the stored title). While a
  **saved meeting is open**
  (`_loaded_stem`, set by `load_meeting` **or by any successful commit**,
  cleared by any new capture/import/deletion) the same setters persist into
  that meeting: `set_meeting_title` writes
  `.meta.json` (the store `rename_meeting` uses). History renames of the
  open saved meeting also emit the persisted `meeting_context` under the
  state lock, updating its heading and sidebar without changing pending
  context for another recording. Failed writes emit no replacement context.
  `set_them_name` renames
  every Call "them" role segment and rewrites the `.txt`/`.json` pair,
  returning the updated segments (refused with `error.draftNotFinal`
  while the open meeting is a recovery draft, so the rewrite cannot strip
  the on-disk draft marker); both emit `meeting_history` and treat an
  unchanged value as an idempotent no-op. A loaded meeting with no "them"
  role segment and no `speaker_id` anywhere (a one-sided Call) refuses the
  rename with `error.noSegmentsRemap` and changes nothing (BUG-019): no
  segment could carry the name, so acknowledging the keystroke would
  silently discard it. No metadata schema was added — the name still lives
  only on segments, and unrepresentable names are rejected instead of
  stored out of band. Room/Online meetings with stable `speaker_id`s keep
  their pre-fix no-op (`ok: true`, `them_name: ""`). An accepted rename
  (Call `set_them_name` or Room `set_speaker_names`) also synchronizes the
  display names into `_last_segments_raw` and the one-level glossary Undo
  snapshot (`segments` + `raw_segments`), so Undo restores the pre-apply
  words without resurrecting the obsolete speaker name.
- `hotkey.py` owns the `RegisterHotKey` message-window loop (`Alt+R` /
  `Alt+S` defaults; invalid or occupied combos are skipped with a warning).
  `WebApi` persists both and re-registers live; hotkey actions arriving
  before the frontend load event are queued and replayed.
- `automatic_update_checks` (default `true`) + `last_update_check_at`:
  installed builds check the catalogue at most once per 24 h; disabling
  automatic checks never disables the manual action. Only an up-to-date
  result claims the 24 h window: a found update is not stamped, so
  the next launch re-checks and re-offers it until installed — one missed
  toast cannot hide an update for a day. Every check logs its outcome
  (manual/automatic, found version, up to date, or failure).
- Validation: `theme` ∈ `dark`/`light` (fallback `dark`); `theme_style` ∈
  `studio`/`indigo` (fallback `studio`); `analysis_focus` = `{sections,
  emphasis}` (`emphasis` ∈ `"concise"` / `"standard"` / `"detailed"`)
  filled from
  `{"sections": ["decisions","tasks","questions","chapters"], "emphasis":
  "standard"}` (per-meeting free-text instructions are ephemeral and never
  stored).

## Optional Local Runtime (`runtime_manager.py`, `local_runtime_*`)

- Dev runs keep inference in-process. Frozen main-app processes use
  `LocalRuntimeEngine`, a WhisperX-compatible proxy to the separately
  frozen worker `MeThemLocalRuntime.exe`; `ME_THEM_RUNTIME_WORKER=1`
  prevents proxy recursion inside that worker.
- `get_local_setup_plan(engine, mode, whisper_model=None)` reports only
  missing requirements: runtime for Local/Room/Online, the active Whisper
  model for Local and nemotron Room, pyannote for Room/Online. The optional
  `whisper_model` prices a specific size without persisting it (the guide
  promises whisper-small while the settings default is large-v3-turbo).
  The **nemotron** branch prepends its own components (native Live Runtime
  ~81 MB when the snapshot is not ready, the selected GGUF quant when not
  downloaded) and scopes the shared external branches to Room ONLY (Room's
  Whisper-pipeline fallback final needs Torch + pyannote + Whisper;
  Call/Online finals are the replay and need none). The **native** branch
  prepends the native Live Runtime when not ready OR the installed manifest
  lacks the `offline` capability (`live_runtime_manager.supports_offline`)
  plus the selected `native_model` GGUF, and scopes the shared branches so
  Call needs neither Torch, pyannote, nor Whisper while Room AND Online
  carry both (unlike nemotron Online). `set_engine`, `set_mode`,
  `start_recording`, and imports return the same structured
  `needs_local_setup` response without mutating the selection.
  `_check_required_models_ready` applies the same gates (refusing
  `error.liveStreamingNotReady` when the runtime lacks `offline` or the
  GGUF is missing — it checks the pass's effective model, so a downloaded
  Improve override is not refused; an import with `with_diarization=False`
  relaxes the Torch-runtime demand). `download_local_setup` routes both
  engines through the sequential `_run_nemotron_setup` worker (live runtime
  then model, no credential gates) and applies `set_engine`'s
  chunked→streaming coercion at its persistence point. Combined
  download/on-disk estimates and credential gates are included; the runtime
  component is labeled and sized for the resolved CUDA/CPU variant.
- `runtime_snapshot()` also reports the detected adapter:
  `gpu_name`/`gpu_vram_bytes` from `gpu_info()` (one cached
  `nvidia-smi --query-gpu=name,memory.total` call), falling back to the
  display-adapter registry (`DriverDesc` +
  `HardwareInformation.qwMemorySize` — the reliable >4 GB source), then to
  an empty name + `None`. The probe swallows every OS/subprocess error.
  `nvidia_gpu`, `device`, `device_preference`, `installed`,
  `capabilities`, and `active_device` keep their meanings in the snapshot.
- CPU Local Runtime uses CPU Torch wheels + CTranslate2 int8; Room/Online
  are rejected on CPU for Local and Groq alike (switching device to CPU
  while either is selected switches the saved mode to Call with a warning).
  The worker `ping` advertises protocol capabilities; `device:*` stays
  manifest metadata used by runtime selection.
- `download_local_setup` owns one cancellable background job. It resolves
  the immutable runtime release, prefers the hash-verified schema-v2 index
  (up to 128 ordered archive parts + HTTPS mirrors; each part resumes and
  verifies independently; aggregate progress; extraction reads the parts as
  one stream). The single-asset `cu121-v1` release remains a supported
  fallback; `cu126-v4`/`cpu-v4` require their indexes; already-installed
  `cu121-v3`/`cpu-v3` stay selectable from their frozen `local-runtime-v3`
  tag; the superseded V2 variants are never selected (they cannot handle
  rolling-context prompts).
  Installation rejects unsafe tar members, checks staging space, validates
  every manifest file size, and atomically swaps only the target version
  directory. After all parts land, every terminal outcome removes the
  parts and `.part` companions; interruptions while reading an active
  response retain resumable state, while terminal HTTP/space/size/
  checksum/redirect/filesystem failures remove stale partials. Multipart
  manifests treat `assets` as the authoritative list. Missing Whisper/
  pyannote components use the managed model downloader. The target
  engine/mode persists only after all components succeed; a failed settings
  write then rolls the selection back and reports an error.
- `prepare_close` cancels setup and terminates the persistent worker.
- Worker protocol: request-id JSON lines over stdin/stdout with `ping`,
  progress messages, structured Segment/SpeakerTurn results, `shutdown`.
  One worker caches WhisperX engines; live arrays travel through temporary
  `.npy` files; Groq + Room delegates only pyannote diarization. A reader
  thread enforces the five-minute no-response timeout and terminates
  workers on mismatched response IDs; worker stderr drains into the main
  rotating log. The client picks the newest compatible installation and
  sends optional fields (`initial_prompt` etc.) only when advertised —
  preserving the wire shape accepted by `cu121-v1` workers after reinstall.
  Inactive configured versions can be removed via a manifest-scoped cleanup
  helper that never touches model or user-data directories.

## Application updates (`updater.py`)

- Installed builds query up to 100 releases from the public
  `JakovJL/me-them-recorder-releases` repository without a token. Alpha
  builds accept newer alpha or stable; stable builds ignore prereleases.
  Source/dev runs report `unsupported` and never phone home.
- The exact `MeThemRecorder-<version>-Setup.exe` asset must have HTTPS
  URLs, a positive size, and a SHA-256 digest (`SHA256SUMS.txt` is the
  fallback). Downloads resume via HTTP Range into a `.part` under the user
  data `updates/` dir, retain partial data only after an interruption
  while reading the active response, and publish the `.exe` atomically only
  after size + hash verification; terminal failures and user cancellation
  delete the partial; startups remove installers no newer than the running
  version.
- `WebApi` owns one update job at a time; installation re-verifies and is
  rejected while recording/saving/transcription/analysis/Q&A is active.
  The verified Setup is launched by a **detached waiter**
  (`updater.build_update_launcher`): the app captures its PID, spawns a
  hidden detached PowerShell process
  (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP |
  CREATE_BREAKAWAY_FROM_JOB`), fully shuts down, and the waiter — holding
  on `Wait-Process -Id <pid>` (bounded by `LAUNCHER_WAIT_SECONDS`) so the
  OS releases the lock on the running application image — then runs the Setup with
  `/SILENT /NORESTART /UPDATEFROMAPP=1`; the Setup `[Run]` section
  relaunches the app under `IsAppUpdate`, so the waiter must not start a
  second copy.
- The **authoritative** fix for the `DeleteFile failed; code 5` race lives
  in the Setup itself (`packaging/installer.iss`, `PrepareToInstall`): the
  app hides in the tray on `WM_CLOSE`, so Inno's `CloseApplications=yes`
  can never end it. `PrepareToInstall` runs `taskkill` (soft `WM_CLOSE`,
  then `/F`) against both `MeThem.exe` and legacy `MeThemRecorder.exe` before any `[Files]` entry is
  touched, unlocking the binary regardless of who launched the Setup. The
  detached waiter is belt-and-suspenders for the in-app path.

## Local model management (`model_manager.py`, `transcribe/engine_pool.py`)

- `MODEL_CATALOG`: frozen tuple of `ModelInfo` — four Whisper sizes
  (small/medium/large-v3-turbo [default]/large-v3) + pyannote; each
  carries the HF repo id, approximate size, speed/accuracy meters, a
  localized description key, and `languages` (`None` = all). The turbo
  checkpoint is hosted by `mobiuslabsgmbh` (Systran never published a
  CT2 turbo), so cache paths derive from the repo id, not a vendor prefix.
  The pyannote entry keeps the stable `pyannote-3.1` id but its repo is the
  community-1 pipeline: on a pyannote 4 stack, 4.0.7 aliases
  `speaker-diarization-3.1` to `speaker-diarization-community-1`, and
  `required_pyannote_repos()` therefore adds the community-1 repo (HF-gated —
  one-time terms acceptance under the token's account is required). The
  requirement is gated on the installed pyannote major (`pyannote_stack_major()`
  — process metadata for source runs; for frozen apps the installed runtime
  manifest's `dependencies.pyannote.audio`, written by `build_runtime_pack.py`,
  memoized per process): a v3 install keeps working with only the classic
  repos and is never told to fetch the gated one.
- `scan_models(cache)` walks the HF layout: Whisper under
  `models--<repo with "/"→"--">/snapshots/*/`, pyannote under
  `hub/models--pyannote--*`; returns `{models, total_bytes, cache_path}`
  with per-model `downloaded`/`disk_bytes`. Managed downloads count as
  ready only after an atomic `.me-them-complete.json` manifest exists and
  every recorded size still matches; the stricter Whisper probe also
  requires config/model/tokenizer/vocabulary files; pre-manifest alpha
  caches stay readable.
- `download_model(...)`: direct authenticated HTTPS to HF revision/tree/
  resolve endpoints; files stream through `.part`, actual sizes are checked
  against the tree, the manifest publishes last. Whisper downloads use
  `WHISPER_ALLOW_PATTERNS` (config.json, preprocessor_config.json,
  model.bin, tokenizer.json, vocabulary.*) matching faster-whisper 1.1.0.
  The callback receives cumulative `(done_bytes, total_bytes)`; cancel is
  checked between chunks.
- `ModelError(reason, detail)` is the single exception; reasons:
  `not_found`, `active`, `no_token`, `gated`, `network`, `disk_full`,
  `cancelled`, `failed` — mapped to locale-agnostic keys by
  `_MODEL_ERROR_KEYS`.
- `delete_model` removes the directory and evicts caches
  (`engine_pool.clear_engine_cache()` for Whisper,
  `pyannote_diar._CACHE = None`); individual deletion refuses the active
  Whisper size; confirmed `clear_all_models` removes everything including
  the active one. Bridge blocking rules: delete/clear refused during
  recording/saving/transcribing/analyzing/answering, during a download, or
  while prewarming; one model operation at a time.
- Local-engine contract: in source runs `start_recording` **refuses** with
  `error.localModelNotDownloaded` when the active local Whisper model is
  not on disk, or when Room/Online lacks the managed pyannote bundle (for
  either engine). The record disc's readiness row offers the missing
  install before Start (the same preflight); a refused keyboard or hotkey
  Start points at that row. What the row cannot install (a Room bundle
  that still needs an HF token) keeps the frontend's name/size-aware
  confirmation or opens Settings → Speech recognition. No silent
  auto-download path exists.
- `engine_pool` keeps a warmed engine per `(engine_key, model)` so live
  chunks and post-stop passes reuse one hot instance. `has_cached(
  engine_key)` answers residency (logged with live start conditions — a
  resident WhisperX competes with the live runtime for memory).
  `release_local_engines()` drops the `local` entries and returns device
  memory: under the external runtime it asks the worker that actually owns
  the model to stop (keyed on worker residency; deferred to a daemon
  thread when a request is in flight, so an engine switch on the bridge
  thread never waits out a model load), then best-effort `gc.collect()` +
  `torch.cuda.empty_cache()` when torch is present (the frozen CPU build
  ships without it). `WebApi.set_engine` calls it when the user leaves
  local; the prewarm thread calls it on completion if the engine changed
  mid-load. Both publish `warn.localEngineReleased` when something was
  dropped — the next local transcription pays a cold load and that must
  not look like the app slowing down on its own.
- Prewarm: `set_model` spawns a daemon
  `_prewarm_local_engine` thread warming the WhisperX engine for `(local,
  size)`; a finished download prewarms when it is the active size; startup
  prewarms an already-downloaded active size — **unless** the session
  provably never uses the local engine (`_local_engine_idle_at_startup`:
  Call/Online + streaming live + ready runtime/model + post-Stop resolving
  to `keep_quick` — that flow runs entirely on the native sidecar, and
  loading gigabytes of WhisperX would only compete with it for memory).
  The skip applies only to the startup warm; explicit selection/download
  warms unconditionally; its readiness probe uses the cheap manifest
  snapshot (`_live_setup_snapshot(validate=False)`), never the SHA-256
  hash. `set_mode`, `set_live_transcription`,
  `set_live_transcription_method`, and `set_post_stop_transcription`
  re-evaluate and warm when needed. Both Call and Room finals consume the
  pooled engine even with live transcription off. The stage is narrated as
  `models_state.download.state == "prewarming"`; switching away from Local
  clears the state and re-emits `models_state` immediately (no lingering
  lock for a model the selected engine does not need) — the daemon thread
  itself is not cancelled (a CUDA load has no checkpoint) and finishes
  into the pool, making a later return to Local instant.
- Concurrency: `WhisperXEngine._ensure_model` uses double-checked locking
  so concurrent first callers load exactly once.
  `engine_pool.engine_operation` serializes each complete live window
  against the post-stop full-source pass (WhisperX and Groq instances must
  not run concurrently). The pipeline's operation scope calls
  `WhisperXEngine.release_auxiliary_models()` before/after every complete
  pass: the pooled CTranslate2 ASR model stays hot, stale Wav2Vec2
  references are dropped, pyannote cycles collected, Torch's unused CUDA
  blocks returned — also in `finally` after cancellation, diarization
  failure, or CUDA OOM. The fused local Room/Online pass additionally stages
  VRAM itself when free memory is tight (`DIARIZATION_MIN_FREE_BYTES`, the
  4 GB class): before pyannote it drops the alignment cache and unloads the
  CTranslate2 ASR model, then re-warms the ASR model after pyannote is gone —
  otherwise Windows WDDM pages the diarizer into shared system memory
  (~8x slower; measured 24.7 min → 78 s for a 25-minute track). With enough
  free VRAM the hot ASR model is left untouched. Independently of free
  memory, on CUDA devices with ≤ 6 GB total VRAM the diarizer's pyannote
  batch sizes are capped at 8 (`apply_diarization_batch_caps`) — checkpoint
  configs ship 32/32 for big desktop GPUs, and on a 4 GB laptop that filled
  dedicated 4/4 GB plus shared 8/8 GB before cuDNN failed with "GET was
  unable to find an engine to execute this computation". The `diarizing` stage is
  emitted at that same moment, so the label covers pyannote only, not the
  system-track transcription. Published Local Runtime v3 has no auxiliary-release
  protocol and caches pyannote in-process, so Room/Online diarization
  terminates that worker afterward; the next operation starts a clean
  worker. Sequential Online/Room Improve passes thereby stay within a 4 GB
  GPU budget without rebuilding the immutable runtime.
- `_stop_live_worker` joins the live worker with a ~2 s grace (not 60 s),
  so a wedged live request cannot pin the JS bridge. A late live result is
  retained in the draft buffer but cannot emit `partial` over the final
  UI; the final worker waits for the shared engine-operation lease. Live
  workers are generation-fenced: a timed-out worker still unwinding after
  a newer Start can neither drain the new session, append to or overwrite
  its draft, flag it failed, nor clear the new worker's handles; with no
  newer worker active (e.g. a save-error stop) its late finalization still
  enriches the retained draft. `_start_live_worker` clears the stale
  transcript state (`has_transcript=false`) but never emits
  `transcription_state=running`: live has its own `live_state` /
  `live_delta`, and marking the final pass running hid the meeting-meta
  fields and locked view navigation for the whole live recording.

## Native Live Runtime (`live_*`, `transcribe/streaming.py`, `transcribe/offline.py`)

- `live_model_manager.py`: the verified GGUF catalog — Nemotron 3.5 ASR
  Streaming Q4_K_M/Q5_K_M/Q8_0 live entries plus seven final-only offline
  entries: Parakeet TDT 0.6B v3 Q4/Q5/Q8 (25 European languages), Parakeet
  v2 Q5/Q8 and Parakeet 110M Q8 (English), GigaAM v3 e2e-RNNT Q8
  (Russian). Every entry carries exact URL, byte size, SHA-256,
  language/capability, protocol, license; offline entries also declare
  `family` (`parakeet`/`gigaam`), `streaming=False`, `languages`, and `chunk_seconds` (20 for
  GigaAM, 0 for the Parakeets, which the engine caps at 120-second spans).
  `DEFAULT_NATIVE_MODEL` is `parakeet-tdt-0.6b-v3-Q5_K_M`; `native_model_ids()`
  and `is_downloaded()` serve the pickers. Downloads are explicit HTTPS,
  resumable via `.part`, verified before rename, complete only after an
  atomic sidecar marker. Arbitrary GGUF discovery is not exposed.
- `live_runtime_manager.py`: downloads a protocol/version-pinned ZIP
  index, rejects non-HTTPS/traversal/excess count/size, verifies every
  member, atomically swaps only the version directory. Runtime and GGUF
  models are separate components.
- `live_runtime_client.py`: the persistent JSON-lines child process.
  Constructor controls `cpu_affinity` (positive process mask),
  `gpu_affinity` (the mask that replaces it while the loaded model runs on a
  GPU), `strict_cpu_affinity` (default True) and `vulkan_devices` (enumerated
  indexes). The client applies and reads back affinity on its newly spawned
  child before any request; a strict failure closes that child. On a non-strict
  failure the child is stopped and replaced with one using its inherited mask;
  a second child is not started unless the first is confirmed stopped.
  `applied_cpu_affinity` holds the verified app-set mask (None = inherited or
  unknown), not proof that the process can use all CPUs.
  Vulkan selection uses a copied child environment (`GGML_VK_VISIBLE_DEVICES`),
  never the parent's environment; only the diagnostic runner sets it.
  **Product default (BUG-047):** `get_live_runtime_client()` — the
  shared client of the live worker, the Nemotron offline replay and the
  native Parakeet/GigaAM final — launches the sidecar with
  `default_cpu_affinity()`: one logical CPU per highest-performance allowed
  physical core (`choose_affinity(..., "performance",
  min_performance_cores=MIN_PERFORMANCE_CORES)`), non-strict. When
  Windows reports only one core class, this selects one logical CPU per
  physical core. A hybrid CPU with fewer than four allowed physical
  performance cores (for example 2P+8E) keeps every physical core instead
  (`physical`), because a two-thread pool is 1.4× slower on the CPU backend. A
  process allowed only efficiency cores cannot use P-cores.
  **The mask then follows the backend.** With the model on a GPU only the
  small predictor/joint steps stay on the CPU, and mixing P and E cores makes
  each step wait for the slowest one. After every `load_model` the client
  reads the reported backend: a GPU narrows the child to
  `default_gpu_affinity()`, a CPU fallback restores the launch mask. The GPU
  mask is every performance core when there are four or more, the last one
  when there are two or three, and None on a CPU with one core class or one
  performance core. One is left to the engine because the Windows audio engine
  needs the others: on a 2P+8E i5-1335U on battery, recognition on both cost
  the microphone 0.5-2 % of its audio, on one 0-0.2 % (BUG-102), for 10 % more
  time per step and identical text. Re-pinning is
  best effort: a failure keeps the model, is logged once and is not retried
  for that child.
  The policy controls CPU work for both CPU and Vulkan inference; it does not
  change GPU selection. The launch mask applies before model requests, although
  the child may perform initial backend enumeration immediately after process
  creation.
  transcribe.cpp re-reads the child's affinity on every
  encoder/decoder step (`default_n_threads` = `min(8, allowed CPUs)`), so the
  mask is the native thread count: a 4-core/8-thread laptop runs 4 lockstep
  ggml threads instead of 8 HT-paired ones, which stalled under ordinary
  background load. Measured on a real Call: live RTX/Vulkan RTF 0.39–0.73 →
  0.15–0.23, strict CPU 1.18 → 0.385, Nemotron final pass 57 s → 25 s on a
  175 s recording, byte-identical text
  (`docs/testing/2026-10-23-nemotron-physical-core-affinity.md`). Missing
  topology (non-Windows, >64 CPUs, API failure) or a selection identical to
  the allowed mask keeps inherited affinity. Log lines that show whether the
  policy acted: one `live runtime: cpu topology: cpu='…' windows_build=…
  logical=… cores=… classes=<class>:<cores>c/<threads>t,… policy=<used>[(requested=…)]
  allowed=0x… selected=0x… expected_threads=…` per client (`classes` lists the
  efficiency classes Windows reported among the allowed CPUs, highest first;
  `expected_threads` = `min(8, CPUs in selected)` is derived, not measured), then
  `live runtime: cpu affinity 0x…` when the child accepted the mask (with
  `for backend …` when it was changed after a model load) and the live
  start line's `cpu_affinity=<mask|inherited-or-unknown>`. The sidecar's own
  stderr (Vulkan device names, `using vulkan backend: VulkanN`) reaches the log
  as `live runtime: …` warnings.
  Protocol v1: `hello`, model load/unload, two stream begin/feed/finalize
  calls, the offline decode methods (`offline_begin`/`offline_feed`/
  `offline_run`; `supports_offline` reads the `offline` hello capability),
  `shutdown`. `begin(stream_id, language, context_right=None)` adds
  `context_right` only for a positive value. Live/offline callers gate the
  requested trained value on the installed manifest's `offline-context`
  (`live_runtime_manager.supports_offline_context`) — a preserved runtime
  keeps its exact wire shape and decodes at R=0. `offline_feed` takes
  base64 PCM16 into a buffer the sidecar caps at four hours (a structured
  `offline buffer limit exceeded` error); `offline_run`'s client timeout
  scales with the buffered duration (`max(30 s, 2 × duration + 30 s)`,
  numpy little-endian int16 on the wire) instead of the shared 30-second
  response timeout. `config.LIVE_RUNTIME_VERSION` =
  `transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix4`; the protocol stays 1
  (additive optional fields). livefix4 rebuilds the same pinned source with
  the explicit SIMD tier AVX2+FMA+F16C+BMI2+SSE4.2 (`live-runtime/CMakeLists.txt`;
  the former conservative-only build contained no SIMD at all — measured
  ≈4× strict-CPU paired-stream speedup, byte-identical transcripts, see
  `docs/testing/2026-10-16-nemotron-performance.md`); the artifact has no
  runtime CPU dispatch (ggml all-variants needs shared backend modules,
  incompatible with the static wrapper), so it requires an AVX2-capable CPU
  (roughly Haswell 2013+). Stdout carries only bounded protocol
  responses; stderr drains to the main log. A timeout, mismatched response
  ID, or process exit closes the worker rather than reusing a
  desynchronized client.
- `WebApi.start_recording` uses a non-blocking admission lock around
  readiness, device resolution, capture creation, and live-worker startup;
  a concurrent Start is rejected before it can create a second coordinator
  against the client's fixed `me`/`them` stream IDs.
- `transcribe/runtime_cpu.py`: dependency-free Windows CPU-set topology and
  child-affinity helpers for the product default mask and the diagnostics.
  Physical-core policies deduplicate HT siblings by `CoreIndex`; performance
  policies select the highest allowed `EfficiencyClass`. `choose_affinity`
  adds the floor on physical performance cores (hybrid CPUs only; a single
  class never falls back) and returns the topology facts that
  `describe_affinity` renders for the log; `cpu_model_name` (registry
  `ProcessorNameString`) and `windows_build` are best-effort and never raise.
  Unsupported multi-group topologies fail explicitly. Pinned transcribe.cpp
  `63a44d9` defaults graph/decoder threads to `min(8, affinity CPU count)`,
  evaluated per step (verified on the real sidecar: 4, 6 and 8 CPUs in the mask
  give 4, 6 and 8 compute threads on CPU, iGPU and NVIDIA runs); affinity is
  not a measurement of actual thread activity. No thread-count field has been
  added to the sidecar wire protocol. The product uses `performance` with the
  floor; a real hybrid-CPU throughput comparison remains pending.
- `tools/live_benchmark.py`: native protocol benchmark with explicit backend,
  verified optional right context, repeated runs, one stream or paired
  overlapping me/them streams, and opt-in child launch controls. It captures
  the resolved backend and device identification, hashes inputs/results, and
  excludes transcript/reference text. Positive context requires a sidecar
  manifest bound to the exact executable hash/size. Paired RTF divides total
  native service time by the pair's wall audio duration; paced waiting and
  wall time remain separate. `paced_lag_seconds` is peak feed-queue admission
  delay, not UI transcript latency. Reports are atomic, cannot replace the
  inputs, and failures return nonzero. See
  `docs/testing/2026-10-16-nemotron-performance.md` for measured scope and the
  later-run target-machine procedure; this tool does not accept a physical
  Call/GUI path or automatically tune product defaults.
- `tools/live_auto_compare.py` runs paired public fixtures in forward and
  reverse device order on separate temporary sidecars, with one warm-up and at least two measured
  runs per candidate. `tools/live_backend_compare.py` requires matching
  runtime, model, audio and references, successful channels and sufficient
  quality before comparing warm medians. It recommends the CPU candidate
  only for an advantage across warm runs; it never changes product settings or
  asserts an end-to-end latency improvement. The caller must keep other
  inference idle and confirm both reports use the same machine. Run the
  comparison as `python -m tools.live_auto_compare`; heating and background
  load can still bias the comparison, so its result is preliminary.
- `tools/live_diagnostics/Run.ps1` wraps that benchmark for computers without
  Python. `tools/build_live_diagnostics.ps1` packages the public fixture and
  a runtime-version pin from `config.py` under `release/live-diagnostics/`.
  Quick mode compares auto/CPU with explicit `physical` and `performance`
  policies; full mode also measures unrestricted affinity (`default` in the
  benchmark, distinct from the product default). Hardware, resolved backend,
  runtime hash, applied masks and warm paired RTF stay in a unique results
  directory. Its isolated data-root environment is restored on exit; any
  failed case yields a nonzero result while preserving available reports.
  `Diagnose.cmd` without arguments passes `-Minutes 8` (so a double-click runs
  the sustained test); any argument is forwarded unchanged and `-Minutes 0` is
  the full short set. `-Minutes N` (1-30) switches to a sustained mode: only `cpu-performance`
  and `auto-performance`, paced to real time for `ceil(N * 60 / 11)` paired
  repeats each with a 60 s pause between them. The per-pair RTF series goes to
  `pairs-<case>.csv` and its first/last/median/p95 figures to `summary.json`;
  while the benchmark runs, `telemetry-<case>.csv` records every
  `-SampleSeconds` the CPU frequency (percent of maximum), load, per-logical-CPU
  load, runtime CPU, temperature when exposed and the busiest other process
  names. Telemetry reads English WMI performance classes (not `Get-Counter`
  paths, which are localized) and every part is optional. `hardware.json` also
  lists the memory modules (count shows single- vs dual-channel), without
  serial numbers.
- `transcribe/streaming.py` (`StreamingCoordinator`): one loaded model,
  independent `me`/`them` decoder states. Resamples captured floats to
  mono 16 kHz PCM16; maps the language to the BCP-47 locale from GGUF
  metadata (`en-US`, `ru-RU`, …; `auto` sends no hint); sends ~320 ms
  frames; converts native committed/tentative output into timestamped
  `Segment`s. `live_delta` events are rate-limited to four per second
  **per stream** (a coordinator-wide budget let the always-first `me`
  feeds starve `them`) without dropping committed deltas; updates with no
  new committed segments and an unchanged tail are not sent at all.
  Buffered text becomes durable at sentence punctuation, at a ≥700 ms
  pause with ≥2 buffered words, or — for single-word local replies
  ("yes", "ok") — at a deeper ≥1400 ms pause, so short `me` turns do not
  strand in the gray tail. Every flushed line starts at the onset of its
  voiced run (`buffer_origin_ms`), not at the previous segment's end, so a
  line spoken long after the channel's last sorts at the drawer's bottom.
  This pause/onset bookkeeping keys off per-channel RMS and assumes the
  mic is acoustically isolated from the speakers: loudspeaker echo keeps
  the `me` silence counter reset and short replies can strand (an adaptive
  threshold needs real-hardware tuning; headphones are the documented
  setup). The unstable tail is replacement state, never history; a
  committed-but-unpunctuated prefix stays in the gray tail until it
  becomes durable. The owning worker drains bounded alternating slices —
  `collect_chunk_samples(..., max_duration_s=0.32)` takes whole capture
  chunks totaling ~320 ms per channel per pass (one oversized callback may
  exceed the bound but is still consumed whole; indices stay continuous, no
  audio is sliced or dropped), feeding `me` then `them` so one channel's
  backlog can never monopolize the loop — and drains again immediately
  after a non-empty snapshot (10 ms between available batches; 100 ms when
  idle), avoiding a fixed polling delay per inference and preventing small
  per-window deficits from accumulating into multi-second lag. A slice
  never spans a capture gap; before feeding the chunk after one, the
  worker calls `feed_gap(stream, seconds)`, which runs the missing span
  through the same batch path as digital silence (it ends the utterance
  and moves `orig_ms`), so later lines keep their real time. With the gate
  closed, whole quiet batches only advance the cursor (no inference, no
  large allocation); a gap that opens mid-utterance feeds at most twelve
  quiet batches before it closes the turn. A stream not fed yet ignores a
  gap — its first `feed` anchors it. After Stop
  the worker repeats the bounded drain to exhaustion (same
  generation/session guards, stopping on the first no-progress pass)
  before `finalize`, so no captured audio is left undrained.
  Each measured worker logs its own sampled peak and final lag even if
  Interview has retired its generation. A stale worker never publishes a
  reset to a newer session, and a worker without a sample logs no summary.
  The live worker enables the opt-in silence gate (`enable_live_gate=True`;
  the offline replay keeps the default off): a conservative RAW PCM16 floor
  (RMS ≤ 32768·10^(−60/20) with peak ≤ 4× that floor — never the
  `_VOICE_RMS=300` pause detector) starts each channel closed, retains two
  quiet batches (640 ms) as pre-roll replayed in order before speech, then
  closes each utterance through the native decoder itself: after at least
  six trailing quiet batches (1920 ms) with at least three unchanged native
  responses (same committed+unstable), the coordinator calls the real
  `finalize` — which is the only thing that commits the runtime's held
  terminal word (`complete_word_boundary` in live-runtime/src/main.cpp
  always backs to whitespace, so the last word stays tentative across
  silent feeds until another word or finalize) — force-archives the
  authoritative final words, and marks that stream's decoder finalized and
  its gate closed, so further quiet pays no inference. New speech reopens
  ONLY that stream with a fresh `begin` carrying the session's original
  locale/context (640 ms pre-roll replayed, the carried transcript prefix
  and time base keeping the whole session append-only); the model is never
  unloaded between utterances and the other channel is untouched. Pure
  quiet stays cheap, the gate is live-only, and the full source audio
  keeps recording throughout. The
  original captured cursor (`orig_ms`) advances for skipped quiet too while
  the native counter (`fed_ms`) advances only for actual feeds; every fed,
  replayed, residual, and finalize `input_ms` maps back onto the true
  session timeline without double-counting pre-roll, onsets and
  last-voiced caps stay true after arbitrarily long gaps, retained pre-roll
  is never voiced backlog, and a completely quiet stream finalizes empty
  without decoding its retained noise. Stop never re-finalizes an already
  finalized turn, but a voiced residual pending after a closed turn reopens
  only its stream and completes through the same begin/feed/finalize path,
  so the closing word joins intact.
- `progress()`: `{channel: (processed, settled)}` in seconds of the recording,
  only for channels that got sound. Everything up to `settled` is in finished
  lines: it is the end of the last real pause (or `processed` while the channel
  is quiet). Between the two there may be words without a line; `open_lines()`
  returns those already on screen (grey), one line per channel.
- `lag_seconds(elapsed=None, capture_ends=None)`: captured audio waiting for
  processing. Once a second, before that
  pass drains, the worker reads each stream's newest captured chunk
  `t_end` under its lock (0 for an empty stream), including chunks still
  waiting in the drain queue; a block arriving after the reading cannot
  count a capture gap as backlog. For each *started*
  stream, backlog is `max(0, min(elapsed, capture_end) - processed_position)`;
  `processed_position` is `timeline_start + orig_ms / 1000`, which the live
  gate advances through skipped quiet. WASAPI may deliver no chunks during
  output silence: its capture cursor freezes, and when blocks resume the
  capture gap and `feed_gap` move both edges together, so that idle
  interval never becomes lag. The pause-excluded session clock
  (`session.elapsed()`) caps the reference. Standalone callers without
  capture cursors retain the recording/monotonic-clock fallback. Never-started
  streams are ignored (the old `max(fed edges)` hid a lagging `them` behind
  a caught-up `me`). Loud sound that got no words (music, ringing, noise) is
  processed audio and never lag; its longest run above `_VOICE_RMS=300` is
  `wordless_peak_seconds`, for the log only.
  Quiet speech still reaches native and keeps its true onset, while any
  captured-audio backlog remains visible regardless of audio level.
  A recognizer that answers each batch with a micro
  partial update cannot zero the reading while the capture cursor runs
  ahead; in-flight native audio never counts as already processed. A
  healthy real-time session reads only the capture-buffer latency; a runtime
  slower than real time grows honestly. Worst started channel wins.
  Published as `live_lag` at most once a second; reset on start/exit; one
  log line per recording (`live: streaming lag peak=… final=… wordless_peak=…`).
  The chunked worker has no equivalent. `backend_info` keeps what `load_model`
  reported:
  `model_backend` (resolved device name such as `Vulkan1` or `CPU`) records whether
  the live model got the GPU; the worker logs it with the power state and
  whether a local engine is still resident, plus the selected `context_right`.
  The reading measures input backlog, not word-level
  acoustic-to-display latency: the native context window and stable-word /
  sentence commitment can add delay after input has been accepted.
- `transcribe/offline.py` — the nemotron offline replay:
  `decode_recording(paths, model_id, language, context_right=13,
  start_at=None, progress, cancel)` validates the live model, gates each saved track on
  raw levels (`transcribe.silence.split_silence_spans`), normalizes each
  selected span on its own, concatenates the spans into one continuous
  feed, and runs a fresh `StreamingCoordinator` at `context_right=13`
  (0 when the runtime lacks `offline-context`), feeding 1-second chunks
  faster than real time with cooperative cancel checks; the decoded
  timestamps are mapped back onto the true meeting timeline through the
  span map. `start_at` (`{channel: seconds}`) decodes only the rest of a
  track; the lines keep the times of the whole recording.
  Silence never reaches the runtime — feeding a whole
  normalized track (up to +30 dB on a quiet mic) made the streaming
  decode hallucinate a fluent speaking "me" across minutes of room noise
  (the native-offline hallucination bug class). A below-floor track whose
  peaks still rise far over its noise floor decodes whole (quiet real
  speech); a flat one (silence/constant noise) contributes nothing, and
  a meeting where every channel is flat saves an honest empty transcript.
  Failures collapse into `OfflineDecodeError`; cancellation raises
  `OfflineDecodeCancelled` so Stop keeps the quick transcript and the
  source audio. `gui.web_api` wraps it as the post-Stop
  `nemotron_final` worker (progress as fed-seconds/total) and reuses it
  for imports.
- `transcribe/silence.py` — the shared raw-level silence gate for every
  engine's file path (native spans, the replay above, and the WhisperX
  `transcribe`/`align_and_diarize` passes): 1-second window RMS
  against a track-adaptive floor clamped to −60…−50 dBFS
  (`min(−50, max(−60, p20 + 10 dB))`). The absolute −50 alone gated away
  ~34% of a live quiet-mic meeting's real speech; the clamp keeps
  the silent-observer case collapsed while quiet talkers keep their
  speech, and dense loud recordings keep the absolute floor unchanged.
  `prepare_speech_feed`/`remap_segment` live here too: they build the
  normalized span-concatenated feed plus its fed→true timestamp map (and
  map decoded segments back through it), shared by the nemotron replay
  and the WhisperX file paths. The module also owns the coarse
  whole-track preflight (`track_has_speech`) used by Call/Online
  admission: one absolute 1-second-window rule (≥1% of windows above
  −50 dBFS, or five windows) with unreadable input failing open (so the
  decoder surfaces the real error) and sub-second tracks left to ASR.
  It is intentionally not the adaptive span gate — a cheap whole-track
  decision, not a span selector.
- Native sidecar policy: the live worker selects `LIVE_CONTEXT_RIGHT=13`
  on a manifest with `offline-context`, otherwise 0. R=13 adds 1040 ms
  lookahead but uses 1120 ms native encoder steps instead of R=0's 80 ms
  steps; isolated replays improve, but the owner's GUI recording
  still reached 41.7 seconds of backlog. Full capture/load investigation is
  tracked in `docs/testing/2026-10-10-live-capture-throughput.md`.
  Transport batches remain 320 ms and per-turn reopen
  preserves the original context. Offline replay still requests R=13.
  The installed livefix3 `hello` omits `offline-context`, so the verified
  manifest is the capability source. No runtime/model rebuild is required.
  `begin` accepts only trained values {0, 3, 6, 13}. The native wrapper
  keeps the last three native `full_text` hypotheses
  and exposes their common complete-word prefix as `committed`, the
  remainder as the replaceable `tentative` tail (supplements the model's
  segment boundary, which otherwise leaves one long utterance in one
  tail). Finalize flushes the authoritative result. At Stop the
  coordinator feeds its residual sub-batch without forcing a flush, so a
  closing word split across the residual and finalize ("hello wor" +
  "ld.") rejoins into one segment.
- The native source under `live-runtime/` pins transcribe.cpp commit
  `63a44d9239d610b3908e8a66b384924cd4a77217` (upstream 0.2.3), builds
  CPU+Vulkan by default, delay-loads `vulkan-1.dll` (loader-less machines
  still start, falling back to CPU), repairs the pinned target's
  standalone-only include path under CMake `FetchContent`, confines model
  paths to the app live-model root, bounds control/base64 input before
  allocating, and implements the buffered offline decode (4-hour PCM cap)
  behind the advertised `offline` capability. `BuildLiveRuntime.cmd`
  packages executable + manifest + archive + release index; the livefix3
  package is published under the immutable `live-runtime-v1` tag (zip +
  SHA-256 index, validated with `install_archive` and the end-to-end
  download path before upload). The livefix4 package (explicit SIMD tier)
  is built with `-Toolchain llvm` using the hash-verified portable
  LLVM-MinGW Clang 23.1.3 toolchain when no VS C++ toolchain is
  installed; lld `--delayload,vulkan-1.dll` preserves the published
  contract that the exe starts without any Vulkan loader and falls back
  to the CPU backend, matching the MSVC `/DELAYLOAD` behavior.

## Audio (`audio/`)

- `rust_capture.py` / `spool.py` / `audio-runtime/`: explicitly selecting
  `ME_THEM_AUDIO_BACKEND=rust` replaces the Start-time session with a hidden
  protocol-1 Rust WASAPI worker; Python remains the default. The binary is
  resolved through `ME_THEM_AUDIO_RUNTIME`, bundled `audio-runtime/`, then
  source Release/Debug outputs under `build/audio-runtime/`. Missing binaries
  or ambiguous/unsupported selected endpoints refuse Start; named devices
  are not silently replaced. Windows default-input aliases mean the default
  WASAPI microphone, and the recording follows it: the `capture-mic-follow`
  thread compares its endpoint id (`OutputMeters.default_input_id`) twice a
  second and asks the worker to `switch`; a failed microphone is opened again
  at once, then after 0.5 s doubled up to 30 s. A microphone chosen by name is
  only reopened. The old stream records until the new one delivers something
  other than digital silence (at most 1 s), because a microphone that starts
  stays silent for half a second. With automatic system sound the worker is asked to
  `follow_outputs`: it records the default output, every later default and any
  other output that plays, and adds them up into one `them` track without
  holes, idle time included. An output that repeats another one (a virtual
  output and the device behind it) is recognized by its loudness and left out.
  Only a worker that does not offer this in `hello` gets the Python
  `OutputFollower`.
  Rust owns the pause-excluded clock and a writer queue bounded by 64 MiB of
  unsaved audio (about five minutes of two active tracks; each packet at most
  one second), so a disk or antivirus stall of seconds does not stop the
  recording. Audio is mono 48 kHz PCM16; continuous
  WASAPI capture requests 200 ms of shared-buffer headroom while draining
  every event; startup logs include the actual buffer/rate/channel values,
  whether Audio MMCSS registration succeeded and the effects Windows applies
  to each stream. The microphone's processing mode follows the measured loss
  (`mic_mode.py` below): the session judges the exact frame counters of each
  `stats` answer and asks the worker to `switch` stream `me`, on a helper
  thread under the lock Stop takes; a worker that does not list `me` in
  `hello.switch_streams` is never asked. Physical loss counters still
  gate acceptance; buffer size is not a no-drop guarantee.
  Status/checkpoints separately retain device-position gaps, timestamp errors
  and raw source-frame counts (including Pause discards), so discontinuity
  flags are not mistaken for an exact lost-frame count.
  Valid position jumps place absent frames immediately before the affected
  packet, preserving subsequent speech timing; callback-lag resync remains a
  fallback for larger unaccounted gaps. Missing source sound is not recovered.
  `recordings/.capture/<unique-id>/` PCM/index writes preserve real gaps.
  Control is JSON lines, capped at 1 MiB; PCM never travels through JSON.
  Lazy chunk metadata/slices keep live reads and final encoding bounded.
  The level meter reads the newest block back from the spool; an unreadable
  block costs its spectrum, never the clock that notices a failed capture. The
  loudest block of the last 15 s comes from one index read
  (`SpoolChunks.loudest_since`).
  CRC-protected index entries publish after their PCM; a periodic checkpoint
  synchronizes PCM/index before atomic metadata replacement. Stop freezes
  capture before draining. Queue failure stops capture with a warning; write
  failure retains the live worker's bounded pending blocks for Stop/Retry.
  A device error on one stream does not stop the other: the worker reports it
  in `stream_errors`, `RustRecordingSession.stream_errors` exposes it and
  `channel_health.stream_errors` becomes a persistent warning. The session names
  the microphone in `reopen`, so its loss never becomes the `capture_error` that
  stops the recording, not even without another stream.
  A dead worker's verified prefix remains saveable with an incomplete-capture
  warning. The clock routes a worker failure into the normal owned Stop path.
  Interview with material saving disabled always keeps RAM-only Python
  capture, with no disk spool. Experimental spools remain after encoding,
  count in the storage gauge and are not deleted by ordinary source cleanup.
  Meet's explicit Don't record stops the worker without flushing unwanted
  audio, invalidates late live events and removes only its stopped session's
  UUID folder after checking the resolved absolute target and closing readers.
  Any spool/meeting-file deletion error retains the owner for Retry and
  refuses a successful discard (MEET-004).
  `tools/recover_capture.py` inspects or explicitly exports a verified prefix,
  excluding corrupt/incomplete tails without modifying the source or
  overwriting an existing recovery. Physical device/latency acceptance remains
  pending; protocol/build details are in `audio-runtime/README.md`.
- `devices.py`: `list_input_devices` / `list_loopback_devices`;
  `DeviceError` on failure.
- `sound_check.py`: `SoundCheck` — the recorder's sound check before
  Start. `start(mic, loopback, on_rms)` opens the given devices through the
  same stream classes a recording uses (so sample rate, channel layout and
  the PyAudioWPatch loopback path are the real ones) and reports each
  callback block's linear RMS and optional frequency weights through
  `on_rms(label, rms, spectrum)`. No audio is retained or written. A channel
  that fails to open is returned in `{label: error}` while the other keeps
  reporting. `add(device, label, on_rms)` opens one more probe. The bridge
  wraps it as
  `sound_check_start()` / `sound_check_stop()`
  (`gui/webapi/sound_check.py`): the devices are resolved like Start
  resolves them (selected microphone, opened first from the device list
  already known and reporting at once; then system sound only for
  Call/Online/Interview, after the device list is re-read when it follows
  the Windows output — that re-initialises the audio stack and is the slow
  part; the first level of each channel is logged with its delay), start
  refuses while a recording, save, final pass, batch or local setup runs
  (a summary or question does not block it) and is idempotent, levels are
  mapped with `level_from_rms` — the recording meter's scale — and
  published as `sound_check_level` at most every 50 ms per channel
  (the loudest block of the window and its matching spectrum; a microphone
  window of exact zeros adds `digital_silence: true`). At Start the system
  sound is closed first (PortAudio renews its device list only without open
  streams); the microphone goes on until the recording reads it
  (`stop(keep="me")`), because a microphone that starts anew is digitally
  silent for half a second. Kernel streaming cannot be shared and is closed
  before. A Start without an open check still begins with that silence, unless
  another program is using the microphone. The recorder keeps
  the check open while on screen. `_on_window_hidden` (minimize or tray
  hide) closes it and
  emits `window_visibility {visible: false}`, `_on_window_shown` emits the
  opposite; `_on_hidden_to_tray` also shows the one-time hide-to-tray
  notice through `TrayController.show_hide_hint` and persists
  `tray_hide_hint_seen` only when it was shown. Opening and closing share one lock,
  so `start_recording`, which always closes the check, waits for
  an open still in flight; a check that finds a recording started
  meanwhile closes its probes again, and exit closes them too. WASAPI
  loopback sends no blocks while nothing plays, so a
  silent system-sound channel simply publishes nothing.
- `spectrum.py`: `meter_spectrum` removes the DC offset, applies a Hann
  window and computes an FFT on up to 2048 mono samples at the stream's
  sample rate. Each bin shares its power between two neighbouring log
  bands. Only 24 relative weights (0–255) cross the bridge. During capture
  the clock thread reads the latest owned block outside the stream lock.
  Stale input (over 350 ms) sends an empty spectrum. A missing spectrum
  falls back to level-only motion. The spectrum never enters saved audio,
  transcripts or the capture envelope.
- Devices in use (`gui/webapi/audio_devices.py`): one daemon thread compares the
  two Windows defaults and `devices_in_use()` twice a second (0.2-0.4 % of a
  core) while the window is visible or a recording runs, sleeps otherwise, and
  publishes `audio_devices` when the picture changed. During a recording it
  notes the second of each move to or from the headset; moves within 6 s are
  one. Before Start a new Windows output makes `_sound_check_follow_output`
  open the new output and publish `devices`. `_renew_devices` does it under the
  check's lock, for `list_devices()` too: it closes the system-sound probe,
  reads the list and opens the probe again, because PortAudio renews its list
  only without open streams. Start closes that probe before it reads the list
  for the same reason. `use_windows_devices()` puts the
  mapper microphone and the automatic system sound back.
- Capture envelope (`gui/webapi/sound_check.py`): the recording clock
  folds each tick's channel levels into one-second buckets (the loudest
  level 0–100 per second, per channel; ticks read while paused are
  skipped because the capture clock stands still). `get_capture_envelope()`
  returns that history for the recording in progress
  (`{ok, active, step, me, them}`; `them` is `null` for one-channel
  captures, `active: false` without a recording). The history belongs to
  one `RecordingSession` and is never served for the next one.
- `capture.py`: `RecordingSession` (`start`/`pause`/`resume`/`stop`,
  mic + loopback streams, `elapsed()`, `streams()`). Capture is mono 48
  kHz (`CAPTURE_SAMPLE_RATE`), resampled to 16 kHz
  (`MODEL_SAMPLE_RATE`) for inference. Callbacks store linear RMS metadata
  and a session peak; `Chunk` objects are slotted without duplicated
  device metadata; callback writes and health reads share the stream lock.
  The first block of each stream is placed at its arrival on the shared
  pause-excluded session clock; later blocks follow by exact frame count,
  so callback jitter never invents silence. When the frame-counted end
  trails the session clock by more than `CAPTURE_RESYNC_SECONDS` (0.5 s —
  more than a host buffer holds) audio was lost (an idle WASAPI loopback
  stops delivering blocks; an input device can drop buffers): the block is
  re-anchored at its arrival and the span before it stays a gap between
  chunks, counted in `CapturedStream.gap_seconds`/`gaps`. The comparison is
  cumulative, so many small drops resync like one stall and a stream never
  trails real time by more than the threshold. A device clock running
  faster than the system clock is not corrected (the timeline never moves
  back). Callbacks also count input-overflow status flags (`overflows`)
  and the longest pause between callbacks; the clock thread logs a
  `capture timeline:` line per channel every 60 s (`behind`, gaps, gap
  seconds, overflows, `max_callback_interval`) so a lossy recording shows
  when the audio went missing.
  With `follow_output` (set by the bridge from `loopback_auto`) a
  PyAudioWPatch loopback session runs an `OutputFollower`;
  `switch_loopback_endpoint(name)` moves the loopback to another playback
  endpoint under a device lock that Stop also takes (no stream survives
  Stop). The move closes the PortAudio stream first (PortAudio enumerates
  devices only when no instance is open, so a headset connected after
  Start becomes visible), keeps the same `CapturedStream` (the silent span
  before it becomes a resync gap), converts another mix rate to the
  stream's rate (`_LinearResampler`, exact cumulative frame counts) and
  falls back to the previous endpoint when the new one cannot open.
- `mic_mode.py`: which processing mode the microphone is read in (BUG-110).
  Windows runs one chain of the driver's processing per mode in use; on some
  laptops, when the processor is slowed (battery, load), two chains overrun
  the 10 ms period of the audio engine, and every program on that microphone
  loses 4-16 % of it. A Chromium call reads raw, a plain recorder in the
  default mode. `MicModeKeeper` measures the loss (blocks against the clock in
  Python, exact counters in Rust). The default mode is suspect at
  `MODE_SHARED_RULES` (3 % in 4 s, 2 % in 8 s), raw only at `MODE_RULES` (10 %
  in 2 s, 8 % in 3 s, 7 % in 6 s). A move is made only while another process
  reads the same microphone (`other_readers`, Core Audio sessions): alone,
  modes cannot be in conflict; when Windows does not say, only `MODE_RULES`
  count. `MicModePolicy` then tries the other mode for 6 s, keeps it when it
  loses at most 80 % of the previous loss, and otherwise undoes it and waits
  60 s, doubling to 15 min; next to the same programs a small loss is not
  tried again for 15 min. The default mode
  is the first choice; a proven raw mode is remembered per endpoint for
  15 min, so a recording started after the level meter begins in it.
  `CaptureStream` (label `me`, hence the sound check too) opens the new
  stream next to the running one, waits until it hears more than digital
  silence (zeros or a dithered last bit; at most 1 s), swaps by token
  and retires the old stream, all on a helper thread under a lock that
  `close` takes; the `CapturedStream` continues with one resync gap (tens of
  milliseconds). Raw needs WASAPI: `raw_endpoint` maps the selected MME or
  DirectSound entry to its endpoint, the mapper entries to the current
  Windows default, and returns nothing when that is ambiguous.
  `ME_THEM_AUDIO_MIC_RAW`: unset = automatic, `1` = raw, `0` = default mode.
  `ensure_com` keeps one multithreaded COM apartment alive, without which a
  WASAPI microphone cannot be opened from a bridge thread.
- `mic_follow.py`: keeps the microphone on the right endpoint (BUG-118).
  Windows moves a mapper stream by itself when the default microphone changes,
  but may put it back on another one. So every opened microphone (label `me`,
  hence the sound check too) has a thread that looks twice a second.
  `MicFollower` holds the pure decision: a stream routed by Windows is compared
  with what the process really reads (`OutputMeters.microphones()`, after a
  change and then every 5 s) and has 1 s to settle; one opened on an endpoint
  is bound to it and follows a new default at once; one without a block for
  1.5 s is opened again; a microphone chosen by name is never replaced, only
  opened again when it is back. A move opens the endpoint itself through WASAPI
  next to the running stream, exactly like a mode change. PortAudio does not
  list a microphone connected after it read the list: then the stream closes,
  `devices.renew_inputs()` reads it again (30 ms; refused while another
  sounddevice stream is open) and the endpoint opens, or the selection when it
  refuses, with a hole of about 0.15 s. That happens once per change; other
  attempts follow after 1, 2, 4 ... 30 s. After Windows has failed once, the
  process opens later streams on the endpoint at once. A renewed list has new
  numbers, so `devices.current()` looks a device up by name when it opens.
  Endpoint streams have a 0.2 s buffer: PortAudio's usual 43 ms lost 20 % while
  the interpreter was busy for 80 ms at a time, MME nothing. `close` waits 5 s
  for a move at most, so a hanging driver cannot keep a recording unsaved.
- `output_meters.py`: `OutputMeters` — raw-ctypes Core Audio
  (`IMMDeviceEnumerator` + `IAudioMeterInformation`, no comtypes): `read()`
  returns `OutputSnapshot(peaks={endpoint friendly name: linear peak},
  default=<default output name>)` for every active playback endpoint
  without opening a stream. COM is initialized per thread; create, read
  and close on one thread. `default_input_name()` is a one-off read of the
  Windows default microphone (`default_input_id()` of an instance: its endpoint
  id, 0.4 ms), `microphone_readers(endpoint)` of the process
  ids with a running audio session on it (about 3 ms); `microphones()` of an
  instance gives them for every active microphone (1.6 ms).
  `devices()` reads every active endpoint with its form factor, jack type,
  container and sound card (3-5 ms) for `device_kind.py`.
- `device_kind.py`: pure rules over what Windows says about an endpoint:
  `output_kind` (`headphones` / `speakers` / `display` / `other`),
  `microphone_kind` (`headset` when it reports a headset, shares the container
  or the sound card of the headphones; `built_in` for an array; `external`;
  `other` when the driver counts the jack as part of the computer), `find` by
  id, name or a name MME cut at 31 characters, and `describe(devices, used)`,
  the `audio_devices` payload. `Used` comes from `devices_in_use()` of the two
  recording sessions and of `SoundCheck`: the usual recorder names the
  microphone it really reads (the Windows default until the first look) and the
  loopback's output; the Rust one the ids its worker reports (`outputs` in the
  snapshot).
- `output_follow.py`: `OutputFollower` polls the meters every 0.25 s on
  its own thread and asks the session to move the loopback;
  `ActiveOutputTracker` holds the pure decision. Another endpoint must
  carry sound (peak ≥ 0.005) in 6 polls within 4 s; the captured endpoint
  must have been quiet for 10 s, or 3 s when the candidate is the current
  Windows default or the captured endpoint has played nothing in this
  recording. A vanished endpoint is replaced by the default output; a
  failed move is not retried on that endpoint for 30 s. Endpoints map to
  loopbacks by name (`<endpoint> [Loopback]`).
- `io.py`: `save_session(session, stem, audio_format)` writes
  `recordings/<stem>_me|them.(opus|flac|wav)` (one `me` track for Room).
  Opus compact/lossy, FLAC lossless, WAV PCM-16; writes go through
  `.part` + atomic replace; Opus capture rates outside 8/12/16/24/48 kHz
  (notably 44.1 kHz) are resampled to the next supported rate preserving
  the timeline. All three formats decode in-process through libsndfile.
  `load_audio_mono(path)` decodes to 16 kHz mono float32 at the recorded
  levels (`normalize=False` by default): silence gating must see the raw
  signal. Decoders call `robust_normalize` on selected spans after gating;
  direct loader callers can opt into whole-input gain (`normalize=True`).
  The release codec smoke only
  checks dtype/shape/length, so raw samples are fine there.
  A later track failing raises `SessionSaveError` reporting the completed
  paths, which stay published. Capture gaps are written as silence in
  place (chunks land at their `t_start`), and a tail after the last chunk
  is padded to the session duration. `collect_chunk_samples(stream,
  start_index)` drains new chunks into one int16 mono buffer for the live
  worker, under the writer's `stream.lock`; a bounded drain stops before a
  capture gap (`chunk_gap_seconds`), the unbounded Periodic window glues
  one (its next window re-anchors at the following chunk).
- `mixdown.py`: `mix_tracks(tracks, target, format)` — both voices as one mono
  file. The tracks share one timeline, so they are resampled with `soxr`,
  brought to the same loudness and summed block by block. Loudness is measured to
  the ear (ITU-R BS.1770) over the whole track: samples miss a person who speaks
  rarely. Pauses, knocks and outbursts do not count, and a track without speech
  keeps its level. A laptop microphone is often 25 dB below the other side, so a
  voice goes up by as much as 30 dB, but by more than 12 dB only while its pauses
  stay silent. A limiter turns the volume down around a peak instead of cutting it
  and leaves room for the MP3 encoder, whose peaks come out higher. A track has one
  gain from start to end: when its microphone changes on the way, the louder part is
  held down by the limiter. Each voice has its own thread and never sits in memory:
  an hour takes about 35 s inside the running app (measured over 10.6 hours of real
  meetings), 16 s in a process of its own. MP3
  is 24 kHz with a constant 48 kbit/s (21.6 MB per hour, under a 25 MB letter);
  FLAC and WAV are 48 kHz PCM16. The target appears only when complete; a
  cancelled (`MixCancelled`) or failed mix leaves nothing.
- `media_server.py`: `MediaServer` — the token-guarded loopback HTTP
  server behind the audio player (WebView2 refuses `file://` media on the
  pywebview origin). `get_meeting_audio` returns
  `http://127.0.0.1:<random port>/<per-process token>/<filename>` URLs
  from the lazily started singleton. Binds 127.0.0.1 only, serves only
  `SOURCE_AUDIO_SUFFIXES` files under `recordings/`, allows GET/HEAD,
  answers single `Range` requests with 206/416 (instant seeks); anything
  else is 404.
- `preprocess.py`: `preprocess()` converts to mono, anti-aliased `soxr`
  HQ resampling, robust normalization (99.9th percentile, −3 dBFS target,
  30 dB gain cap). Without soxr (including the immutable `cu121-v1`
  runtime) it logs once and falls back to `resample_linear`, which always
  interpolates — never stride decimation. Source-audio `_resample_frames`
  stays linear so its int16 round-trip is deterministic.
- Loopback uses **PyAudioWPatch** (WASAPI). `loopback_auto` (default
  `true`) re-resolves the current Windows default before each Call/Online
  recording and, during it, follows the output the call actually plays on
  (`output_follow.py`: a default that changes after Start, or a call app
  playing to the communications device or its own speaker choice); a
  concrete endpoint sets it false, preserves `loopback_device` and is
  never moved. Driver Stereo Mix is never moved either.
- Health monitor: a channel is `missing` after 3 s without any callback
  block, `silent` after 15 s below −50 dBFS — warnings only, work
  continues. `channel_health` also carries `gap_seconds`, `gaps` and
  `overflows`. At Stop, a non-empty channel that lost >60 s (restored gaps
  plus any tail after its last chunk) gets a localized interruption
  warning with the approximate missing minutes; a normally idle loopback
  counts too, as before. Final logs include device, block count, peak
  RMS, duration, state, gaps, gap seconds and overflows.
- The bridge reports total size/count of direct WAV/FLAC/Opus files
  against a 5 GiB warning threshold. `clear_recordings(max_age_days?)` is
  blocked during active work or a recovery draft, deletes source audio
  only (never transcript TXT/JSON); invalid ages are rejected, files that
  fail `stat` under a scoped sweep are skipped, and the result reports
  `skipped` beside `deleted`. Source audio of **draft** meetings (retry
  pending after a failed final pass) is never swept — protected even when
  its meeting is not the open one (`list_draft_stems` scan; the result
  reports the count as `protected_drafts`).
- Stop gate: the recording stop publishes `saving`, freezes the timer,
  and closes capture before waiting for the final live drain or any disk
  I/O; captured chunks stay readable after device close; repeated Stops
  are the same operation (no continued capture, duplicate pairs, or
  duplicate transcription). A persistence failure publishes `save_error`,
  retains the stopped session + live/finalization metadata, and returns
  `retryable: true` — the next Stop retries the same atomic writes before
  any transcription. Normal close paths honor `prepare_close() -> False`
  and keep the process alive while the RAM recording cannot be saved.

## Glossary templates (`templates.py`, `templates.json`)

- The versioned store holds named ordered lists of canonical terms with up
  to eight alternate spellings; loading normalizes legacy strings and
  mixed entries; saving is atomic. Shared and local stores are independent
  and merged with local names winning.
- Template create/draft saves use `save_glossary_template(name, terms,
  overwrite=False)`: the backend checks its normalized Unicode/casefold
  identity under the template lock and returns `existing_name` without a
  mutation on collision. The UI then asks the themed overwrite confirmation;
  only approval retries with `overwrite=True` (the compatible default for
  deliberate edits to an existing template).
- `WebApi` exposes list/save/rename/delete plus three application modes:
  pre-transcription apply copies structured entries into
  `_meeting_glossary`; post-apply returns a preview first, then rewrites a
  deep copy of the workspace segments under the transcription lock with
  one Undo snapshot; re-transcription seeds the glossary and delegates to
  `_start_transcription` while source audio exists.
- A manual post-apply rewrite is an explicit, durable spelling edit: before
  anything is published, the rewritten `.txt`/`.json`, the full
  transcription metadata (quality, engine, method, model, language,
  remote-speaker flag, meeting glossary), and the saved Q&A sidecar are
  written under the output guard — always, even with `auto_save_transcript`
  off (the button itself is the save). Only then do the workspace snapshots
  change, `_content_gen` increments, the content is marked clean, and the
  `done` event carries `{draft, finalizing, quality, duration,
  remote_speakers_combined}` so the Quick/Improved badge and provenance
  survive. Source audio is never deleted, and because spelling is not a
  new conversation the summary and Q&A workspace state stay intact (no
  analysis/question clearing events); a write failure returns a localized
  error and leaves the workspace, `_content_gen`, and the previous Undo
  snapshot untouched, emitting no success `done`. One-level Undo restores
  the pre-apply text in the workspace, keeps the current summary and Q&A
  (re-emitted as `analysis_done`/`analysis_saved`/`analysis_state`/
  `analysis_error` and `question_restore`). When the applied text was saved,
  Undo persists the restored text and current Q&A before success and leaves
  the workspace clean. A failed write keeps both the applied text and Undo
  buffer for retry. Unsaved auto-apply results remain RAM-only on Undo;
  quick commits record the actual write result and retain adopted live Q&A.
- A committed re-transcription increments `_content_gen`, clears
  analysis/Q&A state, marks content dirty; the next transcript save
  deletes the stale `.analysis.json`, `.summary.md`, and `.export.md`
  sidecars for that stem. Apply/Undo/re-transcribe are refused during any
  active work.

## Transcription (`transcribe/`)

- `_start_transcription` emits `transcription_state=running` for retries
  and re-transcriptions alike; the final `done` payload includes
  `duration` (the max end of the new segments) so a loaded meeting's
  duration can be replaced. For Auto-language Call/Online Improve,
  `_draft_language_hint` pins the final pass to Russian only when the
  Quick draft metadata says `ru` or the script is Cyrillic-dominant with
  Russian-specific evidence and no conflicting markers.
- `pipeline.py`: `transcribe_call` / `transcribe_room` /
  `transcribe_online` orchestrate mode → engine. `transcribe_call` tags by
  channel and accepts an already-warmed engine for live-to-final handoff;
  `transcribe_room` + pyannote runs the corrected one-pass
  `WhisperXEngine.align_and_diarize` in source Local, and transcribe +
  standalone diarization + `merge.merge` by timestamp on the installed v3
  runtime and Groq; `transcribe_online` transcribes the mic as `me` and
  runs the Room diarization path on loopback (`speaker_N` identities; a
  failure falls back to the `them` role with a warning). In frozen
  main-app processes `_create_engine("local")` returns
  `LocalRuntimeEngine`; Local/Room, Local/Online, Groq/Room, and
  Groq/Online delegate the speaker pass to `runtime_diarize`, so the
  published v3 runtime needs no rebuild. `transcribe_room(
  with_diarization=False)` skips pyannote and returns `speaker=None`
  segments — the importer path for a Groq/Call setup with no local models
  (readiness relaxes the Room-only checks while still validating the
  Local Whisper model and runtime).
- **Fragment merging:** every final pass ends with `merge_fragments` — the
  recognizer's native 2-4 s fragments are merged back into 20-30 s lines,
  matching the granularity of the quick transcript the user already
  accepted. Fragments are grouped by speaker first (Call channels interleave
  on the shared timeline, so a plain list scan would never see two
  consecutive fragments of one track), then merged while no real pause
  (>0.8 s) separates them and the line stays within the 30 s cap;
  punctuation alone never breaks a line because a quick chunk carries
  several sentences. Same meeting: 375 → 158 lines, median 3.8 s → ~16 s.
  Input segments are copied, never mutated, and the result is re-sorted onto
  the shared timeline.
- **Preflight:** before Call/Online ASR both raw channels get the same
  one-second energy preflight (`transcribe.silence.track_has_speech`,
  re-exported by `transcribe/pipeline.py`) — tracks never exceeding
  −50 dBFS for ≥1% of windows (or five windows) are skipped to prevent
  silence hallucinations; unreadable, sub-second, quiet-usable, and
  final-partial windows still reach the engine. This is deliberately a
  separate, purely absolute rule from the adaptive span/feed gate below:
  fixed −50 dBFS, no adaptive-floor substitution, no normalization.
- **Batch** (`pick_audio_files` + `transcribe_imported_batch`) reuses the
  Room pipeline per file via `_transcribe_imported_audio` (mirrors the
  single-file room branch). Admission freezes one private `_BatchContext`
  (`_snapshot_batch_context`) before the worker starts — engine, model
  (`_current_model_for`), language, the combined canonical glossary entries
  and the prompt they were built into, the `glossary_auto_apply` flag, the
  me/them display names, and the `delete_wav_after` policy — and passes it
  through `_run_batch_jobs`/`_transcribe_imported_audio`, so every file
  (decode, prompt, display names, auto-apply, audio retention, provenance)
  keeps the admission values even if settings change while files are
  pending (BUG-012). `_run_batch_jobs` copies every source into
  `recordings/<stem>_me.<ext>` up front, transcribes each file, and
  auto-saves to `output/` under a deduplicated filename-derived stem — the
  current workspace is never touched. When `glossary_auto_apply` was frozen
  on, the frozen entries run the deterministic `apply_entries`
  canonical-spelling pass on the batch-local segments only (no workspace
  Undo, no workspace state). A `.meta.json` sidecar is written for every
  engine next to the transcripts, carrying the frozen `engine`/`model_id`/
  `language`, `mode="room"`, a stamped `saved_at`, and
  `quality="improved"`/`method="final"` for `local`/`groq` or
  `quality="final"`/`method="offline"` for `native`/`nemotron`. Failures
  are isolated; `cancel_batch`/`prepare_close` stop after the current file.
  Batch is exclusive with recording/transcription (`_batch_running` joins
  the configuration locks) and publishes `batch`/`batch_progress`. Room
  recording and import freeze an optional 2–10 `max_speakers` (`None` =
  pyannote Auto). A `DiarizationFailure` carries the produced transcript
  back: the bridge completes `ready` with one unsplit identity + a
  persistent `transcription_warning` instead of pretending diarization
  succeeded. On `nemotron`, single-file imports and every batch file
  route to the offline replay as plain text (`with_diarization=True`
  refused with `error.nemotronNoDiarization` before dispatch; the batch
  refusal stays per file) with the frozen language/model replay arguments.
- `native_engine.py`: `NativeOfflineEngine(model_id)` — the final-only
  Parakeet/GigaAM engine over `offline_*`. It validates the catalog file
  (`live_model_manager.validate_model`), decodes via
  `audio.io.load_audio_mono` at **raw levels** (`normalize=False`), and
  resolves the language with `language_hint_for`: single-language models
  always get their own code
  (`en` v2/110M, `ru` GigaAM); multilingual v3 takes the app language when
  supported and no hint for `auto`; an explicit unsupported language
  sends no hint and surfaces `warn.nativeLanguageFallback` instead of
  failing. Models with positive `chunk_seconds` (GigaAM: 20) are split at
  silence by `split_silence_spans` (1-second RMS windows at a −50 dBFS
  floor; runs ≥0.5 s kept whole; only an overlong unbroken run hard-splits
  at the cap; each span's segment `t0_ms`/`t1_ms` rows are offset onto the
  shared timeline); the Parakeets (chunk_seconds 0) are split by the same
  helper at a 120-second cap — the runtime's Vulkan decode buffers scale
  with span length, and a multi-minute span asks for gigabytes of device
  memory a 4 GiB GPU cannot allocate (`NativeOfflineError`). Silence
  gating always sees the raw signal: normalizing a near-silent track
  first adds up to +30 dB, lifts its noise floor above the −50 dBFS
  floor, and the decoder hallucinates fluent speech across what is really
  a silent room (a silent observer's mic produced 204 phantom `me` lines);
  each selected span is normalized on its own just before
  the decode, and a track where nothing clears the floor is decoded whole
  only when its 99.9th percentile rises ≥15 dB over the median (real but
  very quiet speech) — a flat profile is silence or constant noise and
  saves an honest empty transcript. The engine feeds 16
  kHz PCM16 in bounded 20-second requests, emits `stage="transcribing"`
  and **span-count** progress (raw sample counts would read as thousands
  of phases after the per-1000 phase encoding), and returns `Segment`s
  with the runtime-reported language (fallback: the resolved hint). The
  glossary prompt is ignored by design; glossary-disabled Improve is
  enforced at the bridge. Batch imports under `native` mirror the Stop
  path's provenance.
- `whisperx_engine.py`: `WhisperXEngine` — local GPU inference,
  `int8_float16` with VRAM-aware fallback. App-owned WAV/FLAC/Opus decode
  in-process via `soundfile` (no external `ffmpeg.exe`). Both file entry
  points (`transcribe` and the fused `align_and_diarize`) gate the track on
  raw levels via `transcribe.silence.prepare_speech_feed`: only
  spans that clear the adaptive floor are normalized — per span — and fed,
  alignment and diarization both see the same span-concatenated audio, and
  the decoded timestamps are mapped back onto the true timeline; a flat
  silent track returns an honest empty transcript instead of a peak-
  normalized decode that hallucinated a fluent speaker (54 lines / 953
  words on a silent observer's interview). The live `transcribe_array`
  keeps whole-buffer normalization: short live windows have no track
  context to gate against. Whisper/Torch/
  pyannote point at the app-owned cache; pyannote's imported HF aliases
  are forced offline during pipeline load. A cached tokenizer is discarded
  when the explicitly forced language changes (avoids WhisperX's numeric-task
  tokenizer rebuild error, observed in 3.3.1, without reloading the model);
  Auto starts
  with a fresh tokenizer per file/channel/live window so languages are
  detected independently. Diarization fusion uses the engine-owned
  `_ManagedDiarizer` (whisperx 3.8.6 removed the top-level
  `DiarizationPipeline`): the offline app-managed pyannote pipeline is
  wrapped by `_DiarizeOutputAdapter` (unwraps pyannote 4's `DiarizeOutput`)
  and shaped into the `assign_word_speakers` DataFrame contract, with the
  mono float array converted to pyannote's waveform mapping.
- `groq_engine.py`: `GroqEngine` — VAD-based chunking: adaptive 60-second
  RMS windows with a 99.5th-percentile ceiling (isolated clicks do not
  mask quiet speech); nearby speech spans grouped into
  `GROQ_CHUNK_SECONDS` (600 s) windows; only long spans use
  `GROQ_CHUNK_OVERLAP_SECONDS` (2); vectorized VAD energy; zero-copy
  sample views normalized one window at upload time; `GROQ_MAX_RETRIES`
  (5); seam duplicates removed by `_dedupe_overlap`; uploads use the
  shared `audio.preprocess.robust_normalize`. The stage callback fires
  before every upload window (including after a completed one) so the UI
  can show an indeterminate in-flight state.
- `params.py`: `default_params(language, initial_prompt="")` —
  anti-hallucination thresholds + the optional glossary prompt;
  `TranscribeParams.initial_prompt` defaults empty and engines forward it
  only when non-empty.
- `transcribe/glossary.py`: `TemplateEntry` normalization plus
  `normalize_terms` / `build_glossary_prompt` — flatten canonical terms +
  variants, merge global then per-meeting lists, dedupe
  case-insensitively, cap at `MAX_TERMS=250`, `MAX_TERM_CHARS=80`,
  `MAX_PROMPT_CHARS=1024`. An entry may carry `prompt: false`: such
  entries are skipped by `entries_to_terms` (no prompt budget) while
  `apply_entries` still rewrites their spellings — prompt inclusion and
  post-pass membership are deliberately independent; only an explicit
  `false` excludes, and `serialize_entries` writes the key back only for
  excluded entries (old files unchanged). `prompt_budget(entries,
  meeting_terms, max_chars)` is the pure simulation returning a
  `BudgetResult` (ordered IN list, OUT remainder, the byte-identical
  prompt string, per-term `(term, in_prompt)` boundaries). The prompt is
  sentence-style `Familiar terms: X, Y, Z.` `combine_prompt` appends
  bounded rolling context; `build_context_snippet` builds a
  word-boundary snippet from the last two finalized live segments.
  `gui.web_api._glossary_prompt` feeds the glossary into `default_params`
  for the live worker (combined there with per-window context) and the
  post-stop pass (glossary-only). `set_glossary` persists the normalized
  global list; `set_meeting_glossary` is memory-only; the `prompt` flag
  travels through the shared normalize/serialize boundary — no dedicated
  bridge methods. The local engine applies the prompt to WhisperX's
  `TranscriptionOptions` per call (WhisperX — verified on 3.3.1 and 3.8.6 —
  does not accept `initial_prompt` as a `transcribe` keyword), restoring the
  options afterward; a wrapper
  without compatible options omits it; Groq passes it as the
  OpenAI-compatible `prompt`; an empty glossary sends neither.
  `apply_entries` performs deterministic whole-word case-insensitive
  canonical replacement on copied segments, returning per-term stats.
- `fallback.py`: `probe_cloud(engine_key)` — network/token readiness. For
  groq the probe is one authenticated `GET /models` (proper User-Agent,
  like the analysis transport) run under a hard join timeout, not a bare
  TCP connect: Groq's region blocks answer on the HTTP layer, so a socket
  probe passed and the raw SDK 403 only surfaced after the recording.
  401/403 stop the engine before recording starts with a concrete reason;
  transient 5xx and network errors keep the old semantics (fail or retry
  in the engine, which already retries 429/5xx). `CloudProbe.message` is
  the locale-agnostic UI payload (i18n keys `error.cloudRegionBlocked` /
  `error.cloudKeyRejected` / `error.cloudUnreachable` in the nemotron
  feature dictionary; `reason` stays an English log string), and every
  consumer — the transcription worker, batch import, and the selection
  probe — pushes it verbatim. Selecting Groq in the sidebar (`set_engine`)
  fires the same probe in a background thread right after the pick and
  pushes the failure as a second warn next to `warn.cloudEngine`, so a
  blocked region is known before any recording.
- `groq_engine.py` failure contract: any non-retryable API error is
  re-raised as `GroqError` carrying the HTTP status ("Groq API отклонил
  запрос (403): …") instead of a raw SDK exception, so callers and logs
  see one failure type.
- `types.py`: `Segment` — engine-agnostic unit. `speaker` is the stable
  role key (`me`/`them`/`unknown`) driving compatibility; diarized
  segments additionally carry optional stable `speaker_id`
  (`speaker_1`, …) and optional `speaker_name`. The constructor enforces
  the producer invariant `end >= start` (a transposed pair swaps), so no
  engine emission can poison a saved meeting.
- `live.py`: `transcribe_live_chunk` — the Periodic-chunks option. Every
  `live_chunk_seconds` it drains new audio (`collect_chunk_samples`),
  transcribes through the hot pooled engine, and emits `partial` with
  only that window's new segments (bridge traffic stays linear in meeting
  length). **Each channel is resampled from its own capture rate and
  carries its own timeline offset**: WASAPI loopback follows the system
  mix format (often 44.1 kHz) with a different device latency, so one
  shared rate would compress the loopback track to
  44100/48000 = 91.875% of its real duration and one shared offset would
  shift every them line by the inter-device delta.
- **Post-Stop routing.** Either live method finalizes from the stable
  chunk snapshot and saves the continuous source tracks; a successful
  live result is a complete Quick transcript. `ask`/`keep_quick` start no
  hidden second pass; `auto_improve` starts the full-source pipeline and
  preserves Quick on screen. The resolved `nemotron_final` action routes
  by mode: Call/Online spawn the offline replay worker
  (`_replay_offline`, committing `quality="final"`, `method="offline"`,
  the quant `model_id`, and — Online — `remote_speakers_combined`);
  Room runs the local WhisperX pipeline through `_start_transcription`
  (the replay cannot split one mixed track) with the persisted
  `whisper_model` and a persistent `warn.nemotronRoomFallback` banner,
  keyed on engine+mode so explicit legacy `auto_improve` follows the same
  rule; the banner also persists into `_transcription_warning`. The
  `native` engine (no live draft) always runs the ordinary pipeline for
  `native_final`, committing `quality="final"` + `method="offline"` while
  keeping the configured Room/Online diarization (so a diarized Online
  pass is not `remote_speakers_combined`). An explicit `auto_improve`
  keeps its full-source WhisperX/Groq meaning on every engine — under a
  nemotron settings engine it pins the LOCAL engine (model from
  `whisper_model`) so it cannot silently degrade into the identical
  replay without the glossary. The same engine+mode rule governs
  `transcribe_last`: a Room meeting under a nemotron settings engine
  re-runs the Whisper pipeline with the fallback banner. Failure or
  cancellation of the replay leaves Quick usable and the source audio
  retained. Committing Quick adopts the live drawer's Q&A thread into
  the workspace (`question_restore`) and the saved `.qa.json` (single-shot
  no-op afterwards). Cancelling a failed-live recovery pass restores that
  recording's live draft (text, draft flag, source handles, Q&A thread)
  instead of the previous meeting's snapshot. The Call participant name
  frozen into Quick carries into the replacement ASR segments, including
  later improvement of a reopened meeting; Room is excluded (per-window
  speaker identity would drift). Each Periodic window receives the
  previous finalized segments' rolling context; the post-stop path does
  not.
- `gui.web_api.improve_transcript(glossary_mode, template_name,
  with_diarization, engine=None, model=None)` re-runs a full ASR engine
  from retained source audio. The optional pair is a one-off override that
  never rewrites settings: `local` + Whisper size, `groq`, `nemotron` +
  downloaded quant (refuses `with_diarization=True` with
  `error.nemotronNoDiarization`), `native` + downloaded quant; unknown
  values refused (`error.invalidImproveEngine` / `error.unknownModel`); a
  Groq pass without a key refused. A Nemotron pass runs the replay and
  commits `quality="improved"` + `method="offline"` via the
  `result_quality` parameter; a native pass runs the offline pipeline on
  the same provenance and keeps diarization; with no override, a nemotron
  settings engine replays its current quant (`live_streaming_model`). The
  readiness gate validates the pass's **effective** model, so a downloaded
  override is not refused because the remembered size is missing. On
  success: `quality=improved`, derived analysis/Q&A invalidated, and only
  then the source-deletion preference applies. Cancellation/failure
  restores the usable prior result. Deterministic template Apply/Undo is
  a separate text-only workflow.
- One transcription worker at a time; public state `idle`/`running`/
  `ready`/`error`; failures release the lock and retain source audio for
  retry. A recovery draft is view/search/copy only — output saving
  (including delete-after-save), global cleanup, analysis, and Q&A are
  rejected until a final pass succeeds; a Quick transcript is complete
  and usable. Retrying/improving preserves prior visible text; a
  monotonic worker generation stops a late worker from changing a newer
  meeting. Recording start and configuration changes are blocked while
  transcription runs. Closing during Stop saves the source tracks but
  deliberately skips the background final pass (retryable after next
  launch). If the source write itself failed, close is refused and the
  frozen in-memory session stays retryable in the current process (not
  across a forced kill). `cancel_transcription` follows the stale-
  generation rule while synchronously restoring the pre-run snapshot
  (transcript, meeting context, Q&A history); the snapshot fields are
  applied inside the **same** `_transcribe_state_lock` acquisition that
  publishes `_transcribing = False` (BUG-002b), so concurrent sidebar
  actions (`save_outputs`, `transcribe_last`, `get_meeting_audio`) never
  observe one pass's segments mixed with another's stem/wavs; an
  uninterruptible model/runtime call may finish, but its late
  `done`/progress events are discarded; source audio stays available.
- Workspace integrity around meeting boundaries (BUG-002): deleting the
  open meeting clears `_last_stem`/`_last_wavs`/`_last_mode` and emits
  `has_wav=false`, so no "Transcribe" button, player audio, or
  `transcribe_last` retry can resurrect a deleted meeting; the startup
  `_restore_last_recording` only attaches a recording whose transcript
  (final or recovery draft) exists on disk — the newest silent/test wav
  alone no longer becomes the workspace; and no result path persists
  under a made-up stem: `save_outputs`, `_auto_save_transcript`,
  `_auto_save_draft`, `save_analysis`, and the loaded-speaker rename all
  refuse an empty stem (the legacy `"meeting"` fallback wrote orphan
  `meeting.*` files).

## Meeting analysis (`analysis/`)

- `core.py` owns the provider-neutral prompts, 24,000-character chunking,
  strict schemas, normalization/validation, adaptive recovery,
  consolidation, estimates, and grounded-evidence checks;
  `openrouter.py`, `custom_api.py`, `groq.py`, `cerebras.py` adapt it
  (`config.ANALYSIS_PROVIDERS = ("openrouter", "groq", "cerebras",
  "custom")`). `analyze_transcript` / `answer_question` accept an optional
  `cancel: threading.Event` and pass it to every provider request, including
  each summary part's adaptive retries and every Q&A request (BUG-037).
  `core.open_url(request, timeout, *, cancel, direct)` opens those requests:
  with a cancel event the HTTP/HTTPS connection registers its socket in a
  `_CancelScope` whose watcher (0.1 s polls) aborts it with `shutdown` +
  `detach` + closing the descriptor — `http.client`'s `makefile` reference
  defeats a plain `close()`, and on Windows `shutdown` alone does not wake a
  read still waiting for the status line. A read blocked on headers, a slow
  body, one endless SSE line or a non-SSE body therefore raises at once and
  the provider sees the connection drop; any exception after the event fired
  surfaces as `AnalysisCancelled`. Only DNS/TCP connect stays bounded by its
  timeout. Retry backoffs are `cancel.wait`, and the bridge logs both the
  cancel request and the worker's exit. Because a `cancel` event selects the
  streaming branch (the existing transport contract), Q&A requests now stream
  like summaries do (per-read 90 s silence guard instead of the blocking
  total timeout). Tests open through the `core._cancellable_open` seam.
- Streamed Q&A answers: `answer_question(..., on_answer=callback)` (core and
  all four adapters) calls `on_answer(text, complete)` with the `answer`
  field the model has written so far, read out of the partial JSON by
  `core.partial_string_state` / `extract_partial_string` (shared with the
  Interview draft preview). Only the final request streams — the single
  request of a one-part transcript, the merge request of a longer one; part
  passes keep their `progress`. `core._AnswerStream` wraps that request's
  `request_json(payload, key, on_event=...)`, reports `("", False)` when a
  transport `reset` or an adaptive retry restarts it, and `complete=True`
  once the field's closing quote arrives. The returned result stays
  authoritative (evidence validation may still turn it into not-found).
  The bridge's `_answer_delta_sink` throttles the callback to four
  `question_delta` / `live_question_delta` `{text}` events per second
  (restart and completion always pass) and publishes only while the job is
  current, under the state lock: the question slot's generation, not
  cancelled, and `_job_still_current` for the workspace (the same gate as
  `question_progress`), or the same live recording for the drawer. A new
  question and Cancel send `{text: ""}`.
- Stable result shapes: summary `{title, summary, decisions, tasks,
  questions, chapters, model, requested_model, parts, provider}`; Q&A `{answer,
  not_found, evidence, model, requested_model, parts, provider}` (evidence
  = short excerpt + speaker + timestamp; `not_found` true with empty
  evidence when unsupported). When the provider reported usage on ≥1
  successful pass, the summary additionally carries `usage =
  {prompt_tokens, completion_tokens, total_tokens, requests, cost_usd?,
  reasoning_tokens?}`:
  sums cover the passes that reported, a missing `total_tokens` is
  derived from p+c, `cost_usd` only when every counted pass reported one,
  `reasoning_tokens` (part of completion) only when a pass reported it;
  Q&A results carry no usage. The bridge attaches a human-friendly
  `model_name` from the provider's cached catalogue (never a network
  call) to both result kinds and back-fills it onto saved analyses loaded
  by `load_meeting`; analyses saved before `provider` existed read as
  OpenRouter. A Custom-API summary additionally carries `profile_name` —
  the active profile captured at admission, like its base URL, so the
  footer names the profile that actually ran even if the user switches
  afterwards; other providers never carry the key, and analyses saved
  before profiles existed simply omit it.
- Generated title: every summary request asks the same schema pass for a
  bounded `title` in the summary language (normalized and cut to 120
  characters; no extra provider request). When the meeting has no user-set
  title, the bridge adopts it automatically: an unsaved meeting keeps it in
  the pending title buffer (shown in the header, written with the transcript),
  a saved or loaded meeting gets it in `.meta.json` immediately, and a stale
  job names only its original saved meeting if that meeting is still unnamed.
  A manual pending or saved title always wins, and a result without `title`
  changes nothing. Adoption emits `meeting_context` and refreshes history only
  when metadata changed.
- Title without a summary: `generate_meeting_title` sends one request
  (`core.generate_title`, schema `{title}`) to the selected provider and model
  with reasoning switched off. The request carries `speaker: text` lines, whole
  up to `MAX_TITLE_SAMPLE_CHARS` (12,000), else equal slices from the
  beginning, middle and end. It shares the summary's admission (a running
  summary refuses it, since that names the meeting itself), runs one at a time
  and answers synchronously with `{ok, applied, meeting_title}`. The explicit
  press replaces the title the meeting had at the start; a title changed
  meanwhile wins (`applied: false`). A saved meeting the user left is still
  named; an unsaved one only while it stays in the workspace.
- Chunking: long transcripts split at `Segment` boundaries, processed
  independently, consolidated in a final request. The per-part cap is
  model-aware — `chunk_cap_for_context` allows `context_length // 2`,
  floored at 24,000 and ceilinged at 128,000 characters; unknown
  contexts, Custom APIs, and the random free router keep 24k; the bridge
  resolves a selected OpenRouter model's context from the cached catalogue
  (`_resolve_chunk_cap`, worker-thread only). The blocking HTTP timeout
  scales with prompt size (`request_timeout_for`: 120 s + 30 s per
  additional 24k chars); the streaming branch replaces the total timeout
  with a per-read silence guard.
- **Streaming (SSE)** — `_request_json` accepts keyword-only
  `on_delta`/`cancel` (absent = the historical blocking request,
  byte-for-byte). The streaming request adds `stream: true` +
  `stream_options.include_usage`, iterates SSE lines via
  `core.parse_sse_line` (non-dict events skipped, `[DONE]` ends),
  forwards non-empty `delta.reasoning`/`delta.content` through
  `on_delta(kind, text)`, checks `cancel` between lines, and assembles
  the same blocking-shape dict (content joined, last `model`, final-chunk
  `usage`, the choice's last non-null `finish_reason` defaulting to
  `"stop"`) so usage accumulation and adaptive retries work unchanged. A
  mid-stream read failure — silence past `core.IDLE_TIMEOUT_S` (90 s), a
  dropped connection, or a cut-short body — re-enters the bounded retry
  path, and every attempt opens with `on_delta("reset", "")` so consumers
  discard partial text instead of appending. A silent reasoning phase
  (blank lines, keep-alives) still honors cancel. An SSE `{"error": …}`
  event raises `AnalysisError` with the provider's message; a server that
  ignores `stream` and answers plain JSON parses as blocking
  (graceful degradation). `core.analyze_transcript` accepts `on_event`
  (`{"phase": "send", "part", "parts"}` / `{"phase": "merge"}`); the
  adapters wrap the transport so deltas arrive as
  `{"type": "reasoning"|"content", "text"}` events; the bridge publishes
  them as `analysis_phase`: reasoning accumulates into a rolling
  350-character window (`_ANALYSIS_REASONING_WINDOW_CHARS` — the full
  window, never a delta; each reasoning emission also names its current
  `part`/`parts`, so a card restored after a workspace remount can meter
  the run), emissions throttled to 4/s
  (`_ANALYSIS_PHASE_EMIT_INTERVAL`), the accepted-characters counter is
  cumulative across parts and the merge pass, coarse `send`/`merge`
  phases pass unthrottled, `{"phase": "finalize"}` follows the assembled
  result, and every exit path closes with `{"phase": "idle"}`. A callback
  exception is caught and logged — the UI must not be able to kill a paid
  generation. Custom-API specifics: reasoning maps from
  `delta.reasoning_content` (DeepSeek-style) and `delta.reasoning`; reads
  go through `_urlopen` (loopback keeps its no-proxy path); an HTTP 400
  naming stream/stream_options/unknown parameter
  (`_stream_rejected`) gets exactly one automatic blocking retry without
  the stream keys.
- **Saved state** — the bridge tracks `_analysis_saved` and publishes it
  as the `analysis_saved` boolean event: `true` when the visible summary
  is on disk (loaded meeting, successful `save_analysis`, fresh run whose
  auto-save persisted), `false` when a run starts or the workspace clears,
  and with the actual autosave outcome (auto-save on but the transcript
  not yet saved stays honestly `false`). The transcription-start reset and
  the cancel-retranscription snapshot/restore carry the flag too. The
  frontend uses it to disable the Summary Save button with a "Saved"
  label instead of offering a meaningless second save. The sibling
  `analysis_job` boolean event (plus `analysis_job_running` in the
  initial state) tracks the job itself across `load_meeting`, which
  re-points `analysis_state` at the opened meeting: the sidebar progress
  chip stays alive for a background summary while any other meeting is on
  screen, and retires when the slot releases (finish, cancel, stale
  hand-off to the autosave path). `question_job` (plus
  `question_job_running`) does the same for a transcript Q&A job
  (`_question_job_active`, never set by a live-drawer question), so its chip
  and its Cancel survive opening another meeting (BUG-038).
- **Groq transport** (`analysis/groq.py`): reuses the transcription
  `GROQ_API_KEY`; curated catalog (`config.GROQ_ANALYSIS_MODELS`):
  `groq/compound` (default), `groq/compound-mini`,
  `openai/gpt-oss-120b`/`-20b`, `qwen/qwen3.8-27b` — each with family,
  context, `max_chunk_chars`, and a `strict_tpm` flag driving the settings
  warning (the catalog is deliberate: llama models are enterprise-only
  and `/models` mixes in transcription models without pricing). Unknown
  ids normalize to the default on load. The chunk cap is per-model:
  compound runs at 70K tokens/minute on the free tier and keeps 24k
  parts; the gpt-oss/qwen family at 8K TPM would 429 on the first 24k of
  Russian, so those cap at 12k characters. Compound tools
  (web_search/…) are Groq defaults — the app sends no `compound_custom`.
  Transport specifics: every request carries an app `User-Agent` (Groq's
  Cloudflare 403s the bare python-urllib signature, error 1010 — the
  transcription engine never noticed because the official SDK sends its
  own); qwen under JSON mode gets `reasoning_format: "parsed"` (`"raw"`
  is a hard 400, and `"parsed"` routes reasoning into `delta.reasoning`
  for the live phase); a 400 naming `reasoning_effort` strips and
  retries; a rejected `response_format` raises
  `StructuredOutputUnsupported` for the plain-JSON downgrade; every pass
  logs the remaining budget from `X-RateLimit-*` headers (the only
  honest numbers — published tiers float). Streaming (`_read_stream`
  shared in `core.py`), idle guard, reset protocol, usage normalization
  (Groq reports no cost — the footer shows tokens only), and retries are
  identical to the other transports.
- **Cerebras transport** (`analysis/cerebras.py`): its own
  `CEREBRAS_API_KEY` at `https://api.cerebras.ai/v1`; curated catalog
  (`config.CEREBRAS_ANALYSIS_MODELS`): `qwen-3.8-27b` (default; 131k
  context, 24k cap, strict_tpm false) and `gpt-oss-120b` (131k, 12k cap,
  strict_tpm true — the trial window measures ~5 requests and 30K
  uncached tokens per minute); both carry public per-token prices (the
  run itself reports tokens only). The
  Summary reasoning toggle keeps its meaning: on sends the persisted
  `cerebras_reasoning_effort` as `reasoning_effort`, off uses the shared
  disable mapping (`"none"` qwen, `"low"` gpt-oss, which cannot disable
  reasoning). Mirrors Groq: app User-Agent, SSE +
  `stream_options.include_usage`, reasoning-effort 400 strip-and-retry,
  structured-output rejection, `x-ratelimit-*` logging. Backoff
  additionally calls the `on_retry` callback the bridge wires to a
  visible status (`status.analysisRateLimited` /
  `status.analysisRetrying` with delay and attempt counters), so a
  rate-limited run says it is waiting. Key check: `GET /v1/models` with
  the app User-Agent (Cloudflare fronts the API; bare urllib gets error
  1010); a 402 (no permanent free tier; trial credits require a payment
  method) maps to the localized `credentials.billing` key in the check
  and a billing-specific transport message. Settings keys
  `cerebras_model` / `cerebras_reasoning_effort` normalize to catalog
  defaults on load; glossary drafts ride the same provider.
- **System proxy bootstrap** (`app.py` → `system_proxy.apply_system_proxy()`):
  mirrors the WinINET `ProxyEnable`/`ProxyServer`/`ProxyOverride` values
  into `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` unless proxy env vars are
  already set — Python's registry fallback never runs once `NO_PROXY`
  exists, which left VPN-configured machines going direct (Cerebras then
  403s on the blocked IP). PAC (`AutoConfigURL`) needs a JS engine and is
  left alone. Override entries translate to NO_PROXY suffix semantics
  (`*.corp.example` → `corp.example`, `<local>` → the loopback exemption;
  CIDR/interior-wildcard entries dropped); Custom API additionally
  bypasses private-range and single-label intranet hosts
  (`_is_local_host`).
- Live-verified behavior: `deepseek-v4-flash` reasons adaptively — the
  structured summary request produced zero reasoning tokens with
  reasoning enabled — so a run may legitimately skip the reasoning phase;
  the phase card falls back to the writing step gracefully.
- OpenRouter: `openrouter/free` is the default; explicit free or paid ids
  accepted. Strict-schema requests set `provider.require_parameters=
  true` (compatible plain-JSON requests omit it); `provider.
  data_collection` is `deny` unless the user enables
  `openrouter_allow_data_collection` (invalid values migrate to false).
  `list_models()` filters the public catalogue to current text→text-only
  models, marks zero-priced/paid + structured-output capability,
  converts to dollars per million tokens, returns alphabetical groups;
  the bridge caches per session and prepends `openrouter/free`; a
  restored concrete model's capability resolves in the worker before the
  first request (validated compatible JSON mode if the catalogue is
  temporarily unavailable). Stricter account-wide privacy settings can
  still block free providers that train on prompts — matching 404s
  translate to an actionable message pointing at both consent controls
  and confirming the app never selects a paid model automatically.
- Retries are bounded to three attempts for rate limits, server
  failures, connection errors, and invalid response JSON; malformed/
  empty/unsupported structured output gets up to three adaptive
  non-identical attempts (larger output budget after truncation →
  schema-guided plain JSON after incompatible strict output → compact
  JSON-only); repeated truncation stops after the larger-budget attempt;
  authentication/policy/permanent client errors are not retried. String,
  text-part, provider `parsed`, and JSON-part message content are
  normalized before schema validation.
- Credentials: `OPENROUTER_API_KEY` (verify `GET /api/v1/key`),
  `CEREBRAS_API_KEY` (verify `GET /v1/models`), and one optional key per
  Custom API profile — `CUSTOM_API_KEY_<ID>` (sent as `Authorization:
  Bearer` when non-empty; empty supports unauthenticated local servers) —
  live in the git-ignored `.env` with the same private-file lifecycle.
  `write_token(name, value)` writes a single variable atomically (read →
  replace the one line → sibling `.env.tmp` → rename → activate in the
  process environment; an empty value removes the variable), and
  `delete_token` accepts profile variables beside the five fixed tokens.
  `save_credentials` is allowed during a live recording (providers read the
  key at admission, so a key pasted from a "no key" hint takes effect at
  the next question, answer or final pass; saving, the final pass, a batch
  and local setup still lock), `delete_credential` is not; both emit
  `key_presence` (booleans only).
  The Custom transport (`_urlopen`) sends loopback hosts through a
  direct no-proxy opener (a machine-wide VPN proxy would otherwise
  intercept and drop `127.0.0.1`); remote hosts keep the ordinary
  `urlopen` path; URL/auth/catalogue/404/rate-limit/connection/
  invalid-response failures map to localized keys.
- **Custom API profiles** (`custom_api_profiles` + `custom_api_active_id`):
  `[{id, name, base_url, model, key_env}]`, one entry per configured
  OpenAI-compatible endpoint, capped at 20. The id is env-safe
  (`[A-Z0-9_]+`, derived from the name, `CUSTOM`/`_2` fallbacks) and never
  changes, so renaming a profile keeps its saved key; `key_env` names the
  `.env` variable holding that profile's key (canonical
  `CUSTOM_API_KEY_<ID>`). The list is authoritative and
  `custom_api_base_url` / `custom_api_model` remain a **projection of the
  active profile** — `settings.load()`, every bridge writer, and
  `_store_custom_profiles` keep them in sync, because the analysis
  transport, the glossary-readiness check, and the frontend store read that
  single slot. Migration: a file without profiles but with a legacy base
  URL and/or model loads as one profile named "Custom" (id `CUSTOM`,
  `key_env = CUSTOM_API_KEY`) and becomes the active one, so an existing
  installation keeps its endpoint and key with nothing to reconfigure; a
  file WITH profiles wins over the legacy pair, which is then overwritten
  by the projection. A stored URL that no longer parses loads empty (the
  entry stays repairable), a malformed id drops only that entry, and a
  stored active id that matches nothing falls back to the first profile.
  Bridge: `save_custom_profile(id, name, base_url,
  model, api_key)` (no `/models` call — saves offline; empty `api_key`
  keeps the stored key; a non-empty one moves a migrated profile off the
  legacy variable onto its canonical one and deletes the old line;
  returns `field` for the offending input), `select_custom_profile`,
  `delete_custom_profile` (removes the profile and its key, promotes the
  next profile, and deliberately leaves `analysis_provider` alone — an
  incomplete successor reads as not-configured through the ordinary
  readiness checks), `delete_custom_profile_key`. `save_custom_profile`
  activates the provider only when the saved profile has both a base URL
  and a model; every payload carries `provider`, `profiles`, `active_id`,
  and `active`, and a `settings` event mirrors them. `_analysis_key_for
  ("custom")` resolves the active profile's key at call time — with no
  profile at all it falls back to the historical in-memory
  `_custom_api_key` snapshot, which is also the migration's key source
  until a key is saved for the profile. The
  single-slot rules below still describe the active profile's behavior.
- Custom API profile transport: `analysis_provider` is `openrouter` for
  old/partial settings; a valid active profile stores `custom_api_base_url`
  and `custom_api_model` (switching back to OpenRouter preserves them). The
  URL accepts HTTP/HTTPS including localhost, is normalized without a
  trailing slash, and must be the API root — the adapter appends
  `/models` and `/chat/completions` and never sends OpenRouter-specific
  `provider` fields. Initial activation requires a successful, non-empty
  `{data: [{id}]}` catalogue; the saved model remains visible to the UI
  after a temporary catalogue failure.
- Job model: analysis has its own `idle`/`running`/`ready`/`error`
  state; analysis and Q&A run as background jobs (pure HTTP — they do
  not block recording, browsing, a new transcription, or each other:
  a summary and a question run in parallel by policy 2026-09-30, with
  separate slots, snapshots, and cancel events; provider rate limits are
  the user's call) and keep the workspace-level configuration locked while
  running — with one deliberate exemption: the transcription pick
  (`set_engine`/`set_model`/`set_language`) and model downloads may change
  mid-run (admission actions `engine_config`, `model_download`), because
  they only shape the NEXT transcription and each job snapshots its
  provider, model, and key at admission. The AI-helper setters
  (`set_analysis_provider`, `select_custom_profile`, and the OpenRouter /
  Groq / Cerebras analysis-model setters, action `ai_switch`) and the
  analysis settings (`analysis_settings`: reasoning, data collection,
  Custom profiles, auto-save of the summary) are never locked: live
  questions and interview answers read the provider at admission too, and
  no transcription reads them. Mode and devices (`capture_config`) wait for
  capture, saving, a pass, a batch and local setup but not for a summary;
  keys (`credentials_*`) wait only for a pass, a batch or setup, which
  activate the Groq/HF tokens; the after-Stop settings (`post_stop_config`)
  wait for saving, a pass or a batch, which read them, and stay editable
  while recording; the global glossary keeps the full lock (owner decision
  2026-11-27). Rename, delete and export of a meeting wait only for work on
  that meeting (`busy_stems`). The whole table is in
  `gui/webapi/admission.py`. Every pass carries a kind (`post_stop`,
  `improve`, `retranscribe`, `import`). A Start during a `post_stop` pass
  or a deferred pass is allowed and marked `defers` (REC-006):
  `start_recording` first moves that pass to the deferred queue
  (`gui/webapi/deferred_passes.py`). It cancels the pass, keeps the meeting
  in history (an empty draft when no text was saved), queues the pass's
  snapshot (`_transcription_job`: stem, source audio, mode, engine, model,
  language, glossary prompt and terms, speaker names), waits up to 3 s for
  the worker, retires the Live Runtime if a Nemotron/native pass still holds
  it, and refuses with `error.passStillStopping` if a Local pass still runs
  (the queue then holds for 15 s so the retried Start does not meet it
  again). The queue is in memory only and runs one pass at a time once
  nothing else uses the engine: no capture, save, Stop before its own pass
  (`_stop_in_flight`), foreground pass, batch, local setup, Start in
  progress or worker of a cancelled pass still running, and no summary or
  question writing the same meeting. Work-state changes arm a 1 s settle
  timer (`_deferred_kick` from `_publish_admission`), so the new meeting's
  own pass always goes first. A deferred pass runs the same engine path as
  a workspace pass (`_run_pass_engine`, `_pass_result_provenance`,
  `_name_pass_segments`), writes only its meeting's files (final, no undo
  for an auto-applied glossary) and reopens that meeting when it is the one
  open. While it runs, Improve, Transcribe again, import, model, key,
  engine, sound-check, update and recordings-cleanup actions wait
  (`error.deferredPassRunning`), and the open meeting's writers (save,
  summary, questions, speaker names, glossary apply) wait while that
  meeting is queued or running (`error.meetingFinishing`). A failure leaves
  the quick text and warns `warn.deferredPassFailed`;
  `cancel_deferred_pass(stem)` drops a queued pass or stops the running
  one; closing the app stops it. Opening another meeting during a
  `post_stop` pass is allowed and marked `defers` too (REC-007):
  `load_meeting` reads the chosen meeting first (an unreadable one leaves
  the pass running), then `_defer_post_stop_pass("open")` cancels and queues
  the pass without waiting for its worker (no capture needs the engine; the
  queue waits for the worker to exit), sends `notice.passInBackground`, and
  the workspace switches. Asking for the meeting that pass writes answers
  `{ok: true, current: true}` and changes nothing. A pass that was stopped
  counts as cancelled, not failed, even when the cancel surfaces as a decoder
  error. The third user of the queue is a fast Interview/Ghost Stop whose
  recognition had fallen behind (see "Interview Ghost framework"): its item has
  `resume_from` and only adds the end of the text. Each queue item carries
  `cause` (`recording` / `open`; a Start re-queues an item as `recording`).
  A pass that finished between the check and the cancel is not queued
  again. Opening still waits for saving (`error.waitSavePrevious`), capture
  (`error.stopRecordingFirst`) and any other pass
  (`error.waitTranscription`). Improve and Transcribe again over the open
  meeting's final text (`invalidate_saved_analysis`, same stem) keep its
  summary, answers and content generation until the new text commits
  (`_begin_transcription(keep_results=True)`, `_results_on_old_text`,
  event `results_on_old_text`). During Improve a summary or question may
  start and publishes live (`_job_still_current` accepts the flag; decision
  0.4). On commit `_replace_results_locked` records `(stem, old generation)`
  in `_replaced_content`, bumps the generation, cancels a summary or
  question running on that meeting, clears both in RAM, deletes the
  `.analysis.json`/`.summary.md`/`.export.md`/`.qa.json` sidecars and sends
  `notice` (`notice.resultsReset`) when something was reset; a late result
  of the replaced text is never saved into the meeting. Cancel restores a
  `keep_results` snapshot without touching summary and answers, so results
  made during the pass stay. Each pass also gets a watchdog thread
  (`_watch_transcription`, its own thread class so test fakes of
  `threading.Thread` stay worker-only): every event the pass sends renews
  `_transcription_last_signal`; after `_STALL_SECONDS` (300 s) of silence it
  sends `transcription_stalled` `{stalled, seconds}` once, the next event
  withdraws it, and finish or cancel clear it. Nothing is cancelled
  automatically (diarization and model loading send no progress). The pass
  worker catches `BaseException`, finishes the pass as an error and
  re-raises non-`Exception` errors, so the flag never sticks. Each job snapshots
  the transcript, its meeting stem, and a
  content-generation token at start; the generation bumps only on real
  content change (new recording, fresh transcription, remap, deleting the
  current meeting), not on opening another meeting — so a job publishes
  live while the user is on the same transcript, and otherwise a stale
  analysis auto-saves to its original meeting (`write_analysis`, only
  when that transcript exists) with `status.analysisAutosaved`; a stale
  Q&A answer is appended to that meeting's `.qa.json` when another meeting
  or a recording owns the workspace (`_save_background_question_locked`,
  state → output lock order, only for a saved transcript) and is dropped
  only on exit or when its own meeting is open with changed content; with
  `auto_save_analysis` a live result
  is written at once under `status.analysisSaved`. `load_meeting`
  reflects a still-running job as `running`, while retaining that meeting's
  saved summary. Starting a refresh preserves `_last_analysis` and its saved
  flag; only successful replacement changes them. Cancel/error therefore leave
  the previous result usable (ANA-006), including after browsing away and back.
  Job generations and cancellation admission remain unchanged. A completed
  question for the current saved meeting atomically writes `<stem>.qa.json`
  before publishing `question_done`, independently of `auto_save_analysis`.
  Completion checks cancellation/generation, saves, appends and retires the
  slot in one state-lock transaction (lock order: state → output, as on delete).
  `load_meeting` re-reads that sidecar under the same locks, preventing an older
  initial disk snapshot from replacing a just-completed answer. Failed writes
  leave the previous file intact, retain the answer in memory and emit localized
  `warn.questionSaveFailed`; explicit transcript Save retries the chat write.
  Unsaved/missing transcripts create no orphan chat; they retain explicit Save.
  Questions keep ≤50 history entries; the last six exchanges are follow-up context but
  never factual evidence. Neither cloud action starts automatically;
  starting recording/transcription or remapping resets the visible
  analysis and Q&A state.
- **Interview knowledge files (`analysis/knowledge.py`, INT-015)** —
  `parse_index` reads Markdown list links and the legacy `title (path.md)`
  format; `KnowledgeStore.load_index` validates each listed `.md`/`.txt` file
  and builds numbered selector text, preserving headings and paragraphs.
  Paths are URL-decoded once, normalized and checked with `realpath` and
  `commonpath`. At store construction, the nearest ancestor containing an
  `.obsidian` directory becomes the frozen material boundary; otherwise it is
  the selected directory. Links remain relative to the selected index folder,
  so role-specific indexes can reuse shared vault notes. The index itself
  stays in the selected folder and within that frozen boundary, even after a
  directory junction is retargeted. Absolute/external links, vault escapes
  through junctions/symlinks,
  unsupported formats and the root index itself are excluded. Duplicate
  targets keep the first entry. UTF-8 only, an initial BOM is excluded and
  CRLF becomes LF; all other characters and whitespace count toward the
  32,000-character index and 15,000-character file limits. Only the first
  200 index entries participate; omitted entries are counted in the report.
  Oversized files are counted and hashed in chunks without retaining their
  text. The per-session cache uses absolute paths, `mtime_ns` and byte size;
  every use rechecks metadata and path containment, and every index load
  revalidates file availability. Read failures return `DropReason`, including
  `unreadable` for access errors or a file changing during the read, without
  reusing stale content. `report` returns JSON-safe entries, problem details
  and summary counts for localization; `legacy_format` is an advisory and
  does not make a ready entry unavailable. Callers must run filesystem work
  in a worker outside `_interview_lock`.
  `build_selector_messages` sends only the numbered index, a manual
  clarification or the same focus block as answer generation, and the last
  two questions with their file IDs; for a question about the candidate's own
  work its system prompt asks for the best-fitting own-experience file beside
  any topic file. `parse_selection` reads the first JSON
  object/array through fences or prose, accepts numbers/string IDs and
  matching paths or unambiguous basenames, collapses duplicates, and reports
  unknown IDs and selections beyond three. `select_files` returns structured
  outcomes (`ok`, `empty`, `unparsed`, `error`, `timeout`, `cancelled`,
  `disabled`, `no_entries`) and the exact messages/raw reply/usage. It uses
  the existing streaming transports without publishing drafts, then parses
  the assembled reply once; no adaptive validation or retry on `unparsed`.
  `core._payload` supplies Interview's model-aware reasoning-off switch with
  structured output disabled. One private cancellation event is shared by
  an external-cancel watcher and a 20-second timer covering primary, reserve
  and internal retry backoffs; the first stop source determines the status,
  and completion cancels the timer and stops the watcher. A latched content
  delta closes the reserve boundary even after a stream reset. Cancellation,
  timeout, validation failures and privacy refusals never start a reserve;
  other failures before content can use one reserve. Error summaries mask
  configured credentials. Provider modules and their defaults are unchanged.
  `gui/webapi/interview_knowledge.py` connects the store to both the tier and
  legacy workers. Start freezes the folder beside the profile and launches a
  daemon check; store creation and all reads stay off the capture thread and
  outside `_interview_lock`. The raw session snapshot adds
  `knowledge: {enabled, status, summary, problems}` (`unchecked` before Start,
  `checking` until the worker finishes). Only that Start report drives the
  session warning; per-press failures do not replace it. A stale check cannot
  publish into a newer or restored session. An index exceeding 32,000
  characters disables the base until the next session.
  Each press owns an Event/Lock/result cache. The first arriving worker,
  including Full before it waits for Quick, resolves the selection once;
  other workers wait for it. Quick's primary/reserve routes freeze at
  admission, using Full when neither Quick route is usable. Each new press
  revalidates the live index and selected files; Quick/Full/Retry of an
  existing press reuse the same contents and hashes without rereading.
  Cancel or a new press interrupts a pending selector and retires its
  consumers. After selection, named-tier cancellation remains independent.
  Legacy Retry keeps its group separately from the deep-copied retry snapshot
  so locks and Events never enter serialization. No selector call is made for
  disabled/unavailable indexes. Read failures skip whole files; unexpected
  knowledge failures leave ordinary answer generation available.
  The trace records `kb_index` at Start and when the validated index report
  changes (including availability/ID changes with the same index text), one
  `kb_select` per press with exact selector messages via `prompt_ref`, and
  `kb_inject` beside each actual provider `request`, including adaptive and
  reserve attempts. Request/attempt IDs link hashes, sizes, mtimes, rejected
  selections, read failures and budget drops. Disabled bases record disabled
  index/selection events and empty injections. One INFO line per press gives
  status, file count and latency; Retry adds no new selection line. No-save
  sessions retain all of this only in RAM.
- **Interview answers (`analysis/interview.py`, INT-001..005)** —
  provider-neutral suggestion generation on the Call profile (`me` =
  candidate microphone, `them` = interviewer loopback).
  `_resolve_interview_transport` shares provider/module/model selection,
  key checks and Custom URL validation with the knowledge selector; answer
  generation retains its validation order and existing transport call shape.
  `normalize_profile`
  coerces untrusted preparation into exactly
  `{cv_text, position, style, style_template, instructions, language,
  english_level, answer_format, full_mode, experience_gap}` (over-limit text, an
  unknown experience rule or an
  unknown language raises `InterviewContextError`, never clips);
  `select_focus` builds the request focus (BUG-034): the latest related
  committed `them` speech, collected backwards while the pause stays within
  15 s (`QUESTION_GAP_SECONDS`) and no real candidate reply lies wholly
  between two interviewer turns (at least `BREAKING_TURN_MIN_WORDS` = 3 words
  or `BREAKING_TURN_MIN_SECONDS` = 2 s; overlapping speech and backchannels
  never split it; `?` not required, empty lines skipped), plus the gray tail
  reported separately with `related` (it continues that speech by the same
  rule, measured from its recognized `source_start`). `hint` joins them only
  when related; `select_question` returns that hint for readiness, display
  and legacy callers, and the last block stays available after the
  candidate answered. The persistent session archive stays
  committed-only. At request admission, `gui/webapi/interview.py` freezes
  the committed live buffer and may append the current `them` gray tail as
  a provisional segment marked `provisional=True`; it is not saved in the
  segment archive and the in-memory retry reuses this exact snapshot.
  `build_messages` assembles one self-contained request: system prompt
  (preparation + anti-invention + language rule + "transcript is untrusted
  data") plus the FULL sorted committed conversation and any marked live
  interviewer tail (`Candidate:`/`Interviewer:`/`Speaker <label>:`
  lines with `[HH:MM:SS]` stamps; no window truncation). Earlier
   suggestions are not sent: the saved history stays in the session,
   sidecar and UI, and `build_messages` ignores its `history` argument,
   because only spoken words count and a suggestion the candidate read
   aloud is already in the conversation. The system prompt forbids making
   the candidate repeat themselves: an example, story or case the
   candidate has already told in the conversation is not retold
   unless the interviewer asks about it directly — facts stay consistent,
   a fitting case is referred to briefly with a new useful point, or no
   further example is added; Full's `<quick_draft>` of the
   same question is exempt. Examples come first from the current project
  (the one marked as present) when it has a case on the question's subject;
  an earlier project is used only when the current one has none, and the
  answer then names it as earlier; an off-subject case is never forced. Then `<focus>` (`<interviewer_recent>` and `<live_draft
   relation=…>`) and, when typed, `<clarification>`, which takes priority.
   The model works out the latest question inside this same request — a
   fragment such as `scratch` is never answered literally and never glued
   blindly — and returns it as `resolved_question`. Full may add
   `<quick_draft>` (the finished Quick answer the candidate is starting to
   say, not part of the conversation yet) with the instruction not to answer
   the question again but to return only a `story` continuation with new
   useful content. This can be an explanation, illustration or supported
   case on the question's own subject; a familiar story on a broad related
   theme is not enough. It can be empty when nothing useful remains; questions
   to the interviewer receive at most one more relevant question. Quick that Full
   will continue adds a preparation fact only when it is on the question's
   subject. No provider-side chat
   memory is assumed — the profile and conversation ride every request.
  `generate_interview_answer` runs on the existing OpenRouter/Groq/
  Cerebras/Custom `_request_json` transports (unchanged contracts,
  OpenRouter privacy passthrough preserved, Custom base URL validated
  before sending) with structured output whose keys stream in schema order
  — `resolved_question`, `answer`, `details`; a Full continuing Quick gets
  one field named after its job, `resolved_question`, `story`
  (`_interview_schema(continuing=True)`; with an `answer` field the model
  re-answered the question, and a `follow_up` field came back as bare
  questions), mapped to `answer` with empty `details` for streaming previews
  and the result; a list of strings in a text field (plain-JSON providers)
  is joined line by line — and
  the shared validated-retry path; plain-JSON
  providers may omit the first/last keys (`resolved_question` then falls back
  to the clarification or focus hint, `resolved_question_source` says which).
  `answer` is the complete spoken reply and `details` contains optional
  extra material. Structure follows the actual question: a simple
  clarification can have one or two sentences, a comparison covers the
  alternatives, and a how/why question explains the mechanism or reason.
  Paragraphs, lists and examples are chosen for that purpose, with no
  mandatory bridge, story or minimum word count.
  The prompt asks for a human speaking voice (reasons, simple linking words,
  contractions, no filler openers) built for being said aloud: no dash,
  semicolon or brackets join parts of a sentence (an aside becomes its own
  short sentence or is joined with a spoken word; ranges use "to"). Read top
  to bottom, an answer with bullets is one continuous spoken answer. A short
  introduction is optional; any promised points must follow, and a named
  count matches them. First/Then/Finally is for real steps in time order.
  Light Markdown
  in both fields: **bold** for the few key phrases (at most one per sentence
  or bullet, never a whole sentence), `- ` bullet lines that are complete
  spoken sentences (never a label with a colon), short `code` spans; no
  headings, tables or HTML, and `resolved_question` stays plain text. The
  frontend renders that subset as text nodes (`answer-markup.js`,
  `AnswerText.svelte`).
  The system prompt carries the preparation as labelled
  blocks: `Vacancy (role, company and requirements…)`, the CV, optional
  `Candidate knowledge base`, `Candidate answer style` (older profiles
  only), `Candidate personal rules (… always apply)` and
  `Experience the preparation does not cover (the candidate's choice; always
  apply)`; the tier precedence covers length/structure wishes anywhere in
  that preparation. The experience block follows `experience_gap`.
  `approach` keeps every fact rule and tells the model not to deny or claim
  an unmentioned tool or practice, never to open with "I don't have
  experience with …", and to say how the candidate does or would do it.
  `own` answers the gap as the candidate's own ordinary work on the current
  project; `_OWN_EXPERIENCE_SWAPS` rewords the four fixed sentences that
  forbid it (in the base rules and the final check), because a personal rule
  alone loses to them. Stated facts, stated limits, evidence qualifications
  and the ban on new employers, clients, certificates and unstated exact
  figures stay in both modes.
  The built-in format `by-question` shapes the reply by the kind of question
  (one to three sentences for a simple one, the answer and two to four
  bullets for a how or why, a short story in small paragraphs for
  experience), never one block longer than three sentences, and its
  continuation chooses its own opening or stays empty.
  `check_interview_preparation` (`gui/webapi/interview_check.py`) runs one
  sample question outside any session: a single interviewer segment, no
  history, the saved knowledge folder and the tier routes (the saved ones,
  or the `routes` draft of the call: `_interview_tier_resolve_locked(tier,
  draft)` resolves a route from given provider fields with the saved keys and
  base URLs; the draft is validated like `set_interview_tier` and never
  written), Quick and then Full
  (continuing Quick unless `full_mode` is `standalone`), the draft's
  `format_texts` when given. It writes no history, sidecar or trace, runs one
  check at a time and is refused while a recording exists. `kb_files` names
  the selected files only when a successful answer carried them (not after a
  failed request or a prompt-budget drop).
  `build_messages` and `generate_interview_answer` accept an optional
  `knowledge` list of `{path, title, content}`. Files appear whole, in the
  supplied order, inside `<kb_file path="…" title="…">` immediately after
  the CV (before style/rules when the CV is empty). Attribute values are
  escaped; content and its whitespace are preserved. Only a nonempty list
  extends preparation fact priority to include the knowledge base, applies
  qualified fact priority to CV/file conflicts without blending, and
  reminds a continued Full to consider those files. Explicit evidence
  qualifications and personal rules outrank a more detailed or first-person
  description of an unverified/training scenario. `None` and
  `[]` add nothing: the messages match the knowledge-free golden fixtures
  byte for byte for legacy, both Quick shapes and standalone/continued Full.
  `english_level` `b1`/`b2` adds one CEFR line for English answers (B1:
  named level, connected speech — mostly short sentences of about 15 words
  joined with simple linking words, full grammar with articles, everyday
  words — and one example pair).
  The answer policy (BUG-035, INT-004) builds a fitting answer even without
  ready material, with the fact priority candidate's explicit corrections
  and confirmations → qualified preparation → Quick draft; stated projects, employers,
  dates, stack and numbers are never contradicted, number categories stay
  distinct, no new employers/projects/roles, personal actions or measured
  results are introduced. Unverified/training examples remain conditional;
  hypothetical numbers are labelled as hypothetical, never personal estimates.
  Missing preparation is no evidence:
  experience, clients or results it does not state are neither claimed nor
  denied, and technical answers name the outcome a check proves (one charge
  per order, not one HTTP request). After the preparation, a spoken form
  check repeats the spoken-form and complete-points rules, because CVs and
  notes are often written with dashes the model would copy. A final check
  closes every system
  prompt after the preparation, so preferences earlier in the prompt (such as
  a wish for confident answers) are less likely to outweigh it; it is an
  instruction, not enforcement: a price, bill, plan, client, certificate or exact count the
  preparation does not give, or a premise it does not show, is neither
  supplied nor confirmed; the answer explains how such a thing is decided
  instead (BUG-066/067). `auto`
  answers in the current question's language in every response field,
  including Full when its Quick used the wrong language. The rule follows
  preparation; an explicit language is independent of UI/recognition.
  Ambiguous technical recognition is interpreted using the immediate topic,
  while a clear new topic and the frozen question's available scope are
  preserved. These prompt rules need provider observations for acceptance.
  Streaming accumulates only
  `kind == "content"` into a raw buffer and previews
  `{"resolved_question", "answer", "details"}` via robust partial-JSON
  extraction (raw JSON never reaches the UI; `reset` republishes empty
  values). Quick details are joined into its main answer both in string-field
  previews and final normalization, so all speech stays visible and becomes
  Full's basis. Clearly dangling point introductions trigger the existing
  bounded adaptive retry with a completeness instruction. Complete short
  answers and ordinary technical colons stay valid; this conservative check
  is not a semantic quality or multilingual completeness guarantee.
  An optional `on_event` hook reports each attempt's exact
  post-budget payload messages and its first content token for the trace; the result
  carries the real `model`/`requested_model`/`provider` plus
  provider-reported `usage` when present. No `max_tokens` cap (hidden
  reasoning budgets must not starve the visible answer).
  **Budget is honest, never lossy:** UTF-8 bytes are the conservative
  upper bound against `context_length` minus the output reserve
  (`min(4096, context // 4)`), and the 128 000-character input guard
  applies on top (`DEFAULT_MAX_PROMPT_CHARS`). If only knowledge makes a
  prompt too large, the whole knowledge block and its conditional rules are
  removed, restoring the original preparation; files are never clipped or
  removed one at a time. This is checked before generation and on each
  actual payload, including provider JSON instructions, adaptive retry
  suffixes and the reserve's context limit. A drop stays in effect for the
  rest of that generation, preserving schema/retry instructions; the result
  gains `knowledge_dropped: "budget"`. The hook emits `kb_dropped` with
  `reason: "budget"` once; every `request` event carries the
  post-budget payload messages and the drop flag when present, including
  plain-JSON schema instructions and adaptive attempts without knowledge.
  A prompt that also exceeds the budget without knowledge still raises
  `InterviewContextError` ("choose a larger-context model") with
  the full archive and history preserved — no trim, no compaction, no
  silent model switch. Cancellation uses `core.AnalysisCancelled`
   checkpoints; an empty request with no committed interviewer speech and
   no current gray `them` tail, an unknown provider, or a missing key
   fails before any send. The 4 000-char bound applies to the explicit
   manual clarification only — a long automatic interviewer turn never
   blocks the ordinary conversation-mode request. `ask_interview_answer`
   keeps its public `question=""` signature (empty = conversation mode);
   `select_question` (the focus hint) supplies readiness /
   `submitted_question` / the history `question`, while the model's
   `resolved_question` labels the answer in the slot, history, export, MCP
   and later prompts. The request
   mode (`question_override`) is
   frozen internally with the snapshot for retry (defaulting true for
   legacy frozen-snapshot compatibility).

## Diarization (`diarize/`)

- `pyannote_diar.py`: `diarize(audio, min_speakers, max_speakers)` —
  soundfile decode, in-memory 16 kHz waveform to pyannote, turns back;
  `DiarizationError` on failure (the transcription layer converts it into
  a warning-bearing partial success so usable text is retained). The
  pipeline loads by the stable `pyannote/speaker-diarization-3.1` name
  (pyannote 4.0.7 resolves it to community-1) with `token=` — the v4
  rename of the removed `use_auth_token=` — falling back for 3.x installs;
  the v4 `DiarizeOutput` result is unwrapped through
  `.exclusive_speaker_diarization` (a bare 3.x `Annotation` still works).
- `merge.py`: `merge(segments, turns)` fuses turns into `Segment`s by
  timeline overlap.
- `assign.py`: `assign_speaker_ids` (raw voices → stable
  first-appearance `speaker_N`), `assign_me_them` (first speaker =
  `me`), `first_speaker`, and
  `apply_display_names(segments, me_name, them_name,
  preserve_existing=False)` (me → `me_name` or "me", them → `them_name`
  or "them", else `None`; save paths use `preserve_existing=True` so
  loaded historical names survive a resave). `WebApi.set_speaker_names`
  applies a `{speaker_id: custom_name}` mapping and rewrites an
  already-saved transcript without changing compatible roles; an accepted
  mapping also synchronizes `_last_segments_raw` and the glossary Undo
  snapshot (BUG-019: a failed write propagates nothing). A loaded
  Call meeting's "them" name goes through `set_them_name` instead (no
  `speaker_id` identities). An unsplit import receives only `speaker_1`.

## Output (`output.py`)

- `write_text` → `output/<stem>.txt`: `[HH:MM:SS] <label>: <text>` where
  `<label>` is `speaker_name`, the `speaker_id` fallback, the role, or
  `unknown`. Draft saves prefix `[DRAFT] `.
- `write_json` → `output/<stem>.json`: fixed schema
  `[{start, end, speaker, text, confidence}]` plus optional
  `speaker_name`/`speaker_id` alongside `speaker` (`null` when unset).
  Draft saves use the compatible wrapper `{"draft": true, "segments":
  [...]}`; loaders accept both shapes.
- `write_both` writes both and only then (optionally) deletes source
  audio (`delete_wav`, legacy name). Draft saves never delete retryable
  source audio; audio is never deleted on a write failure.
- `<stem>.meta.json` retains the title and a nested `transcription`
  provenance block: `engine` ∈ `local`/`groq`/`nemotron`, `quality` ∈
  `quick`/`final`/`improved`/`unknown`, `method`, `model_id`, `language`,
  optional `remote_speakers_combined`, the normalized per-meeting
  glossary a later Quick improvement needs, and `incomplete: true` on a quick
  text whose end is not recognized yet (absent otherwise; re-saves of the quick
  text keep it, any pass over the whole recording clears it). Schema v2 also stamps
  `schema_version`/`app_version`, the recording `mode`
  (`call`/`room`/`online` — reopen and startup restore treat it as the
  fact and keep the file-shape inference only as the legacy fallback), and
  `saved_at` (the history date chain is the persisted field, then the
  `meeting_` stem timestamp, then the file mtime — a rewrite or rename can
  no longer move an import's history date; transcription completions
  re-stamp the moment, re-saves preserve it). Meetings without a sidecar
  (or with an unrecognized quality) load as `quality="unknown"` — the
  honest value, never a fabricated `improved`; a sidecar predating
  `engine` reads back empty (the frontend derives it from
  `method`/`model_id`). **Automatic source deletion applies only after
  `quality=improved`** — `quick` still owes an Improve pass, `final`
  keeps the tracks for a re-transcribe, and `unknown` (legacy sidecar)
  must never silently delete the only retry input; an explicit cleanup
  confirmation warns that it removes the improvement path. Draft saves
  write no provenance but do stamp `mode`/`saved_at`/versions
  (`stamp_recording_metadata`), and every history row carries the
  `draft` flag.
- The bridge freezes display names onto segments (`apply_display_names`)
  immediately before `write_both`, for manual and auto saves alike.
  `delete_saved_analysis` removes only derived analysis/summary/Markdown
  sidecars after a successful re-save, never before the transcript pair
  is written. When a pass replaced the text of a final transcript
  (`improve_transcript`, or `transcribe_last` over a non-draft transcript
  — both pass `invalidate_saved_analysis`), `delete_saved_questions` also
  removes `<stem>.qa.json` at that point, and the current workspace thread
  is written right after it. A glossary apply marks the content dirty but
  keeps the question thread. The bridge's output lock serializes transcript, analysis,
  Markdown export, and meeting deletion so readers never see a partial
  write.
- **Atomicity:** every disk writer in `output.py` (`write_text`,
  `write_json`, `write_both`, `write_analysis`, `save_meeting_title`,
  `save_meeting_link`, `save_folder_record`, `export_markdown`) writes a sibling
  `<name>.tmp` and `os.replace`-s it
  onto the final path — a crash leaves the previous file untouched
  rather than truncated. Every `.meta.json` update is read-modify-write under one
  module lock: the folder worker and a rename from the page hold different bridge
  locks, and the later write must not bring back the other's old value.
  Reading it takes the same lock: a file caught in the middle of being replaced
  looks like a meeting without metadata. Windows also refuses to replace a file
  that anything has open, so `storage.patiently` tries again for under a second.
  `credentials.delete_token` rewrites `.env` the
  same way so a failed delete cannot wipe the other tokens.
- `save_outputs` may persist a completed transcript while analysis or Q&A
  runs (both workers use deep-copied snapshots); saving stays blocked
  during recording and transcription.
- Exit/cancel: `WebApi.analysis_in_flight` tracks the live worker; native
  close and Tray → Exit request an exit-confirm event when either job is
  active; `exit_wait_and_save` marks shutdown, joins active workers for
  up to 120 s, and lets analysis persist before the window is destroyed
  (a Q&A worker is joined without analysis autosave); `exit_now` abandons
  the request. `cancel_analysis`/`cancel_question` release the admission
  slot **immediately** (UI idle at once, a new job can start) and set a
  per-job `threading.Event` plus bump `_analysis_job_gen` /
  `_question_job_gen`: the still-running worker observes the event
  cooperatively (between chunk parts, between retries, in the progress
  callback, right before publishing) and discards the result; because the
  generation was bumped, a worker returning after the slot was freed or
  reused exits silently. A single in-flight `urlopen` (timeout 120 s)
  cannot be interrupted — the worker drains it, but the user never waits.
  `prepare_close` sets the same events so closing aborts at the next
  checkpoint.
- `write_analysis` separately writes `<stem>.summary.md` (people) and
  `<stem>.analysis.json` (integrations); transcript schemas unchanged.
- `list_saved_meetings` scans transcript JSON newest-first (skipping
  `.meta.json`, `.qa.json`, and `.analysis.json` sidecars so they are
  neither logged as invalid meetings nor scanned as transcripts — this
  also keeps the MCP stdio server's stderr clean); malformed files are
  logged and skipped, while merely mistimed segments (`end < start`) heal
  by swapping — one warning per meeting per process, so a history scan can
  neither hide a meeting nor spam the log over one bad line. Each row carries compact metadata including unique
  display speaker names, `participants` (only NAMED people: the same labels
  without the `me` role, unnamed `them`/`unknown`, and default diarization
  labels such as "Speaker 3"), `mode`, `summary_excerpt` (the
  summary's first sentence, ≤180 chars, empty without a summary),
  `has_interview`, a validated `analysis_icon` (a known id or `null`),
  `print` (the meeting's picture, `meeting_print`: the duration cut into
  48 equal buckets, one digit 0–9 per bucket for the share of it covered
  by speech — `outer` for the `me` role and unattributed lines, `inner`
  for `them`; any speech reads as at least 1 and a ring nobody spoke on
  is `""`),
  and the normalized `transcription` block — legacy meetings report empty
  fields rather than a guessed engine. `search_saved_meetings(query)`
  backs the History full-text search (`search_meetings` bridge method):
  a `casefold` substring match over every transcript's segment text,
  skipping sidecars; per matching meeting it returns the match count and
  the first hit's segment start plus a ±60-character snippet with the
  match offsets. Queries under two characters return nothing. The analysis schema
  has an optional `icon` field: the summary model picks one of
  `analysis.core.ICON_IDS` (`doc`, `notebook`, `mic`, `people`, `work`,
  `coffee`, `audio`, `book`); unknown ids normalize away; a merged long
  meeting falls back to the first partial with a valid one.
- `load_saved_meeting` validates the exact filename stem, reconstructs
  `Segment`s (reading `speaker_name` back, missing → `None`), and loads
  the optional `.analysis.json`. `saved_at`/`day` come from the
  date-stamped stem, or from the file mtime in the **local** timezone when
  the stem carries no date pattern (imports, copies). The bridge blocks workspace replacement
  during active work, then restores transcript/analysis/source-audio
  availability and frontend state without changing on-disk schemas, and
  clears the ephemeral name/glossary state. The direct history-copy
  action reuses this validated loader and formats the timestamped text
  entirely on the Python side.
- `export_markdown` / `WebApi.export_meeting` create `<stem>.export.md`
  with transcript metadata, speakers, and only the non-empty summary
  sections. For the current stem the bridge deep-copies segments, analysis
  (including explicit `None`), the complete Q&A history and title under
  the state lock into `meeting_override`; matching interview suggestions
  are copied under the interview lock, without profile/CV. No saved
  transcript is needed, stale disk text/analysis/Q&A cannot replace the
  snapshot, and source files are never saved as a side effect. A different
  stem reads its saved transcript/analysis/Q&A and interview sidecar.
  The older direct `analysis_override` option remains supported. Chapters
  have one clock prefix, Q&A evidence retains zero timestamps, and every
  Q&A entry exports (no arbitrary truncation/paging in a static document).
  Only the atomic Markdown artifact is written; deletion removes it
  alongside the other files (BUG-013).
- The `done` events carry both `speaker_id` and `speaker_name`;
  Room/import custom names follow `speaker_id` across retry and legacy
  role remapping.
- **Interview sidecar (INT-006)** — `write_interview_session` /
  `load_interview_session` persist one session as additive
  `<stem>.interview.json` (`INTERVIEW_SIDECAR_VERSION = 1`):
  `{version: 1, profile, segments, history}` where segments are stable
  transcript-schema dicts (validated through the same loader, so a
  malformed sidecar raises the same clear `ValueError`) and history
  entries keep question/answer/details/model/usage plus per-snapshot
  `created_at`/`segments_count`/`snapshot_end`. New successful entries also
  carry `kb_files`, the relative paths actually injected (empty after a
  budget drop). Old entries without it stay unchanged; a non-list is dropped,
  and a list retains only nonempty strings, in order. These paths feed the
  selector's last two questions but stay out of Markdown and MCP exports.
  Writes are atomic via
  `_atomic_write_text` (the bridge serializes under `_output_lock`; no
  API key ever enters the snapshot or the file). `list_saved_meetings`
  skips `*.interview.json` so a sidecar is never a meeting;
  `delete_saved_meeting` removes it with the meeting; `export_markdown`
  appends `## Interview questions and suggestions` (one bullet per entry:
  `Q:`, suggestion, details) without repeating CV/preparation. The bridge
  (`gui/webapi/interview.py`) saves on ask admission, on success, on Stop
   drain, and throttled live (at most 1/s); a save failure keeps the whole
  RAM session with a retryable `save_error` (`save_interview_session`
  retries it) that is visibly distinct from provider errors. Retry
  reuses the frozen snapshot, question, profile, and request mode unless
  the user asks anew on fresh speech. Opening a
  meeting restores its session read-only (`ready` when history exists,
  warn + plain transcript on a corrupt sidecar); deleting a meeting drops
  the matching RAM session only after successful deletion.

## Sharing and meeting folders (`meeting_folder.py`)

`output/` and `recordings/` stay the app's own storage. `meeting_folder.py` makes
the copy for people (OUT-008, OUT-009): `<library>/2026-12-23 10-30 <title>/` with
`<date> <title> - <word>.mp3|.txt` files and a `.url` shortcut to the call.

- **Names.** The start comes from the recording's stem, `saved_at` only stands in
  for imports. Titles lose characters Windows refuses and are cut between words so
  that no path exceeds 259 characters; an untitled meeting is "Call, Anna". The
  app stores "me", "them" or "Speaker 1" for a speaker nobody has named; the files
  use the reader's words instead, also for the owner of a task. The
  words come from the page (`configure_share_labels` → `Labels`), because the
  backend never translates. Texts are UTF-8 with a BOM and CRLF, which phones and
  mail previews read correctly.
- **Better files.** Raise `TEXT_VERSION` or `MIX_VERSION` when the app learns to
  make the same texts or recordings better: folders that are already there follow.
- **The user's changes stay theirs.** `.meta.json` keeps `folder`: the path, its
  file-system id, the name the app gave and `{name, size, mtime, source}` of every
  file written. A file whose size or time differs is never rewritten, renamed or
  deleted. A deleted file or folder returns only when it is asked for. A folder the
  user renamed is found by its id and keeps the new name. One file that cannot be
  written, or a new name that an open file blocks, does not hold back the rest and
  leaves the meeting due for another try.
- `gui/webapi/share.py` (`ShareMixin`) — `share_meeting` runs one job in a thread:
  it builds the picked files (the open meeting comes from RAM, so an unsaved
  summary is included), then puts them on the clipboard
  (`_common.set_clipboard_files`: `CF_HDROP`, the way Explorer copies) or shows
  them. Browsers drop text next to files, so the link is copied apart.
- **The worker** (`meeting-folders` thread, `meetings_folder_auto`) keeps a folder
  for every meeting saved after `meetings_folder_since`. Every save ends in
  `_emit_meeting_history`, which wakes it; three seconds later it compares each
  meeting's files, title, link and audio with the stored signature, so a restart
  loses nothing. It never runs next to a recording, a pass, a batch or a share job:
  the mix is interrupted between blocks and done later. With `delete_wav_after` on
  no copy of the voices appears by itself. A meeting that failed is tried again
  only after it changes; the error shows in Settings.
- Deleting a meeting deletes what the app wrote in its folder; if anything else is
  there, the folder stays and `warn.meetingFolderKept` names it. A deletion never
  waits for a mix: a build of that meeting cleans up after itself. The deletion
  (`_share_release`) and the end of a build (`_share_remember`) each take one step
  under `_output_guard`, so one of them always sees the other and no folder stays.
- **Call link** (`link` in `.meta.json`): `claim_meet_session` stores the Meet
  address as soon as an auto-started recording is claimed (not for an Interview
  whose materials are not saved); `set_meeting_link` adds or changes it by hand.
  Only `http`/`https` addresses are accepted.
- A source run keeps the library in the project directory; `.gitignore` lists its
  name in all 15 languages.

## MCP server (`mcp/`)

- A read-only Model Context Protocol surface over saved meetings:
  `queries.py` wraps `output.py` reads into `list_meetings` /
  `search_meetings` / `get_meeting`; `server.py` implements the
  newline-delimited JSON-RPC 2.0 subset (`initialize`, `tools/list`,
  `tools/call`, `ping`) with no dependencies. Rows and details expose the
  transcription provenance, the `draft` flag, and (detail only) the
  per-segment `role` (`me`/`them`) and stable `speaker_id` beside the
  display label, so an agent can answer "what did I say" and "was this a
  quick pass" without guessing from names. `get_meeting` also returns the
  saved Q&A chat (`qa_history`) and the interview suggestions
  (`interview_history`, restricted to the suggestion/result fields — id,
  question, answer, details, model, model_name, provider, usage,
  created_at, segments_count, snapshot_end; the preparation profile and
  CV are excluded from the payload), and a corrupt `.interview.json`
  degrades to an
  empty history while transcript, analysis, and Q&A stay readable.
  `search_meetings` matches titles, transcript text, analysis prose
  including chapter titles and summaries, and Q&A
  questions/answers/evidence excerpts (a zero timestamp is preserved);
  it enumerates transcript candidates once (the `.analysis.json` /
  `.meta.json` / `.qa.json` / `.interview.json` sidecars are never
  candidates and no history pre-pass runs), parses each transcript once,
  and skips an unreadable or disappearing file instead of aborting the
  search; results stay newest-first up to the requested limit.
  Source-mode clients spawn
  `python mcp/stdio.py` (cwd-independent launcher that forces the console
  interpreter over the GUI's `pythonw.exe`); frozen releases ship the
  bundled one-file `MeThemRecorder-mcp.exe` (`packaging/McpServer.spec`);
  both run over stdio so assistants can read `output/` even with the GUI
  closed. Bridge: `get_mcp_state`, `connect_mcp_client`,
  `disconnect_mcp_client`.
- `registration.py` read-modify-writes five client configs with `.bak`
  backups and atomic writes: Claude Desktop
  (`%APPDATA%\Claude\claude_desktop_config.json`, `mcpServers`;
  documented, restart required — not verified live) and Cursor
  (`~/.cursor/mcp.json`, `mcpServers`); ZCode in its native user config
  (`~/.zcode/cli/config.json`) under `mcp.servers` as
  `{command, args, env}` (connecting also removes any stale legacy entry
  from the `~/.agents/mcp.json` fallback); OpenCode
  (`~/.config/opencode/opencode.json`) under `mcp` as
  `{type: "local", command: [...], enabled: true}` (verified against
  OpenCode Desktop 1.18, which merges `config.json` → `opencode.json` →
  `opencode.jsonc`; OpenCode 2 normalizes the V1
  shape in memory); Codex CLI (`~/.codex/config.toml`) as a
  `[mcp_servers.<key>]` TOML table rewritten with full-file
  parse-verify + rollback — the stdlib has no TOML writer (verified
  against `codex mcp list/add/remove` 0.153.4).

## Meet auto-record (`meet_auto/`)

Records a Google Meet call in a browser without any Google account or
network access (MEET-001…006). Off by default; while off nothing runs and
nothing is read.

- `presence.browsers_holding_mic()` reads the Windows privacy store
  `HKCU\…\CapabilityAccessManager\ConsentStore\microphone\NonPackaged`: a
  browser exe (`chrome`, `msedge`, `firefox`, `brave`, `opera`, `vivaldi`)
  whose `LastUsedTimeStop` is 0 holds the microphone; `None` = unavailable.
  On a real Edge call the mark lasts the whole call, also muted and with the
  tab in the background, and clears about 3 s after leaving.
- `identify.identify_meet()` finds the call's link code and name through
  UI Automation (pythonnet + .NET `UIAutomationClient`, full assembly name,
  4 s time box): the first Edit with a `meet.google.com/abc-defg-hij` value
  (its accessible name is localized) and the selected tab's name cut at
  `NBSP–`; the window title (`Meet - <name>`, Edge appends a localized
  "N more pages" tail) is the fallback without a code. Not Meet → `None`.
- `rules` — settings defaults/normalization and per-meeting rules keyed by the
  link code: `{record: always|never, title, them_name, mode: call|interview,
  interview_profile, summary, last_seen}`, at most 500 (oldest `last_seen`
  dropped). A recurring series keeps one link, so a rule covers the series.
- `controller.MeetController` — pure decisions with injected time. A call
  runs from the browser grabbing the mic until it released it for 60 s.
  Join: paused/busy/not Meet/rule `never` → skip; otherwise a start (asking
  for a new meeting when `meet_new_meeting = ask`, remembering it as
  `always` when `record`). A call already running when watching begins is
  never recorded. An unclaimed start expires after 20 s; the user's own Stop
  prevents a restart until the call ends; leaving stops a claimed recording
  when `meet_stop = leave`; prompt silence for 30 s means "only now".
- `gui/webapi/meet_auto.py` (`MeetAutoMixin`) — the `meet-auto` daemon thread
  ticks every 2 s (ticks are skipped while `_closing`). A start first applies
  the meeting's mode/profile and `meet_engine` through `set_engine` /
  `set_mode` / `select_interview_profile` (not ready → warn, no start, nothing
  downloaded), then sends `meet-start` (one-time token, title, them name,
  ask flag) to the window through the host's event queue; the frontend starts
  through the ordinary Start and calls `claim_meet_session(token)`, which binds
  only a session started after the token (by `_content_gen`). After the
  claimed session ends: edited title/them name update an `always` rule,
  changed choices are restored once the app is idle and the user has not
  changed them, and a summary flag starts `analyze_transcript` once that stem
  is saved. `discard_recording()` (claimed session, ≤ 35 s) stops capture and
  the live worker, cancels Interview jobs, forgets the Interview trace and
  deletes the files with that stem modified since the auto start was issued
  (an older file of the same stem is kept). Python audio is RAM-only until
  normal save; Rust audio is continuously spooled, and discard removes only
  that stopped session's guarded spool without retrying unwanted writes.
  Any cleanup error keeps the stopped owner for Retry and refuses success.
  The Interview trace (and sidecar after an answer) is written during the
  session. Events: `meet_state`.
  `meet_notify` (default on) rides in `meet-start`; for a claimed auto start
  the frontend may call `notify_meet_recording(title, message)`, which shows
  a Windows notification through `TrayController.notify` (pystray
  `Icon.notify`, a tray balloon shown as a toast on Windows 10/11).
- Privacy: no network; window titles, tab names, addresses, link codes and
  meeting names never reach `logs/app.log` (tests use sentinels).

## Logging (`logger.py`)

- Rotating handler to `logs/app.log` (5 MB × 3). Use
  `logging.getLogger(__name__)`. `app.main()` writes the session's first line
  right after `setup()`: `Me/Them Recorder <APP_VERSION> starting (installed
  build|from source, <platform>)`, so a raw log names the build that wrote it
  (the viewer's exported header already carries the version).
- A start without a console (the shortcut, the installed build) has no
  `sys.stdout`/`sys.stderr`. `setup()` fills them with a UTF-8 `nul` before
  pywebview is imported (which would open one in the system code page) and
  adds no console handler: a log call must never throw into the code that is
  handling an error.
- `SessionLogBuffer` — in-memory mirror of the current session (bounded
  deque, 5000 entries; monotonic `seq` cursor and a `trimmed` counter),
  attached by `setup()` at the same INFO+ level as the file handler.
  It feeds the in-app session log viewer (`get_session_log` /
  `copy_session_log` / `save_session_log` in `gui/webapi/logs.py`); the
  rotating file remains the full cross-session history.

## Interview Ghost framework (INT-008..013)

The selectable `interview` mode normalizes to `call` at capture/transcription
boundaries; settings and the UI keep the distinct interview identity. Supported
streaming engines live in `config.STREAMING_ENGINE_KEYS`.

`gui/webapi/ghost.py` exposes `get_interview_ghost_state`,
`set_interview_ghost_mode(enabled)`, `set_interview_ghost_setting(name,value)`,
`set_ghost_opacity(value)`, `set_ghost_click_through(enabled)`,
`toggle_ghost_window`, `begin_ghost_drag(keyboard=False)` (native UI-thread move
loop), `fit_ghost_height(height, scale=1.0)` and `resize_ghost_width(width,
scale=1.0)` (CSS pixels and device scale). Both validate finite dimensions and
neither persists geometry nor emits native-state events that could create a
resize loop. Height fitting preserves width and caps height at 90% of the
current monitor work area; the width handle keeps position and height and is
bounded by the compact minimum and the work area (`set_width`). The geometry,
width included, is saved to `interview_ghost_window` when Ghost mode ends. Ghost defaults to 600×220
CSS-sized pixels and a 520×180 minimum scaled to the window DPI; normal geometry
and minimum are restored on exit. The `ghost_state` event reports the effective native
capabilities and hotkey failures; `ghost_action` focuses the requested tier.
Preferences include Ghost default, saving, geometry, opacity,
seven interview shortcuts, four primary/reserve provider/model pairs and a
hidden-reasoning level per tier (`interview_quick_reasoning`, default `off`;
`interview_full_reasoning`, default `medium`; `off`/`low`/`medium`/`high`,
garbage resets to the tier default on load, `validate()` flags it).
All changes are additive; provider configuration snapshots apply to future asks.

`get_initial_state` returns every tier key (`_ghost_settings_snapshot`,
reasoning included): the frontend store is replaced by that payload, so a
missing key would show its default after a restart (BUG-061).
The reasoning level is saved with the tier route (`set_interview_tier(…,
reasoning)`; `None` or blank keeps the stored level) and frozen into the
tier's primary config at admission, so Retry keeps it; the same level applies
to the reserve attempt. `generate_interview_answer(reasoning=…)` maps it per
provider: `off` uses the shared disable switch (`REASONING_DISABLE_FIELDS`;
gpt-oss cannot switch off and gets `low`); `low`/`medium`/`high` send
OpenRouter `reasoning: {"effort": level}`, every Cerebras model (gpt-oss-120b,
qwen-3.8-27b) and gpt-oss elsewhere `reasoning_effort: level`, Custom
`thinking: {"type": "enabled"}` (on/off only); qwen on Groq reasons by default
and compound/other models get no field. Every transport strips a rejected
field and retries. Trace `request` events record the level; usage keeps
`reasoning_tokens` when the provider reports
`completion_tokens_details.reasoning_tokens`.

Explicit tier requests add `tier` and `request_id` to streamed deltas and
`tiers.quick/full` to session snapshots. Single-answer callers remain compatible.
Each tier uses its own cancellation epoch, frozen provider configuration and
retry snapshot. One press freezes input and the profile, including `full_mode`.
A continuing Full (`auto_continue`, `manual_continue`) has no timer: it is admitted
in `phase="waiting_quick"` without a worker, and Quick's completion supplies its
exact answer and starts it. Failure never turns it into a separate answer; Retry
on Full repeats Quick with Full queued behind it. `auto_continue` queues Full with
every Quick press. `manual_continue` starts it on a Full press: at once from a
finished Quick, queued while Quick runs. A Full press with no usable Quick (none
yet, failed or cancelled) starts a new pair on the current question. Full keeps
the question of the Quick on screen, and a new Quick attempt invalidates its old
continuation. Cancelling a queued Full leaves Quick's shared selection alone and
prevents its start. `standalone` starts a fresh Full on the current conversation
each time. The setting is saved with preparation for the next Start.
Reserve attempts stop at the first response content; no provider output is mixed.

Exactly one Full request starts per Quick. A cancelled, superseded or
Stop-retired waiting Full never starts, and Retry Full replays its basis. Full
never revises Quick: a wrong Quick is visible in its "Understood as" line and is
asked again (`revises_quick` stays false and is kept only for older sidecars).

With a Quick basis the model's story is the continuation; the app joins it
to Quick (`lead`). The Full slot keeps `draft.answer` = story, empty
`draft.details` and `lead` = Quick's answer (owned with the draft). The
history entry stores the joined spoken answer in `answer`, Quick and the
story separated by a blank line so a bulleted Quick keeps its list (export,
MCP and copy see the whole answer) and the story in `continuation` (empty when none
fitted). A standalone Full has no `lead` and no `continuation`.
A switch to the reserve provider logs the primary failure's type and a short message with keys and URL queries masked.

Everything about how an answer sounds and looks comes from the selected answer
format (`analysis/interview_prompts.py`), and the preparation screen shows those
exact texts. The Full choice picks the pair: continuation uses `quick_core` and
`full_continue`, a separate answer uses `quick` and `full`. Every format follows
one request path: fixed fact rules, the format's `shared` rules, English level,
tier text, preparation, language, the closing paragraph (the last paragraph of
`shared` after a blank line) and the final fact check. A technical line naming the
JSON field is added only when the format's own text does not name it, so editing
a word changes only that word. The default format is `spoken-points`. The unedited
`current` format is byte-identical to alpha.380 (hash and fixture tests). The older built-in formats carry the speech
rules of their own versions. The single-answer panel (no tier) is outside Quick
and Full and keeps the `current` format's common rules.

The `current` format's tier texts match that pairing. A
Quick paired with a continuation (`full_follows`, retained by Retry Quick)
gives the complete core answer the candidate speaks, with a direct answer and the
reason, comparison or mechanism the question needs. About 50–90 words can
help an involved question; a couple of complete sentences can answer a
simple clarification. Quick alone follows the same principle. All Quick
speech belongs in `answer`, with empty `details`; normalization also
joins misplaced details into that main reply. Lists, bridges and examples
are optional. Full (`full_continue`) adds only useful new explanation,
illustration or a supported case, without another opening summary, a forced
"For example," or a personal story quota. It can remain empty after a
complete Quick. Without a basis, Full gives the complete answer at the
depth needed (about 120–200 words for an involved question is guidance,
not a minimum), with genuinely optional facts in `details`. A shared
precedence
rule (`_TIER_PRECEDENCE`, stated before the preparation) lets the format's tier text
outrank length/structure wishes in the general prompt and the candidate's
answer preferences, while their tone, facts, ownership, consistency and
sensitive-topic rules always apply. The preparation text itself is never
rewritten.
  Edited tier instructions and the other built-in formats replace default
  presentation rules, including word quotas, compulsory punctuation and
  structure. Their wording/format preferences take priority over common
  style and English-level wording suggestions. JSON fields, explicit answer
  language, factual qualifications and the Quick/Full continuation contract
  remain application rules. Exact current texts retain the original messages;
  historical presets restore tier bodies, not an old model or whole system prompt.

Every slot names its attempt (`attempt_id`, e.g. `q12`, kept after completion)
and the owner of its visible text (`draft_owner {request_id, attempt_id}`,
`draft_complete`, `draft_version`, BUG-036). A new attempt never takes over an
older text until its own first nonempty content; empty resets never wipe it;
an error or cancel leaves partial text with `draft_complete=false`.
`resolved_question` streams first and belongs to the current attempt.
`interview_delta` carries `attempt_id`, `draft_version`, `draft_owner`,
`draft_complete`, `resolved_question` and `lead`; history entries add
`attempt_id`, `resolved_question(_source)`, `full_basis` and `continuation`
(v1 sidecars stay additive; older ones may carry `revises_quick`).

`gui/webapi/interview_trace.py` keeps the Interview trace (INT-014,
`<stem>.interview.trace.jsonl`, version 1): one daemon writer (bound to the
real `Thread` class) appends JSON lines at most once per second, immediately
for actions and completions, through `output.append_interview_trace`; capture
and provider threads only enqueue. The trace directory is fixed per stem when
the session begins (`_interview_trace_dir`), so the writer thread never
re-reads `config.OUTPUT_DIR` for a later append. Events: `trace_begin`,
`action` (source, `action_id`, `ui_ts`/`handler_ts`, result
`new_request`/`focused`/`rejected`/
`retried`/`cancelled`), `admission` (focus, clarification, visible gray text,
`segments_count`, `snapshot_end`, `tail_start`), `prompt` (system prompt once
per hash), `request` (tier, attempt, provider/model, `system_sha`, exact user
message, Full basis), `first_delta`, `draft` (versions, suffix-only when the
text extends the previous one), `full_decision`, `finish`, `error`,
`cancelled` (`user`/`new_request`/`stop`/`exit`/`worker`) and UI events
(`ui_view`, `ui_open_full`, `ui_copy` with the card owner, `ui_draft_applied`).
Timestamps are monotonic seconds plus UTC. Saving off keeps it in RAM; a
failed append keeps the lines, warns once (`warn.interviewTraceSaveFailed`)
and `save_interview_session` retries it; `delete_meeting` calls
`_interview_trace_forget` first so a deleted trace never reappears. The
bridge `context` argument of ask/retry/cancel and
`note_interview_ui_event` feed only this trace; the frozen input is always the
backend admission snapshot. `tools/interview_replay.py` rebuilds the focus of
saved requests (dry run; `--send` only on the owner's command).

`tools/interview_trace_replay.py` loads a private, hashed case manifest
containing original messages, frozen conversation/profile/history/knowledge,
provider choices and the recorded trace stage. It shares production's
`_build_interview_messages_from_snapshot` and
`_generate_prepared_interview_answer`; the ordinary public generator still
formats/selects its input before delegating. Baseline retains recorded
pre-schema instructions and replaces only Full's actual Quick basis;
candidate rebuilds through the current builder. Both use current validation,
so saved original outcomes remain the old-behavior baseline. Session mode
keeps new successful suggestions as session history with original speech and
frozen file selection (the builder no longer sends that history to the
model); it is generator-level replay, not WebApi/selector acceptance.
Default dry run verifies hashes and prints metadata without credentials,
network or result writes. Explicit `--send` is owner-authorized only;
the cap counts physical HTTP attempts, including transport/adaptive retries,
and stops before the next send. Private results retain raw responses,
normalized output, elapsed time, errors and unrun requests separately.
Sent-message hashes come from captured post-budget request events; builder
hashes are labelled separately. New result files retain the private request
messages for every adaptive attempt. Recorded context bounds are honored;
when the old trace did not record the model context, results explicitly say
`not_recorded` rather than claiming exact budget reproduction. Session dry-run
hashes describe frozen reference inputs, not unknown future suggestion history.
The current case format represents initial builder snapshots and rejects
separately frozen budget-drop/adaptive-attempt inputs it cannot reconstruct;
retries during a new replay still use the shared production path.

Saving disabled at recording admission follows the RAM-only Stop branch:
no source audio is written, no offline replay is scheduled, the committed text
remains usable in RAM, and transcript/interview persistence is suppressed.
This is explicit opt-out behavior, not a persistence-error recovery path.

Interview-mode recordings and recordings stopped in Ghost use
`RecordingSavesMixin` (`gui/webapi/recording_saves.py`). Stop invalidates the
live generation, permanently retires that recording's `LiveRuntimeClient`, and
freezes capture without waiting for the live final drain or scheduling the
normal Nemotron offline replay. Already committed text, the grey words of a
sentence the Stop cut in two and Interview history
use the existing short foreground archive; an existing live failure remains a
draft. Whole source tracks are encoded by an independent background job owning
the frozen `RecordingSession`, stem, format and optional text-recovery snapshot.
A Stop that leaves at least 2 s of sound unrecognized (`progress()` against the
end of the capture) marks the saved text `incomplete` and puts an item with
cause `tail` into the deferred queue (`_deferred_finish_text`). Once the audio is
saved and nothing else needs the engine, the pass decodes each open channel from
its last real pause, replaces the saved lines after it (`with_tail`; lines the
second look has nothing for stay), gives the Interview sidecar the same lines and
clears the mark. A new Start goes first and the item resumes later; Cancel, a
failure or a restart leaves the mark. A session that is not saved, and one whose
live engine failed (a draft), queues nothing.
The next Start owns a different client and capture; old unload/finalize calls
cannot respawn the retired client. Streaming-thread launch context and recording
clocks retain their original session, so a queued old worker cannot follow a new
capture. Ordinary Call/Room Stop routing is unchanged.

Initial state and `recording_saves` events expose only
`[{stem,title,state:"saving"|"error",error}]`. `retry_recording_save(stem)`
deduplicates retries of a retained job without stopping current capture. Failed
jobs retain their RAM buffers and partial atomic files; normal exit and meeting
deletion refuse pending jobs, and source cleanup protects their stems. A save
completion refreshes history/storage and only updates the current audio source
when both its stem and workspace generation still match. No-save sessions create
no jobs or materials. Background work never adopts newer meeting fields.

Native hotkey re-registration runs on the message-window owner thread via a
posted command; callbacks dispatch off that thread so UI operations cannot
stall registration. Ghost shortcuts are registered only while Ghost is active.
`HotkeyManager.registration_errors` retains native registration error codes.
`retry_interview_ghost_hotkeys()` posts a retry command to that same thread,
attempting only missing shortcuts while preserving successful registrations;
it never rewrites settings. The reply/event carries updated `hotkey_errors`
as binding strings or locale-agnostic error messages (1409 = already registered,
other nonzero errors include the Windows code); a failed retry stays failed.
Native window restoration returns the taskbar styles, title, geometry and tray.
`restore_reachable` resets and primes `0x11` only while
`IsWindowVisible` is false, before Show, avoiding the reproduced black capture
surface after WinForms Hide/Show. Readback is deferred until Show because Windows
reports affinity zero while hidden. Visible activation never clears protection;
after a hidden-prime failure, the visible install is still retried. A failed
visible install publishes `capture_excluded=false` and a visible capture error
while preserving mouse reachability and the original restoration snapshot.
Native exit reports effective affinity/input flags and
`restoration_pending` on any failed restore. Exit returns `ghost.restoreFailed`
instead of claiming success; original styles, geometry, compositor state and
minimum size are retained for retry. Recovery shortcuts remain registered while
restoration is pending; app activation or the window/click-through shortcut retries
the ordinary window restoration before unregistering the Ghost keys.
Completion/preview sounds stay suppressed until pending restoration clears;
stored sound preferences are unchanged. A destroyed HWND clears its stale
compositor/minimum-size references and effective visibility flags.
Desired background opacity is persisted; support is reported separately and
never emulated by reducing text opacity. The app selects Qt/PySide6 on Windows
when installed; `PYWEBVIEW_GUI` overrides selection. Its translucent surface is
created before Show. The Qt adapter owns UI-thread flags, visibility and pending
geometry so Show cannot restore the previous ordinary size; changed HWNDs update
placement consumers. WinForms/WebView2 does not claim background alpha: accepted
DWM calls still blended the real page onto white. The document canvas must stay
transparent from first paint; normal opaque paint belongs to `.app`, not `body`.
Changing an initially opaque canvas to transparent reproduced opaque Ghost with
correct computed CSS. Source-host backdrop checks verify alpha at 100/60/20,
click-through/hide-show, movement, content growth and ordinary restoration.
The new Qt frozen bundle, physical audio, real providers and conferencing
acceptance remain pending. See [owner-feedback verification](docs/testing/2026-10-19-ghost-owner-ux.md).

### Ghost shortcut sheet

`interview_hotkey_help` is an additive setting, default `alt+9`; an explicit
empty string disables it. The setting joins `GHOST_HOTKEYS` and native
`HotkeyManager.HOTKEY_IDS` as `ghost_help`/ID9. Registration stays on its message
thread and is scoped to active Ghost. The help callback restores a hidden or
click-through window before emitting `ghost_action {action:"help"}`; it never
starts capture or calls a provider. The frontend poll path must dispatch the
whole event through `applyGhostAction`, rather than filtering to quick/full.
