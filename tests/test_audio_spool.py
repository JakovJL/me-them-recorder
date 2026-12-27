from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from audio.capture import CaptureError, CapturedStream, RecordingSession
from audio.devices import DeviceInfo
from audio.io import collect_chunk_samples, save_session
from audio.rust_capture import resolve_endpoint, selected_session_class
from audio.spool import SpoolChunks, open_recovery


def make_spool(directory: Path, blocks=None, *, label="me") -> Path:
    directory.mkdir(exist_ok=True)
    if blocks is None:
        blocks = [(0.0, np.full(480, 123, dtype=np.int16)),
                  (1.0, np.full(480, -456, dtype=np.int16))]
    (directory / "session.json").write_text(json.dumps({
        "version": 1, "sample_rate": 48000, "channels": 1, "streams": [label],
    }))
    offset = 0
    with (directory / f"{label}.pcm").open("wb") as pcm, (directory / f"{label}.idx").open("wb") as index:
        index.write(struct.pack("<8sII", b"MTCAP001", 48000, 1))
        for start, samples in blocks:
            data = samples.astype("<i2").tobytes()
            rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)) / 32768)
            entry = struct.pack("<QQddfII", offset, len(samples), start,
                                start + len(samples) / 48000, rms, 0, zlib.crc32(data))
            pcm.write(data)
            index.write(entry + struct.pack("<I", zlib.crc32(entry)))
            offset += len(data)
    return directory


@pytest.fixture()
def spool_directory(tmp_path):
    return make_spool(tmp_path / "spool")


def _stream(chunks):
    device = DeviceInfo(0, "Fixture", "WASAPI", 1, 0, 48000.0)
    return CapturedStream("me", device, chunks=chunks, sample_rate=48000, channels=1, duration=1.01)


def test_slicing_and_health_metadata_never_read_pcm(spool_directory, monkeypatch):
    chunks = SpoolChunks(spool_directory, "me")
    try:
        monkeypatch.setattr(chunks, "read_pcm", lambda *args: pytest.fail("metadata read loaded PCM"))
        snapshot = chunks[:]
        assert len(snapshot) == 2
        assert snapshot[-1].t_start == 1.0
        assert [chunk.frame_count for chunk in reversed(snapshot)] == [480, 480]
        assert len(snapshot[:1]) == 1
    finally:
        chunks.close()


def test_live_drain_stops_at_gap_and_reads_each_block_once(spool_directory, monkeypatch):
    chunks = SpoolChunks(spool_directory, "me")
    reads = []
    original = chunks.read_pcm
    monkeypatch.setattr(chunks, "read_pcm", lambda offset, length: (reads.append((offset, length)), original(offset, length))[1])
    try:
        stream = _stream(chunks)
        first, next_index = collect_chunk_samples(stream, 0, max_duration_s=0.32)
        assert next_index == 1
        assert first.tolist() == [123] * 480
        second, final_index = collect_chunk_samples(stream, next_index, max_duration_s=0.32)
        assert final_index == 2
        assert second.tolist() == [-456] * 480
        assert reads == [(0, 960), (960, 960)]
    finally:
        chunks.close()


@pytest.mark.parametrize("audio_format", ["wav", "flac", "opus"])
def test_spool_exports_with_timeline_and_existing_codecs(spool_directory, tmp_path, audio_format):
    streams, report = open_recovery(spool_directory)
    try:
        paths = save_session(streams, "recovered", tmp_path / "export", audio_format)
        data, rate = sf.read(paths["me"], dtype="int16")
        assert rate == 48000
        assert len(data) == 48480
        assert report["streams"]["me"]["verified_chunks"] == 2
        assert report["streams"]["me"]["gaps"] == 1
        if audio_format != "opus":
            assert np.all(data[:480] == 123)
            assert np.all(data[480:48000] == 0)
            assert np.all(data[48000:] == -456)
        assert not paths["me"].with_name(paths["me"].name + ".part").exists()
    finally:
        for stream in streams:
            stream.chunks.close()


@pytest.mark.parametrize("damage", ["index_tail", "pcm_tail", "pcm_truncated", "pcm_corrupt", "index_corrupt"])
def test_recovery_ignores_only_unverified_tail_and_does_not_modify_source(spool_directory, damage):
    pcm = spool_directory / "me.pcm"
    index = spool_directory / "me.idx"
    if damage == "index_tail":
        with index.open("ab") as handle:
            handle.write(b"unfinished")
    elif damage == "pcm_tail":
        with pcm.open("ab") as handle:
            handle.write(b"uncommitted PCM")
    elif damage == "pcm_truncated":
        pcm.write_bytes(pcm.read_bytes()[:-2])
    elif damage == "pcm_corrupt":
        data = bytearray(pcm.read_bytes())
        data[-1] ^= 0x80
        pcm.write_bytes(data)
    else:
        data = bytearray(index.read_bytes())
        data[-1] ^= 1
        index.write_bytes(data)
    before = (pcm.read_bytes(), index.read_bytes())
    streams, report = open_recovery(spool_directory)
    try:
        expected = 2 if damage in {"index_tail", "pcm_tail"} else 1
        assert len(streams[0].chunks) == expected
        assert report["streams"]["me"]["verified_chunks"] == expected
        assert np.all(streams[0].chunks[0].samples == 123)
        assert (pcm.read_bytes(), index.read_bytes()) == before
    finally:
        streams[0].chunks.close()


def test_live_reader_refuses_corrupt_pcm(spool_directory):
    path = spool_directory / "me.pcm"
    path.write_bytes(b"xx" + path.read_bytes()[2:])
    chunks = SpoolChunks(spool_directory, "me")
    try:
        with pytest.raises(OSError, match="checksum"):
            _ = chunks[0].samples
    finally:
        chunks.close()


def test_spool_slice_is_fixed_while_writer_appends(spool_directory):
    chunks = SpoolChunks(spool_directory, "me")
    try:
        snapshot = chunks[:]
        with (spool_directory / "me.idx").open("ab") as handle:
            handle.write(bytes(48))
        assert len(chunks) == 3
        assert len(snapshot) == 2
    finally:
        chunks.close()


@pytest.mark.parametrize("header", [b"", b"wrong" + bytes(11), struct.pack("<8sII", b"MTCAP001", 44100, 1)])
def test_invalid_spool_header_refuses_reader(tmp_path, header):
    (tmp_path / "me.idx").write_bytes(header)
    (tmp_path / "me.pcm").write_bytes(b"")
    with pytest.raises(ValueError, match="header"):
        SpoolChunks(tmp_path, "me")


@pytest.mark.parametrize("labels", [["../escape"], ["them"], ["me", "me"], "me"])
def test_recovery_manifest_cannot_escape_directory(tmp_path, labels):
    (tmp_path / "session.json").write_text(json.dumps({
        "version": 1, "sample_rate": 48000, "channels": 1, "streams": labels,
    }))
    with pytest.raises(ValueError, match="manifest"):
        open_recovery(tmp_path)


def test_no_save_interview_never_selects_disk_backend(monkeypatch):
    monkeypatch.setenv("ME_THEM_AUDIO_BACKEND", "rust")
    assert selected_session_class(save_materials=False) is RecordingSession
    assert selected_session_class().__name__ == "RustRecordingSession"


def test_default_capture_backend_and_unknown_override(monkeypatch):
    monkeypatch.delenv("ME_THEM_AUDIO_BACKEND", raising=False)
    assert selected_session_class() is RecordingSession
    monkeypatch.setenv("ME_THEM_AUDIO_BACKEND", "typo")
    with pytest.raises(CaptureError, match="Unknown audio backend"):
        selected_session_class()


def test_endpoint_resolution_preserves_explicit_name_and_default_alias():
    endpoints = [
        {"id": "one", "name": "Mic", "stream": "me", "default": False},
        {"id": "two", "name": "Other", "stream": "me", "default": True},
        {"id": "out", "name": "Headset", "stream": "them", "default": True},
    ]
    device = lambda name: DeviceInfo(0, name, "MME", 1, 0, 48000.0)
    assert resolve_endpoint(device("Mic"), endpoints, "me") == "one"
    assert resolve_endpoint(device("Microsoft Sound Mapper - Input"), endpoints, "me") == "two"
    assert resolve_endpoint(device("Headset [Loopback]"), endpoints, "them") == "out"
    with pytest.raises(CaptureError, match="uniquely"):
        resolve_endpoint(device("Missing"), endpoints, "me")
    with pytest.raises(CaptureError, match="uniquely"):
        resolve_endpoint(device("Mic"), endpoints + [endpoints[0]], "me")


def test_storage_gauge_counts_retained_capture_spools(tmp_path):
    from gui.webapi._common import recordings_storage_state

    (tmp_path / ".capture").mkdir()
    spool = make_spool(tmp_path / ".capture" / "session")
    expected = sum(path.stat().st_size for path in spool.iterdir())
    snapshot = recordings_storage_state(tmp_path, expected - 1)
    assert snapshot["bytes"] == expected
    assert snapshot["over_limit"] is True


def test_start_uses_selected_backend_on_the_real_bridge_path(monkeypatch):
    from gui.web_api import WebApi
    from settings import Settings
    import audio.rust_capture as rust_capture

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="room")
    api.session = None
    api._admission_refusal = lambda *_: None
    api._recording_preflight = lambda: None
    api._interview_check_start = lambda: None
    api._recording_context_ensure = lambda: None
    api._current_device_label = lambda *_: "Fixture"
    api._choice_info = lambda *_: DeviceInfo(0, "Fixture", "WASAPI", 1, 0, 48000.0)
    api.sound_check_stop = lambda: None
    selected = []

    class ProbeSession:
        def __init__(self, mic_device, loopback_device):
            selected.append((mic_device.name, loopback_device))
            raise CaptureError("Rust bridge selection reached")

    monkeypatch.setenv("ME_THEM_AUDIO_BACKEND", "rust")
    monkeypatch.setattr(rust_capture, "RustRecordingSession", ProbeSession)
    result = api._start_recording()
    assert result["ok"] is False
    assert selected == [("Fixture", None)]
    assert result["error"]["params"]["message"] == "Rust bridge selection reached"


def test_recovery_cli_inspection_leaves_source_untouched(spool_directory, capsys):
    from tools.recover_capture import main

    before = {path.name: path.read_bytes() for path in spool_directory.iterdir()}
    assert main([str(spool_directory)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["streams"]["me"]["verified_chunks"] == 2
    assert {path.name: path.read_bytes() for path in spool_directory.iterdir()} == before


def test_recovery_cli_exports_once_and_refuses_overwrite(spool_directory, tmp_path, capsys):
    from tools.recover_capture import main

    output = tmp_path / "export"
    arguments = [str(spool_directory), "--out-dir", str(output), "--stem", "recovery", "--format", "flac"]
    assert main(arguments) == 0
    capsys.readouterr()
    path = output / "recovery_me.flac"
    original = path.read_bytes()
    assert main(arguments) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert path.read_bytes() == original
