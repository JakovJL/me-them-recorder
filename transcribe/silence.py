"""Shared raw-level silence gating for file decoders and track preflight.

This module owns the raw-gate policy: the coarse whole-track preflight
(:func:`track_has_speech`) that Call/Online admission uses to skip a channel
before ASR, and the adaptive span/feed gate (:func:`split_silence_spans` /
:func:`prepare_speech_feed`) used by native/WhisperX/Nemotron file decoding.
The two rules stay
distinct — the preflight is purely absolute, the span gate adapts its floor
per track (see below) — but both live here so no caller carries its own
thresholds.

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

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from config import MODEL_SAMPLE_RATE as SAMPLE_RATE

if TYPE_CHECKING:
    from transcribe.types import Segment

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

# Coarse whole-track preflight (`track_has_speech`, Call/Online admission):
# a separate, purely absolute rule — no adaptive-floor substitution — that
# only decides whether a track deserves ASR at all.
TRACK_MIN_SPEECH_RATIO = 0.01   # >= 1% of 1-second windows above the floor
TRACK_MIN_SPEECH_SECONDS = 5.0  # ...or at least this much total speech

SILENCE_FLOOR = 10.0 ** (FLOOR_ABS_DB / 20.0)


def _window_rms(samples: np.ndarray) -> np.ndarray:
    """Raw 1-second window RMS values (linear, before any dB conversion).

    A partial trailing window counts as one more window; input shorter than
    one window yields an empty result.
    """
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
    return rms


def window_rms_db(samples: np.ndarray) -> np.ndarray:
    """1-second window RMS levels in dBFS (raw, no normalization)."""
    return 20.0 * np.log10(_window_rms(samples) + 1e-12)


def track_has_speech(path: Path) -> bool:
    """Coarse whole-track preflight: True when ``path`` has speech-like energy.

    The check runs on the raw signal (no peak normalization, which would
    amplify quiet room tone up to speech level) and counts 1-second windows
    whose RMS exceeds the absolute :data:`SILENCE_FLOOR`. Unlike the adaptive
    span gate below it never adapts the floor: it only decides whether a
    track deserves ASR at all. Unreadable files count as speech so the engine
    surfaces the real decode error instead of silently dropping a track, and
    a track shorter than one window is left to the ASR decision.
    """
    try:
        from audio.io import load_audio_mono

        samples = load_audio_mono(path, normalize=False)
    except Exception:
        return True
    if samples is None or samples.size == 0:
        return False
    levels = _window_rms(samples)
    if levels.size == 0:
        return True  # shorter than one window — leave the decision to ASR
    count = int(levels.size)
    speech_windows = int(np.count_nonzero(levels > SILENCE_FLOOR))
    return (
        speech_windows / count >= TRACK_MIN_SPEECH_RATIO
        or speech_windows >= TRACK_MIN_SPEECH_SECONDS
    )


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


# Guard against absurdly long unbroken runs in the concatenated feed.
MAX_SPAN_SECONDS = 3600.0
# A segment whose fed start and end straddle a removed silence gap must not
# absorb the gap's duration: cap its end just past its span (mirrors the
# streaming coordinator's commit-tail pad for delayed recognizer commits).
SPAN_TAIL_PAD_S = 1.5


def prepare_speech_feed(
    samples: np.ndarray,
    max_span_seconds: float = MAX_SPAN_SECONDS,
) -> tuple[np.ndarray, list[tuple[float, float, float]]] | None:
    """Gate a raw track and build the audio a decoder should hear.

    Returns ``(feed, span_map)`` where ``feed`` is the normalized
    concatenation of the speech spans and ``span_map`` maps feed seconds to
    true timeline seconds as contiguous ``(fed_start, true_start, true_end)``
    triples; decode timestamps mapped back through :func:`remap_segment`
    land on the true meeting timeline. Returns ``None`` when the track is
    flat silence/noise: nothing clears the floor and the loudest tail barely
    rises over the median, so a normalized decode could only hallucinate.
    """
    from audio.preprocess import robust_normalize

    raw = np.asarray(samples, dtype=np.float32)
    spans = split_silence_spans(raw, max_seconds=max_span_seconds)
    if not spans:
        if flat_dynamics(raw):
            return None
        # Real but very quiet speech: decode the whole track, normalized.
        spans = [(0, int(raw.size))]
    pieces = []
    span_map: list[tuple[float, float, float]] = []
    fed_seconds = 0.0
    for start, end in spans:
        piece = robust_normalize(raw[start:end])
        pieces.append(piece)
        true_start = start / SAMPLE_RATE
        true_end = end / SAMPLE_RATE
        span_map.append((fed_seconds, true_start, true_end))
        fed_seconds += piece.size / SAMPLE_RATE
    return np.concatenate(pieces) if len(pieces) > 1 else pieces[0], span_map


def map_fed_time(seconds: float, span_map: list[tuple[float, float, float]]) -> float:
    """Translate a feed-timeline position back to the true timeline."""
    for fed_start, true_start, true_end in span_map:
        if seconds <= fed_start + (true_end - true_start) + 1e-9:
            return min(true_start + max(0.0, seconds - fed_start), true_end)
    return span_map[-1][2]


def remap_segment(
    segment: "Segment", span_map: list[tuple[float, float, float]]
) -> "Segment":
    """Move a decoded segment from feed time onto the true timeline."""
    start = map_fed_time(segment.start, span_map)
    end = map_fed_time(segment.end, span_map)
    for fed_start, true_start, true_end in span_map:
        if fed_start <= segment.start <= fed_start + (true_end - true_start) + 1e-9:
            end = min(end, true_end + SPAN_TAIL_PAD_S)
            break
    segment.start = start
    segment.end = max(start, end)
    return segment
