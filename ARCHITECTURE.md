# ARCHITECTURE.md

How Me/Them Recorder turns audio into a `me/them` transcript.

## End-to-end pipeline

```
                 ┌──────────────── Record ────────────────┐
  mic ─────────► │ audio/capture.RecordingSession         │
  loopback ─────►│   start / pause / resume / stop        │
                 │ audio/io.save_session                  │
                 └────► recordings/<stem>_me.wav  ─┐
                        recordings/<stem>_them.wav ─┤
                                                    ▼
                 ┌────────────── Transcribe ──────────────┐
  _me.wav ──────►│ transcribe/pipeline.transcribe_call    │
  _them.wav ────►│   + engine (local | groq)              │
                 └────► list[Segment] (speaker = me/them) ─┐
                                                           │
  single wav ───► transcribe/pipeline.transcribe_room ────┤
                 │   + pyannote diarization (Room only)    │
                 └────► list[Segment] (raw SPEAKER_xx) ─────┤
                                                           ▼
                 ┌──────────── Assign / Output ────────────┐
  Room: diarize/assign.assign_me_them (or manual remap)    │
  output.write_both ─► output/<stem>.txt + .json           │
                 └─────────────────────────────────────────┘
```

## Core data model

`transcribe/types.Segment` is the single currency between stages:

```python
@dataclass
class Segment:
    start: float            # seconds from session t0
    end: float
    text: str
    speaker: Optional[str]  # None until diarization; one of me / them / unknown
    confidence: Optional[float]
```

Engines emit `Segment`s with `speaker = None`; diarization/assignment sets it.
Downstream code is engine-agnostic because everything normalizes to `Segment`.

## Two modes

| Mode | Input | Speaker split | Diarization |
|---|---|---|---|
| `call` | mic (`me`) + loopback (`them`) | By device channel — 100% accurate | Not needed |
| `room` | single mic | pyannote `SPEAKER_xx` → me/them | Required |

- **Call:** `transcribe_call` transcribes each WAV independently and tags by
  source channel. No diarization.
- **Room:** `transcribe_room` transcribes, then runs pyannote and
  `merge.merge` the turns into segments. Speakers stay as **raw** `SPEAKER_xx`
  / `unknown` labels — the caller applies `diarize/assign.assign_me_them`
  (first speaker on the timeline = `me`, rest = `them`). Raw labels are kept so
  the GUI's manual remap dialog can re-map from scratch (idempotent).

## Two engines

| Engine | Key | Notes |
|---|---|---|
| WhisperX (local) | `local` | GPU, offline; `align_and_diarize` does transcription + alignment + diarization in one pass |
| Groq API | `groq` | Cloud; audio leaves the machine; VAD-based chunking in `groq_engine.py` |

Both are created via `transcribe/pipeline._create_engine` and share the
`engine.transcribe(path, params, progress=...)` interface.

## Threading model (important)

`app.py` runs the CustomTkinter main loop. Transcription runs in a **daemon
worker thread** (`_start_transcription` → `worker()`). The worker never touches
Tk widgets; it posts events (`status` / `progress` / `error` / `done`) onto
`self._events`, which the main thread drains in `_drain_events` via
`root.after(POLL_MS=200)`.

A monotonic **generation token** (`self._gen`) guards against stale runs: each
`_start_transcription` bumps it (under `_gen_lock`) and snapshots the value into
the worker's `put` helper, so a superseded run cannot leak results into the UI.

Always snapshot Tk variables on the main thread before starting the worker —
Tk variables are not thread-safe.

## Known limitations

- **Clock drift:** mic and loopback are independent clocks; drift up to ~50 ms
  per hour, compensated via chunk timestamps (not perfect).
- **Bluetooth HFP:** hands-free headsets expose no loopback; the GUI warns.
- **Groq overlap:** 2 s chunk overlap; seam duplicates removed heuristically by
  `_dedupe_overlap` (not perfect).
- **No streaming/realtime:** recording and transcription are sequential.
