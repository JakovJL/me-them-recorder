"""Automatic system sound follows the output the call plays on (BUG-100).

The 2026-12-03 13:01 recording captured the monitor's speakers (the Windows
default at Start) for an hour while the call played on a USB headset: 404
``me`` lines and no ``them``. These tests drive the follower's decisions and
the loopback move without Windows audio.
"""
from __future__ import annotations

import sys
import threading
import types

import numpy as np

from audio import capture, devices
from audio.capture import (
    PyAudioLoopbackCaptureStream,
    RecordingSession,
    SessionState,
    _LinearResampler,
)
from audio.output_follow import (
    FOLLOW_ACTIVE_POLLS,
    FOLLOW_POLL_SECONDS,
    FOLLOW_QUIET_SECONDS,
    FOLLOW_QUIET_SECONDS_TO_DEFAULT,
    FOLLOW_RETRY_SECONDS,
    ActiveOutputTracker,
    OutputFollower,
    endpoint_name,
)

MONITOR = "27B2G5 (HD Audio Driver for Display Audio)"
HEADSET = "Headset Earphone (Plantronics Blackwire 3225 Series)"
SPEAKERS = "Speakers (Senary Audio)"


def _run(tracker, start, end, peaks_at, default_at=lambda t: MONITOR):
    """Poll the tracker from ``start`` to ``end``; return (time, target) of the first move."""
    steps = int(round((end - start) / FOLLOW_POLL_SECONDS))
    for step in range(steps + 1):
        now = start + step * FOLLOW_POLL_SECONDS
        target = tracker.observe(now, peaks_at(now), default_at(now))
        if target is not None:
            return now, target
    return None


def test_loopback_names_map_to_endpoints():
    assert endpoint_name(f"{HEADSET} [Loopback]") == HEADSET
    assert endpoint_name("Stereo Mix (Realtek)") == "Stereo Mix (Realtek)"


def test_call_on_a_non_default_headset_moves_capture_after_the_monitor_falls_silent():
    """The 13:01 case: the monitor played ~10 s at Start, then the call ran on the headset."""
    tracker = ActiveOutputTracker(MONITOR, now=0.0)

    def peaks(now):
        return {
            MONITOR: 0.2 if now < 10.0 else 0.0,
            HEADSET: 0.3 if now >= 10.0 else 0.0,
        }

    moved = _run(tracker, 0.0, 60.0, peaks)

    assert moved is not None
    when, target = moved
    assert target == HEADSET
    assert when >= 10.0 + FOLLOW_QUIET_SECONDS - FOLLOW_POLL_SECONDS
    assert when <= 10.0 + FOLLOW_QUIET_SECONDS + 1.0


def test_an_endpoint_that_never_played_is_left_quickly():
    tracker = ActiveOutputTracker(MONITOR, now=0.0)

    moved = _run(tracker, 0.0, 30.0, lambda now: {MONITOR: 0.0, HEADSET: 0.3})

    assert moved is not None
    when, target = moved
    assert target == HEADSET
    assert when <= FOLLOW_QUIET_SECONDS_TO_DEFAULT + 0.5


def test_default_changing_to_the_headset_mid_call_moves_capture_fast():
    tracker = ActiveOutputTracker(MONITOR, now=0.0)

    def peaks(now):
        return {
            MONITOR: 0.2 if now < 20.0 else 0.0,
            HEADSET: 0.2 if now >= 20.0 else 0.0,
        }

    moved = _run(
        tracker, 0.0, 60.0, peaks,
        default_at=lambda now: MONITOR if now < 20.0 else HEADSET,
    )

    assert moved is not None
    when, target = moved
    assert target == HEADSET
    assert 20.0 + FOLLOW_QUIET_SECONDS_TO_DEFAULT - FOLLOW_POLL_SECONDS <= when <= 25.0


def test_a_notification_blip_on_another_output_never_moves_capture():
    tracker = ActiveOutputTracker(HEADSET, now=0.0)

    def peaks(now):
        blip = 0.5 if 30.0 <= now < 30.0 + (FOLLOW_ACTIVE_POLLS - 2) * FOLLOW_POLL_SECONDS else 0.0
        return {HEADSET: 0.0, SPEAKERS: blip}

    assert _run(tracker, 0.0, 60.0, peaks, default_at=lambda now: HEADSET) is None


def test_sound_elsewhere_while_the_call_plays_keeps_capture():
    tracker = ActiveOutputTracker(HEADSET, now=0.0)

    assert _run(
        tracker, 0.0, 60.0, lambda now: {HEADSET: 0.2, SPEAKERS: 0.2},
        default_at=lambda now: SPEAKERS,
    ) is None


def test_an_unplugged_endpoint_is_replaced_by_the_default_output():
    tracker = ActiveOutputTracker(HEADSET, now=0.0)
    tracker.observe(0.0, {HEADSET: 0.2, SPEAKERS: 0.0}, HEADSET)

    assert tracker.observe(1.0, {SPEAKERS: 0.0}, SPEAKERS) == SPEAKERS


def test_a_failed_move_waits_before_retrying():
    tracker = ActiveOutputTracker(MONITOR, now=0.0)
    moved = _run(tracker, 0.0, 30.0, lambda now: {MONITOR: 0.0, HEADSET: 0.3})
    assert moved is not None
    when, target = moved
    tracker.failed(target, when)

    retry = _run(tracker, when + FOLLOW_POLL_SECONDS, when + 60.0,
                 lambda now: {MONITOR: 0.0, HEADSET: 0.3})

    assert retry is not None
    assert retry[0] >= when + FOLLOW_RETRY_SECONDS


def test_after_a_move_the_new_endpoint_is_current():
    tracker = ActiveOutputTracker(MONITOR, now=0.0)
    tracker.moved(HEADSET, 5.0)

    assert tracker.current == HEADSET
    assert _run(tracker, 5.0, 30.0, lambda now: {MONITOR: 0.0, HEADSET: 0.3}) is None


def test_follower_moves_through_the_session_switch_and_closes_its_meters():
    snapshots = types.SimpleNamespace(
        peaks={MONITOR: 0.0, HEADSET: 0.3}, default=MONITOR,
    )
    closed = threading.Event()
    switched = threading.Event()
    calls = []

    class FakeMeters:
        def read(self):
            return snapshots

        def close(self):
            closed.set()

    clock = {"now": 0.0}

    def tick():
        clock["now"] += FOLLOW_POLL_SECONDS
        return clock["now"]

    def switch(target):
        calls.append(target)
        switched.set()
        return True

    follower = OutputFollower(
        MONITOR, switch, meters_factory=FakeMeters, poll_seconds=0.001, clock=tick,
    )
    follower.start()
    assert switched.wait(5.0)
    follower.stop()

    assert calls[0] == HEADSET
    assert len(calls) == 1, "after the move the headset is current: no second move"
    assert closed.is_set()


def test_follower_without_core_audio_gives_up_quietly():
    def broken():
        raise OSError("no Core Audio")

    follower = OutputFollower(MONITOR, lambda target: True, meters_factory=broken)
    follower.start()
    follower.stop()


# ---------------------------------------------------------------- capture


class _FakePaStream:
    def __init__(self, owner, kwargs):
        self.owner = owner
        self.kwargs = kwargs
        self.active = False
        self.closed = False

    def start_stream(self):
        self.active = True

    def is_active(self):
        return self.active

    def stop_stream(self):
        self.active = False

    def close(self):
        self.closed = True


class _FakePyAudioModule(types.ModuleType):
    paInt16 = 8
    paContinue = 0

    def __init__(self, endpoints):
        super().__init__("pyaudiowpatch")
        self.endpoints = endpoints  # list of (index, name, rate)
        self.opened: list[_FakePaStream] = []
        self.live_instances = 0
        module = self

        class PyAudio:
            def __init__(self):
                module.live_instances += 1

            def get_default_wasapi_loopback(self):
                return {"index": module.endpoints[0][0]}

            def get_loopback_device_info_generator(self):
                return iter([
                    {"index": index, "name": f"{name} [Loopback]",
                     "maxInputChannels": 2, "defaultSampleRate": rate}
                    for index, name, rate in module.endpoints
                ])

            def open(self, **kwargs):
                stream = _FakePaStream(self, kwargs)
                module.opened.append(stream)
                return stream

            def terminate(self):
                module.live_instances -= 1

        self.PyAudio = PyAudio


def _loopback(index, name, rate=48000.0):
    return devices.DeviceInfo(
        index=index, name=f"{name} [Loopback]", hostapi="PyAudioWPatch",
        max_input_channels=2, max_output_channels=0,
        default_sample_rate=rate, is_loopback=True,
    )


def _mic():
    return devices.DeviceInfo(
        index=1, name="mic", hostapi="MME", max_input_channels=1,
        max_output_channels=0, default_sample_rate=48000.0,
    )


def _recording_session(monkeypatch, module, loopback_device):
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", module)
    session = RecordingSession(_mic(), loopback_device)
    monkeypatch.setattr(session.mic, "open", lambda: None)
    monkeypatch.setattr(session.mic, "close", lambda: None)
    session.start()
    return session


def _feed(stream: PyAudioLoopbackCaptureStream, frames: int, value: int = 100):
    stereo = np.full((frames, 2), value, dtype=np.int16)
    stream._pa_callback(stereo.tobytes(), frames, None, 0)


def test_switch_keeps_one_stream_and_restores_the_silence_as_a_gap(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0), (6, HEADSET, 48000.0)])
    session = _recording_session(monkeypatch, module, _loopback(5, MONITOR))
    stream = session.loopback
    clock = {"now": session.t0 + 1.0}
    monkeypatch.setattr(capture.time, "monotonic", lambda: clock["now"])
    _feed(stream, 1024)

    assert session.switch_loopback_endpoint(HEADSET) is True

    clock["now"] = session.t0 + 31.0
    _feed(stream, 1024, value=200)
    captured = stream.stream
    assert stream.device.name == f"{HEADSET} [Loopback]"
    assert captured.device.name == f"{HEADSET} [Loopback]", "health shows the endpoint in use"
    assert len(captured.chunks) == 2
    assert captured.chunks[1].t_start > 29.0, "the call is timestamped when it played"
    assert captured.gaps == 1 and captured.gap_seconds > 29.0
    assert module.opened[0].closed and module.opened[-1].kwargs["input_device_index"] == 6
    session.stop()
    assert module.live_instances == 0


def test_switch_converts_a_new_mix_rate_to_the_recording_rate(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0), (6, HEADSET, 44100.0)])
    session = _recording_session(monkeypatch, module, _loopback(5, MONITOR))
    stream = session.loopback

    assert session.switch_loopback_endpoint(HEADSET) is True
    assert module.opened[-1].kwargs["rate"] == 44100
    _feed(stream, 441)

    assert stream.stream.sample_rate == 48000
    assert len(stream.stream.chunks[-1].samples) == 480
    session.stop()


def test_a_missing_endpoint_keeps_recording_the_previous_one(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0)])
    session = _recording_session(monkeypatch, module, _loopback(5, MONITOR))

    assert session.switch_loopback_endpoint(HEADSET) is False

    assert session.loopback.device.name == f"{MONITOR} [Loopback]"
    assert module.opened[-1].kwargs["input_device_index"] == 5
    assert module.opened[-1].active
    session.stop()
    assert module.live_instances == 0


def test_no_switch_after_stop(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0), (6, HEADSET, 48000.0)])
    session = _recording_session(monkeypatch, module, _loopback(5, MONITOR))
    session.stop()
    opened = len(module.opened)

    assert session.switch_loopback_endpoint(HEADSET) is False
    assert len(module.opened) == opened
    assert module.live_instances == 0


def test_follow_output_starts_with_the_recording_and_stops_with_it(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0)])
    started = []

    class FakeFollower:
        def __init__(self, current, switch):
            self.current = current
            self.switch = switch
            self.stopped = False

        def start(self):
            started.append(self)

        def stop(self):
            self.stopped = True

    import audio.output_follow as output_follow

    monkeypatch.setattr(output_follow, "OutputFollower", FakeFollower)
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", module)
    session = RecordingSession(_mic(), _loopback(5, MONITOR))
    monkeypatch.setattr(session.mic, "open", lambda: None)
    monkeypatch.setattr(session.mic, "close", lambda: None)
    session.follow_output = True
    session.start()

    assert len(started) == 1
    assert started[0].current == MONITOR
    assert started[0].switch == session.switch_loopback_endpoint
    session.stop()
    assert started[0].stopped


def test_a_chosen_device_is_never_followed(monkeypatch):
    module = _FakePyAudioModule([(5, MONITOR, 48000.0)])
    import audio.output_follow as output_follow

    monkeypatch.setattr(
        output_follow, "OutputFollower",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("followed")),
    )
    session = _recording_session(monkeypatch, module, _loopback(5, MONITOR))
    assert session.state == SessionState.RECORDING
    session.stop()


def test_linear_resampler_tracks_the_cumulative_rate_exactly():
    resampler = _LinearResampler(44100, 48000)
    block = np.zeros((1024, 1), dtype=np.int16)

    produced = sum(len(resampler.process(block)) for _ in range(1000))

    assert produced == (1024 * 1000 * 48000) // 44100
