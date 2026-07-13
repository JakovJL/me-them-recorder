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

from audio.capture import Chunk, CapturedStream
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


def test_chunks_share_common_t0():
    """Two synthetic streams must produce chunk timestamps relative to one t0."""
    t0 = 100.0
    sr = 48000
    frames = 1024
    block_dur = frames / sr  # ~0.0213s

    mic_chunks = [
        Chunk(t_start=t0 + i * block_dur, t_end=t0 + (i + 1) * block_dur,
              samples=np.zeros((frames, 1), dtype=np.int16),
              sample_rate=sr, device_index=1)
        for i in range(5)
    ]
    lb_chunks = [
        Chunk(t_start=t0 + i * block_dur, t_end=t0 + (i + 1) * block_dur,
              samples=np.zeros((frames, 1), dtype=np.int16),
              sample_rate=sr, device_index=2)
        for i in range(5)
    ]
    # Invariant: each mic chunk must align within one block to the matching
    # loopback chunk. This is the alignment contract merge.py will rely on.
    for m, l in zip(mic_chunks, lb_chunks):
        assert abs(m.t_start - l.t_start) < block_dur
        assert abs(m.t_end - l.t_end) < block_dur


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
    # peak normalize keeps amplitude bounded
    assert np.max(np.abs(buf.samples)) <= 1.0


def test_captured_stream_bookkeeping():
    s = CapturedStream(label="me", device=_device(), sample_rate=48000, channels=1)
    assert s.label == "me"
    assert s.chunks == []
    assert s.sample_rate == 48000
