# Parakeet/GigaAM as a native offline engine (final-only)

**Date:** 2026-09-11
**Status:** Approved design (brainstorming complete, user green light 2026-09-11)
**Target version:** next feature batch (alpha.197+)

## Idea

Add a fourth local transcription engine, internal key `native`, that runs
transcribe.cpp-family offline models through the existing native Live Runtime
sidecar extended with an offline decode method:

- **Parakeet TDT 0.6B v3** — multilingual, 25 European languages (ru/uk/en),
  25-language coverage, CC-BY-4.0;
- **Parakeet TDT 0.6B v2** — English-only, best-in-family English WER;
- **Parakeet TDT-CTC 110M** — tiny English model (135 MB at Q8_0);
- **GigaAM-v3 e2e-RNNT** — Russian-only, cased + punctuated, ~180M.

The engine is **final-only**: it cannot stream, so live transcription is
forced Off and Stop runs the final pass automatically. Call/Online reuse the
existing channel identity; Room uses this engine's ASR plus pyannote
diarization and the existing timestamp merge (the same shape as Groq + Room).
Call runs without the multi-gigabyte Torch Local Runtime — only the ~81 MB
Live Runtime and the selected GGUF are needed.

The pinned transcribe.cpp runtime is updated to the latest audited upstream
as part of the new immutable `livefix3` runtime release. Modernizing the
WhisperX/pyannote/Torch Local Runtime is explicitly deferred to a separate
"Local Runtime v4" task recorded in `PLANS.md`.

## Grounding

- Our pinned upstream commit `856d7c1` (2026-08-07) already contains all ten
  Parakeet variants plus the four GigaAM-v3 variants. No upstream work is
  needed for model support.
- Upstream has since released `0.2.3` (2026-08-30) plus fixes through
  2026-09-10, including "free ggml scheduler/compute scratch memory after
  run" (#150) — relevant to long offline decodes on a 4 GB GPU.
- Our sidecar (`live-runtime/src/main.cpp`) exposes only the streaming
  session API (`begin`/`feed`/`finalize`). Upstream
  `transcribe_stream_begin` hard-rejects any model whose
  `supports_streaming` is false (`transcribe.cpp:1759`), and Parakeet v3 is
  documented as offline-only, so the streaming path cannot run it. Upstream
  `transcribe_run()` supports it but is not exposed.
- The offline C API returns full text, the detected language, per-segment
  `t0_ms`/`t1_ms`/`text` rows, and per-word rows. Parakeet is unbounded in
  input length (`max_audio_ms == 0`); GigaAM v3 is trained for utterances up
  to about 25 seconds (longer input is accepted with a warning and degraded
  accuracy).
- `live_model_manager.LIVE_MODEL_CATALOG` already carries a `streaming: bool`
  field and a generic verified download path (HTTPS, resumable `.part`,
  SHA-256, atomic completion marker) that fits offline entries unchanged.
- `transcribe/fallback.probe_cloud` currently rejects any engine other than
  `local`/`groq`; `native` must be treated as local.

## Decisions (approved in brainstorming)

1. **Engine key `native`**, not `parakeet`: the same engine hosts GigaAM and
   future families from the same runtime. The UI groups catalog entries under
   family labels (Parakeet, GigaAM) inside the existing Local Model dropdown.
2. **Final-only semantics.** Selecting `native` forces `live_transcription`
   off; `set_live_transcription` is a no-op and
   `set_live_transcription_method("streaming")` is refused with the existing
   `error.streamingNotSupported` payload. `post_stop_transcription="auto"`
   resolves to a new internal action `native_final`; because no live draft
   can exist, the Stop flow always starts the final pass (mirroring the
   Nemotron no-draft branch) regardless of the persisted post-Stop choice.
3. **One runtime, additive protocol.** The Live Runtime gains three JSON-lines
   methods under protocol 1 (see below) and advertises a new `offline`
   capability in `hello` and the runtime manifest. `config.LIVE_RUNTIME_VERSION`
   moves to `transcribe-cpp-0.2.3-<sha7>-protocol-1-livefix3` and
   `live-runtime/CMakeLists.txt` pins the latest audited upstream commit. If
   the API audit finds breaking drift, we stay on `856d7c1` and add only the
   offline methods (model support is already there) with a `livefix3` version
   string that does not claim the newer upstream.
4. **Model set v1** (quant choices mirror the Nemotron UX):

   | Model ID prefix | Family | Quants | Languages |
   |---|---|---|---|
   | `parakeet-tdt-0.6b-v3` | Parakeet | Q4_K_M, Q5_K_M, Q8_0 | 25 European |
   | `parakeet-tdt-0.6b-v2` | Parakeet | Q5_K_M, Q8_0 | en |
   | `parakeet-tdt_ctc-110m` | Parakeet | Q8_0 | en |
   | `gigaam-v3-e2e-rnnt` | GigaAM | Q8_0 | ru |

   Exact file names, byte sizes, and SHA-256 digests are recorded in the
   catalog from the Hugging Face LFS metadata at pin time and are guarded by
   a catalog validation test. GigaAM's cased+punctuated `e2e-rnnt` variant is
   chosen over `e2e-ctc` for accuracy; the CTC variant remains a future
   option if decode latency ever needs it.
5. **Room = native ASR + pyannote merge.** `transcribe_room` for `native`
   follows the non-local branch: transcribe the single track, run
   `runtime_diarize` (Local Runtime + pyannote), fuse with `diarize.merge`.
   Room therefore requires the Local Runtime and pyannote bundle, but — unlike
   the Nemotron fallback — **not** a Whisper model. A diarization failure
   keeps the plain transcript via the existing `DiarizationFailure` contract.
6. **Language rules.** Single-language models always receive their own
   language (`en` for v2/110m, `ru` for GigaAM) regardless of the app
   setting; their dropdown entries carry the single-language badge. For v3,
   the app's explicit `transcription_language` is passed when the model
   supports it; `auto` sends no hint (the runtime/model default applies); an
   explicitly selected language the model does not support produces the
   localized `warn.nativeLanguageFallback` warning and sends no hint instead
   of hard-failing. A hint outside the model's declared list must never
   reach the runtime, which would reject it with "unsupported language".
7. **GigaAM long audio.** Because GigaAM degrades past ~25 s, its tracks are
   split at silence using the existing energy VAD logic (the Groq chunk
   planner's span detection), each span is decoded independently, and
   segment timestamps are offset onto the shared timeline. Parakeet models
   decode each track in one pass.
8. **Improve integration.** `improve_transcript` accepts `engine="native"`
   plus a downloaded model override. A native Improve pass disables glossary
   (the models accept no prompt) with an honest note, but keeps speaker
   diarization available (pyannote merge). Provenance is
   `quality="improved"`, `method="offline"`.
9. **Provenance and quality.** Post-Stop and import/batch passes commit
   `quality="final"`, `method="offline"`, the quant's `model_id`, using the
   same rules as the Nemotron offline final. History chips name the model
   through `transcriptionModelLabel` ("Parakeet v3 · Q5" etc.).
10. **Out of scope for v1:** live streaming for Parakeet, glossary /
    CTC-boosting, multitalker/Sortformer speaker attribution, other
    transcribe.cpp families (Qwen3-ASR, Canary, SenseVoice, ...), and the
    Local Runtime v4 modernization (tracked in `PLANS.md`).

## Runtime protocol extension (`live-runtime/src/main.cpp`)

Three additive methods, protocol version stays `1` (same optional-capability
pattern as `offline-context` on livefix2):

- `offline_begin {language?}` — resets the accumulated buffer and initializes
  a session against the loaded model. Returns `{}`.
- `offline_feed {pcm16}` — base64 PCM16 mono 16 kHz, decoded and appended to
  the buffer. Returns `{"buffered_ms": N}`. The existing 1 MiB request-line
  cap remains; the client feeds in bounded chunks. The buffer is capped
  (4 hours of audio) with a structured error.
- `offline_run {}` — calls upstream `transcribe_run` over the buffered audio
  and returns
  `{"text": ..., "language": ..., "segments": [{"t0_ms":..., "t1_ms":..., "text":...}]}`,
  then releases the session. The client applies the language hint through
  `transcribe_run_params`.

`hello` and the runtime manifest add the `offline` capability. The Python
client gates on it (`supports_offline()`), so an older preserved runtime
cannot be asked for methods it does not have. Model-path confinement,
base64 validation, and the existing error/response envelope are unchanged.

## Python components

- **`live_runtime_client.py`** — `offline_begin()`, `offline_feed(pcm16)`,
  `offline_run()`; a per-request timeout derived from the buffered duration
  (the shared 30 s default would kill an hour-long CPU decode);
  `supports_offline()` from the cached `hello` result.
- **`transcribe/native_engine.py`** — `NativeOfflineEngine(model_id)` with
  the same `transcribe(path, params, progress, stage)` interface as the
  WhisperX/Groq engines:
  - validates the model via `live_model_manager.validate_model`;
  - decodes input with `audio.io.load_audio_mono`;
  - resolves the language hint per decision 6;
  - applies GigaAM chunking per decision 7 (progress across spans; timestamp
    offsets);
  - returns `Segment(start, end, text, speaker=None)` from the runtime
    segments; the optional prompt/glossary is ignored by design;
  - emits `stage="transcribing"`; progress is fed-seconds based.
- **`transcribe/pipeline.py`** — `_create_engine` returns
  `NativeOfflineEngine(engine_model)` for `native`. Call/Room/Online paths
  need no new branches; Room/Online use the existing non-local
  diarization/merge branch.
- **`transcribe/fallback.py`** — `probe_cloud` treats `native` like `local`
  (always available).
- **`config.py`** — `ENGINES` gains `native`; `LOCAL_ENGINE_KEYS` gains
  `native`; `resolve_post_stop_action` returns `native_final` for
  `engine == "native"`; `LIVE_RUNTIME_VERSION` becomes livefix3.
- **`settings.py`** — `native` is a valid `engine` and `local_engine` value;
  load-time normalization forces `live_transcription=False` for `native` and
  records `local_engine="native"`; local/groq streaming coercion unchanged.
- **`gui/web_api.py`**:
  - `set_engine` coupling for `native` (live off, remembered local engine,
    coupled fields in the response);
  - `_check_required_models_ready("native")`: Live Runtime with the `offline`
    capability + selected GGUF; Room additionally requires the Local Runtime
    and pyannote but no Whisper model;
  - `get_local_setup_plan("native")` prepends the native components and keeps
    the Room-only Torch/pyannote branches without the Whisper component;
  - Stop flow: the no-draft branch starts the final automatically for the
    `native` settings engine;
  - provenance: `quality="final"`, `method="offline"` for the post-Stop pass
    (the Improve path keeps `quality="improved"`);
  - `improve_transcript` accepts `native` overrides; imports/batch work
    through the same Room pipeline;
  - model downloads reuse `download_live_model` / `delete_live_model` /
    `cancel_live_download` (bridge names unchanged for compatibility; the
    UI presents them as native model downloads).
- **`live_model_manager.py`** — catalog entries gain metadata: `family`,
  `streaming=False`, `languages`, `chunk_seconds` (GigaAM: 25; others: 0),
  `license`. Download, delete, and `validate_model` stay generic.

## Frontend / UX

- **Sidebar Model dropdown** gains the native groups (Parakeet, GigaAM)
  built by `lib/local-models.js` (`nativeModelOptions`), reusing the existing
  option shape (size, downloaded/downloading state, download arrow, inline
  spinner, single-language badge) plus an offline "final-only" note. Picks
  flow through the existing `selectTranscriptionModel` → `set_engine('native',
  model)` confirmation/download path and merge the coupled live fields.
- **Live section** is hidden for `native` and replaced with the localized
  `sidebar.nativeFinalOnly` note (pattern: `sidebar.liveAlwaysOn`). The
  Settings post-Stop radios show no effective selection via the existing
  `effectivePostStopChoice` helper.
- **Settings → Models** lists native entries with family labels, sizes, and
  delete actions. The Improve picker offers downloaded native models
  (glossary disabled with a note, diarization allowed).
- **History provenance** maps native models in `transcriptionModelLabel`.
- **i18n**: a shared `locales/native-feature.js` block (engine note, model
  family/language notes such as "Russian only, up to 25 s", setup component
  labels, `warn.nativeLanguageFallback`, provenance names) spread into all
  15 locale dictionaries; no hardcoded strings in components.
- **First-run guide** stays unchanged; native is reachable from the normal
  Model dropdown, and the setup dialog renders the native component plan
  generically.

## Error handling

- Missing native model → existing locale-agnostic name/size-aware download
  confirmation.
- Missing or `offline`-incapable Live Runtime → `needs_local_setup` response
  and the combined setup dialog (the ~81 MB livefix3 download).
- Unsupported explicit language → localized warning, decode without a hint
  (decision 6).
- Runtime failure, timeout, or buffer-cap overflow → one
  `NativeOfflineError` contract surfaced as the ordinary transcription error
  state; source audio stays available for Retry.
- Room diarization failure → existing plain-transcript preservation plus the
  persistent warning.

## Testing

- **pytest**: settings coupling (`native` forces live off, `local_engine`
  memory, streaming refusal), `resolve_post_stop_action`, `_create_engine`,
  `probe_cloud`, `NativeOfflineEngine` against a mocked client (language
  rules, GigaAM chunk offsets, segment conversion, scaled timeout),
  catalog/`validate_model` metadata, `_check_required_models_ready` and
  `get_local_setup_plan` for native Call vs Room.
- **Node**: option building and badges in `local-models.js`,
  `transcriptionModelLabel` native names, effective post-Stop choice, i18n
  key parity across locales.
- **Runtime smoke**: build `MeThemLiveRuntime`, `hello` advertises `offline`,
  load a Parakeet v2/v3 GGUF, run a short WAV through `offline_*`, compare
  text against the upstream `transcribe-cli` output for the same file.
- Test counts in `README.md` / `AGENTS.md` are updated in the same commit.

## Release, versioning, docs

- `APP_VERSION`: `0.1.0-alpha.196` → `0.1.0-alpha.197` (feature → prerelease
  counter per the repo policy), synchronized into `README.md` and
  `AGENTS.md`.
- `BuildLiveRuntime.cmd` builds CPU+Vulkan, prepares the zip and SHA-256
  index; `install_archive` and the end-to-end download path validate the
  artifact; publication under the immutable `live-runtime-v1` tag requires
  explicit user approval (same process as livefix2 on 2026-09-04).
- Existing livefix2 users are prompted to download livefix3 (~81 MB) on the
  next flow that needs the runtime; the app never silently downloads it.
- Docs updated in the same commit: `ARCHITECTURE.md` (engines table and the
  native offline path), `BACKEND.md` (protocol methods/capability, catalog,
  engine, settings), `FRONTEND.md` (dropdown groups, `local-models`,
  `native-feature.js`), `README.md`, `AGENTS.md`; `PLANS.md` already records
  the livefix3 decision and the deferred Local Runtime v4.

## Risks and mitigations

- **Upstream API drift** between `856d7c1` and the audited target → full
  wrapper audit before pinning; fallback is to keep `856d7c1` and add only
  the offline methods.
- **Long single-pass decode on a 4 GB GPU / CPU** → upstream 0.2.3 releases
  ggml scratch memory after each run; progress is indeterminate for the
  single Parakeet pass, which the stage panel already supports. If memory
  proves insufficient, the GigaAM chunking machinery is the fallback for
  Parakeet too.
- **GigaAM chunk quality** → simple VAD split in v1; minimum-span and
  merging rules are covered by engine tests.
- **Forced livefix3 re-download for existing native-engine users** → honest
  setup prompt with the exact size; the runtime is small and independently
  versioned.
