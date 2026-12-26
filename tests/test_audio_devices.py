"""What the recorder knows about its devices: kinds, use, and the watcher (REC-008)."""
from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace

import pytest

from audio import device_kind as dk
from audio.device_kind import WINDOWS_DEFAULT, Devices, Endpoint, Used, describe
from audio.devices import DeviceInfo
from gui.web_api import WebApi
from settings import Settings

# As read from the owner's laptop on 2026-12-26 (the USB headset from the registry).
PC = "00000000-0000-0000-ffff-ffffffffffff"
CARD = "2- Senary Audio"
SPEAKERS = Endpoint("out-1", f"Speakers ({CARD})", 1, "dff21ce1-f70f-11d0-b917-00a0c9223196", PC, CARD)
PHONES = Endpoint("out-2", f"Headphones ({CARD})", 3, "dff21ce2-f70f-11d0-b917-00a0c9223196", "a945d00c", CARD)
ARRAY = Endpoint("mic-1", "Microphone Array (2- Intel® Smart Sound Technology for Digital Microphones)",
                 4, "dff21be5-f70f-11d0-b917-00a0c9223196", PC, "2- Intel® Smart Sound Technology")
JACK = Endpoint("mic-2", f"Microphone ({CARD})", 4, "dff21be1-f70f-11d0-b917-00a0c9223196", "9b7c31b9", CARD)
USB_OUT = Endpoint("out-3", "Headset Earphone (Plantronics Blackwire 3225 Series)", 5, "", "61118e00", "Plantronics")
USB_MIC = Endpoint("mic-3", "Headset Microphone (Plantronics Blackwire 3225 Series)", 5, "", "61118e00", "Plantronics")
DESK_MIC = Endpoint("mic-4", "Microphone (Blue Yeti)", 4, "dff21be1-f70f-11d0-b917-00a0c9223196", "77aa", "Yeti")
DISPLAY = Endpoint("out-4", "27B2G5 (HD Audio Driver for Display Audio)", 9, "", PC, "HD Audio")

LAPTOP = Devices((SPEAKERS,), (ARRAY,), SPEAKERS, ARRAY)
PLUGGED = Devices((SPEAKERS, PHONES), (JACK, ARRAY), PHONES, JACK)


# ----------------------------------------------------------------- the kinds
@pytest.mark.parametrize(("output", "kind"), [
    (SPEAKERS, "speakers"), (PHONES, "headphones"), (USB_OUT, "headphones"),
    (DISPLAY, "display"), (Endpoint("x", "Line"), "other"), (None, "other"),
])
def test_the_kind_of_an_output(output, kind):
    assert dk.output_kind(output) == kind


@pytest.mark.parametrize(("microphone", "outputs", "kind"), [
    (ARRAY, (SPEAKERS, PHONES), "built_in"),
    (JACK, (SPEAKERS, PHONES), "headset"),      # one sound card, two containers
    (USB_MIC, (SPEAKERS,), "headset"),
    (DESK_MIC, (SPEAKERS, PHONES), "external"),  # its own device next to headphones
    (JACK, (SPEAKERS,), "external"),            # no headphones: a microphone in the jack
    # A driver that counts the jack as part of the computer: no claim either way.
    (Endpoint("m", "Microphone (Realtek)", 4, "dff21be1-f70f-11d0-b917-00a0c9223196", PC, CARD),
     (PHONES,), "other"),
    (None, (PHONES,), "other"),
])
def test_the_kind_of_a_microphone(microphone, outputs, kind):
    assert dk.microphone_kind(microphone, outputs) == kind


def test_an_endpoint_is_found_by_id_name_or_cut_name():
    assert dk.find(PLUGGED.microphones, "mic-1") is ARRAY
    assert dk.find(PLUGGED.microphones, JACK.name) is JACK
    assert dk.find(PLUGGED.microphones, ARRAY.name[:31]) is ARRAY  # as MME names it
    assert dk.find(PLUGGED.microphones, "Microphone") is None
    twin = Endpoint("mic-9", ARRAY.name + " 2")
    assert dk.find((ARRAY, twin), ARRAY.name[:31]) is None
    assert dk.find(PLUGGED.microphones, "") is None


# --------------------------------------------------------------- the picture
def _parts(picture):
    them = picture["them"]
    return (picture["worn"], picture["boom"], picture["me"]["on"], them and them["on"],
            picture["me"]["moving"], them and them["moving"])


@pytest.mark.parametrize(("devices", "used", "parts"), [
    # worn, boom, voice from the headset, sound of the headphones, moving, moving
    (LAPTOP, Used(), (False, False, False, False, False, False)),
    (PLUGGED, Used(), (True, True, True, True, False, False)),
    # The usual recorder: Windows moves the microphone, the sound follows later.
    (PLUGGED, Used(them=(SPEAKERS.name,)), (True, True, True, False, False, True)),
    # The Rust recorder: every playing output, by id.
    (PLUGGED, Used(me="mic-1", them=("out-1",)), (True, True, False, False, True, True)),
    (PLUGGED, Used(me="mic-2", them=("out-1", "out-2")), (True, True, True, True, False, False)),
    # Pulled out: the microphone is gone for a moment.
    (LAPTOP, Used(me="", them=("out-1",)), (False, False, False, False, True, False)),
    # Headphones without a microphone of their own.
    (Devices((SPEAKERS, PHONES), (ARRAY,), PHONES, ARRAY), Used(), (True, False, False, True, False, False)),
    # The built-in microphone was chosen by name.
    (PLUGGED, Used(me=ARRAY.name[:31], auto_me=False), (True, True, False, True, False, False)),
    # Only the microphone is recorded: the sound in the ears is not.
    (PLUGGED, Used(them=None), (True, True, True, None, False, None)),
    # A headset whose microphone is used while the sound stays on the speakers.
    (Devices((SPEAKERS, USB_OUT), (USB_MIC, ARRAY), SPEAKERS, USB_MIC), Used(),
     (True, True, True, False, False, False)),
])
def test_the_picture_of_the_headset(devices, used, parts):
    assert _parts(describe(devices, used)) == parts


def test_the_picture_names_the_devices_that_are_really_used():
    picture = describe(PLUGGED, Used(me="mic-1", them=("out-1",)))
    assert (picture["me"]["kind"], picture["me"]["name"]) == ("built_in", ARRAY.name)
    assert (picture["them"]["kind"], picture["them"]["name"]) == ("speakers", SPEAKERS.name)
    both = describe(PLUGGED, Used(them=("out-1", "out-2")))
    assert both["them"]["name"] == PHONES.name  # the one Windows uses comes first
    nothing = describe(Devices(), Used())
    assert _parts(nothing) == (False, False, False, False, False, False)


# --------------------------------------------------------------- the watcher
class Meters:
    def __init__(self, devices):
        self.now, self.full_looks = devices, 0

    def default_output_id(self):
        return self.now.output and self.now.output.id

    def default_input_id(self):
        return self.now.microphone and self.now.microphone.id

    def devices(self):
        self.full_looks += 1
        return self.now


@pytest.fixture()
def api(monkeypatch):
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api.settings.loopback_auto = True
    api._events, api.session = queue.Queue(), None
    api._input_choices = [SimpleNamespace(label="mapper", automatic=False, info=None)]
    api._loopback_choices = [SimpleNamespace(label="auto", automatic=True, info=None)]
    return api


def _published(api):
    return [event["payload"] for event in api.poll() if event["kind"] == "audio_devices"]


class Recording:
    """A session as the watcher sees it."""

    def __init__(self, used):
        self.used, self.at, self.state = used, 0.0, SimpleNamespace(name="RECORDING")

    def devices_in_use(self):
        return self.used

    def elapsed(self):
        return self.at


def test_the_picture_is_published_once_and_again_only_when_it_changes(api):
    meters = Meters(LAPTOP)
    for _ in range(5):
        api._audio_devices_look(meters)
    first, = _published(api)
    assert first["worn"] is False and first["marks"] == [] and meters.full_looks == 1
    meters.now = PLUGGED
    api._audio_devices_look(meters)
    second, = _published(api)
    assert second["worn"] and second["me"]["on"] and second["them"]["on"]


def test_a_recording_keeps_the_moments_it_moved(api):
    meters = Meters(LAPTOP)
    api.session = session = Recording(Used(me="mic-1", them=("out-1",)))
    api._audio_devices_look(meters)
    assert _published(api)[-1]["marks"] == []
    # The headset is plugged in: seen at once, no mark until the recording moves.
    meters.now, session.at = PLUGGED, 44.8
    api._audio_devices_look(meters)
    assert _published(api)[-1]["marks"] == []
    session.used, session.at = Used(me="mic-1", them=("out-1", "out-2")), 45.23
    api._audio_devices_look(meters)
    session.used, session.at = Used(me="mic-2", them=("out-1", "out-2")), 46.0
    api._audio_devices_look(meters)
    # Sound and microphone moved within a second: one mark for the headset.
    assert _published(api)[-1]["marks"] == [45.2]
    meters.now = LAPTOP
    session.used, session.at = Used(me="mic-1", them=("out-1",)), 67.4
    api._audio_devices_look(meters)
    assert _published(api)[-1]["marks"] == [45.2, 67.4]
    # They stay with the finished picture and go with the next recording.
    session.state.name = "STOPPED"
    api._audio_devices_look(meters)
    api.session = Recording(Used(me="mic-1", them=("out-1",)))
    api._audio_devices_look(meters)
    assert _published(api)[-1]["marks"] == []


def test_a_device_that_cannot_be_read_is_looked_at_again(api):
    meters = Meters(LAPTOP)

    def busy():
        raise OSError("the device is just leaving")

    meters.devices = busy
    with pytest.raises(OSError):
        api._audio_devices_look(meters)
    del meters.devices
    api._audio_devices_look(meters)
    assert len(_published(api)) == 1


class Check:
    """An open level meter; the test sees what is closed and opened."""

    def __init__(self, channels=("me", "them")):
        self.channels, self.log, self.on_rms = list(channels), [], object()
        self.output = SPEAKERS.name

    def stop(self, keep=None):
        self.log.append(("stop", keep))
        self.channels = [label for label in self.channels if label == keep]

    def add(self, device, label, on_rms):
        assert on_rms is self.on_rms
        self.log.append(("add", device.name))
        self.channels.append(label)
        self.output = device.name.replace(" [Loopback]", "")
        return {}

    def devices_in_use(self, automatic, two_channel):
        return Used(them=(self.output,) if two_channel else None, auto_them=automatic)


def _loopback(name):
    return DeviceInfo(1, f"{name} [Loopback]", "PyAudioWPatch", 2, 0, 48_000.0, True)


def test_before_start_the_meter_follows_a_new_windows_output(api, monkeypatch):
    order = []

    def renew():
        order.append(list(api._sound_check.channels))
        api._loopback_choices = [SimpleNamespace(label="auto 2", automatic=True, info=_loopback(PHONES.name))]

    monkeypatch.setattr(api, "_populate_devices", renew)
    api._sound_check, meters = Check(), Meters(LAPTOP)
    api._audio_devices_look(meters)
    api.poll()
    meters.now = PLUGGED
    api._audio_devices_look(meters)
    # The list is renewed only after the system sound was closed (BUG-116).
    assert order == [["me"]]
    assert api._sound_check.log == [("stop", "me"), ("add", f"{PHONES.name} [Loopback]")]
    events = api.poll()
    assert [event["kind"] for event in events] == ["devices", "audio_devices"]
    assert events[0]["payload"]["loopback"] == "auto 2"
    assert events[1]["payload"]["them"]["on"] is True


@pytest.mark.parametrize("automatic", [True, False])
def test_the_refresh_button_finds_an_output_plugged_in_meanwhile(api, monkeypatch, automatic):
    order = []
    monkeypatch.setattr(api, "_populate_devices", lambda: order.append(list(api._sound_check.channels)))
    monkeypatch.setattr(api, "_admit", lambda *args: SimpleNamespace(ok=True))
    api.settings.loopback_auto = automatic
    api._loopback_choices = [SimpleNamespace(label="auto", automatic=automatic, info=_loopback(PHONES.name))]
    api._sound_check = check = Check()
    assert api.list_devices()["loopback"] == "auto"
    # Read while the meter's system sound was closed; then it listens again.
    assert order == [["me"]]
    assert check.log == [("stop", "me"), ("add", f"{PHONES.name} [Loopback]")]


@pytest.mark.parametrize("change", ["chosen output", "room", "no meter", "recording"])
def test_the_meter_is_left_alone_when_it_has_nothing_to_follow(api, monkeypatch, change):
    monkeypatch.setattr(api, "_populate_devices", lambda: pytest.fail("the list was renewed"))
    api._sound_check = check = Check()
    if change == "chosen output":
        api.settings.loopback_auto = False
    elif change == "room":
        api.settings.mode = "room"
    elif change == "no meter":
        api._sound_check = None
    else:
        api.session = Recording(Used(them=(SPEAKERS.name,)))
    meters = Meters(LAPTOP)
    api._audio_devices_look(meters)
    meters.now = PLUGGED
    api._audio_devices_look(meters)
    assert check.log == []
    assert _published(api)[-1]["worn"] is True


def test_start_reads_the_device_list_without_an_open_loopback(api, monkeypatch):
    # BUG-116: plugged in with the window open, Start pressed at once.
    seen = []
    api._sound_check = check = Check()
    monkeypatch.setattr(api, "_populate_devices", lambda: seen.append(list(check.channels)))
    for name in ("_admission_refusal", "_recording_preflight", "_interview_check_start", "_recording_context_ensure"):
        monkeypatch.setattr(api, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(api, "_choice_info", lambda which, label: None if which == "loopback" else _loopback("mic"))
    assert api._start_recording()["error"]["key"] == "error.needLoopback"
    assert seen == [["me"]]
    # Nothing started: the meter goes on with the microphone.
    assert api._sound_check is check and check.channels == ["me"]


def test_the_watcher_sleeps_while_the_app_is_hidden_and_idle(api, monkeypatch):
    looks, meters = [], Meters(LAPTOP)
    monkeypatch.setattr("audio.output_meters.OutputMeters", lambda: meters)
    monkeypatch.setattr("gui.webapi.audio_devices.WATCH_SECONDS", 0.01)
    monkeypatch.setattr(api, "_audio_devices_look", lambda given: looks.append(given is meters))
    api._window_visible = False
    WebApi._audio_devices_watch.__wrapped__(api)
    time.sleep(0.1)
    assert looks == []
    api._window_visible = True
    WebApi._audio_devices_watch.__wrapped__(api)
    deadline = time.monotonic() + 3
    while len(looks) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(looks) >= 3 and all(looks)
    assert sum(thread.name == "audio-devices" for thread in threading.enumerate()) >= 1
    api._window_visible = False
    api._closing = True


def test_the_choice_can_be_given_back_to_windows(api, monkeypatch):
    mapper = DeviceInfo(0, "Microsoft Sound Mapper - Input", "MME", 2, 0, 44_100.0)
    named = DeviceInfo(4, ARRAY.name[:31], "MME", 2, 0, 44_100.0)
    api._input_choices = [SimpleNamespace(label="array", automatic=False, info=named),
                          SimpleNamespace(label="mapper", automatic=False, info=mapper)]
    api.settings.input_device = {"name": named.name, "hostapi": "MME"}
    api.settings.loopback_auto = False
    monkeypatch.setattr("audio.mic_mode.follows_default", lambda device, inputs=None: device is mapper)
    monkeypatch.setattr(api, "_persist_settings", lambda: None)
    assert api.use_windows_devices() == {"ok": True}
    assert api.settings.input_device == {"name": mapper.name, "hostapi": "MME"}
    assert api.settings.loopback_auto is True
    assert [event["kind"] for event in api.poll()] == ["devices"]


# ------------------------------------------------------------ the recorders
def test_a_capture_stream_names_the_endpoint_it_reads(monkeypatch):
    from audio import capture

    monkeypatch.setattr("audio.mic_mode.follows_default", lambda device, inputs=None: device.name.startswith("Microsoft"))
    mapper = DeviceInfo(0, "Microsoft Sound Mapper - Input", "MME", 2, 0, 44_100.0)
    session = capture.RecordingSession(mapper, _loopback(SPEAKERS.name))
    session.follow_output = True
    assert session.devices_in_use() == Used(WINDOWS_DEFAULT, (SPEAKERS.name,), True, True)
    # A stream opened on an endpoint is bound to it and does not follow Windows.
    session.mic._endpoint = DeviceInfo(9, ARRAY.name, "Windows WASAPI", 2, 0, 48_000.0)
    assert session.devices_in_use().me == ARRAY.name
    chosen = capture.RecordingSession(DeviceInfo(4, ARRAY.name[:31], "MME", 2, 0, 44_100.0), None)
    assert chosen.devices_in_use() == Used(ARRAY.name[:31], None, False, False)


def test_the_rust_recorder_names_what_its_worker_records(monkeypatch, tmp_path):
    from audio.rust_capture import RustRecordingSession

    session = RustRecordingSession(DeviceInfo(0, "Microsoft Sound Mapper - Input", "MME", 2, 0, 44_100.0),
                                   _loopback(SPEAKERS.name), spool_root=tmp_path)
    session.follow_output = True
    session._mic_endpoint = {"id": "mic-2"}
    idle = {"streams": {"me": {"chunks": 0}, "them": {"chunks": 0}}}
    # An older worker does not say: the output that was chosen.
    session._update({"duration": 1.0, **idle})
    assert session.devices_in_use() == Used("mic-2", (SPEAKERS.name,), True, True)
    session._update({"duration": 2.0, **idle, "outputs": ["out-1", "out-2"]})
    assert session.devices_in_use().them == ("out-1", "out-2")
    session._update({"duration": 3.0, **idle, "outputs": [], "stream_errors": {"me": "unplugged"}})
    assert (session.devices_in_use().me, session.devices_in_use().them) == ("", ())
