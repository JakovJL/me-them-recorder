"""Smoke tests for capture timeline / preprocess (no real audio hardware).

These validate the invariants the rest of the pipeline relies on:

- Chunks are timestamped relative to a shared t0 (plan item 1).
- to_mono / resample_linear produce the expected shapes and rates.
- preprocess() yields 16 kHz mono float32.

They do NOT exercise PortAudio; CaptureStream.open() needs a live device and
is covered by a manual integration check, not the unit suite.
"""
from __future__ import annotations

import numpy as np
import pytest

from audio.capture import (
    CaptureError,
    PyAudioLoopbackCaptureStream,
    RecordingSession,
    SessionState,
)
from audio import devices
from audio.preprocess import preprocess, resample_linear, to_mono
from config import MODEL_SAMPLE_RATE


def _device(idx: int = 0, loopback: bool = False) -> devices.DeviceInfo:
    return devices.DeviceInfo(
        index=idx,
        name="mock",
        hostapi="mock",
        max_input_channels=1,
        max_output_channels=0 if not loopback else 2,
        default_sample_rate=48000.0,
        is_loopback=loopback,
    )


def test_chunks_share_common_t0(monkeypatch):
    """Two streams opened on one session produce chunks on a shared timeline."""
    mic_dev = _device(idx=1)
    lb_dev = devices.DeviceInfo(
        index=2, name="Stereo Mix", hostapi="WASAPI",
        max_input_channels=2, max_output_channels=0,
        default_sample_rate=48000.0, is_loopback=True,
    )
    session = RecordingSession(mic_dev, lb_dev)
    session.state = SessionState.RECORDING
    session.t0 = 100.0
    session.mic._active = True
    session.loopback._active = True

    samples = np.ones((480, 1), dtype=np.int16)
    block_dur = 480 / session.mic.sample_rate

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 100.5)
    session.mic._record_samples(samples, 480)
    session.loopback._record_samples(samples, 480)

    mic_first = session.mic.stream.chunks[0]
    lb_first = session.loopback.stream.chunks[0]
    assert mic_first.t_start == pytest.approx(lb_first.t_start)
    assert mic_first.t_end == pytest.approx(lb_first.t_end)
    assert mic_first.t_end - mic_first.t_start == pytest.approx(block_dur)

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 101.0)
    session.mic._record_samples(samples, 480)
    session.loopback._record_samples(samples, 480)

    mic_second = session.mic.stream.chunks[1]
    lb_second = session.loopback.stream.chunks[1]
    assert mic_second.t_start == pytest.approx(mic_first.t_end)
    assert lb_second.t_start == pytest.approx(lb_first.t_end)
    assert mic_second.t_start == pytest.approx(lb_second.t_start)


def test_to_mono_collapses_stereo():
    stereo = np.array([[1, -1], [2, -2], [3, -3]], dtype=np.float32)
    mono = to_mono(stereo)
    assert mono.shape == (3,)
    assert np.allclose(mono, 0.0)


def test_to_mono_passes_through_mono():
    mono_in = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    assert np.array_equal(to_mono(mono_in), mono_in)


def test_resample_halves_length():
    sr_in, sr_out = 48000, 24000
    samples = np.linspace(-1, 1, 4800, dtype=np.float32)
    out = resample_linear(samples, sr_in, sr_out)
    assert len(out) == 2400
    assert out.dtype == np.float32


def test_resample_identity_when_same_rate():
    samples = np.arange(100, dtype=np.float32)
    out = resample_linear(samples, 16000, 16000)
    assert np.array_equal(out, samples)


def test_preprocess_yields_16k_mono():
    # 1 second of stereo 48k noise
    sr = 48000
    stereo = np.random.randn(sr, 2).astype(np.float32) * 0.1
    buf = preprocess(stereo, sr)
    assert buf.sample_rate == MODEL_SAMPLE_RATE
    assert buf.samples.ndim == 1
    assert len(buf.samples) == MODEL_SAMPLE_RATE
    # robust normalization keeps amplitude bounded
    assert np.max(np.abs(buf.samples)) <= 1.0


def test_session_uses_pyaudiowpatch_for_native_loopback():
    mic = _device(idx=1)
    loopback = devices.DeviceInfo(
        index=16, name="Speakers [Loopback]", hostapi="PyAudioWPatch",
        max_input_channels=2, max_output_channels=0,
        default_sample_rate=48000.0, is_loopback=True,
    )
    session = RecordingSession(mic, loopback)
    assert isinstance(session.loopback, PyAudioLoopbackCaptureStream)


def test_default_loopback_is_ordered_first():
    speaker = _device(idx=16, loopback=True)
    headphone = _device(idx=17, loopback=True)
    ordered = devices._prefer_default_loopback([speaker, headphone], default_index=17)
    assert [device.index for device in ordered] == [17, 16]


def test_output_only_sounddevice_endpoint_is_rejected():
    mic = _device(idx=1)
    unusable = devices.DeviceInfo(
        index=12, name="Speakers", hostapi="WASAPI",
        max_input_channels=0, max_output_channels=2,
        default_sample_rate=48000.0, is_loopback=True,
    )
    with pytest.raises(CaptureError, match="PyAudioWPatch"):
        RecordingSession(mic, unusable)


def test_pyaudio_callback_downmixes_stereo():
    mic = _device(idx=1)
    loopback = devices.DeviceInfo(
        index=16, name="Speakers [Loopback]", hostapi="PyAudioWPatch",
        max_input_channels=2, max_output_channels=0,
        default_sample_rate=48000.0, is_loopback=True,
    )
    session = RecordingSession(mic, loopback)
    stream = session.loopback
    assert isinstance(stream, PyAudioLoopbackCaptureStream)
    session.state = SessionState.RECORDING
    session.t0 = 0.0
    stream._active = True
    stereo = np.array([[100, 300], [-100, -300]], dtype=np.int16)
    stream._pa_callback(stereo.tobytes(), 2, None, None)
    assert len(stream.stream.chunks) == 1
    assert stream.stream.chunks[0].samples[:, 0].tolist() == [200, -200]
    assert stream.stream.chunks[0].rms == pytest.approx(200 / 32768)
    assert stream.stream.peak_rms == pytest.approx(200 / 32768)


def test_pause_time_is_removed_from_session_timeline(monkeypatch):
    session = RecordingSession(_device(idx=1), None)
    session.state = SessionState.RECORDING
    session.t0 = 100.0

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 120.0)
    session.pause()
    assert session.elapsed() == 20.0

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 125.0)
    assert session.elapsed() == 20.0
    session.resume()

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 130.0)
    assert session.elapsed() == 25.0


def test_callback_jitter_does_not_create_audio_gaps(monkeypatch):
    session = RecordingSession(_device(idx=1), None)
    session.state = SessionState.RECORDING
    session.t0 = 100.0
    stream = session.mic
    stream._active = True
    samples = np.ones((2, 1), dtype=np.int16)

    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 100.02)
    stream._record_samples(samples, 2)
    # The callback is delayed substantially, but its samples still follow
    # the previous hardware buffer without an invented silent interval.
    monkeypatch.setattr("audio.capture.time.monotonic", lambda: 100.20)
    stream._record_samples(samples, 2)

    first, second = stream.stream.chunks
    assert second.t_start == pytest.approx(first.t_end)
    assert second.t_end - second.t_start == pytest.approx(2 / stream.sample_rate)


def test_pyaudio_initialization_error_is_wrapped(monkeypatch):
    class BrokenPyAudioModule:
        @staticmethod
        def PyAudio():
            raise OSError("backend unavailable")

    monkeypatch.setitem(__import__("sys").modules, "pyaudiowpatch", BrokenPyAudioModule())
    with pytest.raises(devices.DeviceError, match="инициализировать PyAudioWPatch"):
        devices._pyaudiowpatch_loopback_devices()


def test_pyaudiowpatch_enumeration_skips_junk_and_prefers_the_default(monkeypatch):
    class FakePa:
        def __init__(self):
            self.terminated = False

        def get_default_wasapi_loopback(self):
            return {"index": 17}

        def get_loopback_device_info_generator(self):
            return iter([
                {
                    "index": 16, "name": "Speakers", "maxInputChannels": 2,
                    "maxOutputChannels": 0, "defaultSampleRate": 48000.0,
                },
                "junk",
                {"name": "no index"},
                {
                    "index": 17, "name": "Headphones", "maxInputChannels": 2,
                    "defaultSampleRate": 44100.0,
                },
            ])

        def terminate(self):
            self.terminated = True

    fake_pa = FakePa()

    class FakePyAudioModule:
        @staticmethod
        def PyAudio():
            return fake_pa

    monkeypatch.setitem(__import__("sys").modules, "pyaudiowpatch", FakePyAudioModule())

    found = devices._pyaudiowpatch_loopback_devices()

    assert [device.index for device in found] == [17, 16]
    assert all(
        device.hostapi == "PyAudioWPatch" and device.is_loopback
        for device in found
    )
    assert found[0].default_sample_rate == 44100.0
    assert fake_pa.terminated is True


def test_loopback_falls_back_to_stereo_mix_without_pyaudiowpatch(monkeypatch):
    monkeypatch.setattr(devices, "_pyaudiowpatch_loopback_devices", lambda: [])
    monkeypatch.setattr(
        devices,
        "list_input_devices",
        lambda: [
            devices.DeviceInfo(
                index=3, name="Microphone (USB)", hostapi="MME",
                max_input_channels=1, max_output_channels=0,
                default_sample_rate=44100.0,
            ),
            devices.DeviceInfo(
                index=7, name="Stereo Mix (Realtek)", hostapi="MME",
                max_input_channels=2, max_output_channels=0,
                default_sample_rate=48000.0,
            ),
        ],
    )

    found = devices.list_loopback_devices()

    assert [device.name for device in found] == ["Stereo Mix (Realtek)"]
    assert found[0].index == 7
    assert found[0].is_loopback is True
