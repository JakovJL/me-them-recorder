"""One shareable file from a meeting's voice tracks.

A recording keeps the user and the other side in separate files, so the text
knows who spoke. Other people need one file with both voices. The tracks share
one timeline (every stream is written from the session start), so they are
brought to a similar loudness and summed block by block: an hour-long meeting
never sits in memory, and the target appears only once it is complete.
"""
from __future__ import annotations

import contextlib
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

# Speech stays clear at this size and an hour fits into a 25 MB letter.
MP3_BITRATE = 48_000
_MP3_RATE = 24_000
_FULL_RATE = 48_000
# libsndfile maps 0…1 onto 160…8 kbit/s for this sample rate.
_MP3_LEVEL = (160_000 - MP3_BITRATE) / (160_000 - 8_000)

_BLOCK_SECONDS = 5.0
# Loudness: the average of the spoken windows of each voice.
_TARGET_DBFS = -20.0
_MAX_GAIN_DB = 12.0
_SILENCE_DBFS = -50.0
_WINDOW_SECONDS = 0.4
_SAMPLE_SECONDS = 5.0
_MAX_SAMPLES = 120
_LIMIT_FROM = 0.8


@dataclass(frozen=True)
class MixFormat:
    suffix: str
    container: str
    subtype: str
    rate: int
    # Rough size for the share window before the file exists.
    bytes_per_second: float
    options: dict = field(default_factory=dict)


MIX_FORMATS = {
    "mp3": MixFormat(
        ".mp3", "MP3", "MPEG_LAYER_III", _MP3_RATE, MP3_BITRATE / 8,
        {"bitrate_mode": "CONSTANT", "compression_level": _MP3_LEVEL},
    ),
    "flac": MixFormat(".flac", "FLAC", "PCM_16", _FULL_RATE, _FULL_RATE * 2 * 0.55),
    "wav": MixFormat(".wav", "WAV", "PCM_16", _FULL_RATE, _FULL_RATE * 2),
}


class MixCancelled(Exception):
    """The caller no longer needs the file."""


def tracks_duration(tracks: Sequence[Path]) -> float:
    """Length of the longest readable track, in seconds."""
    import soundfile as sf

    longest = 0.0
    for path in tracks:
        with contextlib.suppress(OSError, RuntimeError):
            longest = max(longest, float(sf.info(str(path)).duration))
    return longest


def estimate_size(seconds: float, audio_format: str) -> int:
    return int(max(0.0, seconds) * MIX_FORMATS[audio_format].bytes_per_second)


def _mono(samples: np.ndarray) -> np.ndarray:
    return samples.mean(axis=1) if samples.ndim == 2 else samples


def _voice_gain(path: Path) -> float:
    """How much to turn this voice up or down.

    The level is read from up to ``_MAX_SAMPLES`` short pieces spread over the
    recording. Quiet windows do not count, so long pauses never make a voice
    louder, and a track without speech keeps its level instead of being turned
    into hiss.
    """
    import soundfile as sf

    powers: list[np.ndarray] = []
    with sf.SoundFile(str(path)) as audio:
        window = max(1, int(audio.samplerate * _WINDOW_SECONDS))
        piece = window * max(1, int(round(_SAMPLE_SECONDS / _WINDOW_SECONDS)))
        count = min(_MAX_SAMPLES, max(1, math.ceil(audio.frames / piece)))
        step = max(piece, audio.frames // count)
        for index in range(count):
            position = index * step
            if position >= audio.frames:
                break
            audio.seek(position)
            samples = _mono(audio.read(piece, dtype="float32", always_2d=True))
            usable = len(samples) // window * window
            if usable:
                powers.append((samples[:usable].reshape(-1, window) ** 2).mean(axis=1))
    if not powers:
        return 1.0
    power = np.concatenate(powers)
    spoken = power[power > 10.0 ** (_SILENCE_DBFS / 10.0)]
    if spoken.size == 0:
        return 1.0
    # Breaths and word ends 10 dB under the average are not the voice's level.
    spoken = spoken[spoken > spoken.mean() / 10.0]
    level = 10.0 * math.log10(float(spoken.mean()))
    gain = max(-_MAX_GAIN_DB, min(_MAX_GAIN_DB, _TARGET_DBFS - level))
    return 10.0 ** (gain / 20.0)


def _soft_limit(samples: np.ndarray) -> np.ndarray:
    """Round off the rare peaks where both voices are loud at once."""
    size = np.abs(samples)
    loud = size > _LIMIT_FROM
    if loud.any():
        room = 1.0 - _LIMIT_FROM
        samples[loud] = np.sign(samples[loud]) * (
            _LIMIT_FROM + room * np.tanh((size[loud] - _LIMIT_FROM) / room)
        )
    return samples


class _Voice:
    """One track read as mono blocks at the output rate."""

    def __init__(self, path: Path, rate: int, gain: float) -> None:
        import soundfile as sf

        self._audio = sf.SoundFile(str(path))
        self._gain = gain
        self._read = max(1, int(self._audio.samplerate * _BLOCK_SECONDS))
        self._resampler = None
        if self._audio.samplerate != rate:
            import soxr

            self._resampler = soxr.ResampleStream(
                self._audio.samplerate, rate, 1, dtype="float32", quality="HQ",
            )
        self._pending = np.zeros(0, dtype=np.float32)
        self._ended = False

    def take(self, frames: int) -> np.ndarray:
        """The next ``frames`` samples; fewer only at the end of the track."""
        while len(self._pending) < frames and not self._ended:
            block = _mono(self._audio.read(self._read, dtype="float32", always_2d=True))
            self._ended = len(block) < self._read
            if self._resampler is not None:
                block = self._resampler.resample_chunk(
                    np.ascontiguousarray(block, dtype=np.float32), last=self._ended,
                )
            self._pending = np.concatenate([self._pending, block * self._gain])
        taken, self._pending = self._pending[:frames], self._pending[frames:]
        return taken

    def close(self) -> None:
        self._audio.close()


def mix_tracks(
    tracks: Sequence[Path],
    target: Path,
    audio_format: str,
    *,
    progress: Callable[[float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    """Write ``tracks`` as one mono file at ``target``.

    ``progress`` receives 0…1. ``cancelled`` is asked between blocks; a
    cancelled or failed mix leaves no file and raises ``MixCancelled`` or
    ``OSError``.
    """
    import soundfile as sf

    spec = MIX_FORMATS[audio_format]
    if not tracks:
        raise OSError("no source audio")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    voices: list[_Voice] = []

    def check() -> None:
        if cancelled is not None and cancelled():
            raise MixCancelled()

    try:
        total = max(1.0, tracks_duration(tracks) * spec.rate)
        block = int(spec.rate * _BLOCK_SECONDS)
        written = 0
        # Decoding is most of the work: every voice has its own thread, which
        # reads one block ahead while the previous one is being encoded.
        with ThreadPoolExecutor(max_workers=len(tracks)) as pool, sf.SoundFile(
            str(partial), mode="w", samplerate=spec.rate, channels=1,
            format=spec.container, subtype=spec.subtype, **spec.options,
        ) as output:
            check()
            for path, gain in zip(tracks, list(pool.map(_voice_gain, tracks))):
                voices.append(_Voice(path, spec.rate, gain))
            coming = [pool.submit(voice.take, block) for voice in voices]
            while True:
                check()
                pieces = [piece.result() for piece in coming]
                length = max(len(piece) for piece in pieces)
                if length == 0:
                    break
                coming = [pool.submit(voice.take, block) for voice in voices]
                mixed = np.zeros(length, dtype=np.float32)
                for piece in pieces:
                    mixed[:len(piece)] += piece
                output.write(_soft_limit(mixed))
                written += length
                if progress is not None:
                    progress(min(1.0, written / total))
        partial.replace(target)
    except sf.SoundFileError as exc:
        raise OSError(str(exc)) from exc
    finally:
        for voice in voices:
            voice.close()
        with contextlib.suppress(OSError):
            partial.unlink(missing_ok=True)
    return target
