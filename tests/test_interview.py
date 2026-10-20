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
    base = {"cv_text": "", "position": "", "instructions": "", "language": "auto"}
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
        normalize_profile({"position": "x" * 2001})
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


def test_select_question_splits_on_me_and_long_pause():
    after_me = _segs(
        (0, 1, "First?", "them"),
        (2, 3, "Answer.", "me"),
        (4, 5, "Second?", "them"),
    )
    assert select_question(after_me) == "Second?"
    paused = _segs(
        (0, 1, "Part one", "them"),
        (20, 21, "Part two after pause", "them"),
    )
    assert select_question(paused) == "Part two after pause"


def test_select_question_skips_empty_and_unknown_breaks():
    segments = _segs(
        (0, 1, "Earlier?", "them"),
        (2, 3, "   ", "them"),
        (4, 5, "noise", "unknown"),
        (6, 7, "Final ask", "them"),
    )
    assert select_question(segments) == "Final ask"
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
    assert previews and previews[0] == {"answer": "", "details": ""}
    assert all(set(p) == {"answer", "details"} for p in previews)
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
    resets = [p for p in previews if p == {"answer": "", "details": ""}]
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
    assert "<current_question>\nWhy did you move to C#?\n</current_question>" in user
    assert "Answer only" in user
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
    assert f"<current_question>\n{draft.text}\n</current_question>" in prompt


def test_gray_question_is_focused_without_prepending_an_old_them_block():
    from types import SimpleNamespace

    gray = SimpleNamespace(start=2, end=2, text="New gray question?", speaker="them", provisional=True)
    segments = _segs((0, 1, "Old question?", "them")) + [gray]
    assert select_question(segments) == gray.text
    history = [{"question": "Old question?", "answer": "Old suggestion"}]
    user = build_messages(segments, _profile(), history, "")[1]["content"]
    assert f"<current_question>\n{gray.text}\n</current_question>" in user
    assert user.index("<previous_suggestions>") < user.index("<current_question>")
    manual = build_messages(segments, _profile(), history, "Manual clarification")[1]["content"]
    assert "<current_question>\nManual clarification\n</current_question>" in manual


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
    assert f"<current_question>\n{long_block.strip()}\n</current_question>" in user
    assert "Answer only" in user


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
