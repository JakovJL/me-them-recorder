# Nemotron as a full transcription engine (three-layer UX)

**Date:** 2026-09-01
**Status:** Approved design (brainstorming complete, user green light 2026-09-01)
**Target version:** next feature batch (alpha.163+)

## Idea

The streaming Nemotron 3.5 ASR 0.6B model becomes a first-class, selectable
transcription **engine** — not just the live-drawer method. The UX is three
layers: an instant live draft while recording → a fast offline final decode
right after Stop → optional glossary-accurate Improve through WhisperX/Groq.
The first-run guide picks the local path by hardware: CPU machines get a
light Nemotron card (~570 MB, no Torch stack), GPU machines keep Whisper.

## Grounding: the A/B experiment (2026-09-01, mandatory gate — passed)

Meeting `meeting_2026-08-14_15-58-21`, `them` channel, 20.5 min of dense
Russian with an English video tail. Baseline: Whisper large-v3-turbo
(improved). Script `scratch/nemotron_ab.py`; artifacts beside the transcript
as `output/meeting_2026-08-14_15-58-21.them.nemotron-*.txt`.

| Configuration | WER 60 s slice | WER full file | RTF (RTX 3050 Ti, Vulkan) |
|---|---|---|---|
| Q4_K_M, R=0 (= live finalize today) | 30.7% | 24.7% | 0.40 |
| Q8_0, R=0 | 31.5% | — | 0.39 |
| Q4_K_M, R=13 offline | 26.8% | — | 0.30 |
| **Q8_0, R=13 offline** | **24.4%** | **21.3%** | **0.13 (20.5 min in 2.6 min)** |

Findings that shaped this design:

1. **Russian is draft-grade**, not Whisper parity: transliterations
   («ДжПТ», «Айбанк»), number garbling, dropped words. WER-vs-Whisper
   overstates the gap (Whisper itself errs in this file), but the feature's
   copy must never claim final-quality parity. The «draft + Improve»
   framing leads.
2. **The shipped runtime hard-sets `att_context_right = 0`** in `begin()`
   (`live-runtime/src/main.cpp`): R=0 is a live-latency optimization;
   Nemotron was trained for R={0,3,6,13}. Without a runtime change an
   "offline decode" produces literally the same text as live finalization.
   R=13 gives −5…−7 pp WER **and** speeds the decode up. The offline final
   therefore requires Live Runtime livefix2 (below).
3. **Quant barely matters at R=0** (Q4≈Q8); with R=13, Q8 is best. The
   quant picker is a size/speed choice, not a quality cliff.
4. **Pure CPU backend: RTF ≈ 1.6–2.0** (Q4 R13). The live drawer lags and a
   final takes ~2× meeting length on processor alone; any GPU — including
   Intel iGPU via Vulkan — is faster than realtime. The CPU guide card must
   say «works on processor, slower».
5. **Mixed language under a forced ru-RU locale** mangles English speech
   into transliteration; a known weak spot of this path.
6. **`vulkan-1.dll` is a static import of the runtime exe** (dumpbin). The
   loader is present whenever any vendor GPU driver is installed (no user
   action ever needed), and a present-loader/zero-device situation falls
   back gracefully to `cpu backend (strict)` (verified). A machine with no
   loader at all cannot start the exe today — fixed by delayload in
   livefix2.

## Decisions (approved in brainstorming)

1. **Third engine key `"nemotron"`** in the sidebar Engine selector
   (Local WhisperX / Groq / Nemotron fast-local). Not a model inside Local:
   the path has different semantics (no glossary, Room fallback, its own
   Stop final), and hiding that inside one engine would fork behavior.
2. **Live draft is optional**: with engine=nemotron the live methods are
   **Streaming (default) or Off**; Periodic chunks is hidden (Whisper
   windows make no sense on this engine).
3. **The offline final runs with R=13** through a new immutable Live
   Runtime version (livefix2) that accepts an optional `context_right` in
   `begin()`, advertised by the manifest capability `offline-context`
   (same optional-field pattern as `initial_prompt` on the Local Runtime).
   livefix2 also links Vulkan with **/DELAYLOAD** so loader-less machines
   get the CPU fallback instead of a dead exe.
4. **`post_stop_transcription="auto"` resolves to the offline final** when
   engine=nemotron (new internal action `nemotron_final`). Explicit
   `keep_quick` keeps its meaning; the Ask choice offers three actions —
   keep the quick draft, run the offline final, or Improve (WhisperX/Groq
   with glossary); the legacy migrated `auto_improve` value still means
   the full-source WhisperX/Groq pass.
5. **One quant catalog, one file, one setting**: with engine=nemotron the
   sidebar Model selector lists the three catalog quants and edits the
   existing `live_streaming_model` key. The separate live-section model
   picker is hidden on this engine (no second source of truth).
6. **Improve dialog gains a model picker**: downloaded WhisperX models plus
   Groq (when a key exists). Nemotron is not in the picker — its text is
   identical to what the final just produced.
7. **Room falls back; Online keeps the fast final**: in Room mode the
   engine has no channel identity at all (one mixed track), so the final
   falls back to the WhisperX/Groq pipeline with a persistent banner —
   speaker separation needs it. The fallback runs the local WhisperX
   pipeline with the independently persisted `whisper_model` selection; a
   missing Whisper model triggers the existing direct name/size-aware
   download consent. Online room keeps the Nemotron final: mic = `me`,
   loopback = combined `them` — exactly what its live draft already shows —
   with a banner noting remote voices stay combined until Improve restores
   `Speaker N` identities.
8. **Imports and batch inherit the engine**: engine=nemotron transcribes
   imported files through the offline replay as plain text (the
   speaker-split toggle is hidden on this engine; splitting remains a
   WhisperX-path feature).
9. **Honest provenance**: the offline final writes
   `quality="final", method="offline"` in the meta block. UI copy presents
   it as a better draft with Improve one click away — never as Whisper
   parity. Source-audio auto-deletion stays suppressed for
   `quality="final"` exactly as for `quick` (Improve still needs the
   tracks); the deletion preference applies only after `quality=improved`.
10. **Existing streaming users are untouched**: engine stays `local`,
    live drawer and post-stop defaults behave exactly as today. Only
    switching the engine to nemotron activates any of this.

## Design (settled against the code)

### 1. Live Runtime livefix2 (foundation, built first)

- `live-runtime/src/main.cpp`: `begin()` accepts an optional integer
  `context_right` (default 0, validated against R∈{0,3,6,13}); it flows
  into `parakeet_stream.att_context_right` exactly where the hard-coded 0
  lives today. The scratch patch in `scratch/live-runtime-exp/src/main.cpp`
  is the production diff minus validation.
- Linker: `/DELAYLOAD:vulkan-1.dll` (+ delayimp) on the exe so a missing
  loader degrades to the verified `cpu backend (strict)` path instead of
  failing process start.
- `config.LIVE_RUNTIME_VERSION` → `transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2`;
  the manifest `capabilities` list gains `"offline-context"`. Protocol
  stays 1 (additive optional field, old runtime keeps working with R=0
  finals). Publishing to GitHub Releases remains behind the existing
  streaming audit gates; dev install flows through the existing
  `live_runtime_manager`.

### 2. Offline decode = coordinator replay (no second ASR implementation)

The final pass reuses `transcribe/streaming.py` end to end:

- New worker (mirroring `_start_transcription`'s structure) loads each
  saved track via `audio.io.load_audio_mono` (16 kHz mono), then feeds a
  fresh `StreamingCoordinator` faster than real time: `start(model,
  backend, language, context_right=13)` → `feed()` per chunk →
  `finalize()`. The coordinator already owns 320 ms batching, RMS
  voiced-run/pause segmentation, sentence partitioning, timestamps, and
  the me/them stream pair — the offline final is a replay.
- `StreamingCoordinator.start()` and `LiveRuntimeClient.begin()` gain an
  optional `context_right` parameter; the client **omits the field unless
  the selected runtime manifest advertises `offline-context`** (preserved
  livefix1 compatibility).
- Call mode: both channel files through the coordinator's `me`/`them`
  streams with `timeline_start=0`. Online: loopback as combined `them`
  (live parity). Room: not reached (engine fallback first). The replay
  uses the same transcription-language setting as live streaming
  (`LANGUAGE_LOCALES` mapping, `auto` allowed).
- Sequencing: the live worker already finalizes and unloads at Stop; the
  final worker re-loads the ~0.5 GB model itself (seconds). No hot-keep
  complexity.

### 3. Engine plumbing (backend)

- `settings.py`: engine allowlist gains `"nemotron"`; old files keep
  local/groq unchanged. `engine_values` in `get_initial_state()` follows.
- Readiness: `set_engine("nemotron")`, Start, and import gates validate
  the installed Live Runtime and the selected GGUF. Missing → the existing
  explicit download flows (`live_runtime_manager` / `live_model_manager`),
  surfaced as the direct name/size-aware consent — never a silent
  download.
- `config.resolve_post_stop_action(action, live_method)` gains the engine
  parameter; `engine=nemotron` + `"auto"` → `"nemotron_final"`. Streaming
  recordings on other engines keep today's `keep_quick` resolution.
- Stop flow (`gui/web_api.py`): quick commit of the live draft (unchanged,
  exists today), then `nemotron_final` spawns the offline replay worker.
  With live Off, the replay runs directly after source save. Success
  replaces segments and writes `quality="final", method="offline",
  model_id=<quant id>`; failure/cancel leaves the quick transcript usable
  (improve-failure semantics) and keeps source audio for retry.
- `_local_engine_idle_at_startup`: engine=nemotron never prewarms WhisperX
  (extend the predicate; explicit model selection still warms).
- `transcribe_imported_file` / batch: engine=nemotron routes to the replay
  worker with `with_diarization=False`; the split toggle is hidden on this
  engine (frontend) and refused with a message if forced (backend).
- `output.py` / loaders: `quality="final"` round-trips in the meta block;
  loaders treat unknown/missing quality as `improved` (existing rule).

### 4. Frontend

- **Sidebar**: engine dropdown gains Nemotron (i18n `engine.nemotron`);
  Model dropdown shows the three quants (existing `liveModelLabel` style)
  and edits `live_streaming_model`; the live section shows Streaming|Off
  only and hides its own model picker on this engine; missing-runtime /
  missing-GGUF states reuse the existing inline install rows.
- **RightSidebar stage**: the offline final runs through the existing
  transcribing stage — progress as fed-seconds/total, Cancel wired to the
  transcription cancel path (restores quick).
- **TranscriptView provenance**: three states — quick (live draft),
  final («offline decode — improved draft, Improve for glossary
  accuracy»), improved (as today). Honest copy, no parity claims.
- **ImproveTranscriptDialog**: a model row (cards, not a bare select):
  each downloaded Whisper size + Groq when a key exists; default follows
  the last improve choice, falling back to Groq when no Whisper model is
  downloaded. `improve_transcript(glossary_mode, template_name,
  with_diarization, engine=None, model=None)` — a one-off override that
  never mutates settings.
- **FirstRunGuide**: detection line from `models_state.nvidia_gpu`
  («Detected: NVIDIA GPU» / «Detected: processor, no NVIDIA») plus a
  reveal toggle for the other local option. No NVIDIA → the local card is
  «Nemotron 0.6B — works on processor» (Q4 default; total ~570 MB =
  runtime 74 MB + GGUF 496 MB; no Torch, no keys; honest «slower on
  processor» note). NVIDIA → whisper-small card exactly as today; its
  reveal shows the Nemotron card. The consent button performs
  `set_engine('nemotron')` + quant selection + `download_live_runtime` +
  `download_live_model`; progress from `live_download`; `pathReady` on
  start; click-on-card still only selects (v3 rule).
- **LocalSetupDialog / `get_local_setup_plan`**: engine=nemotron branch —
  components are the Live Runtime + selected GGUF with combined sizes, no
  credentials; repeat prompts use it when components are missing.
- **i18n**: every new key lands in all 15 locale dictionaries.

### 5. Error handling summary

- Loader-less machine: exe starts (delayload), CPU strict backend (verified
  behavior), everything works slower.
- Old livefix1 runtime still installed: the field is omitted, the final
  runs at R=0 (= live-finalize text) — degraded, never broken; the
  published update installs livefix2 when available.
- Offline final failure/timeout: quick stays, Retry available, source
  audio retained.
- Mixed-language audio: known weakness, documented in the card copy
  nowhere overpromised.

## Testing

- pytest: `resolve_post_stop_action` engine branch; coordinator replay
  from fixture PCM with a fake client (scripted committed growth,
  sentence/pause segmentation, context_right passthrough and omission
  without capability); meta provenance `final` round-trip; import routing
  on the nemotron engine; `get_local_setup_plan` nemotron branch; deletion
  suppression for `quality="final"`; settings engine migration.
- node: sidebar engine/model coupling (chunked hidden, quant picker),
  improve-picker option list logic, guide hardware branch (pure
  `guide.js` facts), i18n key parity across 15 locales.
- Manual: a real Stop→final on a dev recording (artifacts comparison
  already done above).

## Out of scope (this batch)

- Publishing livefix2 assets to GitHub Releases (stays behind the existing
  streaming audit gates; dev install works meanwhile).
- Nemotron in the Improve picker (identical text to the final).
- Glossary support on the Nemotron path (the runtime accepts no prompts;
  the Improve layer owns glossaries by design).
- Echo-threshold/latency tuning and any Periodic-chunks changes.
- Non-Call/Online modes producing diarized finals on this engine.

## Versioning / docs (execution reminders)

- One feat batch → `0.1.0-alpha.163` (prerelease counter bump; the version
  constant, README "Current release", and the AGENTS note update in the
  same commit as the code).
- Same-commit doc updates: README (features, structure, test counts),
  AGENTS (feature paragraph, test counts), ARCHITECTURE (engine table,
  modes, pipeline), FRONTEND (bridge contract: `improve_transcript`
  signature, engine/model coupling), BACKEND (settings keys, live runtime
  version, post-stop resolution, engine contract).
