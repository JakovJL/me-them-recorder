import json

import pytest

from analysis.core import AnalysisError, StructuredOutputUnsupported
from analysis.glossary_draft import (
    DraftDescriptionError,
    DraftProviderError,
    clean_description,
    generate_glossary_draft,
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
