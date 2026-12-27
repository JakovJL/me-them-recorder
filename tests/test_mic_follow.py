"""The recording stays on the microphone Windows uses, or the one chosen (BUG-118)."""
from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from audio import capture, devices, mic_follow, mic_mode
from audio.capture import CaptureStream, RecordingSession
from audio.mic_follow import (
    MIC_CONFIRM_SECONDS,
    MIC_DEAD_SECONDS,
    MIC_LOOK_SECONDS,
    MIC_RETRY_MAX_SECONDS,
    MIC_SETTLE_SECONDS,
    MicFollower,
)

RATE, BLOCK = 48_000, 1_024
MAPPER = "Microsoft Sound Mapper - Input"
LAPTOP = "Microphone Array (2- Intel® Smart Sound Technology for Digital Microphones)"
HEADSET = "Microphone (2- Senary Audio)"
RENEWAL_SECONDS = 0.15
# What a stream delivers tells which microphone it reads.
SOUND = {LAPTOP: 100, HEADSET: 200}


class PortAudioError(Exception):
    pass


class World:
    """Windows with a headset to plug in and out, and the PortAudio in front of it."""

    PortAudioError = PortAudioError

    def __init__(self):
        self.now = 1_000.0
        self.plugged, self.default = [LAPTOP], LAPTOP
        self.wrong = False       # Windows puts a moved stream back on the laptop's microphone
        self.refuse = set()      # endpoints that do not open
        self.tells = True        # whether Windows names the readers
        self.quiet = False       # new streams deliver nothing by themselves
        self.streams, self.asked, self.renewals, self.running = [], 0, 0, True
        self._read_list()

    # PortAudio -----------------------------------------------------------------
    def _read_list(self):
        names = [(MAPPER, "MME"), *((name[:31], "MME") for name in self.plugged),
                 *((name, "Windows WASAPI") for name in self.plugged)]
        self.listed = [devices.DeviceInfo(index, name, api, 1, 0, 48_000.0)
                       for index, (name, api) in enumerate(names)]

    def _terminate(self):
        assert not self.open(), "PortAudio would close a running stream"
        if not self.running:
            raise PortAudioError("PortAudio not initialized")
        self.running = False

    def _initialize(self):
        self.running, self.renewals = True, self.renewals + 1
        self.now += RENEWAL_SECONDS
        self._read_list()

    def InputStream(self, **kwargs):  # noqa: N802 - sounddevice's name
        return Stream(self, **kwargs)

    @staticmethod
    def WasapiSettings(**kwargs):  # noqa: N802
        return SimpleNamespace(kwargs=kwargs, _streaminfo=SimpleNamespace(streamOption=0))

    def open(self):
        return [stream for stream in self.streams if stream.state == "running"]

    # Windows -------------------------------------------------------------------
    def default_input_name(self):
        return self.default

    def microphones(self):
        self.asked += 1
        read = {stream.reads for stream in self.open()} if self.tells else set()
        return {name: ({os.getpid(), 77} if name in read else {77}) for name in self.plugged}

    def close(self):
        pass

    def plug(self, name=HEADSET):
        self.plugged.append(name)
        self.default = name
        self._route(LAPTOP if self.wrong else name)

    def unplug(self, name=HEADSET):
        self.plugged.remove(name)
        self.default = LAPTOP if LAPTOP in self.plugged else None
        self._route(self.default)

    def _route(self, name):
        for stream in self.open():
            if stream.routed:
                stream.reads = name
            elif stream.reads not in self.plugged:
                stream.reads = None  # its endpoint is gone


class Stream:
    """One PortAudio input stream; ``World.streams`` keeps them in order."""

    def __init__(self, world, **kwargs):
        self.world, self.kwargs, self.state = world, kwargs, "new"
        device = next(item for item in world.listed if item.index == kwargs["device"])
        self.routed = device.name == MAPPER
        self.raw = getattr(getattr(kwargs.get("extra_settings"), "_streaminfo", None), "streamOption", 0) == 1
        name = next((item for item in world.plugged if item.startswith(device.name)), None)
        self.reads = (LAPTOP if world.wrong else world.default) if self.routed else name
        if self.reads is None or self.reads in world.refuse and not self.routed:
            raise PortAudioError("the device does not open")
        world.streams.append(self)

    def start(self):
        self.state = "running"
        if not self.world.quiet:
            # The first block of a new stream arrives by itself.
            threading.Timer(0.005, self.push).start()

    def push(self):
        if self.state == "running" and self.reads is not None:
            block = np.full((BLOCK, 1), SOUND[self.reads], dtype=np.int16)
            self.kwargs["callback"](block, BLOCK, None, None)

    def abort(self):
        self.state = "stopped"

    stop = abort

    def close(self):
        self.state = "closed"


@pytest.fixture()
def world(monkeypatch):
    world = World()
    monkeypatch.delenv("ME_THEM_AUDIO_MIC_RAW", raising=False)
    monkeypatch.setattr(mic_mode, "_memory", {})
    monkeypatch.setattr(mic_mode, "ensure_com", lambda: None)
    monkeypatch.setattr(mic_mode, "_default_input_name", lambda: world.default)
    monkeypatch.setattr(mic_mode, "other_readers", lambda endpoint, own=(): frozenset())
    monkeypatch.setattr(mic_follow, "windows", lambda: world)
    monkeypatch.setattr(devices, "_sd", lambda: world)
    monkeypatch.setattr(devices, "list_input_devices", lambda: list(world.listed))
    monkeypatch.setattr(devices, "_renewals", 0)
    monkeypatch.setattr(devices, "_streams", 0)
    monkeypatch.setattr(capture.time, "monotonic", lambda: world.now)
    yield world
    assert devices.open_streams() == 0 and not world.open()


def _run(world, stream, seconds):
    """Let the streams deliver and look as often as the thread does."""
    look_at = world.now + MIC_LOOK_SECONDS
    for _ in range(round(seconds * RATE / BLOCK)):
        world.now += BLOCK / RATE
        for running in world.open():
            running.push()
        if world.now >= look_at:
            look_at += MIC_LOOK_SECONDS
            stream._look(stream._follower)


@pytest.fixture()
def recording(world, monkeypatch):
    """A recording of the default microphone; the test looks after it itself."""
    monkeypatch.setattr(CaptureStream, "_keep_in_place", lambda self, closed: None)
    session = RecordingSession(world.listed[0], None)
    session.start()
    session.mic._follower = MicFollower(world)
    session.run = lambda seconds: _run(world, session.mic, seconds)
    session.hears = lambda: int(session.mic.stream.chunks[-1].samples[0, 0])
    yield session
    session.stop()


# ----------------------------------------------------------------- the decision
class Told:
    """What Windows answers in a test of the decision alone."""

    def __init__(self, default=LAPTOP, read=LAPTOP):
        self.default, self.read, self.plugged, self.asked = default, read, [LAPTOP, HEADSET], 0

    def default_input_name(self):
        return self.default

    def microphones(self):
        self.asked += 1
        return {name: {os.getpid()} if name == self.read else {77} for name in self.plugged}


def test_a_stream_that_windows_moves_in_time_is_left_alone():
    windows = Told()
    follower = MicFollower(windows)
    assert follower.look(0.0, None, False) is None and follower.heard == LAPTOP
    windows.default, windows.read = HEADSET, None
    assert follower.look(0.5, None, False) is None and follower.heard == ""
    windows.read = HEADSET
    for step in range(2, 60):
        assert follower.look(step / 2, None, False) is None and follower.heard == HEADSET


def test_a_stream_left_on_another_microphone_is_noticed_after_a_second():
    # The second connection of 2026-12-26: nothing is read for 0.7 s, then the
    # laptop's microphone again.
    windows = Told()
    follower = MicFollower(windows)
    follower.look(36.5, None, False)
    windows.default, windows.read = HEADSET, None
    assert follower.look(37.0, None, False) is None
    windows.read = LAPTOP
    assert follower.look(37.5, None, False) is None and follower.heard == LAPTOP
    assert follower.look(37.0 + MIC_SETTLE_SECONDS, None, False) == HEADSET


def test_a_stream_opened_on_an_endpoint_follows_at_once():
    windows = Told(default=HEADSET)
    follower = MicFollower(windows)
    assert follower.look(0.0, HEADSET, False) is None
    windows.default = LAPTOP
    assert follower.look(0.5, HEADSET, False) == LAPTOP
    assert follower.look(1.0, LAPTOP, False) is None
    assert windows.asked == 0  # it can read nothing else


@pytest.mark.parametrize("bound", [None, LAPTOP])
def test_a_stream_that_stopped_is_opened_again(bound):
    follower = MicFollower(Told())
    assert follower.look(0.0, bound, False) is None
    assert follower.look(MIC_DEAD_SECONDS + 0.5, bound, True) == LAPTOP


def test_without_any_microphone_there_is_nothing_to_open():
    windows = Told(default=None, read=None)
    follower = MicFollower(windows)
    assert [follower.look(second, HEADSET, True) for second in range(100)] == [None] * 100
    windows.default = HEADSET
    assert follower.look(100.0, HEADSET, True) == HEADSET


def test_attempts_that_fail_become_rarer_until_something_changes():
    windows = Told(default=HEADSET)
    follower, tried = MicFollower(windows), []
    for step in range(400):
        if follower.look(step / 2, LAPTOP, False) is not None:
            tried.append(step / 2)
            follower.failed(step / 2)
    assert tried[:6] == [0.0, 1.0, 3.0, 7.0, 15.0, 31.0]
    assert max(b - a for a, b in zip(tried, tried[1:])) == MIC_RETRY_MAX_SECONDS
    # The headset is pulled out and plugged in again: worth a new attempt.
    windows.default = LAPTOP
    assert follower.look(200.0, LAPTOP, False) is None
    windows.default = HEADSET
    assert follower.look(200.5, LAPTOP, False) == HEADSET
    follower.failed(200.5)
    # So is another microphone.
    windows.default = "USB"
    assert follower.look(201.0, LAPTOP, False) == "USB"


def test_a_stream_is_trusted_when_windows_does_not_name_the_reader():
    follower = MicFollower(Told(read=None))
    assert [follower.look(second / 2, None, False) for second in range(200)] == [None] * 200
    assert follower.heard is None


def test_a_stream_that_leaves_later_is_noticed_too():
    windows = Told(default=HEADSET, read=HEADSET)
    follower = MicFollower(windows)
    assert follower.look(0.0, None, False) is None and follower.heard == HEADSET
    windows.read = LAPTOP  # without any change of the default microphone
    noticed = next(step / 2 for step in range(100) if follower.look(step / 2, None, False))
    assert noticed <= MIC_CONFIRM_SECONDS + MIC_SETTLE_SECONDS


def test_windows_is_seldom_asked_while_all_is_well():
    windows = Told()
    follower = MicFollower(windows)
    for step in range(120):
        follower.look(step / 2, None, False)
    assert windows.asked <= 60 / MIC_CONFIRM_SECONDS + 1


def test_a_microphone_chosen_by_name_waits_for_its_own_return():
    windows = Told(read=None)
    follower = MicFollower(windows, HEADSET)
    assert follower.look(0.0, None, False) is None  # whatever Windows uses
    windows.plugged = [LAPTOP]
    assert follower.look(10.0, None, True) is None
    windows.plugged = [LAPTOP, HEADSET]
    assert follower.look(10.5, None, True) == HEADSET


# ---------------------------------------------------------------- the recording
def test_the_owners_test_with_the_headset(world, recording):
    """2026-12-26: plugged in three times, and Windows was right only once."""
    recording.run(25)
    assert recording.hears() == SOUND[LAPTOP]
    world.plug()
    recording.run(1)
    assert recording.hears() == SOUND[HEADSET] and recording.mic.endpoint_in_use() == HEADSET
    assert len(world.streams) == 1  # Windows did it
    recording.run(4)
    world.unplug()
    recording.run(6)
    assert recording.hears() == SOUND[LAPTOP]

    world.wrong = True
    world.plug()
    recording.run(0.6)
    # Not a word about the headset while the laptop is being recorded.
    assert recording.hears() == SOUND[LAPTOP] and recording.mic.endpoint_in_use() == LAPTOP
    recording.run(1.2)
    assert recording.hears() == SOUND[HEADSET] and recording.mic.endpoint_in_use() == HEADSET
    # What is said now stands at its own time in the recording.
    assert recording.mic.stream.chunks[-1].t_end == pytest.approx(recording.elapsed(), abs=0.03)
    recording.run(5)
    world.unplug()
    recording.run(1)
    assert recording.hears() == SOUND[LAPTOP] and recording.mic.endpoint_in_use() == LAPTOP
    world.plug()
    recording.run(1)
    assert recording.hears() == SOUND[HEADSET]
    recording.run(90)
    assert recording.hears() == SOUND[HEADSET]

    # The headset was new to PortAudio once; later streams start next to the old.
    assert world.renewals == 1 and len(world.open()) == 1
    chunks = recording.mic.stream.chunks
    assert all(a.t_end <= b.t_start + 1e-9 for a, b in zip(chunks, chunks[1:]))
    assert chunks[-1].t_end == pytest.approx(recording.elapsed(), abs=0.05)
    # The voice is lost while the list is read, and when the headset is pulled
    # out of a stream opened on it, until the next look.
    assert recording.mic.stream.gap_seconds == pytest.approx(
        RENEWAL_SECONDS + MIC_LOOK_SECONDS, abs=0.05,
    )


def test_a_known_headset_takes_over_without_a_hole(world, recording):
    world.plug()
    world.unplug()
    world._read_list()
    world.listed.append(devices.DeviceInfo(9, HEADSET, "Windows WASAPI", 1, 0, 48_000.0))
    world.wrong = True
    recording.run(2)
    world.plug()
    recording.run(2)
    assert recording.hears() == SOUND[HEADSET]
    assert world.renewals == 0 and [stream.kwargs["device"] for stream in world.streams] == [0, 9]
    assert recording.mic.stream.gap_seconds == pytest.approx(0.0, abs=0.03)
    direct = world.streams[-1]
    assert not direct.raw and direct.kwargs["latency"] == capture.ENDPOINT_LATENCY_SECONDS


def test_the_next_recording_does_not_rely_on_windows_again(world, recording):
    world.wrong = True
    world.plug()
    recording.run(3)
    recording.stop()
    world.streams.clear()
    again = RecordingSession(devices.DeviceInfo(0, MAPPER, "MME", 1, 0, 48_000.0), None)
    again.start()
    try:
        assert [stream.reads for stream in world.streams] == [HEADSET]
        assert again.mic.endpoint_in_use() == HEADSET
    finally:
        again.stop()


def test_a_headset_that_does_not_open_leaves_the_recording_running(world, recording):
    world.wrong = True
    world.refuse = {HEADSET}
    world.plug()
    recording.run(60)
    # Its list was read again once, not every time: that costs a hole.
    assert recording.hears() == SOUND[LAPTOP] and world.renewals == 1
    assert recording.mic.endpoint_in_use() == LAPTOP
    assert recording.mic.stream.gap_seconds < 0.5
    world.refuse = set()
    recording.run(MIC_RETRY_MAX_SECONDS + 1)
    assert recording.hears() == SOUND[HEADSET]


def test_the_list_is_not_renewed_under_another_open_stream(world, recording):
    # The level meter closes only when the recording runs.
    world.wrong = True
    world.plug()
    devices.stream_opening()
    try:
        recording.run(3)
        assert world.renewals == 0 and recording.hears() == SOUND[LAPTOP]
        assert len(world.streams) == 1  # nor closed for nothing
    finally:
        devices.stream_closed()
    recording.run(4)
    assert world.renewals == 1 and recording.hears() == SOUND[HEADSET]


def test_a_stream_that_died_is_opened_again(world, recording):
    recording.run(2)
    world.streams[0].reads = None  # the driver restarted; Windows says nothing
    recording.run(3)
    assert recording.hears() == SOUND[LAPTOP] and world.streams[0].state == "closed"


def test_a_failure_in_between_does_not_end_the_following(world, recording, monkeypatch):
    monkeypatch.setattr(mic_mode, "named_endpoint", lambda name: 1 / 0)
    world.wrong = True
    world.plug()
    recording.run(3)
    assert recording.hears() == SOUND[LAPTOP] and not recording.mic._moving


def test_a_headset_microphone_chosen_by_name_comes_back(world, monkeypatch):
    world.plug()
    world._read_list()
    monkeypatch.setattr(CaptureStream, "_keep_in_place", lambda self, closed: None)
    chosen = next(item for item in world.listed if item.hostapi == "MME" and item.name == HEADSET)
    session = RecordingSession(chosen, None)
    session.start()
    try:
        session.mic._follower = MicFollower(world, HEADSET)
        _run(world, session.mic, 3)
        world.unplug()
        before = len(session.mic.stream.chunks)
        _run(world, session.mic, 20)
        # Nobody else's voice is recorded instead.
        assert len(session.mic.stream.chunks) == before
        world.plug()
        _run(world, session.mic, 3)
        assert int(session.mic.stream.chunks[-1].samples[0, 0]) == SOUND[HEADSET]
    finally:
        session.stop()


# ------------------------------------------------------------------- the thread
def _soon(condition, timeout=3.0):
    deadline = time.perf_counter() + timeout
    while not condition():
        if time.perf_counter() > deadline:
            return False
        time.sleep(0.005)
    return True


def _followers():
    return [thread for thread in threading.enumerate() if thread.name == "capture-mic-follow"]


def test_the_level_meter_follows_too_and_stops_with_the_check(world, monkeypatch):
    from audio.sound_check import SoundCheck

    monkeypatch.setattr(mic_follow, "MIC_LOOK_SECONDS", 0.01)
    before, check, levels = len(_followers()), SoundCheck(), []
    assert check.start(world.listed[0], None, lambda *args: levels.append(args)) == {}
    world.wrong = True
    assert _soon(lambda: check.devices_in_use(True, False).me == LAPTOP)
    world.plug()
    assert _soon(lambda: check._probes[0]._follower._wanted == HEADSET)
    world.now += MIC_SETTLE_SECONDS
    assert _soon(lambda: check.devices_in_use(True, False).me == HEADSET)
    heard = len(levels)
    world.streams[-1].push()
    assert len(levels) > heard
    check.stop()
    assert _soon(lambda: len(_followers()) == before)


def test_stop_during_the_move_leaves_no_stream_open(world, monkeypatch):
    monkeypatch.setattr(mic_follow, "MIC_LOOK_SECONDS", 0.01)
    world.plug()
    world.unplug()
    world.listed.append(devices.DeviceInfo(9, HEADSET, "Windows WASAPI", 1, 0, 48_000.0))
    session = RecordingSession(world.listed[0], None)
    session.start()
    world.quiet = world.wrong = True  # the new stream is waited for
    world.plug()
    assert _soon(lambda: session.mic._follower is not None and session.mic._follower._apart_since is not None)
    world.now += MIC_SETTLE_SECONDS
    assert _soon(lambda: len(world.streams) == 2)
    session.stop()
    assert _soon(lambda: not session.mic._moving)
    assert not world.open()


def test_a_driver_that_hangs_does_not_keep_the_recording_from_ending(world, monkeypatch):
    monkeypatch.setattr(mic_follow, "MIC_LOOK_SECONDS", 0.01)
    monkeypatch.setattr(capture, "MOVE_WAIT_SECONDS", 0.05)
    world.wrong = True
    session = RecordingSession(world.listed[0], None)
    session.start()
    assert _soon(lambda: session.mic.stream.chunks)
    # The stream of a pulled out headset does not come back from closing.
    released, first = threading.Event(), world.streams[0]
    first.abort = lambda: released.wait(5)
    world.plug()
    assert _soon(lambda: session.mic._follower is not None and session.mic._follower._apart_since is not None)
    world.now += MIC_SETTLE_SECONDS
    assert _soon(lambda: session.mic._moving)
    began = time.perf_counter()
    session.stop()
    assert time.perf_counter() - began < 2 and session.mic.stream.chunks
    released.set()
    assert _soon(lambda: devices.open_streams() == 0)
    assert not world.open()


@pytest.mark.parametrize("where", ["windows", "answer"])
def test_a_windows_that_cannot_be_asked_does_not_disturb_the_recording(world, monkeypatch, caplog, where):
    def broken():
        raise ValueError("no Core Audio")

    caplog.set_level("INFO")
    monkeypatch.setattr(mic_follow, "MIC_LOOK_SECONDS", 0.01)
    monkeypatch.setattr(mic_follow if where == "windows" else world,
                        "windows" if where == "windows" else "default_input_name", broken)
    session = RecordingSession(world.listed[0], None)
    session.start()
    assert _soon(lambda: session.mic.stream.chunks and "followed" in caplog.text)
    assert session.mic.endpoint_in_use() == "windows-default"
    world.streams[0].push()
    session.stop()
    assert len(session.mic.stream.chunks) == 2


# -------------------------------------------------------------- the device list
def test_the_list_is_read_again_only_without_open_streams(world):
    world.plugged.append(HEADSET)
    devices.stream_opening()
    assert devices.renew_inputs() is False and world.renewals == 0
    devices.stream_closed()
    assert devices.renew_inputs() is True
    assert HEADSET in [item.name for item in world.listed]


def test_a_renewal_that_stopped_half_way_can_be_repeated(world):
    world.running = False
    assert devices.renew_inputs() is True and world.running


def test_a_device_is_found_at_its_new_place_in_a_renewed_list(world):
    world.plugged = [HEADSET, LAPTOP]
    world._read_list()
    laptop = next(item for item in world.listed if item.name == LAPTOP)
    assert devices.current(laptop) is laptop  # nothing was renewed yet
    world.plugged = [LAPTOP]
    devices.renew_inputs()
    found = devices.current(laptop)
    assert found.name == LAPTOP and found.index != laptop.index
    with pytest.raises(devices.DeviceError):
        devices.current(devices.DeviceInfo(1, HEADSET[:31], "MME", 1, 0, 48_000.0))
