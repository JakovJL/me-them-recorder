"""Trial answers of the preparation dialog (check_interview_preparation)."""
from __future__ import annotations

import threading

import pytest

from analysis import core as analysis_core
from analysis import interview as interview_core
from analysis.interview_prompts import resolve_format_texts
from test_interview_bridge import PROFILE, _make_api

_RealThread = threading.Thread  # _make_api swaps the class for an inline one.


def _stub(monkeypatch, replies=None):
    """Record every generation call; answer by tier."""
    calls = []
    replies = replies or {}

    def fake(segments, profile, history, question, **kwargs):
        calls.append({"segments": segments, "profile": profile, "history": history,
                      "question": question, **kwargs})
        reply = replies.get(kwargs["tier"])
        if isinstance(reply, Exception):
            raise reply
        return reply or {
            "resolved_question": "What is your team size?",
            "answer": f"{kwargs['tier']} answer", "details": "",
            "provider": kwargs["provider"], "model": kwargs["model"], "fallback_used": False,
        }

    monkeypatch.setattr("analysis.interview.generate_interview_answer", fake)
    return calls


def test_check_runs_quick_then_a_continuing_full_with_the_draft_profile(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    draft = dict(PROFILE, cv_text="Draft CV", experience_gap="own",
                 format_texts=dict(resolve_format_texts("by-question"), quick_core="EDITED QUICK"))

    reply = api.check_interview_preparation(draft, None, "  How big is your team?  ")

    assert reply["ok"] is True and reply["question"] == "How big is your team?"
    assert [call["tier"] for call in calls] == ["quick", "full"]
    quick, full = calls
    assert quick["segments"][0].text == "How big is your team?" and quick["segments"][0].speaker == "them"
    assert quick["question"] == "" and quick["history"] == []
    # The unsaved draft is what gets sent, including its edited format text.
    assert quick["profile"]["cv_text"] == "Draft CV"
    assert quick["profile"]["experience_gap"] == "own"
    assert quick["profile"]["format_texts"]["quick_core"] == "EDITED QUICK"
    assert quick["full_follows"] is True and quick["basis"] is None
    assert full["basis"] == {"resolved_question": "What is your team size?",
                             "answer": "quick answer", "details": ""}
    assert reply["quick"]["answer"] == "quick answer"
    assert reply["full"]["answer"] == "full answer" and reply["full"]["continues"] is True
    assert reply["kb_files"] == []
    # Nothing of the check reaches the saved preparation or a session.
    assert api.settings.interview_profile == PROFILE
    snapshot = api.get_interview_session()
    assert snapshot.get("session", snapshot)["history"] == []


def test_check_standalone_full_answers_without_a_basis(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    reply = api.check_interview_preparation(dict(PROFILE, full_mode="standalone"), None, "Why QA?")
    assert reply["ok"] is True
    assert calls[0]["full_follows"] is False
    assert calls[1]["basis"] is None
    assert reply["full"]["continues"] is False


def test_check_uses_the_saved_format_when_the_draft_carries_no_texts(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    own = [{"id": "mine", "name": "Mine", "shared": "S", "quick": "Q", "quick_core": "QC",
            "full": "F", "full_continue": "FC"}]
    reply = api.check_interview_preparation(dict(PROFILE, answer_format="user:mine"), own, "Q?")
    assert reply["ok"] is True
    assert calls[0]["profile"]["format_texts"]["quick_core"] == "QC"
    reply = api.check_interview_preparation(dict(PROFILE, answer_format="user:gone"), own, "Q?")
    assert reply == {"ok": False, "error": {"key": "error.interviewFormatInvalid", "params": {}}}


def test_check_reports_a_quick_failure_and_skips_full(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch, {"quick": analysis_core.AnalysisError("provider down")})
    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?")
    assert reply["ok"] is True
    assert reply["quick"]["error"]["key"] == "error.unexpected"
    assert reply["full"] is None
    assert [call["tier"] for call in calls] == ["quick"]


def test_check_keeps_quick_when_full_fails(monkeypatch):
    api = _make_api(monkeypatch)
    _stub(monkeypatch, {"full": interview_core.InterviewContextError("too large")})
    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?")
    assert reply["quick"]["answer"] == "quick answer"
    assert reply["full"]["error"]["key"] == "error.interviewContextTooLarge"


@pytest.mark.parametrize("question, key", [
    ("   ", "error.interviewNoQuestion"),
    ("x" * 4001, "error.interviewQuestionTooLong"),
])
def test_check_rejects_a_bad_question_before_any_request(monkeypatch, question, key):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    reply = api.check_interview_preparation(dict(PROFILE), None, question)
    assert reply["ok"] is False and reply["error"]["key"] == key
    assert calls == []


def test_check_rejects_an_invalid_draft_and_a_recording(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    reply = api.check_interview_preparation(dict(PROFILE, cv_text="x" * 40001), None, "Q?")
    assert reply["error"]["key"] == "error.interviewCvTooLong"
    api.session = object()
    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?")
    assert reply == {"ok": False, "error": {"key": "error.interviewCheckRecording", "params": {}}}
    assert calls == []


def test_check_without_a_usable_provider_names_the_missing_key(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"analysis_provider": "openrouter"})
    calls = _stub(monkeypatch)
    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?")
    assert reply["ok"] is False and reply["error"]["key"] == "error.noOpenrouterKey"
    assert calls == []


def test_only_one_check_runs_and_cancel_stops_it(monkeypatch):
    api = _make_api(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    replies = {}

    def fake(segments, profile, history, question, **kwargs):
        entered.set()
        release.wait(5)
        if kwargs["cancel"].is_set():
            raise analysis_core.AnalysisCancelled()
        return {"resolved_question": "Q", "answer": "A", "details": ""}

    monkeypatch.setattr("analysis.interview.generate_interview_answer", fake)
    worker = _RealThread(
        target=lambda: replies.setdefault("first", api.check_interview_preparation(dict(PROFILE), None, "Q?")),
    )
    worker.start()
    assert entered.wait(5)
    busy = api.check_interview_preparation(dict(PROFILE), None, "Q?")
    assert busy == {"ok": False, "error": {"key": "error.interviewCheckBusy", "params": {}}}
    assert api.cancel_interview_check() == {"ok": True}
    release.set()
    worker.join(5)
    assert replies["first"] == {"ok": True, "cancelled": True}
    # The lock is free again.
    release.set()
    assert api.check_interview_preparation(dict(PROFILE), None, "Q?")["ok"] is True


def test_check_adds_the_knowledge_files_the_selector_picked(monkeypatch, tmp_path):
    from analysis import knowledge

    (tmp_path / "index.md").write_text("- [Team facts](team.md)\n", encoding="utf-8")
    (tmp_path / "team.md").write_text("We are ten people.", encoding="utf-8")
    api = _make_api(monkeypatch, settings_over={"interview_knowledge_dir": str(tmp_path)})
    calls = _stub(monkeypatch)
    monkeypatch.setattr(
        knowledge, "select_files",
        lambda index, **kwargs: knowledge.SelectionResult("ok", selected=[1]),
    )
    reply = api.check_interview_preparation(dict(PROFILE), None, "How big is your team?")
    assert reply["kb_files"] == ["team.md"]
    assert calls[0]["knowledge"] == [{"path": "team.md", "title": "Team facts", "content": "We are ten people."}]
    assert calls[1]["knowledge"] == calls[0]["knowledge"]

    # A failed Quick sent nothing, and a prompt-budget drop carried no file.
    _stub(monkeypatch, {"quick": analysis_core.AnalysisError("provider down")})
    reply = api.check_interview_preparation(dict(PROFILE), None, "How big is your team?")
    assert reply["quick"]["error"] and reply["kb_files"] == []
    dropped = {"resolved_question": "Q", "answer": "A", "details": "", "knowledge_dropped": "budget"}
    _stub(monkeypatch, {"quick": dropped, "full": dropped})
    reply = api.check_interview_preparation(dict(PROFILE), None, "How big is your team?")
    assert reply["ok"] is True and reply["kb_files"] == []
    assert "knowledge_sent" not in reply["quick"] and "knowledge_sent" not in reply["full"]

    # A broken base never blocks the check.
    _stub(monkeypatch)
    monkeypatch.setattr(knowledge, "select_files", lambda index, **kwargs: 1 / 0)
    reply = api.check_interview_preparation(dict(PROFILE), None, "How big is your team?")
    assert reply["ok"] is True and reply["kb_files"] == []


def test_stop_pressed_before_the_first_request_cancels_this_run(monkeypatch):
    # The cancel event is published before validation and routing, so a Stop
    # that arrives during them is not lost.
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    resolve = api._interview_tier_resolve_locked

    def resolve_and_stop(tier, draft=None):
        api.cancel_interview_check()
        return resolve(tier, draft)

    monkeypatch.setattr(api, "_interview_tier_resolve_locked", resolve_and_stop)

    def cancelling(segments, profile, history, question, **kwargs):
        calls.append(kwargs["tier"])
        if kwargs["cancel"].is_set():
            raise analysis_core.AnalysisCancelled()
        return {"resolved_question": "Q", "answer": "A", "details": ""}

    monkeypatch.setattr("analysis.interview.generate_interview_answer", cancelling)
    assert api.check_interview_preparation(dict(PROFILE), None, "Q?") == {"ok": True, "cancelled": True}
    assert api._interview_check_cancel is None
    assert api._interview_check_lock.acquire(blocking=False)
    api._interview_check_lock.release()


def test_check_answers_with_the_providers_on_screen(monkeypatch):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    assert api.check_interview_preparation(dict(PROFILE), None, "Q?")["ok"] is True
    provider = calls[0]["provider"]
    saved_model = calls[1]["model"]
    before = dict(vars(api.settings))
    routes = {
        "quick": {"provider": provider, "model": "draft/quick-model", "fallback_provider": "",
                  "fallback_model": "", "reasoning": "high"},
        "full": {"provider": provider.upper(), "model": " draft/full-model ",
                 "fallback_provider": provider, "fallback_model": "draft/reserve", "reasoning": ""},
    }
    del calls[:]

    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?", routes)

    assert reply["ok"] is True
    quick, full = calls
    assert (quick["model"], quick["reasoning"], quick["fallback_provider"]) == ("draft/quick-model", "high", "")
    assert (full["provider"], full["model"]) == (provider, "draft/full-model")
    assert (full["fallback_provider"], full["fallback_model"]) == (provider, "draft/reserve")
    assert full["reasoning"] == interview_core.normalize_reasoning_level("", "full")
    assert dict(vars(api.settings)) == before, "the check saves no provider choice"

    # A tier the dialog did not send keeps its saved providers.
    del calls[:]
    assert api.check_interview_preparation(dict(PROFILE), None, "Q?", {"quick": routes["quick"]})["ok"] is True
    assert calls[0]["model"] == "draft/quick-model" and calls[1]["model"] == saved_model


@pytest.mark.parametrize("routes", [
    "quick",
    {"quick": ["openrouter"]},
    {"quick": {"provider": "nope"}},
    {"full": {"fallback_provider": "nope"}},
    {"quick": {"model": "m" * 201}},
    {"quick": {"model": 5}},
    {"full": {"reasoning": "max"}},
])
def test_check_rejects_invalid_providers_before_any_request(monkeypatch, routes):
    api = _make_api(monkeypatch)
    calls = _stub(monkeypatch)
    reply = api.check_interview_preparation(dict(PROFILE), None, "Q?", routes)
    assert reply == {"ok": False, "error": {"key": "ghost.invalidSetting", "params": {}}}
    assert calls == []
    # The refused check leaves the next one free to run.
    assert api.check_interview_preparation(dict(PROFILE), None, "Q?")["ok"] is True
