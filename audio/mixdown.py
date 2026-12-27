"""One shareable file from a meeting's voice tracks.

A recording keeps the user and the other side in separate files, so the text
knows who spoke. Other people need one file with both voices. The tracks share
one timeline (every stream is written from the session start), so they are
brought to the same loudness and summed block by block: an hour-long meeting
never sits in memory, and the target appears only once it is complete.
"""
from __future__ import annotations

import contextlib
import math
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from storage import patiently

# Speech stays clear at this size and an hour fits into a 25 MB letter.
MP3_BITRATE = 48_000
_MP3_RATE = 24_000
_FULL_RATE = 48_000
# libsndfile maps 0…1 onto 160…8 kbit/s for this sample rate.
_MP3_LEVEL = (160_000 - MP3_BITRATE) / (160_000 - 8_000)

_BLOCK_SECONDS = 5.0
# Loudness to the ear, measured the way broadcasting does (ITU-R BS.1770):
# windows of 0.4 s, without silence and without what is 10 dB under the rest.
_TARGET_DB = -20.0
_SILENCE_DB = -70.0
_TENTHS = 4
# A knock or a key press puts nearly all of a window into one tenth of a
# second; a cough or a moved chair is far louder than the speech around it.
_KNOCK_SHARE = 0.75
_OUTBURST_DB = 10.0
# Listening through the tracks before mixing takes about this share of the time.
_LISTENING = 0.3
# A laptop microphone can be 25 dB quieter than the other side. A voice may be
# turned up that far only while its pauses stay silent.
_USUAL_GAIN_DB = 12.0
_MAX_GAIN_DB = 30.0
_PAUSE_DB = -55.0
# Quieter than this, or hardly louder than its own background: not a voice.
_FAINT_DB = -56.0
_QUIET_DB = -50.0
_CLEARLY_LOUDER_DB = 10.0
# Room for the MP3 encoder, whose peaks come out higher than they went in.
_PEAK = 0.7
_AHEAD_MS = 5
_FADE_MS = 80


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


def _ear_weights(rate: int, size: int) -> np.ndarray:
    """How much each frequency of a ``size``-sample FFT counts for the ear.

    The two filters of ITU-R BS.1770, which are defined at 48 kHz.
    """
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(size, 1.0 / rate) / 48_000)
    head = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z ** 2) / (
        1.0 - 1.69065929318241 * z + 0.73248077421585 * z ** 2)
    rumble = (1.0 - z) ** 2 / (1.0 - 1.99004745483398 * z + 0.99007225036621 * z ** 2)
    return np.abs(head * rumble) ** 2


def _voice_gain(path: Path, stop: threading.Event | None = None, heard: Callable[[float], None] | None = None) -> float:
    """How much to turn this voice up or down.

    The whole track is heard: someone who says three sentences in an hour is
    easily missed by samples. Pauses, knocks and outbursts are not the voice.
    A track without speech keeps its level instead of being turned into hiss.
    """
    import soundfile as sf

    tenths = [np.zeros(0)]
    with sf.SoundFile(str(path)) as audio:
        size = max(1, audio.samplerate // 10)
        weights = _ear_weights(audio.samplerate, size) * 2.0 / size ** 2
        for block in audio.blocks(blocksize=size * 200, dtype="float32", always_2d=True):
            if stop is not None and stop.is_set():
                raise MixCancelled()
            samples = _mono(block)
            samples = samples[: len(samples) // size * size].reshape(-1, size)
            power = np.zeros(len(samples))
            loud = np.abs(samples).max(axis=1, initial=0.0) > 1e-4
            spectrum = np.fft.rfft(samples[loud], axis=1)
            power[loud] = (spectrum.real ** 2 + spectrum.imag ** 2) @ weights
            tenths.append(power)
            if heard is not None:
                heard(audio.tell() / max(1, audio.frames))
    power = np.concatenate(tenths)
    power = np.maximum(power[: len(power) // _TENTHS * _TENTHS].reshape(-1, _TENTHS), 1e-12)
    if not len(power):
        return 1.0
    window = 10.0 * np.log10(power.mean(axis=1))
    knock = power.max(axis=1) > _KNOCK_SHARE * power.sum(axis=1)
    sounds = window[(window > _SILENCE_DB) & ~knock]
    if not len(sounds):
        return 1.0
    # The louder half is speech, the rest is breath, word ends and background.
    speech = sounds[sounds >= np.median(sounds)].mean()
    spoken = 10.0 ** (sounds[sounds < speech + _OUTBURST_DB] / 10.0)
    level = _db(spoken[spoken > spoken.mean() / 10.0].mean())
    pauses = float(np.percentile(window, 10))
    if level < _FAINT_DB or (level < _QUIET_DB and level - pauses < _CLEARLY_LOUDER_DB):
        return 1.0
    most = min(_MAX_GAIN_DB, max(_USUAL_GAIN_DB, _PAUSE_DB - pauses))
    return 10.0 ** (max(-_USUAL_GAIN_DB, min(most, _TARGET_DB - level)) / 20.0)


def _db(power: float) -> float:
    return 10.0 * math.log10(max(float(power), 1e-12))


class _Limiter:
    """Turns the volume down around a peak instead of cutting the peak off.

    A cut peak crackles and makes the MP3 encoder overshoot. Here the volume
    goes down a few milliseconds ahead and comes back after the peak, so a
    knock on the desk only makes itself quieter for a moment. The reduction is
    worked out per millisecond and drawn as a line between those points.
    """

    def __init__(self, rate: int) -> None:
        self._step = max(1, rate // 1000)
        self._ramp = np.arange(self._step, dtype=np.float32) / self._step
        self._held = np.zeros(0, dtype=np.float32)
        self._reduction = 0.0

    def push(self, samples: np.ndarray, *, last: bool = False) -> np.ndarray:
        """What is ready; the last milliseconds wait for what comes next."""
        samples = np.concatenate([self._held, samples])
        steps = len(samples) // self._step
        if last:
            size = len(samples)
            steps += size % self._step > 0
            samples = np.concatenate([samples, np.zeros(steps * self._step - size, dtype=np.float32)])
        ready = steps if last else max(0, steps - _AHEAD_MS)
        self._held = samples[ready * self._step:]
        if ready == 0:
            return samples[:0]
        peaks = np.abs(samples[: steps * self._step]).reshape(steps, self._step).max(axis=1)
        taken = samples[: ready * self._step]
        if self._reduction > 1e-4 or peaks.max() > _PEAK:
            line = self._line(1.0 - _PEAK / np.maximum(peaks, _PEAK), ready)
            taken = taken * (1.0 - (line[:-1, None] + np.diff(line)[:, None] * self._ramp).ravel())
        else:
            self._reduction = 0.0
        return taken[:size] if last else taken

    def _line(self, needed: np.ndarray, ready: int) -> np.ndarray:
        """The reduction at the edges of the first ``ready`` milliseconds."""
        wanted = needed.copy()
        for ahead in range(1, min(_AHEAD_MS, len(needed))):
            wanted[:-ahead] = np.maximum(wanted[:-ahead], needed[ahead:] * (1.0 - ahead / _AHEAD_MS))
        # Fading by a fixed share per millisecond is a straight line for the
        # logarithm, so "the strongest peak so far" is a running maximum.
        time = np.arange(len(wanted) + 1) / _FADE_MS
        with np.errstate(divide="ignore"):
            held = np.log(np.concatenate([[self._reduction], wanted])) + time
        reduction = np.exp(np.maximum.accumulate(held) - time)
        edges = np.maximum(reduction[:-1], reduction[1:])
        self._reduction = float(reduction[ready])
        return np.append(edges, reduction[-1])[: ready + 1].astype(np.float32)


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
        self._limiter = _Limiter(rate)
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
            block = self._limiter.push(block * self._gain, last=self._ended)
            self._pending = np.concatenate([self._pending, block])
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
    unfinished = target.with_name(target.name + ".part")
    voices: list[_Voice] = []
    stop = threading.Event()

    def check() -> None:
        if cancelled is not None and cancelled():
            stop.set()
            raise MixCancelled()

    def tell(share: float) -> None:
        if progress is not None:
            progress(min(1.0, share))

    try:
        total = max(1.0, tracks_duration(tracks) * spec.rate)
        block = int(spec.rate * _BLOCK_SECONDS)
        written = 0
        # Decoding is most of the work: every voice has its own thread, which
        # reads one block ahead while the previous one is being encoded.
        with ThreadPoolExecutor(max_workers=len(tracks)) as pool, sf.SoundFile(
            str(unfinished), mode="w", samplerate=spec.rate, channels=1,
            format=spec.container, subtype=spec.subtype, **spec.options,
        ) as output:
            check()
            heard = [0.0] * len(tracks)
            gains = [
                pool.submit(_voice_gain, path, stop, partial(heard.__setitem__, index))
                for index, path in enumerate(tracks)
            ]
            while wait(gains, timeout=0.2).not_done:
                check()
                tell(_LISTENING * min(heard))
            for path, gain in zip(tracks, gains):
                voices.append(_Voice(path, spec.rate, gain.result()))
            coming = [pool.submit(voice.take, block) for voice in voices]
            limiter = _Limiter(spec.rate)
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
                # The MP3 encoder crawls through numbers this close to zero.
                mixed[np.abs(mixed) < 1e-6] = 0.0
                output.write(limiter.push(mixed))
                written += length
                tell(_LISTENING + (1.0 - _LISTENING) * written / total)
            output.write(limiter.push(np.zeros(0, dtype=np.float32), last=True))
        patiently(partial(unfinished.replace, target))
    except sf.SoundFileError as exc:
        raise OSError(str(exc)) from exc
    finally:
        for voice in voices:
            voice.close()
        with contextlib.suppress(OSError):
            unfinished.unlink(missing_ok=True)
    return target
