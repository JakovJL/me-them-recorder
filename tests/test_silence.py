from __future__ import annotations

import numpy as np

from transcribe.silence import (
    FLOOR_ABS_DB,
    FLOOR_MIN_DB,
    adaptive_floor_db,
    split_silence_spans,
    window_rms_db,
)


def _track(speech_db: float, noise_db: float, total_s: float = 60.0) -> np.ndarray:
    """Speech at [10 s, 20 s) over a constant noise floor."""
    samples = np.full(int(16000 * total_s), 10.0 ** (noise_db / 20.0), dtype=np.float32)
    start, end = int(16000 * 10), int(16000 * 20)
    samples[start:end] = 10.0 ** (speech_db / 20.0)
    return samples


def test_quiet_microphone_speech_survives_the_adaptive_floor():
    """A quiet talker's real speech (−55 dBFS) over a low noise floor is
    gated away by the absolute −50 floor but must survive the adaptive one
    (α.281: a live quiet-mic meeting lost a third of its real speech)."""
    samples = _track(speech_db=-55.0, noise_db=-75.0)
    spans = split_silence_spans(samples, max_seconds=120.0)
    covered = sum(e - s for s, e in spans) / 16000
    assert 9.0 <= covered <= 12.0, spans


def test_loud_dense_track_keeps_the_absolute_floor():
    """A dense loud recording (its 20th percentile sits on speech) must not
    loosen the gate: the floor stays at the absolute −50 dBFS."""
    samples = np.full(16000 * 60, 0.2, dtype=np.float32)  # every window loud
    levels = window_rms_db(samples)
    assert adaptive_floor_db(levels) == FLOOR_ABS_DB


def test_floor_never_drops_below_the_floor_min():
    """Even a near-digital-silence noise floor only lowers the floor to
    −60 dBFS: deeper adaptation would re-admit long noise stretches."""
    samples = _track(speech_db=-57.0, noise_db=-90.0)
    levels = window_rms_db(samples)
    assert adaptive_floor_db(levels) == FLOOR_MIN_DB
    # -57 dBFS speech clears the clamped -60 floor; -63 dBFS does not.
    spans = split_silence_spans(samples, max_seconds=120.0)
    assert 9.0 <= sum(e - s for s, e in spans) / 16000 <= 12.0
    quiet = _track(speech_db=-63.0, noise_db=-90.0)
    assert split_silence_spans(quiet, max_seconds=120.0) == []
