"""Ghost integration invariants: shared input, stale jobs and persistence choice."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from analysis import interview
from test_interview_bridge import _begin_session, _commit, _fake_result, _make_api
from test_web_api_recording import _auto_apply_api
from transcribe.types import Segment


@pytest.mark.parametrize("tier", ["", "quick", "full"], ids=["legacy", "quick", "full-standalone"])
def test_tier_generation_includes_the_complete_selected_knowledge_file(monkeypatch, tier):
    from analysis import custom_api

    content = "  # Source\nA complete project case.\n\n  "
    knowledge = [{"path": "project.md", "title": "Project", "content": content}]
    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        return {"model": "m", "choices": [{"message": {"content": json.dumps({"answer": "Answer.", "details": ""})}}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = interview.generate_interview_answer(
        [Segment(0, 1, "Question?", speaker="them")], {"cv_text": "CV facts."}, [], "",
        provider="custom", model="m", api_key="", base_url="http://localhost:9/v1",
        tier=tier, knowledge=knowledge,
    )
    system = sent[0]["messages"][0]["content"]
    assert system.index("Candidate CV (") < system.index("Candidate knowledge base (")
    assert f'<kb_file path="project.md" title="Project">\n{content}\n</kb_file>' in system
    assert "knowledge_dropped" not in result


def _defer(monkeypatch):
    pending = []

    class Deferred:
        def __init__(self, target, **kwargs):
            self.target = target
            pending.append(self)

        def start(self):
            pass

    monkeypatch.setattr("gui.webapi.interview_tiers.threading.Thread", Deferred)
    return pending


def _capture_result(monkeypatch, seen):
    def generate(segments, profile, history, question, **kwargs):
        tier = kwargs["tier"]
        seen.append({"tier": tier, "segments": copy.deepcopy(segments),
                     "profile": copy.deepcopy(profile), "history": copy.deepcopy(history)})
        answer = f"{tier}: {segments[-1].text}"
        kwargs["on_delta"]({"answer": answer, "details": ""})
        return _fake_result(answer=answer)

    monkeypatch.setattr(interview, "generate_interview_answer", generate)


def test_pair_uses_one_frozen_input_even_when_full_finishes_first(monkeypatch):
    # Full runs before Quick here: let its Quick wait expire at once.
    monkeypatch.setattr("gui.webapi.interview_tiers.FULL_WAIT_FOR_QUICK_S", 0.0)
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    seen = []
    _capture_result(monkeypatch, seen)
    reply = api.ask_interview_answer("", "quick")
    assert reply["ok"] and len(pending) == 2
    api._interview_profile["cv_text"] = "Changed after admission"
    pending[1].target()
    pending[0].target()
    assert [entry["tier"] for entry in seen] == ["full", "quick"]
    assert seen[0]["segments"] == seen[1]["segments"]
    assert seen[0]["profile"] == seen[1]["profile"]
    assert seen[0]["history"] == seen[1]["history"] == []
    history = api.get_interview_session()["session"]["history"]
    assert {entry["tier"] for entry in history} == {"quick", "full"}
    assert len({entry["request_id"] for entry in history}) == 1


def test_ghost_tiers_share_the_current_live_interviewer_tail(monkeypatch):
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    _begin_session(api)
    api._interview_note_live_delta(
        {
            "generation": 1,
            "stream": "them",
            "unstable": {
                "start": 1.0,
                "speaker": "them",
                "text": "Describe a difficult API test",
            },
        },
        1,
    )
    seen = []
    _capture_result(monkeypatch, seen)

    reply = api.ask_interview_answer("", "quick")
    for thread in pending:
        thread.target()

    assert reply["ok"] is True
    assert [entry["tier"] for entry in seen] == ["quick", "full"]
    assert all(
        [segment.text for segment in entry["segments"]]
        == ["Describe a difficult API test"]
        for entry in seen
    )
    assert seen[0]["segments"] == seen[1]["segments"]
    assert api._interview_segments == [], "the draft never enters the saved archive"


@pytest.mark.parametrize("candidate_answer", [False, True])
def test_quick_and_full_actual_payload_pin_new_gray_question(monkeypatch, candidate_answer):
    from analysis import custom_api

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    committed = [Segment(0, 1, "Old question?", speaker="them")]
    if candidate_answer:
        committed.append(Segment(1, 2, "My real answer.", speaker="me"))
    _commit(api, stem, committed)
    api._interview_note_live_delta({"generation": 1, "stream": "them",
                                   "unstable": {"start": 2, "text": "New gray question?"}}, 1)
    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        # Answer in whatever shape the request's schema asks for.
        schema = payload["response_format"]["json_schema"]["schema"]["properties"]
        body = ({"story": "For example, a new case."} if "story" in schema
                else {"answer": "Answer to the new question.", "details": ""})
        return {"model": "test-model", "choices": [{"message": {"content": json.dumps(body)},
                                                    "finish_reason": "stop"}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert api.ask_interview_answer("", "quick")["ok"] is True
    for thread in pending:
        thread.target()
    assert len(sent) == 2
    relation = (
        "separate from interviewer_recent; likely a new question"
        if candidate_answer else "continues interviewer_recent"
    )
    for payload in sent:
        user = payload["messages"][1]["content"]
        assert "<interviewer_recent>\nOld question?\n</interviewer_recent>" in user
        assert f'<live_draft relation="{relation}">\nNew gray question?\n</live_draft>' in user
    history = api.get_interview_session()["session"]["history"]
    hint = "New gray question?" if candidate_answer else "Old question? New gray question?"
    assert {entry["question"] for entry in history} == {hint}
    # The fake provider returned no resolved_question: the hint is the fallback.
    assert {entry["resolved_question_source"] for entry in history} == {"focus"}
    assert api._interview_segments == committed


def test_interrupted_pair_cannot_publish_late_results(monkeypatch):
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Old question?", speaker="them")])
    _capture_result(monkeypatch, [])
    api.ask_interview_answer("", "quick")
    old = list(pending)
    _commit(api, stem, [Segment(0, 2, "New question?", speaker="them")])
    api.ask_interview_answer("", "quick")
    pending[2].target()
    before = api.get_interview_session()["session"]
    for thread in old:
        thread.target()
    after = api.get_interview_session()["session"]
    assert after["history"] == before["history"]
    assert after["tiers"] == before["tiers"]
    assert all("Old question" not in entry["answer"] for entry in after["history"])


def test_manual_full_freezes_each_press_after_new_speech(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"interview_full_autostart": False})
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Original question?", speaker="them")])
    seen = []
    _capture_result(monkeypatch, seen)
    quick = api.ask_interview_answer("", "quick")
    _commit(api, stem, [Segment(0, 4, "Later speech", speaker="them")])
    full = api.ask_interview_answer("", "full")
    for thread in pending:
        thread.target()
    assert full["request_id"] != quick["request_id"]
    assert seen[0]["segments"][-1].text == "Original question?"
    assert seen[1]["segments"][-1].text == "Later speech"
    _commit(api, stem, [Segment(0, 6, "Third question?", speaker="them")])
    next_full = api.ask_interview_answer("", "full")
    pending[-1].target()
    assert next_full["request_id"] != full["request_id"]
    assert seen[-1]["segments"][-1].text == "Third question?"


def test_enabling_autostart_after_quick_still_starts_missing_full(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"interview_full_autostart": False})
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Question?", speaker="them")])
    quick = api.ask_interview_answer("", "quick")
    assert len(pending) == 1
    api.settings.interview_full_autostart = True
    full = api.ask_interview_answer("", "full")
    assert full["ok"] and not full.get("focused")
    assert full["request_id"] == quick["request_id"]
    assert len(pending) == 2
    focused = api.ask_interview_answer("", "full")
    assert focused["focused"] and len(pending) == 2


def test_unsaved_interview_stays_unsaved_after_mode_change_and_close(monkeypatch):
    writes = []
    monkeypatch.setattr("output.write_interview_session", lambda *a, **kw: writes.append(a))
    api = _make_api(monkeypatch, settings_over={"mode": "interview", "interview_save_meeting": False})
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Private question", speaker="them")])
    api._interview_handle_stop_begin(stem)
    api.settings.mode = "call"
    api.settings.interview_save_meeting = True
    assert api._interview_handle_prepare_close()
    assert writes == []


def test_unsaved_stop_keeps_ram_text_without_audio_or_transcript_writes(monkeypatch, isolated_output_dir):
    import audio.io as audio_io
    import output

    api = _auto_apply_api(monkeypatch)
    api.settings.mode = "interview"
    api.settings.engine = "nemotron"
    api.settings.interview_enabled = True
    api.settings.interview_save_meeting = False
    api.settings.glossary_auto_apply = False
    api._recording_save_materials = False
    stem = api._recording_stem
    api._ephemeral_stems = {stem}
    stopped = []
    api.session = SimpleNamespace(stop=lambda: stopped.append(True), elapsed=lambda: 2.0, loopback=object())
    api._interview_handle_start_begin(stem)

    def reject_write(*args, **kwargs):
        pytest.fail("An unsaved recording must not write materials or start a final pass")

    monkeypatch.setattr(audio_io, "save_session", reject_write)
    for name in ("write_both", "save_transcription_metadata", "write_qa_history", "write_interview_session"):
        monkeypatch.setattr(output, name, reject_write)
    api._start_transcription = reject_write
    # The choice belongs to this recording even if future preferences change.
    api.settings.mode = "call"
    api.settings.interview_save_meeting = True
    reply = api.stop_recording()
    assert reply == {"ok": True, "paths": {}, "ephemeral": True}
    assert stopped == [True] and api.session is None
    assert api._has_transcript and api._last_segments[0].text == "quick text"
    assert api.save_outputs(False)["error"]["key"] == "ghost.saveMeetingOff"
    assert api._interview_handle_prepare_close()
    assert list(isolated_output_dir.iterdir()) == []


def _quick_slot(api):
    return api.get_interview_session()["session"]["tiers"]["quick"]


def test_bug036_new_request_keeps_old_draft_owned_by_old_attempt(monkeypatch):
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    seen_during = []

    def generate(segments, profile, history, question, **kwargs):
        text = f"{kwargs['tier']}: {segments[-1].text}"
        if kwargs["tier"] == "quick" and "Second" in text:
            seen_during.append(copy.deepcopy(_quick_slot(api)))
            kwargs["on_delta"]({"answer": "", "details": ""})  # stream reset
            seen_during.append(copy.deepcopy(_quick_slot(api)))
            kwargs["on_delta"]({"answer": "Second draft", "details": ""})
            seen_during.append(copy.deepcopy(_quick_slot(api)))
        else:
            kwargs["on_delta"]({"answer": text, "details": ""})
        return _fake_result(answer=text)

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    first = api.ask_interview_answer("", "quick")
    pending[0].target()
    done = _quick_slot(api)
    first_attempt = done["attempt_id"]
    assert done["draft_complete"] is True
    assert done["draft_owner"] == {"request_id": first["request_id"], "attempt_id": first_attempt}

    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them"),
                        Segment(3, 5, "Second question?", speaker="them")])
    second = api.ask_interview_answer("", "quick")
    waiting = _quick_slot(api)
    assert waiting["state"] == "running"
    assert waiting["request_id"] == second["request_id"] != first["request_id"]
    assert waiting["attempt_id"] != first_attempt
    assert waiting["draft"]["answer"].startswith("quick: First")
    assert waiting["draft_owner"]["attempt_id"] == first_attempt, "old text keeps its owner"

    pending[2].target()
    before_text, after_reset, after_first_text = seen_during
    assert before_text["draft_owner"]["attempt_id"] == first_attempt
    assert after_reset["draft"] == before_text["draft"], "an empty reset never wipes text"
    assert after_first_text["draft"]["answer"] == "Second draft"
    assert after_first_text["draft_owner"]["attempt_id"] == waiting["attempt_id"]
    assert after_first_text["draft_complete"] is False
    final = _quick_slot(api)
    assert final["draft_complete"] is True
    assert final["draft_version"] > after_first_text["draft_version"]
    history = api.get_interview_session()["session"]["history"]
    assert [entry["attempt_id"] for entry in history if entry["tier"] == "quick"] == [
        first_attempt, waiting["attempt_id"],
    ]


def test_understood_question_streams_before_the_answer_without_taking_the_draft(monkeypatch):
    monkeypatch.setattr("gui.webapi.interview._INTERVIEW_DELTA_MIN_INTERVAL", 0.0)
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    _capture_result(monkeypatch, [])
    api.ask_interview_answer("", "quick")
    pending[0].target()
    old = _quick_slot(api)
    events = []

    def generate(segments, profile, history, question, **kwargs):
        if kwargs["tier"] == "quick":
            kwargs["on_delta"]({"resolved_question": "Which metrics do you track?",
                                "answer": "", "details": ""})
            events.extend(e for e in api.poll() if e["kind"] == "interview_delta")
            slot = _quick_slot(api)
            assert slot["resolved_question"] == "Which metrics do you track?"
            assert slot["draft_owner"]["attempt_id"] == old["attempt_id"]
        return {**_fake_result(answer="Lead time."), "resolved_question": "Which metrics do you track?"}

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them"),
                        Segment(3, 4, "Which metrics?", speaker="them")])
    api.poll()
    api.ask_interview_answer("", "quick")
    pending[2].target()
    assert events and events[-1]["payload"]["draft_owner"]["attempt_id"] == old["attempt_id"]
    assert events[-1]["payload"]["resolved_question"] == "Which metrics do you track?"
    history = api.get_interview_session()["session"]["history"]
    assert history[-1]["resolved_question"] == "Which metrics do you track?"


def test_bug036_cancel_and_error_keep_partial_text_incomplete(monkeypatch):
    from analysis import core

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Question?", speaker="them")])
    mode = {"value": "cancel"}

    def generate(segments, profile, history, question, **kwargs):
        if kwargs["tier"] != "quick":
            return _fake_result(answer="full")
        kwargs["on_delta"]({"answer": "Partial", "details": ""})
        if mode["value"] == "cancel":
            api.cancel_interview_answer("quick")
            raise core.AnalysisCancelled()
        raise RuntimeError("provider failed")

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    request = api.ask_interview_answer("", "quick")
    pending[0].target()
    cancelled = _quick_slot(api)
    assert cancelled["state"] == "ready" and cancelled["draft"]["answer"] == "Partial"
    assert cancelled["draft_complete"] is False, "a cancel never completes partial text"

    mode["value"] = "error"
    retry_reply = api.retry_interview_answer("quick")
    assert retry_reply["ok"] is True
    retried = _quick_slot(api)
    assert retried["request_id"] == request["request_id"]
    assert retried["attempt_id"] != cancelled["attempt_id"]
    assert retried["draft_owner"]["attempt_id"] == cancelled["attempt_id"], (
        "the same request's older attempt is shown as a previous attempt"
    )
    pending[-1].target()
    failed = _quick_slot(api)
    assert failed["state"] == "error"
    assert failed["draft_complete"] is False
    assert failed["draft_owner"]["attempt_id"] == retried["attempt_id"]


def test_reserve_is_not_called_after_even_unparsed_content(monkeypatch):
    from analysis import custom_api

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        kwargs["on_delta"]("content", '{"ans')
        raise RuntimeError("connection lost")

    monkeypatch.setattr(custom_api, "_request_json", request)
    with pytest.raises(RuntimeError, match="connection lost"):
        interview.generate_interview_answer(
            [Segment(0, 2, "Question?", speaker="them")], {}, [], "",
            provider="custom", model="primary", api_key="", base_url="http://localhost:1234/v1",
            tier="quick", on_delta=lambda value: None,
            fallback_provider="custom", fallback_model="reserve", fallback_base_url="http://localhost:5678/v1",
        )
    assert calls == ["primary"]


def test_one_reserve_attempt_before_content_keeps_actual_provider(monkeypatch):
    from analysis import custom_api

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        if payload["model"] == "primary":
            raise RuntimeError("primary unavailable")
        return {"model": "reserve", "choices": [{"message": {"content": json.dumps({"answer": "Recovered", "details": ""})}}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = interview.generate_interview_answer(
        [Segment(0, 2, "Question?", speaker="them")], {}, [], "",
        provider="custom", model="primary", api_key="", base_url="http://localhost:1234/v1",
        tier="quick", on_delta=lambda value: None,
        fallback_provider="custom", fallback_model="reserve", fallback_base_url="http://localhost:5678/v1",
    )
    assert calls == ["primary", "reserve"]
    assert result["fallback_used"] is True
    assert result["model"] == "reserve"


def _capture_follow(monkeypatch, seen):
    def generate(segments, profile, history, question, **kwargs):
        seen.append((kwargs["tier"], kwargs.get("full_follows", False)))
        kwargs["on_delta"]({"answer": "a", "details": ""})
        return _fake_result(answer="a")

    monkeypatch.setattr(interview, "generate_interview_answer", generate)


def test_auto_started_full_marks_its_quick_as_the_opening(monkeypatch):
    monkeypatch.setattr("gui.webapi.interview_tiers.FULL_WAIT_FOR_QUICK_S", 0.0)
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    seen = []
    _capture_follow(monkeypatch, seen)
    assert api.ask_interview_answer("", "quick")["ok"] and len(pending) == 2
    pending[0].target()
    pending[1].target()
    assert sorted(seen) == [("full", False), ("quick", True)]


def test_quick_without_autostart_stays_a_complete_answer(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"interview_full_autostart": False})
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    seen = []
    _capture_follow(monkeypatch, seen)
    assert api.ask_interview_answer("", "quick")["ok"] and len(pending) == 1
    pending[0].target()
    assert seen == [("quick", False)]


def test_retried_quick_is_a_complete_answer_not_an_opening(monkeypatch):
    from analysis import core

    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Question?", speaker="them")])
    seen = []

    def generate(segments, profile, history, question, **kwargs):
        seen.append((kwargs["tier"], kwargs.get("full_follows", False)))
        if kwargs["tier"] == "quick" and len(seen) == 1:
            raise core.AnalysisCancelled()
        kwargs["on_delta"]({"answer": "a", "details": ""})
        return _fake_result(answer="a")

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    api.ask_interview_answer("", "quick")
    pending[0].target()
    assert api.retry_interview_answer("quick")["ok"] is True
    pending[-1].target()
    assert seen[0] == ("quick", True)
    # Retry Quick never re-pairs with Full, so it must stand on its own.
    assert seen[-1] == ("quick", False)


def _capture_reasoning(monkeypatch, seen):
    def generate(segments, profile, history, question, **kwargs):
        seen.append((kwargs["tier"], kwargs.get("reasoning")))
        kwargs["on_delta"]({"answer": "a", "details": ""})
        return _fake_result(answer="a")

    monkeypatch.setattr(interview, "generate_interview_answer", generate)


@pytest.mark.parametrize("over,expected", [
    ({}, [("full", "medium"), ("quick", "off")]),
    ({"interview_quick_reasoning": "low", "interview_full_reasoning": "high"},
     [("full", "high"), ("quick", "low")]),
])
def test_tier_reasoning_level_is_frozen_at_admission(monkeypatch, over, expected):
    monkeypatch.setattr("gui.webapi.interview_tiers.FULL_WAIT_FOR_QUICK_S", 0.0)
    api = _make_api(monkeypatch, settings_over=over)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "First question?", speaker="them")])
    seen = []
    _capture_reasoning(monkeypatch, seen)
    assert api.ask_interview_answer("", "quick")["ok"] and len(pending) == 2
    api.settings.interview_quick_reasoning = "high"
    api.settings.interview_full_reasoning = "off"
    pending[0].target()
    pending[1].target()
    assert sorted(seen) == expected


def test_retry_keeps_the_frozen_reasoning_level(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"interview_full_autostart": False,
                                                "interview_quick_reasoning": "medium"})
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Question?", speaker="them")])
    seen = []
    _capture_reasoning(monkeypatch, seen)
    assert api.ask_interview_answer("", "quick")["ok"]
    pending.pop().target()
    api.settings.interview_quick_reasoning = "high"
    assert api.retry_interview_answer("quick")["ok"]
    pending.pop().target()
    assert seen == [("quick", "medium"), ("quick", "medium")]


def test_set_interview_tier_saves_a_valid_reasoning_level(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: True)
    reply = api.set_interview_tier("full", "openrouter", "m", "", "", "high")
    assert reply["ok"] and reply["settings"]["interview_full_reasoning"] == "high"
    assert api.settings.interview_full_reasoning == "high"

    for kept in (None, "", "  "):
        unchanged = api.set_interview_tier("full", "openrouter", "m", "", "", kept)
        assert unchanged["ok"] and "interview_full_reasoning" not in unchanged["settings"]
        assert api.settings.interview_full_reasoning == "high"

    rejected = api.set_interview_tier("full", "openrouter", "m", "", "", "max")
    assert rejected["ok"] is False
    assert api.settings.interview_full_reasoning == "high"


def test_failed_save_rolls_the_reasoning_level_back(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: False)
    reply = api.set_interview_tier("quick", "", "", "", "", "high")
    assert reply["ok"] is False
    assert api.settings.interview_quick_reasoning == "off"
