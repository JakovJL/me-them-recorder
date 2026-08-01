"""Audio preprocessing: resample + mono + normalize before inference.

This is a distinct pipeline stage (plan item 3). Whisper and pyannote expect
16 kHz mono float32; we centralize that conversion here so capture and the
engines stay decoupled. Source installations use anti-aliased soxr resampling;
the immutable Local Runtime can fall back to numpy linear interpolation when
soxr is not bundled.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from config import MODEL_SAMPLE_RATE

log = logging.getLogger(__name__)
_soxr_missing_warned = False


@dataclass(frozen=True)
class AudioBuffer:
    """A normalized audio buffer.

    samples: float32 in [-1, 1], shape (n,) — always mono.
    sample_rate: integer Hz, always MODEL_SAMPLE_RATE after preprocess().
    """

    samples: np.ndarray
    sample_rate: int


def to_mono(samples: np.ndarray) -> np.ndarray:
    """Collapse (n, c) or (c, n) to (n,) by averaging channels.

    Soundfile gives (n, c) = (frames, channels). PyAudio/sounddevice callbacks
    usually give (frames, channels) too. We detect the channel axis as the
    smaller of the two dimensions when one of them is in {1,2}.
    """
    if samples.ndim == 1:
        return samples.astype(np.float32, copy=False)
    # Heuristic: if the last axis is small (<=2) treat samples as (frames, ch).
    if samples.shape[-1] <= 2:
        return samples.mean(axis=-1).astype(np.float32, copy=False)
    # Otherwise assume (ch, frames) and average the leading axis.
    return samples.mean(axis=0).astype(np.float32, copy=False)


def resample_linear(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample 1D float32 signal from src_sr to dst_sr via linear interp.

    Linear interpolation is adequate for down-sampling to 16 kHz because the
    source is already band-limited speech; for up-sampling it introduces some
    high-frequency error that VAD/Whisper tolerate well. For production we'd
    use a proper resampler (soxr/torchaudio), kept as a future option.
    """
    if src_sr == dst_sr:
        return samples
    if src_sr <= 0 or len(samples) == 0:
        return samples
    if src_sr % dst_sr == 0:
        return samples[:: src_sr // dst_sr].astype(np.float32, copy=False)
    n_out = int(round(len(samples) * dst_sr / src_sr))
    if n_out <= 1:
        return samples[:1].copy()
    idx_src = np.linspace(0, len(samples) - 1, n_out)
    idx_lo = np.floor(idx_src).astype(np.int64)
    idx_hi = np.clip(idx_lo + 1, 0, len(samples) - 1)
    frac = (idx_src - idx_lo).astype(np.float32)
    out = samples[idx_lo] * (1.0 - frac) + samples[idx_hi] * frac
    return out.astype(np.float32, copy=False)


def resample_quality(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample with soxr HQ, falling back to the legacy linear path.

    ``HQ`` provides anti-aliasing for inference downsampling without the extra
    cost of the highest soxr quality mode. The import stays lazy because the
    immutable ``cu121-v1`` Local Runtime does not contain soxr.
    """
    global _soxr_missing_warned

    if src_sr == dst_sr or src_sr <= 0 or len(samples) == 0:
        return samples

    data = np.asarray(samples, dtype=np.float32)
    try:
        import soxr  # type: ignore
    except ImportError:
        if not _soxr_missing_warned:
            log.warning("soxr unavailable; using linear interpolation fallback")
            _soxr_missing_warned = True
        return resample_linear(data, src_sr, dst_sr)

    return np.asarray(
        soxr.resample(data, src_sr, dst_sr, quality="HQ"),
        dtype=np.float32,
    ).reshape(-1)


def peak_normalize(samples: np.ndarray, target_dbfs: float = -3.0) -> np.ndarray:
    """Scale so the peak hits target_dbfs. Avoids clipping but keeps SNR.

    We normalize by peak (not RMS) so a single loud transient can't inflate
    the gain; this is conservative for speech which has high crest factor.
    No-op if the buffer is silent (avoids divide-by-zero).
    """
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak < 1e-6:
        return samples
    target = 10.0 ** (target_dbfs / 20.0)
    return (samples * (target / peak)).astype(np.float32, copy=False)


def robust_normalize(
    samples: np.ndarray,
    target_dbfs: float = -3.0,
    percentile: float = 99.9,
    max_gain_db: float = 30.0,
) -> np.ndarray:
    """Normalize while preventing isolated clicks from setting the gain."""
    data = np.asarray(samples, dtype=np.float32)
    if data.size == 0:
        return data
    reference = float(np.percentile(np.abs(data), percentile))
    if reference < 1e-6:
        return data
    target = 10.0 ** (target_dbfs / 20.0)
    max_gain = 10.0 ** (max_gain_db / 20.0)
    gain = min(target / reference, max_gain)
    return np.clip(data * gain, -1.0, 1.0).astype(np.float32, copy=False)


def preprocess(
    samples: np.ndarray,
    src_sr: int,
    target_sr: int = MODEL_SAMPLE_RATE,
    normalize: bool = True,
) -> AudioBuffer:
    """Full stage: to_mono -> quality resample -> optional robust normalize.

    Returns an AudioBuffer at target_sr mono float32, ready for Whisper/pyannote.
    """
    mono = to_mono(np.asarray(samples))
    resampled = resample_quality(mono, int(src_sr), int(target_sr))
    if normalize:
        resampled = robust_normalize(resampled)
    return AudioBuffer(samples=resampled, sample_rate=int(target_sr))
