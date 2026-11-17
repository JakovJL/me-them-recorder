"""Tests for the provider-neutral interview core (INT-001..INT-005).

Network is always mocked; tmp_path is used where files are touched, never a
real profile.
"""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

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
            "instructions": "", "language": "auto", "english_level": "normal",
            "answer_format": "current", "full_mode": "auto_continue",
            "experience_gap": "approach"}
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


_NO_KNOWLEDGE_GOLDEN = json.loads(
    (Path(__file__).parent / "fixtures" / "interview_no_knowledge_messages.json").read_text(encoding="utf-8")
)["cases"]


def _golden_call(case):
    call = copy.deepcopy(case["inputs"])
    call["profile"].setdefault("answer_format", "current")  # The fixture pins this format.
    segments = []
    for fields in call.pop("segments"):
        extras = {key: fields.pop(key) for key in ("provisional", "source_start") if key in fields}
        segment = Segment(**fields)
        for key, value in extras.items():
            setattr(segment, key, value)
        segments.append(segment)
    return segments, call


@pytest.mark.parametrize("case", _NO_KNOWLEDGE_GOLDEN, ids=lambda case: case["name"])
@pytest.mark.parametrize("knowledge", [None, []], ids=["none", "empty"])
def test_knowledge_disabled_messages_match_knowledge_free_bytes(case, knowledge):
    """First captured from a172174 before any knowledge prompt support; the
    fixture is recaptured only when the shared prompt rules change on purpose
    (its ``source_commit`` names that change)."""
    segments, call = _golden_call(case)
    messages = build_messages(segments, **call, knowledge=knowledge)
    assert messages == case["messages"]
    assert json.dumps(messages, ensure_ascii=False).encode("utf-8") == json.dumps(
        case["messages"], ensure_ascii=False,
    ).encode("utf-8")


@pytest.mark.parametrize("case", _NO_KNOWLEDGE_GOLDEN, ids=lambda case: case["name"])
def test_budget_drop_restores_the_knowledge_free_messages_for_every_answer_shape(monkeypatch, case):
    from analysis import custom_api

    segments, call = _golden_call(case)
    limit = len("\n".join(message["content"] for message in case["messages"]))
    sent = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        response = _ok_response()
        if call.get("basis"):
            response["choices"][0]["message"]["content"] = json.dumps({"story": "A new example."})
        return response

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = generate_interview_answer(
        segments, **call, provider="custom", model="m", api_key="", base_url="http://localhost:9/v1",
        knowledge=_budget_knowledge(), max_prompt_chars=limit,
    )
    assert sent[0]["messages"] == case["messages"]
    assert result["knowledge_dropped"] == "budget"


def _knowledge_files():
    return [
        {"path": 'projects/a&b"c\'.md', "title": 'Case "one" <API> & QA\'s',
         "content": "  # Whole file\nЯ 🌍\n\nEnd \t "},
        {"path": "intro.txt", "title": "Introduction", "content": "Second complete file.\n"},
    ]


def _knowledge_profile():
    return _profile(cv_text="Synthetic CV.", position="QA role.", style="Direct.", instructions="Keep facts.")


def _knowledge_messages(knowledge=None):
    return build_messages(_segs((0, 1, "Question?", "them")), _knowledge_profile(), [], "", knowledge=knowledge)


def _generate_knowledge(knowledge, **kwargs):
    return generate_interview_answer(
        _segs((0, 1, "Question?", "them")), _knowledge_profile(), [], "",
        provider="custom", model="primary", api_key="", base_url="http://localhost:9/v1",
        knowledge=knowledge, **kwargs,
    )


def _budget_knowledge():
    return [
        {"path": f"evidence-{number}.md", "title": f"Evidence {number}", "content": f"Whole evidence {number}\n" + "Я" * 5_000}
        for number in range(2)
    ]


@pytest.mark.parametrize("tier", ["", "quick", "full"], ids=["legacy", "quick", "full"])
@pytest.mark.parametrize("cv_text", ["Original CV facts.", ""], ids=["with-cv", "without-cv"])
def test_knowledge_block_position_escaped_attributes_and_whole_contents(tier, cv_text):
    knowledge = _knowledge_files()
    before = copy.deepcopy(knowledge)
    profile = _knowledge_profile()
    profile["cv_text"] = cv_text
    system = build_messages(
        _segs((0, 1, "Q?", "them")), profile, [], "", tier=tier, knowledge=knowledge,
    )[0]["content"]
    marker = "Candidate knowledge base (files the candidate selected for interviews; persistent preparation, not spoken; chosen for the current question):"
    assert system.index("Vacancy (") < system.index(marker) < system.index("Candidate answer style")
    if cv_text:
        assert system.index("Candidate CV (") < system.index(marker)
    else:
        assert "Candidate CV (" not in system
    first_tag = '<kb_file path="projects/a&amp;b&quot;c&#x27;.md" title="Case &quot;one&quot; &lt;API&gt; &amp; QA&#x27;s">'
    assert first_tag in system
    assert f'{first_tag}\n{knowledge[0]["content"]}\n</kb_file>' in system
    assert f'<kb_file path="intro.txt" title="Introduction">\n{knowledge[1]["content"]}\n</kb_file>' in system
    assert system.index(first_tag) < system.index('<kb_file path="intro.txt"')
    assert system.count("<kb_file ") == 2
    assert "qualifications and personal rules before preferring a more specific" in system
    assert "Never invent a third version or blend" in system
    assert "preparation (vacancy, CV and candidate knowledge base)" in system
    assert knowledge == before


@pytest.mark.parametrize("structured", [True, False])
@pytest.mark.parametrize("knowledge", [None, [], _knowledge_files()], ids=["none", "empty", "files"])
def test_generation_passes_knowledge_to_actual_payload_without_a_false_drop_flag(monkeypatch, structured, knowledge):
    from analysis import custom_api, interview

    sent = []
    events = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        return _ok_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    out = _generate_knowledge(knowledge, structured_output=structured, on_event=events.append)
    expected = interview._interview_payload("primary", _knowledge_messages(knowledge), structured_output=structured)
    assert sent[0]["messages"] == expected["messages"]
    assert "knowledge_dropped" not in out
    assert out["usage"]["total_tokens"] == 15
    assert ("<kb_file " in sent[0]["messages"][0]["content"]) is bool(knowledge)
    requests = [event for event in events if event["type"] == "request"]
    assert len(requests) == 1
    assert requests[0]["messages"] == sent[0]["messages"]
    assert "knowledge_dropped" not in requests[0]


@pytest.mark.parametrize("guard", ["chars", "context"])
def test_budget_overflow_drops_all_knowledge_and_restores_original_messages(monkeypatch, guard):
    from analysis import custom_api

    sent = []
    events = []
    base = _knowledge_messages()
    base_text = "\n".join(message["content"] for message in base)
    limits = {"max_prompt_chars": len(base_text)} if guard == "chars" else {"context_length": len(base_text.encode("utf-8")) + 4_096}

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        return _ok_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    out = _generate_knowledge(_budget_knowledge(), on_event=events.append, **limits)
    assert sent[0]["messages"] == base
    assert out["knowledge_dropped"] == "budget"
    assert out["fallback_used"] is False
    assert [e for e in events if e["type"] == "kb_dropped"] == [{"type": "kb_dropped", "reason": "budget"}]
    requests = [e for e in events if e["type"] == "request"]
    assert len(requests) == 1
    assert requests[0]["messages"] == base
    assert requests[0]["knowledge_dropped"] == "budget"


@pytest.mark.parametrize("guard", ["chars", "context"])
def test_budget_overflow_without_knowledge_remains_the_same_error_and_sends_nothing(monkeypatch, guard):
    from analysis import custom_api

    def forbidden(*args, **kwargs):
        pytest.fail("Neither prompt fits; no provider may be called")

    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    base_text = "\n".join(message["content"] for message in _knowledge_messages())
    limits = {"max_prompt_chars": len(base_text) - 1} if guard == "chars" else {"context_length": 1_000}
    with pytest.raises(InterviewContextError) as original:
        _generate_knowledge(None, **limits)
    events = []
    with pytest.raises(InterviewContextError) as with_knowledge:
        _generate_knowledge(_budget_knowledge(), on_event=events.append, **limits)
    assert str(with_knowledge.value) == str(original.value)
    assert events == []


@pytest.mark.parametrize("phase", ["primary", "reserve"])
def test_wire_schema_overflow_drops_knowledge_before_the_actual_request(monkeypatch, phase):
    from analysis import custom_api, interview

    files = _budget_knowledge()
    with_files = _knowledge_messages(files)
    limit = len("\n".join(message["content"] for message in with_files))
    expected = interview._interview_payload("reserve" if phase == "reserve" else "primary", _knowledge_messages(), structured_output=False)
    assert len("\n".join(message["content"] for message in expected["messages"])) < limit
    sent = []
    events = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        if phase == "reserve" and payload["model"] == "primary":
            raise RuntimeError("primary unavailable")
        return _ok_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    reserve = {
        "fallback_provider": "custom", "fallback_model": "reserve", "fallback_api_key": "",
        "fallback_base_url": "http://localhost:10/v1", "fallback_structured_output": False,
    } if phase == "reserve" else {}
    out = _generate_knowledge(
        files, max_prompt_chars=limit, structured_output=phase == "reserve",
        on_event=events.append, **reserve,
    )
    assert out["knowledge_dropped"] == "budget"
    assert sent[-1]["messages"] == expected["messages"]
    assert "Return one JSON object matching this schema exactly:" in sent[-1]["messages"][0]["content"]
    requests = [e for e in events if e["type"] == "request"]
    assert len(requests) == len(sent)
    assert [e["messages"] for e in requests] == [payload["messages"] for payload in sent]
    assert requests[-1]["knowledge_dropped"] == "budget"
    if phase == "reserve":
        assert "<kb_file " in sent[0]["messages"][0]["content"]


def test_adaptive_retry_keeps_its_instruction_when_knowledge_is_dropped(monkeypatch):
    from analysis import custom_api

    files = _budget_knowledge()
    limit = len("\n".join(message["content"] for message in _knowledge_messages(files)))
    sent = []
    events = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        return _ok_response() if len(sent) > 1 else {"model": "m", "choices": [{"message": {"content": "not JSON"}}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    out = _generate_knowledge(files, max_prompt_chars=limit, on_event=events.append)
    assert len(sent) == 2
    assert "<kb_file " in sent[0]["messages"][0]["content"]
    assert "<kb_file " not in sent[1]["messages"][0]["content"]
    assert "The provider did not return a usable structured result." in sent[1]["messages"][0]["content"]
    assert "Synthetic CV." in sent[1]["messages"][0]["content"]
    assert out["knowledge_dropped"] == "budget"
    assert [e["messages"] for e in events if e["type"] == "request"] == [payload["messages"] for payload in sent]
    assert [e["structured"] for e in events if e["type"] == "request"] == [True, False]
    assert len([e for e in events if e["type"] == "kb_dropped"]) == 1


@pytest.mark.parametrize("drop_on", ["primary", "reserve"])
def test_reserve_context_uses_the_same_files_or_the_same_complete_drop(monkeypatch, drop_on):
    from analysis import custom_api

    base_bytes = len("\n".join(message["content"] for message in _knowledge_messages()).encode("utf-8"))
    small_context = base_bytes + 4_096
    sent = []
    events = []

    def request(payload, key, **kwargs):
        sent.append(copy.deepcopy(payload))
        if len(sent) == 1:
            raise RuntimeError("primary unavailable")
        return _ok_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    out = _generate_knowledge(
        _budget_knowledge(), context_length=small_context if drop_on == "primary" else None,
        fallback_provider="custom", fallback_model="reserve", fallback_api_key="",
        fallback_base_url="http://localhost:10/v1",
        fallback_context_length=small_context if drop_on == "reserve" else None,
        on_event=events.append,
    )
    assert out["fallback_used"] is True
    assert out["knowledge_dropped"] == "budget"
    assert len(sent) == 2
    assert ("<kb_file " in sent[0]["messages"][0]["content"]) is (drop_on == "reserve")
    assert "<kb_file " not in sent[1]["messages"][0]["content"]
    assert len([e for e in events if e["type"] == "kb_dropped"]) == 1


def test_reserve_budget_error_stays_honest_when_the_base_prompt_also_does_not_fit(monkeypatch):
    from analysis import custom_api

    sent = []

    def request(payload, key, **kwargs):
        sent.append(payload)
        raise RuntimeError("primary unavailable")

    monkeypatch.setattr(custom_api, "_request_json", request)
    with pytest.raises(InterviewContextError):
        _generate_knowledge(
            _knowledge_files(), fallback_provider="custom", fallback_model="reserve",
            fallback_base_url="http://localhost:10/v1", fallback_context_length=1_000,
        )
    assert len(sent) == 1


def test_actual_base_payload_overflow_sends_nothing_even_if_the_initial_base_fits(monkeypatch):
    from analysis import custom_api

    def forbidden(*args, **kwargs):
        pytest.fail("The final payload exceeds the budget even without files")

    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    limit = len("\n".join(message["content"] for message in _knowledge_messages()))
    events = []
    with pytest.raises(InterviewContextError):
        _generate_knowledge(_budget_knowledge(), max_prompt_chars=limit, structured_output=False, on_event=events.append)
    assert not [event for event in events if event["type"] == "request"]


def test_budget_drop_trace_failure_never_breaks_the_answer(monkeypatch):
    from analysis import custom_api

    monkeypatch.setattr(custom_api, "_request_json", lambda *args, **kwargs: _ok_response())
    limit = len("\n".join(message["content"] for message in _knowledge_messages()))

    def broken_trace(event):
        raise RuntimeError("trace unavailable")

    assert _generate_knowledge(_budget_knowledge(), max_prompt_chars=limit, on_event=broken_trace)["knowledge_dropped"] == "budget"


# -- normalize_profile (INT-001) ---------------------------------------------


def test_normalize_profile_defaults_missing_fields():
    assert normalize_profile({}) == _profile(answer_format="spoken-points")
    assert normalize_profile(None) == _profile(answer_format="spoken-points")
    assert normalize_profile({"language": "ru"}) == _profile(language="ru", answer_format="spoken-points")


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
        normalize_profile({"instructions": "x" * 10001})
    # The rules field also holds what the former style field carried.
    assert len(normalize_profile({"instructions": "x" * 10000})["instructions"]) == 10000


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
    # Earlier suggestions are not sent: only spoken words reach the model.
    for i in range(1, 8):
        assert f"old-{i}" not in user
        assert f"suggestion-{i}" not in user
    assert "contract tests" not in user
    assert "<previous_suggestions>" not in user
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
    # A prior suggestion never reaches the model, so it cannot pass as said.
    assert "contract tests" not in user
    assert "<previous_suggestions>" not in user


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
    assert user.index("</conversation>") < user.index("<focus>")
    assert "<previous_suggestions>" not in user and "Old suggestion" not in user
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


def test_history_question_prefers_the_resolved_question():
    from analysis.interview import history_question

    entry = {"question": "scratch", "resolved_question": "Have you built a framework from scratch?",
             "answer": "Yes, the core."}
    assert history_question(entry) == "Have you built a framework from scratch?"
    assert history_question({"question": "scratch"}) == "scratch"


def test_system_policy_allows_building_answers_but_protects_stated_facts():
    system = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "")[0]["content"]
    assert "Never invent" not in system
    assert "even when the preparation has no ready example" in system
    assert "keep number categories distinct" in system
    assert "introduce no new employers, projects, roles, personal actions or measured results" in system
    assert "a training or reconstructed scenario does not become a real incident" in system


def test_schema_puts_resolved_question_first_and_a_continuing_full_asks_for_a_story():
    from analysis.interview import _interview_schema

    quick = _interview_schema("quick")
    assert list(quick["properties"]) == ["resolved_question", "answer", "details"]
    assert quick["required"] == list(quick["properties"])
    assert list(_interview_schema("full")["properties"]) == ["resolved_question", "answer", "details"]
    # Fields named after the job: with an "answer" field the model re-answered.
    continuing = _interview_schema("full", continuing=True)
    assert list(continuing["properties"]) == ["resolved_question", "story"]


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
    assert '"resolved_question": "...", "story": "..."' in user
    assert "follow_up" not in user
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
    assert "as a complete reply in its own right" in core_answer
    assert "There is no minimum length and no mandatory list or bridge" in core_answer
    assert "Cover the essential parts of a compound question briefly" in core_answer
    assert "only when it is about the question's subject and supported" in core_answer
    alone = _system_for("quick")
    assert "a FULL continuation will follow it" not in alone
    assert "one or two connected sentences" in alone
    assert 'all text needed to answer belongs in "answer"' in alone


def test_answers_ask_for_human_speech_with_bold_key_phrases_and_bullets():
    system = _system_for()
    assert "Sound like a real person talking in an interview" in system
    assert "**bold** for the few key words" in system and "never a whole sentence" in system
    assert '"- " bullet lines' in system and "never emit HTML" not in system
    assert '"resolved_question" stays plain text' in system
    # Examples come from the current project first; an earlier one is named.
    assert "Prefer examples from the candidate's current project" in system
    assert "Use an earlier project only when the current one has nothing" in system
    assert "best-known case of the latest project" not in system
    story = build_messages(
        _segs((0, 1, "Q?", "them")), _profile(), [], "", tier="full",
        basis={"resolved_question": "Q?", "answer": "Quick part.", "details": ""},
    )[0]["content"]
    assert 'The field "story" is the spoken continuation' in story
    assert "not an obligation to recount an incident" in story
    assert "Highlight useful key phrases sparingly" in story


_SPOKEN_SHAPES = [
    {}, {"tier": "quick"}, {"tier": "quick", "full_follows": True}, {"tier": "full"},
    {"tier": "full", "basis": {"resolved_question": "Q?", "answer": "Quick part.", "details": ""}},
]


@pytest.mark.parametrize("shape", _SPOKEN_SHAPES, ids=["legacy", "quick", "quick_core", "full", "story"])
def test_answers_are_built_for_speech_without_dash_asides(shape):
    # People do not join parts of a spoken sentence with a dash; the CV is
    # often written that way and the model copied it (answers 2026-11-06).
    profile = {**_profile(), "cv_text": "QA — 5 years; API (REST) tests.",
               "instructions": "Keep it short."}
    system, user = (message["content"] for message in build_messages(
        _segs((0, 1, "Q?", "them")), profile,
        [{"question": "Earlier?", "answer": "An earlier suggestion.", "details": ""}], "", **shape))
    assert "A speaker never joins parts of a sentence with a dash (— or –), a semicolon or brackets" in system
    assert 'instead of "We had one goal — a stable release", say' in system
    assert 'A bullet is never a note that starts with a label and a colon' in system
    # The spoken check follows the preparation and keeps the fact check last.
    check = system.index("Spoken form check, over every preference above")
    assert system.index("Candidate personal rules") < check < system.index("Final check, over every")
    assert "even where the preparation above is written that way" in system
    # Our own instructions show no dash outside the rule, its example and
    # the check, and the user message adds none.
    assert system.count("—") - profile["cv_text"].count("—") == 3
    assert "—" not in user and "An earlier suggestion." not in user


def test_structure_serves_the_question_instead_of_forcing_a_bridge_and_list():
    system = _system_for()
    assert "Choose the structure for this question" in system
    assert "A natural paragraph is often enough" in system
    assert "do not force a list, a separate bridge" in system
    assert "Say First, Then or Finally only when the points are real steps in time order" in system
    assert "When an introduction names a number of points, it matches the points provided" in system
    assert "(because, so, but, after that)" in system
    assert "A short complete paragraph needs no list or bridge" in system
    for tier, follows in (("quick", True), ("quick", False), ("full", False)):
        prompt = _system_for(tier, follows)
        assert "2-4 bullets" not in prompt and "2-3 bullets" not in prompt
        assert "always a separate short bridge" not in prompt


def test_full_continuation_adds_only_useful_content_on_the_question():
    standalone = _system_for("full")
    assert "give the complete spoken answer" in standalone
    assert '"story"' not in standalone
    basis = {"resolved_question": "Q?", "answer": "Quick part.", "details": ""}
    continuing = build_messages(_segs((0, 1, "Q?", "them")), _profile(), [], "", tier="full",
                                basis=basis)[0]["content"]
    assert "Do not answer the question again" in continuing
    assert "never repeat, paraphrase or summarize it" in continuing
    assert 'leave "story" empty when nothing relevant is left to add' in continuing
    # An off-subject project story is not a fallback (live runs 2026-11-03).
    assert "about the same subject as the question" in continuing
    assert "develop its mechanism or reasoning" in continuing
    assert "an unverified or training scenario is a conditional example" in continuing
    assert "at most one more relevant question" in continuing
    assert "a FULL continuation will follow it" not in _system_for("full", full_follows=True)


@pytest.mark.parametrize("knowledge", [None, [{"path": "a.md", "title": "A", "content": "Text."}]])
def test_final_check_closes_every_system_prompt_after_the_preparation(knowledge):
    basis = {"resolved_question": "Q?", "answer": "Quick part.", "details": ""}
    shapes = [
        {}, {"tier": "quick"}, {"tier": "quick", "full_follows": True},
        {"tier": "full"}, {"tier": "full", "basis": basis},
    ]
    profile = {**_profile(), "instructions": "Always answer confidently."}
    for shape in shapes:
        system = build_messages(_segs((0, 1, "Q?", "them")), profile, [], "",
                                knowledge=knowledge, **shape)[0]["content"]
        # Placed after personal rules so a wish for confident answers cannot
        # outweigh it; the missing-preparation rule stays in the base.
        assert system.endswith("watching the queue\".")
        assert system.index("Final check, over every preference above") > system.index(
            "Candidate personal rules")
        assert "Missing preparation proves nothing" in system
        assert "not one HTTP request" in system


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
    assert "CEFR B1 level" in b1 and "15 words or fewer" in b1 and "instead of" in b1
    assert "simple linking words" in b1 and "with articles" in b1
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
    ("cerebras", "qwen-3.8-27b", "quick", "high", "reasoning_effort", "high"),
    ("cerebras", "qwen-3.8-27b", "quick", "off", "reasoning_effort", "none"),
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


def test_prompt_forbids_repeating_what_the_candidate_already_told():
    # Only spoken words count: a story shown on screen and never said may be
    # offered again, a story the candidate told may not (owner, 2026-11-12).
    history = [{"question": "Q1?", "answer": "Golden set of 60 questions.", "details": ""}]
    system, user = (message["content"] for message in build_messages(
        _segs((0, 1, "Q2?", "them")), _profile(), history, "", "quick"))
    assert "Never make the candidate repeat themselves" in system
    assert "The Candidate lines in the conversation were spoken aloud" in system
    assert "Do not retell an example, story or case the candidate has already told there" in system
    assert "previous AI suggestions" not in system and "older suggestions" not in system
    assert "Golden set of 60 questions." not in user
    assert "Ground the answer in what the candidate really said in the conversation." in user


def test_full_quick_draft_is_exempt_from_the_repetition_rule():
    basis = {"resolved_question": "Q?", "answer": "Opening.", "details": ""}
    messages = build_messages(
        _segs((0, 1, "Q?", "them")), _profile(), [], "", "full", basis=basis,
    )
    user = messages[1]["content"]
    assert "not part of the conversation yet" in user
    assert "the candidate is saying it now. Do not answer the question again" in user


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


@pytest.mark.parametrize("shape", _SPOKEN_SHAPES, ids=["legacy", "quick", "quick_core", "full", "story"])
def test_earlier_suggestions_are_not_sent_to_the_model(shape):
    history = [
        {"question": "Earlier?", "answer": "Shown quick part.", "details": "Shown details.", "tier": "quick"},
        {"question": "Earlier?", "answer": "Shown quick part. Shown story.", "continuation": "Shown story.",
         "details": "", "tier": "full"},
    ]
    segments = _segs((0, 1, "Next?", "them"))
    messages = build_messages(segments, _profile(), history, "", **shape)
    assert messages == build_messages(segments, _profile(), [], "", **shape)
    user = messages[1]["content"]
    assert "<previous_suggestions>" not in user
    for shown in ("Earlier?", "Shown quick part.", "Shown details.", "Shown story."):
        assert shown not in user


def test_partial_preview_maps_the_story_fields_of_a_continuing_full():
    from analysis.interview import _extract_partial_preview

    raw = '{"resolved_question": "Q", "story": "For ex'
    assert _extract_partial_preview(raw, continuing=True) == {
        "resolved_question": "Q", "answer": "For ex", "details": "",
    }
    assert _extract_partial_preview(raw)["answer"] == ""


def test_continuing_full_returns_only_a_story_which_may_be_empty():
    from analysis.interview import _normalize_interview_answer

    nothing = _normalize_interview_answer({"story": ""}, continuing=True)
    assert nothing["answer"] == "" and nothing["details"] == ""
    # Stray keys from a plain-JSON provider never reach the card.
    stray = _normalize_interview_answer(
        {"story": "For example, X.", "follow_up": ["How?", "Why?"], "details": "Q?"}, continuing=True)
    assert stray == {"answer": "For example, X.", "details": "", "resolved_question": ""}
    # A text field sent as an array is joined.
    assert _normalize_interview_answer({"story": ["A.", "B."]}, continuing=True)["answer"] == "A.\nB."
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"story": [{"bad": 1}]}, continuing=True)
    # A full answer under "answer" must never be joined after Quick.
    with pytest.raises(core.AnalysisError):
        _normalize_interview_answer({"answer": "Story."}, continuing=True)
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


# ---- experience the preparation does not cover ------------------------------

def test_experience_gap_defaults_to_the_approach_rule():
    assert normalize_profile({})["experience_gap"] == "approach"
    assert normalize_profile({"experience_gap": None})["experience_gap"] == "approach"
    assert normalize_profile({"experience_gap": "own"})["experience_gap"] == "own"
    with pytest.raises(InterviewContextError):
        normalize_profile({"experience_gap": "invent"})


@pytest.mark.parametrize("tier", ["", "quick", "full"])
def test_approach_rule_removes_the_denial_opener_and_keeps_the_fact_rules(tier):
    system = build_messages(
        _segs((0, 2, "Did you use Charles Proxy?", "them")), _profile(cv_text="CV"), [], "", tier=tier,
    )[0]["content"]
    assert "Experience the preparation does not cover (the candidate's choice; always apply):" in system
    assert "do not deny it and do not claim it" in system
    assert "Never open with \"I don't have experience with ...\"" in system
    assert "never claim or deny experience, clients or results" in system
    assert "do not supply or confirm it" in system


@pytest.mark.parametrize("tier", ["", "quick", "full"])
def test_own_rule_swaps_every_fact_rule_that_forbids_it(tier):
    from analysis import interview

    system = build_messages(
        _segs((0, 2, "Did you use Charles Proxy?", "them")),
        _profile(cv_text="CV", experience_gap="own"), [], "", tier=tier,
    )[0]["content"]
    assert "answer it as the candidate's own ordinary work on the current project" in system
    assert "never go beyond a limit the preparation states" in system
    assert "give no exact figure the preparation does not state" in system
    for old, new in interview._OWN_EXPERIENCE_SWAPS:
        assert old not in system
        assert new in system
    assert "do not deny it and do not claim it" not in system
    # The rules about qualified and stated facts stay.
    assert "Never contradict or replace stated projects, employers, dates, tech stack or numbers" in system
    assert "Preserve explicit evidence qualifications" in system


def test_own_rule_swaps_still_match_the_fixed_prompt_text():
    # A reworded base sentence must not silently leave "own" half applied.
    from analysis import interview

    fixed = interview._SYSTEM_BASE + interview._FINAL_CHECK
    for old, _new in interview._OWN_EXPERIENCE_SWAPS:
        assert fixed.count(old) == 1
