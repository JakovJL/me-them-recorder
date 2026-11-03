"""Tests for optional OpenRouter meeting analysis (network is always mocked)."""
from __future__ import annotations

import json
import io
import urllib.error
import urllib.request

import pytest

from analysis import core, openrouter
from analysis.openrouter import AnalysisError, analyze_transcript, answer_question
from transcribe.types import Segment


def _analysis(summary: str = "Кратко", title: str | None = None) -> dict:
    value = {
        "summary": summary,
        "decisions": [{"text": "Решили", "timestamp": "00:00:03"}],
        "tasks": [{
            "text": "Сделать",
            "assignee": "me",
            "deadline": None,
            "timestamp": "00:00:05",
        }],
        "questions": [{"text": "Когда?", "timestamp": "00:00:07"}],
        "chapters": [{
            "title": "Начало",
            "start": "00:00:00",
            "summary": "Вступление",
        }],
    }
    if title is not None:
        value["title"] = title
    return value


def _response(
    summary: str = "Кратко",
    model: str = "provider/model:free",
    title: str | None = None,
) -> dict:
    return {
        "model": model,
        "choices": [{"message": {"content": json.dumps(_analysis(summary, title))}}],
    }


def _question_response(
    answer: str = "В пятницу",
    *,
    not_found: bool = False,
    excerpt: str = "Выпускаем в пятницу",
    timestamp: str = "[00:00:05]",
    speaker: str = "them",
    model: str = "provider/model:free",
) -> dict:
    value = {
        "answer": answer,
        "not_found": not_found,
        "evidence": [{
            "timestamp": timestamp,
            "speaker": speaker,
            "excerpt": excerpt,
        }],
    }
    return {
        "model": model,
        "choices": [{"message": {"content": json.dumps(value)}}],
    }


def test_transcript_chunks_preserve_speakers_and_timestamps():
    segments = [
        Segment(3, 4, "Привет", speaker="me"),
        Segment(65, 67, "Ответ", speaker="them"),
    ]

    chunks = openrouter._chunk_transcript(segments, max_chars=35)

    assert chunks == ["[00:00:03] me: Привет", "[00:01:05] them: Ответ"]


def test_model_list_includes_text_models_without_structured_json(monkeypatch):
    payload = {
        "data": [
            {
                "id": "large/model:free",
                "name": "Large",
                "context_length": 131_072,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["structured_outputs"],
                "architecture": {"output_modalities": ["text"]},
            },
            {
                "id": "future/model:free",
                "name": "Future",
                "context_length": 32_000,
                "expiration_date": "2999-01-01",
                "pricing": {"prompt": 0, "completion": 0},
                "supported_parameters": ["response_format"],
            },
            {
                "id": "paid/model",
                "name": "Paid",
                "context_length": 64_000,
                "pricing": {"prompt": "0.000001", "completion": "0.000003"},
                "supported_parameters": ["structured_outputs"],
            },
            {
                "id": "plain/model:free",
                "name": "Plain JSON",
                "context_length": 8_192,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": [],
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
            {
                "id": "expired/model:free",
                "expiration_date": "2020-01-01",
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["structured_outputs"],
            },
            {
                "id": "image/model:free",
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["structured_outputs"],
                "architecture": {"output_modalities": ["image"]},
            },
        ]
    }

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(payload).encode()

    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Response())

    models = openrouter.list_models()

    assert [model["id"] for model in models] == [
        "future/model:free",
        "large/model:free",
        "plain/model:free",
        "paid/model",
    ]
    assert models[0]["is_free"] is True
    assert models[2]["supports_structured_output"] is False
    assert models[3]["is_free"] is False
    assert models[3]["prompt_price"] == 1.0
    assert models[3]["completion_price"] == 3.0


def test_analysis_schema_pins_icon_enum():
    assert core._ANALYSIS_SCHEMA["properties"]["icon"]["enum"] == list(core.ICON_IDS)
    assert "icon" in core._ANALYSIS_SCHEMA["required"]


def test_analysis_schema_requires_a_bounded_meeting_title():
    title = core._ANALYSIS_SCHEMA["properties"]["title"]
    assert title["type"] == "string"
    assert title["maxLength"] == 120
    assert "title" in core._ANALYSIS_SCHEMA["required"]


def test_analysis_title_limit_matches_the_meeting_title_limit():
    from gui.webapi._common import MAX_MEETING_TITLE_CHARS

    assert core.MAX_ANALYSIS_TITLE_CHARS == MAX_MEETING_TITLE_CHARS


def test_normalize_keeps_a_clean_bounded_meeting_title():
    result = core._normalize_analysis({"summary": "s", "title": "  «Релиз в четверг»  "})
    assert result["title"] == "Релиз в четверг"
    long = core._normalize_analysis({"summary": "s", "title": "Н" * 150})
    assert long["title"] == "Н" * 120
    assert "title" not in core._normalize_analysis({"summary": "s", "title": "   "})
    assert "title" not in core._normalize_analysis({"summary": "s"})


def test_normalize_keeps_only_known_icon_ids():
    good = core._normalize_analysis({"summary": "s", "icon": "mic"})
    assert good["icon"] == "mic"
    for icon in ("rocket", 7, None):
        result = core._normalize_analysis({"summary": "s", "icon": icon})
        assert "icon" not in result
    assert "icon" not in core._normalize_analysis({"summary": "s"})


def test_single_part_analysis_carries_model_icon(monkeypatch):
    def fake_request(payload, key):
        value = _analysis("Кратко")
        value["icon"] = "mic"
        return {"model": "m", "choices": [{"message": {"content": json.dumps(value)}}]}

    monkeypatch.setattr(openrouter, "_request_json", fake_request)

    result = analyze_transcript([Segment(0, 2, "Обсудим релиз", speaker="me")], "key")

    assert result["icon"] == "mic"


def test_single_part_analysis_carries_the_generated_title(monkeypatch):
    def fake_request(payload, key):
        return _response(title="Релиз в четверг")

    monkeypatch.setattr(openrouter, "_request_json", fake_request)

    result = analyze_transcript([Segment(0, 2, "Обсудим релиз", speaker="me")], "key")

    assert result["title"] == "Релиз в четверг"


def test_single_part_analysis_invalid_icon_falls_back_to_no_icon(monkeypatch):
    def fake_request(payload, key):
        value = _analysis("Кратко")
        value["icon"] = "rocket"
        return {"model": "m", "choices": [{"message": {"content": json.dumps(value)}}]}

    monkeypatch.setattr(openrouter, "_request_json", fake_request)

    result = analyze_transcript([Segment(0, 2, "Обсудим релиз", speaker="me")], "key")

    assert "icon" not in result


def test_long_transcript_merge_falls_back_to_first_part_icon(monkeypatch):
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        value = _analysis(summary=f"Ответ {len(calls)}")
        if len(calls) == 1:
            value["icon"] = "coffee"
        # The merge response (call 3) carries no icon at all.
        return {"model": "m", "choices": [{"message": {"content": json.dumps(value)}}]}

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    segments = [
        Segment(0, 1, "а" * 13_000, speaker="me"),
        Segment(60, 61, "б" * 13_000, speaker="them"),
    ]

    result = analyze_transcript(segments, "key")

    assert len(calls) == 3
    assert "Keep the icon" in calls[-1]["messages"][1]["content"]
    assert result["icon"] == "coffee"


def test_single_part_analysis_uses_strict_schema_and_reports_model(monkeypatch):
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload, key=key)
        return _response()

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    progress = []
    result = analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        " secret ",
        progress=lambda done, total: progress.append((done, total)),
    )

    assert result["summary"] == "Кратко"
    assert result["model"] == "provider/model:free"
    assert result["requested_model"] == "openrouter/free"
    assert result["parts"] == 1
    assert progress == [(1, 1)]
    assert seen["key"] == " secret "
    assert seen["payload"]["response_format"]["type"] == "json_schema"
    assert seen["payload"]["provider"] == {
        "require_parameters": True,
        "data_collection": "deny",
    }
    user_prompt = seen["payload"]["messages"][1]["content"]
    assert "[00:00:00] me: Обсудим релиз" in user_prompt

    analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "secret",
        allow_data_collection=True,
    )
    assert seen["payload"]["provider"]["data_collection"] == "allow"

    analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "secret",
        structured_output=False,
    )
    assert "response_format" not in seen["payload"]
    assert seen["payload"]["provider"] == {"data_collection": "deny"}
    assert "matching this schema exactly" in seen["payload"]["messages"][0]["content"]


def test_long_transcript_is_analyzed_in_parts_then_merged(monkeypatch):
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        title = "Итоговое название" if len(calls) == 3 else f"Часть {len(calls)}"
        return _response(summary=f"Ответ {len(calls)}", title=title)

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    progress = []
    segments = [
        Segment(0, 1, "а" * 13_000, speaker="me"),
        Segment(60, 61, "б" * 13_000, speaker="them"),
    ]

    result = analyze_transcript(
        segments,
        "key",
        progress=lambda done, total: progress.append((done, total)),
    )

    assert len(calls) == 3
    assert "<partial_analyses>" in calls[-1]["messages"][1]["content"]
    assert result["summary"] == "Ответ 3"
    assert result["title"] == "Итоговое название"
    assert result["parts"] == 2
    assert progress == [(1, 3), (2, 3), (3, 3)]


def test_paid_model_is_sent_when_explicitly_selected(monkeypatch):
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload, key=key)
        return _response(model="openai/gpt-4.1")

    monkeypatch.setattr(openrouter, "_request_json", fake_request)

    result = analyze_transcript(
        [Segment(0, 1, "text")],
        "key",
        model="openai/gpt-4.1",
    )

    assert seen["payload"]["model"] == "openai/gpt-4.1"
    assert result["requested_model"] == "openai/gpt-4.1"
    for invalid_model in ("/model", "provider/", "provider/nested/model"):
        with pytest.raises(AnalysisError, match="идентификатор"):
            analyze_transcript(
                [Segment(0, 1, "text")],
                "key",
                model=invalid_model,
            )


def test_empty_key_and_transcript_are_rejected():
    with pytest.raises(AnalysisError, match="ключ"):
        analyze_transcript([Segment(0, 1, "text")], "")
    with pytest.raises(AnalysisError, match="транскрипта"):
        analyze_transcript([], "key")


def test_json_code_fence_is_tolerated():
    response = {
        "model": "model:free",
        "choices": [{
            "message": {"content": "```json\n" + json.dumps(_analysis()) + "\n```"}
        }],
    }

    result, model = openrouter._content_from_response(response)

    assert result["summary"] == "Кратко"
    assert model == "model:free"


def test_text_part_content_is_tolerated():
    response = {
        "model": "model:free",
        "choices": [{
            "message": {
                "content": [{"type": "text", "text": json.dumps(_analysis())}]
            }
        }],
    }

    result, model = openrouter._content_from_response(response)

    assert result["summary"] == "Кратко"
    assert model == "model:free"


def test_provider_parsed_object_without_content_is_tolerated():
    response = {
        "model": "model:free",
        "choices": [{"message": {"parsed": _analysis()}}],
    }

    result, model = openrouter._content_from_response(response)

    assert result["summary"] == "Кратко"
    assert model == "model:free"


def test_json_content_part_is_tolerated():
    response = {
        "model": "model:free",
        "choices": [{
            "message": {"content": [{"type": "json", "json": _analysis()}]}
        }],
    }

    result, model = openrouter._content_from_response(response)

    assert result["summary"] == "Кратко"
    assert model == "model:free"


def test_invalid_analysis_result_is_retried_automatically(monkeypatch):
    responses = iter([
        {"model": "bad:free", "choices": [{
            "message": {"content": None}, "finish_reason": "stop",
        }]},
        {"model": "bad:free", "choices": [{
            "message": {"content": "not json"}, "finish_reason": "stop",
        }]},
        _response(summary="После повтора"),
    ])
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        return next(responses)

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    monkeypatch.setattr(openrouter.time, "sleep", lambda _delay: None)

    result = analyze_transcript([Segment(0, 1, "Текст", speaker="me")], "key")

    assert result["summary"] == "После повтора"
    assert len(calls) == 3
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]
    assert calls[1] != calls[2]


def test_truncated_result_retries_with_compact_instruction_when_uncapped(monkeypatch):
    responses = iter([
        {"model": "short:free", "choices": [{
            "message": {"content": '{"summary":"Обрезано'},
            "finish_reason": "length",
        }]},
        _response(summary="Полный ответ", model="short:free"),
    ])
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        return next(responses)

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    monkeypatch.setattr(openrouter.time, "sleep", lambda _delay: None)

    result = analyze_transcript([Segment(0, 1, "Текст", speaker="me")], "key")

    assert result["summary"] == "Полный ответ"
    assert len(calls) == 2
    assert calls[0]["model"] == calls[1]["model"] == "openrouter/free"
    # No explicit output cap anywhere: the provider's own ceiling triggered
    # the truncation, so the retry adapts the prompt instead of raising a
    # limit it never set.
    assert "max_tokens" not in calls[0]
    assert "max_tokens" not in calls[1]
    assert "compact" in calls[1]["messages"][0]["content"].lower()
    # Only the code-block wrapper is forbidden; answer fields keep their
    # bold key phrases and bullets on a retry.
    assert "Markdown code block" in calls[1]["messages"][0]["content"]
    assert "Do not use Markdown" not in calls[1]["messages"][0]["content"]


def test_reasoning_can_be_disabled_per_request(monkeypatch):
    calls = []
    responses = iter([_response(summary="Быстро", model="m")])

    def fake_request(payload, key):
        calls.append(payload)
        return next(responses)

    monkeypatch.setattr(openrouter, "_request_json", fake_request)

    analyze_transcript(
        [Segment(0, 1, "Текст", speaker="me")], "key", disable_reasoning=True
    )

    assert calls[0]["reasoning"] == {"enabled": False}

    calls.clear()
    responses = iter([_response(summary="Обычно", model="m")])
    analyze_transcript([Segment(0, 1, "Текст", speaker="me")], "key")
    assert "reasoning" not in calls[0]
    assert "thinking" not in calls[0]


def test_repeated_truncation_stops_after_adaptive_retry(monkeypatch):
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        return {
            "model": "short:free",
            "choices": [{
                "message": {"content": '{"summary":"Обрезано'},
                "finish_reason": "length",
            }],
        }

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    monkeypatch.setattr(openrouter.time, "sleep", lambda _delay: None)

    with pytest.raises(openrouter.AnalysisTruncatedError):
        analyze_transcript([Segment(0, 1, "Текст", speaker="me")], "key")

    assert len(calls) == 2
    assert calls[0] != calls[1]


def test_empty_question_result_is_retried_automatically(monkeypatch):
    responses = iter([
        _question_response(answer=""),
        _question_response(answer="В пятницу"),
    ])
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        return next(responses)

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    monkeypatch.setattr(openrouter.time, "sleep", lambda _delay: None)

    result = answer_question(
        [Segment(5, 7, "Выпускаем в пятницу", speaker="them")],
        "key",
        "Когда релиз?",
    )

    assert result["answer"] == "В пятницу"
    assert len(calls) == 2


def test_question_is_grounded_and_uses_conversation_context(monkeypatch):
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload, key=key)
        return _question_response()

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    progress = []
    result = answer_question(
        [Segment(5, 7, "Выпускаем в пятницу", speaker="them")],
        "key",
        "Когда релиз?",
        history=[{"question": "Что обсуждали?", "answer": {"answer": "Релиз"}}],
        progress=lambda done, total: progress.append((done, total)),
    )

    assert result["answer"] == "В пятницу"
    assert result["evidence"] == [{
        "timestamp": "00:00:05",
        "speaker": "them",
        "excerpt": "Выпускаем в пятницу",
    }]
    assert result["parts"] == 1
    assert progress == [(1, 1)]
    payload = seen["payload"]
    assert payload["response_format"]["json_schema"]["name"] == "transcript_question_answer"
    prompt = payload["messages"][1]["content"]
    assert "Когда релиз?" in prompt
    assert "Что обсуждали?" in prompt
    assert "[00:00:05] them: Выпускаем в пятницу" in prompt


def test_long_transcript_question_merges_partial_answers(monkeypatch):
    calls = []

    def fake_request(payload, key):
        calls.append(payload)
        return _question_response(
            answer=f"Ответ {len(calls)}",
            excerpt="а" * 10,
            timestamp="[00:00:00]",
            speaker="me",
        )

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    progress = []
    result = answer_question(
        [
            Segment(0, 1, "а" * 13_000, speaker="me"),
            Segment(60, 61, "б" * 13_000, speaker="them"),
        ],
        "key",
        "Что решили?",
        progress=lambda done, total: progress.append((done, total)),
    )

    assert len(calls) == 3
    assert "<partial_answers>" in calls[-1]["messages"][1]["content"]
    assert result["answer"] == "Ответ 3"
    assert result["parts"] == 2
    assert progress == [(1, 3), (2, 3), (3, 3)]


def test_not_found_answer_drops_unsupported_evidence(monkeypatch):
    monkeypatch.setattr(
        openrouter,
        "_request_json",
        lambda payload, key: _question_response(
            answer="В транскрипте этого нет",
            not_found=True,
        ),
    )

    result = answer_question([Segment(0, 1, "Привет")], "key", "Какой бюджет?")

    assert result["not_found"] is True
    assert result["evidence"] == []

    monkeypatch.setattr(
        openrouter,
        "_request_json",
        lambda payload, key: _question_response(
            answer="Выдуманный бюджет",
            excerpt="Этой цитаты нет",
            timestamp="[00:00:00]",
            speaker="unknown",
        ),
    )
    unsupported = answer_question(
        [Segment(0, 1, "Привет")], "key", "Какой бюджет?"
    )
    assert unsupported["not_found"] is True
    assert "подтвердить" in unsupported["answer"]


def test_question_validation_happens_before_network(monkeypatch):
    monkeypatch.setattr(
        openrouter,
        "_request_json",
        lambda *_: pytest.fail("request must not be sent"),
    )
    segments = [Segment(0, 1, "Текст")]

    with pytest.raises(AnalysisError, match="Введите вопрос"):
        answer_question(segments, "key", "  ")
    with pytest.raises(AnalysisError, match="слишком длинный"):
        answer_question(segments, "key", "x" * 2_001)


def test_data_policy_404_has_actionable_privacy_message(monkeypatch):
    body = json.dumps({
        "error": {
            "message": "No endpoints found matching your data policy (Free model training)."
        }
    }).encode()
    error = urllib.error.HTTPError(
        "https://openrouter.ai/api/v1/chat/completions",
        404,
        "Not Found",
        {},
        io.BytesIO(body),
    )

    calls = []

    def fail(request, timeout=120):
        calls.append(json.loads(request.data))
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", fail)

    with pytest.raises(openrouter.AnalysisPrivacyError, match="Free model training"):
        openrouter._request_json({"model": "chosen/model:free"}, "key")

    assert len(calls) == 1
    assert calls[0]["model"] == "chosen/model:free"


def test_ui_language_names_cover_every_ui_locale():
    from analysis.core import UI_LANGUAGE_NAMES

    for code in (
        "en", "ru", "de", "es", "fr", "pt", "zh", "ja", "ko",
        "tr", "it", "pl", "uk", "id", "vi",
    ):
        assert UI_LANGUAGE_NAMES[code], f"missing language name for {code}"


def test_analysis_system_prompt_pins_the_transcript_language():
    from analysis.core import _SYSTEM_PROMPT, _analysis_system_prompt

    prompt = _analysis_system_prompt("ru")
    assert prompt.startswith(_SYSTEM_PROMPT)
    assert "Russian (ru)" in prompt
    assert "the language of the transcript" in prompt
    assert "interface language" not in prompt


def test_analysis_system_prompt_without_language_keeps_base_prompt():
    from analysis.core import _SYSTEM_PROMPT, _analysis_system_prompt

    assert _analysis_system_prompt(None) == _SYSTEM_PROMPT
    assert _analysis_system_prompt("xx") == _SYSTEM_PROMPT


def test_output_language_reaches_the_system_message(monkeypatch):
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload)
        return _response()

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "secret",
        output_language="ru",
    )

    system = seen["payload"]["messages"][0]["content"]
    assert "Russian (ru)" in system

    analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "secret",
        output_language=None,
    )
    system = seen["payload"]["messages"][0]["content"]
    assert "Russian (ru)" not in system


def test_focus_deselected_sections_are_zeroed_and_recorded(monkeypatch):
    """Unselected sections must vanish from the result, and the applied focus
    must be recorded so the UI renders exactly what was generated."""
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload)
        return _response()  # model returns every section filled

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    result = analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "key",
        focus={
            "sections": ["decisions"],
            "emphasis": "concise",
            "instructions": "focus on budget",
        },
    )

    assert result["decisions"] == [{"text": "Решили", "timestamp": "00:00:03"}]
    assert result["tasks"] == []
    assert result["questions"] == []
    assert result["chapters"] == []
    assert result["focus"] == {"sections": ["decisions"], "emphasis": "concise"}

    system = seen["payload"]["messages"][0]["content"]
    assert "Include only these sections: decisions." in system
    assert "Keep every section brief and compact" in system
    assert "Additional focus requested by the user: focus on budget" in system


def test_focus_empty_sections_asks_for_summary_only(monkeypatch):
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload)
        return _response()

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    result = analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "key",
        focus={"sections": [], "emphasis": "detailed", "instructions": ""},
    )

    assert result["decisions"] == []
    assert result["tasks"] == []
    assert result["questions"] == []
    assert result["chapters"] == []
    assert result["summary"] == "Кратко"
    system = seen["payload"]["messages"][0]["content"]
    assert "Only the summary section is needed" in system
    assert "Be thorough" in system


def test_no_focus_keeps_the_legacy_prompt_and_all_sections(monkeypatch):
    """focus=None must behave byte-for-byte like before: no focus block in
    the system prompt, no focus record, no section zeroing."""
    seen = {}

    def fake_request(payload, key):
        seen.update(payload=payload)
        return _response()

    monkeypatch.setattr(openrouter, "_request_json", fake_request)
    result = analyze_transcript(
        [Segment(0, 2, "Обсудим релиз", speaker="me")],
        "key",
    )

    system = seen["payload"]["messages"][0]["content"]
    assert "Include only these sections" not in system
    assert "focus" not in result
    assert result["decisions"] == [{"text": "Решили", "timestamp": "00:00:03"}]
    assert len(result["tasks"]) == 1


def test_normalize_focus_clamps_bad_input():
    from analysis.core import normalize_focus

    assert normalize_focus(None) is None
    assert normalize_focus("garbage") is None
    assert normalize_focus({}) is None
    assert normalize_focus({
        "sections": ["decisions", "bogus", "decisions"],
        "emphasis": "loud",
        "instructions": "a" * 600,
    }) == {
        "sections": ["decisions"],
        "emphasis": "standard",
        "instructions": "a" * 500,
    }
