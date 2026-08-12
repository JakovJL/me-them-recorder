from __future__ import annotations

import json

import pytest

from tools.live_benchmark import (
    aggregate_results,
    load_manifest,
    percentile,
    word_error_rate,
)


def test_word_error_rate_and_percentile():
    assert word_error_rate("one two three", "one too three") == pytest.approx(1 / 3)
    assert word_error_rate("你好世界", "你好世界", "zh") == 0.0
    assert word_error_rate("你好世界", "你好世", "zh") == pytest.approx(1 / 4)
    assert word_error_rate("", "") == 0.0
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)


def test_manifest_rejects_audio_outside_its_directory(tmp_path):
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"wav")
    folder = tmp_path / "corpus"
    folder.mkdir()
    manifest = folder / "samples.jsonl"
    manifest.write_text(json.dumps({
        "audio": "../outside.wav",
        "reference": "hello",
        "language": "en",
        "mode": "call",
        "channel": "me",
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="escapes"):
        load_manifest(manifest)


def test_manifest_parses_valid_relative_audio(tmp_path):
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"wav")
    manifest = tmp_path / "samples.jsonl"
    manifest.write_text(json.dumps({
        "audio": "sample.wav",
        "reference": "hello",
        "language": "en",
        "mode": "call",
        "channel": "them",
    }), encoding="utf-8")

    sample = load_manifest(manifest)[0]
    assert sample.audio == audio.resolve()
    assert sample.channel == "them"


def test_aggregate_classifies_crashes_and_calculates_metrics():
    result = aggregate_results([
        {
            "status": "ok", "first_visible_seconds": 0.6,
            "rtf": 0.5, "wer": 0.1, "peak_rss_bytes": 100,
        },
        {
            "status": "ok", "first_visible_seconds": 1.0,
            "rtf": 0.7, "wer": 0.3, "peak_rss_bytes": 120,
        },
        {"status": "runtime_exit", "runtime_exit_status": 9},
    ])

    assert result["successful"] == 2
    assert result["crashes"] == 1
    assert result["failures"] == 1
    assert result["display_latency_p50_seconds"] == pytest.approx(0.8)
    assert result["display_latency_p95_seconds"] == pytest.approx(0.98)
    assert result["rtf_mean"] == pytest.approx(0.6)
    assert result["wer_mean"] == pytest.approx(0.2)
    assert result["peak_rss_bytes"] == 120
