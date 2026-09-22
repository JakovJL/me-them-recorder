from __future__ import annotations

import numpy as np

import audio.preprocess as preprocess_module
from audio.preprocess import (
    resample_linear,
    resample_quality,
    robust_normalize,
)


def test_resample_quality_returns_expected_float32_length():
    samples = np.zeros(48_000, dtype=np.float32)
    result = resample_quality(samples, 48_000, 16_000)

    assert result.dtype == np.float32
    assert result.ndim == 1
    assert abs(len(result) - 16_000) <= 1


def test_resample_quality_identity_returns_same_array():
    samples = np.arange(10, dtype=np.float32)

    assert resample_quality(samples, 16_000, 16_000) is samples


def test_resample_quality_handles_empty_and_invalid_rate():
    empty = np.zeros(0, dtype=np.float32)
    invalid = np.array([0.1, -0.2], dtype=np.float32)

    assert resample_quality(empty, 48_000, 16_000) is empty
    assert resample_quality(invalid, 0, 16_000) is invalid


def test_resample_quality_falls_back_when_soxr_is_missing(monkeypatch):
    real_import = __import__("builtins").__import__

    def import_without_soxr(name, *args, **kwargs):
        if name == "soxr":
            raise ImportError("test: soxr unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", import_without_soxr)
    monkeypatch.setattr(preprocess_module, "_soxr_missing_warned", False)
    samples = np.linspace(-1.0, 1.0, 100, dtype=np.float32)

    result = resample_quality(samples, 48_000, 16_000)

    np.testing.assert_array_equal(result, resample_linear(samples, 48_000, 16_000))


def test_linear_fallback_does_not_use_unsafe_stride_decimation(monkeypatch):
    real_import = __import__("builtins").__import__

    def import_without_soxr(name, *args, **kwargs):
        if name == "soxr":
            raise ImportError("test: soxr unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", import_without_soxr)
    monkeypatch.setattr(preprocess_module, "_soxr_missing_warned", False)
    sample_rate = 48_000
    time = np.arange(sample_rate, dtype=np.float32) / sample_rate
    signal = np.sin(2 * np.pi * 12_000 * time).astype(np.float32)

    fallback = resample_quality(signal, sample_rate, 16_000)
    stride = signal[::3]
    frequencies = np.fft.rfftfreq(len(fallback), 1 / 16_000)
    alias_band = (frequencies >= 3_500) & (frequencies <= 4_500)
    fallback_energy = np.sum(np.abs(np.fft.rfft(fallback)[alias_band]) ** 2)
    stride_energy = np.sum(np.abs(np.fft.rfft(stride)[alias_band]) ** 2)

    assert fallback_energy < stride_energy * 0.95


def test_resample_quality_suppresses_high_frequency_aliasing():
    sample_rate = 48_000
    time = np.arange(sample_rate, dtype=np.float32) / sample_rate
    signal = (
        0.2 * np.sin(2 * np.pi * 1_000 * time)
        # 12 kHz is above the 8 kHz target Nyquist limit and aliases to 4 kHz
        # under linear interpolation, while HQ soxr attenuates it.
        + 0.8 * np.sin(2 * np.pi * 12_000 * time)
    ).astype(np.float32)

    quality = resample_quality(signal, sample_rate, 16_000)
    linear = resample_linear(signal, sample_rate, 16_000)
    quality_spectrum = np.fft.rfft(quality)
    linear_spectrum = np.fft.rfft(linear)
    frequencies = np.fft.rfftfreq(len(quality), 1 / 16_000)
    high_band = (frequencies >= 3_500) & (frequencies <= 4_500)

    assert np.sum(np.abs(quality_spectrum[high_band]) ** 2) < (
        np.sum(np.abs(linear_spectrum[high_band]) ** 2) * 0.2
    )


def test_robust_normalize_does_not_amplify_single_click():
    samples = np.zeros(10_000, dtype=np.float32)
    samples[5_000] = 1.0
    samples[::200] += 0.001

    robust = robust_normalize(samples)
    # Peak normalization (the superseded strategy) would scale the isolated
    # click to the -3 dBFS target and drag the noise floor up with it.
    peak = samples * (10.0 ** (-3.0 / 20.0) / float(np.max(np.abs(samples))))

    body = np.delete(robust, 5_000)
    assert np.max(np.abs(body)) < 0.5
    assert np.max(np.abs(robust[np.arange(len(samples)) != 5_000])) < 0.1
    assert np.max(np.abs(peak)) > 0.7


def test_robust_normalize_silent_buffer_is_noop():
    samples = np.zeros(100, dtype=np.float32)

    result = robust_normalize(samples)

    np.testing.assert_array_equal(result, samples)


def test_robust_normalize_caps_gain_and_clips():
    quiet = np.array([1e-4, -1e-4], dtype=np.float32)
    result = robust_normalize(quiet)
    assert np.max(np.abs(result)) <= 0.1

    clipping_input = np.ones(100, dtype=np.float32) * 0.5
    clipped = robust_normalize(clipping_input)
    assert np.max(clipped) <= 1.0
    assert np.min(clipped) >= -1.0
