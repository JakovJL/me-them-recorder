"""Usage accumulation across analysis HTTP passes (network is always mocked)."""
from __future__ import annotations

import json

import pytest

from analysis import core
from transcribe.types import Segment


def _segment(text: str) -> Segment:
    return Segment(start=0.0, end=1.0, text=text, speaker="them")


def _response(content: str, usage: dict | None) -> dict:
    return {
        "model": "test-model",
        "choices": [
            {"message": {"content": json.dumps({"summary": content})},
             "finish_reason": "stop"}
        ],
        **({"usage": usage} if usage else {}),
    }


def _raw_response(content: str, usage: dict | None) -> dict:
    """A response whose message content is NOT JSON, forcing a parser error."""
    return {
        "model": "test-model",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        **({"usage": usage} if usage else {}),
    }


def _run(request_json) -> dict:
    return core.analyze_transcript(
        [_segment("hello"), _segment("world")],
        "key",
        model="test-model",
        request_json=request_json,
        model_validator=lambda m: m,
        require_api_key=False,
    )


def test_usage_summed_across_requests():
    usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
             "cost": 0.0001}

    def fake(payload, key):
        return _response("s", usage)

    result = _run(fake)
    assert result["usage"]["prompt_tokens"] == 100
    assert result["usage"]["completion_tokens"] == 20
    assert result["usage"]["total_tokens"] == 120
    assert result["usage"]["requests"] == 1
    assert result["usage"]["cost_usd"] == pytest.approx(0.0001)


def test_usage_absent_when_provider_sends_none():
    result = _run(lambda payload, key: _response("s", None))
    assert "usage" not in result


def test_missing_total_tokens_is_derived_from_prompt_and_completion():
    # Some OpenAI-compatible servers report prompt/completion but omit
    # total_tokens; deriving it keeps the footer visible and honest instead
    # of hiding real usage behind a zero sum.
    def fake(payload, key):
        return _response("s", {"prompt_tokens": 7, "completion_tokens": 3})

    result = _run(fake)
    assert result["usage"]["total_tokens"] == 10
    assert result["usage"]["prompt_tokens"] == 7
    assert result["usage"]["completion_tokens"] == 3


def test_cost_dropped_when_only_some_responses_carry_it():
    # Two requests are produced by forcing one adaptive retry: the first
    # response is unparseable (its usage is still real and spent), the second
    # is valid. Only the first carries a cost, so cost_usd must be dropped.
    responses = [
        _raw_response(
            "not json",
            {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
             "cost": 0.1},
        ),
        _response(
            "m",
            {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        ),
    ]

    def fake(payload, key):
        return responses.pop(0)

    result = _run(fake)
    assert result["usage"]["requests"] == 2
    assert "cost_usd" not in result["usage"]


def test_adaptive_retry_attempts_are_counted():
    # Both HTTP attempts pass through the accumulator; only the second one
    # returns a usable result, and its usage joins the failed attempt's.
    responses = [
        _raw_response(
            "not json",
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        ),
        _response(
            "s",
            {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10,
             "cost": 0.0},
        ),
    ]

    def fake(payload, key):
        return responses.pop(0)

    result = _run(fake)
    assert result["usage"]["requests"] == 2
    assert result["usage"]["prompt_tokens"] == 5


def test_merge_pass_usage_is_captured_from_multi_chunk_transcript():
    # Two chunks force the merge request through the same wrapped callback:
    # 2 part passes + 1 merge pass, all usage-carrying. A revert of the merge
    # to the raw callback would capture only the two parts (requests == 2).
    responses = [
        _response("p1", {"prompt_tokens": 10, "completion_tokens": 2,
                         "total_tokens": 12}),
        _response("p2", {"prompt_tokens": 20, "completion_tokens": 3,
                         "total_tokens": 23}),
        _response("m", {"prompt_tokens": 30, "completion_tokens": 4,
                        "total_tokens": 34}),
    ]

    def fake(payload, key):
        return responses.pop(0)

    # Two ~13k-char lines exceed the 24,000-char chunk cap -> exactly 2 parts.
    segments = [
        Segment(0.0, 1.0, "а" * 13_000, speaker="me"),
        Segment(60.0, 61.0, "б" * 13_000, speaker="them"),
    ]
    result = core.analyze_transcript(
        segments,
        "key",
        model="test-model",
        request_json=fake,
        model_validator=lambda m: m,
        require_api_key=False,
    )

    assert result["parts"] == 2
    assert result["usage"]["requests"] == 3
    assert result["usage"]["prompt_tokens"] == 60
    assert result["usage"]["completion_tokens"] == 9
    assert result["usage"]["total_tokens"] == 69
    assert "cost_usd" not in result["usage"]


def test_zero_cost_survives_when_every_event_carries_it():
    # 0.0 is a real reported cost, not "unknown": a falsy filter in
    # _sum_usage would silently drop it and hide the cost key.
    usage = {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6,
             "cost": 0.0}

    def fake(payload, key):
        return _response("s", usage)

    result = _run(fake)
    assert "cost_usd" in result["usage"]
    assert result["usage"]["cost_usd"] == 0.0


# ---------------------------------------------------------------------------
# Model-aware transcript-chunk cap (24k floor, 128k ceiling)
# ---------------------------------------------------------------------------


def test_cap_unknown_context_is_conservative_default():
    assert core.chunk_cap_for_context(None) == core.MAX_CHUNK_CHARS
    assert core.chunk_cap_for_context(0) == core.MAX_CHUNK_CHARS


def test_cap_formula_edges():
    assert core.chunk_cap_for_context(32_000) == core.MAX_CHUNK_CHARS
    # 16k context -> half is under the floor, the floor wins.
    assert core.chunk_cap_for_context(65_536) == 32_768
    # 131k context -> half is past the ceiling, the ceiling wins.
    assert core.chunk_cap_for_context(262_144) == core.MAX_CHUNK_CEILING
    assert core.chunk_cap_for_context(1_310_720) == core.MAX_CHUNK_CEILING


# ---------------------------------------------------------------------------
# Input-scaled HTTP timeout (interim until streaming)
# ---------------------------------------------------------------------------


def test_timeout_scales_with_payload():
    small = {"messages": [{"content": "x" * 10_000}]}
    big = {"messages": [{"content": "x" * 100_000}]}
    assert core.request_timeout_for(small) == 120.0
    assert core.request_timeout_for(big) == 120.0 + 30.0 * 4


def test_timeout_floor_and_malformed_payloads():
    # At or under the 24k baseline the floor stays exactly 120 s; missing or
    # malformed message entries count as 0 chars instead of raising.
    assert core.request_timeout_for({"messages": [{"content": "x" * 24_000}]}) == 120.0
    assert core.request_timeout_for({}) == 120.0
    assert core.request_timeout_for({
        "messages": ["not-a-dict", {"content": 42}, {"role": "user"}, None],
    }) == 120.0


def test_max_chunk_chars_kwarg_controls_split():
    # The same >24k transcript that splits in two under the unchanged default
    # (pinned by test_merge_pass_usage_is_captured_from_multi_chunk_transcript)
    # stays in one part when the bridge resolves a larger cap for the model.
    segments = [
        Segment(0.0, 1.0, "а" * 13_000, speaker="me"),
        Segment(60.0, 61.0, "б" * 13_000, speaker="them"),
    ]
    calls = []

    def fake(payload, key):
        calls.append(payload)
        return _response("s", None)

    result = core.analyze_transcript(
        segments,
        "key",
        model="test-model",
        request_json=fake,
        model_validator=lambda m: m,
        require_api_key=False,
        max_chunk_chars=core.MAX_CHUNK_CEILING,
    )
    assert result["parts"] == 1
    assert len(calls) == 1
    assert "usage" not in result
