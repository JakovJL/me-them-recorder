# BACKEND.md — processing layer

Scope: `audio/`, `transcribe/`, `diarize/`, `output.py`, `logger.py`.

## Audio (`audio/`)
- `devices.py`: enumerates input + loopback devices (`list_input_devices`,
  `list_loopback_devices`), `check_loopback_compatible` (warns on Bluetooth
  HFP). Raises `DeviceError` on failure.
- `capture.py`: `RecordingSession` — `start` / `pause` / `resume` / `stop`,
  holds mic + loopback streams, `elapsed()`, `streams()`. Capture is mono,
  48 kHz (`CAPTURE_SAMPLE_RATE`), resampled to 16 kHz (`MODEL_SAMPLE_RATE`)
  before inference.
- `io.py`: `save_session(session, stem)` → `recordings/<stem>_me.wav` /
  `_them.wav` (Call) or a single wav (Room).
- `preprocess.py`: resampling utilities.
- Loopback uses **PyAudioWPatch** (WASAPI) — required for system-audio capture
  on Windows.

## Transcription (`transcribe/`)
- `pipeline.py`: `transcribe_call` / `transcribe_room` orchestrate mode →
  engine. `transcribe_call` tags by channel; `transcribe_room` + pyannote
  (local: one pass via `WhisperXEngine.align_and_diarize`; groq: transcribe
  then `merge.merge` with pyannote turns). `_create_engine` is the factory.
- `whisperx_engine.py`: `WhisperXEngine` — local GPU inference, `int8_float16`
  compute type with VRAM-aware fallback.
- `groq_engine.py`: `GroqEngine` — **VAD-based chunking**: `GROQ_CHUNK_SECONDS`
  (600 s), `GROQ_CHUNK_OVERLAP_SECONDS` (2), `GROQ_MAX_RETRIES` (5); seam
  duplicates removed by `_dedupe_overlap`. Chunking is speech-span based so a
  quiet channel isn't mis-timestamped.
- `params.py`: `default_params(language)` — anti-hallucination thresholds.
- `fallback.py`: `probe_cloud(engine_key)` — readiness check (network/token).
- `types.py`: `Segment` dataclass + `merge_segments_by_speaker` (coalesces
  consecutive same-speaker segments for display).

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

## Logging (`logger.py`)
- Rotating handler to `logs/app.log` (5 MB × 3). Use `logging.getLogger(__name__)`.
