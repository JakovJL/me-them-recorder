import json

import pytest

from analysis.core import (
    AnalysisError,
    AnalysisResultError,
    AnalysisTruncatedError,
    StructuredOutputUnsupported,
)
from analysis.glossary_draft import (
    DraftDescriptionError,
    DraftProviderError,
    build_glossary_draft_prompt,
    clean_description,
    generate_glossary_draft,
    parse_glossary_draft_text,
)
from transcribe.glossary import MAX_TERMS


def _response(entries):
    content = json.dumps({"entries": entries}, ensure_ascii=False)
    return {
        "model": "test-model",
        "choices": [
            {
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }


def _transport(response, calls=None):
    def request_json(payload, api_key):
        if calls is not None:
            calls.append(payload)
        return response

    return request_json


def test_clean_description_collapses_whitespace_and_caps():
    assert clean_description("  любые\n\tзаписи  про   Java  ") == (
        "любые записи про Java"
    )
    assert len(clean_description("x" * 900)) == 500


def test_empty_description_raises():
    with pytest.raises(DraftDescriptionError):
        generate_glossary_draft(
            "   ",
            provider="openrouter",
            transport=_transport(_response([])),
            model="m",
            api_key="key",
            base_url="",
            output_language="ru",
        )


def test_blank_provider_or_model_raises():
    with pytest.raises(DraftProviderError):
        generate_glossary_draft(
            "desc",
            provider="  ",
            transport=_transport(_response([])),
            model="m",
            api_key="key",
            base_url="",
            output_language="en",
        )
    with pytest.raises(DraftProviderError):
        generate_glossary_draft(
            "desc",
            provider="openrouter",
            transport=_transport(_response([])),
            model="",
            api_key="key",
            base_url="",
            output_language="en",
        )


def test_entries_shape_normalization_and_caps():
    captured = []

    raw_entries = [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг", "митап", "митинг"]},
        {"term": "x" * 200, "variants": ["v" * 200]},
        {"term": "", "variants": []},
        {"term": 42, "variants": None},
    ] + [{"term": f"bulk{i}", "variants": []} for i in range(300)]

    def transport(payload, api_key):
        captured.append(payload)
        return _response(raw_entries)

    entries = generate_glossary_draft(
        "weekly sync",
        provider="openrouter",
        transport=transport,
        model="m",
        api_key="key",
        base_url="",
        output_language="en",
    )

    # Serialized on-disk form: variant-free entries collapse to strings.
    assert "Acme Corp" in entries
    assert {"term": "митап", "variants": ["митинг"]} in entries
    # Every term/variant respects the shared caps.
    assert len(entries) <= MAX_TERMS
    for entry in entries:
        term = entry["term"] if isinstance(entry, dict) else entry
        assert len(term) <= 80
        if isinstance(entry, dict):
            assert len(entry["variants"]) <= 8
            for variant in entry["variants"]:
                assert len(variant) <= 80
    # The request went out with a strict JSON schema.
    payload = captured[0]
    assert payload["response_format"]["type"] == "json_schema"
    schema = payload["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["entries"]["maxItems"] == MAX_TERMS


def test_payload_has_no_token_limit_and_always_teaches_the_schema():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        return _response([{"term": "Acme", "variants": []}])

    for structured in (True, False):
        generate_glossary_draft(
            "desc",
            provider="custom",
            transport=transport,
            model="m",
            api_key="k",
            base_url="",
            output_language="en",
            structured_output=structured,
        )
    for payload in calls:
        # Reasoning models spend a fixed output budget on hidden reasoning
        # before any JSON appears, so the app must not set a cap at all —
        # the provider's own ceiling and the adaptive retries bound output.
        assert "max_tokens" not in payload
        # Providers that silently ignore ``response_format`` still learn the
        # required envelope from the prompt itself.
        assert '"entries"' in payload["messages"][0]["content"]


def test_reasoning_starved_empty_response_is_retried_adaptively():
    calls = []
    starved = {
        "model": "glm",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "thinking",
                },
                "finish_reason": "length",
            }
        ],
    }

    def transport(payload, api_key):
        calls.append(payload)
        if len(calls) == 1:
            return starved
        return _response([{"term": "Acme", "variants": []}])

    entries = generate_glossary_draft(
        "desc",
        provider="custom",
        transport=transport,
        model="m",
        api_key="k",
        base_url="http://localhost:1234",
        output_language="ru",
    )

    assert entries == ["Acme"]
    assert len(calls) == 2
    assert all("max_tokens" not in payload for payload in calls)
    # The retry adapted the request instead of repeating it verbatim.
    assert calls[0]["messages"][0]["content"] != calls[1]["messages"][0]["content"]


def test_permanent_reasoning_starvation_raises_truncated_error():
    starved = {
        "model": "glm",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "thinking",
                },
                "finish_reason": "length",
            }
        ],
    }

    def transport(payload, api_key):
        return starved

    with pytest.raises(AnalysisTruncatedError):
        generate_glossary_draft(
            "desc",
            provider="custom",
            transport=transport,
            model="m",
            api_key="k",
            base_url="http://localhost:1234",
            output_language="ru",
        )


def test_target_count_shapes_the_prompt_and_is_clamped():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        return _response([{"term": "Acme", "variants": ["акме"]}])

    for target in (150, "junk", 9999, 5, None, float("inf")):
        generate_glossary_draft(
            "desc",
            provider="custom",
            transport=transport,
            model="m",
            api_key="k",
            base_url="",
            output_language="en",
            target=target,
        )

    # The requested target travels in the system prompt's target sentence.
    def target_sentence(index):
        content = calls[index]["messages"][0]["content"]
        marker = "high-value entries"
        return content[content.rfind("approximately"):content.rfind(marker) + len(marker)]

    assert target_sentence(0) == "approximately 150 high-value entries"
    assert "5-15" not in calls[0]["messages"][0]["content"]
    # Junk, None, and non-finite numbers fall back to the default of 100.
    assert target_sentence(1) == "approximately 100 high-value entries"
    assert target_sentence(4) == "approximately 100 high-value entries"
    assert target_sentence(5) == "approximately 100 high-value entries"
    # The target clamps to the schema bounds: 250 max, 10 min.
    assert target_sentence(2) == "approximately 250 high-value entries"
    assert target_sentence(3) == "approximately 10 high-value entries"


def test_build_prompt_returns_paste_ready_text():
    prompt = build_glossary_draft_prompt(
        "  Java разработчик  ", target=150, output_language="ru"
    )
    assert "Role or meeting topic: Java разработчик" in prompt
    assert "approximately 150 high-value entries" in prompt
    # The envelope travels in the text: the external AI never sees
    # ``response_format``.
    assert '"entries"' in prompt
    assert "Russian" in prompt
    with pytest.raises(DraftDescriptionError):
        build_glossary_draft_prompt("   ")


def test_parse_glossary_draft_text_accepts_fenced_json_and_normalizes():
    fenced = 'Вот глоссарий:\n```json\n{"entries": [{"term": "waitgroup", "variants": ["вейтруп"]}, "Acme Corp"]}\n```'
    entries = parse_glossary_draft_text(fenced)
    assert entries == [
        {"term": "waitgroup", "variants": ["вейтруп"]},
        "Acme Corp",
    ]


def test_parse_glossary_draft_text_reports_pasteable_error_detail():
    with pytest.raises(AnalysisResultError) as exc_info:
        parse_glossary_draft_text('{"entries": [{"term": "broken"')
    # The detail names the JSON position so it can be pasted back into the
    # external AI to fix the answer.
    assert "невалидный JSON" in str(exc_info.value)
    with pytest.raises(AnalysisError):
        parse_glossary_draft_text("просто текст без JSON")


def test_existing_terms_steer_generation_prompt():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        return _response([{"term": "goroutine", "variants": ["горутина"]}])

    generate_glossary_draft(
        "desc",
        provider="custom",
        transport=transport,
        model="m",
        api_key="k",
        base_url="",
        output_language="en",
        target=30,
        existing=["waitgroup", {"term": "гонка данных", "variants": ["гонкой данных"]}],
    )
    system = calls[0]["messages"][0]["content"]
    assert "already contains" in system
    assert "waitgroup" in system
    assert "гонка данных" in system
    assert "approximately 30 high-value entries" in system
    # Without existing terms the line is absent.
    calls.clear()
    generate_glossary_draft(
        "desc",
        provider="custom",
        transport=transport,
        model="m",
        api_key="k",
        base_url="",
        output_language="en",
    )
    assert "already contains" not in calls[0]["messages"][0]["content"]


def test_disable_reasoning_and_thinking_flags_shape_the_payload():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        return _response([{"term": "Acme", "variants": ["акме"]}])

    generate_glossary_draft(
        "desc", provider="openrouter", transport=transport, model="m",
        api_key="k", base_url="", output_language="en", disable_reasoning=True,
    )
    generate_glossary_draft(
        "desc", provider="custom", transport=transport, model="m",
        api_key="k", base_url="", output_language="en", disable_thinking=True,
    )
    generate_glossary_draft(
        "desc", provider="custom", transport=transport, model="m",
        api_key="k", base_url="", output_language="en",
    )

    # OpenRouter's unified reasoning switch: hybrid models skip the hidden
    # reasoning pass instead of burning minutes before the JSON.
    assert calls[0]["reasoning"] == {"enabled": False}
    # GLM endpoints control the same thing with their own field.
    assert calls[1]["thinking"] == {"type": "disabled"}
    # By default neither non-standard field travels.
    assert "reasoning" not in calls[2]
    assert "thinking" not in calls[2]


def test_plain_json_fallback_when_structured_output_unsupported():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        if "response_format" in payload:
            raise StructuredOutputUnsupported("structured output unsupported")
        return _response([{"term": "Kubernetes", "variants": ["кубер"]}])

    entries = generate_glossary_draft(
        "devops meetings",
        provider="openrouter",
        transport=transport,
        model="m",
        api_key="key",
        base_url="",
        output_language="en",
        structured_output=True,
    )
    assert "response_format" not in calls[-1]
    assert entries == [{"term": "Kubernetes", "variants": ["кубер"]}]


def test_invalid_output_raises_result_error():
    content = json.dumps({"summary": "wrong shape"}, ensure_ascii=False)

    def transport(payload, api_key):
        return {
            "model": "test-model",
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        }

    with pytest.raises(AnalysisError):
        generate_glossary_draft(
            "desc",
            provider="custom",
            transport=transport,
            model="m",
            api_key="",
            base_url="http://localhost:1234",
            output_language="en",
        )


def test_no_transcript_content_leaves_the_machine():
    calls = []

    def transport(payload, api_key):
        calls.append(payload)
        return _response([])

    generate_glossary_draft(
        "weekly Java team sync about payments",
        provider="openrouter",
        transport=transport,
        model="m",
        api_key="key",
        base_url="",
        output_language="ru",
    )
    payload = calls[0]
    messages = payload["messages"]
    # Exactly one system prompt and one user message; the user message is
    # the description alone — no transcript, meeting, or glossary content.
    assert [m["role"] for m in messages] == ["system", "user"]
    user_blob = json.dumps(messages[1], ensure_ascii=False)
    assert "weekly Java team sync about payments" in user_blob
    assert "speaker" not in user_blob.lower()
    assert "митап" not in user_blob
