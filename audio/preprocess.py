"""Audio preprocessing: resample + mono + normalize before inference.

This is a distinct pipeline stage (plan item 3). Whisper and pyannote expect
16 kHz mono float32; we centralize that conversion here so capture and the
engines stay decoupled. Resampling uses numpy linear interpolation, which is
fast and good enough for speech; torchaudio is an optional higher-quality
path that we avoid as a hard dependency here.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from config import MODEL_SAMPLE_RATE

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AudioBuffer:
    """A normalized audio buffer.

    samples: float32 in [-1, 1], shape (n,) — always mono.
    sample_rate: integer Hz, always MODEL_SAMPLE_RATE after preprocess().
    """

    samples: np.ndarray
    sample_rate: int

    @property
    def duration(self) -> float:
        return len(self.samples) / self.sample_rate if self.sample_rate else 0.0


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
    n_out = int(round(len(samples) * dst_sr / src_sr))
    if n_out <= 1:
        return samples[:1].copy()
    idx_src = np.linspace(0, len(samples) - 1, n_out)
    idx_lo = np.floor(idx_src).astype(np.int64)
    idx_hi = np.clip(idx_lo + 1, 0, len(samples) - 1)
    frac = (idx_src - idx_lo).astype(np.float32)
    out = samples[idx_lo] * (1.0 - frac) + samples[idx_hi] * frac
    return out.astype(np.float32, copy=False)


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


def preprocess(
    samples: np.ndarray,
    src_sr: int,
    target_sr: int = MODEL_SAMPLE_RATE,
    normalize: bool = True,
) -> AudioBuffer:
    """Full stage: to_mono -> resample -> (optional) peak normalize.

    Returns an AudioBuffer at target_sr mono float32, ready for Whisper/pyannote.
    """
    mono = to_mono(np.asarray(samples))
    resampled = resample_linear(mono, int(src_sr), int(target_sr))
    if normalize:
        resampled = peak_normalize(resampled)
    return AudioBuffer(samples=resampled, sample_rate=int(target_sr))
