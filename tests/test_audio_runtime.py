"""Exercise the compiled Rust worker with synthetic samples; never open hardware."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from audio.capture import CaptureError
from audio.rust_capture import AudioRuntimeClient, runtime_executable
from audio.spool import open_recovery


@pytest.fixture()
def audio_worker(tmp_path):
    try:
        executable = runtime_executable()
    except CaptureError:
        pytest.skip("build the Rust audio runtime before its integration tests")
    root = tmp_path / "spool-root"
    client = AudioRuntimeClient(root, executable=executable, synthetic=True)
    try:
        yield client, root
    finally:
        client.close()


def test_native_worker_round_trip_both_channels_pause_and_gap(audio_worker):
    client, root = audio_worker
    client.request("start", {"session": "fixture", "me": "synthetic-me", "them": "synthetic-them"})
    assert client.request("inject", {"stream": "me", "end": 0.01, "samples": [100] * 480})["accepted"]
    client.request("pause")
    assert not client.request("inject", {"stream": "me", "samples": [999] * 480})["accepted"]
    client.request("resume")
    client.request("inject", {"stream": "me", "end": 1.01, "samples": [200] * 480})
    client.request("inject", {"stream": "them", "end": 0.51, "samples": [-300] * 480})
    stopped = client.request("stop")
    assert stopped["state"] == "stopped"
    assert stopped["streams"]["me"]["chunks"] == 2
    assert stopped["streams"]["me"]["gaps"] == 1
    assert client.request("stop")["duration"] == stopped["duration"]
    client.close()
    streams, report = open_recovery(root / "fixture")
    try:
        assert len(streams) == 2
        assert streams[0].chunks[1].t_start == pytest.approx(1.0)
        assert np.all(streams[0].chunks[0].samples == 100)
        assert np.all(streams[1].chunks[0].samples == -300)
        assert all(not data["error"] for data in report["streams"].values())
    finally:
        for stream in streams:
            stream.chunks.close()


@pytest.mark.parametrize("force", [False, True])
def test_eof_or_kill_keeps_confirmed_audio_recoverable(audio_worker, force):
    client, root = audio_worker
    client.request("start", {"session": "interrupted", "me": "synthetic"})
    client.request("inject", {"stream": "me", "samples": [321] * 1024})
    client.request("flush")
    client.close(force=force)
    streams, report = open_recovery(root / "interrupted")
    try:
        assert report["streams"]["me"]["verified_chunks"] == 1
        assert np.all(streams[0].chunks[0].samples == 321)
        assert (root / "interrupted" / "checkpoint.json").is_file()
        assert (root / "interrupted" / "stopped.json").exists() is (not force)
    finally:
        streams[0].chunks.close()


def test_device_gap_preserves_pcm_positions_through_spool_and_export(audio_worker, tmp_path):
    import soundfile as sf

    from audio.io import save_stream_audio

    client, root = audio_worker
    client.request("start", {"session": "device-gap", "me": "synthetic"})
    client.request("inject", {"stream": "me", "end": 0.01, "samples": [100] * 480})
    client.request("inject", {"stream": "me", "end": 0.03, "gap_frames": 480,
                              "samples": [200] * 480})
    client.request("inject", {"stream": "me", "end": 0.04, "samples": [300] * 480})
    stopped = client.request("stop")
    assert stopped["streams"]["me"]["gap_seconds"] == pytest.approx(0.01)
    client.close()
    streams, report = open_recovery(root / "device-gap")
    try:
        assert report["streams"]["me"]["verified_chunks"] == 3
        exported = save_stream_audio(streams[0], tmp_path / "device-gap.wav", "wav")
        samples, rate = sf.read(exported, dtype="int16")
        assert rate == 48000
        assert len(samples) == 1920
        assert np.all(samples[:480] == 100)
        assert np.all(samples[480:960] == 0)
        assert np.all(samples[960:1440] == 200)
        assert np.all(samples[1440:] == 300)
    finally:
        streams[0].chunks.close()


def test_checkpoint_write_error_is_visible_and_retry_does_not_drop_audio(audio_worker):
    client, root = audio_worker
    client.request("start", {"session": "retry", "me": "synthetic"})
    client.request("inject", {"stream": "me", "samples": [654] * 480})
    blocked = root / "retry" / "checkpoint.json"
    blocked.mkdir()
    with pytest.raises(CaptureError):
        client.request("flush")
    failed = client.request("stats")
    assert failed["state"] == "stopped"
    assert failed["save_error"]
    blocked.rmdir()
    retried = client.request("stop")
    assert retried["save_error"] is None
    assert retried["streams"]["me"]["chunks"] == 1
    assert retried["capture_error"]


def test_pcm_write_error_retains_pending_samples_for_retry(audio_worker):
    import msvcrt

    client, root = audio_worker
    client.request("start", {"session": "locked", "me": "synthetic"})
    with (root / "locked" / "me.pcm").open("r+b", buffering=0) as blocked:
        # A Windows byte-range lock rejects the other process's real file
        # write, without filling a disk or mocking the native writer.
        msvcrt.locking(blocked.fileno(), msvcrt.LK_NBLCK, 960)
        try:
            assert client.request("inject", {"stream": "me", "samples": [777] * 480})["accepted"]
            with pytest.raises(CaptureError):
                client.request("flush")
            snapshot = client.request("stats")
            assert snapshot["save_error"]
            assert snapshot["streams"]["me"]["chunks"] == 0
            assert client.process.poll() is None
        finally:
            blocked.seek(0)
            msvcrt.locking(blocked.fileno(), msvcrt.LK_UNLCK, 960)
    restored = client.request("stop")
    assert restored["save_error"] is None
    assert restored["streams"]["me"]["chunks"] == 1
    client.close()
    streams, _ = open_recovery(root / "locked")
    try:
        assert np.all(streams[0].chunks[0].samples == 777)
    finally:
        streams[0].chunks.close()


@pytest.mark.parametrize("session", ["../escape", "", "a/b", "a\\b", "x" * 81])
def test_worker_rejects_unsafe_session_name(audio_worker, session):
    client, root = audio_worker
    with pytest.raises(CaptureError, match="session"):
        client.request("start", {"session": session, "me": "synthetic"})
    assert list(root.iterdir()) == []


def test_worker_does_not_overwrite_existing_session(audio_worker):
    client, root = audio_worker
    existing = root / "existing"
    existing.mkdir()
    (existing / "me.pcm").write_bytes(b"preserve")
    with pytest.raises(CaptureError):
        client.request("start", {"session": "existing", "me": "synthetic"})
    assert (existing / "me.pcm").read_bytes() == b"preserve"


def test_synthetic_generation_reports_expected_counts_and_checksums(audio_worker):
    client, root = audio_worker
    client.request("start", {"session": "generated", "me": "synthetic", "them": "synthetic"})
    report = client.request("generate", {"seconds": 3})
    assert report["duration"] == pytest.approx(3.0)
    assert report["streams"]["me"]["chunks"] == 3
    assert report["streams"]["them"]["pcm_bytes"] == 3 * 48000 * 2
    client.request("stop")
    client.close()
    streams, _ = open_recovery(root / "generated")
    try:
        assert np.all(streams[0].chunks[-1].samples == 123)
        assert np.all(streams[1].chunks[-1].samples == -456)
    finally:
        for stream in streams:
            stream.chunks.close()


def test_malformed_control_input_does_not_crash_worker(audio_worker):
    client, root = audio_worker
    client.close()
    result = subprocess.run(
        [str(runtime_executable()), "--spool-root", str(root), "--synthetic"],
        input=b'not-json\n{"id":2,"method":"hello"}\n', capture_output=True, timeout=5,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0
    first, second = [json.loads(line) for line in result.stdout.splitlines()]
    assert first["ok"] is False
    assert second["result"]["protocol_version"] == 1


def _session_fixture(audio_worker):
    from audio.devices import DeviceInfo
    from audio.rust_capture import RustRecordingSession

    _, root = audio_worker

    class SyntheticClient(AudioRuntimeClient):
        def __init__(self, spool_root):
            super().__init__(spool_root, executable=runtime_executable(), synthetic=True)

        def request(self, method, params=None, **kwargs):
            if method == "devices":
                return {"devices": [{"id": "fixture", "name": "Fixture Mic", "stream": "me"}]}
            return super().request(method, params, **kwargs)

    session = RustRecordingSession(DeviceInfo(0, "Fixture Mic", "WASAPI", 1, 0, 48000.0),
                                   None, spool_root=root / "adapter", client_factory=SyntheticClient)
    session.start()
    return session


def test_recording_adapter_stops_and_exports_disk_audio(audio_worker, tmp_path):
    from audio.capture import SessionState
    from audio.io import save_session

    session = _session_fixture(audio_worker)
    try:
        session._client.request("inject", {"stream": "me", "end": 0.02, "samples": [100] * 960})
        session.pause()
        assert session.state == SessionState.PAUSED
        session.resume()
        session.stop()
        assert session.state == SessionState.STOPPED
        duration = session.elapsed()
        session.stop()
        assert session.elapsed() == duration
        assert session._client.process.poll() == 0
        assert save_session(session.streams(), "adapter", tmp_path / "export", "flac")["me"].is_file()
    finally:
        session._client.close()
        session.mic.stream.chunks.close()


def test_recording_adapter_recovers_killed_worker_with_warning(audio_worker):
    session = _session_fixture(audio_worker)
    try:
        session._client.request("inject", {"stream": "me", "samples": [101] * 480})
        session._client.request("flush")
        session._client.close(force=True)
        session.stop()
        assert "verified disk prefix" in session.capture_error
        assert len(session.mic.stream.chunks) == 1
        assert np.all(session.mic.stream.chunks[0].samples == 101)
    finally:
        session._client.close()
        session.mic.stream.chunks.close()


def test_recording_adapter_keeps_worker_for_write_error_retry(audio_worker):
    session = _session_fixture(audio_worker)
    try:
        session._client.request("inject", {"stream": "me", "samples": [102] * 480})
        blocked = session.spool_directory / "checkpoint.json"
        blocked.mkdir()
        with pytest.raises(CaptureError):
            session.stop()
        assert session._client.process.poll() is None
        assert session.spool_directory.exists()
        blocked.rmdir()
        session.stop()
        assert session._stopped_cleanly
        assert session.capture_error
        assert np.all(session.mic.stream.chunks[0].samples == 102)
    finally:
        session._client.close()
        session.mic.stream.chunks.close()


def test_discard_refuses_a_replaced_path_outside_owned_spool(audio_worker, tmp_path):
    session = _session_fixture(audio_worker)
    owned = session.spool_directory
    foreign = tmp_path / "unrelated"
    foreign.mkdir()
    (foreign / "keep.pcm").write_bytes(b"keep")
    try:
        session.stop_for_discard()
        session.spool_directory = foreign
        with pytest.raises(CaptureError, match="outside"):
            session.discard_spool()
        assert (foreign / "keep.pcm").read_bytes() == b"keep"
    finally:
        session.spool_directory = owned
        session.discard_spool()
        session._client.close()
    assert not owned.exists()
