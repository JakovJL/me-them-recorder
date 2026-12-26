"""Choosing the microphone's processing mode by the audio it loses (BUG-110)."""
from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from audio import capture, devices, mic_follow, mic_mode
from audio.capture import CaptureError, CaptureStream, RecordingSession, SessionState
from audio.mic_mode import (
    MODE_CHECK_SECONDS,
    MODE_MEMORY_SECONDS,
    MODE_RETRY_SECONDS,
    MODE_TRIAL_SECONDS,
    LossWindow,
    MicModeKeeper,
    MicModePolicy,
)

RATE = 48_000
BLOCK = 1_024
ARRAY = "Microphone Array (2- Intel® Smart Sound Technology for Digital Microphones)"
HEADSET = "Headset Microphone (Plantronics Blackwire 3225 Series)"
MAPPER = "Microsoft Sound Mapper - Input"
BROWSER, NOBODY = frozenset({4242}), frozenset()


@pytest.fixture(autouse=True)
def _fresh_memory(monkeypatch):
    monkeypatch.delenv("ME_THEM_AUDIO_MIC_RAW", raising=False)
    mic_mode._memory.clear()
    yield
    mic_mode._memory.clear()


# ---------------------------------------------------------------- measurement
def test_loss_needs_a_full_window_and_forgets_older_audio():
    window = LossWindow(6.0)
    assert window.loss(2.0) is None
    window.add(0.0, 0, 0)
    window.add(2.0, 90, 10)
    assert window.loss(2.0) == pytest.approx(0.1) and window.loss(3.0) is None
    window.add(3.0, 90, 60)
    assert window.loss(3.0) == pytest.approx(60 / 150)
    # Three clean seconds later the lossy ones count only in a longer window.
    for second in range(4, 8):
        window.add(float(second), 90 + 100 * (second - 3), 60)
    assert window.loss(3.0) == 0.0 and window.loss(6.0) > 0.0


def _feed(keeper, seconds, loss=0.0, start=0.0, jitter=0.0, others=BROWSER):
    """Blocks as MME delivers them: on time, but some periods never come.

    Stops at the first move that ``others`` on the microphone justify.
    """
    period, now, targets, owed = BLOCK / RATE, start, [], 0.0
    for index in range(int(seconds / period)):
        now = start + (index + 1) * period
        owed += loss
        if owed >= 1.0:
            owed -= 1.0
            continue
        target = keeper.delivered(now + jitter * (index % 3), BLOCK)
        if target is not None and keeper.may_move(now, others):
            targets.append((now, target))
            break
    return now, targets


def test_a_clean_microphone_is_left_alone_despite_callback_jitter():
    keeper = MicModeKeeper(RATE)
    _, targets = _feed(keeper, 60, jitter=0.02)
    assert targets == [] and keeper.last_loss < 0.02


@pytest.mark.parametrize("loss", [0.05, 0.13, 0.4])
def test_a_loss_with_nobody_else_on_the_microphone_changes_nothing(loss):
    # A busy machine or live recognition; another mode would lose the same.
    _, targets = _feed(MicModeKeeper(RATE), 120, loss=loss, others=NOBODY)
    assert targets == []


@pytest.mark.parametrize(("loss", "seconds"), [(0.13, 2.5), (0.095, 3.5), (0.045, 5.5), (0.025, 9.5)])
def test_two_modes_at_once_are_noticed_in_a_few_seconds(loss, seconds):
    now, targets = _feed(MicModeKeeper(RATE), 60, loss=loss)
    assert [target for _, target in targets] == [True] and now < seconds


def test_a_raw_microphone_in_a_call_is_not_moved_by_a_small_loss():
    # Live recognition costs that much; the default mode would harm the call.
    _, targets = _feed(MicModeKeeper(RATE, raw=True), 120, loss=0.05)
    assert targets == []


def test_when_windows_does_not_name_the_readers_only_a_heavy_loss_counts():
    _, targets = _feed(MicModeKeeper(RATE), 60, loss=0.05, others=None)
    assert targets == []
    _, targets = _feed(MicModeKeeper(RATE), 60, loss=0.13, others=None)
    assert [target for _, target in targets] == [True]


def test_a_useless_trial_is_not_repeated_next_to_the_same_program():
    keeper = MicModeKeeper(RATE)
    now, targets = _feed(keeper, 60, loss=0.05)
    keeper.moved(True)
    now, targets = _feed(keeper, 20, loss=0.05, start=now)
    assert [target for _, target in targets] == [False]  # raw lost the same
    keeper.moved(False)
    now, targets = _feed(keeper, 5 * MODE_RETRY_SECONDS, loss=0.05, start=now)
    assert targets == []
    # Another program joined, or the loss became heavy: worth a new look.
    _, targets = _feed(keeper, 20, loss=0.05, start=now, others=BROWSER | {4343})
    assert [target for _, target in targets] == [True]


def test_a_heavy_loss_is_worth_another_trial_next_to_the_same_program():
    keeper = MicModeKeeper(RATE)
    now, _ = _feed(keeper, 60, loss=0.05)
    keeper.moved(True)
    now, _ = _feed(keeper, 20, loss=0.05, start=now)
    keeper.moved(False)
    now, targets = _feed(keeper, 2 * MODE_RETRY_SECONDS, loss=0.13, start=now)
    assert [target for _, target in targets] == [True]


def test_a_sleeping_laptop_is_not_a_lossy_microphone():
    keeper = MicModeKeeper(RATE)
    now, _ = _feed(keeper, 5)
    # 40 minutes later the first block after wake-up arrives.
    assert keeper.delivered(now + 2_400, BLOCK) is None
    _, targets = _feed(keeper, 20, start=now + 2_400)
    assert targets == []


def test_exact_counters_restart_with_a_reopened_stream():
    keeper = MicModeKeeper(RATE)
    for step in range(20):
        assert keeper.counted(step * 0.1, 4_800 * step, 0) is None
    # The replacement stream counts from zero again; that is no loss.
    for step in range(60):
        assert keeper.counted(2.0 + step * 0.1, 4_800 * step, 0) is None
    lost = 0
    for step in range(60, 200):
        lost += 720
        if keeper.counted(2.0 + step * 0.1, 4_800 * step, lost) is not None:
            break
    assert step < 60 + 25 and keeper.may_move(20.0, BROWSER)


def test_a_fixed_mode_is_only_measured():
    keeper = MicModeKeeper(RATE, raw=True, fixed=True)
    _, targets = _feed(keeper, 20, loss=0.2)
    assert targets == [] and keeper.raw


# ------------------------------------------------------------------- decision
def test_the_mode_that_loses_less_is_kept():
    policy = MicModePolicy()
    assert policy.suspect(10.0, 0.10) is True
    policy.moved(True)
    assert policy.on_trial
    # Live recognition still costs something there; that is no reason to return.
    assert policy.judge(16.0, 0.065) is None
    assert policy.raw and policy.proved and not policy.on_trial


def test_a_move_that_does_not_help_is_undone_and_not_repeated_at_once():
    policy = MicModePolicy()
    assert policy.suspect(10.0, 0.13) is True
    policy.moved(True)
    assert policy.judge(16.0, 0.14) is False  # back to the default mode
    policy.moved(False)
    assert not policy.proved and not policy.on_trial
    assert policy.suspect(20.0, 0.13) is None
    retry = 16.0 + MODE_RETRY_SECONDS
    assert policy.suspect(retry - 1.0, 0.13) is None
    assert policy.suspect(retry + 1.0, 0.13) is True
    # The second useless move waits twice as long.
    policy.moved(True)
    assert policy.judge(retry + 7.0, 0.13) is False
    policy.moved(False)
    assert policy.suspect(retry + 7.0 + 1.5 * MODE_RETRY_SECONDS, 0.13) is None
    assert policy.suspect(retry + 8.0 + 2.0 * MODE_RETRY_SECONDS, 0.13) is True


def test_a_refused_mode_is_not_asked_for_again_at_once():
    policy = MicModePolicy()
    assert policy.suspect(10.0, 0.13) is True
    policy.failed(10.2)
    assert not policy.raw and not policy.on_trial
    assert policy.suspect(12.0, 0.13) is None


def test_raw_gives_way_when_the_other_program_uses_the_default_mode():
    policy = MicModePolicy(raw=True)
    assert policy.suspect(5.0, 0.12) is False
    policy.moved(False)
    assert policy.judge(11.0, 0.0) is None
    assert not policy.raw and policy.proved


def test_a_move_for_another_reason_is_not_judged_as_a_trial():
    policy = MicModePolicy(raw=True)
    policy.moved(False)  # the headset was plugged in
    assert not policy.on_trial and not policy.proved


# ------------------------------------------------------- which endpoint is raw
def _input(index, name, hostapi, channels=1):
    return devices.DeviceInfo(index, name, hostapi, channels, 0, 48_000.0)


INPUTS = [
    _input(0, MAPPER, "MME"),
    _input(1, ARRAY[:31], "MME"),
    _input(5, "Primary Sound Capture Driver", "Windows DirectSound"),
    _input(6, ARRAY, "Windows DirectSound"),
    _input(9, ARRAY, "Windows WASAPI", 2),
    _input(10, HEADSET, "Windows WASAPI"),
    _input(14, "Microphone Array 1 ()", "Windows WDM-KS"),
]


class FakeInput:
    """One PortAudio input stream; the test plays the audio thread."""

    opened: list["FakeInput"] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.device = kwargs["device"]
        self.direct = "extra_settings" in kwargs
        self.raw = self.direct and kwargs["extra_settings"]._streaminfo.streamOption == 1
        self.callback = kwargs["callback"]
        self.state = "new"
        if FakeInput.refuse_raw and self.raw:
            raise RuntimeError("raw stream unavailable")
        FakeInput.opened.append(self)

    def start(self):
        self.state = "running"
        if self.direct and FakeInput.raw_delivers:
            # The first block of a new stream arrives by itself.
            threading.Timer(0.01, self.push).start()

    def push(self, value=100):
        self.callback(np.full((BLOCK, 1), value, dtype=np.int16), BLOCK, None, None)

    def stop(self):
        self.state = "stopped"

    abort = stop

    def close(self):
        self.state = "closed"


@pytest.fixture()
def portaudio(monkeypatch):
    FakeInput.opened, FakeInput.refuse_raw, FakeInput.raw_delivers = [], False, True
    default, others = {"name": ARRAY}, {"pids": BROWSER}
    fake = SimpleNamespace(
        InputStream=FakeInput,
        WasapiSettings=lambda **kwargs: SimpleNamespace(
            kwargs=kwargs, _streaminfo=SimpleNamespace(streamOption=0)),
    )
    monkeypatch.setattr(devices, "_sd", lambda: fake)
    monkeypatch.setattr(devices, "list_input_devices", lambda: list(INPUTS))
    monkeypatch.setattr(mic_mode, "ensure_com", lambda: None)
    monkeypatch.setattr(mic_mode, "_default_input_name", lambda: default["name"])
    monkeypatch.setattr(mic_mode, "other_readers", lambda endpoint, own=(): others["pids"])
    # Windows as the following thread sees it: it moves the mapper properly.
    # The thread runs only where a test starts it, because the clock of these
    # tests stands still between their steps.
    monkeypatch.setattr(mic_follow, "windows", lambda: SimpleNamespace(
        default_input_name=lambda: default["name"],
        microphones=lambda: {name: {os.getpid()} if name == default["name"] else set() for name in (ARRAY, HEADSET)},
        close=lambda: None,
    ))
    monkeypatch.setattr(mic_follow, "MIC_LOOK_SECONDS", 0.01)
    keep_in_place = CaptureStream._keep_in_place
    monkeypatch.setattr(CaptureStream, "_keep_in_place", lambda self, closed: None)

    def follow(stream):
        threading.Thread(target=keep_in_place, args=(stream, stream._closed), daemon=True).start()

    return SimpleNamespace(streams=FakeInput.opened, default=default, others=others, follow=follow)


@pytest.mark.parametrize(("index", "endpoint"), [
    (0, 9), (1, 9), (5, 9), (6, 9), (9, 9), (10, 10), (14, None),
])
def test_the_raw_endpoint_is_the_selected_microphone(portaudio, index, endpoint):
    selected = next(item for item in INPUTS if item.index == index)
    found = mic_mode.raw_endpoint(selected)
    assert (found.index if found else None) == endpoint


def test_the_mapper_means_the_windows_default_microphone(portaudio):
    portaudio.default["name"] = HEADSET
    assert mic_mode.raw_endpoint(INPUTS[0]).index == 10
    # A microphone PortAudio has not listed is never replaced by another one.
    portaudio.default["name"] = "Headset connected a minute ago"
    assert mic_mode.raw_endpoint(INPUTS[0]) is None


def test_only_the_mapper_entry_follows_the_default(portaudio, monkeypatch):
    assert [item.index for item in INPUTS if mic_mode.follows_default(item)] == [0, 5]
    # Without a mapper the first entry is a real device.
    monkeypatch.setattr(devices, "list_input_devices", lambda: INPUTS[1:])
    assert not mic_mode.follows_default(INPUTS[1])


def test_two_microphones_of_one_name_are_not_guessed(portaudio, monkeypatch):
    twins = [*INPUTS, _input(11, HEADSET, "Windows WASAPI")]
    monkeypatch.setattr(devices, "list_input_devices", lambda: twins)
    assert mic_mode.raw_endpoint(_input(3, HEADSET[:31], "MME")) is None


# ----------------------------------------------------------------- the stream
def _wait(condition, timeout=3.0):
    deadline = time.perf_counter() + timeout  # the tests stop the other clock
    while not condition():
        if time.perf_counter() > deadline:
            return False
        time.sleep(0.005)
    return True


@pytest.fixture()
def session(portaudio, monkeypatch):
    """A recording on the mapper microphone with a clock the test moves."""
    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(capture.time, "monotonic", lambda: clock.now)
    changes, change_mode = [], CaptureStream._change_mode

    def noted(self, raw):
        changes.append(raw)
        change_mode(self, raw)

    monkeypatch.setattr(CaptureStream, "_change_mode", noted)
    session = RecordingSession(INPUTS[0], None)
    session.start()
    session.clock, session.changes = clock, changes
    yield session
    session.stop()


def _record(session, seconds, loss=0.0):
    """Let the current stream deliver; stops when a mode change begins."""
    owed, changes = 0.0, getattr(session, "changes", [])
    known = len(changes)
    for _ in range(int(seconds * RATE / BLOCK)):
        session.clock.now += BLOCK / RATE
        owed += loss
        if owed >= 1.0:
            owed -= 1.0
            continue
        FakeInput.opened[-1].push()
        if session.mic._moving or len(changes) > known:
            return True
    return False


def test_a_recording_next_to_a_web_call_moves_to_raw_and_goes_on(portaudio, session):
    assert not portaudio.streams[0].raw and portaudio.streams[0].device == 0
    assert _record(session, 10, loss=0.13)
    assert _wait(lambda: not session.mic._moving)
    old, new = portaudio.streams
    assert new.raw and new.device == 9
    assert new.kwargs["extra_settings"]._streaminfo.streamOption == 1
    assert old.state == "closed" and new.state == "running"
    before = len(session.mic.stream.chunks)
    old.push(999)  # a late block of the retired stream is not recorded
    assert len(session.mic.stream.chunks) == before
    _record(session, MODE_TRIAL_SECONDS + 1)
    chunks = session.mic.stream.chunks
    assert len(chunks) > before
    assert not any(chunk.samples[0, 0] == 999 for chunk in chunks)
    # One timeline, never backwards, and it ends where the clock is.
    assert all(a.t_end <= b.t_start + 1e-9 for a, b in zip(chunks, chunks[1:]))
    assert chunks[-1].t_end == pytest.approx(session.elapsed(), abs=0.05)
    assert session.mic._mode.proved


def test_a_lossy_microphone_of_our_own_is_never_reopened(portaudio, session):
    portaudio.others["pids"] = NOBODY
    before = 0
    for _ in range(4):
        _record(session, 10, loss=0.13)
        assert _wait(lambda: not session.mic._moving)
        assert len(session.mic.stream.chunks) > before
        before = len(session.mic.stream.chunks)
    assert len(portaudio.streams) == 1 and portaudio.streams[0].state == "running"


def test_our_own_processes_are_not_another_program(monkeypatch):
    import os

    monkeypatch.setattr("audio.output_meters.microphone_readers", lambda name: {os.getpid(), 77, 4242})
    assert mic_mode.other_readers(ARRAY, own=(77,)) == BROWSER

    def unavailable(name):
        raise OSError("no Core Audio")

    monkeypatch.setattr("audio.output_meters.microphone_readers", unavailable)
    assert mic_mode.other_readers(ARRAY) is None


def test_the_next_recording_starts_in_the_mode_that_worked(portaudio, session):
    _record(session, 10, loss=0.13)
    assert _wait(lambda: not session.mic._moving)
    _record(session, MODE_TRIAL_SECONDS + 1)
    session.stop()
    portaudio.streams.clear()
    again = RecordingSession(INPUTS[0], None)
    again.start()
    assert portaudio.streams[0].raw and portaudio.streams[0].device == 9
    again.stop()
    # Long after the call the driver's own processing is the first choice.
    session.clock.now += MODE_MEMORY_SECONDS + 1
    portaudio.streams.clear()
    later = RecordingSession(INPUTS[0], None)
    later.start()
    assert not portaudio.streams[0].raw
    later.stop()


def test_a_refused_raw_mode_keeps_the_running_stream(portaudio, session):
    FakeInput.refuse_raw = True
    assert _record(session, 10, loss=0.13)
    assert _wait(lambda: not session.mic._moving)
    assert len(portaudio.streams) == 1 and portaudio.streams[0].state == "running"
    before = len(session.mic.stream.chunks)
    assert not _record(session, 5, loss=0.13)  # and it is not asked again at once
    assert len(session.mic.stream.chunks) > before


def test_the_old_stream_records_until_the_new_one_hears_something(portaudio, session):
    # BUG-115: a microphone that changes its mode starts with half a second of
    # digital silence, through some interfaces with a dithered last bit.
    FakeInput.raw_delivers = False
    assert _record(session, 10, loss=0.13)
    assert _wait(lambda: len(portaudio.streams) == 2)
    old, new = portaudio.streams
    for value in (0, 1, -1):
        before = len(session.mic.stream.chunks)
        new.push(value)
        old.push()
        time.sleep(0.05)
        assert session.mic._moving and old.state == "running"
        assert len(session.mic.stream.chunks) == before + 1
    new.push(40)
    assert _wait(lambda: not session.mic._moving)
    assert old.state == "closed" and session.mic._raw


def test_a_muted_microphone_takes_over_after_a_second(portaudio, session):
    FakeInput.raw_delivers = False
    assert _record(session, 10, loss=0.13)
    assert _wait(lambda: len(portaudio.streams) == 2)
    portaudio.streams[1].push(0)
    session.clock.now += capture.MIC_FIRST_BLOCK_SECONDS + 0.1
    assert _wait(lambda: not session.mic._moving)
    # It delivers, so it is muted and not broken.
    assert portaudio.streams[0].state == "closed" and portaudio.streams[1].state == "running"


def test_a_raw_stream_that_never_delivers_is_dropped(portaudio, session, monkeypatch):
    FakeInput.raw_delivers = False
    assert _record(session, 10, loss=0.13)
    session.clock.now += capture.MIC_FIRST_BLOCK_SECONDS + 1
    assert _wait(lambda: not session.mic._moving)
    assert portaudio.streams[1].state == "closed"
    assert portaudio.streams[0].state == "running"
    assert not session.mic._raw and session.mic._endpoint is None


def test_stop_during_a_mode_change_leaves_no_stream_open(portaudio, session):
    FakeInput.raw_delivers = False  # keeps the change waiting for its first block
    assert _record(session, 10, loss=0.13)
    assert _wait(lambda: len(portaudio.streams) == 2)
    session.stop()
    assert all(stream.state == "closed" for stream in portaudio.streams)
    assert _wait(lambda: not session.mic._moving)
    assert all(stream.state == "closed" for stream in portaudio.streams)


def test_a_raw_stream_follows_a_new_default_microphone(portaudio, session):
    _record(session, 10, loss=0.13)
    assert _wait(lambda: not session.mic._moving and session.mic._raw)
    _record(session, MODE_TRIAL_SECONDS + 1)
    assert mic_mode.anything_remembered()
    portaudio.follow(session.mic)
    portaudio.default["name"] = HEADSET
    # The headset's own endpoint, in the mode that is the first choice.
    assert _wait(lambda: session.mic.endpoint_in_use() == HEADSET and not session.mic._moving)
    assert not portaudio.streams[2].raw and portaudio.streams[2].device == 10
    assert portaudio.streams[1].state == "closed"
    # The raw mode is no longer remembered for the microphone that was left.
    assert not mic_mode.anything_remembered()


def test_a_dead_raw_stream_is_replaced(portaudio, session):
    _record(session, 10, loss=0.13)
    assert _wait(lambda: not session.mic._moving and session.mic._raw)
    portaudio.follow(session.mic)
    session.clock.now += mic_follow.MIC_DEAD_SECONDS + 1
    assert _wait(lambda: not session.mic._raw and not session.mic._moving)
    assert portaudio.streams[1].state == "closed"
    assert portaudio.streams[2].state == "running" and portaudio.streams[2].device == 9


def test_an_error_in_the_rule_never_stops_the_recording(portaudio, session, monkeypatch):
    monkeypatch.setattr(MicModeKeeper, "delivered", lambda *args: 1 / 0)
    before = len(session.mic.stream.chunks)
    _record(session, 1)
    assert len(session.mic.stream.chunks) > before + 40


def test_the_level_meter_gives_way_to_a_call_too(portaudio, monkeypatch):
    from audio.sound_check import SoundCheck

    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(capture.time, "monotonic", lambda: clock.now)
    levels = []
    check = SoundCheck()
    assert check.start(INPUTS[0], None, lambda *args: levels.append(args)) == {}
    probe, owed = check._probes[0], 0.0
    while not probe._moving:
        clock.now += BLOCK / RATE
        owed += 0.13
        if owed >= 1.0:
            owed -= 1.0
            continue
        portaudio.streams[0].push()
        assert clock.now < 1_010
    assert _wait(lambda: not probe._moving)
    assert portaudio.streams[1].raw and portaudio.streams[0].state == "closed"
    heard = len(levels)
    portaudio.streams[1].push()
    assert len(levels) == heard + 1
    check.stop()
    assert portaudio.streams[1].state == "closed"


@pytest.mark.parametrize(("value", "raw"), [("1", True), ("0", False)])
def test_the_mode_can_be_fixed_by_hand(portaudio, monkeypatch, value, raw):
    monkeypatch.setenv("ME_THEM_AUDIO_MIC_RAW", value)
    mic_mode.remember(ARRAY, True)
    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(capture.time, "monotonic", lambda: clock.now)
    session = RecordingSession(INPUTS[0], None)
    session.start()
    session.clock = clock
    assert portaudio.streams[0].raw is raw
    assert not _record(session, 15, loss=0.2)
    session.stop()


def test_system_sound_from_stereo_mix_is_never_reopened(portaudio, monkeypatch):
    stream = CaptureStream(INPUTS[6], label="them", session=None)
    stream.open()
    assert stream._mode is None and not portaudio.streams[0].raw
    stream.close()


def test_a_portaudio_error_becomes_a_capture_error(portaudio, monkeypatch):
    def refuse(self):
        raise RuntimeError("Unanticipated host error")

    monkeypatch.setattr(FakeInput, "start", refuse)
    session = RecordingSession(INPUTS[0], None)
    with pytest.raises(CaptureError, match="Unanticipated host error"):
        session.start()
    assert session.state == SessionState.IDLE
    assert portaudio.streams[0].state == "closed"


def test_checks_are_rarer_than_blocks():
    assert BLOCK / RATE < MODE_CHECK_SECONDS
