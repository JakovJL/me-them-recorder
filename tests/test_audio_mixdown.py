"""One shareable file out of a meeting's two voice tracks (OUT-008)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from audio import mixdown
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


def _speech(seconds: float, rate: int = 16000, level: float = 0.1, seed: int = 0) -> np.ndarray:
    """Something with the rhythm of speech: phrases of syllables, silent pauses."""
    t = np.arange(int(rate * seconds)) / rate
    syllables = np.clip(np.sin(2 * np.pi * 3.1 * t + seed), 0, 1) ** 0.5 * (np.sin(2 * np.pi * t / 7 + seed) > -0.3)
    return (level * syllables * np.sin(2 * np.pi * (180 + 40 * seed) * t)).astype(np.float32)


def _gain_db(path: Path, samples: np.ndarray, rate: int = 16000) -> float:
    sf.write(str(path), samples, rate, subtype="FLOAT")
    return float(20 * np.log10(mixdown._voice_gain(path)))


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


@pytest.mark.parametrize("rate", [48000, 44100, 16000])
def test_loudness_follows_the_broadcast_standard(rate):
    # BS.1770: a 997 Hz tone gains 0.691 dB, treble about 4 dB, rumble is lost.
    decibels = 10 * np.log10(np.maximum(mixdown._ear_weights(rate, rate // 10), 1e-12))
    assert decibels[100] == pytest.approx(0.69, abs=0.02)
    assert decibels[700] == pytest.approx(4.0, abs=0.1)
    assert decibels[2] < -10 and decibels[0] < -100


def test_a_laptop_microphone_far_below_the_other_side_sounds_equally_loud(tmp_path):
    # Real meetings: the user 25 dB quieter, digital silence in the pauses.
    rate = 48000
    me, them = _speech(20, rate, 0.012, seed=1), _speech(20, rate, 0.22, seed=2)
    for name, samples in (("m_me.wav", me), ("m_them.wav", them)):
        sf.write(str(tmp_path / name), samples, rate, subtype="FLOAT")

    mix_tracks([tmp_path / "m_me.wav", tmp_path / "m_them.wav"], tmp_path / "both.wav", "wav")

    samples, _ = sf.read(str(tmp_path / "both.wav"), dtype="float32")
    loudness = [np.sqrt(np.mean(samples[(np.abs(own) > 0) & (np.abs(other) == 0)] ** 2)) for own, other in ((me, them), (them, me))]
    assert abs(20 * np.log10(loudness[0] / loudness[1])) < 1.5


def test_background_noise_limits_how_far_a_voice_is_turned_up(tmp_path):
    quiet = _speech(30, level=0.012)
    noise = np.random.default_rng(1).standard_normal(len(quiet)).astype(np.float32) * 0.003

    assert _gain_db(tmp_path / "clean.wav", quiet) > 18
    assert _gain_db(tmp_path / "noisy.wav", quiet + noise) == pytest.approx(12, abs=0.1)


def test_someone_who_speaks_once_in_a_long_meeting_is_heard(tmp_path):
    rate, phrase = 8000, _speech(6, 8000, 0.02)
    long = np.zeros(rate * 60 * 25, dtype=np.float32)
    long[rate * 797:rate * 797 + len(phrase)] = phrase

    assert _gain_db(tmp_path / "long.wav", long, rate) == pytest.approx(_gain_db(tmp_path / "phrase.wav", phrase, rate), abs=0.5)


def test_knocks_and_outbursts_are_not_the_voice(tmp_path):
    rate, voice = 16000, _speech(60, level=0.02)
    alone = _gain_db(tmp_path / "voice.wav", voice)
    noisy = voice.copy()
    knocks = np.zeros_like(voice)
    for second in range(1, 60):
        knocks[second * rate + 200:second * rate + 700] = 0.6  # 30 ms
    noisy = noisy + knocks * np.sin(2 * np.pi * 900 * np.arange(len(voice)) / rate).astype(np.float32)
    noisy[20 * rate:22 * rate] = 0.7 * np.sin(2 * np.pi * 500 * np.arange(2 * rate) / rate)  # a moved chair

    assert _gain_db(tmp_path / "noisy.wav", noisy) == pytest.approx(alone, abs=1.5)
    # Only key presses: nobody spoke, nothing to turn up.
    assert _gain_db(tmp_path / "keys.wav", (noisy - voice) * 0.05 * (np.abs(knocks) > 0)) == 0.0


def test_a_track_without_speech_does_not_turn_into_hiss(tmp_path):
    rate = 48000
    noise = np.random.default_rng(1).standard_normal(rate * 6).astype(np.float32) * 0.0008
    sf.write(str(tmp_path / "m_me.wav"), noise, rate, subtype="PCM_16")
    them = _tone(tmp_path / "m_them.wav", 1000, 6.0, rate, 0.1, gate=lambda t: t < 3)

    mix_tracks([tmp_path / "m_me.wav", them], tmp_path / "both.wav", "wav")

    samples, rate = sf.read(str(tmp_path / "both.wav"), dtype="float32")
    assert np.sqrt(np.mean(samples[4 * rate:5 * rate] ** 2)) < 0.0012


@pytest.mark.parametrize("audio_format", ["mp3", "wav"])
def test_loud_moments_never_go_over_full_scale(tmp_path, audio_format):
    # Quiet speech with hard knocks is turned up a lot, and MP3 adds its own peaks.
    rate, tracks = 48000, []
    for index in (1, 2):
        samples = _speech(12, rate, 0.02, seed=index)
        for second in range(1, 12):
            at = second * rate + index * 900
            samples[at:at + 1500] += np.random.default_rng(second).standard_normal(1500).astype(np.float32) * 0.4
        tracks.append(tmp_path / f"{index}.wav")
        sf.write(str(tracks[-1]), samples, rate, subtype="FLOAT")

    target = mix_tracks(tracks, tmp_path / f"both.{audio_format}", audio_format)

    samples, _ = sf.read(str(target), dtype="float32")
    assert 0.4 < np.max(np.abs(samples)) < 1.0


def _limited(samples: np.ndarray, *cuts: int, rate: int = 24000) -> np.ndarray:
    limiter = mixdown._Limiter(rate)
    pieces = [limiter.push(piece) for piece in np.split(samples, cuts)]
    return np.concatenate([*pieces, limiter.push(samples[:0], last=True)])


def test_a_peak_turns_the_volume_down_instead_of_being_cut(tmp_path):
    rate = 24000
    t = np.arange(rate * 2) / rate
    tone = (np.where((t > 0.8) & (t < 1.2), 2.0, 0.4) * np.sin(2 * np.pi * 500 * t)).astype(np.float32)

    limited = _limited(tone)

    assert len(limited) == len(tone) and np.max(np.abs(limited)) <= mixdown._PEAK + 1e-6
    loud = limited[int(0.9 * rate):int(1.1 * rate)]
    # A cut sine turns square, which is a strong third harmonic.
    assert _band(loud, rate, 1500) < 0.01 * _band(loud, rate, 500)
    # Down over the last milliseconds before the burst, not at once: no click.
    start = int(0.8 * rate)
    volume = [np.max(np.abs(limited[start - at:start - at + 48])) / 0.4 for at in (240, 72, 48)]
    assert volume[0] == pytest.approx(1.0, abs=0.01) and volume[0] > volume[1] > volume[2] > 0.4
    assert np.array_equal(limited[: int(0.79 * rate)], tone[: int(0.79 * rate)])
    assert np.allclose(limited[int(1.9 * rate):], tone[int(1.9 * rate):], atol=0.001)


def test_the_limiter_does_not_hear_where_blocks_begin():
    random = np.random.default_rng(3)
    sound = (random.standard_normal(30000) * np.repeat(random.choice([0.05, 0.1, 1.5], 60), 500)).astype(np.float32)

    whole = _limited(sound)

    assert np.max(np.abs(whole)) <= mixdown._PEAK + 1e-6
    for count in (1, 7, 60):
        cuts = np.sort(random.integers(0, len(sound), count))
        assert np.array_equal(_limited(sound, *cuts), whole)
    assert len(_limited(sound[:10])) == 10 and len(_limited(sound[:0])) == 0


def test_the_encoder_gets_real_zeros_instead_of_numbers_next_to_zero(tmp_path, monkeypatch):
    """Near-zeros make the MP3 encoder fourteen times slower."""
    path = tmp_path / "a.wav"
    sf.write(str(path), np.concatenate([_speech(3, 48000), np.full(48000 * 3, 1e-30, dtype=np.float32)]), 48000, subtype="FLOAT")
    written, write = [], sf.SoundFile.write
    monkeypatch.setattr(sf.SoundFile, "write", lambda self, data: (written.append(np.array(data)), write(self, data))[1])

    mix_tracks([path], tmp_path / "a.mp3", "mp3")

    samples = np.concatenate(written)
    assert len(samples) == 24000 * 6
    assert not np.any((samples != 0) & (np.abs(samples) < 1e-7))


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


def test_listening_through_a_long_recording_can_be_cancelled(tmp_path, tracks, monkeypatch):
    stopped = []

    def endless(path, stop, heard):
        heard(0.5)
        stopped.append(stop.wait(20))
        raise MixCancelled()

    monkeypatch.setattr(mixdown, "_voice_gain", endless)
    asked, seen = [], []

    with pytest.raises(MixCancelled):
        mix_tracks(tracks, tmp_path / "both.mp3", "mp3", progress=seen.append,
                   cancelled=lambda: asked.append(True) or len(asked) > 2)

    assert stopped == [True, True]
    assert seen == [pytest.approx(0.5 * mixdown._LISTENING)]
    assert not list(tmp_path.glob("both*"))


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
