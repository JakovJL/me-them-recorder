"""Pure SSE line parsing for the streaming analysis transports (no network)."""
from __future__ import annotations

import pytest

from analysis import core


def test_data_line_parses_json_payload():
    line = 'data: {"choices": [{"delta": {"content": "hi"}}]}'
    assert core.parse_sse_line(line) == {
        "choices": [{"delta": {"content": "hi"}}],
    }


def test_comment_keepalive_returns_none():
    assert core.parse_sse_line(": ping") is None


def test_empty_line_returns_none():
    assert core.parse_sse_line("") is None
    assert core.parse_sse_line("   ") is None


def test_non_data_field_returns_none():
    assert core.parse_sse_line("event: message") is None
    assert core.parse_sse_line("id: 42") is None
    assert core.parse_sse_line("retry: 5000") is None


def test_done_sentinel():
    assert core.parse_sse_line("data: [DONE]") == {"_done": True}
    # The spec allows the payload directly after the colon.
    assert core.parse_sse_line("data:[DONE]") == {"_done": True}


def test_data_without_space_after_colon():
    assert core.parse_sse_line('data:{"delta":{"content":"x"}}') == {
        "delta": {"content": "x"},
    }


def test_blank_data_line_returns_none():
    assert core.parse_sse_line("data:") is None
    assert core.parse_sse_line("data:   ") is None


def test_invalid_json_payload_raises_analysis_error():
    with pytest.raises(core.AnalysisError):
        core.parse_sse_line("data: {not json")


def test_crlf_line_endings_are_stripped():
    assert core.parse_sse_line('data: {"choices": []}\r') == {"choices": []}
    assert core.parse_sse_line("data: [DONE]\r") == {"_done": True}
    assert core.parse_sse_line(": ping\r") is None
    assert core.parse_sse_line("event: message\r") is None
