"""Sound check before Start and the capture envelope during a recording."""
from __future__ import annotations

import queue
from types import SimpleNamespace

import numpy as np
import pytest

from audio.devices import DeviceInfo
from gui.web_api import WebApi
from settings import Settings


def _device(name: str, hostapi: str = "WASAPI", inputs: int = 2) -> DeviceInfo:
    return DeviceInfo(
        index=3, name=name, hostapi=hostapi, max_input_channels=inputs,
        max_output_channels=0, default_sample_rate=48000.0,
    )


@pytest.fixture
def api(monkeypatch):
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.settings.mode = "call"
    api.settings.loopback_auto = False
    api._events = queue.Queue()
    api.session = None
    monkeypatch.setattr(api, "_current_device_label", lambda which: which)
    monkeypatch.setattr(
        api, "_choice_info",
        lambda which, label: _device("Mic") if which == "mic" else _device("Speakers", "PyAudioWPatch"),
    )
    return api


class FakeCheck:
    """Stands in for audio.sound_check.SoundCheck."""

    instances: list["FakeCheck"] = []
    errors: dict[str, str] = {}

    def __init__(self) -> None:
        self.stopped = False
        self.opened: list[str] = []
        FakeCheck.instances.append(self)

    def start(self, mic, loopback, on_rms):
        self.devices = [mic, loopback]
        self.on_rms = on_rms
        self.opened = []
        errors = {}
        for label, device in (("me", mic), ("them", loopback)):
            if device is not None:
                errors.update(self.add(device, label, on_rms))
        return errors

    def add(self, device, label, on_rms):
        self.on_rms = on_rms
        if label == "them":
            self.devices[1] = device
        if label in self.errors:
            return {label: self.errors[label]}
        if label not in self.opened:
            self.opened.append(label)
        return {}

    @property
    def channels(self):
        return list(self.opened)

    def stop(self, keep=None):
        self.opened = [label for label in self.opened if label == keep]
        self.stopped = not self.opened


@pytest.fixture(autouse=True)
def fake_check(monkeypatch):
    FakeCheck.instances = []
    FakeCheck.errors = {}
    monkeypatch.setattr("gui.web_api.SoundCheck", FakeCheck)
    return FakeCheck


def test_sound_check_opens_both_devices_of_a_call(api):
    assert api.sound_check_start() == {"ok": True, "channels": ["me", "them"]}
    check = FakeCheck.instances[0]
    assert [device.name for device in check.devices] == ["Mic", "Speakers"]
    # A second start reuses the running check instead of opening devices again.
    assert api.sound_check_start() == {"ok": True, "channels": ["me", "them"]}
    assert len(FakeCheck.instances) == 1
    assert api.sound_check_stop() == {"ok": True}
    assert check.stopped is True
    assert api.sound_check_stop() == {"ok": True}


def test_sound_check_opens_only_the_microphone_in_a_room(api):
    api.settings.mode = "room"
    assert api.sound_check_start() == {"ok": True, "channels": ["me"]}
    assert FakeCheck.instances[0].devices[1] is None


def test_sound_check_publishes_levels_on_the_meter_scale(api, monkeypatch):
    clock = iter([9.9, 10.0, 10.01, 10.2])  # open time, then three blocks
    monkeypatch.setattr("gui.webapi.sound_check.time.monotonic", lambda: next(clock))
    api.sound_check_start()
    on_rms = FakeCheck.instances[0].on_rms
    api.poll()
    on_rms("me", 0.1)       # published at once: -20 dBFS -> 0.8
    on_rms("me", 1.0)       # inside the 50 ms window: held back
    on_rms("me", 0.001)     # next window publishes the loudest held block
    levels = [event["payload"] for event in api.poll() if event["kind"] == "sound_check_level"]
    assert levels == [
        {"channel": "me", "level": 0.8},
        {"channel": "me", "level": 1.0},
    ]


def test_sound_check_keeps_the_microphone_when_system_sound_fails(api):
    FakeCheck.errors = {"them": "no loopback"}
    assert api.sound_check_start() == {"ok": True, "channels": ["me"]}


def test_sound_check_reports_failure_when_nothing_opens(api):
    FakeCheck.errors = {"me": "busy", "them": "no loopback"}
    result = api.sound_check_start()
    assert result["ok"] is False
    assert result["error"]["key"] == "error.micTestFailed"
    assert FakeCheck.instances[0].stopped is True
    assert getattr(api, "_sound_check", None) is None


def test_sound_check_is_refused_while_the_app_is_busy(api, monkeypatch):
    asked = []

    api._transcribing = True
    assert api.sound_check_start()["ok"] is False
    assert FakeCheck.instances == []
    # A running summary or question must not block the check.
    from gui.webapi.admission import Action
    api._transcribing = False
    api._analyzing = True
    api._asking_question = True
    assert api._admit(Action.SOUND_CHECK).ok is True


def test_sound_check_yields_to_a_recording_that_started_meanwhile(api, monkeypatch):
    from gui.webapi.admission import Admission

    answers = iter([Admission(True), Admission(False, "error.waitCurrentOp", "capture")])
    monkeypatch.setattr(api, "_admit", lambda *args, **kwargs: next(answers))
    result = api.sound_check_start()
    assert result["ok"] is False
    # The probes that opened are closed again and nothing stays registered.
    assert FakeCheck.instances[0].stopped is True
    assert getattr(api, "_sound_check", None) is None


@pytest.mark.parametrize(("hostapi", "held"), [("MME", ["me"]), ("Windows WDM-KS", [])])
@pytest.mark.parametrize("fails", [False, True])
def test_start_keeps_the_microphone_running_until_the_recording_reads_it(api, monkeypatch, hostapi, held, fails):
    # BUG-115: a microphone that starts anew is digitally silent for half a
    # second. Kernel streaming cannot be opened twice, and the system sound
    # must be closed for PortAudio to renew its device list.
    from audio.capture import CaptureError

    monkeypatch.setattr(api, "_choice_info", lambda which, label: (
        _device("Mic", hostapi) if which == "mic" else _device("Speakers", "PyAudioWPatch")))
    for name, value in (("_admission_refusal", None), ("_recording_preflight", None), ("_interview_check_start", None),
                        ("_recording_context_ensure", None)):
        monkeypatch.setattr(api, name, lambda *args, value=value, **kwargs: value)
    assert api.sound_check_start()["ok"]
    check, seen = FakeCheck.instances[0], []

    class Session:
        def __init__(self, mic_device, loopback_device):
            pass

        def start(self):
            seen.append(check.channels)
            raise CaptureError("no device") if fails else RuntimeError("far enough")

    monkeypatch.setattr("audio.rust_capture.selected_session_class", lambda **kwargs: Session)
    if fails:
        assert api._start_recording()["ok"] is False
    else:
        with pytest.raises(RuntimeError, match="far enough"):
            api._start_recording()
    assert seen == [held]
    assert check.stopped is True and api._sound_check is None


def test_sound_check_stop_waits_for_an_open_in_flight(api):
    import threading

    opening = threading.Event()
    release = threading.Event()

    class SlowCheck(FakeCheck):
        def start(self, mic, loopback, on_rms):
            opening.set()
            release.wait(2)
            return super().start(mic, loopback, on_rms)

    import gui.web_api as root
    root.SoundCheck = SlowCheck
    starter = threading.Thread(target=api.sound_check_start)
    starter.start()
    assert opening.wait(2)
    stopped = threading.Event()
    stopper = threading.Thread(target=lambda: (api.sound_check_stop(), stopped.set()))
    stopper.start()
    # Stop cannot slip past the open in flight and leave the probes behind.
    assert not stopped.wait(0.15)
    release.set()
    starter.join(2)
    stopper.join(2)
    assert stopped.is_set()
    assert FakeCheck.instances[0].stopped is True
    assert getattr(api, "_sound_check", None) is None


def test_probe_reports_block_rms_without_keeping_audio():
    from audio.sound_check import _InputProbe

    seen = []
    probe = _InputProbe(_device("Mic"), "me", lambda label, rms, bands: seen.append((label, rms)))
    block = np.full((480, 1), 16384, dtype=np.int16)
    probe._record_samples(block, 480)   # closed probe: ignored
    probe._active = True
    probe._record_samples(block, 480)
    assert seen == [("me", pytest.approx(0.5))]
    assert probe.stream.chunks == []


def test_probe_callbacks_accept_the_overflow_flag_of_capture(monkeypatch):
    # The probes inherit the capture callbacks, which pass ``overflow=``;
    # an override without it raised TypeError on every audio block.
    from audio.sound_check import _InputProbe, _LoopbackProbe

    seen = []
    on_rms = lambda label, rms, bands: seen.append((label, rms))  # noqa: E731
    block = np.full((480, 1), 16384, dtype=np.int16)

    mic = _InputProbe(_device("Mic"), "me", on_rms)
    mic._active = True
    mic._callback(block, 480, None, SimpleNamespace(input_overflow=True))

    loopback = _LoopbackProbe(_device("Speakers", "PyAudioWPatch"), "them", on_rms)
    loopback._active = True
    loopback._capture_channels = 1
    # Status 0x2 is paInputOverflow; the callback swallows exceptions, so
    # only the reported level proves _record_samples ran.
    monkeypatch.setattr(
        "audio.capture.PyAudioLoopbackCaptureStream._continue_flag",
        staticmethod(lambda: 0),
    )
    loopback._pa_callback(block.tobytes(), 480, None, 0x2)

    assert seen == [("me", pytest.approx(0.5)), ("them", pytest.approx(0.5))]


def test_probe_follows_the_recording_choice_of_stream_class():
    from audio.capture import CaptureError
    from audio.sound_check import _InputProbe, _LoopbackProbe, _probe_for

    noop = lambda label, rms, bands: None  # noqa: E731
    assert isinstance(_probe_for(_device("Speakers", "PyAudioWPatch"), "them", noop), _LoopbackProbe)
    assert isinstance(_probe_for(_device("Stereo Mix"), "them", noop), _InputProbe)
    with pytest.raises(CaptureError):
        _probe_for(_device("Speakers", "WASAPI", inputs=0), "them", noop)


def _tone(hz, rate=48000, amplitude=12000):
    time = np.arange(1024) / rate
    return np.rint(amplitude * np.sin(2 * np.pi * hz * time)).astype(np.int16)[:, None]


def test_spectrum_tracks_frequency_independently_of_gain_and_sample_rate():
    from audio.spectrum import meter_spectrum

    for hz, index in [(220, 4), (440, 7), (1760, 13)]:
        for rate in (44100, 48000):
            loud = meter_spectrum(_tone(hz, rate), rate)
            quiet = meter_spectrum(_tone(hz, rate, 1200), rate)
            assert len(loud) == 24 and all(type(x) is int and 0 <= x <= 255 for x in loud)
            assert np.argmax(loud) == index
            assert np.allclose(loud, quiet, atol=1)
    assert meter_spectrum(_tone(440), 48000) != meter_spectrum(_tone(466.16), 48000)


def test_spectrum_keeps_both_notes_and_leaves_samples_untouched(monkeypatch):
    from audio.spectrum import meter_spectrum

    chord = _tone(220) + _tone(1760)
    original = chord.copy()
    bands = meter_spectrum(chord, 48000)
    assert bands[4] > 60 and bands[13] > 100
    assert np.array_equal(chord, original)
    assert meter_spectrum(np.zeros_like(chord), 48000) is None
    assert meter_spectrum(chord[:1], 48000) is None
    assert meter_spectrum(chord, 0) is None
    monkeypatch.setattr(np.fft, "rfft", lambda *a, **kw: 1 / 0)
    assert meter_spectrum(chord, 48000) is None


def test_sound_check_pairs_the_spectrum_with_the_loudest_block_per_channel(api, monkeypatch):
    from audio.sound_check import SoundCheck, _InputProbe, _LoopbackProbe

    monkeypatch.setattr("gui.web_api.SoundCheck", SoundCheck)
    for probe in (_InputProbe, _LoopbackProbe):
        monkeypatch.setattr(probe, "open", lambda self: setattr(self, "_active", True))
    clock = iter([9.9, 10.0, 10.01, 10.02, 10.08])
    monkeypatch.setattr("gui.webapi.sound_check.time.monotonic", lambda: next(clock))
    assert api.sound_check_start()["ok"]
    mic, system = api._sound_check._probes
    mic._callback(_tone(440), 1024, None, None)
    system._capture_channels = 2
    monkeypatch.setattr(system, "_continue_flag", lambda: 0)
    system._pa_callback(np.repeat(_tone(1760), 2, axis=1).tobytes(), 1024, None, 0)
    mic._callback(_tone(220), 1024, None, None)
    mic._callback(_tone(880, amplitude=1200), 1024, None, None)
    levels = [event["payload"] for event in api.poll() if event["kind"] == "sound_check_level"]
    assert [(p["channel"], np.argmax(p["spectrum"])) for p in levels] == [
        ("me", 7), ("them", 13), ("me", 4),
    ]
    assert not mic.stream.chunks and not system.stream.chunks
    api.sound_check_stop()


def test_capture_spectra_expire_without_changing_rms_or_history(api):
    from audio.capture import CapturedStream, Chunk

    def channel(label, hz):
        stream = CapturedStream(label, _device(label), sample_rate=48000)
        stream.chunks.append(Chunk(0.98, 1.0, _tone(hz), rms=0.1))
        return SimpleNamespace(stream=stream)

    session = _session()
    session.mic, session.loopback = channel("me", 220), channel("them", 1760)
    api.session = session
    health = api._channel_health(session, 1.01)
    assert np.argmax(health["me"]["spectrum"]) == 4
    assert np.argmax(health["them"]["spectrum"]) == 13
    assert health["me"]["level"] == health["them"]["level"] == 0.8
    api._note_capture_envelope(session, 1.01, health)
    assert api.get_capture_envelope() == {
        "ok": True, "active": True, "step": 1, "me": [0, 80], "them": [0, 80],
    }
    assert api._channel_health(session, 1.5)["them"]["spectrum"] == []


# ------------------------------------------------------------ capture envelope


def _session(state: str = "RECORDING"):
    return SimpleNamespace(state=SimpleNamespace(name=state))


def _health(me: float, them: float | None):
    return {"me": {"level": me}, "them": None if them is None else {"level": them}}


def test_envelope_keeps_the_loudest_level_of_each_second(api):
    session = _session()
    api.session = session
    api._note_capture_envelope(session, 0.2, _health(0.31, 0.0))
    api._note_capture_envelope(session, 0.7, _health(0.12, 0.5))
    api._note_capture_envelope(session, 3.1, _health(0.9, 0.2))
    assert api.get_capture_envelope() == {
        "ok": True, "active": True, "step": 1,
        "me": [31, 0, 0, 90], "them": [50, 0, 0, 20],
    }


def test_envelope_skips_levels_read_while_paused(api):
    session = _session()
    api.session = session
    api._note_capture_envelope(session, 0.5, _health(0.4, None))
    session.state.name = "PAUSED"
    api._note_capture_envelope(session, 0.5, _health(1.0, None))
    assert api.get_capture_envelope()["me"] == [40]
    # One-channel captures report no "them" ring at all.
    assert api.get_capture_envelope()["them"] is None


def test_envelope_belongs_to_one_recording(api):
    first = _session()
    api.session = first
    api._note_capture_envelope(first, 5.0, _health(0.6, 0.6))
    second = _session()
    api.session = second
    # The previous recording's history is never served for the new one.
    assert api.get_capture_envelope()["active"] is False
    api._note_capture_envelope(second, 0.0, _health(0.2, 0.1))
    assert api.get_capture_envelope()["me"] == [20]
    api.session = None
    assert api.get_capture_envelope() == {
        "ok": True, "active": False, "step": 1, "me": [], "them": None,
    }


def test_sound_check_opens_the_microphone_before_refreshing_devices(api, monkeypatch):
    # Refreshing the device list re-initialises the audio stack (the slow
    # part); the microphone must already be open and reporting by then.
    api.settings.loopback_auto = True
    seen = []
    monkeypatch.setattr(
        api, "_populate_devices",
        lambda: seen.append(list(FakeCheck.instances[-1].opened)),
    )
    monkeypatch.setattr(api, "_device_state", lambda: {})
    assert api.sound_check_start() == {"ok": True, "channels": ["me", "them"]}
    assert seen == [["me"]]


def test_hiding_the_window_closes_the_check_and_tells_the_page(api):
    api.sound_check_start()
    check = FakeCheck.instances[0]
    api.poll()
    api._on_window_hidden()
    assert check.stopped is True
    assert getattr(api, "_sound_check", None) is None
    events = api.poll()
    assert {"kind": "window_visibility", "payload": {"visible": False}} in events
    api._on_window_shown()
    assert {"kind": "window_visibility", "payload": {"visible": True}} in api.poll()


class FakeTray:
    def __init__(self, shows=True):
        self.shows = shows
        self.calls = 0
        self.hint = None

    def set_hide_hint(self, title, message):
        self.hint = (title, message)

    def show_hide_hint(self):
        self.calls += 1
        return self.shows


def test_hide_to_tray_notice_is_shown_once(api, monkeypatch):
    saves = []
    monkeypatch.setattr(api, "_persist_settings", lambda: saves.append(True) or True)
    tray = FakeTray()
    api._tray_controller = tray
    api.settings.tray_hide_hint_seen = False
    assert api.configure_tray_hint("Me/Them", "Still running") == {"ok": True}
    assert tray.hint == ("Me/Them", "Still running")
    api._on_hidden_to_tray()
    api._on_hidden_to_tray()
    assert tray.calls == 1
    assert api.settings.tray_hide_hint_seen is True
    assert saves == [True]


def test_hide_to_tray_notice_waits_until_it_can_be_shown(api, monkeypatch):
    monkeypatch.setattr(api, "_persist_settings", lambda: True)
    tray = FakeTray(shows=False)
    api._tray_controller = tray
    api.settings.tray_hide_hint_seen = False
    api._on_hidden_to_tray()
    # No tray notification support: the next hide tries again.
    assert api.settings.tray_hide_hint_seen is False
    tray.shows = True
    api._on_hidden_to_tray()
    assert api.settings.tray_hide_hint_seen is True
