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
        return {"model": "test-model", "choices": [{"message": {"content": json.dumps({
            "answer": "Answer to the new question.", "details": "",
        })}, "finish_reason": "stop"}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert api.ask_interview_answer("", "quick")["ok"] is True
    for thread in pending:
        thread.target()
    assert len(sent) == 2
    for payload in sent:
        user = payload["messages"][1]["content"]
        assert "<current_question>\nNew gray question?\n</current_question>" in user
    history = api.get_interview_session()["session"]["history"]
    assert {entry["question"] for entry in history} == {"New gray question?"}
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
