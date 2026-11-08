"""Explicit Full choices use the frozen preparation and the matching Quick."""
from __future__ import annotations

import pytest

from analysis import interview
from test_interview_chaining import pair, _slot


def test_auto_continuation_starts_only_after_success_even_for_a_slow_quick(pair):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    reply = api.ask_interview_answer("", "quick")
    assert reply["ok"]
    assert [t.name for t in pending] == ["interview-quick"]
    assert _slot(api, "full")["phase"] == "waiting_quick"
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"
    assert _slot(api, "full")["full_basis"]["source"] == "quick"


def test_manual_full_keeps_the_question_of_the_quick_on_screen(pair):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = "manual_continue"
    api.ask_interview_answer("Original question?", "quick")
    worker("quick").target()
    assert [t.name for t in pending] == ["interview-quick"]
    api.ask_interview_answer("A later question?", "full")
    assert api._interview_tier_runtime["full"]["job"]["question"] == "Original question?"
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"
    assert api.ask_interview_answer("", "full")["focused"]
    assert len(pending) == 2


@pytest.mark.parametrize("mode", ["auto_continue", "manual_continue"])
def test_full_without_a_quick_runs_quick_first_then_continues_it(pair, mode):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = mode
    reply = api.ask_interview_answer("", "full")
    assert reply["ok"] and reply["tier"] == "full"
    assert [t.name for t in pending] == ["interview-quick"]
    assert _slot(api, "full")["phase"] == "waiting_quick"
    worker("quick").target()
    worker("full").target()
    assert [call["tier"] for call in calls] == ["quick", "full"]
    assert calls[-1]["basis"]["answer"] == "quick answer"


def test_manual_full_pressed_while_quick_runs_starts_when_it_finishes(pair):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = "manual_continue"
    api.ask_interview_answer("", "quick")
    assert _slot(api, "full")["state"] == "idle"
    assert api.ask_interview_answer("", "full")["ok"]
    assert _slot(api, "full")["phase"] == "waiting_quick"
    assert api.ask_interview_answer("", "full")["focused"]
    assert [t.name for t in pending] == ["interview-quick"]
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"


@pytest.mark.parametrize("mode", ["auto_continue", "manual_continue"])
def test_full_after_a_failed_quick_starts_a_new_pair_on_the_current_question(pair, mode):
    api, pending, calls, behaviour, worker = pair
    api._interview_profile["full_mode"] = mode
    behaviour["quick"] = "fail"
    first = api.ask_interview_answer("", "quick")
    worker("quick").target()
    behaviour["quick"] = "ok"
    second = api.ask_interview_answer("", "full")
    assert second["ok"] and second["request_id"] != first["request_id"]
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"


@pytest.mark.parametrize("mode", ["auto_continue", "manual_continue"])
def test_retrying_full_after_a_failed_quick_repeats_quick_and_then_continues(pair, mode):
    api, _, calls, behaviour, worker = pair
    api._interview_profile["full_mode"] = mode
    behaviour["quick"] = "fail"
    api.ask_interview_answer("", "full")
    worker("quick").target()
    assert _slot(api, "full")["state"] == "error"
    behaviour["quick"] = "ok"
    assert api.retry_interview_answer("full")["ok"]
    assert _slot(api, "full")["phase"] == "waiting_quick"
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"


@pytest.mark.parametrize("mode", ["auto_continue", "manual_continue"])
def test_a_cancelled_partial_full_can_be_asked_for_again(pair, mode):
    api, _, calls, _, worker = pair
    api._interview_profile["full_mode"] = mode
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    if mode == "manual_continue":
        api.ask_interview_answer("", "full")
    with api._interview_lock:
        api._interview_tier_take_draft_locked(
            api._interview_tier_slots["full"], api._interview_tier_runtime["full"]["job"],
            {"answer": "Partial", "details": ""}, complete=False, lead="quick answer",
        )
    api.cancel_interview_answer("full")
    assert _slot(api, "full")["state"] == "ready"
    reply = api.ask_interview_answer("", "full")
    assert reply["ok"] and not reply.get("focused")
    worker("full").target()
    assert calls[-1]["tier"] == "full" and calls[-1]["basis"]["answer"] == "quick answer"
    assert _slot(api, "full")["draft"]["answer"] == "full answer"
    assert api.ask_interview_answer("", "full")["focused"], "a finished Full is only focused"


def test_a_stale_full_error_does_not_outlive_the_next_quick(pair):
    api, _, _, behaviour, worker = pair
    api._interview_profile["full_mode"] = "manual_continue"
    behaviour["quick"] = "fail"
    api.ask_interview_answer("", "full")
    worker("quick").target()
    assert _slot(api, "full")["state"] == "error"
    behaviour["quick"] = "ok"
    api.ask_interview_answer("", "quick")
    assert _slot(api, "full")["state"] == "idle" and _slot(api, "full")["error"] == ""


def test_full_with_no_question_and_no_quick_reports_it(monkeypatch):
    from test_interview_bridge import _begin_session, _make_api
    from test_interview_tiers import _defer

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    _begin_session(api)
    api._interview_profile["full_mode"] = "manual_continue"
    reply = api.ask_interview_answer("", "full")
    assert reply["error"]["key"] == "error.interviewNoQuestion"
    assert not pending


def test_standalone_choice_ignores_legacy_autostart(pair):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = "standalone"
    first = api.ask_interview_answer("", "quick")
    worker("quick").target()
    assert len(pending) == 1
    second = api.ask_interview_answer("", "full")
    assert second["request_id"] != first["request_id"]
    worker("full").target()
    assert calls[-1]["basis"] is None


@pytest.mark.parametrize("outcome", ["fail", "empty"])
def test_failed_quick_never_turns_auto_continuation_into_standalone_and_retry_recovers(pair, outcome):
    api, pending, calls, behaviour, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    behaviour["quick"] = outcome
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    assert not any(t.name == "interview-full" for t in pending)
    assert _slot(api, "full")["state"] == "error"
    behaviour["quick"] = "ok"
    assert api.retry_interview_answer("quick")["ok"]
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"


def test_cancelled_queued_full_is_not_restarted_by_quick_completion(pair):
    api, pending, _, _, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    api.ask_interview_answer("", "quick")
    api.cancel_interview_answer("full")
    worker("quick").target()
    assert not any(t.name == "interview-full" for t in pending)
    assert _slot(api, "full")["state"] == "idle"


def test_cancelled_quick_cancels_its_queued_full_and_retry_recovers(pair):
    api, pending, calls, _, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    api.ask_interview_answer("", "quick")
    api.cancel_interview_answer("quick")
    assert _slot(api, "full")["state"] == "idle"
    assert api.retry_interview_answer("quick")["ok"]
    worker("quick").target()
    worker("full").target()
    assert calls[-1]["basis"]["answer"] == "quick answer"


@pytest.mark.parametrize("mode", ["auto_continue", "manual_continue", "standalone"])
def test_full_mode_survives_profile_normalization(mode):
    assert interview.normalize_profile({"full_mode": mode})["full_mode"] == mode


def test_development_legacy_mode_becomes_automatic():
    assert interview.normalize_profile({"full_mode": "legacy"})["full_mode"] == "auto_continue"


def test_unknown_full_mode_is_rejected():
    with pytest.raises(interview.InterviewContextError):
        interview.normalize_profile({"full_mode": "surprise"})


def test_auto_continuation_is_admitted_before_an_immediately_completed_quick(pair, monkeypatch):
    from conftest import ImmediateThread

    api, _, calls, _, _ = pair
    api._interview_profile["full_mode"] = "auto_continue"
    monkeypatch.setattr("gui.webapi.interview_tiers.threading.Thread", ImmediateThread)
    assert api.ask_interview_answer("", "quick")["ok"]
    assert [call["tier"] for call in calls] == ["quick", "full"]
    assert calls[-1]["basis"]["answer"] == "quick answer"
    assert _slot(api, "full")["state"] == "ready"


def test_quick_retry_invalidates_manual_full_and_uses_the_new_attempt(pair):
    api, _, calls, _, worker = pair
    api._interview_profile["full_mode"] = "manual_continue"
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    api.ask_interview_answer("", "full")
    worker("full").target()
    old_attempt = _slot(api, "full")["full_basis"]["quick_attempt_id"]
    api.retry_interview_answer("quick")
    assert _slot(api, "full")["state"] == "idle"
    assert api.ask_interview_answer("", "full")["ok"]
    worker("quick").target()
    worker("full").target()
    assert _slot(api, "full")["full_basis"]["quick_attempt_id"] != old_attempt
    assert len(calls) == 4


def test_cancelling_queued_full_does_not_cancel_quicks_shared_selection(pair, monkeypatch):
    api, _, _, _, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    api.ask_interview_answer("", "quick")
    cancelled = []
    monkeypatch.setattr(api, "_interview_kb_cancel_press_locked", lambda *args: cancelled.append(args))
    api.cancel_interview_answer("full")
    assert not cancelled
    worker("quick").target()
    assert _slot(api, "quick")["state"] == "ready"


def test_full_mode_roundtrip_and_older_settings_loading(tmp_path):
    from settings import Settings, load, save

    path = tmp_path / "settings.json"
    save(Settings(interview_profile=interview.normalize_profile({"full_mode": "manual_continue"})), path)
    assert load(path).interview_profile["full_mode"] == "manual_continue"
    path.write_text('{"interview_profile": {"cv_text": "Synthetic"}}', encoding="utf-8")
    assert load(path).interview_profile["full_mode"] == "auto_continue"
    path.write_text('{"interview_full_autostart": false, "interview_profile": {"cv_text": "Synthetic"}}', encoding="utf-8")
    assert load(path).interview_profile["full_mode"] == "standalone"
    path.write_text('{"interview_profile": {"cv_text": "Synthetic", "full_mode": "legacy"}}', encoding="utf-8")
    assert load(path).interview_profile["full_mode"] == "auto_continue"


def test_a_cancelled_quick_worker_cannot_leave_automatic_full_waiting_forever(pair, monkeypatch):
    from analysis import core

    api, pending, _, _, worker = pair
    api._interview_profile["full_mode"] = "auto_continue"
    def cancelled(*args, **kwargs):
        raise core.AnalysisCancelled()
    monkeypatch.setattr(interview, "generate_interview_answer", cancelled)
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    assert _slot(api, "full")["state"] == "error"
    assert len(pending) == 1
