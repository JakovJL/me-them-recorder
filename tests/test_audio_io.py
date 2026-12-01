from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from audio.capture import CapturedStream, Chunk
from audio.devices import DeviceInfo
from audio.io import (
    SessionSaveError,
    chunk_gap_seconds,
    collect_chunk_samples,
    find_recording_audio,
    load_audio_mono,
    save_session,
    save_stream_audio,
    source_audio_files,
)


def test_save_stream_restores_timeline_silence(tmp_path):
    device = DeviceInfo(
        index=1, name="mock", hostapi="mock", max_input_channels=1,
        max_output_channels=0, default_sample_rate=10.0,
    )
    stream = CapturedStream(
        label="them", device=device, sample_rate=10, channels=1, duration=2.0,
        chunks=[
            Chunk(0.0, 0.2, np.array([[100], [100]], dtype=np.int16)),
            Chunk(1.0, 1.2, np.array([[200], [200]], dtype=np.int16)),
        ],
    )
    path = save_stream_audio(stream, tmp_path / "timeline.wav", "wav")
    data, sample_rate = sf.read(str(path), dtype="int16", always_2d=True)

    assert sample_rate == 10
    assert len(data) == 20
    assert data[:2, 0].tolist() == [100, 100]
    assert np.all(data[2:10, 0] == 0)
    assert data[10:12, 0].tolist() == [200, 200]
    assert np.all(data[12:, 0] == 0)


@pytest.mark.parametrize(
    ("audio_format", "suffix", "container", "subtype"),
    [
        ("opus", ".opus", "OGG", "OPUS"),
        ("flac", ".flac", "FLAC", "PCM_16"),
        ("wav", ".wav", "WAV", "PCM_16"),
    ],
)
def test_save_session_writes_selected_source_format(
    tmp_path, audio_format, suffix, container, subtype,
):
    device = DeviceInfo(
        index=1, name="mock", hostapi="mock", max_input_channels=1,
        max_output_channels=0, default_sample_rate=48000.0,
    )
    samples = np.linspace(-1000, 1000, 4800, dtype=np.int16).reshape(-1, 1)
    stream = CapturedStream(
        label="me", device=device, sample_rate=48000, channels=1, duration=0.1,
        chunks=[Chunk(0.0, 0.1, samples)],
    )

    paths = save_session(
        [stream], "meeting", out_dir=tmp_path, audio_format=audio_format,
    )
    path = paths["me"]
    info = sf.info(str(path))

    assert path.suffix == suffix
    assert info.format == container
    assert info.subtype == subtype
    assert info.frames == 4800
    assert not path.with_name(path.name + ".part").exists()
    assert len(load_audio_mono(path)) == 1600


def test_load_audio_mono_default_keeps_raw_levels_and_normalize_is_opt_in(tmp_path):
    """The loader preserves the recorded levels unless normalize=True is
    asked for: silence gating must see the raw signal (normalizing first
    would lift a quiet room's noise floor above the speech floor)."""
    t = np.arange(4_800) / 48_000.0
    path = tmp_path / "tone.wav"
    sf.write(path, (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), 48_000)

    raw = load_audio_mono(path)
    normalized = load_audio_mono(path, normalize=True)

    assert raw.dtype == np.float32
    assert raw.ndim == 1
    assert len(raw) == 1_600
    assert 0.18 < float(np.max(np.abs(raw))) < 0.22
    assert 0.6 < float(np.max(np.abs(normalized))) < 0.8


def test_opus_resamples_44100_hz_capture_without_changing_duration(tmp_path):
    device = DeviceInfo(
        index=1, name="mock", hostapi="mock", max_input_channels=1,
        max_output_channels=0, default_sample_rate=44100.0,
    )
    stream = CapturedStream(
        label="me", device=device, sample_rate=44100, channels=1, duration=1.0,
        chunks=[Chunk(0.0, 1.0, np.zeros((44100, 1), dtype=np.int16))],
    )

    path = save_session(
        [stream], "meeting", out_dir=tmp_path, audio_format="opus",
    )["me"]
    info = sf.info(str(path))

    assert info.samplerate == 48000
    assert info.frames == 48000


def test_source_audio_discovery_supports_mixed_legacy_formats(tmp_path):
    wav = tmp_path / "old_me.wav"
    opus = tmp_path / "new_me.opus"
    flac = tmp_path / "new_them.flac"
    for path in (wav, opus, flac):
        path.write_bytes(b"audio")
    (tmp_path / "new_me.opus.part").write_bytes(b"partial")
    (tmp_path / "meeting.txt").write_text("keep", encoding="utf-8")

    assert set(source_audio_files(tmp_path)) == {wav, opus, flac}
    assert find_recording_audio(tmp_path, "old", "me") == wav
    assert find_recording_audio(tmp_path, "new", "them") == flac


def _bounded_stream(*, chunks: int, frames: int, sample_rate: int = 48_000):
    from conftest import captured_stream

    stream = captured_stream("me")
    stream.sample_rate = sample_rate
    stream.channels = 1
    stream.chunks = [
        Chunk(
            t_start=i * frames / sample_rate,
            t_end=(i + 1) * frames / sample_rate,
            samples=np.full((frames, 1), 1000 + i, dtype=np.int16),
        )
        for i in range(chunks)
    ]
    return stream


def test_collect_bounded_snapshots_only_whole_chunks_with_continuity():
    stream = _bounded_stream(chunks=20, frames=1024, sample_rate=48_000)
    # 20 x 1024 frames at 48 kHz ≈ 426 ms; a 320 ms bound is 15 360 frames.
    first, next_index = collect_chunk_samples(
        stream, 0, max_duration_s=0.32,
    )
    assert next_index == 15
    assert first.shape == (15 * 1024,)
    second, final_index = collect_chunk_samples(
        stream, next_index, max_duration_s=0.32,
    )
    assert final_index == 20
    assert second.shape == (5 * 1024,)
    # No missing or duplicated samples across the two interleaved drains:
    # chunk i is filled with (1000 + i), so the joined buffer must show each
    # chunk's marker exactly 1024 times in order.
    joined = np.concatenate([first, second])
    assert joined.shape == (20 * 1024,)
    for index in range(20):
        window = joined[index * 1024:(index + 1) * 1024]
        assert np.all(window == 1000 + index)


def test_collect_bounded_consumes_oversized_callback_whole():
    stream = _bounded_stream(chunks=1, frames=48_000, sample_rate=48_000)
    samples, next_index = collect_chunk_samples(
        stream, 0, max_duration_s=0.32,
    )
    # One oversized callback (1 s) exceeds the 320 ms bound but must still be
    # consumed whole — audio is never sliced or discarded.
    assert next_index == 1
    assert samples.shape == (48_000,)


def test_collect_bounded_stops_before_capture_gap():
    """A bounded slice never spans a capture gap (BUG-098); the next slice
    starts at the re-anchored chunk."""
    stream = _bounded_stream(chunks=6, frames=1024, sample_rate=48_000)
    shift = 2.0
    for chunk in stream.chunks[3:]:
        chunk.t_start += shift
        chunk.t_end += shift

    first, next_index = collect_chunk_samples(stream, 0, max_duration_s=0.32)
    assert next_index == 3
    assert first.shape == (3 * 1024,)
    assert chunk_gap_seconds(stream.chunks[2], stream.chunks[3]) == pytest.approx(shift)
    assert chunk_gap_seconds(stream.chunks[0], stream.chunks[1]) == 0.0
    second, final_index = collect_chunk_samples(stream, next_index, max_duration_s=0.32)
    assert final_index == 6
    assert np.all(second[:1024] == 1003)


def test_collect_unbounded_default_drains_everything():
    stream = _bounded_stream(chunks=4, frames=480, sample_rate=48_000)
    samples, next_index = collect_chunk_samples(stream, 0)
    assert next_index == 4
    assert samples.shape == (4 * 480,)


def test_save_session_preserves_completed_track_when_later_track_fails(
    monkeypatch, tmp_path,
):
    import audio.io as audio_io

    def save(stream, path, audio_format):
        if stream.label == "them":
            raise OSError("disk full")
        path.write_bytes(b"audio")
        return path

    monkeypatch.setattr(audio_io, "save_stream_audio", save)
    streams = [SimpleNamespace(label="me"), SimpleNamespace(label="them")]

    with pytest.raises(SessionSaveError, match="disk full") as caught:
        save_session(
            streams, "meeting", out_dir=tmp_path, audio_format="opus",
        )

    me_path = tmp_path / "meeting_me.opus"
    assert me_path.exists()
    assert caught.value.completed_paths == {"me": me_path}
    assert caught.value.failed_label == "them"
    assert isinstance(caught.value.__cause__, OSError)
