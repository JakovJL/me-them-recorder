"""Short-lived frequency weights for the conversation disc."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

# Three centres per octave, with 110, 220, 440, ... Hz on exact centres.
# The two end bands include energy beyond the centre range.
BANDS = 24
MAX_FRAMES = 2048


@lru_cache(maxsize=16)
def _layout(frames: int, rate: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cache only the window and bin geometry, never input samples."""
    window = np.hanning(frames)
    hz = np.fft.rfftfreq(frames * 2, 1.0 / rate)[1:]
    slots = np.clip(1 + 3 * np.log2(hz / 110.0), 0, BANDS - 1)
    left = slots.astype(np.intp)
    return window, left, slots - left


def meter_spectrum(samples: np.ndarray, sample_rate: int) -> list[int] | None:
    """Relative power in 24 log bands, quantized to bytes for the UI.

    Both capture paths supply mono int16. The FFT uses only this block,
    never retains its audio and cannot modify the recording.
    """
    try:
        block = samples[-MAX_FRAMES:]
        if len(block) < 32 or sample_rate <= 0:
            return None
        mono = block[:, 0] if block.ndim == 2 else block
        window, left, fraction = _layout(len(mono), int(sample_rate))
        signal = (mono - mono.mean()) * window
        power = np.abs(np.fft.rfft(signal, n=len(mono) * 2)[1:]) ** 2
        # Share each bin between adjacent centres. Gliding pitches move
        # continuously and a chord retains more than just its loudest note.
        bands = np.bincount(left, weights=power * (1 - fraction), minlength=BANDS)
        bands += np.bincount(left + 1, weights=power * fraction, minlength=BANDS + 1)[:BANDS]
        total = bands.sum()
        if not total > 0:
            return None
        return np.rint(bands * (255.0 / total)).astype(np.uint8).tolist()
    except Exception:  # noqa: BLE001 - a visual effect must never interrupt audio
        return None
