"""Protocol tests for the dependency-free MCP stdio server."""
from __future__ import annotations

import json

import pytest

from mcp.queries import McpQueries
from mcp.server import handle_message
from output import write_analysis, write_both, write_interview_session, write_qa_history
from transcribe.types import Segment


def _rpc(method, request_id=1, **params):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if request_id is not None:
        message["id"] = request_id
    return message


def test_initialize_handshake():
    response = handle_message(_rpc("initialize"), McpQueries())
    assert response["id"] == 1
    assert response["result"]["protocolVersion"] == "2025-06-18"
    assert response["result"]["capabilities"] == {"tools": {}}
    assert response["result"]["serverInfo"]["name"] == "me-them-recorder"
    assert response["result"]["serverInfo"]["version"]


def test_initialized_notification_returns_none():
    assert handle_message(_rpc("notifications/initialized", request_id=None), McpQueries()) is None


def test_ping_returns_empty_result():
    assert handle_message(_rpc("ping"), McpQueries())["result"] == {}


def test_tools_list_advertises_three_tools():
    tools = handle_message(_rpc("tools/list"), McpQueries())["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["list_meetings", "search_meetings", "get_meeting"]
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_tools_call_list_meetings(tmp_path):
    write_both(
        [Segment(0.0, 1.0, "привет", speaker="me")],
        "meeting_2026-09-02_09-00-00",
        out_dir=tmp_path,
    )

    response = handle_message(
        _rpc("tools/call", name="list_meetings", arguments={}),
        McpQueries(tmp_path),
    )

    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload[0]["stem"] == "meeting_2026-09-02_09-00-00"


def test_tools_call_get_meeting_invalid_stem_is_error_result(tmp_path):
    response = handle_message(
        _rpc("tools/call", name="get_meeting", arguments={"stem": "../escape"}),
        McpQueries(tmp_path),
    )
    assert response["result"]["isError"] is True
    assert response["result"]["content"][0]["type"] == "text"


def test_tools_call_unknown_tool_is_invalid_params():
    response = handle_message(
        _rpc("tools/call", name="nope", arguments={}),
        McpQueries(),
    )
    assert response["error"]["code"] == -32602


def test_unknown_method_returns_method_not_found():
    response = handle_message(_rpc("brain/reset"), McpQueries())
    assert response["error"]["code"] == -32601


def test_non_dict_request_is_invalid():
    assert handle_message([1, 2], McpQueries())["error"]["code"] == -32600


def test_tools_call_get_meeting_includes_qa_and_interview_without_profile(tmp_path):
    stem = "meeting_2026-09-03_09-00-00"
    write_both([Segment(0.0, 1.0, "привет", speaker="me")], stem, out_dir=tmp_path)
    write_qa_history(
        [{"question": "Где отчёт?",
          "answer": {"answer": "В папке", "not_found": False, "evidence": []}}],
        stem, out_dir=tmp_path,
    )
    write_interview_session(
        stem,
        {
            "profile": {"cv_text": "СЕКРЕТНОЕ_CV", "position": "Dev"},
            "segments": [],
            "history": [{
                "id": "session#1",
                "question": "Расскажите о себе",
                "answer": "Опыт",
                "cv_text": "СЕКРЕТНОЕ_CV",
            }],
        },
        out_dir=tmp_path,
    )

    response = handle_message(
        _rpc("tools/call", name="get_meeting", arguments={"stem": stem}),
        McpQueries(tmp_path),
    )

    raw = response["result"]["content"][0]["text"]
    payload = json.loads(raw)
    assert payload["qa_history"][0]["question"] == "Где отчёт?"
    assert payload["qa_history"][0]["answer"]["answer"] == "В папке"
    assert payload["interview_history"] == [
        {"id": "session#1", "question": "Расскажите о себе", "answer": "Опыт"}
    ]
    assert "СЕКРЕТНОЕ_CV" not in raw


def test_tools_call_search_meetings_matches_chapters_and_qa(tmp_path):
    stem = "meeting_2026-09-04_09-00-00"
    write_both([Segment(0.0, 1.0, "начало", speaker="me")], stem, out_dir=tmp_path)
    write_analysis(
        {"summary": "итог", "chapters": [{"title": "Логистика поставок"}]},
        stem, out_dir=tmp_path,
    )
    write_qa_history(
        [{"question": "Кто отвечает за релиз?", "answer": "Аня"}],
        stem, out_dir=tmp_path,
    )

    queries = McpQueries(tmp_path)
    chapters = handle_message(
        _rpc("tools/call", name="search_meetings", arguments={"query": "логистика"}),
        queries,
    )
    qa = handle_message(
        _rpc("tools/call", name="search_meetings", arguments={"query": "кто отвечает"}),
        queries,
    )

    chapter_payload = json.loads(chapters["result"]["content"][0]["text"])
    qa_payload = json.loads(qa["result"]["content"][0]["text"])
    assert [hit["stem"] for hit in chapter_payload] == [stem]
    assert [hit["stem"] for hit in qa_payload] == [stem]


def test_tools_call_search_meetings_skips_corrupt_candidates(tmp_path):
    stem = "meeting_2026-09-05_09-00-00"
    write_both([Segment(0.0, 1.0, "боевой поиск", speaker="me")], stem, out_dir=tmp_path)
    (tmp_path / "meeting_broken.json").write_text("{oops", encoding="utf-8")

    response = handle_message(
        _rpc("tools/call", name="search_meetings", arguments={"query": "боевой"}),
        McpQueries(tmp_path),
    )

    payload = json.loads(response["result"]["content"][0]["text"])
    assert [hit["stem"] for hit in payload] == [stem]
