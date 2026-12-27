import os
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from gui.web_api import (
    DeviceChoice,
    WebApi,
    _draft_language_hint,
    _recordings_storage_state,
    _stream_health,
)
from transcribe.types import Segment

from test_web_api_models import _models_api


def test_auto_loopback_is_refreshed_immediately_before_recording(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    old_output = DeviceInfo(16, "Speakers", "PyAudioWPatch", 2, 0, 48000.0, True)
    new_output = DeviceInfo(17, "Headphones", "PyAudioWPatch", 2, 0, 48000.0, True)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode="call",
        input_device={"name": mic.name, "hostapi": mic.hostapi},
        loopback_auto=True,
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._capture_warning = ""
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("Авто — Speakers", old_output, automatic=True)]

    def refresh_devices():
        api._input_choices = [DeviceChoice(mic.label, mic)]
        api._loopback_choices = [
            DeviceChoice("Авто — Headphones", new_output, automatic=True),
            DeviceChoice(new_output.label, new_output),
        ]

    selected = {}

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            selected.update(mic=mic_device, loopback=loopback_device)

        def start(self):
            pass

    api._populate_devices = refresh_devices
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    result = api.start_recording()

    assert result["ok"] is True
    assert selected["loopback"] is new_output


def test_concurrent_start_requests_create_only_one_recording(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="room")
    api.session = None
    api._events = queue.Queue()
    api._recording_start_lock = threading.Lock()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._capture_warning = ""
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("— (no loopback)", None)]

    first_readiness_check = threading.Event()
    second_readiness_check = threading.Event()
    release_first = threading.Event()
    readiness_calls = 0
    readiness_lock = threading.Lock()

    def check_ready(*_args, **_kwargs):
        nonlocal readiness_calls
        with readiness_lock:
            readiness_calls += 1
            call_number = readiness_calls
        if call_number == 1:
            first_readiness_check.set()
            assert release_first.wait(2.0)
        else:
            second_readiness_check.set()
        return None

    starts = []

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            self.loopback = loopback_device

        def start(self):
            starts.append(True)

    api._check_required_models_ready = check_ready
    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    results = []
    first = threading.Thread(target=lambda: results.append(api.start_recording()))
    second = threading.Thread(target=lambda: results.append(api.start_recording()))
    first.start()
    assert first_readiness_check.wait(1.0)
    second.start()

    # A second bridge thread must be rejected at admission; without the start
    # lock it reaches model readiness while the first request still has no
    # RecordingSession owner and both calls later start capture.
    assert not second_readiness_check.wait(0.2)
    release_first.set()
    first.join(2.0)
    second.join(2.0)

    assert not first.is_alive()
    assert not second.is_alive()
    assert starts == [True]
    assert sorted(result["ok"] for result in results) == [False, True]
    rejected = next(result for result in results if not result["ok"])
    assert rejected["error"]["key"] == "error.recordingInProgress"


def test_room_mode_starts_without_loopback(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="room")
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._capture_warning = ""
    api._last_wavs = {"me": "old.wav"}
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("— (нет loopback)", None)]
    selected = {}

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            selected.update(mic=mic_device, loopback=loopback_device)
            self.loopback = loopback_device

        def start(self):
            pass

    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    invalid = api.start_recording(11)
    assert invalid["ok"] is False
    assert invalid["error"]["key"] == "error.invalidSpeakerLimit"

    result = api.start_recording(3)

    assert result["ok"] is True
    assert selected == {"mic": mic, "loopback": None}
    assert api._last_wavs == {}
    assert api._recording_max_speakers == 3
    assert api._last_max_speakers == 3
    assert any(
        event["kind"] == "has_wav" and event["payload"] is False
        for event in api.poll()
    )


def test_online_room_starts_with_loopback_and_speaker_limit(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    loopback = DeviceInfo(2, "Headphones", "PyAudioWPatch", 2, 0, 48000.0, True)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode="online",
        input_device={"name": mic.name, "hostapi": mic.hostapi},
        loopback_device={"name": loopback.name, "hostapi": loopback.hostapi},
        loopback_auto=False,
        live_transcription=True,
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._capture_warning = ""
    api._last_wavs = {}
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice(loopback.label, loopback)]
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": {"level": 0.0}}
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    live_started = []
    api._start_live_worker = lambda stem: live_started.append(stem)

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            self.loopback = loopback_device

        def start(self):
            pass

    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    result = api.start_recording(10)

    assert result["ok"] is True
    assert api._recording_mode == "online"
    assert api._recording_max_speakers == 10
    assert live_started == [api._recording_stem]


def test_channel_health_marks_missing_then_recovers():
    stream = SimpleNamespace(
        chunks=[],
        peak_rms=0.0,
        duration=0.0,
        device=SimpleNamespace(name="System audio"),
        lock=threading.Lock(),
    )

    assert _stream_health(stream, 2.9)["state"] == "ok"
    assert _stream_health(stream, 3.0)["state"] == "missing"

    stream.chunks.append(SimpleNamespace(t_end=3.1, rms=0.01))
    stream.peak_rms = 0.01
    assert _stream_health(stream, 3.2)["state"] == "ok"


def test_channel_health_survives_a_block_that_cannot_be_read_back():
    class SpooledBlock:
        t_end, rms = 1.0, 0.2

        @property
        def samples(self):
            raise OSError("capture PCM checksum mismatch")

    stream = SimpleNamespace(
        chunks=[SpooledBlock()],
        peak_rms=0.2,
        duration=1.0,
        device=SimpleNamespace(name="Microphone"),
        lock=threading.Lock(),
        sample_rate=48_000,
    )

    health = _stream_health(stream, 1.1)
    assert health["state"] == "ok" and health["level"] > 0
    assert health["spectrum"] is None


def test_channel_health_marks_fifteen_seconds_of_weak_signal():
    stream = SimpleNamespace(
        chunks=[SimpleNamespace(t_end=15.0, rms=0.001)],
        peak_rms=0.001,
        duration=0.0,
        device=SimpleNamespace(name="Quiet mic"),
        lock=threading.Lock(),
    )

    assert _stream_health(stream, 14.9)["state"] == "ok"
    assert _stream_health(stream, 15.0)["state"] == "silent"


def test_failed_stream_is_a_persistent_warning_while_the_other_keeps_recording():
    health = {
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -15.0},
        "stream_errors": {"them": "device unplugged"},
    }

    warning = WebApi._warning_from_health(health)

    assert warning == [{"key": "error.unexpected", "params": {"message": "them: device unplugged"}}]
    # Without a failed stream the health carries no such warning.
    assert WebApi._warning_from_health({**health, "stream_errors": {}}) == []


def test_channel_health_carries_stream_errors_without_a_capture_error():
    stream = SimpleNamespace(
        chunks=[], peak_rms=0.0, duration=0.0,
        device=SimpleNamespace(name="Mic"), lock=threading.Lock(),
    )
    session = SimpleNamespace(
        mic=SimpleNamespace(stream=stream), loopback=None,
        capture_error="", stream_errors={"me": "device unplugged"},
    )
    api = WebApi.__new__(WebApi)

    health = api._channel_health(session, 1.0)

    assert health["stream_errors"] == {"me": "device unplugged"}
    assert "capture_error" not in health
    session.stream_errors = {}
    assert "stream_errors" not in api._channel_health(session, 1.0)


def test_empty_loopback_produces_persistent_result_warning():
    health = {
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "silent", "peak_dbfs": -120.0},
    }

    warning = WebApi._warning_from_health(health, final=True)

    assert warning == [{"key": "warn.themNotRecorded", "params": {}}]

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._capture_warning = ""
    api._set_capture_warning([])
    assert api._capture_warning == ""
    assert api.poll() == []
    api._set_capture_warning(warning)
    assert api.poll() == [{"kind": "capture_warning", "payload": warning}]


def test_final_health_warns_when_capture_stalled_mid_session():
    """A channel whose chunks stop well before the session end lost its tail."""
    base = {
        "me": {"state": "ok", "peak_dbfs": -20.0, "chunks": 100, "duration": 300.0, "last_chunk_end": 299.0},
        "them": {"state": "ok", "peak_dbfs": -15.0, "chunks": 50, "duration": 300.0, "last_chunk_end": 100.0},
    }

    warning = WebApi._warning_from_health(base, final=True)

    assert {"key": "warn.themCaptureStopped", "params": {"minutes": 3}} in warning
    assert not any(w["key"] == "warn.themNotRecorded" for w in warning)

    # Normal trailing silence shorter than the threshold is not a stall.
    base["them"]["last_chunk_end"] = 250.0
    warning = WebApi._warning_from_health(base, final=True)
    assert not any(w["key"] == "warn.themCaptureStopped" for w in warning)

    # A stalled mic channel is reported separately.
    base["me"]["last_chunk_end"] = 50.0
    warning = WebApi._warning_from_health(base, final=True)
    assert {"key": "warn.micCaptureStopped", "params": {"minutes": 4}} in warning

    # Mid-recording snapshots never flag a stall (the silent state already
    # shows live); only the final health does.
    warning = WebApi._warning_from_health(base, final=False)
    assert not any("CaptureStopped" in w["key"] for w in warning)


def test_final_health_counts_restored_gaps_as_lost_audio():
    """After the capture resync the last chunk reaches the session end, so the
    lost audio lives in ``gap_seconds`` and must still be reported (BUG-098)."""
    health = {
        "me": {
            "state": "ok", "peak_dbfs": -20.0, "chunks": 132684,
            "duration": 3041.7, "last_chunk_end": 3041.6, "gap_seconds": 211.0,
        },
        "them": {
            "state": "ok", "peak_dbfs": -15.0, "chunks": 142479,
            "duration": 3041.7, "last_chunk_end": 3041.6, "gap_seconds": 2.0,
        },
    }

    warning = WebApi._warning_from_health(health, final=True)

    assert {"key": "warn.micCaptureStopped", "params": {"minutes": 4}} in warning
    assert not any(w["key"] == "warn.themCaptureStopped" for w in warning)


def test_stream_health_reports_timeline_gaps_and_overflows():
    import numpy as np

    from audio.capture import Chunk

    stream = SimpleNamespace(
        chunks=[Chunk(t_start=0.0, t_end=1.0, samples=np.zeros((1, 1), dtype=np.int16))],
        peak_rms=0.1,
        duration=10.0,
        gap_seconds=3.25,
        gaps=2,
        overflows=5,
        device=SimpleNamespace(name="Mic"),
        lock=threading.Lock(),
    )

    health = _stream_health(stream, 10.0)

    assert health["gap_seconds"] == 3.25
    assert health["gaps"] == 2
    assert health["overflows"] == 5


def test_draft_language_hint_forces_russian_on_cyrillic_draft():
    """A clearly Cyrillic draft pins the improve pass to Russian."""
    from transcribe.types import Segment

    ru = [
        Segment(0, 1, "Аккумулятор и элемент — это параметры стрима."),
        Segment(1, 2, "Пять умножить на восемь будет сорок."),
    ]
    assert _draft_language_hint(ru) == "ru"

    # English keeps auto-detect: script cannot tell en from de/fr.
    en = [Segment(0, 1, "The accumulator collects all these numbers.")]
    assert _draft_language_hint(en) is None

    # Latin-dominant code-mixed text stays auto too.
    mixed = [Segment(0, 1, "Accumulator equals five. Аккумулятор равен пяти.")]
    assert _draft_language_hint(mixed) is None

    # One long Russian side must not force the other, English-speaking Call
    # channel through the Russian tokenizer.
    bilingual = [
        Segment(
            0, 2,
            "Щётчик объектов и аккумулятор должны обновляться после каждого шага.",
            speaker="me",
        ),
        Segment(2, 3, "Please send the final report tomorrow.", speaker="them"),
    ]
    assert _draft_language_hint(bilingual) is None

    # Cyrillic is not synonymous with Russian.  Distinct Ukrainian letters
    # keep Whisper auto-detection active instead of forcing the wrong tokenizer.
    uk = [Segment(0, 1, "Це український текст, у якому є літера ї та ґ.")]
    assert _draft_language_hint(uk) is None

    # Empty drafts and text without letters keep auto-detect.
    assert _draft_language_hint([]) is None
    assert _draft_language_hint([Segment(0, 1, "!!! ?")]) is None


def test_empty_channel_warning_does_not_block_automatic_transcription(monkeypatch, tmp_path):
    import audio.io as audio_io
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api.session = SimpleNamespace(
        stop=lambda: None,
        streams=lambda: [],
        loopback=object(),
    )
    health = {
        "mode": "call",
        "me": {
            "state": "ok", "peak_dbfs": -20.0, "device": "Mic",
            "chunks": 10, "duration": 5.0,
        },
        "them": {
            "state": "missing", "peak_dbfs": -120.0, "device": "Output",
            "chunks": 0, "duration": 5.0,
        },
    }
    api._channel_health = lambda session: health
    api._log_channel_health = lambda payload: None
    saved = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(
        audio_io,
        "save_session",
        lambda streams, stem, audio_format: saved,
    )
    started = {}
    api._start_transcription = lambda paths, stem, mode_key, **kwargs: started.update(
        paths=paths,
        stem=stem,
        mode=mode_key,
        max_speakers=kwargs.get("max_speakers"),
    )

    result = api.stop_recording()

    assert result["ok"] is True
    assert started["mode"] == "call"
    assert started["max_speakers"] is None
    assert started["paths"]["them"].endswith("them.wav")
    assert {"key": "warn.themNotRecorded", "params": {}} in api._capture_warning


def test_repeated_stop_during_save_does_not_duplicate_recording(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from settings import Settings

    save_started = threading.Event()
    allow_save = threading.Event()
    save_calls = []

    def blocking_save(streams, stem, audio_format):
        save_calls.append((streams, stem))
        save_started.set()
        assert allow_save.wait(timeout=2)
        return {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api.session = SimpleNamespace(
        stop=lambda: None,
        streams=lambda: ["me", "them"],
        loopback=object(),
    )
    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda session: health
    api._log_channel_health = lambda payload: None
    monkeypatch.setattr(audio_io, "save_session", blocking_save)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    first_result = {}
    first = threading.Thread(
        target=lambda: first_result.update(api.stop_recording()), daemon=True
    )
    first.start()
    assert save_started.wait(timeout=2)

    repeated = api.stop_recording()
    allow_save.set()
    first.join(timeout=2)

    assert repeated == {"ok": True, "saving": True}
    assert first_result["ok"] is True
    assert len(save_calls) == 1
    assert api.session is None
    assert api._saving_recording is False


def test_stop_freezes_capture_before_waiting_for_live_worker(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from settings import Settings

    order = []
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api._live_attempted = True
    api._live_segments = []
    api._live_segments_lock = threading.Lock()

    session = SimpleNamespace(loopback=object(), stopped=False)

    def stop_session():
        queued = [e for e in api._events.queue if e[0] != "admission"]
        assert queued[:2] == [
            ("state", "saving"),
            ("status", {"key": "status.savingWav", "params": {}}),
        ]
        session.stopped = True
        order.append("capture")

    session.stop = stop_session
    session.elapsed = lambda: 17.5
    session.streams = lambda: ["me", "them"]
    api.session = session

    def stop_live_worker():
        assert session.stopped is True
        order.append("live")

    api._stop_live_worker = stop_live_worker
    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda current: health
    api._log_channel_health = lambda payload: None

    def save_session(streams, stem, audio_format):
        assert session.stopped is True
        order.append("save")
        return {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}

    monkeypatch.setattr(audio_io, "save_session", save_session)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    result = api.stop_recording()
    events = api.poll()

    assert result["ok"] is True
    assert order == ["capture", "live", "save"]
    assert [event["payload"] for event in events if event["kind"] == "state"] == [
        "saving",
        "idle",
    ]
    assert [event["payload"] for event in events if event["kind"] == "timer"] == [
        17.5
    ]


def test_stop_from_recording_reaches_idle(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from audio.capture import SessionState
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api._live_attempted = False

    session = SimpleNamespace(
        state=SessionState.RECORDING,
        loopback=object(),
        stopped=False,
    )
    session.stop = lambda: setattr(session, "stopped", True)
    session.elapsed = lambda: 12.0
    session.streams = lambda: ["me", "them"]
    api.session = session

    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda current: health
    api._log_channel_health = lambda payload: None
    monkeypatch.setattr(
        audio_io,
        "save_session",
        lambda streams, stem, audio_format: {
            "me": tmp_path / "me.wav",
            "them": tmp_path / "them.wav",
        },
    )
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    result = api.stop_recording()
    events = api.poll()

    assert result["ok"] is True
    assert session.stopped is True
    assert api.session is None
    assert api._saving_recording is False
    assert [event["payload"] for event in events if event["kind"] == "state"] == [
        "saving",
        "idle",
    ]


def _quick_stop_api(action: str, method: str = "chunked"):
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode="call",
        live_transcription=True,
        live_transcription_method=method,
        post_stop_transcription=action,
    )
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = False
    api._live_attempted = True
    api._live_segments = [Segment(0, 2, "quick text", speaker="me")]
    api._live_segments_lock = threading.Lock()
    api._recording_stem = "meeting_quick"
    api._recording_mode = "call"
    api._recording_max_speakers = None
    api._live_gen = 0
    api._update_tray_tooltip = lambda *_args: None
    api._set_capture_warning = lambda value: setattr(api, "_capture_warning", value)
    api._stop_live_worker = lambda: None
    api._channel_health = lambda _session: {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._log_channel_health = lambda _health: None
    api.session = SimpleNamespace(
        stop=lambda: None,
        elapsed=lambda: 2.0,
        streams=lambda: ["me", "them"],
        loopback=object(),
    )
    return api


def test_failed_source_save_retains_stopped_session_for_retry(
    monkeypatch, tmp_path,
):
    import audio.io as audio_io
    import gui.web_api as web_api
    from audio.capture import SessionState

    api = _quick_stop_api("ask")
    session = api.session
    session.state = SessionState.RECORDING
    stop_calls = []

    def stop_session():
        stop_calls.append(session.state)
        session.state = SessionState.STOPPED

    session.stop = stop_session
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    save_calls = []

    def flaky_save(*_args, **_kwargs):
        save_calls.append(True)
        if len(save_calls) == 1:
            raise audio_io.SessionSaveError(
                {"me": paths["me"]}, "them", OSError("disk full")
            )
        return paths

    monkeypatch.setattr(audio_io, "save_session", flaky_save)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    committed = []
    api._commit_quick_transcript = lambda *args, **kwargs: committed.append(
        (args, kwargs)
    ) or True
    api._start_transcription = lambda *args, **kwargs: pytest.fail(
        "retry must continue through the Quick path, not start a full pass"
    )

    first = api.stop_recording()
    first_events = api.poll()

    assert first["ok"] is False
    assert first["retryable"] is True
    assert first["completed_tracks"] == ["me"]
    assert api.session is session
    assert session.state is SessionState.STOPPED
    assert api._last_wavs == {}
    assert api._live_attempted is True
    assert committed == []
    assert [
        event["payload"] for event in first_events if event["kind"] == "state"
    ] == ["saving", "save_error"]

    second = api.stop_recording()
    second_events = api.poll()

    assert second["ok"] is True
    assert api.session is None
    assert api._last_wavs == {key: str(value) for key, value in paths.items()}
    assert api._live_attempted is False
    assert len(committed) == 1
    assert len(save_calls) == 2
    assert stop_calls == [SessionState.RECORDING, SessionState.STOPPED]
    assert [
        event["payload"] for event in second_events if event["kind"] == "state"
    ] == ["saving", "idle"]


def test_prepare_close_refuses_exit_when_retained_recording_cannot_save():
    from audio.capture import SessionState

    api = WebApi.__new__(WebApi)
    api._closing = False
    api.session = SimpleNamespace(state=SessionState.STOPPED)
    api.stop_recording = lambda: {
        "ok": False,
        "retryable": True,
        "error": "disk full",
    }

    assert api.prepare_close(force=True) is False
    assert api._closing is False
    assert api.session is not None


@pytest.mark.parametrize("action", ["ask", "keep_quick"])
def test_stop_commits_quick_without_starting_final_pass(
    monkeypatch, tmp_path, action
):
    import audio.io as audio_io
    import gui.web_api as web_api

    api = _quick_stop_api(action)
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(audio_io, "save_session", lambda *args, **kwargs: paths)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    committed = []
    api._commit_quick_transcript = lambda *args, **kwargs: committed.append(
        (args, kwargs)
    ) or True
    api._start_transcription = lambda *args, **kwargs: pytest.fail(
        "final pass must not start"
    )

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(committed) == 1
    assert committed[0][0][0][0].text == "quick text"
    assert committed[0][1]["method"] == "chunked"


def test_stop_streaming_default_keeps_quick_without_second_pass(
    monkeypatch, tmp_path
):
    """Streaming + the default post-Stop action keeps the native quick
    transcript and does not start a second full-source pass."""
    import audio.io as audio_io
    import gui.web_api as web_api

    api = _quick_stop_api("auto", method="streaming")
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(audio_io, "save_session", lambda *args, **kwargs: paths)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    committed = []
    api._commit_quick_transcript = lambda *args, **kwargs: committed.append(
        (args, kwargs)
    ) or True
    api._start_transcription = lambda *args, **kwargs: pytest.fail(
        "streaming default must not start a second full pass"
    )

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(committed) == 1
    assert committed[0][1]["method"] == "streaming"
    assert committed[0][1]["model_id"] == (
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    )
    # The producer is the native runtime regardless of the settings engine the
    # user keeps for post-Stop work: a streaming quick transcript must never be
    # persisted as a WhisperX/local product.
    assert committed[0][1]["engine"] == "nemotron"


def test_stop_auto_improve_preserves_quick_while_starting_final_pass(
    monkeypatch, tmp_path
):
    import audio.io as audio_io
    import gui.web_api as web_api

    api = _quick_stop_api("auto_improve")
    api._last_meeting_glossary = ["Nemotron"]
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(audio_io, "save_session", lambda *args, **kwargs: paths)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    committed = []
    started = []
    api._commit_quick_transcript = lambda *args, **kwargs: committed.append(
        (args, kwargs)
    ) or True
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(committed) == 1
    assert len(started) == 1
    assert started[0][1]["draft_segments"][0].text == "quick text"
    assert started[0][1]["preserved_quality"] == "quick"
    assert "Nemotron" in started[0][1]["glossary_prompt_override"]


def _auto_apply_api(monkeypatch, entries=None):
    """Quick-commit fixture with a combined glossary and auto-apply on.

    Settings.glossary carries the global list; the frozen meeting glossary
    adds a per-meeting term with a variant — the pass sees both shapes.
    """
    import output

    api = _quick_stop_api("ask")
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api._meeting_glossary = [
        {"term": "Nemotron", "variants": ["немотрон"]}
    ]
    api._meeting_template = None
    api._template_apply_undo = None
    api._transcript_content_dirty = False
    api._content_gen = 0
    api._last_analysis = None
    api._analysis_state = "idle"
    api._analysis_error = ""
    api.session = None  # quick commit runs after the capture has stopped
    api._them_name = ""
    api._meeting_title = ""
    api._question_history = []
    api._emit_meeting_history = lambda: None
    monkeypatch.setattr(output, "write_both", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        output, "save_transcription_metadata", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(output, "write_qa_history", lambda *args, **kwargs: None)
    monkeypatch.setattr(output, "save_meeting_title", lambda *args, **kwargs: None)
    return api


def test_quick_commit_auto_apply_rewrites_before_write(monkeypatch):
    import output

    api = _auto_apply_api(monkeypatch)
    api._live_segments = [
        Segment(0, 2, "acme corp и немотрон обсуждены", speaker="me"),
    ]
    written = {}
    monkeypatch.setattr(
        output,
        "write_both",
        lambda segments, **kwargs: written.update(
            texts=[s.text for s in segments]
        ),
    )

    saved = api._commit_quick_transcript(
        list(api._live_segments),
        "meeting_quick",
        {"me": "me.wav", "them": "them.wav"},
        method="chunked",
        model_id="small",
        mode_key="call",
    )

    assert saved is True
    # The applied text is committed AND written: disk and workspace agree.
    assert api._last_segments[0].text == "Acme Corp и Nemotron обсуждены"
    assert written["texts"] == ["Acme Corp и Nemotron обсуждены"]
    # One-level undo holds the pre-apply state; the quick write persisted
    # the applied text, so undo keeps the transcript dirty afterwards.
    assert api._template_apply_undo is not None
    assert api._template_apply_undo["segments"][0].text == (
        "acme corp и немотрон обсуждены"
    )
    assert api._template_apply_undo["saved_after_apply"] is True
    # The quick write already persisted the applied text, so the workspace is
    # NOT dirty — a later save must not delete analysis sidecars generated
    # for the same applied text. Only undo re-dirties (saved_after_apply).
    assert api._transcript_content_dirty is False

    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["glossary_auto_applied"]["applied"] == 2
    assert events["glossary_auto_applied"]["stats"] == {
        "Acme Corp": 1,
        "Nemotron": 1,
    }


def test_quick_commit_auto_apply_off_leaves_transcript(monkeypatch):
    import output

    api = _auto_apply_api(monkeypatch)
    api.settings.glossary_auto_apply = False
    api._live_segments = [Segment(0, 2, "acme corp текст", speaker="me")]
    written = {}
    monkeypatch.setattr(
        output,
        "write_both",
        lambda segments, **kwargs: written.update(
            texts=[s.text for s in segments]
        ),
    )

    api._commit_quick_transcript(
        list(api._live_segments),
        "meeting_quick",
        {"me": "me.wav", "them": "them.wav"},
        method="chunked",
        model_id="small",
        mode_key="call",
    )

    assert api._last_segments[0].text == "acme corp текст"
    assert written["texts"] == ["acme corp текст"]
    assert api._template_apply_undo is None
    assert api._transcript_content_dirty is False
    assert all(
        ev["kind"] != "glossary_auto_applied" for ev in api.poll()
    )


def test_quick_commit_auto_apply_no_match_is_noop(monkeypatch):
    import output

    api = _auto_apply_api(monkeypatch)
    api._live_segments = [Segment(0, 2, "обычный текст", speaker="me")]
    monkeypatch.setattr(
        output,
        "write_both",
        lambda segments, **kwargs: None,
    )

    api._commit_quick_transcript(
        list(api._live_segments),
        "meeting_quick",
        {"me": "me.wav", "them": "them.wav"},
        method="chunked",
        model_id="small",
        mode_key="call",
    )

    assert api._last_segments[0].text == "обычный текст"
    assert api._template_apply_undo is None
    assert api._transcript_content_dirty is False
    assert all(
        ev["kind"] != "glossary_auto_applied" for ev in api.poll()
    )


def test_quick_commit_auto_apply_noop_after_undo_restores_pre_apply(monkeypatch):
    import output

    api = _auto_apply_api(monkeypatch)
    api._live_segments = [Segment(0, 2, "митинг по acme corp", speaker="me")]
    api._meeting_glossary = [{"term": "митап", "variants": ["митинг"]}]
    monkeypatch.setattr(
        output,
        "write_both",
        lambda segments, **kwargs: None,
    )

    api._commit_quick_transcript(
        list(api._live_segments),
        "meeting_quick",
        {"me": "me.wav", "them": "them.wav"},
        method="chunked",
        model_id="small",
        mode_key="call",
    )

    assert api._last_segments[0].text == "митап по Acme Corp"
    assert api._transcript_content_dirty is False
    result = api.undo_template_apply()
    assert result == {"ok": True, "undone": True}
    # Undo persists the pre-apply text before reporting success, so a second
    # manual save is no longer necessary.
    assert api._last_segments[0].text == "митинг по acme corp"
    assert api._transcript_content_dirty is False


def test_quick_commit_freezes_glossary_and_clears_pending_context(monkeypatch):
    import output

    api = _quick_stop_api("ask")
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._meeting_glossary = ["Nemotron"]
    api._meeting_template = {"name": "Terms", "entries": ["Nemotron"]}
    api._them_name = "Alice"
    api._meeting_title = "Planning"
    api._question_history = []
    api._emit_meeting_history = lambda: None
    monkeypatch.setattr(output, "write_both", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        output, "save_transcription_metadata", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(output, "write_qa_history", lambda *args, **kwargs: None)
    monkeypatch.setattr(output, "save_meeting_title", lambda *args, **kwargs: None)

    saved = api._commit_quick_transcript(
        list(api._live_segments),
        "meeting_quick",
        {"me": "me.wav", "them": "them.wav"},
        method="chunked",
        model_id="small",
        mode_key="call",
    )

    assert saved is True
    assert api._last_meeting_glossary == ["Nemotron"]
    assert api._meeting_glossary == []
    assert api._meeting_template is None
    assert api._them_name == ""
    assert api._meeting_title == ""


def test_stop_after_live_failure_runs_full_pass_with_recovery_draft(
    monkeypatch, tmp_path
):
    import audio.io as audio_io
    import gui.web_api as web_api

    api = _quick_stop_api("ask")
    api._live_failed = True
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(audio_io, "save_session", lambda *args, **kwargs: paths)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    started = []
    api._commit_quick_transcript = lambda *args, **kwargs: pytest.fail(
        "an incomplete live transcript must not be committed as quick"
    )
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(started) == 1
    assert started[0][1]["draft_segments"][0].text == "quick text"
    assert "preserved_quality" not in started[0][1]


def test_stop_with_no_quick_text_runs_full_source_fallback(
    monkeypatch, tmp_path
):
    import audio.io as audio_io
    import gui.web_api as web_api

    api = _quick_stop_api("ask")
    api._live_segments = []
    paths = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(audio_io, "save_session", lambda *args, **kwargs: paths)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    api._commit_quick_transcript = lambda *args, **kwargs: pytest.fail(
        "an empty live result is not a complete quick transcript"
    )
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.stop_recording()

    assert result["ok"] is True
    assert api._last_wavs == {key: str(value) for key, value in paths.items()}
    assert len(started) == 1
    assert started[0][1]["draft_segments"] is None


def test_recordings_storage_counts_all_supported_source_audio(monkeypatch, tmp_path):
    import gui.web_api as web_api

    (tmp_path / "one.wav").write_bytes(b"a" * 25)
    (tmp_path / "two.flac").write_bytes(b"a" * 15)
    (tmp_path / "three.opus").write_bytes(b"a" * 10)
    (tmp_path / "transcript.txt").write_bytes(b"b" * 90)
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "RECORDINGS_STORAGE_LIMIT_BYTES", 100)

    state = _recordings_storage_state()

    assert state["bytes"] == 50
    assert state["count"] == 3
    assert state["ratio"] == 0.5
    assert state["over_limit"] is False
    assert state["path"] == str(tmp_path.resolve())


def test_recordings_storage_turns_over_limit_only_above_threshold(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "recording.wav"
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "RECORDINGS_STORAGE_LIMIT_BYTES", 5)
    wav.write_bytes(b"12345")
    assert _recordings_storage_state()["over_limit"] is False

    wav.write_bytes(b"123456")
    assert _recordings_storage_state()["over_limit"] is True


def test_restore_last_recording_accepts_flac_and_legacy_wav(monkeypatch, tmp_path):
    import gui.web_api as web_api

    old = tmp_path / "meeting_old_me.wav"
    current_me = tmp_path / "meeting_new_me.flac"
    current_them = tmp_path / "meeting_new_them.flac"
    for path in (old, current_me, current_them):
        path.write_bytes(b"audio")
    os.utime(old, (1, 1))
    os.utime(current_me, (2, 2))
    os.utime(current_them, (2, 2))
    output_dir = tmp_path / "output"
    output_dir.mkdir(exist_ok=True)
    # BUG-002c: only a recording with a saved transcript is restorable, so
    # the current meeting needs its .json on disk.
    (output_dir / "meeting_new.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", output_dir)
    api = WebApi.__new__(WebApi)
    api._last_wavs = {}

    api._restore_last_recording()

    assert api._last_stem == "meeting_new"
    assert api._last_mode == "call"
    assert api._last_wavs == {
        "me": str(current_me),
        "them": str(current_them),
    }


def test_clear_recordings_removes_source_audio_but_preserves_transcripts(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "meeting_me.wav"
    opus = tmp_path / "meeting_them.opus"
    flac = tmp_path / "meeting_room.flac"
    transcript = tmp_path / "meeting.txt"
    wav.write_bytes(b"audio")
    opus.write_bytes(b"compact")
    flac.write_bytes(b"lossless")
    transcript.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._events = queue.Queue()
    api._last_wavs = {"me": str(wav)}

    result = api.clear_recordings()

    assert result["ok"] is True
    assert result["deleted"] == 3
    assert result["freed_bytes"] == 5 + 7 + 8
    assert not wav.exists()
    assert not opus.exists()
    assert not flac.exists()
    assert transcript.read_text(encoding="utf-8") == "keep"
    assert api._last_wavs == {}


def test_clear_recordings_is_blocked_while_busy(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "active.wav"
    wav.write_bytes(b"audio")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.session = object()
    api._transcribing = False

    result = api.clear_recordings()

    assert result["ok"] is False
    assert wav.exists()


def _cleanup_api(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._events = queue.Queue()
    api._last_wavs = {}
    return api


def test_clear_recordings_uses_root_patchable_storage_state(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _cleanup_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"sentinel": True})

    result = api.clear_recordings()

    assert result["storage"] == {"sentinel": True}


def test_clear_recordings_age_filter_deletes_only_old_files(monkeypatch, tmp_path):
    import os
    import time as time_mod

    old_wav = tmp_path / "old_me.wav"
    recent_wav = tmp_path / "recent_them.opus"
    old_wav.write_bytes(b"a" * 10)
    recent_wav.write_bytes(b"b" * 20)
    recent_time = time_mod.time() - 86400  # one day old: inside the window
    old_time = recent_time - 90 * 86400
    os.utime(old_wav, (old_time, old_time))
    os.utime(recent_wav, (recent_time, recent_time))
    api = _cleanup_api(monkeypatch, tmp_path)

    result = api.clear_recordings(90)

    assert result["ok"] is True
    assert result["deleted"] == 1
    assert result["skipped"] == 1
    assert result["freed_bytes"] == 10
    assert not old_wav.exists()
    assert recent_wav.exists()


def test_clear_recordings_age_filter_none_deletes_everything(monkeypatch, tmp_path):
    import os
    import time as time_mod

    old_wav = tmp_path / "old_me.wav"
    recent_wav = tmp_path / "recent_them.opus"
    old_wav.write_bytes(b"a" * 10)
    recent_wav.write_bytes(b"b" * 20)
    recent_time = time_mod.time() - 86400
    old_time = recent_time - 90 * 86400
    os.utime(old_wav, (old_time, old_time))
    os.utime(recent_wav, (recent_time, recent_time))
    api = _cleanup_api(monkeypatch, tmp_path)

    result = api.clear_recordings()

    assert result["ok"] is True
    assert result["deleted"] == 2
    assert result["skipped"] == 0
    assert not old_wav.exists()
    assert not recent_wav.exists()


def test_clear_recordings_invalid_age_is_rejected(monkeypatch, tmp_path):
    wav = tmp_path / "meeting_me.wav"
    wav.write_bytes(b"audio")
    api = _cleanup_api(monkeypatch, tmp_path)

    for bad in (0, -7, "week"):
        result = api.clear_recordings(bad)

        assert result["ok"] is False
        assert wav.exists()


def test_clear_recordings_stat_failure_is_skipped_when_scoped(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "unknown_me.wav"
    wav.write_bytes(b"audio")
    api = _cleanup_api(monkeypatch, tmp_path)

    class BrokenStat:
        # A real Path always has a name; cleanup compares it with protected
        # draft stems before it stats the file (BUG-048).
        name = "unknown_me.wav"

        def is_file(self):
            return True

        def stat(self):
            raise OSError("vanished")

    import audio.io as audio_io

    monkeypatch.setattr(audio_io, "source_audio_files", lambda directory: [BrokenStat()])

    result = api.clear_recordings(7)

    assert result["ok"] is True
    assert result["deleted"] == 0
    assert result["skipped"] == 1
    assert wav.exists()


def test_configuration_is_locked_during_recording():
    from config import MODES
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api.session = object()
    api._transcribing = False
    api._events = queue.Queue()
    room_label = next(mode.key for mode in MODES if mode.key == "room")

    api.set_mode(room_label)

    assert api.settings.mode == "call"
    event = api.poll()[0]
    assert event["kind"] == "warn"
    assert event["payload"] == {"key": "warn.settingsLocked", "params": {}}


def test_start_recording_is_blocked_during_transcription():
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = True

    result = api.start_recording()

    assert result["ok"] is False
    assert result["error"] == {"key": "error.waitTranscription", "params": {}}


def test_pause_recording_emits_paused_state():
    import audio.capture as capture_mod
    from audio.capture import SessionState

    class FakeSession:
        def __init__(self):
            self.state = SessionState.RECORDING
        def pause(self):
            self.state = SessionState.PAUSED
        def resume(self):
            self.state = SessionState.RECORDING

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._saving_recording = False
    api.session = FakeSession()

    api.pause_recording()

    states = [e["payload"] for e in api.poll() if e["kind"] == "state"]
    assert states == ["paused"], f"expected single 'paused' state, got {states}"


def test_start_recording_refuses_when_local_model_not_downloaded(monkeypatch, tmp_path):
    """start_recording MUST refuse with error.localModelNotDownloaded when
    the active local engine's Whisper size isn't on disk. No silent
    auto-download during recording; the frontend handles explicit consent."""
    import gui.web_api as web_api
    from settings import Settings

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call", engine="local", whisper_model="small")
    api._events = queue.Queue()
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api.session = None
    api._prewarm_thread = None

    result = api.start_recording()
    assert result["ok"] is False
    assert result["error"]["key"] == "error.localModelNotDownloaded"
    assert result["error"]["params"]["name"] == "Whisper small"
    assert all(
        e["kind"] != "state" or e["payload"] != "recording"
        for e in api.poll()
    )


def test_start_recording_refuses_room_mode_without_pyannote(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "groq"
    api._groq_key = "test-key"
    api.settings.mode = "room"

    result = api.start_recording()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.localModelNotDownloaded"
    assert result["error"]["params"]["name"] == "pyannote 3.1"


def test_stop_live_worker_returns_quickly_when_worker_wedged():
    """A wedged live worker (stuck inside whisperx.load_model) must not
    pin the JS bridge for 60 s. _stop_live_worker gives ~2 s and lets the
    daemon finish in the background. The shared engine operation lock keeps
    that live call serialized against final transcription."""
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()

    release = threading.Event()

    class _WedgedThread:
        def is_alive(self):
            return not release.is_set()

        def join(self, timeout=None):
            release.wait(timeout=timeout)

    api._live_thread = _WedgedThread()
    api._live_stop_event = threading.Event()

    start = time.monotonic()
    api._stop_live_worker()
    elapsed = time.monotonic() - start

    assert elapsed < 5.0, (
        f"_stop_live_worker blocked for {elapsed:.1f}s, expected ~2s + slack"
    )
    assert api._live_stop_event.is_set()
    release.set()


def test_clear_recordings_protects_draft_source_audio(monkeypatch, tmp_path):
    import gui.web_api as web_api

    output_dir = tmp_path / "output"
    recordings_dir = tmp_path / "recordings"
    output_dir.mkdir(exist_ok=True)
    recordings_dir.mkdir(exist_ok=True)
    draft_me = recordings_dir / "meeting_draft_me.wav"
    draft_them = recordings_dir / "meeting_draft_them.opus"
    final_me = recordings_dir / "meeting_final_me.wav"
    draft_me.write_bytes(b"a")
    draft_them.write_bytes(b"b")
    final_me.write_bytes(b"cc")
    # A draft whose retry audio must survive the sweep even though its
    # meeting is NOT the one currently open in the workspace.
    (output_dir / "meeting_draft.json").write_text(
        '{"draft": true, "segments": []}', encoding="utf-8"
    )
    (output_dir / "meeting_final.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(web_api, "OUTPUT_DIR", output_dir)
    api = _cleanup_api(monkeypatch, recordings_dir)

    result = api.clear_recordings()

    assert result["ok"] is True
    assert result["deleted"] == 1
    assert result["protected_drafts"] == 2
    assert result["freed_bytes"] == 2
    assert draft_me.exists()
    assert draft_them.exists()
    assert not final_me.exists()


def test_set_them_name_refuses_loaded_draft():
    api = WebApi.__new__(WebApi)
    api._last_transcript_is_draft = True

    result = api._apply_loaded_them_name("meeting_x", "Bob")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.draftNotFinal"


def test_restore_last_recording_prefers_persisted_mode(monkeypatch, tmp_path):
    import gui.web_api as web_api

    me = tmp_path / "meeting_r_me.flac"
    them = tmp_path / "meeting_r_them.flac"
    me.write_bytes(b"audio")
    them.write_bytes(b"audio")
    output_dir = tmp_path / "output"
    output_dir.mkdir(exist_ok=True)
    # Two source tracks would restore as "call"; the sidecar says "room".
    (output_dir / "meeting_r.meta.json").write_text(
        '{"mode": "room", "schema_version": 2}', encoding="utf-8"
    )
    # BUG-002c: the startup restore only picks recordings that have a saved
    # transcript (final or draft).
    (output_dir / "meeting_r.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", output_dir)
    api = WebApi.__new__(WebApi)
    api._last_wavs = {}

    api._restore_last_recording()

    assert api._last_stem == "meeting_r"
    assert api._last_mode == "room"
