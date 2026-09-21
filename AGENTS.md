# AGENTS.md — Guide for AI coding agents

This file orients any coding agent (Claude Code, Codex, Cursor, Copilot, etc.)
working in this repository. It is the entry point — follow the links to the
deeper docs before changing the relevant area.

## What this project is

**Me/Them Recorder** is a Windows desktop app that records audio (microphone +
system/loopback sound, or a single mic), transcribes it, and saves the text in
a `me/them` speaker split. Think Granola / Tactiq, but local-first.

- Current release: **v0.1.0-alpha.240** (the Questions tab remembers the
  user's own asked questions: every admitted ask — workspace Q&A and the
  live drawer — joins a case-insensitive dedupe ring kept in its own
  `recent_questions.json` sidecar (read-merge-atomic-write per ask, so
  boot-time settings saves can never wipe it) that the ask bridge returns
  and `get_initial_state` seeds; the empty state offers
  the user's own questions instead of the stock prompts, and only there —
  a conversation never grows suggestion rows; plus the sidebar question chip
  no longer repeats the Questions tab while it is open and, when the answer
  lands while the user is away, turns into an "answer ready" jump that opens
  the tab instead of silently vanishing;
  plus the drawn checkbox tick sits centered in its box again (the 4×8
  check had been anchored 1px left and 2px high since the drawn control
  landed); before that, the Appearance style cards
  describe their look neutrally — the hardcoded current/previous
  phrases contradicted the selection whenever Indigo was applied;
  plus the Models tab renders real
  download bars with a single percent readout, quant rows compose the
  shared seg-control with the highlight following clicks, deletion is
  one hover-revealed gesture on every family card, the active Whisper
  size is deletable when the engine is not Local, a quant download no
  longer replays the first-run setup dialog, and the engine result
  carries the live quant id; plus workspace tabs signal
  readiness with the label color instead of width-shifting badges,
  and the right sidebar shows a compact download plate for any
  running model download while the settings dialog is closed; before
  that, every control presses: custom
  controls sink one step through their own :active rules keyed to their
  hover recipes, and the danger vocabulary is unified — record red is
  transport/close/exit only, destruction speaks --danger-*; plus
  buttons press: every .btn
  variant sinks one step while held — the dead --accent-active token is
  finally used — and interactive durations come from
  --dur-fast/--dur-med tokens); before that, one hover vocabulary: named
  quiet/strong hover fills replace per-component opaque fills, so the
  light theme no longer reads hovers as recessed wells, and the three
  border-highlight strengths are named soft/mid tokens; plus the
  startup theme flash is
  fixed: the host seeds the first-paint theme, style, motion, and UI
  language through a boot URL fragment applied by index.html before the
  first paint, because WebView2 private mode wipes localStorage every
  launch; before that, an interactive-state hygiene pass: the recorder's save-error transport, save-recovery banner, batch status/error colors, and the plain-transcript speaker warning use the shared danger/success/warning tokens instead of undefined variables that silently fell back to off-palette colors, and the dead never-imported ActionRow component is removed; plus the meeting history list regroups
  into recency sections — Today / Yesterday / This week / This month /
  Earlier — under mono silk-screen heads with per-group counts that scroll
  in flow with the ledger, not sticky: a pinned plate over bordered cards
  slices a passing card mid-air on every group boundary; copy/rename/delete
  reveal on row hover or keyboard focus; plus a prose tracking ramp on
  the type scale — prose heads at −0.014 em, body at −0.01 em inherited
  app-wide, so large text tightens as it grows; plus the performance pass over
  the review findings:
  `Intl.DateTimeFormat` instances are cached per supported locale and the
  history search haystacks are precomputed per meeting instead of being
  rebuilt on every keystroke (output parity covered by tests in all 15
  locales), `list_saved_meetings` no longer reads `.qa.json` (has_qa stays a
  file-existence check) and reads the title/provenance `.meta.json` sidecar
  once per meeting instead of twice, the recorder's rAF loop skips identical
  `strokeDashoffset` assignments, and the Nemotron offline replay decodes,
  feeds, and releases one track at a time (per-chunk int16 conversion,
  duration-weighted progress via soundfile metadata with an all-or-nothing
  fallback, deferred runtime start until the first non-empty track, new
  cancel checkpoints; feed order and the error/cancel/abort contract
  unchanged) —
  a compute card stating the detected adapter, its
  VRAM, and what Call/Room/Online the device enables; a conditional
  needs-attention card whose reasons jump to the fixing group; filter chips;
  and five always-rendered model groups where one row per family carries
  quant chips that select through the same flow as the sidebar (the chip
  whose working set best fits the detected GPU's VRAM is starred as
  "fits your GPU"), fixing the vanished Nemotron/Parakeet rows when live was
  off — the settings accordion
  chevrons also rotate again: the provider rows in Settings → AI models and the
  manual-JSON row reach the lucide icon through `:global(svg.chev)`, because
  Svelte prunes a rule that names a class handed to a child component, so the
  old plain `.chev` rule never reached the bundle; plus
  standalone Windows
  packaging and user-approved GitHub Releases updates are available, plus
  a Cerebras 402 that names the required billing instead of a bare status,
  a startup WinINET-proxy bootstrap (`system_proxy.py`) so VPN clients that
  configure Internet Options instead of proxy env vars are honored —
  fixes Cerebras 403s behind such setups — plus
  Groq as a third analysis provider — summary, Q&A, and glossary drafts over
  Groq's OpenAI-compatible API with the shared transcription key: a curated
  catalog (`groq/compound` default, compound-mini, gpt-oss-120b/20b,
  qwen3.8-27b) with per-model chunk ceilings honoring the free tier's
  tokens-per-minute windows (compound 70K → 24k-char parts; gpt-oss/qwen
  8K → 12k) and a strict-TPM selection warning, qwen `reasoning_format:
  parsed` under JSON mode, `reasoning_effort` reasoning-toggle mapping, an
  app User-Agent (Groq's Cloudflare 403s bare python-urllib), and
  X-RateLimit header logging,
  plus Cerebras as a fourth analysis provider on the same surface — its own
  `CEREBRAS_API_KEY`, the curated two-model catalog (qwen-3.8-27b default,
  gpt-oss-120b) with per-model chunk ceilings and a strict-trial warning, a
  Reasoning-effort selector (low/medium/high; the Summary toggle still owns
  off, mapping to `"none"` on qwen and `"low"` on gpt-oss, which cannot
  disable reasoning), catalog-price cost estimates, and a visible retry
  status when the provider rate-limits a run —
  plus
  a live summary-phase card in the Summary tab's loading state — a
  send/reason/write/merge/finalize stepper (merge only for multi-part runs),
  a crossfading breathing phase icon, the live reasoning tail, an
  accepted-characters counter, and a parts meter with elapsed clock, folded
  from the bridge's `analysis_phase` events by `frontend/src/lib/analysisPhases.js`;
  summaries now stream from both providers (SSE via `core.parse_sse_line`, a
  90-second silence guard instead of a total timeout, instant between-lines
  cancel, and a Custom-server 400 stream-rejection fallback to one blocking
  retry without the stream keys; live-verified: deepseek-v4-flash reasons
  adaptively, so the UI falls back to the writing phase when no reasoning
  streams) —
  plus
  a persisted Summary-tab reasoning toggle (`analysis_reasoning` — off sends
  the provider's reasoning-off switch for faster summaries), plus
  AI glossary drafting that skips the model's hidden-reasoning pass
  (provider-specific switches, with a strip-and-retry fallback), plus
  the glossary draft opened up: a manual **via-external-AI** flow
  (paste-ready prompt + local offline JSON parsing, with a copyable
  parse-error message so the external AI can fix its own answer) and a
  **generate-more** append path (existing terms steer the prompt, a
  mini-dialog bounds the count by the 250-term maximum), plus
  the AI glossary draft tuned by real use — a target-count slider (10–250),
  auto-prefilled template name, Save in the pane header, drag-to-reorder rows
  instead of arrow buttons, a state-showing eye icon — and working with
  reasoning models — no output-token cap,
  the JSON envelope always travels in the prompt, adaptive retry with logging
  instead of "invalid data" failures — plus
  visible glossary prompt-budget management: drag order gives position
  priority in the prompt, a per-term "exclude from prompt" flag drops the
  term from the budget while the deterministic post pass still rewrites its
  spellings, and the counter honestly reports how many flattened terms reach
  the model and how many are excluded — plus
  an optional glossary auto-apply that rewrites spelling variants to
  canonical terms in every Quick/final/Improved transcript before it is
  saved — same combined glossary the pass used, with a per-term
  replacement card and one-level Undo; recovery drafts and loaded saved
  meetings are exempt), plus
  an immediate Stop transition that freezes capture and the timer before the
  final live drain, saved-meeting history, an honest Summary empty state and a
  result footer that shows real provider token usage and cost — with a
  model-aware analysis chunk cap (24k characters by default and floor, up to
  128k for models whose context allows it) and prompt-scaled HTTP timeouts —
  a visual pass —
  inline decision/task highlights, peak-hold meters,
  continuous storage gauge, a typography pass that funnels every section
  head, field label, and hint into shared silk-screen and caption recipes —
  a context stage panel that centralizes
  transcription progress and retry, human-friendly model names in analysis/Q&A output,
  a live in-recording transcript drawer with selectable Periodic chunks or a
  release-gated native transcribe.cpp/Nemotron Streaming implementation
  (whose live lines flush at sentence boundaries or real pauses — a deeper
  1.4 s pause releases the single-word replies typical of the local caller
  within ~2 s instead of stranding them until the channel's next utterance,
  each line starts at the onset of its own voiced run so sparse microphone
  turns sort at the drawer's live bottom, and the 4-updates/s emit budget is
  per stream so microphone refreshes cannot starve loopback updates),
  deduplicated Start admission so concurrent button/keyboard/hotkey intents
  cannot create competing capture and native-streaming workers,
  independent verified Q4/Q5/Q8 model downloads, complete Quick transcripts,
  user-controlled post-Stop Ask/Keep/auto-improve, and later glossary-aware
  WhisperX/Groq Improve (the native Live Runtime is published under the
  immutable `live-runtime-v1` tag, user-approved 2026-09-04), each glossary now
  accepts up to 250 terms and every glossary editor shows a live
  terms/prompt-budget counter that honestly warns when the 1024-character
  prompt truncates, and full UI localization in 15 languages (English by default
  whenever there is no explicit saved choice; reactive runtime
  switching, locale-agnostic backend/credential message keys, frontend-owned
  translation), normalized capture-warning banners, a durable in-app message log
  (titlebar chip + dialog) that outlives its four-second toast so a warning the
  user looked away from is still readable from any view, a per-meeting
  transcription provenance (engine + model + quality + method persisted in the
  `.meta.json` sidecar and shown on history rows when provenance exists, with
  the engine derived from `method`/`model_id` for meetings saved before the
  field existed),
  a live-lag readout for the streaming engine (the coordinator reports how much
  speech has been fed without text coming back, a duration of voiced audio that
  silence cannot inflate, the drawer says so past a threshold and the condition
  is logged once per recording, and the live
  model's actual backend — GPU or CPU — plus power state are written to the log
  at load, since that single line separates a throughput problem from a
  device-selection one), and a WhisperX engine released from device memory when
  the user leaves the local engine so it cannot push the live runtime onto the
  CPU,
  a complete New-recording
  UI reset, and a deterministic one-command release installer whose destination
  page is always shown, whose custom actions follow the Setup language, and
  whose Setup is smoke-installed and uninstalled, plus adaptive analysis
  recovery that does not repeat truncated responses or silently switch models,
  consistently sized Settings navigation icons, and an OpenAI-compatible
  Custom API provider for summary and Q&A, and a local
  model download/management UI (Settings → Models), a small base
  installer with a separately versioned, SHA-256-verified on-demand
  Torch/CUDA/WhisperX/pyannote Local Runtime, a first-run component-and-size
  consent dialog with explicit Download or Later→Call+Groq behavior and repeat
  prompting whenever Local/Room lacks components, a direct Telegram/email
  support card in Settings → General (both Telegram and email are copied
  without browser redirects), a
  Windows tray flow where × hides the taskbar window without stopping work,
  the localized tray menu restores or safely exits the app, saved meetings can
  be copied directly from history, and a reliable
  local-engine recording flow: a model selected in the sidebar is
  prewarmed into VRAM in the background; `start_recording` refuses to
  start when the active model isn't downloaded and points the user at
  a direct name/size-aware download confirmation (Room/pyannote still points
  at Settings → Models); the silent GB-scale auto-download that used
  to hide behind "transcribing..." is gone; and Stop no longer hangs
  the JS bridge for 60 s on a wedged live worker (it short-grace-leaves
  the daemon to finish while the post-stop transcription worker
  reuses the hot engine through a full-operation lock), its cached tokenizer
  refreshes safely across transcription-language changes and independently for
  Auto inputs, completed downloads have atomic size-validated manifests, and
  consecutive Online/Room Improve passes retain only the hot ASR model while
  releasing temporary alignment/pyannote CUDA memory between operations (the
  published Local Runtime v3 worker is terminated after diarization because it
  predates selective auxiliary cleanup), and
  final source-audio decoding is in-process
  rather than dependent on a separately installed `ffmpeg.exe`; source audio
  can be saved as recommended/default Ogg Opus, lossless FLAC, or WAV from
  Settings, with mixed-format history, retry, storage, and cleanup compatibility;
  a failed source-audio write at Stop retains the frozen RAM session and any
  completed track, exposes an explicit Retry, blocks conflicting work, and
  refuses normal exit until persistence succeeds;
  runtime releases can use verified CUDA/CPU `local-runtime-v3` indexes with resumable sub-2-GiB
  assets and HTTPS mirrors while the original single-asset `cu121-v1` remains
  compatible; optional protocol fields are sent only when the selected worker
  advertises the matching capability, so a preserved pre-glossary worker still
  transcribes after reinstall. Stage 1 also adds draft transcript recovery after
  final-pass failure, metadata-rich history search, one-file Markdown export, and
  configurable global start/stop recording hotkeys with live tray status,
  stable numbered identities for every diarized Room/import speaker, a
  pre-transcription Auto/maximum-speaker control shared by Room and imported
  audio, an explicit warning that preserves the plain transcript when speaker
  separation fails, one
  unified per-speaker naming editor (with an honest one-speaker state when
  diarization is absent),  and Markdown exports that include the current generated summary
  even before its separate analysis files are saved, and a
  local MCP server that lets Claude Desktop, Cursor, ZCode, OpenCode, and
  Codex CLI read saved meetings.
  Stage 2 begins with a "Transcribe a chosen audio file" importer
  (`pick_audio_file` + `transcribe_imported_file`) that transcribes any selected
  audio file via the Room pipeline, with an optional `me`/`them` speaker split
  gated on a downloaded pyannote model and a non-CPU runtime; without it, the
  file transcribes as plain text so a Groq/Call setup with no local models can
  still import audio.
  Stage 2 also adds **meeting meta during recording**: the meeting title and
  the interlocutor name are editable in the right sidebar while idle,
  recording, or paused (`set_meeting_title` + the existing `set_them_name`,
  whose configuration lock is relaxed because it is meeting context, not
  config), freeze at Stop, apply to the final transcript, and persist with the
  auto-saved or manually saved meeting. A name typed mid-call never rewrites
  the live draft — LivePanel labels use the name frozen at recording start.
  Stage 2 also adds **batch transcription** (`pick_audio_files` +
  `transcribe_imported_batch`): pick several audio files at once and each is
  transcribed through the same Room pipeline in its own background job that
  never touches the current workspace, auto-saved to `output/` under a stem
  derived from the source filename, and listed in meeting history with per-file
  progress and failure isolation (`cancel_batch` stops after the current file).
  Stage 2 also adds **editing a saved meeting's meta from the workspace**: when
  a meeting is opened from history, the right sidebar prefills the title and
  (Call mode) the interlocutor name from the saved files, and edits persist
  straight into that meeting — the title via `save_meeting_title` and the
  "them" name by rewriting the transcript's role segments — instead of the
  pending context for the next recording (`_loaded_stem` tracks the open
  meeting and is cleared by any new capture, import, or deletion; the
  `meeting_context` event now carries `loaded` and `mode`).
  Stage 2 also replaces the history view's native `window.confirm` /
  `window.prompt` with a themed in-app `ConfirmDialog` (shared Dialog shell,
  CSS variables, focus trap, danger variant for delete), so rename and delete
  popups follow the studio/indigo style and dark/light theme instead of the
  OS-drawn WebView2 dialogs, and adds `history.cancel` / `history.renameFailed`
  i18n keys (the rename failure toast previously mislabeled itself as a delete
  error).
  Stage 2 also removes every remaining `window.confirm` from the app: a
  programmatic `confirmDialog()` (`lib/confirm.js` store + the global
  `ConfirmHost` in App.svelte) renders the themed dialog above any other modal
  and settles a promise, and is used by the sidebar's model-download
  suggestion (`selectWhisperModel`), the sidebar source-audio cleanup, and the
  Settings dialog's delete-model / clear-all-models / paid-model /
  data-training consents. New generic `dialog.*` i18n keys (cancel, download,
  delete, allow, continue + titles) cover all 15 locales.
  Stage 2 also adds a **Cancel** control for in-flight summary and Q&A
  generation (cooperative abort at the next checkpoint between chunk parts,
  retries, or right after the provider responds), and atomic file writes
  (temp file + same-directory rename) for transcripts, analysis, meeting
  metadata, Markdown export, and `.env` token deletion, so a crash or
  interrupted write can never truncate a saved meeting or wipe other tokens.
  Stage 2 also adds reusable **glossary templates** with canonical terms and
  alternative spellings: templates can seed a recording/import prompt, rewrite
  a completed transcript with preview and one-level Undo, or re-transcribe from
  retained source audio. Shared starter templates ship with the app while local
  private overrides remain in a separate writable file.
  The next batch promotes the streaming Nemotron 3.5 model to a first-class
  third **transcription engine** (`engine="nemotron"`): the sidebar Model field
  becomes its Q4/Q5/Q8 quant picker (editing `live_streaming_model`), live is
  always on for it, and the post-Stop `"auto"` default
  resolves to a new `nemotron_final` action — a faster-than-realtime offline
  replay of the saved tracks through the same StreamingCoordinator
  (`transcribe/offline.py`) at right-context R=13, which the protocol-1
  runtime accepts (`context_right` in `begin()`, manifest capability
  `offline-context`, delayloaded Vulkan so loader-less machines still start);
  a preserved runtime without that capability simply decodes at R=0. The
  final is honest provenance
  (`quality="final"`, `method="offline"`, explained by a one-line hint in the
  Improve dialog instead of a persistent card), source-audio auto-deletion stays suppressed until
  `quality=improved`, Room recordings fall back to the local WhisperX
  pipeline with a persistent banner (the replay cannot split one mixed track),
  Online keeps the Nemotron final with remote voices combined under `them`,
  imports/batch transcribe through the replay as plain text (the split toggle
  is hidden and refused), `improve_transcript` gains one-off `engine`/`model`
  overrides (downloaded Whisper sizes, downloaded Nemotron quants, and Groq in a
  picker; a Nemotron pass replays the saved tracks offline and refuses
  diarization, and a nemotron *settings* engine with no override replays its
  current quant), the local setup plan covers the engine's Live
  Runtime + quant components, and the first-run guide picks the local path by
  hardware (`models_state.runtime.nvidia_gpu`): GPU machines keep Whisper,
  processor-only machines get the light ~570 MB Nemotron card with the other
  local option one reveal away; every new string ships as the shared
  `nemotron-feature.js` i18n block in all 15 locales. Existing
  `engine="local"` files keep their engine and Whisper model, but a stored
  `streaming` method normalizes to `chunked` on load; the `local_engine`
  memory now records which local engine the Type toggle restores. The
  Participation tab was rebuilt
  as one aligned per-speaker table: shares are of total speech (so they sum to
  100%), long low-density fragments are excluded as unreliable, and the hero
  balance bar, word and question counters are gone.
  The latest batch simplifies model selection to one sidebar flow: a **Type**
  segment (Local/Cloud) and a single grouped **Model** dropdown whose pick is
  the one atomic `set_engine(engine, model)` call. Local lists WhisperX sizes
  (Off/By chunks live) and Nemotron quants (always streaming); Cloud lists Groq
  (Off/By chunks live). Missing models carry a download arrow and a running
  download an inline spinner; a model that declares exactly one language gets a
  short badge. Settings → Transcription is management-only (a per-model note,
  the chunk cadence, and the post-Stop policy) and Settings → Models no longer
  offers Activate buttons. The persisted `local_engine` key remembers which
  local engine the Type toggle restores and survives a Cloud session; settings
  load normalizes the coupling (`nemotron` forces live + streaming,
  `local`/`groq` coerce streaming to chunked), and the bridge enforces it:
  `set_live_transcription_method("streaming")` off Nemotron refuses with
  `error.streamingNotSupported`, while `set_live_transcription` is a no-op on
  Nemotron. The Improve picker offers the downloaded quants as one-off replay
  targets (`quality="improved"`, `method="offline"`) and disables glossary and
  speaker separation for them with honest notes — the replay keeps the
  Call/Online channel split but cannot give a Room meeting its speaker
  identities back.
  The latest batch adds a fourth **transcription engine** (`native`): Parakeet
  TDT 0.6B v3/v2, Parakeet 110M, and GigaAM v3 e2e-RNNT are final-only offline
  models decoded by the same native Live Runtime, whose livefix3 release
  (`transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3`) adds the buffered
  `offline_begin`/`offline_feed`/`offline_run` protocol methods and the
  `offline` capability. Call decodes each saved track without Torch or a
  Whisper model; Room/Online reuse the pyannote merge; the sidebar's Local
  group gains the offline Parakeet/GigaAM models (live is forced off and
  `auto` resolves to the `native_final` pass), single-language models always
  receive their own language (an unsupported explicit pick on the multilingual
  v3 sends no hint and warns through the localized `warn.nativeLanguageFallback`
  instead), and GigaAM audio is chunked at silence; Improve
  accepts a downloaded native quant with the glossary disabled and diarization
  kept, provenance is `quality="final"`/`"improved"` + `method="offline"`, and
  every string ships in the shared `native-feature.js` block across all 15
  locales.
  The latest batch adds a rolling recency filter to meeting history
  (All / Week / Month / 3 months = the last 7/30/90 local days) next to the
  calendar toggle, composed as AND with the calendar day and the text search,
  localized in all 15 languages.
  It also adds a compact source-audio player to the right sidebar
  (play/pause, scrubber, clock; the Call me/them tracks play in sync) whose
  timeline seeks from a transcript timestamp double-click, fed by a read-only
  `get_meeting_audio` bridge method and hidden when the source audio is gone.
  The latest batch rebuilds the glossary around one hub and one shared
  editor: Settings → Transcription → **Manage glossary** opens a master-detail
  `GlossaryHubDialog` (pinned global list plus the searchable template list,
  edited by the same `GlossaryEditor`), while the Recorder keeps a compact
  meeting row (quick add, Edit, counter) that opens the same dialog in its
  meeting mode, so global, template, and per-meeting lists share one
  structured term-plus-variants editor and counter; the superseded
  `ChipInput` / `VariantChipInput` / `TemplateManagerDialog` components are
  gone and the shared strings ship in the `glossary-feature.js` i18n block
  across all 15 locales.
  The canonical number lives in `config.APP_VERSION`
  — that constant is the single source of truth; the text here must match it.
- Platform: Windows 11, Python 3.12, NVIDIA GPU with CUDA 12.1 (RTX 3050 class).

## Versioning (strict, agent-enforced)

The agent MUST keep `config.APP_VERSION` accurate on every change. There is no
human-in-the-loop bump; the agent decides the next version by classifying the
change and applying SemVer strictly. Never skip a bump, never round down.

**Source of truth:** `config.APP_VERSION` only. After changing it, sync the same
string into the human-readable spots (`README.md` "Current release", and the
note in this file above). Do not edit those docs independently of the constant.

**Format:** `MAJOR.MINOR.PATCH[-pre][.N]`
(e.g. `0.1.0-alpha`, `0.1.0-alpha.2`, `0.2.0`, `1.0.0`).

**Classification — pick the HIGHEST level that applies:**

- **MAJOR** — breaking change to anything external:
  - user-facing behavior changes in a way old users must relearn;
  - `settings.json` key removed/renamed (old files break) or its meaning changes;
  - output file format (`.txt`/`.json`) changes incompatibly;
  - public bridge API (`WebApi` method signature) or CLI changes;
  - a feature is removed.
  - Rule: `MAJOR + 1`, `MINOR = 0`, `PATCH = 0`, drop prerelease.

- **MINOR** — new, backward-compatible capability:
  - new feature, UI screen, mode, engine, or settings key *added* (old data still loads);
  - new dependency that adds user-visible behavior;
  - meaningful UX/behavior improvement without breaking existing flows.
  - Rule: `MINOR + 1`, `PATCH = 0`. While in prerelease, stay on the same MAJOR.MINOR
    and bump the prerelease counter instead (see below).

- **PATCH** — no behavior change to the shipped product:
  - bug fixes, crash fixes, a11y/labels, logging, refactors with identical behavior;
  - tests, docs, build/config, dependency pin bumps with no user-visible change.
  - Rule: `PATCH + 1`.

**Prerelease handling (current stage = alpha):** while the version carries a
prerelease tag (`-alpha`), ANY user-facing change (feature OR fix) increments the
prerelease counter: `0.1.0-alpha` → `0.1.0-alpha.2` → … A pure docs/test/PATCH with
zero user-visible effect may stay on the same prerelease number. When a change
would, under the rules above, start a new `MINOR`/`MAJOR`, keep the prerelease tag
and just advance the counter (e.g. a new feature → `0.1.0-alpha.N`, not `0.2.0`);
drop the `-alpha` only when the project is declared stable (a deliberate MAJOR-style
decision, not an automatic bump).

**Commit message:** use the conventional prefix that reflects the level
(`feat:` → MINOR/prerelease, `fix:` → PATCH/prerelease, `refactor:`/`docs:`/`test:`
→ PATCH). State the version bump in the body, e.g. `Bump 0.1.0-alpha → 0.1.0-alpha.2`.

**No AI/tool attribution in commits:** never add assistant or tool signatures to
commit messages — no `Co-Authored-By:` trailers, no "Generated with …" lines —
unless the user explicitly asks for them. Commits carry only the author's
identity from the local git config.

## Trace the failing path before you ship a fix

Walk the failing scenario from trigger to failure, step by step, and confirm
at each step: **does the code I just changed actually execute here?** If your
diff is nowhere on that chain, it will not fix the bug — no matter that the
unit tests are green. "Tests pass" means the code you wrote is correct; it
does not mean that code runs in the scenario that broke. Those are different
claims — never treat the first as proof of the second.

## Documentation currency (strict, agent-enforced)

The agent MUST keep `ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`, and
`README.md` accurate. Doc drift is a recurring failure mode in this repo —
agents ship code changes without updating the docs that describe them, and the
next agent trusts stale docs. Do not be that agent.

**Read first (every non-trivial task):** before writing any code, read all four
docs above in full (plus this file). They are short. You need the current
contract — component list, bridge methods, pipeline shape — to avoid
reintroducing removed features or contradicting the real architecture.

**Update in the same commit (every code change):** any commit that adds, removes,
renames, or changes the behavior of one of the following MUST also update the
matching doc in the same commit — no separate "docs catch-up" commit later:

| You change… | You MUST update |
|---|---|
| a `frontend/` component, store, or `lib/` module | `FRONTEND.md` (component list, bridge contract) |
| a public `WebApi` method (add/remove/rename/signature) | `FRONTEND.md` "Bridge contract" |
| `settings.json` keys or `.env` token handling | `README.md` + `BACKEND.md` |
| transcription/diarization/audio pipeline | `BACKEND.md` + `ARCHITECTURE.md` |
| the test suite size (add/remove tests) | `README.md` + `AGENTS.md` test counts |
| the repo map (new/removed top-level file) | `AGENTS.md` "Repository map" + `README.md` "Structure" |

**Self-check before committing:** re-read the sections of the docs that cover
what you touched. If a doc says X and the code now does Y, fix the doc. The
review gate (`tools/review.sh`) flags diffs with code-but-no-doc changes; do
not silence it without updating the docs.

**Pure-docs commits** (only `.md` touched) are fine and need no version bump.

**Frontend build (mandatory after any `frontend/` change):** after editing
components, stores, styles, or `lib/` modules, always run
`cd frontend && npm run build` and confirm zero errors before considering the
task done. The app loads `frontend/dist/`; stale output means the user sees old
code.

**Token discipline (agent efficiency):**

- **Read before you edit, not after.** Do **NOT** re-read a file you just edited
  to "verify" it — `Edit`/`Write` already error if the change fails. Re-reading
  burns tokens for zero new information.
- **Explore with a scalpel, not a shotgun.** Prefer targeted `grep` + `Read` of
  the 2-3 files you actually need. Do **NOT** launch "very thorough" broad-fanout
  Explore agents when the answer is in a known file or a few `file:line` refs.
  Reserve broad agents for genuinely uncertain "where is this even handled"
  questions.
- **Think harder up front, debug less later.** When writing a worker / state
  machine, reason about ordering and edge cases before the first edit — e.g.
  "does the cancel check need to precede the autosave branch?". Catching it in
  design is cheaper than catching it in a review-gate finding.
- **Renamed/repurposed a symbol? Grep every use before running tests.** When you
  rename a variable, change a function's return shape (tuple arity, dict keys),
  or repurpose an existing name to a new meaning, `grep` ALL call/test sites
  upfront and fix them in one pass. Do NOT run the suite, read a failure, fix
  one site, re-run, read the next failure — that per-failure loop burns a test
  run + file read per broken site. Same for a contract change that breaks N
  tests: `grep` the shared setup pattern (e.g. `api._analysis_state = "idle"`)
  and patch all matches at once.
- **One review-gate run per diff.** See the "Review gate" section: exit 2 is
  advisory. Do not loop the gate to chase LGTM.

## Stack

- **GUI:** A web frontend (Vite + Svelte 5) hosted in a `pywebview` window.
  `app.py` is a thin entry that calls `gui.host.run()`; `gui/web_api.py` is the
  `pywebview` js_api bridge — the composition root that defines `WebApi` and
  inherits the per-domain mixins from the `gui/webapi/` package (`_common` shared
  helpers, plus `history`, `updates`, `models`, `glossary`, `settings`,
  `analysis` mixins). The public js_api contract is unchanged by the split.
  Transcription runs in a background daemon thread.
- **Audio capture:** `sounddevice` + `PyAudioWPatch` (WASAPI loopback).
- **Transcription:** WhisperX (local, GPU) **or** Groq API (cloud).
- **Diarization:** pyannote.audio (Room and Online room modes).
- **Output:** `.txt` + `.json` transcripts.

## Quickstart

```powershell
.\Install.cmd
```

The one-click Windows installer creates the Python 3.12 environment, installs
the pinned CUDA/Python dependencies, builds the frontend, and generates branded
shortcuts in both the project root and on the desktop. Manual commands and the
verified version table remain in `README.md`.

## Tests

```bash
pytest tests/ -v      # 1212 tests; external APIs are mocked; Custom has a local mock-server smoke
node --test --test-concurrency=1 frontend/tests/*.test.mjs
```

`pytest` needs the project virtualenv: activate `.venv` first, or on Windows call
`.venv\Scripts\python.exe -m pytest tests/ -v` directly. The system Python has
none of the pinned dependencies, so a bare `pytest` there fails on
`import webview` / `torch` / etc. — that is an environment problem, not a code
regression. The `node --test` suite is independent of the virtualenv.

## Repository map

| Path | Responsibility |
|---|---|
| `Install.cmd` | One-click Windows installer entry point |
| `BuildRelease.cmd` | Canonical lightweight app/Setup release; reuses the published Local Runtime |
| `BuildRuntime.cmd` | Rare full Local Runtime build for a new runtime version |
| `BuildLiveRuntime.cmd` | Pinned transcribe.cpp native streaming runtime archive/index build |
| `launch.bat` | Console launcher for diagnostics after installation |
| `app.py` | Thin entry → `gui.host.run()` (starts the pywebview window) |
| `storage.py` | Frozen-release writable paths and legacy state migration |
| `system_proxy.py` | Startup mirror of the Windows (WinINET / Internet Options) proxy into the process environment, so VPN clients that configure no proxy env vars are still honored |
| `updater.py` | Public GitHub Releases check, SemVer/channel selection, resumable Setup download, and SHA-256 verification |
| `model_manager.py` | Local model catalog, disk scan, download/delete (Whisper + pyannote) |
| `runtime_manager.py` | Compatible Local Runtime selection, resumable multipart/mirror download, safe atomic install, and manifest validation |
| `local_runtime_client.py` | Persistent JSON-lines client/proxy for frozen local inference |
| `local_runtime_worker.py` | Separately packaged Torch/WhisperX/pyannote worker entry point |
| `live_model_manager.py` | Verified native streaming/offline GGUF catalog, download, and deletion |
| `live_runtime_manager.py` | Native Live Runtime index/download/atomic installation |
| `live_runtime_client.py` | JSON-lines client for `MeThemLiveRuntime.exe` |
| `live-runtime/` | Pinned transcribe.cpp C++ sidecar source and CMake build |
| `packaging/` | PyInstaller onedir spec + Inno Setup definition; `packaging/README.md` is the release build runbook (read before changing the pipeline) |
| `requirements-build.txt` | Pinned release-only build tooling |
| `gui/` | `host.py` (pywebview window), `tray.py` (Windows tray), and `web_api.py` (js_api bridge composition root) plus `webapi/` (per-domain mixin modules: `_common`, `history`, `updates`, `models`, `glossary`, `settings`, `analysis`), no tkinter |
| `mcp/` | Read-only saved-meeting queries (`queries.py`), dependency-free stdio MCP JSON-RPC server (`server.py`, `__main__.py`), cwd-independent spawn launcher (`stdio.py`), and client registration for Claude Desktop, Cursor, ZCode, OpenCode (JSON) and Codex (TOML with parse-verify + rollback) (`registration.py`) |
| `hotkey.py` | Windows `RegisterHotKey` manager for configurable global recording shortcuts |
| `frontend/` | Vite + Svelte 5 web UI (recorder plus tabbed transcript/summary/Q&A workspace, sidebars, settings, toasts) |
| `config.py` | Paths, constants, engine/mode metadata |
| `settings.py` | `settings.json` load/save (user prefs) |
| `templates.py` / `templates.json` | Validated atomic glossary-template store plus bundled starter templates |
| `credentials.py` | API tokens in git-ignored `.env` (load/save/verify/delete) |
| `audio/` | Device enumeration, `RecordingSession`, first-run mic probe, WAV/FLAC/Ogg Opus I/O, and the loopback media server that streams source audio to the player |
| `transcribe/` | `pipeline`, WhisperX + Groq engines, `params`, `glossary`, `fallback`, `engine_pool`, `live` (Periodic chunks), `streaming` (native committed/tail coordinator), and `native_engine` (final-only Parakeet/GigaAM offline) |
| `diarize/` | pyannote diarization, merge, me/them assignment |
| `analysis/` | Shared analysis core plus OpenRouter, Groq, Cerebras, and Custom API transports |
| `output.py` | Write transcript/analysis files, optional source-audio cleanup |
| `logger.py` | Rotating logs (`logs/app.log`) |
| `tests/` | pytest suite (1212 tests); `frontend/tests/` has 24 Node test files (531 tests) |
| `tools/` | Source installer, release builder, review gate, and Windows metadata/shortcuts |
| `docs/` | Product requirements, acceptance criteria, test plan, manual scenarios, traceability, and the per-feature superpowers plans/specs; working priorities stay in root `PLANS.md` |
| `UNHANDLED_USE_CASES.md` | Backlog of researched unhandled edge cases (data loss, hangs, integrity), prioritized; last reconciled with the code 2026-09-12 |
| `PLANS.md` | **Working roadmap — the single source for "what's next"**: agreed feature priorities, user requests, research briefs, quick wins, and the per-feature process checklist (version bump, i18n, docs, review gate). When a planned feature enters development, its step-by-step implementation plan goes to `docs/superpowers/plans/` and its design spec to `docs/superpowers/specs/`; long-term product direction (knowledge base) lives in `docs/PRODUCT_ROADMAP_KNOWLEDGE_BASE.md`. Update `PLANS.md` whenever priorities or user requests change. |

## Deeper docs (read all four before any non-trivial task)

Per "Documentation currency" above, read these in full at the start of a task
and update the affected one(s) in the same commit as the code:

- **Architecture & data flow:** [`ARCHITECTURE.md`](./ARCHITECTURE.md)
- **GUI / frontend:** [`FRONTEND.md`](./FRONTEND.md)
- **Processing / backend:** [`BACKEND.md`](./BACKEND.md)
- **User-facing overview:** [`README.md`](./README.md)
- **Product requirements and QA:** [`docs/README.md`](./docs/README.md)
- **Confluence article automation:** [`docs/CONFLUENCE_PUBLICATION_WORKFLOW.md`](./docs/CONFLUENCE_PUBLICATION_WORKFLOW.md) — read and follow before changing any Confluence article; draft approval and publication approval are separate gates.

## Review gate (`cmdc`)

The pre-commit review gate is `tools/review.sh`. It pipes the staged diff into
the **Command Code CLI** (`cmdc`) in non-interactive print mode and prints a
verdict. `cmdc` is therefore a required tool for committing in this repo — not
an app dependency, just a dev/review prerequisite.

Prerequisite (one-time): install and authenticate, then verify.

```bash
npm i -g command-code   # install the CLI
cmdc login              # authenticate
cmdc status             # verify: should say "Authenticated"
```

Run the gate before every commit:

```bash
tools/review.sh         # reviews the staged diff (git diff --cached)
tools/review.sh HEAD    # reviews the last commit's diff instead
```

Exit codes from `tools/review.sh` (act on them honestly):

| Code | Meaning |
|---|---|
| `0` | `cmdc` returned `LGTM` — safe to commit |
| `1` | tool failure (`cmdc` not authed / network / server) — see the environment-failure rule below |
| `2` | `cmdc` returned findings — read them and decide whether to fix before committing |

**Exit 2 is advisory, not a gate you must pass.** Run the gate **once** per
diff, then commit. Do **NOT** re-run it hoping for exit 0 / LGTM — that treats
an advisory reviewer as a must-pass CI and burns tokens and time on each full
diff re-review with nothing gained. Concretely:

- Fix only findings you judge to be **real** (a bug, data loss, a regression,
  a contradiction with the code/tests you can point at).
- For a finding you judge **false**, do **not** "fix" it to appease the gate.
  Either ignore it and commit, or — if non-obvious — leave a one-line note in
  the commit message saying which findings were reviewed and rejected and why.
  A finding is false when the code or an existing test already prevents the
  scenario it describes; verify that against the actual code before deciding.
- Do not loop: one gate run → act on real findings → commit. Re-running on the
  same diff after cosmetic changes just re-sends the whole diff to `cmdc`.

**Environment / tool failures are not diff findings — do not loop on them.**
Exit `1` has two very different causes, and conflating them is what wastes time
(a `cmdc` hang or a not-found error retried on a 120 s timeout each adds up fast,
with no information gained). Distinguish them with at most **one** quick probe
(e.g. an interactive `cmdc status` or a trivial `cmdc -p`):

- *Environment / tool problem* — `cmdc` not on `PATH` (exit 127; on Windows the
  npm global bin is missing from a non-login `bash`, so run the gate from
  PowerShell or a login shell), `cmdc` hanging outside an interactive tty, or
  exit 3 "not auth" while an interactive `cmdc status` still reports
  Authenticated. These say nothing about the staged diff. If the single probe
  does not fix it, **stop, tell the user, and commit on their word** — do not
  burn repeated timeouts retrying a wedged tool.
- *Real auth / network problem* — an interactive `cmdc status` is also not
  authenticated, or the network is genuinely down. Fix that first, as before.

**Windows: `bash` may be WSL, not Git Bash.** If the `bash` on `PATH` is the
Windows Subsystem for Linux (common when WSL is installed), `tools/review.sh`
will not run as intended — its `set -euo pipefail` body invokes `cmdc`, which on
that box is a PowerShell script (`cmdc.ps1` in the npm global bin) and does not
execute inside WSL. Do not fight it with retries; reproduce the gate natively in
PowerShell with the same prompt the script uses:

```powershell
$diff = git diff --cached
$prompt = "You are reviewing a staged diff for a Python desktop app (Me/Them audio recorder).`nFocus ONLY on: bugs, security issues, regressions, data loss, and correctness.`nDo NOT comment on style, naming, or formatting.`nOutput a concise bullet list of findings. If there are none, output exactly: LGTM"
"$prompt`n`n--- DIFF ---`n$diff" | cmdc -p --skip-onboarding
```

Treat the printed verdict exactly like the script's exit codes (`LGTM` → commit;
findings → read and decide). This is the same gate, just invoked without the
bash wrapper.

The gate also enforces the "Documentation currency" rule: if code files changed
but no `.md` did, it warns which doc likely needs an update in the same commit.

Useful `cmdc` commands when working interactively (full reference:
https://commandcode.ai/docs):

```bash
cmdc status             # auth / provider check
cmdc -p "query"         # one-shot non-interactive answer (what the gate uses)
cmdc -c                 # continue the last conversation
cmdc --list-models      # list available models
```

## Conventions (follow these)

- **Code is English; UI text is localized in every supported language.** Put
  every user-facing app string in all dictionaries under
  `frontend/src/lib/i18n/locales/`; do not hardcode a translation in a component.
  New code uses English
  identifiers and English comments.
- **Commit messages are English** with a conventional prefix:
  `feat: …`, `fix: …`, `docs: …`, `refactor: …`, `test: …`.
- **Review gate:** run `tools/review.sh` on the staged diff before committing.
- **Never commit** `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, or
  `.env` — they are git-ignored and very large.
- **Don't force-push** `main` unless the user explicitly asks (history was
  rewritten once during the alpha; that is done).
- Match the existing style: 4-space indentation, `from __future__ import
  annotations`, dataclasses for data. No external linters are configured yet.
