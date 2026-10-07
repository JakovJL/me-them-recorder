"""Shared raw-level silence gating for offline decoders.

Silence decisions must see RAW levels, never peak-normalized audio:
``robust_normalize`` adds up to +30 dB, which lifts a quiet room's noise
floor above the silence floor and the decoder then hallucinates fluent
speech across minutes where nobody spoke (the α.280 bug class).
Each engine gates on the raw signal first and normalizes only the audio
that survived the gate.

The floor is adaptive per track, clamped to ``[FLOOR_MIN_DB, FLOOR_ABS_DB]``
(−60…−50 dBFS): a quiet microphone whose real speech sits well below −50
must not have its speech gated away, so the floor drops toward the track's
own noise floor (20th-percentile window RMS + 10 dB headroom) — but never
below −60, and dense loud recordings keep the absolute −50. Verified on
live tracks: a silent observer's mic yields ~50 s of blip spans either way,
while a quiet talker recovers ~34% of its real speech (α.281).
"""
from __future__ import annotations

import numpy as np

SAMPLE_RATE = 16_000
SILENCE_WINDOW_SECONDS = 1.0
FLOOR_ABS_DB = -50.0
FLOOR_MIN_DB = -60.0
FLOOR_HEADROOM_DB = 10.0
MIN_SPAN_SECONDS = 0.5
# A fallback track (nothing clears the silence floor) is decoded only when
# its loudest tail clearly rises over the median level. Real speech, however
# quiet, peaks far above the noise floor; a flat profile is constant noise
# or digital silence, where a normalized decode only hallucinates.
QUIET_SPEECH_DYNAMIC_RANGE_DB = 15.0

SILENCE_FLOOR = 10.0 ** (FLOOR_ABS_DB / 20.0)


def window_rms_db(samples: np.ndarray) -> np.ndarray:
    """1-second window RMS levels in dBFS (raw, no normalization)."""
    window = max(1, int(SAMPLE_RATE * SILENCE_WINDOW_SECONDS))
    size = int(samples.size)
    count = size // window
    if count == 0:
        return np.zeros(0, dtype=np.float32)
    frames = samples[: count * window].reshape(count, window).astype(np.float32)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    tail = samples[count * window :].astype(np.float32)
    if tail.size:
        rms = np.append(rms, np.sqrt(np.mean(np.square(tail))))
    return 20.0 * np.log10(rms + 1e-12)


def adaptive_floor_db(levels_db: np.ndarray) -> float:
    """Track-adaptive silence floor within ``[FLOOR_MIN_DB, FLOOR_ABS_DB]``."""
    if levels_db.size == 0:
        return FLOOR_ABS_DB
    noise_db = float(np.percentile(levels_db, 20.0))
    return min(FLOOR_ABS_DB, max(FLOOR_MIN_DB, noise_db + FLOOR_HEADROOM_DB))


def split_silence_spans(samples: np.ndarray, max_seconds: float) -> list[tuple[int, int]]:
    """Split audio into speech runs no longer than ``max_seconds``.

    Silence-delimited runs are kept whole, so the split never cuts through a
    pause; a single run longer than the cap is hard-split. Runs are detected
    on raw levels against the track-adaptive floor (see module docstring).
    """
    if samples.size and samples.size < int(SAMPLE_RATE * MIN_SPAN_SECONDS):
        return [(0, int(samples.size))]
    window = max(1, int(SAMPLE_RATE * SILENCE_WINDOW_SECONDS))
    max_samples = max(1, int(SAMPLE_RATE * max_seconds))
    levels = window_rms_db(np.asarray(samples, dtype=np.float32))
    floor_db = adaptive_floor_db(levels)
    count = levels.size
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index in range(count):
        loud = levels[index] > floor_db
        if loud and start is None:
            start = index * window
        if not loud and start is not None:
            end = index * window
            if end - start >= int(SAMPLE_RATE * MIN_SPAN_SECONDS):
                runs.append((start, end))
            start = None
    if start is not None:
        end = min(samples.size, count * window)
        if end - start >= int(SAMPLE_RATE * MIN_SPAN_SECONDS):
            runs.append((start, end))
    if not runs:
        return []
    spans: list[tuple[int, int]] = []
    for run_start, run_end in runs:
        for offset in range(run_start, run_end, max_samples):
            spans.append((offset, min(run_end, offset + max_samples)))
    return spans


def flat_dynamics(samples: np.ndarray) -> bool:
    """Return True when the loudest tail barely rises over the median level."""
    data = np.abs(np.asarray(samples, dtype=np.float32))
    if data.size == 0:
        return True
    peak = float(np.percentile(data, 99.9))
    if peak < 1e-6:
        return True
    median = float(np.percentile(data, 50.0))
    dynamic_range_db = 20.0 * np.log10((peak + 1e-12) / (median + 1e-12))
    return dynamic_range_db < QUIET_SPEECH_DYNAMIC_RANGE_DB
