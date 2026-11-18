"""Meet auto-record decision logic with an injected clock (MEET-002/003)."""
from __future__ import annotations

from meet_auto.controller import (
    CLAIM_TIMEOUT_S, LEAVE_GRACE_S, PROMPT_S, MeetController, StartCall, Tick,
)
from meet_auto.identify import MeetCall

EDGE = frozenset({"msedge.exe"})
NONE = frozenset()
CALL = MeetCall("aqg-tvmq-bjs", "support + qs", "msedge.exe")
ALWAYS = {"record": "always", "title": "Sync", "them_name": "", "mode": "call",
          "interview_profile": "", "summary": False, "last_seen": 1.0}
NEVER = {**ALWAYS, "record": "never"}


class Clock:
    def __init__(self):
        self.now = 0.0


def tick(ctl, clock, browsers, *, rules=None, busy=False, claimed=False, paused=False,
         new_meeting="ask", stop_mode="leave", call=CALL):
    t = Tick(clock.now, browsers, busy, claimed, paused, new_meeting, stop_mode)
    return ctl.tick(t, lambda _b: call, rules or {})


def started(ctl, clock):
    """A controller already watching (first tick done) with no call."""
    tick(ctl, clock, NONE)
    clock.now += 2
    return ctl


def join(ctl, clock, **kw):
    return tick(ctl, clock, EDGE, **kw)


def test_new_meeting_starts_and_asks():
    clock = Clock()
    ctl = started(MeetController(), clock)
    actions = join(ctl, clock)
    assert actions == [("start", StartCall(CALL, None, ask=True, remember=False))]
    assert ctl.phase == "starting"
    assert ctl.on_claimed(clock.now)
    assert ctl.snapshot(clock.now)["prompt"] is True


def test_record_setting_starts_and_remembers():
    clock = Clock()
    ctl = started(MeetController(), clock)
    (action,) = join(ctl, clock, new_meeting="record")
    assert action[1].ask is False and action[1].remember is True


def test_always_rule_starts_without_prompt():
    clock = Clock()
    ctl = started(MeetController(), clock)
    (action,) = join(ctl, clock, rules={CALL.code: ALWAYS})
    assert action == ("start", StartCall(CALL, ALWAYS, ask=False, remember=False))


def test_never_rule_skips_until_the_call_ends():
    clock = Clock()
    ctl = started(MeetController(), clock)
    assert join(ctl, clock, rules={CALL.code: NEVER}) == [("log", "never")]
    assert ctl.phase == "done"
    clock.now += 10
    assert join(ctl, clock, rules={CALL.code: NEVER}) == []


def test_not_meet_is_ignored():
    clock = Clock()
    ctl = started(MeetController(), clock)
    assert join(ctl, clock, call=None) == [("log", "notMeet")]


def test_busy_app_and_pause_skip_the_call():
    clock = Clock()
    ctl = started(MeetController(), clock)
    assert join(ctl, clock, busy=True) == [("log", "busy")]
    clock2 = Clock()
    paused = started(MeetController(), clock2)
    assert join(paused, clock2, paused=True) == [("log", "paused")]


def test_call_already_running_at_watch_start_is_not_recorded():
    clock = Clock()
    ctl = MeetController()
    assert tick(ctl, clock, EDGE) == [("log", "callInProgress")]
    clock.now += LEAVE_GRACE_S + 5
    tick(ctl, clock, NONE)  # release noted
    clock.now += LEAVE_GRACE_S + 1
    tick(ctl, clock, NONE)
    assert ctl.phase == "idle"
    clock.now += 2
    assert join(ctl, clock)[0][0] == "start"


def test_leave_stops_after_the_grace_period():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock, rules={CALL.code: ALWAYS})
    ctl.on_claimed(clock.now)
    clock.now += 600
    assert tick(ctl, clock, NONE, claimed=True) == []
    clock.now += LEAVE_GRACE_S - 1
    assert tick(ctl, clock, NONE, claimed=True) == []
    clock.now += 2
    assert tick(ctl, clock, NONE, claimed=True) == [("stop",)]
    assert ctl.phase == "idle"


def test_short_drop_keeps_recording():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock, rules={CALL.code: ALWAYS})
    ctl.on_claimed(clock.now)
    clock.now += 5
    tick(ctl, clock, NONE, claimed=True)
    clock.now += LEAVE_GRACE_S - 10
    tick(ctl, clock, EDGE, claimed=True)
    clock.now += LEAVE_GRACE_S
    assert tick(ctl, clock, EDGE, claimed=True) == []
    assert ctl.phase == "recording"


def test_manual_stop_mode_never_stops_on_leave():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock, rules={CALL.code: ALWAYS}, stop_mode="manual")
    ctl.on_claimed(clock.now)
    clock.now += 5
    tick(ctl, clock, NONE, claimed=True, stop_mode="manual")
    clock.now += LEAVE_GRACE_S + 5
    assert tick(ctl, clock, NONE, claimed=True, stop_mode="manual") == []
    assert ctl.phase == "recording"


def test_user_stop_prevents_restart_during_the_same_call():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock, rules={CALL.code: ALWAYS})
    ctl.on_claimed(clock.now)
    clock.now += 5
    tick(ctl, clock, EDGE, claimed=False)  # the user pressed Stop
    assert ctl.phase == "done"
    clock.now += 5
    assert tick(ctl, clock, EDGE) == []


def test_rejoin_after_leaving_starts_a_new_recording():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock, rules={CALL.code: ALWAYS})
    ctl.on_claimed(clock.now)
    clock.now += 5
    tick(ctl, clock, NONE, claimed=True)
    clock.now += LEAVE_GRACE_S + 1
    assert tick(ctl, clock, NONE, claimed=True) == [("stop",)]
    clock.now += 30
    assert join(ctl, clock, rules={CALL.code: ALWAYS})[0][0] == "start"


def test_unclaimed_start_times_out():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock)
    clock.now += CLAIM_TIMEOUT_S + 1
    assert tick(ctl, clock, EDGE) == [("log", "startFailed")]
    assert ctl.phase == "done"


def test_prompt_silence_means_only_now():
    clock = Clock()
    ctl = started(MeetController(), clock)
    join(ctl, clock)
    ctl.on_claimed(clock.now)
    clock.now += PROMPT_S + 1
    tick(ctl, clock, EDGE, claimed=True)
    assert ctl.snapshot(clock.now)["prompt"] is False
    assert ctl.phase == "recording"
    assert ctl.answer_prompt() is False


def test_unavailable_presence_does_nothing():
    clock = Clock()
    ctl = MeetController()
    assert tick(ctl, clock, None) == []
    assert ctl.snapshot(clock.now)["available"] is False


def test_unknown_code_cannot_be_remembered():
    clock = Clock()
    ctl = started(MeetController(), clock)
    nameless = MeetCall(None, "Daily", "msedge.exe")
    (action,) = join(ctl, clock, call=nameless, new_meeting="record")
    assert action[1].remember is False
    assert ctl.snapshot(clock.now)["can_remember"] is False
