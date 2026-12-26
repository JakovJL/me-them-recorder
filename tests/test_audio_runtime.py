"""Exercise the compiled Rust worker with synthetic samples; never open hardware."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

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


@pytest.mark.parametrize("key", ["raw", "reopen"])
@pytest.mark.parametrize("value", ["me", ["them"], [1]])
def test_worker_rejects_a_malformed_stream_list_before_creating_files(audio_worker, key, value):
    # "raw" lists the streams that skip the endpoint's optional effects
    # (BUG-102), "reopen" those the client opens again after a failure
    # (BUG-114); anything but the microphone is refused up front.
    client, root = audio_worker
    with pytest.raises(CaptureError, match=key):
        client.request("start", {"session": "bad", "me": "synthetic", key: value})
    assert list(root.iterdir()) == []
    snapshot = client.request("start", {"session": "good", "me": "synthetic", key: ["me"]})
    assert snapshot["state"] == "recording"
    client.request("stop")


def test_a_microphone_the_client_reopens_does_not_end_the_recording(audio_worker):
    client, _ = audio_worker
    client.request("start", {"session": "reopen", "me": "synthetic", "reopen": ["me"]})
    snapshot = client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
    assert snapshot["state"] == "recording" and not snapshot["capture_error"]
    assert snapshot["stream_errors"] == {"me": "device unplugged"}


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


def _session_fixture(audio_worker, *, loopback=False, follow=False, microphones=None, mic="Fixture Mic"):
    from audio.devices import DeviceInfo
    from audio.output_follow import LOOPBACK_SUFFIX
    from audio.rust_capture import RustRecordingSession

    _, root = audio_worker

    class SyntheticClient(AudioRuntimeClient):
        def __init__(self, spool_root):
            super().__init__(spool_root, executable=runtime_executable(), synthetic=True)

        def request(self, method, params=None, **kwargs):
            if method == "devices":
                return {"devices": [
                    *([{"id": "fixture", "name": "Fixture Mic", "stream": "me"}]
                      if microphones is None else microphones.devices()),
                    {"id": "fixture-out", "name": "Fixture Speakers", "stream": "them"},
                ]}
            return super().request(method, params, **kwargs)

    output = (DeviceInfo(1, "Fixture Speakers" + LOOPBACK_SUFFIX, "WASAPI", 2, 0, 48000.0, True)
              if loopback else None)
    session = RustRecordingSession(DeviceInfo(0, mic, "WASAPI", 1, 0, 48000.0),
                                   output, spool_root=root / "adapter", client_factory=SyntheticClient)
    session.follow_output = follow
    session.start()
    return session


@pytest.mark.parametrize(("value", "raw"), [(None, False), ("1", True), ("off", False)])
def test_raw_microphone_switch_reaches_the_worker_only_when_set(audio_worker, monkeypatch, value, raw):
    if value is None:
        monkeypatch.delenv("ME_THEM_AUDIO_MIC_RAW", raising=False)
    else:
        monkeypatch.setenv("ME_THEM_AUDIO_MIC_RAW", value)
    sent = []
    real_request = AudioRuntimeClient.request

    def recording(self, method, params=None, **kwargs):
        if method == "start":
            sent.append(dict(params))
        return real_request(self, method, params, **kwargs)

    monkeypatch.setattr(AudioRuntimeClient, "request", recording)
    session = _session_fixture(audio_worker)
    try:
        assert ("raw" in sent[0]) is raw
        if raw:
            assert sent[0]["raw"] == ["me"]
    finally:
        session.stop()


class _LossyMicrophone:
    """Real worker; its microphone counters and mode switches are scripted."""

    def __init__(self, monkeypatch, loss):
        self.loss, self.refuse, self.switches, self.starts = loss, False, [], []
        self.got = self.lost = 0
        self.clock = SimpleNamespace(now=1_000.0)
        real = AudioRuntimeClient.request
        monkeypatch.setattr("audio.rust_capture.time.monotonic", lambda: self.clock.now)

        def request(client, method, params=None, **kwargs):
            if method == "start":
                self.starts.append(dict(params))
            if method == "switch":
                self.switches.append(dict(params))
                if self.refuse:
                    raise CaptureError("raw stream unavailable")
                self.got = self.lost = 0
                self.loss = 0.0 if params["raw"] else 0.13
            if method not in ("stats", "switch"):
                return real(client, method, params, **kwargs)
            snapshot = real(client, "stats", **kwargs)
            frames = 4_800  # a tenth of a second
            self.lost += int(frames * self.loss)
            self.got += frames - int(frames * self.loss)
            snapshot["device_diagnostics"] = {
                "me": {"source_frames": self.got, "position_gap_frames": self.lost},
            }
            return snapshot

        monkeypatch.setattr(AudioRuntimeClient, "request", request)

    def run(self, session, seconds):
        for _ in range(int(seconds * 10)):
            self.clock.now += 0.1
            session.elapsed()
            for _ in range(200):
                if not session._mic_moving:
                    break
                time.sleep(0.005)


@pytest.fixture()
def _fresh_mode_memory(monkeypatch):
    from audio import mic_mode

    monkeypatch.delenv("ME_THEM_AUDIO_MIC_RAW", raising=False)
    mic_mode._memory.clear()
    asked = []
    monkeypatch.setattr(mic_mode, "other_readers",
                        lambda endpoint, own=(): asked.append((endpoint, own)) or frozenset({4242}))
    yield asked
    mic_mode._memory.clear()


def test_a_recording_next_to_a_web_call_reads_the_microphone_raw(audio_worker, monkeypatch, _fresh_mode_memory):
    microphone = _LossyMicrophone(monkeypatch, loss=0.13)
    session = _session_fixture(audio_worker)
    try:
        assert "raw" not in microphone.starts[0]
        microphone.run(session, 12)
        assert microphone.switches == [{"stream": "me", "device": "fixture", "raw": True}]
        assert session._mic_mode.raw and session._mic_mode.proved
        # The worker reads the microphone for us; it is not another program.
        assert _fresh_mode_memory == [("Fixture Mic", (session._client.process.pid,))]
    finally:
        session.stop()
        for stream in session.streams():
            stream.chunks.close()


def test_a_worker_that_refuses_raw_is_not_asked_at_once_again(audio_worker, monkeypatch, _fresh_mode_memory):
    microphone = _LossyMicrophone(monkeypatch, loss=0.13)
    microphone.refuse = True
    session = _session_fixture(audio_worker)
    try:
        microphone.run(session, 30)
        assert len(microphone.switches) == 1
        assert session.capture_error == "" and not session._mic_mode.raw
    finally:
        session.stop()
        for stream in session.streams():
            stream.chunks.close()


def test_an_older_worker_is_never_asked_to_switch_the_microphone(audio_worker, monkeypatch, _fresh_mode_memory):
    # It would open the microphone as the system-sound stream.
    microphone = _LossyMicrophone(monkeypatch, loss=0.13)
    counting = AudioRuntimeClient.request

    def older(client, method, params=None, **kwargs):
        result = counting(client, method, params, **kwargs)
        if method == "hello":
            result.pop("switch_streams")
        return result

    monkeypatch.setattr(AudioRuntimeClient, "request", older)
    session = _session_fixture(audio_worker)
    try:
        microphone.run(session, 20)
        assert microphone.switches == [] and "reopen" not in microphone.starts[0]
    finally:
        session.stop()
        for stream in session.streams():
            stream.chunks.close()


class _Microphones:
    """Real worker; the computer's microphones and their opening are scripted."""

    def __init__(self, monkeypatch, default, **names):
        self.names, self.default = names, default  # endpoint id -> friendly name
        self.refuse, self.switches, self.starts = 0, [], []
        self.breaks = False  # what is opened fails at once
        reopened = False
        real, script = AudioRuntimeClient.request, self

        class Meters:
            def default_input_id(self):
                return script.default if script.default in script.names else None

            def close(self):
                pass

        def request(client, method, params=None, **kwargs):
            nonlocal reopened
            if method == "start":
                self.starts.append(dict(params))
            elif method == "fail_stream":
                reopened = False
            elif method == "switch":
                assert params["stream"] == "me"
                self.switches.append((params["device"], params["raw"]))
                if self.refuse:
                    self.refuse -= 1
                    raise CaptureError("the device did not open")
                reopened = not self.breaks
                method, params = "stats", None
            result = real(client, method, params, **kwargs)
            if reopened and "stream_errors" in result:
                result["stream_errors"].pop("me", None)
            return result

        monkeypatch.setattr("audio.rust_capture.MIC_FOLLOW_SECONDS", 0.01)
        monkeypatch.setattr("audio.output_meters.OutputMeters", Meters)
        monkeypatch.setattr(AudioRuntimeClient, "request", request)

    def devices(self):
        return [{"id": key, "name": name, "stream": "me", "default": key == self.default}
                for key, name in self.names.items()]


def _soon(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.005)
    return condition()


def _end(session):
    session.stop()
    for stream in session.streams():
        stream.chunks.close()


DEFAULT_MIC = "Microsoft Sound Mapper - Input"


def test_the_microphone_follows_windows_to_a_headset_and_back(audio_worker, monkeypatch, _fresh_mode_memory):
    microphones = _Microphones(monkeypatch, "laptop", laptop="Microphone Array")
    session = _session_fixture(audio_worker, microphones=microphones, mic=DEFAULT_MIC)
    try:
        assert microphones.starts[0]["me"] == "laptop" and microphones.starts[0]["reopen"] == ["me"]
        time.sleep(0.1)
        assert microphones.switches == []  # nothing changed
        microphones.names["headset"] = "Headset Microphone"
        microphones.default = "headset"
        assert _soon(lambda: session._mic_name() == "Headset Microphone")
        # The mode is chosen anew for the new device.
        assert session._mic_mode is not None and not session._mic_mode.raw
        microphones.default = "laptop"
        del microphones.names["headset"]
        assert _soon(lambda: session._mic_name() == "Microphone Array")
        time.sleep(0.1)
        assert microphones.switches == [("headset", False), ("laptop", False)]
        assert session.stream_errors == {}
    finally:
        _end(session)
    time.sleep(0.05)
    microphones.names["late"] = microphones.default = "late"
    time.sleep(0.1)
    assert len(microphones.switches) == 2  # nothing is opened after Stop


@pytest.mark.parametrize("loopback", [True, False])
def test_a_lost_microphone_is_opened_again(audio_worker, monkeypatch, _fresh_mode_memory, loopback):
    from audio.capture import SessionState

    microphones = _Microphones(monkeypatch, "headset", headset="Headset Microphone", laptop="Microphone Array")
    session = _session_fixture(audio_worker, loopback=loopback, microphones=microphones, mic=DEFAULT_MIC)
    try:
        # The headset is pulled out; Windows needs a moment to open the other one.
        microphones.refuse = 2
        del microphones.names["headset"]
        microphones.default = "laptop"
        session._client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
        session._update(session._client.request("stats"))
        assert _soon(lambda: session.stream_errors == {})
        assert microphones.switches == [("laptop", False)] * 3
        # Not even a recording of the microphone alone ends.
        assert session.capture_error == "" and session.state == SessionState.RECORDING
    finally:
        _end(session)


def test_a_microphone_that_opens_and_fails_at_once_is_tried_ever_less(audio_worker, monkeypatch, _fresh_mode_memory):
    microphones = _Microphones(monkeypatch, "laptop", laptop="Microphone Array")
    session = _session_fixture(audio_worker, microphones=microphones, mic=DEFAULT_MIC)
    try:
        microphones.breaks = True
        session._client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
        for _ in range(60):  # the app's clock asks for the state all the time
            session._update(session._client.request("stats"))
            time.sleep(0.005)
        # Pauses of 10, 20, 40, 80, 160 ms and so on.
        assert 3 <= len(microphones.switches) <= 8
        microphones.breaks = False
        assert _soon(lambda: session.stream_errors == {})
    finally:
        _end(session)


def test_a_microphone_chosen_by_name_is_not_replaced(audio_worker, monkeypatch, _fresh_mode_memory):
    microphones = _Microphones(monkeypatch, "laptop", laptop="Microphone Array", headset="Headset Microphone")
    session = _session_fixture(audio_worker, microphones=microphones, mic="Headset Microphone")
    try:
        assert microphones.starts[0]["me"] == "headset"
        time.sleep(0.05)
        del microphones.names["headset"]
        session._client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
        session._update(session._client.request("stats"))
        time.sleep(0.1)
        assert microphones.switches == [] and session.stream_errors == {"me": "device unplugged"}
        # Back in another USB port: the same name, a new id.
        microphones.names["headset-2"] = "Headset Microphone"
        assert _soon(lambda: session.stream_errors == {})
        assert microphones.switches == [("headset-2", False)]
    finally:
        _end(session)


def test_a_mode_decision_does_not_reach_the_next_microphone(audio_worker, monkeypatch, _fresh_mode_memory):
    microphones = _Microphones(monkeypatch, "laptop", laptop="Microphone Array", headset="Headset Microphone")
    session = _session_fixture(audio_worker, microphones=microphones, mic=DEFAULT_MIC)
    try:
        measured = session._mic_mode
        microphones.default = "headset"
        assert _soon(lambda: session._mic_name() == "Headset Microphone")
        session._move_microphone(True, measured)
        assert microphones.switches == [("headset", False)] and not session._mic_mode.raw
    finally:
        _end(session)


def test_the_worker_names_the_streams_it_can_reopen(audio_worker):
    client, _ = audio_worker
    assert client.switch_streams == ["me"]
    client.request("start", {"session": "switch", "me": "synthetic", "them": "synthetic"})
    for stream in ("other", "them"):
        with pytest.raises(CaptureError, match="cannot be reopened"):
            client.request("switch", {"stream": stream, "device": "x"})
    with pytest.raises(CaptureError, match="no physical devices"):
        client.request("switch", {"stream": "me", "device": "x", "raw": True})


def test_sound_of_several_outputs_becomes_one_track_without_holes(audio_worker, tmp_path):
    import soundfile as sf

    from audio.io import save_stream_audio

    client, root = audio_worker
    client.request("start", {"session": "outputs", "me": "synthetic", "them": "speakers",
                             "follow_outputs": True})

    def play(output, begin, end, value):
        for index in range(round(begin * 100), round(end * 100)):
            assert client.request("inject", {
                "stream": "them", "output": output, "end": (index + 1) / 100, "samples": [value] * 480,
            })["accepted"]

    play("speakers", 0.5, 1.0, 1000)
    # The call moves to the headset; the speakers were its only output so far.
    play("headset", 1.5, 2.5, 2000)
    stopped = client.request("stop")
    assert stopped["streams"]["them"]["gaps"] == 0 and stopped["streams"]["them"]["overflows"] == 0
    client.close()
    streams, report = open_recovery(root / "outputs")
    try:
        assert not report["streams"]["them"]["error"]
        them = streams[1]
        assert all(later.t_start == earlier.t_end for earlier, later in zip(them.chunks, them.chunks[1:]))
        assert them.chunks[0].t_start == 0.0
        samples, _ = sf.read(save_stream_audio(them, tmp_path / "them.wav", "wav"), dtype="int16")
    finally:
        for stream in streams:
            stream.chunks.close()
    assert len(samples) == 120_000
    for begin, end, value in ((0, 0.5, 0), (0.5, 1.0, 1000), (1.0, 1.5, 0), (1.5, 2.5, 2000)):
        assert np.all(samples[round(begin * 48_000):round(end * 48_000)] == value)


@pytest.mark.parametrize("params", [{"them": "x", "follow_outputs": "yes"}, {"follow_outputs": True}])
def test_worker_rejects_a_malformed_request_to_follow_outputs(audio_worker, params):
    client, root = audio_worker
    with pytest.raises(CaptureError, match="follow_outputs"):
        client.request("start", {"session": "follow", "me": "synthetic", **params})
    assert list(root.iterdir()) == []


@pytest.mark.parametrize(("follow", "worker_follows", "asked", "follower"), [
    (True, True, True, False),   # automatic: the worker records every output that plays
    (True, False, False, True),  # a worker built before that needs the follower
    (False, True, False, False),  # a chosen output is recorded alone
])
def test_who_follows_the_playing_output(audio_worker, monkeypatch, follow, worker_follows, asked, follower):
    from audio import output_follow

    started = []

    class Follower:
        def __init__(self, current, switch):
            started.append(current)

        def start(self):
            pass

        def stop(self):
            started.append("stopped")

    real_request, sent = AudioRuntimeClient.request, []

    def request(client, method, params=None, **kwargs):
        if method == "start":
            sent.append(dict(params))
        result = real_request(client, method, params, **kwargs)
        if method == "hello" and not worker_follows:
            result.pop("follows_outputs")
        return result

    monkeypatch.setattr(output_follow, "OutputFollower", Follower)
    monkeypatch.setattr(AudioRuntimeClient, "request", request)
    session = _session_fixture(audio_worker, loopback=True, follow=follow)
    try:
        assert sent[0]["them"] == "fixture-out"
        assert ("follow_outputs" in sent[0]) is asked
        session.stop()
        assert started == (["Fixture Speakers", "stopped"] if follower else [])
    finally:
        session._client.close()
        for stream in session.streams():
            stream.chunks.close()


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


def test_one_failed_stream_keeps_the_worker_recording_the_other(audio_worker):
    client, root = audio_worker
    client.request("start", {"session": "degraded", "me": "synthetic", "them": "synthetic"})
    failed = client.request("fail_stream", {"stream": "them", "error": "device unplugged"})
    assert failed["state"] == "recording"
    assert failed["capture_error"] is None
    assert failed["stream_errors"] == {"them": "device unplugged"}
    # The surviving microphone still records; a second report does not overwrite the first.
    assert client.request("inject", {"stream": "me", "end": 0.01, "samples": [55] * 480})["accepted"]
    client.request("fail_stream", {"stream": "them", "error": "another reason"})
    assert client.request("stats")["stream_errors"] == {"them": "device unplugged"}
    # With no stream left nothing can be recorded: the whole capture fails.
    final = client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
    assert final["state"] == "stopped"
    assert "me:" in final["capture_error"] and "them:" in final["capture_error"]
    stopped = client.request("stop")
    assert stopped["streams"]["me"]["chunks"] == 1
    client.close()
    streams, report = open_recovery(root / "degraded")
    try:
        assert report["streams"]["me"]["verified_chunks"] == 1
        assert np.all(streams[0].chunks[0].samples == 55)
    finally:
        for stream in streams:
            stream.chunks.close()


def test_failing_the_only_stream_stops_the_capture(audio_worker):
    client, _ = audio_worker
    client.request("start", {"session": "solo", "me": "synthetic"})
    failed = client.request("fail_stream", {"stream": "me"})
    assert failed["state"] == "stopped" and failed["capture_error"]


def test_failure_injection_requires_the_synthetic_flag(audio_worker, tmp_path):
    client, _ = audio_worker
    client.close()
    result = subprocess.run(
        [str(runtime_executable()), "--spool-root", str(tmp_path / "plain")],
        input=b'{"id":1,"method":"fail_stream","params":{"stream":"me"}}\n',
        capture_output=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert json.loads(result.stdout.splitlines()[0])["ok"] is False


def test_queue_budget_holds_minutes_of_ten_millisecond_packets(audio_worker):
    """Regression for the old 512-packet cap; the byte budget itself is unit-tested in Rust."""
    client, root = audio_worker
    client.request("start", {"session": "many", "me": "synthetic"})
    for index in range(1200):
        end = (index + 1) * 0.01
        assert client.request("inject", {"stream": "me", "end": end, "samples": [7] * 480})["accepted"]
    stopped = client.request("stop")
    assert stopped["capture_error"] is None
    assert stopped["streams"]["me"]["chunks"] == 1200


def test_recording_adapter_reports_a_failed_stream_without_stopping(audio_worker):
    from audio.capture import SessionState

    session = _session_fixture(audio_worker, loopback=True)
    try:
        session._client.request("fail_stream", {"stream": "them", "error": "device unplugged"})
        session._update(session._client.request("stats"))
        assert session.stream_errors == {"them": "device unplugged"}
        # The microphone is opened again after a failure, the outputs too, so
        # not even the loss of both ends the recording.
        assert session.capture_error == ""
        assert session.state == SessionState.RECORDING
        session._client.request("fail_stream", {"stream": "me", "error": "device unplugged"})
        session._update(session._client.request("stats"))
        assert set(session.stream_errors) == {"me", "them"} and session.capture_error == ""
        session.stop()
        assert session._stopped_cleanly
    finally:
        session._client.close()
        for stream in session.streams():
            stream.chunks.close()


def test_level_meter_hears_the_blocks_the_worker_wrote(audio_worker):
    from audio.spectrum import meter_spectrum
    from gui.webapi._common import stream_health

    def tone(frames, start=0):
        phase = 2 * np.pi * 440 * (np.arange(frames) + start) / 48_000
        return (9_000 * np.sin(phase)).astype(np.int16)

    session = _session_fixture(audio_worker)
    try:
        # Real WASAPI packets last 10 ms, less than half a Python block.
        for index in range(20):
            session._client.request("inject", {
                "stream": "me", "end": 0.01 * (index + 1),
                "samples": tone(480, 480 * index).tolist(),
            })
        session._client.request("flush")
        session._update(session._client.request("stats"))
        health = stream_health(session.mic.stream, 0.2)
        assert health["state"] == "ok" and health["level"] > 0
        assert np.argmax(health["spectrum"]) == np.argmax(meter_spectrum(tone(1024), 48_000))
        session.stop()
    finally:
        session._client.close()
        for stream in session.streams():
            stream.chunks.close()


def test_the_meter_reads_the_loudest_recent_block_in_one_go(audio_worker, monkeypatch):
    from audio.spool import SpoolChunks

    client, root = audio_worker
    client.request("start", {"session": "loud", "me": "synthetic"})
    for index in range(300):
        level = {40: 9_000, 200: 3_000}.get(index, 100)
        client.request("inject", {"stream": "me", "end": 0.01 * (index + 1), "samples": [level] * 480})
    client.request("stop")
    chunks = SpoolChunks(root / "loud", "me")
    try:
        for cutoff in (0.0, 0.41, 0.42, 1.5, 2.01, 2.02, 3.0, 9.0):
            expected = max((chunk.rms for chunk in chunks if chunk.t_end >= cutoff), default=0.0)
            assert chunks.loudest_since(cutoff) == pytest.approx(expected)
        # Blocks beyond the published count belong to a write in progress.
        chunks.published_count = 41
        assert chunks.loudest_since(0.42) == 0.0
        chunks.published_count = 0
        assert chunks.loudest_since(0.0) == 0.0
        chunks.published_count = None
        monkeypatch.setattr(SpoolChunks, "__getitem__", lambda *_: pytest.fail("read one by one"))
        assert chunks.loudest_since(0.0) == pytest.approx(9_000 / 32_768)
    finally:
        chunks.close()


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
