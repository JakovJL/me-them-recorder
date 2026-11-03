"""Quick → Full chaining (INT-009, spec 2026-10-22 §4).

An auto-started Full waits for its press's Quick (at most
``FULL_WAIT_FOR_QUICK_S`` from admission) and develops Quick's finished
answer; on timeout, Quick failure or cancel it runs standalone on the same
frozen input. The Full worker is the single decision point, so exactly one
Full request starts per press.
"""
from __future__ import annotations

import pytest

from analysis import core, interview
from test_interview_bridge import _begin_session, _commit, _fake_result, _make_api
from transcribe.types import Segment


def test_full_continuation_uses_knowledge_as_preparation_without_replacing_its_quick_basis(monkeypatch):
    from analysis import custom_api
    import json

    sent = []
    knowledge = [{"path": "release.md", "title": "Release case", "content": "I fixed a release gate."}]

    def request(payload, key, **kwargs):
        sent.append(payload)
        return {"model": "m", "choices": [{"message": {"content": json.dumps({
            "resolved_question": "How do you improve releases?", "story": "For example, I fixed a release gate.",
        })}}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    out = interview.generate_interview_answer(
        [Segment(0, 1, "How do you improve releases?", speaker="them")], {"cv_text": "CV facts."}, [], "",
        provider="custom", model="m", api_key="", base_url="http://localhost:9/v1", tier="full",
        basis={"resolved_question": "How do you improve releases?", "answer": "I automate the checks.", "details": ""},
        knowledge=knowledge,
    )
    system, user = [message["content"] for message in sent[0]["messages"]]
    assert "also consider the candidate knowledge files" in system
    assert "I fixed a release gate." in system
    assert "answer: I automate the checks." in user
    assert list(sent[0]["response_format"]["json_schema"]["schema"]["properties"]) == ["resolved_question", "story"]
    assert out["continues_quick"] is True
    assert out["answer"] == "For example, I fixed a release gate."


@pytest.fixture()
def pair(monkeypatch):
    pending = []

    class Deferred:
        def __init__(self, target, **kwargs):
            self.target = target
            self.name = kwargs.get("name", "")
            pending.append(self)

        def start(self):
            pass

    api = _make_api(monkeypatch)  # installs ImmediateThread; replaced below
    monkeypatch.setattr("gui.webapi.interview_tiers.threading.Thread", Deferred)
    monkeypatch.setattr("gui.webapi.interview_tiers.FULL_WAIT_FOR_QUICK_S", 0.2)
    calls = []
    behaviour = {"quick": "ok", "full": "ok"}

    def generate(segments, profile, history, question, **kwargs):
        tier = kwargs["tier"]
        calls.append({"tier": tier, "basis": kwargs.get("basis")})
        mode = behaviour[tier]
        if mode == "fail":
            raise RuntimeError(f"{tier} failed")
        if mode == "empty":
            return {**_fake_result(answer="", details=""), "resolved_question": "Which metrics?"}
        return {**_fake_result(answer=f"{tier} answer"), "resolved_question": "Which metrics?"}

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Which metrics do you track?", speaker="them")])

    def worker(name, index=-1):
        threads = [thread for thread in pending if thread.name == f"interview-{name}"]
        return threads[index]

    return api, pending, calls, behaviour, worker


def _slot(api, tier):
    return api.get_interview_session()["session"]["tiers"][tier]


def _full_calls(calls):
    return [call for call in calls if call["tier"] == "full"]


def test_full_waits_then_develops_the_finished_quick_answer(pair):
    api, pending, calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    assert _slot(api, "full")["phase"] == "waiting_quick"
    assert _slot(api, "full")["state"] == "running", "compatible state while waiting"
    worker("quick").target()
    worker("full").target()
    full_call = _full_calls(calls)[0]
    assert full_call["basis"] == {
        "resolved_question": "Which metrics?", "answer": "quick answer", "details": "Postman first.",
    }
    slot = _slot(api, "full")
    assert slot["full_basis"]["source"] == "quick"
    assert slot["full_basis"]["quick_attempt_id"] == _slot(api, "quick")["attempt_id"]
    history = api.get_interview_session()["session"]["history"]
    assert history[-1]["tier"] == "full" and history[-1]["full_basis"]["source"] == "quick"


@pytest.mark.parametrize("mode,reason", [("fail", "quick_failed"), ("cancel", "quick_cancelled")])
def test_quick_failure_or_cancel_starts_full_standalone(pair, mode, reason):
    api, pending, calls, behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    if mode == "fail":
        behaviour["quick"] = "fail"
        worker("quick").target()
    else:
        api.cancel_interview_answer("quick")
    worker("full").target()
    assert _full_calls(calls) == [{"tier": "full", "basis": None}]
    assert _slot(api, "full")["full_basis"]["source"] == "standalone"
    assert _slot(api, "full")["full_basis"]["reason"] == reason


def test_deadline_starts_full_standalone_and_a_late_quick_changes_nothing(pair):
    api, pending, calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    worker("full").target()  # Quick never finished: waits 0.2 s, then runs alone
    assert _full_calls(calls) == [{"tier": "full", "basis": None}]
    assert _slot(api, "full")["full_basis"]["reason"] == "timeout"
    worker("quick").target()  # late Quick
    assert len(_full_calls(calls)) == 1, "a late Quick never starts a second Full"
    assert _slot(api, "full")["full_basis"]["reason"] == "timeout"


def test_quick_settled_at_the_deadline_is_used_exactly_once(pair, monkeypatch):
    api, pending, calls, _behaviour, worker = pair
    monkeypatch.setattr("gui.webapi.interview_tiers.FULL_WAIT_FOR_QUICK_S", 0.0)
    api.ask_interview_answer("", "quick")
    worker("quick").target()  # finished exactly as the deadline passed
    worker("full").target()
    assert len(_full_calls(calls)) == 1
    assert _full_calls(calls)[0]["basis"]["answer"] == "quick answer"


def test_cancelling_a_waiting_full_forbids_its_start(pair):
    api, pending, calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    reply = api.cancel_interview_answer("full")
    assert reply["cancelled"] is True
    worker("quick").target()
    worker("full").target()
    assert _full_calls(calls) == []
    assert _slot(api, "full")["state"] == "idle"


def test_a_new_quick_press_cancels_the_waiting_full_of_the_old_pair(pair):
    api, pending, calls, _behaviour, worker = pair
    first = api.ask_interview_answer("", "quick")
    old_full = worker("full")
    second = api.ask_interview_answer("", "quick")
    assert second["request_id"] != first["request_id"]
    old_full.target()
    assert _full_calls(calls) == []
    assert _slot(api, "full")["request_id"] == second["request_id"]
    assert _slot(api, "full")["phase"] == "waiting_quick"


def test_stop_and_new_start_retire_a_waiting_full(pair):
    api, pending, calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    waiting = worker("full")
    with api._interview_lock:
        api._interview_tiers_reset_locked()
    waiting.target()
    assert _full_calls(calls) == []


def test_full_only_without_autostart_runs_standalone_on_a_fresh_snapshot(pair):
    api, pending, calls, _behaviour, worker = pair
    api.settings.interview_full_autostart = False
    api.ask_interview_answer("", "full")
    assert _slot(api, "full")["phase"] == "generating"
    assert _slot(api, "full")["full_basis"] == {"source": "standalone", "reason": "full_only"}
    worker("full").target()
    assert _full_calls(calls) == [{"tier": "full", "basis": None}]


def test_opening_an_existing_full_never_calls_the_provider(pair):
    api, pending, calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    before = len(pending)
    reply = api.ask_interview_answer("", "full")
    assert reply["focused"] is True
    assert len(pending) == before


def test_retry_full_keeps_its_basis_and_retry_quick_leaves_full_alone(pair):
    api, pending, calls, behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    behaviour["full"] = "fail"
    worker("full").target()
    assert _slot(api, "full")["state"] == "error"
    behaviour["full"] = "ok"
    api.retry_interview_answer("full")
    worker("full").target()
    first, second = _full_calls(calls)
    assert second["basis"] == first["basis"] and second["basis"]["answer"] == "quick answer"
    assert _slot(api, "full")["full_basis"]["source"] == "quick"

    full_threads = len([t for t in pending if t.name == "interview-full"])
    api.retry_interview_answer("quick")
    assert len([t for t in pending if t.name == "interview-full"]) == full_threads


def test_full_never_flags_a_revision(pair):
    api, _pending, _calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    worker("full").target()
    assert _slot(api, "full")["revises_quick"] is False
    assert "revises_quick" not in api.get_interview_session()["session"]["history"][-1]


def test_generation_basis_reaches_the_provider_prompt(monkeypatch):
    from analysis import custom_api
    import json

    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        return {"model": "m", "choices": [{"message": {"content": json.dumps({
            "resolved_question": "Q?", "story": "For example, A.",
        })}, "finish_reason": "stop"}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    out = interview.generate_interview_answer(
        [Segment(0, 1, "Q?", speaker="them")], {}, [], "",
        provider="custom", model="m", api_key="", base_url="http://localhost:9/v1",
        tier="full", basis={"resolved_question": "Q?", "answer": "Quick says A.", "details": ""},
    )
    user = sent[0]["messages"][1]["content"]
    assert "answer: Quick says A." in user
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == ["resolved_question", "story"]
    assert out["answer"] == "For example, A." and out["details"] == ""
    assert out["continues_quick"] is True
    with pytest.raises(core.AnalysisCancelled):
        cancel = __import__("threading").Event()
        cancel.set()
        interview.generate_interview_answer(
            [Segment(0, 1, "Q?", speaker="them")], {}, [], "",
            provider="custom", model="m", api_key="", base_url="http://localhost:9/v1",
            tier="full", cancel=cancel,
        )


def test_full_continuation_is_joined_after_the_quick_answer(pair):
    api, _pending, _calls, _behaviour, worker = pair
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    worker("full").target()
    slot = _slot(api, "full")
    # The card shows Quick as the lead and only the new text as the answer.
    assert slot["lead"] == "quick answer"
    assert slot["draft"]["answer"] == "full answer"
    assert _slot(api, "quick")["lead"] == ""
    entry = api.get_interview_session()["session"]["history"][-1]
    # History, export and copy carry the whole spoken answer; a blank line
    # keeps a bulleted Quick from swallowing the story.
    assert entry["answer"] == "quick answer\n\nfull answer"
    assert entry["continuation"] == "full answer"


def test_full_without_a_story_keeps_quick_as_the_whole_answer(pair):
    api, _pending, _calls, behaviour, worker = pair
    behaviour["full"] = "empty"
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    worker("full").target()
    slot = _slot(api, "full")
    assert slot["lead"] == "quick answer" and slot["draft"] == {"answer": "", "details": ""}
    assert slot["draft_complete"] is True
    entry = api.get_interview_session()["session"]["history"][-1]
    assert entry["answer"] == "quick answer" and entry["continuation"] == ""


def test_standalone_full_has_no_lead(pair):
    api, _pending, _calls, behaviour, worker = pair
    behaviour["quick"] = "fail"
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    worker("full").target()
    assert _slot(api, "full")["lead"] == ""
    entry = api.get_interview_session()["session"]["history"][-1]
    assert entry["tier"] == "full" and entry["answer"] == "full answer"
    assert "continuation" not in entry


def test_streamed_continuation_keeps_quick_as_its_lead(pair, monkeypatch):
    api, _pending, _calls, _behaviour, worker = pair
    seen = []

    def generate(segments, profile, history, question, **kwargs):
        tier = kwargs["tier"]
        if tier == "full":
            kwargs["on_delta"]({"answer": "For example", "details": ""})
            seen.append(dict(api._interview_tier_slots["full"]))
            kwargs["on_delta"]({"answer": "For example, on", "details": ""})
            seen.append(dict(api._interview_tier_slots["full"]))
        return {**_fake_result(answer=f"{tier} answer"), "resolved_question": "Which metrics?"}

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    api.ask_interview_answer("", "quick")
    worker("quick").target()
    worker("full").target()
    assert seen[0]["lead"] == "quick answer" and seen[0]["draft"]["answer"] == "For example"
    assert seen[1]["lead"] == "quick answer" and seen[1]["draft"]["answer"] == "For example, on"


def test_plain_json_full_ignores_stray_follow_up_lists(monkeypatch):
    """Trace 2026-10-29 (alpha.366): without a strict schema every Full failed."""
    from analysis import openrouter
    import json

    def request(payload, key, **kwargs):
        assert "response_format" not in payload, "plain-JSON mode sends the schema as text"
        return {"model": "m", "choices": [{"message": {"content": json.dumps({
            "resolved_question": "Q?", "story": "For example, a lost carrier reply.",
            "follow_up": ["How was it reconciled?", "Who fixed it?"],
        })}, "finish_reason": "stop"}]}

    monkeypatch.setattr(openrouter, "_request_json", request)
    out = interview.generate_interview_answer(
        [Segment(0, 1, "Q?", speaker="them")], {}, [], "",
        provider="openrouter", model="deepseek/deepseek-v4.1-flash", api_key="k",
        structured_output=False, tier="full",
        basis={"resolved_question": "Q?", "answer": "Quick says A.", "details": ""},
    )
    assert out["answer"] == "For example, a lost carrier reply."
    assert out["details"] == ""
