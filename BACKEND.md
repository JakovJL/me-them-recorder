# BACKEND.md — processing layer

Scope: `audio/`, `transcribe/`, `diarize/`, `analysis/`, `output.py`,
`settings.py`, `templates.py`, `credentials.py`, `storage.py`, `updater.py`,
`model_manager.py`, `runtime_manager.py`, `local_runtime_client.py`,
`local_runtime_worker.py`, `live_model_manager.py`, `live_runtime_manager.py`,
`live_runtime_client.py`, `logger.py`.

## Runtime storage (`config.py`, `storage.py`)
- Source runs retain the project-local `recordings/`, `output/`, `logs/`,
  `models/`, `settings.json`, `templates.json`, and `.env` paths used by
  development and tests.
- Frozen releases separate immutable resources from writable state. The
  small PyInstaller `_internal` tree provides frontend/icon/audio/cloud
  resources, while all
  writable locations resolve under `%LOCALAPPDATA%/MeThemRecorder` (or the
  explicit `ME_THEM_DATA_DIR` diagnostic override), so upgrades and uninstall
  do not replace user data, the optional Local Runtime, or downloaded models.
- The small frozen bundle embeds the starter `templates.json`. When no writable
  template store exists, the starter file is loaded as the shared store; an
  existing writable file, including an intentionally empty one, is authoritative.
  `templates.local.json` is loaded separately and overlaid by case-insensitive
  name. CRUD updates the owning backing store, so a private local shadow cannot
  delete or leak its shared counterpart.
- `migrate_legacy_state` performs a best-effort, non-overwriting import of
  settings, credentials, and `meeting_*` output files from an explicitly
  selected legacy root or compatible adjacent frozen/source layout. Large
  recordings and model caches never block application startup with a copy.

## Settings (`settings.py`)
- `Settings` is the stable schema for `settings.json`: recording mode,
    transcription engine (`local` | `groq` | `nemotron` | `native`; the
    allowlist in `settings.py` and `config.ENGINES`, old files keep their
    stored engine and `get_initial_state()["engine_values"]` follows)
    and Whisper/Groq models, `native_model` (the selected offline
    Parakeet/GigaAM catalog id, default `DEFAULT_NATIVE_MODEL`),
    `local_engine` (`local` | `nemotron` | `native`;
    `config.LOCAL_ENGINE_KEYS`) — the remembered local engine the sidebar Type
    toggle restores across a Cloud session — `analysis_provider`, selected
    OpenRouter model/privacy policy, Groq analysis model, Cerebras model and
    reasoning effort, Custom API base URL/model, language,
    microphone/loopback identity and Auto mode,
    source-audio format/deletion behavior, automatic transcript saving, theme,
    theme,
    the interface language
    (`ui_language`), the first-run `local_runtime_prompt_seen` choice, the
    first-run-guide keys `first_run_guide_done` (bool, default `false`) and
    `launch_count` (int, default 0; non-bool/non-int stored values migrate to
    the defaults), the
    Local Runtime `local_device` preference (`auto`, `cuda`, or `cpu`), the global
    transcription `glossary` (names and terms to recognise exactly), the global
    `me_name` display name for the local "me" speaker (empty shows "me"),
    while the user's asked Q&A questions live in their own sidecar
    `recent_questions.json` next to settings.json (NOT a settings key:
    every boot saves settings from the process's in-memory snapshot, which
    would wipe a ring stored there). The bridge re-reads, merges, and
    atomically rewrites the sidecar on each ask — newest first, unique by
    casefolded text, capped at 10 — and `get_initial_state` carries it so
    the Questions tab can offer the questions back,
    configurable global recording hotkeys (`global_hotkey_start` and
    `global_hotkey_stop`, empty disables), live transcript method/model and
    post-Stop action, and the optional output override.
- `live_transcription` remains the backward-compatible master switch.
  `live_transcription_method` is `"chunked"` or `"streaming"`,
  `live_streaming_model` is one pinned catalog ID, and
  `post_stop_transcription` is `"auto"`, `"ask"`, `"auto_improve"`, or
  `"keep_quick"`. `"auto"` is the fresh-install default and resolves per live
  method and engine (`config.resolve_post_stop_action(action, live_method,
  engine="local")`): streaming keeps the native quick transcript
  (`"keep_quick"`, no second pass), chunked keeps the historical `"ask"`, the
  `nemotron` engine instead resolves to the internal `"nemotron_final"` action
  (the offline replay — measurably better than the live draft), and the
  `native` offline engine to `"native_final"` (its offline pass is the only
  full transcript it has; it never streams). On the
  nemotron engine the sidebar's unified Model dropdown picks a quant through
  the atomic `set_engine('nemotron', model)` call, which stores it in
  `live_streaming_model` (the quant is the engine's model); no engine has a
  separate live-model picker, Nemotron shows an always-on note instead of the
  Off/By-chunks segment, and Periodic chunks is unavailable there. Existing
  files without
  the action migrate to `auto_improve` to
  preserve the pre-streaming full pass; the sentinel itself is never written
  back by the UI. Existing installations without a method remain `chunked`.
- Load-time normalization enforces the model-responsibility coupling: an
  `engine="nemotron"` file is forced to `live_transcription=True` +
  `live_transcription_method="streaming"` and records
  `local_engine="nemotron"`; an `engine="native"` file is forced to
  `live_transcription=False` + `live_transcription_method="chunked"` and
  records `local_engine="native"`; a `local` file records
  `local_engine="local"`, and any `local`/`groq` file that stored
  `"streaming"` loads as `"chunked"`.
  An absent or invalid `local_engine` migrates to `"local"`; a `groq` file
  otherwise keeps its remembered local engine. The bridge mirrors the same rules:
  `_activate_engine_selection` (shared by `set_engine`, `defer_local_setup`,
  and both local-setup completion paths) updates `local_engine` only for a
  local engine and applies the live coupling (native is forced to
  `live_transcription=False` + `"chunked"`); `set_live_transcription` is
  a no-op while the engine is
  `nemotron` or `native`; and `set_live_transcription_method("streaming")` on
  `local`/`groq`/`native` returns the locale-agnostic
  `error.streamingNotSupported` payload. `set_engine(engine, model=None)` is
  the one atomic model-selection call: it persists the optional target model
  before the readiness plan, applies the coupling, and returns and emits
  `local_engine`, `live_transcription`, and `live_transcription_method`
  alongside `engine`/`model`.
- Every `WebApi` launch increments `launch_count` at the end of `__init__` and
  persists it immediately through the same atomic save as every preference
  change. `get_initial_state()["first_run_offer"]` is computed by
  `WebApi._first_run_offer()`: `None` once `first_run_guide_done` is set or any
  saved meeting exists, `"fresh"` while `launch_count <= 1`, `"stuck"` from the
  third launch (still with an empty meeting history), and `None` on the second
  launch. A history scan that fails with `OSError` degrades to the launch-count
  checks instead of failing the initial state.
- `auto_save_transcript` defaults to `true` for new settings. Existing settings
  files keep their explicit value when merged over the new defaults.
- `auto_save_analysis` (default `true`) writes a completed summary to the
  meeting's `.summary.md`/`.analysis.json` sidecars the moment it completes on
  the live-publish path — under the output lock, and only when the transcript
  pair is already on disk (the same rule as the stale autosave). A failed or
  skipped write keeps the `ready` state for a manual Save; the stale/shutdown
  persist stays unconditional (it is loss prevention, not convenience), and a
  cancelled job still persists nothing. `set_auto_save_analysis` mirrors the
  transcript toggle's persist-and-emit contract.
- `analysis_reasoning` (default `true`) lets the analysis model use its
  hidden-reasoning pass for the meeting summary. When off, summary requests
  carry the provider's reasoning-off switch — `reasoning: {"enabled": false}`
  on OpenRouter, `thinking: {"type": "disabled"}` on GLM endpoints,
  `reasoning_effort: "none"` on qwen models (Groq and Cerebras) / `"low"` on
  the gpt-oss family (compound exposes no switch and stays untouched), all
  with a strip-and-retry fallback for endpoints that reject the field. When
  on, Cerebras additionally sends the persisted `cerebras_reasoning_effort`
  (`low`/`medium`/`high`). The
  Summary tab toggle persists via `set_analysis_reasoning` (same
  persist-and-emit contract); Q&A always keeps reasoning.
- `glossary_auto_apply` (default `false`) runs the deterministic glossary post
  pass (`apply_entries` over the combined entries the pass itself used) right
  after a Quick/final/Improved transcript commits — BEFORE the auto-save disk
  write, so the workspace, the saved `.txt`/`.json`, and the history always
  carry the applied text. The event `glossary_auto_applied` (`{applied, stats,
  stem}`) fires only when at least one replacement was made and feeds the
  transcript card; a no-op emits nothing. Recovery drafts and loaded saved
  meetings are never rewritten. An explicit Improve "no glossary" choice
  skips the pass (empty entry list). One-level Undo reuses
  `undo_template_apply`; `saved_after_apply` records whether the applied text
  reached disk so Undo marks the workspace dirty exactly when a manual save
  is needed. `set_glossary_auto_apply` persists and emits the setting.
- `generate_glossary_draft(description, target=None)` drafts glossary entries
  from a short
  role/topic description over the configured analysis provider (see
  `analysis/glossary_draft.py`): only the cleaned description plus the UI
  language name and the user's data-collection policy leave the machine; the
  strict `{entries: [{term, variants}]}` schema response is normalized and
  returned without persisting anything. `target` (the draft pane's slider)
  is the requested entry count, clamped to 10..250 with 100 as the fallback
  for junk, and travels in the prompt ("Return approximately N high-value
  entries") in place of the former 5-15 advice. Requests set no `max_tokens`
  (a fixed
  cap starves reasoning models that spend the output budget on hidden
  reasoning before writing any JSON) and the `{entries: [...]}` envelope
  travels in the prompt in both structured and plain mode (some providers,
  e.g. z.ai, silently ignore `response_format: json_schema`). Parse failures
  run through the shared adaptive retry (`core._request_validated`): a
  truncated output retries with a compact instruction, a rejected
  `response_format` downgrades to plain JSON, every adaptation is logged, and
  exhaustion raises the localized truncation/invalid-response errors.
  `generate_glossary_draft` also accepts `existing` (an entry list the draft
  already contains): the prompt then lists those terms and asks for NEW
  entries only, so the caller can append-and-de-duplicate ("generate more").
  Two sibling bridge methods serve the manual external-AI flow, both purely
  local with no provider readiness required:
  `get_glossary_draft_prompt(description, target)` returns the paste-ready
  prompt text, and `import_glossary_draft(text)` parses a pasted answer
  (tolerating code fences and surrounding prose) into normalized entries;
  a failed parse returns the localized message plus a `detail` field — the
  raw JSON-error text the UI offers to copy back into the external AI
  together with its answer. Draft requests switch off hidden reasoning per
  provider — OpenRouter receives `reasoning: {"enabled": false}`, Custom/GLM
  endpoints `thinking: {"type": "disabled"}` (stripped and retried when a
  400 rejects the field), Groq and Cerebras `reasoning_effort` (`"none"` on
  qwen, `"low"` on the gpt-oss family, nothing on compound) — so
  hybrid-reasoning models answer in
  seconds instead of stalling in their reasoning pass.
  `get_glossary_draft_state()` reports
  provider readiness (OpenRouter ⇔ key saved; Custom ⇔ model + base URL, key
  optional; Groq ⇔ the shared transcription key saved; Cerebras ⇔ its own
  key saved) with no caching.
- `recording_audio_format` is `"opus"` (recommended/default), `"flac"`, or
   `"wav"`. `set_recording_audio_format(value)` persists the choice for new
   recordings; old source files are neither converted nor hidden. The legacy
   `delete_wav_after` key and `has_wav` bridge event retain their names for
   settings/API compatibility but apply to every supported source format.
- `ui_language` is `"en"` whenever `settings.json` has no explicit language
   preference, including files migrated from a release that predates the key.
   A fresh install (no `settings.json` yet) seeds `ui_language` from the
   Windows display language (`settings.detect_os_ui_language`, via
   `GetUserDefaultUILanguage`) when its language code is one of the supported
   UI languages; existing files keep English until the user picks a language,
   and any saved choice always wins over detection.
   Any value from `config.UI_LANGUAGES` is retained. The
   WebApi exposes it in `get_initial_state()["ui_language"]` and persists changes
   through the `set_ui_language(value)` method (allowed values come from the
   shared `config.UI_LANGUAGES` tuple),
   which writes `settings.json` immediately like the other preference setters.
- **i18n contract:** the backend is locale-agnostic. The `_msg(key, **params)`
   helper (in `gui/web_api.py`) builds `{"key": key, "params": params}` payloads,
   and every user-facing `status` / `warn` / `error` / `capture_warning` event and
   method-error return emits such a key payload instead of a translated string.
   Credential verification results and recognized OpenRouter privacy-policy
   failures use this contract too; provider/model identifiers stay locale-neutral.
   `get_initial_state()` returns `mode` / `engine` / `ui_language` as keys and
   `mode_values` / `engine_values` as key lists, plus `local_engine` and the
   Cloud model list `groq_model_values`; device lists are
   `[{name, automatic}]`. It also carries every user-facing persisted
   preference — both auto-save flags included — because the frontend replaces
   its settings store with that payload at startup and only merges later
   `settings` events; a preference missing here would silently reset its
   control on the next launch (`tests/test_web_api_misc.py` guards the list).
   Translation is owned entirely by the frontend
   (`frontend/src/lib/i18n/`); Svelte components unwrap payloads through the
   reactive `$msg` / `$t` translator stores using the active `ui_language`
   locale. Payloads are kept raw in persistent frontend state until rendering.
- `local_device` is validated and migrated to `auto` when absent or invalid.
  Auto detects an NVIDIA adapter from the Windows PCI registry first and uses
  the display-device API only as a fallback; explicit `cuda` and `cpu` choices
  override detection. Accepted preferences are saved immediately.
- Every accepted `WebApi` preference change immediately performs the existing
  atomic temp-file replacement under a serialization lock. Settings therefore
  survive restarts even when the app does not reach its normal close callback;
  a true application exit from the tray remains a final save checkpoint; merely
  hiding the window does not stop active work. Old and partial files continue
  to merge over validated defaults. `settings.save` cleans up its temporary file
  and re-raises file-system errors to the `WebApi` persistence boundary, which
  logs them and surfaces UI warnings without raising through the `pywebview`
  bridge.
- Frozen settings and the private `.env` credential file live under the user
  data root rather than the installation directory. Source behavior stays
  project-local for compatibility.
- The per-meeting `them_name`, `meeting_title`, and `meeting_glossary` values
  are ephemeral meeting context, not configuration: `set_them_name` (max 60
  characters) and `set_meeting_title` (max 120, new with the in-recording meta
  feature) are accepted even while recording, so the name/title can be typed
  mid-call and applied by the final transcription pass. Pending values survive
  recording or imported-file start, feed that transcription, and clear through
  a `meeting_context` event (payload `{meeting_glossary, them_name,
  meeting_title, loaded, mode}`) after successful final transcription or when
  another saved meeting is loaded. The pending title is persisted with the
  transcript when it is actually saved: `_auto_save_transcript` writes it via
  `save_meeting_title` (returning success so the worker clears the pending
  value only then), and `save_outputs` falls back to it when the frontend
  passes an empty title.
- While a **saved meeting is open** in the workspace (`_loaded_stem`, set by
  `load_meeting` and cleared by any new capture, import, or deletion of the
  current meeting) the same two setters persist into that meeting instead of
  pending context: `set_meeting_title` writes the meeting's `.meta.json` (the
  same store `rename_meeting` uses) and `set_them_name` renames every Call-mode
  "them" role segment (no `speaker_id`) and rewrites the `.txt`/`.json` pair
  under the meeting's own stem, returning the updated segment payload so the
  workspace labels refresh live; both emit `meeting_history` and treat an
  unchanged value as an idempotent no-op (the sidebar echoes the values it just
  received from `meeting_context`). `load_meeting` prefills the `meeting_context`
  payload with the saved title (`load_meeting_title`) and the frozen Call "them"
  name (`_call_them_name`), with `loaded: True` and the resolved `mode` so the
  frontend shows the right fields and routes edits back to the open meeting.
 - `hotkey.py` owns the Windows `RegisterHotKey` message-window loop. `Alt+R` and
   `Alt+S` start/stop recording by default; invalid or occupied combinations are
   skipped with a warning. `WebApi` persists both values immediately and
   re-registers them while the app is running. Hotkey actions received before
   the frontend load event are queued and replayed after the UI is ready.
- `automatic_update_checks` defaults to `true`; `last_update_check_at` records
  the last successful catalogue request so installed builds check at most once
  per 24 hours. Disabling automatic checks never disables the manual action.

## Optional Local Runtime (`runtime_manager.py`, `local_runtime_*`)
- Development runs keep local inference in-process. Frozen main-app processes
  use `LocalRuntimeEngine`, a WhisperX-compatible proxy to the separately frozen
  console worker `MeThemLocalRuntime.exe`; `ME_THEM_RUNTIME_WORKER=1` prevents
  proxy recursion inside that worker.
- `get_local_setup_plan(engine, mode, whisper_model=None)` reports only
  missing requirements:
  runtime for Local, Room, or Online room, the active Whisper model for Local
  and for nemotron Room, and pyannote for Room/Online room. The optional
  `whisper_model` prices a specific Whisper size without persisting it (the
  first-run guide's disclosure promises whisper-small while the settings
  default is large-v3-turbo). The `nemotron`
  branch PREPENDS the
  engine's own components — the native Live Runtime (~81 MB) when its snapshot
  is not ready, plus the selected GGUF quant when not downloaded — and falls
  through to the shared external branches, which on that engine are scoped to
  Room ONLY (Room's Whisper-pipeline fallback final needs the Torch runtime +
  pyannote + the active Whisper model, so a complete plan can actually run
  that final; the Call/Online final is the replay itself and needs none of
  the three), so
  `set_engine`, `set_mode`, `start_recording`, and imports on this engine
  return the same structured `needs_local_setup` response.
  `set_engine(value, model=None)` additionally accepts an optional model for
  the *target* engine (validated against its list, invalid values ignored);
  it is selected and persisted BEFORE the plan is built, so the returned
  LocalSetupDialog and its installer download the requested model — the
  guide's `set_engine('local', 'small')` makes the fresh-install path
  fetch whisper-small, not the large-v3-turbo default — while
  `needs_local_setup` still never switches the engine itself.
  `_check_required_models_ready` applies the same Room-only Torch-runtime
  scoping on `nemotron`. `download_local_setup` runs the
  nemotron plan through a sequential `_run_nemotron_setup` worker that drives
  the existing live-download machinery (`download_live_runtime` then the
  model), with no credential gates, and applies `set_engine`'s
  chunked→streaming coercion at its persistence point (selecting the engine
  returned `needs_local_setup` before `set_engine` could coerce). It includes
  combined download/on-disk estimates and credential
  gates. The runtime component is labeled and sized for the resolved CUDA or
  CPU variant. `set_engine`, `set_mode`, and `start_recording` return
  `needs_local_setup` without mutating the selected setting when that plan is
  incomplete. `_initial_local_setup_plan` (initial state) suppresses
  `prompt_on_start` while a first-run-guide offer is live, so the guide owns
  launch 1; a guide dismissed with X resurfaces the consent on the next
  launch instead of stacking a second modal beneath it.
  The `native` offline engine uses the same shape: its branch PREPENDS the
  native Live Runtime when the snapshot is not ready OR the installed
  manifest lacks the `offline` capability
  (`live_runtime_manager.supports_offline`), plus the selected `native_model`
  GGUF when not downloaded, then falls through to the shared external
  branches scoped so Call needs neither Torch, pyannote, nor Whisper (the
  sidecar decodes it alone) while Room AND Online carry the Torch runtime and
  the pyannote requirement (both still diarize through the Local Runtime,
  unlike nemotron Online). `supported` stays true for native even where the
  Torch runtime is not external (dev runs). `_check_required_models_ready`
  applies the same native gates, refusing `error.liveStreamingNotReady` when
  the runtime lacks `offline` or the GGUF is not downloaded (it checks the
  pass's effective model, so a downloaded Improve override is not refused
  because the remembered `native_model` is not downloaded); an import with
  `with_diarization=False` also relaxes the Torch-runtime demand, because a
  plain Room/Online import folds the one track through the sidecar without
  pyannote.
  `download_local_setup` routes `nemotron` and `native` alike through
  `_run_nemotron_setup`, which classifies the selected `native_model` id as a
  live component next to `live-runtime` and `live_streaming_model`.
- `runtime_snapshot()` also reports the detected adapter so Settings can state
  *what* runs, not just that something does: `gpu_name` and `gpu_vram_bytes`
  come from `gpu_info()` (one `nvidia-smi --query-gpu=name,memory.total` call,
  cached for the session), falling back to the display-adapter class registry
  (`DriverDesc` + the 64-bit `HardwareInformation.qwMemorySize`, the reliable
  >4 GB source) and degrading to an empty name plus `None` when neither is
  available. The probe swallows every OS/subprocess error — a missing driver
  tool must never break the app. `nvidia_gpu`, `device`, `device_preference`,
  `installed`, `capabilities`, and `active_device` keep their meanings.
- CPU Local Runtime uses the CPU Torch wheels and CTranslate2/WhisperX int8.
  Room and Online room modes are rejected on a CPU runtime for both Local and Groq transcription;
  changing the device to CPU while either is selected switches the saved mode to
  Call and emits a warning. The worker ping advertises protocol capabilities
  only; `device:*` remains manifest metadata used by runtime selection.
- `download_local_setup` owns one cancellable background job. It resolves the
  immutable runtime release and prefers its hash-verified schema-v2 index. The
  index can describe up to 128 ordered archive parts plus HTTPS mirrors; each
  part resumes and verifies independently, aggregate progress spans all parts,
  and extraction reads them as one stream without creating another multi-GB
  archive. The original single-asset `cu121-v1` release remains a supported
  fallback, while `cu121-v3` and `cpu-v3` require their matching indexes. The
  superseded V2 variants are not selected because they cannot handle live
  rolling-context prompts.
  Installation rejects unsafe tar members, checks staging
  space, validates every manifest file size, and atomically swaps only the
  target version directory. Once all parts are downloaded, every terminal
  verification/extraction/validation outcome removes both archive parts and
  their `.part` companions; interruptions while reading an active response
  retain resumable state, while terminal HTTP, space, size, checksum, redirect,
  and filesystem failures remove stale partials. Multipart release manifests use `assets` as the
  authoritative index-and-parts list. Missing Whisper/pyannote components then use the
  existing managed model downloader. The target engine/mode is persisted only
  after all required components succeed.
- `defer_local_setup` is the explicit first-run cloud choice: it persists Call
  + Groq and reports whether the Groq key must be configured. It never presents
  a silent fallback as Local. `prepare_close` cancels setup and terminates the
  persistent worker.
- The worker protocol is request-id JSON lines over stdin/stdout with a protocol
  `ping`, progress messages, structured Segment/SpeakerTurn results, and
  `shutdown`. A single worker caches WhisperX engines; local live-transcription
  arrays are passed through temporary `.npy` files, and Groq + Room delegates
  only pyannote diarization. A dedicated reader thread enforces a five-minute
  no-response timeout and rejects mismatched response IDs by terminating the
  worker, so a wedged or desynchronized process cannot block future requests
  indefinitely. Worker stderr is drained into the main rotating log for frozen
  crash diagnostics. Runtime/download directories are created only when setup
  is actually used. Installed version manifests and worker `ping` responses
  advertise protocol capabilities. The client selects the newest configured
  compatible installation and sends optional fields such as `initial_prompt`
  only when advertised, retaining the wire shape accepted by preserved
  `cu121-v1` workers after an app reinstall. Inactive configured versions can
  be removed through a manifest-scoped cleanup helper that never touches model
  or user-data directories. A failed
  settings write after setup rolls back the in-memory engine/mode selection and
  reports an error instead of claiming completion.

## Application updates (`updater.py`)
- Installed/frozen builds query up to 100 published releases from the public
  `JakovJL/me-them-recorder-releases` repository without embedding a token.
  Alpha builds accept newer alpha or stable versions; stable builds ignore
  prereleases. Source and Vite-development runs report `unsupported` and make
  no automatic update request.
- The exact `MeThemRecorder-<version>-Setup.exe` asset must have HTTPS URLs, a
  positive size, and a SHA-256 digest. `SHA256SUMS.txt` is the compatibility
  fallback when the GitHub asset digest is absent.
- Downloads use a `.part` file under the user data `updates/` directory,
  resume with HTTP Range, report progress, retain partial data only after an
  interruption while reading the active response, and atomically publish the
  `.exe` only after size and hash verification. Terminal HTTP, space, size,
  checksum, redirect, and filesystem failures delete the partial file. User cancellation deletes the partial file; later startups
  remove installers that are no newer than the running version.
- `WebApi` owns one update job at a time. Installation re-verifies the file and
  is rejected while recording, saving, transcription, analysis, or Q&A is
  active. The verified Setup is launched by a **detached waiter**
  (`updater.build_update_launcher`): the app captures its own PID, spawns a
  hidden, detached PowerShell process
  (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB`),
  then performs the full `_finish_exit` shutdown. The waiter holds on
  `Wait-Process -Id <pid>` (bounded by `LAUNCHER_WAIT_SECONDS`) so the OS has
  released the exclusive lock on `MeThemRecorder.exe` before Inno Setup
  replaces it. Once the app PID is gone the waiter runs the Setup with
  `/SILENT /NORESTART /UPDATEFROMAPP=1`; the Setup `[Run]` section relaunches
  the new app under `IsAppUpdate`, so the waiter must not start a second copy.
- The **authoritative** fix for the `DeleteFile failed; code 5` (access-denied)
  race lives in the Setup itself (`packaging/installer.iss`, `PrepareToInstall`):
  because Me/Them Recorder hides in the tray on `WM_CLOSE`, Inno Setup's
  `CloseApplications=yes` can never actually end the process. `PrepareToInstall`
  runs `taskkill` (soft `WM_CLOSE`, then `/F` force) against
  `MeThemRecorder.exe` before any `[Files]` entry is touched, so the binary is
  unlocked regardless of who launched the Setup — manual double-click, the old
  built-in updater on v100..v123, or the new detached waiter. The waiter above
  is belt-and-suspenders for the in-app-update path. User data and model caches
  remain outside the install directory.

## Local model management (`model_manager.py`)
- `MODEL_CATALOG` is a frozen tuple of `ModelInfo` dataclasses (four Whisper
  sizes — small/medium/large-v3-turbo/large-v3, with large-v3-turbo as the
  default — and pyannote 3.1). Each entry carries the HF repo id, approximate
  size, speed/accuracy meter values, a localized description key, and a
  `languages` tuple (`None` means every language, serialized as a list by
  `_model_state`) that the sidebar badges only when exactly one language is
  declared. The
  turbo checkpoint is hosted by `mobiuslabsgmbh` (Systran never published a
  CTranslate2 turbo conversion), so the cache path is derived from each
  entry's repo id rather than a hard-coded vendor prefix.
- `scan_models(cache)` walks the HF cache layout to determine which models are
  present on disk: each Whisper model lives under
  `models--<repo with "/" replaced by "--">/snapshots/*/` (e.g.
  `models--Systran--faster-whisper-medium` or
  `models--mobiuslabsgmbh--faster-whisper-large-v3-turbo`), pyannote models under
  `hub/models--pyannote--*`. Returns `{models: [...], total_bytes, cache_path}`
  with per-model `downloaded` and `disk_bytes` fields. Managed downloads count
  as ready only after an atomic `.me-them-complete.json` manifest exists and
  every recorded file size still matches; the stricter Whisper probe also
  requires config, model, tokenizer, and vocabulary files. Pre-manifest alpha
  Whisper caches remain readable for migration compatibility.
- `download_model(model_id, token, cache, progress, cancel)` fetches a model
  with direct authenticated HTTPS requests to Hugging Face's revision, tree,
  and resolve endpoints. Files stream through `.part` paths, their actual sizes
  are checked against the repository tree, and the completion manifest is
  atomically published last. Whisper downloads use
  `WHISPER_ALLOW_PATTERNS` (config.json, preprocessor_config.json, model.bin,
  tokenizer.json, vocabulary.*) matching the faster-whisper 1.1.0 file set.
  The callback receives cumulative `(done_bytes, total_bytes)` values;
  cancellation is checked between streamed chunks.
- `ModelError(reason, detail)` is the single exception type. The `reason`
  taxonomy: `not_found`, `active`, `no_token`, `gated`, `network`, `disk_full`,
  `cancelled`, `failed`. The bridge maps each reason to a locale-agnostic
  message key via `_MODEL_ERROR_KEYS`.
- `delete_model(model_id, active_whisper, cache)` removes a model directory and
  evicts cached engines (`engine_pool.clear_engine_cache()` for Whisper,
  `pyannote_diar._CACHE = None` for pyannote). Individual deletion still
  refuses the active Whisper size; confirmed `clear_all_models` removes every
  downloaded model, including the active one.
- `transcribe/engine_pool.py` keeps a warmed engine per `(engine_key, model)` so
  live chunks and post-stop passes reuse one hot instance. Its readers are used
  by the live path and the engine switch: `has_cached(engine_key)` answers
  whether a model of that engine is resident (logged with the live start
  conditions — a resident WhisperX competes for the memory the live runtime
  needs), and `release_local_engines()` drops the `local` entries and hands
  their device memory back: under the external runtime it asks the persistent
  Local Runtime worker that actually owns the model to stop (keyed on worker
  residency, so a model deletion or one-off pass cannot leave it resident with
  an empty pool; deferred to a daemon thread when a request is in flight, so
  an engine switch on the bridge thread never waits out a model load), then
  runs `gc.collect()` and `torch.cuda.empty_cache()` when torch is present —
  best-effort, since the frozen CPU build ships without it, and the reclaim
  happens only after the dropped references are gone.
  `WebApi.set_engine` calls it when the user leaves the local engine, and the
  prewarm thread calls it on completion if the engine changed while it ran, so a
  load that outlived the switch cannot put the memory back. Both paths publish
  `warn.localEngineReleased` when something was actually dropped, because the
  next local transcription pays a cold load and that must not look like the app
  slowing down on its own. Returning to `local`
  later pays a cold WhisperX load — the same trade-off
  `_local_engine_idle_at_startup` already makes when it declines to prewarm
  alongside the Vulkan sidecar.
- Blocking rules enforced by the bridge: delete and clear are refused while
  recording/saving/transcribing/analyzing/answering or while a download is in
  progress or a model is prewarming; only one model operation starts at a time.
  The local-engine contract (replaces `_ensure_local_model`, which has been
  removed):

- In source runs, `start_recording` **refuses** with
  `error.localModelNotDownloaded` when the
  active local Whisper model is not on disk, or when Room/Online room lacks the
  managed pyannote bundle (for either transcription engine). The user is told
  via a localized message. For a missing active Whisper model, the frontend
  shows a name/size-aware confirmation and starts the explicit download after
  consent without opening Settings; cancel preserves the previous selection.
  A missing Room/pyannote bundle opens the Models settings tab (Local models
  group) because it may first need Hugging Face credentials. Installed builds route the same missing-model case
  through the combined Local Runtime setup dialog. No silent auto-download path
  remains.
- `set_model` / `activate_model` spawn a daemon `_prewarm_local_engine`
  thread that warms the WhisperX engine for `(local, size)` into VRAM ahead
  of the first transcription call; finishing a download also prewarms it when
  it is already the active local size, and startup prewarms an already
  downloaded active size — unless the configuration provably never uses the
  local engine this session (`_local_engine_idle_at_startup`: Call/Online +
  streaming live + a ready runtime/model + a post-Stop action resolving to
  `keep_quick`): that flow runs entirely on the native sidecar, and loading
  gigabytes of WhisperX into VRAM at startup would only compete with the
  Vulkan sidecar for memory. The skip applies only to the startup warm —
  explicit model selection/downloads warm unconditionally — and its readiness
  probe uses the cheap manifest snapshot (`get_live_streaming_setup(validate=
  False)`), never the SHA-256 model hash. A later explicit Improve loads the engine on
  demand; `set_mode`, `set_live_transcription`,
  `set_live_transcription_method`, and `set_post_stop_transcription`
  re-evaluate the predicate and warm again when a change makes the engine
  needed. Both Call and Room final passes consume this pooled
   engine even when live transcription is disabled. The RightSidebar narrates this as
   `models_state.download.state == "prewarming"` (i18n key
   `rightbar.modelPrewarming`). Switching the engine away from Local via
   `set_engine` clears a `prewarming` download state immediately and re-emits
   `models_state`, so the UI never keeps a "Loading …" stage or a recording /
   model lock for a model the selected engine does not need. The daemon thread
   itself is not cancelled — a CUDA load has no checkpoint — so it still finishes
   loading into the pooled cache and a later return to Local is instant. The
   frontend mirrors this with the pure `modelDownloadRelevant` predicate, gating
   the record button, the right stage panel, and the model selector by the
  current engine/mode (Whisper / prewarm → Local only; pyannote → Room/Online room only).
- `WhisperXEngine._ensure_model` uses a `Lock` + double-checked locking so
  concurrent first callers invoke `whisperx.load_model` exactly once.
  `engine_pool.engine_operation` separately serializes each complete live
  window against the shared post-stop full-source pass, because both WhisperX and
  Groq engine instances must not be invoked concurrently. The pipeline's
  operation scope calls `WhisperXEngine.release_auxiliary_models()` before and
  after every complete pass: the pooled CTranslate2 ASR model stays hot, while
  stale Wav2Vec2 alignment references are dropped, pyannote cycles are
  collected, and Torch's unused CUDA blocks are returned. Cleanup also runs in
  `finally` after cancellation, diarization failure, or CUDA OOM. Published
  Local Runtime v3 has no auxiliary-release protocol and caches pyannote inside
  its process, so Room/Online diarization terminates that worker afterward and
  marks the proxy cold; the next operation starts a clean worker and reports
  model loading normally. This keeps sequential Online/Room Improve passes
  within the 4 GB GPU budget without rebuilding the immutable runtime.
- `_stop_live_worker` joins the worker with a ~2 s grace instead of 60 s,
  so a wedged live request does not pin the JS bridge. A late live result is
  retained in the draft buffer but cannot emit `partial` over the final UI;
  the final worker waits for the shared engine-operation lease. Live workers
  are additionally generation-fenced: a timed-out worker still unwinding
  after a newer Start can neither drain the new session, append to or
  overwrite its live draft, flag it failed/warn, nor clear the new worker's
  `_live_thread`/`_live_stop_event`/`_live_running` handles; when no newer
  worker is active (e.g. a save-error stop), its late finalization still
  enriches the retained draft.

## Native Live Runtime (`live_*`, `transcribe/streaming.py`)

- `live_model_manager.py` owns the verified GGUF catalog: the Nemotron 3.5 ASR
  Streaming Q4_K_M, Q5_K_M, and Q8_0 live entries, plus seven final-only
  offline entries — Parakeet TDT 0.6B v3 Q4_K_M/Q5_K_M/Q8_0 (25 European
  languages), Parakeet v2 Q5_K_M/Q8_0 and Parakeet 110M Q8_0 (English), and
  GigaAM v3 e2e-RNNT Q8_0 (Russian). Every entry carries exact URL, byte size,
  SHA-256, language/capability, protocol, and license metadata; offline entries
  also declare `family` (`parakeet`/`gigaam`), `streaming=False`, `languages`,
  and `chunk_seconds` (20 for GigaAM, 0 for the Parakeets, which the engine
  caps at 120-second spans).
  `DEFAULT_NATIVE_MODEL` is `parakeet-tdt-0.6b-v3-Q5_K_M`, and
  `native_model_ids()` and `is_downloaded()` serve the
  native pickers and readiness checks. Downloads are
  explicit HTTPS, resumable through `.part`, verified before rename, and marked
  complete only after an atomic sidecar marker. Arbitrary GGUF discovery is not
  exposed.
- `live_runtime_manager.py` downloads a protocol/version-pinned ZIP index,
  rejects non-HTTPS URLs/redirects, traversal, excess file count and
  expanded size, verifies every manifest member, and atomically swaps only the
  version directory. The runtime and GGUF models are separate components.
- `live_runtime_client.py` owns the persistent JSON-lines child process. Protocol
  v1 supports `hello`, model load/unload, two stream begin/feed/finalize calls,
  the offline decode methods (`offline_begin` / `offline_feed` / `offline_run`;
  the client's `supports_offline` reads the `offline` hello capability), and
  shutdown. `begin(stream_id, language, context_right=None)` adds the optional
  `context_right` field: it is omitted unless a positive trained value is
  requested AND the installed runtime's manifest advertises the
  `offline-context` capability (`live_runtime_manager.supports_offline_context`),
  so a preserved runtime without the capability keeps its exact wire shape and
  decodes at R=0. `live_runtime_manager.supports_offline` gates the native
  offline engine on the installed manifest's `offline` capability.
  `offline_feed` accepts base64 PCM16 and appends to a buffer the sidecar caps
  at four hours of audio (a structured `offline buffer limit exceeded` error),
  and `offline_run`'s per-request client timeout scales with the buffered
  duration (`max(30 s, 2 × duration + 30 s)`, numpy little-endian int16 on the
  wire) instead of the shared 30-second response timeout, so an hour-long CPU
  decode cannot be killed mid-request. `config.LIVE_RUNTIME_VERSION` is
  `transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3`; the protocol stays 1
  (additive optional fields). Stdout is reserved for bounded protocol responses; stderr is
  drained to the main log. A timeout, mismatched response ID, or process exit
  closes the worker rather than reusing a desynchronized client.
- `WebApi.start_recording` uses a non-blocking admission lock around readiness,
  device resolution, capture creation, and live-worker startup. A concurrent
  Start is rejected before it can create a second coordinator against the
  client's fixed `me` / `them` stream IDs.
- `transcribe/streaming.py` owns one loaded model and independent `me`/`them`
  decoder states. It resamples captured floats to signed mono 16 kHz PCM16,
  maps the selected language to the BCP-47 locale declared by GGUF metadata
  (`en-US`, `ru-RU`, `ja-JP`, `zh-CN`, and so on; `auto` sends no hint),
  sends ~320 ms frames, converts native committed/tentative output to timestamped
  `Segment`s, and rate-limits `live_delta` UI events to at most four per second
  per stream (a coordinator-wide budget let the always-first `me` feeds
  consume the window and starve `them`'s non-forced updates) without dropping
  committed deltas; updates that carry no new committed segments and an
  unchanged tail are not sent at all, so quiet stretches do not re-render
  the drawer several times a second. Buffered text becomes durable segments at sentence
  punctuation, at a ≥700 ms pause with at least two buffered words, or — for
  the single-word replies typical of the local caller ("yes", "ok") — at a
  deeper ≥1400 ms pause, so short `me` turns no longer strand in the gray
  tail until the channel's next utterance or Stop. Every flushed line starts
  at the onset of the voiced run that produced it (`buffer_origin_ms`), not
  at the previous segment's end, so a line spoken long after the channel's
  last one sorts at the drawer's live bottom instead of minutes up the list.
  This pause/onset bookkeeping keys off per-channel RMS and assumes the
  microphone is acoustically isolated from the speakers: loudspeaker echo
  above the voice floor keeps the `me` channel's silence counter reset, so
  short local replies can again strand until the next utterance (an
  adaptive threshold needs real-hardware tuning; headphones remain the
  documented setup).
  The unstable tail is replacement state,
  never appended transcript history. When the native recognizer has committed
  an unpunctuated prefix but reports no separate tentative text, the coordinator
  keeps that still-buffered prefix in the gray temporary tail alongside the
  newest tentative suffix. It therefore cannot disappear between updates before
  becoming durable at a pause, sentence boundary, or finalization.
  The owning worker drains again immediately after a non-empty audio snapshot,
  yielding only 10 ms between available batches (100 ms when capture has no new
  chunks); this avoids adding a fixed polling delay to every Q8 inference call
  and prevents a small per-window deficit from accumulating into multi-second
  live lag.
  `lag_seconds()` reports how much *speech* has been fed that the drawer has no
  text for yet: the difference between the voiced audio fed so far and the value
  that counter had when the recognizer last produced text, plus whatever still
  sits in `pending`, taking the worse of `me`/`them`. Both counters move only on
  voiced batches, so the result is a duration of speech rather than a distance
  along the stream — measuring from the raw fed position (or even between voiced
  positions) counted the silence of a quiet channel, and the silence sitting
  before the newest words, as backlog. The worker publishes it as `live_lag` at
  most once a second, resets it to 0 on start and exit, and logs one line per
  recording (`live: streaming lag peak=… final=…`) so a session's measured lag
  can be checked against what the user saw; the chunked worker has no equivalent
  and never sends it.
  `backend_info` keeps what `load_model` reported for the loaded model — the
  runtime resolves `backend="auto"` itself, so `model_backend` (`vulkan` /
  `cpu`) is the only place that knows whether the live model got the GPU. The
  worker logs it with the power state and whether a local engine is still
  resident (below), because on this hardware Vulkan runs far faster than real
  time while the CPU path is slower than it — the difference between a drawer
  that keeps up and one that falls permanently behind.
- `transcribe/offline.py` is the nemotron engine's offline replay:
  `decode_recording(paths, model_id, language, context_right=13, progress,
  cancel)` validates the live model, decodes every saved track to mono 16 kHz
  PCM16 (`audio.io.load_audio_mono`), starts a fresh `StreamingCoordinator`
  with `context_right=13` (dropped to 0 when the installed runtime lacks the
  `offline-context` capability), feeds 1-second chunks faster than real time
  with a cooperative cancel check, and returns `finalize()`'s segments. Every
  failure collapses into one `OfflineDecodeError` contract (model missing,
  runtime failure, undecodable audio); cancellation raises
  `OfflineDecodeError`-adjacent `OfflineDecodeCancelled` so the stop flow can
  keep the quick transcript and the retained source audio. `gui.web_api`
  wraps it as the post-Stop `nemotron_final` worker (progress as
  fed-seconds/total, Cancel through the ordinary transcription-cancel path
  restoring Quick) and reuses it for imports.
- The native sidecar uses an eager generic stable-prefix policy and pins the
  Nemotron/Parakeet right-context `R` to `0` (no lookahead) for live streams;
  `begin` also accepts an optional `context_right` restricted to the trained
  values {0, 3, 6, 13} (absent keeps `R=0`, so live callers are unaffected) so
  a later offline full-file decode can trade latency for accuracy. It also
  keeps the last three native `full_text` hypotheses and exposes their common complete-
  word prefix as `committed`; the remaining raw hypothesis is the replaceable
  `tentative` tail. This supplements the model's native segment boundary, which
  otherwise leaves a long continuous utterance in one tail. Finalize still
  flushes the recognizer's authoritative result; the zero-lookahead/common-
  prefix tradeoff is limited to this release-gated native path. At Stop the
  coordinator feeds its residual sub-batch without forcing a flush, so a
  closing word split between that residual and the finalize result
  ("hello wor" + "ld.") rejoins into one segment instead of leaving a
  zero-duration second line.
- The native source under `live-runtime/` pins transcribe.cpp commit
  `63a44d9239d610b3908e8a66b384924cd4a77217` (upstream 0.2.3), builds CPU+Vulkan
  by default,
  delay-loads `vulkan-1.dll` so a machine with no vendor GPU driver still
  starts and falls back to the CPU backend, repairs the pinned upstream
  target's standalone-only include path when it is
  embedded through CMake `FetchContent`,
  confines model paths to the app live-model root, bounds control/base64
  input before allocating, and implements the buffered offline decode
  (`offline_begin`/`offline_feed`/`offline_run` over a four-hour PCM cap) that
  makes `hello` and the manifest advertise the `offline` capability.
  `BuildLiveRuntime.cmd` packages the executable,
  manifest, archive, and release index; the livefix3 package is published
  under the immutable `live-runtime-v1` tag (zip + SHA-256 index, validated
  with `install_archive` and the end-to-end download path before upload).

## Audio (`audio/`)
- `devices.py`: enumerates input + loopback devices (`list_input_devices`,
  `list_loopback_devices`). Raises `DeviceError` on failure.
- `mic_test.py`: `MicTest` — the first-run guide's non-recording microphone
  probe. `start(device, on_level)` opens one 16 kHz mono float32 input stream
  and pushes a 0..1 level per callback block (RMS × 4, clamped); `stop()`
  closes it. Nothing is buffered or written to disk — this is not a recording
  session. The `gui.web_api` bridge wraps it as `test_microphone_start(device=None)`
  / `test_microphone_stop()`: start refuses while the configuration is locked
  and is idempotent while a probe is already open; an open failure (sounddevice
  raises `OSError` on missing/blocked devices) returns the locale-agnostic
  `error.micTestFailed` payload; each level is published as a `mic_test_level`
  event rounded to 3 decimals. `start_recording` closes an open probe before
  capture opens, so a global-hotkey start cannot contend with the probe for
  the input device.
- `capture.py`: `RecordingSession` — `start` / `pause` / `resume` / `stop`,
  holds mic + loopback streams, `elapsed()`, `streams()`. Capture is mono,
  48 kHz (`CAPTURE_SAMPLE_RATE`), resampled to 16 kHz (`MODEL_SAMPLE_RATE`)
  before inference. Each callback stores linear RMS metadata and the stream
  keeps a session peak for live health checks and final diagnostics. Per-block
  `Chunk` objects are slotted and do not duplicate device/sample-rate metadata
  already stored by `CapturedStream`; callback writes and live health reads use
  the same stream lock.
- `io.py`: `save_session(session, stem, audio_format)` writes
  `recordings/<stem>_me|them.(opus|flac|wav)` (Call/Online room) or one `me` track (Room).
  Ogg Opus is compact/lossy, FLAC is lossless/compressed, and WAV is PCM-16.
  Writes close through a `.part` file and publish with an atomic replace. Opus
  capture rates outside 8/12/16/24/48 kHz (notably 44.1 kHz) are resampled to
  the next supported rate while preserving the session timeline. All three
  formats decode in-process through libsndfile and are converted to 16 kHz mono
  only for inference. If a later track fails, `SessionSaveError` reports the
  completed paths and leaves those atomically published files in place.
  `collect_chunk_samples(stream, start_index)` drains new capture chunks
  into one int16 mono buffer for the live-transcription worker, under the
  same `stream.lock` as the writer.
- `media_server.py`: `MediaServer` — the token-guarded loopback HTTP server
  behind the right-sidebar audio player. WebView2 refuses `file://` media on
  the pywebview HTTP origin, so `get_meeting_audio` returns
  `http://127.0.0.1:<random port>/<per-process token>/<filename>` URLs from
  the lazily started singleton (`url_for`). It binds 127.0.0.1 only, serves
  only files under `recordings/` with a `SOURCE_AUDIO_SUFFIXES` extension,
  allows GET/HEAD, and answers single `Range` requests with 206/416 so
  timeline seeks are instant; anything else is a 404.
- `preprocess.py`: inference preprocessing utilities. `preprocess()` converts
  audio to mono, uses anti-aliased `soxr` HQ resampling, and applies shared
  robust normalization (99.9th percentile, -3 dBFS target, 30 dB gain cap).
  If soxr is unavailable, including in immutable `cu121-v1` Local Runtime, it
  logs once and falls back to `resample_linear`, which always interpolates and
  never uses stride decimation for an integer downsample. The legacy `peak_normalize`
  helper remains available, while source-audio `_resample_frames` stays linear
  so its int16 round-trip remains deterministic.
- Loopback uses **PyAudioWPatch** (WASAPI) — required for system-audio capture
  on Windows. `settings.json` key `loopback_auto` defaults to `true`; the
  current Windows default loopback is resolved again before each Call or Online room recording.
  Selecting a concrete endpoint sets it to `false` and preserves the existing
  `loopback_device` identity.
- The GUI health monitor marks a channel `missing` after 3 seconds without any
  callback block and `silent` after 15 seconds below -50 dBFS. These states are
  warnings only: recording, source persistence, and transcription continue. At
  Stop, a non-empty channel whose compact captured timeline is more than 60 s
  shorter than the pause-adjusted meeting duration gets a separate localized
  interruption warning with the approximate missing minutes. Because callback
  timestamps remain compact if a device later recovers, the warning does not
  claim where the gap occurred. Final logs include device, block count, peak
  RMS, duration, and state.
- `gui.web_api` reports the total size/count of direct WAV/FLAC/Opus files
  files against a 5 GiB warning threshold. `clear_recordings(max_age_days?)` is
  blocked
  while recording/saving/transcribing/analyzing/answering or while the current
  transcript is a recovery draft, and deletes source audio only; transcript TXT/JSON
  files are never part of this cleanup. An optional
  `max_age_days` narrows the sweep to files older than the window by
  modification time (invalid ages are rejected outright, files that fail
  `stat` under a scoped sweep are skipped), and the result reports the
  `skipped` count alongside `deleted`. The
  recording stop gate publishes `saving`, freezes the session timer, and closes
  capture before waiting for the final live drain or starting disk I/O. Captured
  chunks remain readable after device close. Repeated Stop calls are treated as
  the same operation, preventing continued capture, duplicate source pairs, and
  duplicate automatic transcription. A persistence failure publishes
  `save_error`, retains the stopped `RecordingSession` plus live/finalization
  metadata, and returns `retryable: true`; the next Stop retries the same atomic
  writes before any Quick/final transcription can start. Normal close paths
  honor `prepare_close() -> False` and keep the process/window alive if that
  retained RAM recording still cannot be saved.
- The validated `theme` value is `dark` or `light`; old files and invalid
  values safely fall back to `dark`. The visual style `theme_style` is
  `studio` (default) or `indigo`; invalid values fall back to `studio`.
- `analysis_focus` is the persisted default for summary customization: a dict
  with `sections` (list of section ids to include) and `emphasis`
  (`"concise"` | `"standard"` | `"detailed"`). Old files and missing keys fill
  from the default
  (`{"sections": ["decisions", "tasks", "questions", "chapters"], "emphasis": "standard"}`);
  a non-dict value is reported by `validate()`. Per-meeting free-text
  instructions are ephemeral and are never stored here.

## Glossary templates (`templates.py`, `templates.json`)

- The versioned store contains named ordered lists of canonical terms with up to
  eight alternate spellings each. Loading normalizes legacy strings and mixed
  object entries; saving is atomic. Shared and local stores are retained
  independently, then merged into the effective list with local names winning.
- `WebApi` exposes list/save/rename/delete plus three application modes. A
  pre-transcription apply copies structured entries into `_meeting_glossary`.
  Post-apply first returns a preview, then rewrites a deep copy of the current
  workspace segments under the transcription lock and keeps one Undo snapshot.
  Re-transcription seeds the glossary and delegates to `_start_transcription`
  when source audio is still available.
- A committed rewrite or re-transcription increments `_content_gen`, clears
  analysis and Q&A state, and marks the transcript content dirty. Manual or
  automatic transcript save then deletes stale `.analysis.json`, `.summary.md`,
  and `.export.md` sidecars for that stem. Apply/Undo/re-transcribe are refused
  while recording, transcription, saving, batch work, analysis, or Q&A is active.

## Transcription (`transcribe/`)
- `_start_transcription` emits `transcription_state=running` for retries and
  re-transcription alike. The final `done` payload includes `duration`, the
  maximum end timestamp of the newly produced segments, so the frontend can
  replace a loaded meeting's previous duration after a successful pass. For an
  Auto-language Call/Online Improve, `_draft_language_hint` pins the final pass
  to Russian only when the Quick draft metadata says `ru` or its script is
  Cyrillic-dominant with Russian-specific evidence and no conflicting Cyrillic
  markers. Other Cyrillic and Latin/mixed drafts remain on engine auto-detection.
- `pipeline.py`: `transcribe_call` / `transcribe_room` / `transcribe_online` orchestrate mode →
  engine. `transcribe_call` tags by channel; `transcribe_room` + pyannote
  (source Local: corrected one-pass `WhisperXEngine.align_and_diarize`;
  installed Local Runtime v3 and Groq: transcribe, run the existing standalone
  diarization method, then `merge.merge` by timestamp). `_create_engine` is the factory;
   `transcribe_online` transcribes the mic as `me` and runs the Room diarization
   path on loopback so remote voices receive `speaker_N` identities; a failure
   falls back to the compatible `them` role with a warning. `transcribe_call` also accepts an already warmed engine for live-to-final
  handoff without loading another local model into VRAM. In frozen main-app
  processes `_create_engine("local")` returns `LocalRuntimeEngine`; Local/Room,
  Local/Online room, Groq/Room, and Groq/Online room delegate the separate
  speaker pass to `runtime_diarize`, so the
  published v3 runtime needs no rebuild for the integration repair or
  `max_speakers` hint. The worker itself uses the normal in-process
  `WhisperXEngine` and `pyannote_diar` paths. Before Call/Online ASR, both raw
  channels receive the same conservative one-second energy preflight: tracks
  that never exceed -50 dBFS for at least 1% of windows or five windows are
  skipped to prevent silence hallucinations, while unreadable files, sub-second
  files, quiet usable speech, and a final partial window still reach the engine.
  `transcribe_room(with_diarization=False)` skips pyannote and returns segments
  with `speaker=None` — the path the "Transcribe a chosen audio file" importer
  uses for a Groq/Call setup with no local models. `_start_transcription` and
  `_check_required_models_ready` thread this flag: the Room-only pyannote and
  GPU checks are relaxed when it is `False`, while the Local-engine Whisper
  model and the external runtime are still validated.
  **Batch transcription** (`pick_audio_files` + `transcribe_imported_batch`)
  reuses the same Room pipeline for many files at once via a dedicated
  `_transcribe_imported_audio` helper that mirrors the single-file worker's
  room branch (credential activation, cloud probe, readiness checks, glossary
  params, pooled engine, pyannote fallback). The driver (`_run_batch_jobs`)
  copies every source into `recordings/<stem>_me.<ext>` up front, transcribes
  each file, and auto-saves it directly to `output/` under a deduplicated,
  filename-derived stem — the current workspace (`_last_*`, generations) is
  never touched, so results land in meeting history without a workspace swap.
  Per-file failures are isolated; `cancel_batch` and `prepare_close` stop after
  the current file. Batch is exclusive with recording/transcription
  (`_batch_running` joins `_configuration_locked`, `_begin_transcription`, and
  `start_recording` guards) and publishes `batch` / `batch_progress` events.
  Room recording and import freeze an optional pre-transcription limit from 2
  through 10 and pass it as `max_speakers`; `None` remains pyannote Auto. A
  `DiarizationFailure` carries the already-produced transcript back to the
  bridge, which completes in `ready` with one unsplit identity plus a persistent
  `transcription_warning` instead of silently claiming diarization succeeded.
  On the `nemotron` engine, single-file imports and every batch file route to
  the offline replay as plain text (`with_diarization=True` is refused with
  `error.nemotronNoDiarization` before any mode dispatch); readiness is the
  live runtime + selected quant (the same `needs_local_setup` plan), and a
  completed import records `quality="final"`, `method="offline"` provenance.
- `native_engine.py`: `NativeOfflineEngine(model_id)` — the final-only
  Parakeet/GigaAM engine over the Live Runtime's `offline_*` protocol. It
  validates the catalog file (`live_model_manager.validate_model`), decodes the
  input with `audio.io.load_audio_mono`, and resolves the language hint with
  `language_hint_for`: a single-language model always gets its own code (`en`
  for v2/110M, `ru` for GigaAM), the multilingual v3 takes the app language
  when it supports it and sends no hint for `auto`, and an explicitly selected
  unsupported language also sends no hint and surfaces the localized
  `warn.nativeLanguageFallback` instead of failing (so a hint the model does
  not declare never reaches the runtime). Models whose catalog
  `chunk_seconds` is positive (GigaAM) are split at silence by
  `split_silence_spans` — 1-second RMS windows at a -50 dBFS floor, runs of at
  least 0.5 s kept whole, and only an overlong unbroken run hard-split at the
  cap — and each span's segment `t0_ms`/`t1_ms` rows are offset onto the shared
  timeline; every other model (chunk_seconds 0 — the Parakeets) is split by
  the same helper at a 120-second cap so no offline span runs the whole
  track in one pass: the runtime's Vulkan decode buffers scale with the span
  length, and a multi-minute single span asks for gigabytes of device memory
  that 4 GiB GPUs cannot allocate (the worker exits with "Device memory
  allocation failed" and the pass reports `NativeOfflineError`). It feeds 16 kHz
  PCM16 in bounded 20-second requests, emits `stage="transcribing"` and
  span-count progress (not fed seconds — raw sample counts would read as
  thousands of phases after the frontend's per-1000 phase encoding), and
  returns `Segment`s carrying the runtime-reported
  language (falling back to the resolved hint); the bridge turns
  `language_hint_for`'s `fell_back` flag into the localized
  `warn.nativeLanguageFallback`. The optional glossary prompt is
  ignored by design; a runtime/model/timeout failure collapses into
  `NativeOfflineError`. Batch imports under `native` mirror the Stop path's
  provenance after the transcript save (`quality="final"`, `method="offline"`,
  the selected quant, and the batch language); other engines' batch output is
  unchanged.
- `whisperx_engine.py`: `WhisperXEngine` — local GPU inference, `int8_float16`
  compute type with VRAM-aware fallback. App-owned WAV/FLAC/Ogg Opus files are
  decoded in-process with `soundfile` and the shared preprocessor, so standalone builds
  do not depend on an external `ffmpeg.exe`. Whisper, Torch, and pyannote are
  pointed at the app-owned cache; pyannote receives an explicit `cache_dir`,
  and its already-imported Hugging Face aliases are forced offline while the
  managed pipeline loads. Before each inference the wrapper discards a cached
  tokenizer when the explicitly forced language changes, avoiding WhisperX
  3.3.1's numeric-task rebuild error without reloading the heavy model. Auto
  mode also starts with a fresh tokenizer for each independent file, channel,
  or live window so its language is detected independently.
- `groq_engine.py`: `GroqEngine` — **robust VAD-based chunking**: adaptive
  60-second RMS windows use a 99.5th-percentile ceiling so isolated clicks do
  not mask quiet speech. Nearby speech spans are grouped into continuous
  `GROQ_CHUNK_SECONDS` (600 s) windows; only a long span uses
  `GROQ_CHUNK_OVERLAP_SECONDS` (2). VAD frame energy is vectorized; plans keep
  zero-copy sample views and normalize one window at upload time instead of
  retaining normalized copies of the whole recording. Retries use
  `GROQ_MAX_RETRIES` (5), and seam duplicates are removed by `_dedupe_overlap`.
  Upload windows use the shared `audio.preprocess.robust_normalize`; the old
  private `_robust_normalize` implementation was removed. The optional stage
  callback is emitted before every upload window, including after a previous
  window has completed, so the UI can replace a stale completed-chunk
  percentage with an indeterminate in-flight state during the next request.
- `params.py`: `default_params(language, initial_prompt="")` — anti-hallucination
  thresholds plus the optional glossary prompt. `TranscribeParams.initial_prompt`
  defaults to empty; the engines forward it only when non-empty, so an empty
  glossary leaves language auto-detect untouched.
- `transcribe/glossary.py`: structured `TemplateEntry` normalization plus pure
  `normalize_terms` / `build_glossary_prompt` helpers that flatten canonical
  terms and variants, merge the global and per-meeting lists (global first), de-duplicate
  case-insensitively, and cap at `MAX_TERMS=250`, `MAX_TERM_CHARS=80`, and
  `MAX_PROMPT_CHARS=1024`. An entry may carry `prompt: false` ("exclude from
  prompt"): such entries are skipped by `entries_to_terms` and so spend no
  prompt budget, while the deterministic post pass (`apply_entries`) ignores
  the flag and still rewrites their spellings — prompt inclusion and
  post-pass membership are deliberately independent. Only an explicit
  `false` excludes; absent/true/unknown values stay included, and
  `serialize_entries` (templates.py) writes the key back only for excluded
  entries, so old files load unchanged. `prompt_budget(entries,
  meeting_terms=(), max_chars=MAX_PROMPT_CHARS)` is the pure budget
  simulation behind `build_glossary_prompt`: it returns a `BudgetResult`
  with the ordered IN list, the OUT remainder, the final prompt string
  (byte-identical to `build_glossary_prompt`), and a per-term
  `(term, in_prompt)` boundary list for the editor's visible cut line.
  The prompt uses sentence-style
  `Familiar terms: X, Y, Z.` rather than a bare comma-list. `combine_prompt`
  appends bounded rolling context after the glossary, while
  `build_context_snippet` builds a word-boundary snippet from the last two
  finalized live segments. `gui.web_api._glossary_prompt` feeds the glossary
  into `default_params` for both the live worker and post-stop pass; the live
  drain combines it with `context_prompt` per window, while post-stop
  transcription remains glossary-only. `set_glossary` persists the normalized
  global list to `settings.glossary`, `set_meeting_glossary` keeps the per-meeting
  list in memory only, and `get_initial_state` exposes both. All glossary
  payloads (global list, meeting list, template terms) carry the `prompt`
  flag through the same `normalize_entries`/`serialize_entries` boundary —
  no dedicated bridge methods exist for it. The local engine
  applies the prompt to WhisperX's `TranscriptionOptions` for the duration of
  each file/live/align+diarize call because WhisperX 3.3.1 does not accept
  `initial_prompt` as a `transcribe` keyword; the original options are restored
  afterward. A wrapper without compatible options omits this optional prompt
  rather than breaking capture. Groq passes it as the OpenAI-compatible
  `prompt`. An empty glossary and context send neither. `apply_entries` performs
  deterministic whole-word, case-insensitive canonical-spelling replacement on
  copied segments and returns per-term replacement statistics.
- `fallback.py`: `probe_cloud(engine_key)` — readiness check (network/token).
- `types.py`: `Segment` dataclass (engine-agnostic transcript unit). The
  `speaker` field is the stable internal role key (`me` / `them` / `unknown`);
  Room/import/Online-room diarized segments additionally carry an optional stable `speaker_id`
  (`speaker_1`, `speaker_2`, ...), while `speaker_name` is the optional custom
  display name. The role key still drives compatibility behavior; `speaker_id`
  keeps third and later diarized voices distinct in the UI and saved files.
- `live.py`: `transcribe_live_chunk` — the retained Periodic-chunks option for
  Call/Online-room. `gui.web_api` runs it when live transcription is enabled
  with `live_transcription_method="chunked"`: every `live_chunk_seconds` it
  drains new audio via `audio.io.collect_chunk_samples`, transcribes it through
  the hot engine from `engine_pool`, and emits `partial` events carrying only
  that window's new segments (the frontend appends, so bridge traffic stays
  linear in the meeting length instead of re-sending the whole draft each
  window). Each channel
  is resampled from its own capture rate and carries its own timeline offset:
  WASAPI loopback follows the system mix format (often 44.1 kHz) and its clock
  starts with a different device latency, so one shared rate would compress
  the loopback track to 44100/48000 = 91.875% of its real duration (pitch and
  every timestamp shift), and one shared offset would shift every them line by
  the inter-device delta.
  `streaming.py` is the true-streaming alternative described above. On Stop
  either live method finalizes from the stable chunk snapshot and saves the
  continuous source tracks. A successful live result becomes a complete Quick
  transcript; `ask` and `keep_quick` do not start a hidden second pass, while
  `auto_improve` starts the normal full-source pipeline and preserves Quick on
  screen. On the `nemotron` engine the resolved `nemotron_final` action
  routes by mode: Call/Online spawn the offline replay worker
  (`_replay_offline`) which rewrites segments with
  `quality="final"`, `method="offline"`, the quant `model_id`, and — Online —
  `remote_speakers_combined` provenance; Room instead runs the local WhisperX
  pipeline through the ordinary `_start_transcription` (the replay cannot
  split one mixed track) with the persisted `whisper_model` and a persistent
  `warn.nemotronRoomFallback` banner, keyed on engine+mode so explicit legacy
  `auto_improve` values follow the same rule. The `native` offline engine has
  no live draft to keep (it forces live off), so Stop always runs the ordinary
  `_start_transcription` pipeline for its resolved `native_final` action and
  commits `quality="final"`, `method="offline"`; unlike nemotron it keeps the
  configured Room/Online diarization, so a diarized Online pass is not
  `remote_speakers_combined`. Before the pipeline branch, a native pass checks
  `transcribe/native_engine.language_hint_for`: an explicit language the
  selected model does not support decodes without a hint and emits
  `warn.nativeLanguageFallback` instead of hard-failing. An explicit `auto_improve`
  keeps its full-source WhisperX/Groq meaning on every engine: with a
  nemotron settings engine the pass pins the LOCAL engine (model from
  `whisper_model`) so it cannot silently degrade into the identical replay
  without the glossary. The same engine+mode rule governs `transcribe_last`
  (Retry / "Transcribe again"): a Room meeting under a nemotron settings
  engine re-runs the Whisper pipeline with the fallback banner instead of a
  mono replay "final". The fallback banner also persists into
  `_transcription_warning` (like diarization warnings), not just the event
  stream. Failure or cancellation of the
  replay leaves the quick transcript usable and retains source audio. Committing the Quick transcript also adopts the live drawer's Q&A
  thread into the workspace (with a `question_restore` event) and into the
  saved `.qa.json`, so Keep Quick and Ask keep the answers asked during the
  call just like the improve path; the later `_start_transcription` adoption
  is a single-shot no-op. Cancelling a failed-live recovery pass restores
  that recording's live draft (text, draft flag, source handles, and the
  drawer's Q&A thread) instead of resurrecting the previous meeting, whose
  snapshot would otherwise orphan the new recording's retry handles.
  The method-aware default (`"auto"`)
  resolves to `keep_quick` for streaming — the native draft is already a
  complete transcript, so a fresh streaming setup never silently re-transcribes
  the same recording — and to `ask` for chunked. The Call participant name
  frozen into Quick is carried into the
  replacement ASR segments, including later improvement of a reopened meeting.
  Room is excluded because per-window speaker identity would drift.
  Each Periodic window receives the previous finalized segments' rolling context
  through `context_prompt`; the post-stop full-source path does not use rolling
  context.
- `gui.web_api.improve_transcript(glossary_mode, template_name,
  with_diarization, engine=None, model=None)` re-runs a full ASR engine from
  retained source audio. `engine`/`model` are one-off overrides for that pass
  only (the post-Stop "Improve with" choice) and never rewrite settings:
  `engine` accepts `local` (with a Whisper size in `model`), `groq`,
  `nemotron`, or `native` (with a downloaded quant in `model`); unknown
  values are refused
  (`error.invalidImproveEngine`, `error.unknownModel`), a Groq pass without a
  key is refused, and a Nemotron pass with `with_diarization=True` is refused
  with `error.nemotronNoDiarization` because the offline replay cannot split
  one mixed track. A Nemotron pass runs the existing offline replay and commits
  `quality="improved"`, `method="offline"` through the `result_quality`
  parameter (the post-Stop `nemotron_final` path passes none and still commits
  `quality="final"`); with no explicit engine, a nemotron *settings* engine
  replays its current quant (`live_streaming_model`). A native pass runs the
  offline pipeline on the same `result_quality` provenance
  (`quality="improved"`, `method="offline"`) and keeps diarization — the
  Improve dialog disables its glossary choice instead. The readiness gate
  validates that pass's effective model (the one-off override), so a
  downloaded target is not refused because the remembered Whisper size or
  `native_model` is not downloaded. The glossary choice is
  one of no glossary, the current meeting glossary, or a named template;
  optional diarization follows Call/Room/Online rules and is unavailable on a
  Nemotron pass. On success it marks `quality=improved`, invalidates derived
  analysis/Q&A, and only then applies the source deletion preference.
  Cancellation/failure restores the usable Quick/final result. Deterministic
  template Apply/Undo remains a separate text-only workflow.
- `gui.web_api` admits only one transcription worker at a time. Its public
  state is `idle` / `running` / `ready` / `error`; failures release the lock,
  retain the source audio for retry, and emit a persistent error state. A
  recovery draft is view/search/copy only: output saving (including
  delete-after-save), global source-audio cleanup, analysis, and Q&A are rejected
  until a final pass succeeds. A Quick transcript is complete and usable for
  those actions. Retrying or improving preserves the prior visible text, and a
  monotonic worker generation prevents a late worker from changing a newer
  meeting.
  Recording start and
  configuration changes are blocked while transcription is running. Closing
  during Stop saves the source tracks but deliberately skips the background final
  pass so they can be retried after the next launch. If the source write itself
  fails, close is refused and the frozen in-memory session remains retryable in
  the current process; it is not claimed to survive a forced process kill.
  A batch transcription is exclusive with recording and ordinary transcription
  the same way, but runs in its own background job (`transcribe_imported_batch`)
  that never mutates the current workspace; its `batch` state and per-file
  results are published through `poll()` alongside the transcription events.

## Meeting analysis (`analysis/`)
- `core.py` owns the provider-neutral prompts, 24,000-character chunking,
  strict schemas, response normalization/validation, adaptive result recovery,
  consolidation, estimates, and grounded evidence checks. `openrouter.py` and
  `custom_api.py` adapt that core to their transports. Both expose analysis and
  Q&A for a completed transcript. `analyze_transcript` / `answer_question`
  accept an optional `cancel: threading.Event` (threaded through the transport
  adapters and `_request_validated`); a set event raises `AnalysisCancelled`
  at the next cooperative checkpoint so the bridge worker can discard the
  result. The backoff sleeps inside the adaptive retry loop become
  `cancel.wait`, so a cancel is observed promptly instead of after the full
  exponential delay.
- Grounded Q&A has the stable result
  `{answer, not_found, evidence, model, requested_model, parts, provider}`. Evidence
  contains a short transcript excerpt plus its speaker and timestamp; when the
  source does not support an answer, `not_found` is true and evidence is empty.
- The stable result shape is
  `{summary, decisions, tasks, questions, chapters, model, requested_model, parts, provider}`.
  When the provider reported usage on at least one successful HTTP pass of the
  summary run (parts, merge, adaptive retries), the result additionally carries
  `usage = {prompt_tokens, completion_tokens, total_tokens, requests, cost_usd?}`;
  the token sums and `requests` cover the passes that reported usage, a
  missing `total_tokens` is derived from the prompt and completion sums, and
  `cost_usd` is present only when every counted pass reported one. The key is
  absent entirely when the provider sent no usage. Q&A results do not
  carry usage.
  The bridge additionally attaches a human-friendly `model_name` (resolved from
  the active provider's cached catalogue, never via a network call) so the UI can show
  "Cohere: North Mini Code (free)" instead of the raw `model` id. The same
  decoration is applied to `answer_question` results and back-filled onto saved
  analyses loaded by `load_meeting` when they predate the field.
  Analyses saved before `provider` existed are interpreted as OpenRouter.
  A strict JSON Schema is requested first; explicit incompatibility or an
  invalid result transitions once to schema-guided plain JSON rather than
  repeating the same request. Malformed or incomplete transport responses
  become localized analysis errors instead of leaking into the UI.
- Long transcripts are split at `Segment` boundaries, processed independently,
  then consolidated in a final request for both summaries and Q&A. Progress
  counts part requests and consolidation. The per-part cap is model-aware:
  `chunk_cap_for_context` allows `context_length // 2` characters, bounded to a
  24,000-character floor and a 128,000-character ceiling. The conservative 24k
  default applies to unknown contexts, Custom APIs, and the random free router;
  the bridge resolves a selected OpenRouter model's context from the cached
  catalogue (`_resolve_chunk_cap`, worker-thread only — a cold cache fetches
  the catalogue). The blocking HTTP timeout scales with prompt size
  (`request_timeout_for`: 120 s baseline plus 30 s per additional 24,000
  prompt characters) so the largest 128k chunks finish instead of dying
  mid-generation; the streaming branch replaces the total-timeout problem
  with a per-read silence guard instead.
- The OpenRouter transport has a streaming branch: `analysis/openrouter.py`
  `_request_json` accepts keyword-only `on_delta`/`cancel` (both absent keeps
  the historical blocking request byte-for-byte). The streaming request adds
  `stream: true` + `stream_options.include_usage`, iterates SSE lines decoded
  by `core.parse_sse_line` (non-dict JSON events skipped, `[DONE]` ends the
  stream), forwards non-empty `delta.reasoning`/`delta.content` texts through
  `on_delta(kind, text)`, checks `cancel` between lines (raising
  `AnalysisCancelled`), and assembles the same blocking-shape response dict
  (content joined, last seen `model`, final chunk `usage`, the choice's last
  non-null `finish_reason` (event-level fallback) defaulting to `"stop"`)
  so usage accumulation and the
  adaptive retries work unchanged. A mid-stream read failure — silence past
  `core.IDLE_TIMEOUT_S` (90 s = dead stream), a dropped TLS/TCP connection,
  or a cut-short body — re-enters the same bounded retry path as a
  connection failure, and every attempt opens with `on_delta("reset", "")`
  so a consumer discards partial text from earlier attempts instead of
  appending onto it. The `cancel` flag is checked between lines ahead of
  every skip branch, so the silent phase of a reasoning model (blank lines,
  keep-alive comments) honors it too. An SSE `{"error": ...}` event raises
  `AnalysisError`
  carrying the provider's message. A
  server that ignores `stream` and answers a plain JSON body is parsed as
  blocking JSON (graceful degradation). `core.analyze_transcript` accepts
  `on_event` and emits `{"phase": "send", "part": i, "parts": n}` before each
  part request and `{"phase": "merge"}` before the merge; the OpenRouter
  `analyze_transcript` adapter forwards `on_event` by wrapping the transport
  so deltas arrive as `{"type": "reasoning"|"content", "text"}` events. The
  bridge passes `on_event` to both transports and publishes the deltas as
  `analysis_phase` events: reasoning texts accumulate into a rolling
  350-character window (`_ANALYSIS_REASONING_WINDOW_CHARS` — the full window,
  never a delta, is sent each time), delta emissions are throttled to at most
  four per second (`_ANALYSIS_PHASE_EMIT_INTERVAL`), the accepted-characters
  counter is cumulative across parts and the merge pass (a send/merge
  boundary carries it into a base the next attempt adds onto, while a retry
  without one discards only the retried pass's partial characters), coarse
  `send`/`merge`
  phases pass through unthrottled, a `{"phase": "finalize"}` follows the
  assembled result, and every exit path (done, cancel, stale job, error)
  closes with `{"phase": "idle"}`. A callback exception is caught and logged,
  never raised into the transport — the UI must not be able to kill a paid
  generation.
- The Custom API transport (`analysis/custom_api.py`) has the same streaming
  branch with Custom-server specifics: reasoning deltas map from
  `delta.reasoning_content` (DeepSeek-style) and `delta.reasoning` (both,
  non-empty strings only); reads go through `_urlopen`, so loopback servers
  keep their no-proxy path; and a server that rejects the stream switches
  with an HTTP 400 whose message names stream/stream_options/an unknown
  parameter (`_stream_rejected`) gets exactly one automatic blocking retry
  without the stream keys on the next attempt, while any other 4xx fails
  normally. The legacy blocking branch (no `on_delta`/`cancel`), the
  assembled blocking-shape response dict, the idle-timeout/dropped-connection
  retry mapping, the reset signal per streaming attempt, and the
  plain-JSON-body degradation are identical to the OpenRouter transport, and
  `custom_api.analyze_transcript` forwards `on_event` the same way.
- The Groq transport (`analysis/groq.py`) is a third analysis provider
  (`config.ANALYSIS_PROVIDERS = ("openrouter", "groq", "cerebras", "custom")`) selected
  after OpenRouter in Settings. It reuses the transcription
  `GROQ_API_KEY` credential and hits Groq's OpenAI-compatible
  `chat/completions` endpoint with a curated catalog
  (`config.GROQ_ANALYSIS_MODELS`): `groq/compound` (default),
  `groq/compound-mini`, `openai/gpt-oss-120b/20b`, and `qwen/qwen3.8-27b`
  — each entry carries the model family, the context window, a
  `max_chunk_chars` ceiling, and a `strict_tpm` flag that drives the
  settings-UI warning. The catalog is deliberate: Groq's llama models are
  enterprise-only and its `/models` endpoint mixes in transcription models
  with no pricing metadata. `list_groq_analysis_models` serves the catalog
  to the UI; `set_groq_analysis_model` persists a catalog id; unknown ids
  normalize back to the default on settings load. The chunk cap is
  per-model, not per-provider — compound runs at 70K tokens/minute (free
  tier) and keeps the 24k split, while the gpt-oss/qwen family is capped at
  8K tokens/minute where 24k characters of Russian text would 429 on the
  first request, so those models cap at 12k characters
  (`_resolve_chunk_cap` reads the catalog). Compound tools
  (web_search/visit_website/code_interpreter) are Groq defaults — the app
  sends no `compound_custom` and the model decides. Groq specifics in the
  transport: every request carries an app `User-Agent` because Groq's
  Cloudflare 403s the bare python-urllib signature (error 1010) before the
  API is reached (the transcription engine never noticed — the official groq
  SDK sends its own); qwen payloads under JSON mode get
  `reasoning_format: "parsed"` (the `"raw"` default is a hard 400 there, and
  `"parsed"` routes reasoning into `delta.reasoning` for the live phase); a
  400 naming `reasoning_effort` strips the field and retries; a rejected
  `response_format` raises `StructuredOutputUnsupported` for the core's
  plain-JSON downgrade; and every HTTP pass logs the real remaining budget
  from the `X-RateLimit-Remaining-Requests/Tokens` response headers — the
  only honest limit numbers, since published tiers float. Streaming
  (`_read_stream` shared with OpenRouter in `core.py`), the idle guard, the
  reset protocol, usage normalization (Groq reports no cost — the footer
  shows token counts only), and the adaptive retries are identical to the
  other transports. Live-verified with a free-tier key: `groq/compound`
  answered a strict JSON instruction through the blocking path and streamed
  content + reasoning deltas through the SSE path.
- The Cerebras transport (`analysis/cerebras.py`) is a fourth analysis
  provider selected after Groq in Settings. It uses its own
  `CEREBRAS_API_KEY` credential and speaks the OpenAI-compatible
  `chat/completions` surface at `https://api.cerebras.ai/v1` with a curated
  two-model catalog (`config.CEREBRAS_ANALYSIS_MODELS`): `qwen-3.8-27b`
  (default; 131k context, 24k-char chunk cap, `strict_tpm: false`) and
  `gpt-oss-120b` (131k context, 12k-char chunk cap, `strict_tpm: true` — the
  account's trial window measures about 5 requests and 30K uncached tokens
  per minute). Both entries carry public per-token prices, so the preflight
  estimate shows a real cost range (`get_analysis_estimate` reads the
  catalog); the run itself reports tokens only, like Groq. The Summary
  reasoning toggle keeps its on/off meaning: on sends the persisted
  `settings.cerebras_reasoning_effort` (`low`/`medium`/`high`) as
  `reasoning_effort`, off relies on the shared disable mapping — `"none"` on
  qwen, `"low"` on gpt-oss-120b, which cannot disable reasoning. The
  transport mirrors Groq: app User-Agent, SSE streaming with
  `stream_options.include_usage`, `delta.reasoning` for the live phase, a
  400 naming `reasoning_effort` strips and retries, structured-output
  rejection raises `StructuredOutputUnsupported`, and every pass logs the
  `x-ratelimit-*` budget. Rate-limit/server/connection backoff additionally
  calls the `on_retry` callback the bridge wires to a visible status
  (`status.analysisRateLimited` / `status.analysisRetrying` with the delay
  and attempt counters), so a rate-limited run says it is waiting instead of
  stalling silently. `save_credentials`/`verify_credentials` gained an
  optional `cerebras` argument (the key check calls `GET /v1/models`);
  `settings.cerebras_model` and `settings.cerebras_reasoning_effort`
  normalize to catalog/effort defaults on load. Glossary drafts ride the
  same provider (readiness ⇔ key saved; requests disable reasoning like
  Groq), and capability readiness in the UI follows
  `credentials.cerebras`.
  Both the transport and the key check honor the Windows system proxy:
  `app.py` calls `system_proxy.apply_system_proxy()` at startup, which
  mirrors the WinINET `ProxyEnable`/`ProxyServer`/`ProxyOverride` values into
  `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` unless proxy environment variables
  are already set. Python's own registry fallback never runs once `NO_PROXY`
  exists, which left VPN-configured machines going direct — Cerebras then
  403s ("Sorry, you have been blocked") on the blocked IP. PAC
  (`AutoConfigURL`) needs a JS engine and is left alone. Override entries are
  translated to NO_PROXY's literal suffix semantics: `*.corp.example`
  becomes `corp.example`, `<local>` becomes the always-present loopback
  exemption, and CIDR/interior-wildcard entries are dropped instead of
  turning into dead rules; Custom API additionally bypasses private-range
  and single-label intranet hosts (`_is_local_host`). The key check
  (`verify_cerebras`) also sends the app User-Agent, because Cloudflare
  fronts the API and answers the bare python-urllib signature with error
  1010. A 402 (Cerebras has no permanent free tier; trial credits require a
  payment method) maps to the localized `credentials.billing` key in the
  key check and to a billing-specific message in the transport, instead of
  a bare "HTTP 402".
- Live-verified against a real provider: `deepseek-v4-flash` reasons
  adaptively — the structured summary request produced zero reasoning tokens
  even with reasoning left enabled, while an explicitly reasoning-enabled
  request streamed `delta.reasoning` — so a run may legitimately skip the
  reasoning phase entirely; the frontend phase card simply never lights the
  "Reasoning" step and falls back to the writing phase gracefully.
- `estimate_analysis()` applies the conservative 24,000-character chunk plan —
  not the run's model-aware cap, so a large-context model may execute fewer,
  larger parts than the estimate counts — and returns broad input/output
  token, request-count, latency, and USD cost ranges.
  The bridge resolves current per-million-token catalogue prices when available;
  the random free router is known locally as zero-cost. The result is an estimate,
  not a billing guarantee, because tokenizers, provider queues, and retries vary.
  The bridge method remains available, but the Summary UI no longer shows
  preflight estimates — the result footer reports real provider usage after a
  run instead.
- `openrouter/free` remains the default, but settings and the analyzer also
  accept explicitly selected free or paid OpenRouter model IDs. Strict-schema
  requests set `provider.require_parameters=true`; compatible plain-JSON requests
  omit it so models without that parameter remain usable. `provider.data_collection`
  is `deny` by default and changes to `allow` only when the user explicitly enables the
  `openrouter_allow_data_collection` setting. Invalid/non-boolean stored values
  are migrated back to the safe `false` default.
- `analysis_provider` is `openrouter` for old/partial settings. A valid Custom
  profile stores `custom_api_base_url` and `custom_api_model`; switching back to
  OpenRouter preserves them. The URL accepts HTTP/HTTPS (including localhost),
  is normalized without a trailing slash, and must be the API root. The adapter
  appends `/models` and `/chat/completions` and never sends OpenRouter-specific
  `provider` fields. Initial activation requires a successful, non-empty
  `{data: [{id}]}` catalogue. The saved model remains available to the UI after
  a temporary catalogue failure.
- `list_models()` reads the public OpenRouter model catalogue and filters it to
  current models that accept text and return text-only results. It marks
  zero-priced and paid models plus structured-output capability, converts token
  prices into dollars per million input/output tokens, and returns each group in
  alphabetical order. The bridge caches the list for the app session and always
  prepends the random `openrouter/free` router. If a concrete model was restored
  from settings before the picker opens, its structured-output capability is
  resolved in the analysis worker before the first request; if the catalogue is
  temporarily unavailable, the validated compatible JSON mode is used. Refresh
  and manual model ID input remain available.
- Free providers that train on prompts can still be blocked by stricter
  account-wide OpenRouter privacy settings. Matching 404 variants are translated
  into an actionable message directing the user to both consent controls and
  explicitly confirming that the app never selects a paid model automatically.
- OpenRouter transport retries are bounded to three attempts for rate limits,
  server failures, connection errors, and invalid response JSON. A response
  that arrives but contains malformed, empty, or unsupported structured model
  output uses up to three adaptive, non-identical attempts: one larger output
  budget after truncation, schema-guided plain JSON after incompatible strict
  output, then a compact JSON-only request. Repeated truncation stops after the
  larger-budget attempt. Authentication, policy, and other permanent client
  errors are not retried. String, text-part, provider `parsed`, and JSON-part
  message content are normalized before schema validation.
- `OPENROUTER_API_KEY` lives in the git-ignored `.env`, alongside Groq/HF. Its
  verification uses `GET /api/v1/key` and never uploads a transcript.
  `CEREBRAS_API_KEY` is stored there too; its verification uses
  `GET /v1/models` (same private-file lifecycle, incl. atomic deletion).
  `CUSTOM_API_KEY` is stored there too but is optional; when non-empty it is
  sent as `Authorization: Bearer`, while an empty value supports unauthenticated
  local servers. The transport (`_urlopen`) sends loopback-host requests
  through a direct no-proxy opener — a machine-wide VPN proxy would otherwise
  intercept `127.0.0.1`/`localhost` and drop the connection — while remote
  hosts keep the ordinary `urlopen` path and its system proxy. Custom
  transport maps URL, auth, catalogue, empty-catalogue,
  404, rate-limit, connection, and invalid-response failures to localized keys.
  The Summary tab shows no preflight estimate for Custom APIs; real usage
  appears in the result footer when the server reports it.
- Analysis has its own `idle` / `running` / `ready` / `error` state. It and Q&A
  run as background jobs: they do not block recording, meeting browsing, or a new
  transcription (pure HTTP, no shared audio/engine resource), but stay exclusive
  with each other and block configuration mutations while running. Each job
  snapshots the transcript, its meeting stem, and a content generation token at
  start. The content generation bumps only on a content change (new recording,
  fresh transcription, remap, deleting the current meeting), not on opening
  another meeting, so a job publishes live when the user is still on the same
  transcript — including browsing away and back — and otherwise a stale analysis
  is auto-saved to its original meeting's saved transcript (`write_analysis`, only
  when that transcript exists on disk) with a `status.analysisAutosaved` notice;
  with `auto_save_analysis` (default on) a live-published result is additionally
  written at once under `status.analysisSaved`,
  while a stale Q&A result is dropped. `load_meeting` reflects a still-running job
  for the opened meeting as the `running` state. Questions keep at most 50 runtime
  history entries; the last six exchanges provide follow-up context but are not
  treated as factual evidence. Neither cloud action starts automatically; starting
  a recording/transcription or remapping speakers resets the visible analysis and
  Q&A state for the new workspace.

## Diarization (`diarize/`)
- `pyannote_diar.py`: `diarize(audio, min_speakers, max_speakers)` decodes through soundfile,
  passes an in-memory 16 kHz waveform to pyannote, and returns turns;
  `DiarizationError` on failure. The transcription layer converts that into a
  warning-bearing partial success so usable text is retained.
- `merge.py`: `merge(segments, turns)` — fuses pyannote turns into `Segment`s
  by timeline overlap.
- `assign.py`: `assign_speaker_ids` (raw voices → stable first-appearance
  `speaker_N` identities), `assign_me_them` (first speaker = internal `me`),
  the compatibility `apply_mapping`, `first_speaker`, and `apply_display_names(segments, me_name,
  them_name, preserve_existing=False)` which sets `speaker_name` from the role
  (me → `me_name` or "me", them → `them_name` or "them", else `None`). Save
  paths use `preserve_existing=True` so loaded historical names survive a
  resave. `WebApi.set_speaker_names` accepts a
  `{speaker_id: custom_name}` mapping, updates every matching Room/import turn,
  and rewrites an already-saved transcript without changing compatible roles.
  For a loaded Call meeting the "them" name is edited through `set_them_name`
  (no `speaker_id` identities exist): it rewrites the role segments' frozen
  `speaker_name` directly and resaves the pair.
  An unsplit import receives only `speaker_1`, because no speaker boundaries
  exist without diarization.

## Output (`output.py`)
- `write_text` → `output/<stem>.txt`: `[HH:MM:SS] <label>: <text>`, where
  `<label>` is `speaker_name`, the numbered `speaker_id` fallback, the role, or
  `unknown` (the old fixed `:<5`
  padding is removed). A draft save prefixes the first line with `[DRAFT] `.
- `write_json` → `output/<stem>.json`: fixed schema
  `[{start, end, speaker, text, confidence}]` plus optional `speaker_name` and
  `speaker_id` fields alongside `speaker` (`null` when unset; old files load fine).
  Draft saves use the compatible wrapper `{"draft": true, "segments": [...]}`;
  loaders accept both shapes and expose `draft` in the loaded meeting.
- `write_both` writes both, then (optionally, only after both succeed) deletes
  source audio (`delete_wav`, legacy name). Draft saves never delete retryable
  source audio, and audio is never deleted on a write failure.
- `<stem>.meta.json` retains the title and a nested `transcription` provenance
  block (`engine` ∈ `local`/`groq`/`nemotron`, `quality` ∈
  `quick`/`final`/`improved`, `method`, `model_id`,
  `language`, optional `remote_speakers_combined`, and the normalized
  per-meeting glossary needed by a later Quick improvement). Old sidecars
  without it load as improved; loaders treat unknown/missing quality as
  `improved`, and a sidecar written before `engine` existed reads back as an
  empty engine (the frontend then derives it from `method`/`model_id`). `final`
  is the nemotron offline decode (method `"offline"`).
  Automatic source deletion is suppressed for `quality=quick` and
  `quality=final`, because Improve needs the original tracks; the deletion
  preference applies only after `quality=improved`, and an explicit cleanup
  confirmation warns that this removes the improvement path.
  The bridge freezes display names onto segments (via `apply_display_names`)
  immediately before calling `write_both`, for both manual and auto save.
  `delete_saved_analysis` removes only derived analysis/summary/Markdown
  sidecars after glossary-driven transcript text is successfully re-saved; it
  never runs before the transcript pair has been written.
  The bridge's output lock serializes transcript, analysis, Markdown export, and
  meeting deletion so readers never observe a concurrent partial write.
  Every disk writer in `output.py` (`write_text`, `write_json`, `write_both`,
  `write_analysis`, `save_meeting_title`, `export_markdown`) is atomic: it
  writes a sibling `<name>.tmp` in the target directory and `os.replace`-s it
  onto the final path, so a crash or interrupted write leaves the previous
  file (if any) untouched rather than truncating it. `credentials.delete_token`
  rewrites `.env` the same way so a failed delete can never wipe the other
  tokens. (`credentials.save_tokens` is already atomic per key via
  `dotenv.set_key`.)
- `gui.web_api.save_outputs` may persist a completed transcript while meeting
  analysis or Q&A runs because both cloud workers use deep-copied transcript
  snapshots; saving remains blocked during recording and transcription.
- `WebApi.analysis_in_flight` tracks the live analysis or Q&A worker. Native
  close and Tray → Exit request an exit-confirm event when either is active;
  `exit_wait_and_save` marks shutdown before joining active workers for up to
  120 seconds and lets analysis persist its result before destroying the
  window. A Q&A worker is joined without analysis autosave; `exit_now`
  explicitly abandons the request. `cancel_analysis` / `cancel_question`
  release the admission slot **immediately** (the UI returns to idle at once and
  a new summary/question can start right away) and set a per-job
  `threading.Event` plus bump a per-slot `_analysis_job_gen` /
  `_question_job_gen`. The still-running worker observes the event
  cooperatively — between chunk parts, between adaptive retries (whose backoff
  becomes `cancel.wait`), in the progress callback, and right before publishing
  — and then discards the result. Because the cancel bumped the generation, a
  worker that returns *after* the slot was freed or reused sees its gen no
  longer matches and exits silently, so a late result can never clobber the
  now-idle or newer slot. A single in-flight `urlopen` (transport `timeout=120`)
  cannot be interrupted, so the worker keeps running until that call returns —
  but the user never waits on it: the slot and UI are already free.
  `cancel_transcription` follows the same stale-generation rule while restoring
  the pre-run workspace snapshot (transcript, meeting context, and Q&A history)
  synchronously. A model/runtime call that cannot be interrupted is allowed to
  finish, but its late `done`/progress events are discarded and never overwrite
  the restored transcript; source audio remains available for retry.
  `prepare_close` sets the same events so closing aborts at the next checkpoint
  instead of waiting out the full operation.
- `write_analysis` separately writes `<stem>.summary.md` for people and
  `<stem>.analysis.json` for integrations. Existing transcript schemas stay
  unchanged.
- `list_saved_meetings` scans transcript JSON files newest-first and returns
  compact history metadata including unique display speaker names; malformed
  files are logged and skipped. Each row also carries a validated
  `analysis_icon` (a known id or `null`) for the frontend icon render, and the
  meeting's normalized `transcription` block (engine/model/quality/method) so
  history can name the model that produced the transcript — legacy meetings
  report empty fields rather than a guessed engine. The
  analysis schema itself has an optional `icon` field: the summary model picks
  one of `analysis.core.ICON_IDS` (`doc`, `notebook`, `mic`, `people`, `work`,
  `coffee`, `audio`, `book`) during generation; unknown ids normalize away,
  and a merged long meeting falls back to the first partial with a valid one.
  `load_saved_meeting` validates the exact filename stem, reconstructs the
  stable `Segment` objects (reading `speaker_name` back; missing → `None`), and
  loads optional `.analysis.json`. The bridge
  blocks workspace replacement during active work, then restores transcript,
   saved-analysis, source-audio availability, and frontend state without changing
   either on-disk schema; it also clears ephemeral meeting name/glossary state.
   The direct history-copy bridge action reuses this
   validated loader and formats the timestamped text entirely on the Python side.
- `export_markdown` and `WebApi.export_meeting` create `<stem>.export.md` with
  transcript metadata, speakers, and only the non-empty summary/decisions/tasks/
  questions/chapters sections. For the current workspace, the bridge passes a
  deep-copied in-memory analysis override so a newly generated summary is
  exported before `save_analysis`; history exports continue to use the saved
  `.analysis.json`. Meeting deletion removes the export alongside the other
  output files.
- The `done` events carry both `speaker_id` and `speaker_name`. Room/import
  custom names follow `speaker_id` across retry and legacy role remapping.

## MCP server (`mcp/`)
- A read-only Model Context Protocol surface over saved meetings.
  `mcp/queries.py` wraps `output.py` reads into `list_meetings` /
  `search_meetings` / `get_meeting`;  `mcp/server.py` implements the
  newline-delimited JSON-RPC 2.0 subset (`initialize`, `tools/list`,
  `tools/call`, `ping`) with no dependencies; in source mode clients spawn
  `python mcp/stdio.py` (a cwd-independent launcher that also forces the
  console interpreter over the GUI's `pythonw.exe`), frozen releases ship the
  bundled one-file `MeThemRecorder-mcp.exe` (`packaging/McpServer.spec`), and
  both run over stdio so assistant clients can read `output/` even when the
  GUI is closed. `mcp/registration.py` read-modify-writes five client configs with
  a `.bak` backup and atomic writes: Claude Desktop
  (`%APPDATA%\Claude\claude_desktop_config.json`) and Cursor
  (`~/.cursor/mcp.json`) under the `mcpServers` JSON key, ZCode in its native
  user config (`~/.zcode/cli/config.json`) under `mcp.servers` as
  `{command, args, env}` (connecting also removes any stale legacy entry from
  the `~/.agents/mcp.json` fallback so it cannot resurrect the server after a
  disconnect), OpenCode (`~/.config/opencode/opencode.json`) under `mcp` as
  `{type: "local", command: [...], enabled: true}` (verified against the
  installed OpenCode Desktop 1.18 bundle, which merges `config.json` →
  `opencode.json` → `opencode.jsonc` and reads the flat `mcp` map; OpenCode 2
  normalizes this V1 shape in memory, so no `mcp.servers` rewrite is needed),
  and Codex CLI
  (`~/.codex/config.toml`) as a `[mcp_servers.<key>]` TOML table (rewritten
  with a full-file parse-verify and rollback — the stdlib has no TOML writer;
  verified against `codex mcp list/add/remove` 0.153.4, which reads and writes
  the same table).
  Bridge methods: `get_mcp_state`, `connect_mcp_client`, `disconnect_mcp_client`.
- Claude Desktop is documented (not verified live on a machine without the
  app): `%APPDATA%\Claude\claude_desktop_config.json`, `mcpServers` key,
  restart required after connect.
- `output.list_saved_meetings` skips `.meta.json` and `.qa.json` sidecars in
  addition to `.analysis.json`, so sidecar files sharing a transcript stem are
  neither logged as invalid meetings nor scanned as transcripts (this also
  keeps the MCP stdio server's stderr free of protocol-irrelevant warnings).

## Logging (`logger.py`)
- Rotating handler to `logs/app.log` (5 MB × 3). Use `logging.getLogger(__name__)`.
