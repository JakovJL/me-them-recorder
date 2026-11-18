"""Pure decision logic of Meet auto-record (no threads, no I/O, injected time).

One call = from the moment a browser grabs the microphone until it has
released it for ``LEAVE_GRACE_S``. Phases:

* ``idle``      — no call this controller is handling;
* ``starting``  — a start was dispatched, waiting for the frontend's claim;
* ``recording`` — the claimed session is running;
* ``done``      — this call was decided (skipped, stopped by the user,
  failed to start); nothing more happens until the browser lets go.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from meet_auto.identify import MeetCall

LEAVE_GRACE_S = 60.0
PROMPT_S = 30.0
CLAIM_TIMEOUT_S = 20.0


@dataclass(frozen=True)
class Tick:
    now: float                         # monotonic seconds
    browsers: Optional[frozenset[str]]  # None: presence unavailable
    busy: bool                          # recording/saving/transcribing/batch
    claimed: bool                       # the running session is ours
    paused: bool
    new_meeting: str                    # "ask" | "record"
    stop_mode: str                      # "leave" | "manual"


@dataclass(frozen=True)
class StartCall:
    call: MeetCall
    rule: Optional[dict]
    ask: bool       # show the new-meeting prompt
    remember: bool  # "record" setting: remember the meeting as "always"


class MeetController:
    def __init__(self) -> None:
        self.available = True
        self.phase = "idle"
        self.in_call = False
        self.released_at: Optional[float] = None
        self.call: Optional[MeetCall] = None
        self.rule: Optional[dict] = None
        self.ask = False
        self.started_at = 0.0
        self.claimed_at: Optional[float] = None
        self.prompt_deadline: Optional[float] = None
        self.last_skip = ""
        self._first_tick = True

    # ------------------------------------------------------------ helpers
    def _reset(self) -> None:
        self.phase = "idle"
        self.released_at = None
        self.call = None
        self.rule = None
        self.ask = False
        self.claimed_at = None
        self.prompt_deadline = None

    def _skip(self, reason: str) -> list[tuple]:
        self.phase = "done"
        self.last_skip = reason
        return [("log", reason)]

    def _on_join(self, tick: Tick, identify: Callable[[frozenset[str]], Optional[MeetCall]],
                 rules: dict) -> list[tuple]:
        if tick.paused:
            return self._skip("paused")
        if tick.busy:
            return self._skip("busy")
        try:
            call = identify(tick.browsers or frozenset())
        except Exception:  # noqa: BLE001 - an identification failure skips the call
            call = None
        if call is None:
            return self._skip("notMeet")
        rule = rules.get(call.code) if call.code else None
        if rule is not None and rule.get("record") == "never":
            self.call = call
            return self._skip("never")
        ask = rule is None and tick.new_meeting == "ask"
        remember = rule is None and tick.new_meeting == "record" and bool(call.code)
        self.call, self.rule, self.ask = call, rule, ask
        self.phase = "starting"
        self.started_at = tick.now
        self.last_skip = ""
        return [("start", StartCall(call, rule, ask, remember))]

    # ------------------------------------------------------------ events
    def tick(self, tick: Tick, identify: Callable[[frozenset[str]], Optional[MeetCall]],
             rules: dict) -> list[tuple]:
        actions: list[tuple] = []
        if tick.browsers is None:
            self.available = False
            return actions
        self.available = True
        holding = bool(tick.browsers)
        first = self._first_tick
        self._first_tick = False

        if holding:
            self.released_at = None
            if not self.in_call:
                self.in_call = True
                if first:
                    # A call already running when the watcher starts (the app
                    # launched or the feature was switched on mid-call) is not
                    # recorded automatically.
                    actions += self._skip("callInProgress")
                elif self.phase == "idle":
                    actions += self._on_join(tick, identify, rules)
        elif self.in_call:
            self.in_call = False
            self.released_at = tick.now

        if self.phase == "starting" and tick.now - self.started_at > CLAIM_TIMEOUT_S:
            actions += self._skip("startFailed")
            self.prompt_deadline = None
        if self.phase == "recording" and not tick.claimed:
            # Stopped or discarded by the user: no restart during this call.
            self.phase = "done"
            self.prompt_deadline = None
        if self.prompt_deadline is not None and tick.now >= self.prompt_deadline:
            self.prompt_deadline = None  # silence means "only now"

        if (not holding and self.released_at is not None
                and tick.now - self.released_at >= LEAVE_GRACE_S):
            if self.phase == "recording" and tick.claimed:
                if tick.stop_mode == "leave":
                    actions.append(("stop",))
                    self._reset()
            elif self.phase != "starting":
                self._reset()
        return actions

    def on_claimed(self, now: float) -> bool:
        if self.phase != "starting":
            return False
        self.phase = "recording"
        self.claimed_at = now
        if self.ask:
            self.prompt_deadline = now + PROMPT_S
        return True

    def on_start_failed(self, reason: str = "startFailed") -> None:
        if self.phase == "starting":
            self._skip(reason)

    def answer_prompt(self) -> bool:
        """Close the open prompt; False when no prompt is open."""
        if self.prompt_deadline is None:
            return False
        self.prompt_deadline = None
        self.ask = False
        return True

    def snapshot(self, now: float) -> dict:
        prompt_open = self.prompt_deadline is not None
        return {
            "available": self.available,
            "phase": self.phase,
            "code": self.call.code if self.call else None,
            "title": self.call.title if self.call else "",
            "prompt": prompt_open,
            "prompt_seconds": max(0, int(round(self.prompt_deadline - now))) if prompt_open else 0,
            "can_remember": bool(self.call and self.call.code),
            "skip": self.last_skip,
        }
