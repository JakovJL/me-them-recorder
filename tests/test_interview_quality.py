"""Observed Quick failure shapes through the real generator and tier handoff."""
from __future__ import annotations

import copy
import json
import threading

import pytest

from analysis import core, custom_api, interview
from transcribe.types import Segment


def _response(answer, details="", *, story=None):
    value = {"resolved_question": "How do you check a release?"}
    if story is None:
        value.update(answer=answer, details=details)
    else:
        value["story"] = story
    return {
        "model": "synthetic",
        "choices": [{"message": {"content": json.dumps(value)}, "finish_reason": "stop"}],
    }


def _generate(**kwargs):
    return interview.generate_interview_answer(
        [Segment(0, 2, "How do you check a release?", speaker="them")],
        {"language": "en"}, [], "",
        provider="custom", model="synthetic", api_key="",
        base_url="http://localhost:9/v1", tier="quick", **kwargs,
    )


@pytest.mark.parametrize("details", [
    "- I check the changed API.\n- I check its consumers.",
    ["- I check the changed API.", "- I check its consumers."],
])
def test_quick_keeps_details_visible_in_the_main_answer(monkeypatch, details):
    monkeypatch.setattr(custom_api, "_request_json",
                        lambda *args, **kwargs: _response("I focus on the changed flow.", details))
    out = _generate()
    assert out["answer"] == (
        "I focus on the changed flow.\n\n"
        "- I check the changed API.\n- I check its consumers."
    )
    assert out["details"] == ""


def test_quick_does_not_repeat_identical_details(monkeypatch):
    monkeypatch.setattr(custom_api, "_request_json",
                        lambda *args, **kwargs: _response("A complete reply.", " A complete reply. "))
    assert _generate()["answer"] == "A complete reply."


def test_quick_can_recover_an_answer_returned_only_in_details(monkeypatch):
    monkeypatch.setattr(custom_api, "_request_json",
                        lambda *args, **kwargs: _response("", "I test the changed flow first."))
    out = _generate()
    assert out["answer"] == "I test the changed flow first."
    assert out["details"] == ""


def test_quick_stream_preview_and_final_use_the_same_visible_text(monkeypatch):
    response = _response("I check the release.", "- I test its main flow.")
    raw = response["choices"][0]["message"]["content"]
    previews = []

    def request(payload, key, **kwargs):
        delta = kwargs["on_delta"]
        for chunk in (raw[:20], raw[20:80], raw[80:]):
            delta("content", chunk)
        return response

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _generate(on_delta=previews.append)
    assert previews[-1]["answer"] == result["answer"]
    assert previews[-1]["details"] == result["details"] == ""
    assert all(not preview["details"] for preview in previews)


@pytest.mark.parametrize("ending", [
    "Here are the main points:",
    "Here are the key pieces:",
    "The checks I applied covered several aspects:",
    "The key parts of that setup are:",
    "My process is as follows.",
    "So sehen wir das in der Praxis:",
])
def test_dangling_quick_is_repaired_without_requiring_a_list(monkeypatch, ending):
    sent = []
    events = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        if len(sent) == 1:
            return _response("I check the changed flow. " + ending)
        return _response("I test the changed flow first because that is where the release risk is.")

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    result = _generate(on_event=events.append)
    assert len(sent) == 2
    assert "did not provide them" in sent[1]["messages"][0]["content"]
    assert "without an empty introduction" in sent[1]["messages"][0]["content"]
    assert result["answer"].endswith("release risk is.")
    assert result["details"] == ""
    requests = [event for event in events if event["type"] == "request"]
    assert [event["messages"] for event in requests] == [payload["messages"] for payload in sent]


@pytest.mark.parametrize("answer", [
    "Yes, I do.",
    "I run it on the build server because it needs the same environment.",
    "The files are on C:",
    "I check the Authorization:",
    "I check two things:\n- The response is valid.\n- The state is unchanged.",
    "I check the response and state. These are the main points.",
])
def test_complete_quick_and_technical_colons_do_not_trigger_repair(monkeypatch, answer):
    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        return _response(answer)

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert _generate()["answer"] == answer
    assert len(sent) == 1


@pytest.mark.parametrize("tier", ["", "full"])
def test_legacy_and_standalone_full_keep_optional_details(monkeypatch, tier):
    monkeypatch.setattr(custom_api, "_request_json",
                        lambda *args, **kwargs: _response("A complete reply.", "Extra information."))
    result = interview.generate_interview_answer(
        [Segment(0, 2, "Question?", speaker="them")], {}, [], "",
        provider="custom", model="synthetic", api_key="",
        base_url="http://localhost:9/v1", tier=tier,
    )
    assert result["answer"] == "A complete reply."
    assert result["details"] == "Extra information."


def test_unfinished_quick_exhausts_the_existing_retry_budget_without_using_reserve(monkeypatch):
    sent = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        return _response("I check the changed flow. Here are the main points:")

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    with pytest.raises(core.AnalysisResultError):
        _generate(fallback_provider="custom", fallback_model="reserve",
                  fallback_base_url="http://localhost:10/v1")
    assert len(sent) == core.MAX_RESULT_RETRIES
    assert all(payload["model"] == "synthetic" for payload in sent)
    assert sent[-1]["messages"][0]["content"].count(
        interview._IncompleteQuickError.repair_instruction,
    ) == 1


def test_cancel_during_quick_repair_does_not_send_another_attempt(monkeypatch):
    cancel = threading.Event()
    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        return _response("I check the changed flow. Here are the main points:")

    def stop_in_retry_backoff(delay, event):
        assert event is cancel
        event.set()
        core._raise_if_cancelled(event)

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", stop_in_retry_backoff)
    with pytest.raises(core.AnalysisCancelled):
        _generate(cancel=cancel)
    assert len(sent) == 1


def test_visible_quick_reaches_full_basis_and_saved_history(monkeypatch):
    from test_interview_bridge import _begin_session, _commit, _make_api
    from test_interview_tiers import _defer

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "How do you check a release?", speaker="them")])
    sent = []
    quick = "I check the changed flow.\n\n- I check the API and its consumers."

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        if len(sent) == 1:
            return _response("I check the changed flow.", "I check the changed flow.\n- I check the API and its consumers.")
        assert f"answer: {quick}" in payload["messages"][1]["content"]
        return _response("", story="That includes the side effects of a failed request.")

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert api.ask_interview_answer("", "quick")["ok"]
    pending[0].target()
    pending[1].target()
    session = api.get_interview_session()["session"]
    assert session["tiers"]["quick"]["draft"]["answer"] == quick
    assert session["tiers"]["quick"]["draft"]["details"] == ""
    assert session["tiers"]["full"]["lead"] == quick
    assert session["history"][0]["answer"] == quick
    assert session["history"][1]["answer"].startswith(quick + "\n\n")
    assert len(sent) == 2


def test_rejected_quick_never_becomes_completed_history_or_full_basis(monkeypatch):
    from test_interview_bridge import _begin_session, _commit, _make_api
    from test_interview_tiers import _defer

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "How do you check a release?", speaker="them")])
    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        if len(sent) <= core.MAX_RESULT_RETRIES:
            raw_response = _response("I check the changed flow. Here are the main points:")
            kwargs["on_delta"]("content", raw_response["choices"][0]["message"]["content"])
            return raw_response
        return _response("I check the changed flow and its consumers.")

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    api.ask_interview_answer("", "quick")
    pending[0].target()
    session = api.get_interview_session()["session"]
    assert session["tiers"]["quick"]["state"] == "error"
    assert session["tiers"]["quick"]["draft_complete"] is False
    assert session["history"] == []
    pending[1].target()
    session = api.get_interview_session()["session"]
    assert session["tiers"]["full"]["full_basis"]["source"] == "standalone"
    assert session["tiers"]["full"]["full_basis"]["reason"] == "quick_failed"
    assert [entry["tier"] for entry in session["history"]] == ["full"]
    assert "<quick_draft note=" not in sent[-1]["messages"][1]["content"]


def test_repaired_quick_streams_its_own_text_instead_of_reusing_rejected_json(monkeypatch):
    sent = []
    previews = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        answer = (
            "I check the changed flow. Here are the main points:"
            if len(sent) == 1 else
            "I check the API and its consumers because both can be affected."
        )
        response = _response(answer)
        raw = response["choices"][0]["message"]["content"]
        kwargs["on_delta"]("content", raw[:-12])
        kwargs["on_delta"]("content", raw[-12:])
        return response

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    result = _generate(on_delta=previews.append)
    assert len(sent) == 2
    assert previews[-1]["answer"] == result["answer"]
    assert any(preview["answer"].startswith("I check the API") for preview in previews)
    assert "Here are the main points:" not in previews[-1]["answer"]
