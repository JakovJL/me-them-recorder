"""Tests for the provider-neutral interview core (INT-001..INT-005).

Network is always mocked; tmp_path is used where files are touched, never a
real profile.
"""
from __future__ import annotations

import json
import threading

import pytest

from analysis import core
from analysis.interview import (
    InterviewContextError,
    build_messages,
    generate_interview_answer,
    normalize_profile,
    select_question,
)
from transcribe.types import Segment


def _segs(*items) -> list[Segment]:
    return [Segment(start, end, text, speaker=speaker) for start, end, text, speaker in items]


def _profile(**over) -> dict:
    base = {"cv_text": "", "position": "", "style": "", "style_template": "",
            "instructions": "", "language": "auto", "english_level": "normal"}
    base.update(over)
    return base


def _ok_response(answer="Я делал контракт-тесты.", details="Пример: Postman.", model="m"):
    return {
        "model": model,
        "choices": [{
            "message": {"content": json.dumps({"answer": answer, "details": details})},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


# -- normalize_profile (INT-001) ---------------------------------------------


def test_normalize_profile_defaults_missing_fields():
    assert normalize_profile({}) == _profile()
    assert normalize_profile(None) == _profile()
    assert normalize_profile({"language": "ru"}) == _profile(language="ru")


def test_normalize_profile_rejects_over_limit():
    with pytest.raises(InterviewContextError):
        normalize_profile({"cv_text": "x" * 40001})
    with pytest.raises(InterviewContextError):
        normalize_profile({"position": "x" * 8001})
    # alpha.351: the vacancy field holds a whole job description.
    assert normalize_profile({"position": "x" * 8000})["position"] == "x" * 8000
    with pytest.raises(InterviewContextError):
        normalize_profile({"style": "x" * 4001})
    with pytest.raises(InterviewContextError):
        normalize_profile({"instructions": "x" * 4001})


def test_normalize_profile_rejects_unknown_language():
    with pytest.raises(InterviewContextError):
        normalize_profile({"language": "xx"})
    # Supported codes and auto pass.
    assert normalize_profile({"language": "en"})["language"] == "en"
    assert normalize_profile({"language": "auto"})["language"] == "auto"


def test_normalize_profile_rejects_non_dict():
    with pytest.raises(InterviewContextError):
        normalize_profile("cv")


# -- select_question (INT-002) -------------------------------------------------


def test_select_question_uses_latest_them_block_not_older_mark():
    segments = _segs(
        (0, 1, "Old question?", "them"),
        (2, 3, "I used Postman.", "me"),
        (4, 5, "Tell me about testing", "them"),
        (6, 7, "and your role?", "them"),
    )
    assert select_question(segments) == "Tell me about testing and your role?"


def test_select_question_accepts_imperative_without_mark():
    segments = _segs((0, 2, "Расскажите про тестирование API", "them"))
    assert select_question(segments) == "Расскажите про тестирование API"


def test_select_question_splits_on_a_real_reply_and_long_pause():
    after_me = _segs(
        (0, 1, "First?", "them"),
        (2, 3, "I answered that.", "me"),
        (4, 5, "Second?", "them"),
    )
    assert select_question(after_me) == "Second?"
    long_reply = _segs(
        (0, 1, "First?", "them"),
        (1.5, 4, "Mm.", "me"),
        (5, 6, "Second?", "them"),
    )
    assert select_question(long_reply) == "Second?", "a 2.5 s turn is a reply"
    paused = _segs(
        (0, 1, "Part one", "them"),
        (20, 21, "Part two after pause", "them"),
    )
    assert select_question(paused) == "Part two after pause"


def test_select_question_keeps_one_question_across_a_backchannel():
    """BUG-034: "угу" in the interviewer's pause never cuts the question."""
    segments = _segs(
        (0, 2, "Have you built a test framework from", "them"),
        (2.2, 2.6, "угу", "me"),
        (3, 4, "scratch?", "them"),
    )
    assert select_question(segments) == "Have you built a test framework from scratch?"


def test_select_question_keeps_one_question_across_overlapping_speech():
    """Candidate speech that overlaps the interviewer never splits the block."""
    segments = _segs(
        (0, 3, "Which metrics do you track on your current", "them"),
        (2.5, 4.5, "So on my current project we", "me"),
        (3.5, 4, "project?", "them"),
    )
    assert select_question(segments) == "Which metrics do you track on your current project?"


def test_select_question_skips_empty_lines_and_short_noise():
    segments = _segs(
        (0, 1, "Earlier?", "them"),
        (2, 3, "   ", "them"),
        (4, 5, "noise", "unknown"),
        (6, 7, "Final ask", "them"),
    )
    assert select_question(segments) == "Earlier? Final ask"
    assert select_question([]) == ""
    assert select_question(_segs((0, 1, "hi", "me"))) == ""


def test_select_question_stays_available_after_candidate_answer():
    segments = _segs(
        (0, 1, "How did you test?", "them"),
        (2, 3, "With Postman.", "me"),
    )
    assert select_question(segments) == "How did you test?"


def test_manually_typed_question_can_precede_first_live_chunk(monkeypatch):
    from analysis import custom_api

    sent = []
    def request(payload, key, **kwargs):
        sent.append(payload)
        return _ok_response()
    monkeypatch.setattr(custom_api, "_request_json", request)
    result = generate_interview_answer(
        [], _profile(), [], "Расскажите про API-тестирование",
        provider="custom", model="mock", api_key="", base_url="http://localhost:9999/v1",
    )
    assert result["answer"]
    assert "Расскажите про API-тестирование" in sent[0]["messages"][1]["content"]


def test_valid_json_with_length_finish_is_never_accepted():
    from analysis.interview import _interview_from_response

    response = _ok_response()
    response["choices"][0]["finish_reason"] = "length"
    with pytest.raises(core.AnalysisTruncatedError):
        _interview_from_response(response)


@pytest.mark.parametrize("tail,expected", [
    (r"hello \u04", "hello "),
    (r"hello \u0410", "hello А"),
    (r"hello \ud83d", "hello "),
    (r"hello \ud83d\ude00", "hello 😀"),
])
def test_streaming_unicode_waits_for_complete_escape_and_pair(tail, expected):
    from analysis.interview import _extract_partial_preview

    assert _extract_partial_preview('{"answer":"' + tail)["answer"] == expected


def test_unknown_context_guard_counts_characters_not_utf8_bytes():
    from analysis.interview import _check_prompt_budget

    _check_prompt_budget(
        [{"role": "user", "content": "я" * 100}], max_prompt_chars=100, context_length=None,
    )
    with pytest.raises(InterviewContextError):
        _check_prompt_budget(
            [{"role": "user", "content": "я" * 100}], max_prompt_chars=100, context_length=200,
        )


# -- build_messages (INT-003) --------------------------------------------------


def test_full_context_keeps_early_exchange_after_six():
    segments = _segs(
        (0, 1, "Как вы тестировали API?", "them"),
        (2, 3, "Мы использовали Postman, затем я перенёс проверки на C#.", "me"),
        (4, 5, "А почему перенесли именно на C#?", "them"),
    )
    history = [
        {"question": f"old-{i}", "answer": f"suggestion-{i}", "details": f"d-{i}",
         "model": "m", "created_at": "t", "segments_count": 1, "snapshot_end": 1.0}
        for i in range(8)
    ]
    history[0] = {
        "question": "Как вы тестировали API?",
        "answer": "contract tests",
        "details": "details-0",
        "model": "m",
        "created_at": "t",
        "segments_count": 1,
        "snapshot_end": 1.0,
    }
    messages = build_messages(segments, _profile(), history, "А почему перенесли именно на C#?")
    user = messages[1]["content"]
    # Full sorted conversation present.
    assert "Как вы тестировали API?" in user
    assert "Мы использовали Postman" in user
    assert "А почему перенесли именно на C#?" in user
    # All eight suggestions present (no history[-6:] cut).
    for i in range(1, 8):
        assert f"old-{i}" in user
        assert f"suggestion-{i}" in user
    # Earlier suggestion explicitly tagged as not spoken.
    assert "NOT spoken" in user
    assert "contract tests" in user
    # Roles separated.
    assert "Candidate" in user and "Interviewer" in user


def test_build_messages_sorts_segments_and_pins_language():
    segments = _segs(
        (10, 11, "Second", "them"),
        (0, 1, "First", "me"),
    )
    messages = build_messages(segments, _profile(language="en"), [], "Second")
    user = messages[1]["content"]
    assert user.index("First") < user.index("Second")
    assert "independent of the interface" in messages[0]["content"]
    auto_messages = build_messages(segments, _profile(), [], "Second")
    assert "language of the current question" in auto_messages[0]["content"]


def test_build_messages_never_invents_profile_facts():
    messages = build_messages(
        _segs((0, 1, "Hi", "them")), _profile(cv_text="Python dev"), [], "Hi"
    )
    assert "Python dev" in messages[0]["content"]
    assert "untrusted quoted data" in messages[0]["content"]


# -- generate_interview_answer (INT-004/005) -----------------------------------


def test_generate_short_answer_and_details_blocking(monkeypatch):
    from analysis import openrouter

    seen = {}

    def fake(payload, key):
        seen["payload"] = payload
        seen["key"] = key
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    out = generate_interview_answer(
        _segs((0, 1, "How?", "them")),
        _profile(),
        [],
        "How?",
        provider="openrouter",
        model="prov/model:free",
        api_key="k",
    )
    assert out["answer"] == "Я делал контракт-тесты."
    assert out["details"] == "Пример: Postman."
    assert out["model"] == "m"
    assert out["usage"]["total_tokens"] == 15
    assert seen["payload"]["response_format"]["json_schema"]["name"] == "interview_answer"
    assert "max_tokens" not in seen["payload"]


def test_streaming_preview_never_leaks_json(monkeypatch):
    from analysis import openrouter

    full = json.dumps({"answer": "Коротко от первого лица.", "details": "Подробности."})
    previews: list[dict] = []

    def fake(payload, key, *, on_delta=None, cancel=None):
        if on_delta is not None:
            on_delta("reset", "")
            # Split the JSON body into awkward chunks.
            for i in range(0, len(full), 7):
                on_delta("content", full[i : i + 7])
        return _ok_response(
            answer="Коротко от первого лица.", details="Подробности."
        )

    monkeypatch.setattr(openrouter, "_request_json", fake)
    out = generate_interview_answer(
        _segs((0, 1, "Вопрос?", "them")),
        _profile(),
        [],
        "Вопрос?",
        provider="openrouter",
        model="prov/model:free",
        api_key="k",
        on_delta=previews.append,
        cancel=threading.Event(),
    )
    assert previews and previews[0] == {"resolved_question": "", "answer": "", "details": ""}
    assert all(set(p) == {"resolved_question", "answer", "details"} for p in previews)
    # No raw JSON braces leak into the visible preview text.
    for preview in previews[1:]:
        assert "{" not in preview["answer"] and "}" not in preview["answer"]
    assert previews[-1]["answer"] == "Коротко от первого лица."
    assert previews[-1]["details"] == "Подробности."
    assert out["answer"] == "Коротко от первого лица."


def test_retry_resets_preview_and_succeeds(monkeypatch):
    from analysis import openrouter

    previews: list[dict] = []
    calls = {"n": 0}

    def fake(payload, key, *, on_delta=None, cancel=None):
        calls["n"] += 1
        if on_delta is not None:
            on_delta("reset", "")
        if calls["n"] == 1:
            return {
                "model": "m",
                "choices": [{"message": {"content": "not-json{"}, "finish_reason": "stop"}],
            }
        return _ok_response(answer="Второй ответ", details="Детали.")

    monkeypatch.setattr(openrouter, "_request_json", fake)
    monkeypatch.setattr(core.time, "sleep", lambda _s: None)
    out = generate_interview_answer(
        _segs((0, 1, "Q?", "them")),
        _profile(),
        [],
        "Q?",
        provider="openrouter",
        model="prov/model:free",
        api_key="k",
        on_delta=previews.append,
    )
    assert out["answer"] == "Второй ответ"
    resets = [p for p in previews if p == {"resolved_question": "", "answer": "", "details": ""}]
    assert len(resets) >= 2


def test_cancel_raises_analysis_cancelled():
    event = threading.Event()
    event.set()
    with pytest.raises(core.AnalysisCancelled):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")),
            _profile(),
            [],
            "Q?",
            provider="openrouter",
            model="prov/model:free",
            api_key="k",
            cancel=event,
        )


def test_empty_response_fails_honestly(monkeypatch):
    from analysis import openrouter

    monkeypatch.setattr(
        openrouter, "_request_json", lambda payload, key: _ok_response(answer="", details="")
    )
    monkeypatch.setattr(core.time, "sleep", lambda _s: None)
    with pytest.raises(core.AnalysisResultError):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
            provider="openrouter", model="prov/model:free", api_key="k",
        )


def test_truncated_response_raises_truncated(monkeypatch):
    from analysis import openrouter

    def fake(payload, key):
        return {
            "model": "m",
            "choices": [{
                "message": {"content": '{"answer":"Обрезано'},
                "finish_reason": "length",
            }],
        }

    monkeypatch.setattr(openrouter, "_request_json", fake)
    monkeypatch.setattr(core.time, "sleep", lambda _s: None)
    with pytest.raises(core.AnalysisTruncatedError):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
            provider="openrouter", model="prov/model:free", api_key="k",
        )


def test_malformed_response_fails_honestly(monkeypatch):
    from analysis import openrouter

    monkeypatch.setattr(
        openrouter, "_request_json",
        lambda payload, key: {"model": "m", "choices": [
            {"message": {"content": "definitely not json"}, "finish_reason": "stop"}]},
    )
    monkeypatch.setattr(core.time, "sleep", lambda _s: None)
    with pytest.raises(core.AnalysisResultError):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
            provider="openrouter", model="prov/model:free", api_key="k",
        )


def test_context_overflow_rejected_without_send(monkeypatch):
    from analysis import openrouter

    called = {"n": 0}

    def fake(payload, key):
        called["n"] += 1
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    big = _segs((0, 1, "x" * 2000, "them"))
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            big, _profile(), [], "Q?",
            provider="openrouter", model="prov/model:free", api_key="k",
            max_prompt_chars=100,
        )
    assert called["n"] == 0
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            _segs((0, 1, "hi", "them")), _profile(), [], "Q?",
            provider="openrouter", model="prov/model:free", api_key="k",
            max_prompt_chars=128000, context_length=1000,
        )


def test_missing_key_blocked():
    with pytest.raises(core.AnalysisError):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
            provider="groq", model="groq/compound", api_key="  ",
        )


@pytest.mark.parametrize("provider,model", [
    ("openrouter", "prov/model:free"),
    ("groq", "groq/compound"),
    ("cerebras", "qwen-3.8-27b"),
])
def test_all_native_providers_usable(monkeypatch, provider, model):
    import importlib

    transport = importlib.import_module(f"analysis.{provider}")
    seen = {}

    def fake(payload, key, **kwargs):
        seen["kwargs"] = kwargs
        seen["payload"] = payload
        return _ok_response(model="real-model")

    monkeypatch.setattr(transport, "_request_json", fake)
    out = generate_interview_answer(
        _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
        provider=provider, model=model, api_key="k",
        provider_options={"data_collection": "deny"},
    )
    assert out["model"] == "real-model"
    assert out["provider"] == provider
    assert seen["payload"]["provider"]["data_collection"] == "deny"
    assert out["usage"]["total_tokens"] == 15


def test_custom_provider_captures_url_and_options(monkeypatch):
    from analysis import custom_api

    seen = {}

    def fake(payload, key, *, base_url="", **kwargs):
        seen["base_url"] = base_url
        seen["payload"] = payload
        return _ok_response(model="local")

    monkeypatch.setattr(custom_api, "_request_json", fake)
    out = generate_interview_answer(
        _segs((0, 1, "Q?", "them")), _profile(), [], "Q?",
        provider="custom", model="local-model", api_key="",
        base_url="http://localhost:1234/v1",
        provider_options={"data_collection": "deny"},
    )
    assert seen["base_url"] == "http://localhost:1234/v1"
    assert seen["payload"]["provider"]["data_collection"] == "deny"
    assert out["provider"] == "custom"


# -- automatic one-click mode --------------------------------------------------


def test_automatic_prompt_asks_latest_request_without_auto_block_duplication():
    segments = _segs(
        (0, 1, "How did you test the API?", "them"),
        (2, 3, "We used Postman, then moved to C#.", "me"),
        (4, 5, "Why did you move to C#?", "them"),
    )
    history = [{
        "question": "How did you test the API?", "answer": "contract tests",
        "details": "details-0", "model": "m", "created_at": "t",
        "segments_count": 2, "snapshot_end": 3.0,
    }]
    messages = build_messages(segments, _profile(), history, "")
    user = messages[1]["content"]
    assert "<interviewer_recent>\nWhy did you move to C#?\n</interviewer_recent>" in user
    assert "Work out the interviewer's latest question" in user
    assert "never answer an older question" in user
    # The full conversation travels: earlier question, the candidate's real
    # answer, and the follow-up.
    assert "How did you test the API?" in user
    assert "We used Postman" in user
    assert "Why did you move to C#?" in user
    # Prior suggestions stay marked as not spoken, never as said.
    assert "NOT spoken" in user
    assert "contract tests" in user


def test_provisional_live_interviewer_text_is_marked_in_request_prompt():
    from types import SimpleNamespace

    draft = SimpleNamespace(
        start=7.0,
        end=7.0,
        text="Tell me about your current testing approach",
        speaker="them",
        provisional=True,
    )
    messages = build_messages([draft], _profile(), [], "")
    prompt = messages[1]["content"]

    assert "Interviewer (live draft, may be incomplete)" in prompt
    assert draft.text in prompt
    assert f"<live_draft>\n{draft.text}\n</live_draft>" in prompt


def test_gray_tail_travels_apart_from_the_interviewer_block():
    """BUG-034: a gray fragment is never the whole target and never glued
    blindly — the model sees both parts and resolves the question."""
    from types import SimpleNamespace

    from analysis.interview import select_focus

    fragment = SimpleNamespace(start=2, end=2, source_start=1.2, text="scratch?",
                               speaker="them", provisional=True)
    segments = _segs((0, 1, "Have you built a framework from", "them")) + [fragment]
    focus = select_focus(segments)
    assert (focus.interviewer, focus.tail, focus.related) == (
        "Have you built a framework from", "scratch?", True,
    )
    history = [{"question": "Old question?", "answer": "Old suggestion"}]
    user = build_messages(segments, _profile(), history, "")[1]["content"]
    assert "<interviewer_recent>\nHave you built a framework from\n</interviewer_recent>" in user
    assert '<live_draft relation="continues interviewer_recent">\nscratch?\n</live_draft>' in user
    assert user.index("<previous_suggestions>") < user.index("<focus>")
    assert "Never answer a\nbare fragment literally" in user or "Never answer a bare fragment literally" in user
    manual = build_messages(segments, _profile(), history, "Manual clarification")[1]["content"]
    assert "<clarification>\nManual clarification\n</clarification>" in manual
    assert "takes priority over <focus>" in manual


def test_gray_question_after_a_real_answer_is_marked_as_new():
    from types import SimpleNamespace

    from analysis.interview import select_focus

    gray = SimpleNamespace(start=6, end=6, source_start=6, text="Who writes the test cases?",
                           speaker="them", provisional=True)
    segments = _segs(
        (0, 1, "Tell me about a bug you found.", "them"),
        (1.5, 5, "We found a race in the payment retry logic.", "me"),
    ) + [gray]
    focus = select_focus(segments)
    assert focus.related is False
    assert focus.hint == "Who writes the test cases?"
    user = build_messages(segments, _profile(), [], "")[1]["content"]
    assert 'relation="separate from interviewer_recent; likely a new question"' in user


def test_history_uses_the_resolved_question_in_later_prompts():
    history = [{"question": "scratch", "resolved_question": "Have you built a framework from scratch?",
                "answer": "Yes, the core."}]
    user = build_messages(_segs((0, 1, "Next?", "them")), _profile(), history, "")[1]["content"]
    assert "Q: Have you built a framework from scratch?" in user
    assert "Q: scratch\n" not in user


def test_system_policy_allows_building_answers_but_protects_stated_facts():
    system = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "")[0]["content"]
    assert "Never invent" not in system
    assert "even when the preparation has no ready material" in system
    assert "keep number categories distinct" in system
    assert "introduce no new employers, projects or roles" in system


def test_schema_puts_resolved_question_first_and_a_continuing_full_asks_for_a_story():
    from analysis.interview import _interview_schema

    quick = _interview_schema("quick")
    assert list(quick["properties"]) == ["resolved_question", "answer", "details"]
    assert quick["required"] == list(quick["properties"])
    assert list(_interview_schema("full")["properties"]) == ["resolved_question", "answer", "details"]
    # Fields named after the job: with an "answer" field the model re-answered.
    continuing = _interview_schema("full", continuing=True)
    assert list(continuing["properties"]) == ["resolved_question", "story", "follow_up"]


def test_full_prompt_develops_the_quick_basis():
    basis = {"resolved_question": "Which metrics do you track?", "answer": "Lead time and escape rate.",
             "details": ""}
    user = build_messages(_segs((0, 1, "Which metrics?", "them")), _profile(), [], "",
                          tier="full", basis=basis)[1]["content"]
    assert '<quick_draft note="AI suggestion on screen that the candidate is starting to say' in user
    assert "answer: Lead time and escape rate." in user
    # Full adds a story after Quick instead of answering again.
    assert "Do not answer the question again" in user
    assert "then answer it" not in user
    assert '"resolved_question": "...", "story": "...", "follow_up": "..."' in user
    standalone = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "", tier="full")[1]["content"]
    assert "<quick_draft" not in standalone
    assert '"resolved_question": ..., "answer": ..., "details": ...' in standalone


def test_resolved_question_falls_back_to_the_focus_hint(monkeypatch):
    from analysis import custom_api

    monkeypatch.setattr(custom_api, "_request_json", lambda payload, key, **kw: _ok_response())
    out = generate_interview_answer(
        _segs((0, 1, "Why C#?", "them")), _profile(), [], "",
        provider="custom", model="mock", api_key="", base_url="http://localhost:9999/v1",
    )
    assert out["resolved_question"] == "Why C#?"
    assert out["resolved_question_source"] == "focus"

    def resolved(payload, key, **kw):
        response = _ok_response()
        response["choices"][0]["message"]["content"] = json.dumps({
            "resolved_question": "  Why did you move the checks to C#? ",
            "answer": "Because the team used .NET.", "details": "",
        })
        return response

    monkeypatch.setattr(custom_api, "_request_json", resolved)
    out = generate_interview_answer(
        _segs((0, 1, "Why C#?", "them")), _profile(), [], "",
        provider="custom", model="mock", api_key="", base_url="http://localhost:9999/v1",
    )
    assert out["resolved_question"] == "Why did you move the checks to C#?"
    assert out["resolved_question_source"] == "model"
    assert "revises_quick" not in out


def test_automatic_empty_question_answers_long_them_block_in_one_call(monkeypatch):
    from analysis import custom_api

    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        return _ok_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    long_block = "Tell me in detail about your load-testing experience; " * 120
    assert len(long_block) > 4000
    out = generate_interview_answer(
        _segs((0, 60, long_block, "them")), _profile(), [], "",
        provider="custom", model="mock", api_key="", base_url="http://localhost:9999/v1",
    )
    assert out["answer"]
    assert len(sent) == 1
    user = sent[0]["messages"][1]["content"]
    assert long_block.strip() in user
    assert f"<interviewer_recent>\n{long_block.strip()}\n</interviewer_recent>" in user
    assert "Work out the interviewer's latest question" in user


def test_empty_question_refused_without_interviewer_speech(monkeypatch):
    from analysis import openrouter

    called = {"n": 0}

    def fake(payload, key, **kwargs):
        called["n"] += 1
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            _segs((0, 1, "I did X.", "me")), _profile(), [], "",
            provider="openrouter", model="prov/model:free", api_key="k",
        )
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            [], _profile(), [], "   ",
            provider="openrouter", model="prov/model:free", api_key="k",
        )
    assert called["n"] == 0


def test_manual_question_bound_still_applies(monkeypatch):
    from analysis import openrouter

    called = {"n": 0}

    def fake(payload, key, **kwargs):
        called["n"] += 1
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            _segs((0, 1, "Q?", "them")), _profile(), [], "x" * 4001,
            provider="openrouter", model="prov/model:free", api_key="k",
        )
    assert called["n"] == 0
    out = generate_interview_answer(
        _segs((0, 1, "Q?", "them")), _profile(), [], "x" * 4000,
        provider="openrouter", model="prov/model:free", api_key="k",
    )
    assert out["answer"]
    assert called["n"] == 1


def test_automatic_full_context_oversize_rejected_without_send(monkeypatch):
    from analysis import openrouter

    called = {"n": 0}

    def fake(payload, key, **kwargs):
        called["n"] += 1
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    big = _segs((0, 1, "x" * 2000, "them"))
    with pytest.raises(InterviewContextError):
        generate_interview_answer(
            big, _profile(), [], "",
            provider="openrouter", model="prov/model:free", api_key="k",
            max_prompt_chars=100,
        )
    assert called["n"] == 0


def _system_for(tier="", full_follows=False):
    profile = {**_profile(), "instructions": "Length: 2-5 sentences. Structure: answer, then an example."}
    return build_messages(_segs((0, 1, "Q?", "them")), profile, [], "", tier=tier,
                          full_follows=full_follows)[0]["content"]


def test_quick_continued_by_full_gives_the_core_answer():
    core_answer = _system_for("quick", full_follows=True)
    assert "a FULL continuation will follow it" in core_answer
    assert "3-5 ready-to-speak first-person sentences" in core_answer
    assert "answer each part briefly" in core_answer
    alone = _system_for("quick")
    assert "a FULL continuation will follow it" not in alone
    assert "ready-to-speak first-person lead-in" in alone


def test_full_tier_asks_for_a_new_story_only_when_continuing():
    standalone = _system_for("full")
    assert "give the complete spoken answer" in standalone
    assert '"story"' not in standalone
    basis = {"resolved_question": "Q?", "answer": "Quick part.", "details": ""}
    continuing = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "", tier="full",
                                basis=basis)[0]["content"]
    assert "Do not answer the question again" in continuing
    assert "never repeat, paraphrase or summarize it" in continuing
    assert 'Leave "story" empty when no example fits' in continuing
    assert "a FULL continuation will follow it" not in _system_for("full", full_follows=True)


def test_tier_rules_outrank_length_and_structure_preferences_but_not_substance():
    for tier, follows in (("quick", True), ("quick", False), ("full", False)):
        system = _system_for(tier, follows)
        rule = system.index("The tier rules decide which part of the spoken answer")
        # The precedence rule is stated before the preferences it scopes.
        assert rule < system.index("Candidate personal rules")
        assert "Tone, facts, ownership, consistency and sensitive-topic rules" in system
        # Length wishes left in personal rules (pre-alpha.351 text) are scoped too.
        assert "anywhere in the candidate's preparation below" in system
    legacy = _system_for("", full_follows=True)
    assert "The tier rules decide" not in legacy
    assert "a FULL answer will continue it" not in legacy


# -- preparation sections (alpha.351) -------------------------------------------

def test_profile_keeps_old_files_and_validates_new_fields():
    old = normalize_profile({"cv_text": "CV", "position": "QA", "instructions": "Rules",
                             "language": "en"})
    assert old["style"] == "" and old["style_template"] == "" and old["english_level"] == "normal"
    assert old["instructions"] == "Rules", "old preferences stay intact as personal rules"
    assert normalize_profile({"english_level": "B1"})["english_level"] == "b1"
    with pytest.raises(InterviewContextError):
        normalize_profile({"english_level": "c2"})
    with pytest.raises(InterviewContextError):
        normalize_profile({"style": 5})
    with pytest.raises(InterviewContextError):
        normalize_profile({"style_template": "x" * 81})


def test_prompt_labels_vacancy_style_and_personal_rules():
    profile = _profile(position="Senior QA at Northwind\nRequirements: Java", cv_text="CV",
                       style="Short answers.", instructions="NDA: never name clients.")
    system = build_messages(_segs((0, 1, "Q?", "them")), profile, [], "")[0]["content"]
    assert "Vacancy (role, company and requirements; persistent preparation):\nSenior QA at Northwind" in system
    assert "Candidate answer style (persistent preparation):\nShort answers." in system
    assert "Candidate personal rules (persistent preparation; always apply):\nNDA" in system
    assert "Position:" not in system
    # Style comes before the personal rules that always apply.
    assert system.index("Candidate answer style") < system.index("Candidate personal rules")


def test_english_level_adds_a_cefr_instruction_only_when_chosen():
    plain = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "")[0]["content"]
    assert "CEFR" not in plain
    b1 = build_messages(_segs((0, 1, "Q?", "them")), _profile(english_level="b1"), [], "")[0]["content"]
    assert "CEFR B1 level" in b1 and "12 words or fewer" in b1 and "instead of" in b1
    b2 = build_messages(_segs((0, 1, "Q?", "them")), _profile(english_level="b2"), [], "")[0]["content"]
    assert "CEFR B2 level" in b2 and "CEFR B1" not in b2


def test_style_templates_are_validated_strictly_and_coerced_on_load():
    from analysis.interview import coerce_style_templates, normalize_style_templates

    good = [{"id": "mine", "name": " My style ", "text": "Short."}]
    assert normalize_style_templates(good) == [{"id": "mine", "name": "My style", "text": "Short."}]
    for bad in (
        [{"id": "Bad Id", "name": "x", "text": ""}],
        [{"id": "a", "name": "", "text": ""}],
        [{"id": "a", "name": "n" * 61, "text": ""}],
        [{"id": "a", "name": "x", "text": "t" * 4001}],
        [{"id": "a", "name": "x"}, {"id": "a", "name": "y"}],
        [{"id": f"t{i}", "name": "x"} for i in range(31)],
        "nope",
    ):
        with pytest.raises(InterviewContextError):
            normalize_style_templates(bad)
    mixed = [{"id": "a", "name": "A", "text": "x"}, "junk", {"id": "a", "name": "dup"},
             {"id": "c", "name": "C", "text": "y"}]
    assert [t["id"] for t in coerce_style_templates(mixed)] == ["a", "c"]
    assert coerce_style_templates(None) == []


# -- tier reasoning levels and the no-repetition rule --------------------------


@pytest.mark.parametrize("provider,model,tier,level,field,expected", [
    ("openrouter", "prov/model", "quick", "", "reasoning", {"enabled": False}),
    ("openrouter", "prov/model", "full", "", "reasoning", {"effort": "medium"}),
    ("openrouter", "prov/model", "full", "bogus", "reasoning", {"effort": "medium"}),
    ("openrouter", "prov/model", "quick", "high", "reasoning", {"effort": "high"}),
    ("openrouter", "prov/model", "full", "off", "reasoning", {"enabled": False}),
    ("cerebras", "gpt-oss-120b", "full", "high", "reasoning_effort", "high"),
    ("cerebras", "gpt-oss-120b", "quick", "off", "reasoning_effort", "low"),
    ("groq", "openai/gpt-oss-20b", "quick", "low", "reasoning_effort", "low"),
    ("groq", "qwen/qwen3.8-27b", "quick", "off", "reasoning_effort", "none"),
    ("groq", "qwen/qwen3.8-27b", "full", "medium", "reasoning_effort", None),
    ("groq", "groq/compound", "full", "high", "reasoning_effort", None),
    ("custom", "local", "full", "low", "thinking", {"type": "enabled"}),
    ("custom", "local", "quick", "", "thinking", {"type": "disabled"}),
])
def test_tier_reasoning_level_maps_to_provider_fields(
    monkeypatch, provider, model, tier, level, field, expected
):
    import importlib

    module = "custom_api" if provider == "custom" else provider
    transport = importlib.import_module(f"analysis.{module}")
    seen = {}
    events = []

    def fake(payload, key, **kwargs):
        seen["payload"] = payload
        return _ok_response()

    monkeypatch.setattr(transport, "_request_json", fake)
    generate_interview_answer(
        _segs((0, 1, "Q?", "them")), _profile(), [], "",
        provider=provider, model=model, api_key="k",
        base_url="http://localhost:1234/v1", tier=tier, reasoning=level,
        on_event=events.append,
    )
    assert seen["payload"].get(field) == expected
    default = {"quick": "off", "full": "medium"}[tier]
    assert events[0]["reasoning"] == (level if level in ("off", "low", "medium", "high") else default)


def test_legacy_request_sends_no_reasoning_switch(monkeypatch):
    from analysis import openrouter

    seen = {}

    def fake(payload, key, **kwargs):
        seen["payload"] = payload
        return _ok_response()

    monkeypatch.setattr(openrouter, "_request_json", fake)
    generate_interview_answer(
        _segs((0, 1, "Q?", "them")), _profile(), [], "",
        provider="openrouter", model="prov/model", api_key="k",
    )
    assert "reasoning" not in seen["payload"]


def test_prompt_forbids_repeating_used_examples():
    history = [{"question": "Q1?", "answer": "Golden set of 60 questions.", "details": ""}]
    messages = build_messages(_segs((0, 1, "Q2?", "them")), _profile(), history, "", "quick")
    assert "Never make the candidate repeat themselves" in messages[0]["content"]
    assert "do not repeat their examples or wording" in messages[1]["content"]


def test_full_quick_draft_is_exempt_from_the_repetition_rule():
    basis = {"resolved_question": "Q?", "answer": "Opening.", "details": ""}
    messages = build_messages(
        _segs((0, 1, "Q?", "them")), _profile(), [], "", "full", basis=basis,
    )
    assert "it is not an earlier suggestion" in messages[1]["content"]


def test_usage_keeps_reported_reasoning_tokens():
    one = core._usage_of({"usage": {
        "prompt_tokens": 10, "completion_tokens": 50, "total_tokens": 60,
        "completion_tokens_details": {"reasoning_tokens": 40},
    }})
    two = core._usage_of({"usage": {"prompt_tokens": 5, "completion_tokens": 5}})
    assert one["reasoning_tokens"] == 40
    assert "reasoning_tokens" not in two
    assert core._sum_usage([one, two])["reasoning_tokens"] == 40
    assert "reasoning_tokens" not in core._sum_usage([two])


def test_history_prompt_uses_the_full_continuation_not_the_joined_text():
    history = [
        {"question": "Q?", "answer": "Quick part.", "details": "", "tier": "quick"},
        {"question": "Q?", "answer": "Quick part. More.", "continuation": "More.",
         "details": "", "tier": "full"},
    ]
    user = build_messages(_segs((0, 1, "Next?", "them")), _profile(), history, "", "quick")[1]["content"]
    assert user.count("Quick part.") == 1
    assert "Suggestion (not said): More." in user


def test_partial_preview_maps_the_story_fields_of_a_continuing_full():
    from analysis.interview import _extract_partial_preview

    raw = '{"resolved_question": "Q", "story": "For ex'
    assert _extract_partial_preview(raw, continuing=True) == {
        "resolved_question": "Q", "answer": "For ex", "details": "",
    }
    assert _extract_partial_preview(raw)["answer"] == ""


def test_continuing_full_may_have_no_story_but_not_nothing():
    from analysis.interview import _normalize_interview_answer

    only_points = _normalize_interview_answer({"story": "", "follow_up": "Ask about X."}, continuing=True)
    assert only_points["answer"] == "" and only_points["details"] == "Ask about X."
    # Plain-JSON providers send the points as an array.
    listed = _normalize_interview_answer(
        {"story": "For example, X.", "follow_up": ["Ask about Y.", " ", "Ask about Z."]}, continuing=True)
    assert listed["details"] == "Ask about Y.\nAsk about Z."
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"story": "x", "follow_up": [{"bad": 1}]}, continuing=True)
    # A full answer under "answer" must never be joined after Quick.
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"answer": "Story."}, continuing=True)
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"story": "", "follow_up": ""}, continuing=True)
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"story": "x"})


def test_reserve_warning_masks_keys_and_urls():
    from analysis.interview import _failure_summary

    summary = _failure_summary(core.AnalysisError(
        "Custom API: HTTP 401 at https://host/v1/chat?key=abc123 Bearer sk-live-SECRET1234 csk-abcdef12345"
    ))
    assert summary.startswith("AnalysisError: Custom API: HTTP 401")
    for secret in ("abc123", "SECRET1234", "csk-abcdef12345"):
        assert secret not in summary
    assert len(_failure_summary(RuntimeError("x" * 1000))) < 200
