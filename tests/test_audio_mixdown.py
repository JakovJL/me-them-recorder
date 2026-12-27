"""One shareable file out of a meeting's two voice tracks (OUT-008)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from audio.mixdown import (
    MIX_FORMATS, MP3_BITRATE, MixCancelled, estimate_size, mix_tracks, tracks_duration,
)


def _tone(path: Path, hertz: float, seconds: float, rate: int, level: float, *, gate=None, **options) -> Path:
    t = np.arange(int(rate * seconds)) / rate
    samples = level * np.sin(2 * np.pi * hertz * t)
    if gate is not None:
        samples = samples * gate(t)
    sf.write(str(path), samples.astype(np.float32), rate, **options)
    return path


def _band(samples: np.ndarray, rate: int, hertz: float) -> float:
    """Amplitude of one frequency in ``samples``."""
    t = np.arange(len(samples)) / rate
    return 2 * abs(np.mean(samples * np.exp(-2j * np.pi * hertz * t)))


@pytest.fixture()
def tracks(tmp_path):
    # Different devices: other sample rates, lengths and levels.
    return [
        _tone(tmp_path / "m_me.wav", 440, 6.0, 44100, 0.03, subtype="PCM_16"),
        _tone(tmp_path / "m_them.flac", 1000, 9.0, 48000, 0.30),
    ]


@pytest.mark.parametrize("audio_format", ["mp3", "flac", "wav"])
def test_both_voices_sound_in_one_file(tmp_path, tracks, audio_format):
    target = tmp_path / f"both{MIX_FORMATS[audio_format].suffix}"
    seen = []

    mix_tracks(tracks, target, audio_format, progress=seen.append)

    samples, rate = sf.read(str(target), dtype="float32")
    assert samples.ndim == 1
    assert len(samples) / rate == pytest.approx(9.0, abs=0.1)
    middle = samples[rate:5 * rate]
    assert _band(middle, rate, 440) > 0.05
    assert _band(middle, rate, 1000) > 0.05
    # The shorter track ends; the longer one goes on to its own end.
    tail = samples[int(7 * rate):int(8.5 * rate)]
    assert _band(tail, rate, 440) < 0.01 < _band(tail, rate, 1000)
    assert seen == sorted(seen) and seen[-1] == pytest.approx(1.0, abs=0.02)
    assert not list(tmp_path.glob("*.part"))


def test_a_quiet_microphone_is_brought_up_to_the_other_side(tmp_path, tracks):
    target = tmp_path / "both.wav"

    mix_tracks(tracks, target, "wav")

    samples, rate = sf.read(str(target), dtype="float32")
    middle = samples[rate:5 * rate]
    difference = 20 * np.log10(_band(middle, rate, 1000) / _band(middle, rate, 440))
    # The tracks were recorded 20 dB apart.
    assert abs(difference) < 6


def test_a_track_without_speech_does_not_turn_into_hiss(tmp_path):
    rate = 48000
    noise = np.random.default_rng(1).standard_normal(rate * 6).astype(np.float32) * 0.0008
    sf.write(str(tmp_path / "m_me.wav"), noise, rate, subtype="PCM_16")
    them = _tone(tmp_path / "m_them.wav", 1000, 6.0, rate, 0.1, gate=lambda t: t < 3)

    mix_tracks([tmp_path / "m_me.wav", them], tmp_path / "both.wav", "wav")

    samples, rate = sf.read(str(tmp_path / "both.wav"), dtype="float32")
    assert np.sqrt(np.mean(samples[4 * rate:5 * rate] ** 2)) < 0.0012


def test_loud_voices_at_once_never_clip(tmp_path):
    a = _tone(tmp_path / "a.wav", 300, 4.0, 48000, 0.95)
    b = _tone(tmp_path / "b.wav", 310, 4.0, 48000, 0.95)

    mix_tracks([a, b], tmp_path / "both.wav", "wav")

    samples, _ = sf.read(str(tmp_path / "both.wav"), dtype="float32")
    assert np.max(np.abs(samples)) < 0.999


def test_an_hour_of_mp3_fits_into_a_letter(tmp_path):
    seconds = 40.0
    voice = _tone(tmp_path / "a.wav", 200, seconds, 48000, 0.2, gate=lambda t: np.sin(6 * t) > 0)

    target = mix_tracks([voice], tmp_path / "one.mp3", "mp3")

    bitrate = target.stat().st_size * 8 / seconds
    assert bitrate == pytest.approx(MP3_BITRATE, rel=0.03)
    assert estimate_size(3600, "mp3") < 25_000_000


def test_a_cancelled_mix_leaves_nothing_behind(tmp_path, tracks):
    target = tmp_path / "both.mp3"
    asked = []

    def cancelled() -> bool:
        asked.append(True)
        return len(asked) > 3

    with pytest.raises(MixCancelled):
        mix_tracks(tracks, target, "mp3", cancelled=cancelled)

    assert not target.exists()
    assert not list(tmp_path.glob("*.part"))


def test_a_failed_mix_keeps_the_file_that_was_there(tmp_path):
    target = tmp_path / "both.mp3"
    target.write_bytes(b"earlier")
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"not audio")

    with pytest.raises(OSError):
        mix_tracks([broken], target, "mp3")
    with pytest.raises(OSError):
        mix_tracks([], target, "mp3")

    assert target.read_bytes() == b"earlier"
    assert not list(tmp_path.glob("*.part"))


def test_duration_is_the_longest_track_and_ignores_broken_ones(tmp_path, tracks):
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"not audio")

    assert tracks_duration([*tracks, broken]) == pytest.approx(9.0, abs=0.01)
    assert tracks_duration([]) == 0.0
