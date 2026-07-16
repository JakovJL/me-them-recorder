# BACKEND.md — processing layer

Scope: `audio/`, `transcribe/`, `diarize/`, `analysis/`, `output.py`,
`credentials.py`, `logger.py`.

## Audio (`audio/`)
- `devices.py`: enumerates input + loopback devices (`list_input_devices`,
  `list_loopback_devices`). Raises `DeviceError` on failure.
- `capture.py`: `RecordingSession` — `start` / `pause` / `resume` / `stop`,
  holds mic + loopback streams, `elapsed()`, `streams()`. Capture is mono,
  48 kHz (`CAPTURE_SAMPLE_RATE`), resampled to 16 kHz (`MODEL_SAMPLE_RATE`)
  before inference. Each callback stores linear RMS metadata and the stream
  keeps a session peak for live health checks and final diagnostics. Per-block
  `Chunk` objects are slotted and do not duplicate device/sample-rate metadata
  already stored by `CapturedStream`; callback writes and live health reads use
  the same stream lock.
- `io.py`: `save_session(session, stem)` → `recordings/<stem>_me.wav` /
  `_them.wav` (Call) or a single wav (Room).
- `preprocess.py`: resampling utilities.
- Loopback uses **PyAudioWPatch** (WASAPI) — required for system-audio capture
  on Windows. `settings.json` key `loopback_auto` defaults to `true`; the
  current Windows default loopback is resolved again before each Call recording.
  Selecting a concrete endpoint sets it to `false` and preserves the existing
  `loopback_device` identity.
- The GUI health monitor marks a channel `missing` after 3 seconds without any
  callback block and `silent` after 15 seconds below -50 dBFS. These states are
  warnings only: recording, WAV persistence, and transcription continue. Final
  logs include device, block count, peak RMS, duration, and state.
- `gui.web_api` reports the total size/count of direct `recordings/*.wav`
  files against a 5 GiB warning threshold. `clear_recordings()` is blocked
  while recording/transcribing/analyzing/answering and deletes source WAVs only; transcript TXT/
  JSON files are never part of this cleanup.
- `settings.json` stores the validated `theme` value (`dark` or `light`); old
  files and invalid values safely fall back to `dark`.

## Transcription (`transcribe/`)
- `pipeline.py`: `transcribe_call` / `transcribe_room` orchestrate mode →
  engine. `transcribe_call` tags by channel; `transcribe_room` + pyannote
  (local: one pass via `WhisperXEngine.align_and_diarize`; groq: transcribe
  then `merge.merge` with pyannote turns). `_create_engine` is the factory.
- `whisperx_engine.py`: `WhisperXEngine` — local GPU inference, `int8_float16`
  compute type with VRAM-aware fallback.
- `groq_engine.py`: `GroqEngine` — **robust VAD-based chunking**: adaptive
  60-second RMS windows use a 99.5th-percentile ceiling so isolated clicks do
  not mask quiet speech. Nearby speech spans are grouped into continuous
  `GROQ_CHUNK_SECONDS` (600 s) windows; only a long span uses
  `GROQ_CHUNK_OVERLAP_SECONDS` (2). VAD frame energy is vectorized; plans keep
  zero-copy sample views and normalize one window at upload time instead of
  retaining normalized copies of the whole recording. Retries use
  `GROQ_MAX_RETRIES` (5), and seam duplicates are removed by `_dedupe_overlap`.
- `params.py`: `default_params(language)` — anti-hallucination thresholds.
- `fallback.py`: `probe_cloud(engine_key)` — readiness check (network/token).
- `types.py`: `Segment` dataclass (engine-agnostic transcript unit).
- `gui.web_api` admits only one transcription worker at a time. Its public
  state is `idle` / `running` / `ready` / `error`; failures release the lock,
  retain the source WAV for retry, and emit a persistent error state. Recording
  start and configuration changes are blocked while transcription is running.

## Meeting analysis (`analysis/`)
- `openrouter.py` implements the explicit, optional cloud step for a completed
  transcript. It extracts a concise summary, decisions, tasks/assignees,
  important questions, and chapters with source timestamps.
- The same module provides `answer_question`: grounded Q&A whose stable result
  is `{answer, not_found, evidence, model, requested_model, parts}`. Evidence
  contains a short transcript excerpt plus its speaker and timestamp; when the
  source does not support an answer, `not_found` is true and evidence is empty.
- The stable result shape is
  `{summary, decisions, tasks, questions, chapters, model, requested_model, parts}`.
  OpenRouter is asked for a strict JSON Schema; malformed or incomplete
  transport responses become `AnalysisError` instead of leaking into the UI.
- Long transcripts are split at `Segment` boundaries (24,000 characters per
  part), processed independently, then consolidated in a final request for
  both summaries and Q&A. Progress counts part requests and consolidation.
- Cost safety is enforced in both settings and the analyzer: the model must be
  `openrouter/free` (default) or end in `:free`. Requests always set
  `provider.require_parameters=true`. `provider.data_collection` is `deny` by
  default and changes to `allow` only when the user explicitly enables the
  `openrouter_allow_data_collection` setting. Invalid/non-boolean stored values
  are migrated back to the safe `false` default.
- Free providers that train on prompts can still be blocked by stricter
  account-wide OpenRouter privacy settings. A matching 404 is translated into
  an actionable message directing the user to both consent controls.
- OpenRouter transport retries are bounded to three attempts for rate limits,
  server failures, connection errors, and invalid response JSON. A response
  that arrives but contains malformed, empty, or unsupported structured model
  output is also retried up to three times; authentication, policy, and other
  permanent client errors are not retried. String and text-part message content
  are both normalized before schema validation.
- `OPENROUTER_API_KEY` lives in the git-ignored `.env`, alongside Groq/HF. Its
  verification uses `GET /api/v1/key` and never uploads a transcript.
- Analysis has its own `idle` / `running` / `ready` / `error` state but shares
  the processing admission lock with transcription and Q&A. Questions have the
  same state lifecycle and keep at most 50 runtime history entries; the last
  six exchanges provide follow-up context but are not treated as factual
  evidence. Neither cloud action starts
  automatically; starting a recording/transcription or remapping speakers
  clears stale analysis and Q&A history.

## Diarization (`diarize/`)
- `pyannote_diar.py`: `diarize(wav, max_speakers)` → turns; `DiarizationError`
  on failure (Room degrades to no-speaker-split).
- `merge.py`: `merge(segments, turns)` — fuses pyannote turns into `Segment`s
  by timeline overlap.
- `assign.py`: `assign_me_them` (first speaker = `me`), `apply_mapping`
  (manual remap), `first_speaker`.

## Output (`output.py`)
- `write_text` → `output/<stem>.txt`: `[HH:MM:SS] <speaker>: <text>`.
- `write_json` → `output/<stem>.json`: fixed schema
  `[{start, end, speaker, text, confidence}]`.
- `write_both` writes both, then (optionally, only after both succeed) deletes
  source WAVs (`delete_wav`). WAVs are never deleted on a write failure.
- `write_analysis` separately writes `<stem>.summary.md` for people and
  `<stem>.analysis.json` for integrations. Existing transcript schemas stay
  unchanged.

## Logging (`logger.py`)
- Rotating handler to `logs/app.log` (5 MB × 3). Use `logging.getLogger(__name__)`.
