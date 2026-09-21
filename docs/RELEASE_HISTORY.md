# Release history — frozen archive

This file preserves, **verbatim**, the two per-release narratives that used to
live in `AGENTS.md` ("What this project is") and `README.md` ("Status") until
v0.1.0-alpha.240 (frozen 2026-09-21). It is an archive: do not extend or
re-edit it. From α.240 on, a release documents itself through the version
lines in `AGENTS.md` and `README.md` (synced from `config.APP_VERSION`), the
per-release `release-notes.md` published with the Setup, `PLANS.md`, and
commit messages.

## 1. The AGENTS.md release narrative (through v0.1.0-alpha.240)

**v0.1.0-alpha.240** (the Questions tab remembers the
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

## 2. The README.md "Status" narrative (through v0.1.0-alpha.240)

Current release: **v0.1.0-alpha.240** — the Questions tab remembers the
questions you actually ask: every sent question (workspace Q&A and the
live drawer alike) joins a small ring in its own `recent_questions.json`
sidecar (unique by text ignoring case, 10 entries; kept outside
settings.json so routine settings saves can never wipe it), and the empty
state offers your own
questions back instead of the stock prompts — suggestions live only in
a fully clean dialog and never clutter an ongoing conversation.
Also fixed: the checkmark inside the drawn checkbox sits centered
again instead of hugging the top-left corner; and the sidebar's
"the answer appears in the Questions tab" chip stays out of the way
while that tab is open and, when the answer arrives elsewhere, becomes
an "answer ready" button that jumps to it.
Previous release: **v0.1.0-alpha.239** — the Appearance style cards
describe their look neutrally: the hardcoded "current look" /
"previous look" phrases contradicted the selection whenever Indigo
was applied — the border and checkmark already carry the state.
Previous release: **v0.1.0-alpha.238** — the Models tab got its
download progress back as a real bar with a single percent readout
to the right of it (the chip and the byte line no longer repeat it,
and a missing channel speed renders as nothing instead of NaN);
quant rows compose the same segmented control as Local/Cloud with
the amber highlight following the click (the engine result now
carries the live quant id); every downloaded model deletes through
one hover-revealed gesture — a corner ✕ on quant chips, a row-edge
trash on single-model cards; deleting the active Whisper size works
when the engine is not Local; and downloading a quant no longer
replays the first-run setup dialog, while the connected quant is
refused with an honest message. Before that:
**v0.1.0-alpha.237** — the meeting workspace tabs
mark readiness with the label color instead of badges, so the row no
longer shifts when an analysis or answers arrive; the right sidebar
keeps any running model download visible on a compact plate (name,
percent, bar, cancel) while the settings dialog is closed — with the
dialog open, the Models tab card owns the progress. Before that:
**v0.1.0-alpha.236** — every control presses: the
controls that hand-roll their own styles (meeting tabs, navigation,
calendar, chips, history row actions, menu items, source chips) gained
one-step-deeper pressed states keyed to their hover recipes, and the
danger vocabulary is unified — destructive icon buttons now speak the
shared danger tokens instead of the transport red, which stays
transport/close/exit only. Before that: **v0.1.0-alpha.235** —
buttons press: every `.btn`
variant sinks one step while held (the amber lamp dims to
`--accent-active`, quiet fills deepen to the strong one, ghost and
danger take one more tint step), and interactive motion comes from two
tokens — 0.15 s for hover/focus/press feedback, 0.28 s for small
layout moves — replacing the per-component duration mix. Before that:
**v0.1.0-alpha.234** — hover feedback is one
vocabulary: rows and quiet buttons highlight with a quiet fill, chrome
controls (top bar, tabs, settings navigation, icon buttons) with a
stronger one, and opaque surface colors no longer double as hover
fills — the light theme no longer shows hovers as dark recessed wells;
the three border-highlight strengths (full accent for controls, mid
for large cards, soft for passive chips) are named tokens now.
Before that: **v0.1.0-alpha.233** — the window no longer flashes
the default look at startup: the host process seeds the saved theme,
visual style, motion preference, and UI language through a boot URL
fragment that `index.html` applies before the first paint (WebView2
private mode wipes localStorage every launch, so the old first-paint
cache alone never covered it); the UI also speaks its saved language
from the first frame. Before that: **v0.1.0-alpha.232** — an interactive-state hygiene pass: the recorder's save-error transport, the save-recovery banner, the batch status/error colors, and the plain-transcript speaker warning now use the shared danger/success/warning tokens instead of undefined CSS variables that silently fell back to cold off-palette reds, greens, and ambers (most visible in the light theme); the dead, never-imported ActionRow component is removed. Before that: the meeting history list regroups
into recency sections under mono silk-screen heads — Today / Yesterday /
This week / This month / Earlier, each with a group count, scrolling in
flow with the ledger (a pinned plate over bordered cards slices a passing
card mid-air on every group boundary, so the heads deliberately do not
stick) — and copy, rename, and delete reveal on row hover or keyboard focus
instead of repeating on every row; the group labels ship in all 15
languages. Before that: a prose
tracking ramp on the type scale: prose heads (page titles, dialog and
section heads, list titles) tighten to −0.014 em and body text carries
−0.01 em app-wide — the large-text-sets-tighter discipline real design
systems use — while mono timecodes and silk-screen labels keep their own
spread. Before that: a performance pass over the
architecture review findings. History search no longer rebuilds every search
haystack on each keystroke, and date formatting reuses cached
`Intl.DateTimeFormat` instances (one per supported locale, output parity
covered by tests in all 15 languages). Opening the history list no longer
reads each meeting's `.qa.json` (the has_qa badge keeps its file-existence
semantics) and reads the title/provenance `.meta.json` sidecar once per
meeting instead of twice, so refresh and startup do less I/O on large
archives. The recorder's rAF loop skips writing an identical
`strokeDashoffset` instead of restyling the level ring every frame. The
Nemotron offline replay decodes, feeds, and releases one track at a time
(per-chunk int16 conversion instead of whole-track buffers for both channels,
duration-weighted progress via soundfile metadata with an all-or-nothing
fallback, the runtime starting only when the first non-empty track arrives,
and cancel checkpoints between loads and chunks) — the feed order and the
error/cancel/abort contract are unchanged. Earlier: Settings →
Models rebuilt as an
honest, inventory-first tab. A compute card leads with the detected adapter
and its VRAM (read once from `nvidia-smi`, falling back to the Windows display
registry) and states plainly which of Call, Room, and Online room the resolved
device enables; a conditional "needs attention" card lists exactly what a
first run still lacks, each reason jumping to the group (or tab) that fixes
it; filter chips narrow the list; and every model group — WhisperX, the
Nemotron streaming family, the offline Parakeet/GigaAM families, and
pyannote — renders unconditionally, so models no longer vanish when live
transcription is off (the bug this tab rewrite answers). One row per model
family carries quant chips where a choice exists, and choosing a chip means
using it: the same confirm → switch → download → rollback flow as the
sidebar's picker. The chip whose working set (download size times a
conservative residency factor) best fits the detected GPU's VRAM is starred
"fits your GPU" — the honest pointer at the best next download, suppressed
when the VRAM is unknown, the device is a CPU, or that quant already runs.
The settings accordion chevrons also turn again: every
provider row in Settings → AI models and the manual-JSON row in the
assistants card drew their chevron through a rule Svelte silently pruned
(a selector naming a class handed to a child component can never match, so the
rule never reached the bundle and the icon never rotated on open); both now
reach the icon through `:global(svg.chev)`, and a compile-level test fails if
that stops being emitted. The previous release made a Cerebras 402 read as what it
is: the provider requires active billing (there is no permanent free tier;
the $5 trial credits are granted only after a payment method is attached).
The key check and the summary/Q&A transport name the billing requirement
instead of a bare "HTTP 402". The previous release mirrored the Windows
system (WinINET / Internet Options) proxy into the process environment at
startup, because Python ignores the registry fallback once `NO_PROXY` is set;
VPN clients that configure Internet Options instead of proxy environment
variables are therefore honored by every cloud client (urllib, httpx, the
Groq SDK). That fixed Cerebras returning 403 behind such setups (Cloudflare
blocks the direct IP), and the Cerebras key check now sends the app
User-Agent for the same Cloudflare rule (error 1010) the transport already
handled. The release before that added Cerebras as a first-class analysis
provider for summary, Q&A, and glossary
drafts: its own `CEREBRAS_API_KEY`, a curated two-model catalog (qwen-3.8-27b
default, gpt-oss-120b) with per-model chunk ceilings and a strict-trial
warning, a Reasoning-effort selector (low/medium/high; the Summary toggle
still owns off — `"none"` on qwen, `"low"` on gpt-oss, which cannot disable
reasoning), catalog-price estimates, and a visible retry status when the
provider rate-limits a run. The release before that made Groq join OpenRouter and
Custom API
as a first-class analysis provider for summary, Q&A, and glossary drafts
(the panel sits right under Open Router): it reuses the transcription Groq
key, offers a curated catalog — groq/compound (default), compound-mini,
gpt-oss-120b/20b, qwen3.8-27b — with per-model chunk ceilings that respect
the free tier's tokens-per-minute windows (compound 70K → 24k-character
parts; gpt-oss/qwen 8K → 12k) and a yellow selection warning on the
strict-TPM models; qwen gets `reasoning_format: parsed` under JSON mode and
the reasoning toggle maps to `reasoning_effort` (none/low), the transport
sends an app User-Agent because Groq's Cloudflare 403s bare python-urllib,
and every pass logs the real remaining budget from the X-RateLimit headers.
The previous release made summary generation stream: the
Summary tab's loading state is a live phase card read straight off the
provider's response stream — a stepper (Sending · Reasoning · Writing ·
Merging · Polishing; Merging only for multi-part runs), a crossfading phase
icon that breathes while tokens flow, the tail of the model's live
reasoning, an accepted-characters counter over a shimmer placeholder, and a
parts meter with a flow stripe and an elapsed clock — a 90-second silence
guard replaces a fixed HTTP timeout as the stream's liveness check, and
Cancel stops the run between stream lines instantly. The release before that
made the Summary tab
honest before and
after a run: the empty state is a title, a description, and one icon-free
action row (the **Reasoning: on/off** toggle next to Create), and the result
footer reports the real provider usage — tokens summed across every HTTP pass
of the run, plus the dollar cost when the provider reports one for each
counted pass. The analysis request also adapts to the model: the transcript
chunk cap scales with the context window (24k characters by default and
floor, up to 128k for models whose context allows it; Custom APIs and the
random free router keep 24k) and the HTTP timeout grows with prompt size, so
large chunks finish instead of dying mid-generation. The previous release
added a
**Reasoning: on/off** toggle (persisted as `analysis_reasoning`): off makes
the summary request skip the model's hidden-reasoning pass
(provider-specific switches with a strip-and-retry fallback), so
hybrid-reasoning models answer in seconds. AI glossary drafting no longer stalls
in the model's hidden reasoning: the request switches reasoning off the way
each provider understands (OpenRouter's unified `reasoning` switch, GLM
endpoints' `thinking` field), so hybrid-reasoning models answer in seconds.
The glossary draft also gains two
provider-agnostic paths: **Via external AI** shows the paste-ready prompt,
you run it through any external AI and paste the JSON answer back (parsing
is local and offline; a failed parse offers its raw error text to copy back
into the AI together with the answer, so the AI fixes its own JSON), and
**Generate more…** appends fresh terms to the existing draft — a mini-dialog
asks how many (bounded by the 250-term maximum) and the prompt is steered
away from the terms the draft already contains. The draft pane is also tuned by
real use: a slider sets how many terms to generate (10–250), the template name
prefills itself from the description, Save moved into the pane header, term
rows reorder by dragging a grip handle (earlier terms get prompt priority —
no more twin arrow buttons), and the eye icon now shows the state (open = in
the prompt, crossed = excluded) instead of the action. AI glossary drafting
also works with
reasoning models (GLM flash and the like): requests set no output-token cap
(a fixed cap only fed the model's hidden reasoning and returned empty text),
the required JSON shape is stated in the prompt itself, and a truncated or
malformed answer is retried adaptively — with the attempts logged — instead
of failing with "the model returned invalid data". The glossary prompt budget
is visible and manageable: rows carry a per-term
"exclude from prompt" toggle, and the counter states exactly how many
flattened terms reach the model (X/Y) plus how many are excluded. An excluded
term spends no prompt budget, yet its spelling variants are still rewritten in
every saved transcript; overflow at the 1024-character limit is shown, never
silent. The glossary can also be applied
automatically: a Settings → Transcription toggle makes every Quick, final, or
Improved transcript silently rewrite spelling variants to canonical terms
(using the same combined glossary the pass itself used, before the transcript
is saved), with a transcript card showing what changed and a one-level Undo;
recovery drafts and loaded saved meetings are never rewritten, and an explicit
"no glossary" Improve choice skips the pass. The glossary hub can also draft a
new template with AI from a short role/topic description — nothing but that
description leaves the machine, and the draft is saved only by explicit action.
Saved meetings also gain a compact
source-audio player in the right sidebar (play/pause, clickable scrubber,
clock) whose timeline seeks from any transcript timestamp with a double
click; in Call mode the me and them tracks play in sync. Meeting history
also gains a rolling recency filter (**All / Week / Month / 3 months** — the
last 7/30/90 local days) next to the calendar toggle, composed as AND with
the calendar day and the text search, in all 15 languages. The final-only
**Parakeet/GigaAM native offline engine** joins Local, Groq, and Nemotron:
Parakeet TDT 0.6B
v3 in 25 European languages, Parakeet v2/110M in English, and Russian GigaAM
decode through the same small native sidecar, whose livefix3 release adds the
`offline_*` protocol and the `offline` capability; Call needs neither the
Torch Local Runtime nor a Whisper model, Room/Online pair the native speech
recognition with the existing pyannote merge, single-language models keep
their language, and GigaAM audio is split at silence. Glossaries now accept
up to 250 terms, and every glossary editor — global, meeting, and template —
shows a live `N/250 terms · M/1024 prompt characters` counter that switches
to a warning when the 1024-character prompt budget truncates what reaches the
model; the terms stay saved and are still applied to the transcript. The
glossary was rebuilt around one hub and one shared editor: the global list and
every template live in a single master-detail manager (Settings →
Transcription → **Manage glossary**), the Recorder keeps a compact meeting row
(quick add, Edit, counter) that opens the same editor, so all three surfaces
store and edit the same structured term-plus-variants model. (The
single source of truth is `config.APP_VERSION` — keep this line in sync with
it.) Authenticode
signing and clean-machine release certification are still pending.
