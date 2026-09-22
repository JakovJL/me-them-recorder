from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from audio.capture import CapturedStream, Chunk
from audio.devices import DeviceInfo
from audio.io import (
    SessionSaveError,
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
