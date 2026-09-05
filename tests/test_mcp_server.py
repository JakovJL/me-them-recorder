"""Protocol tests for the dependency-free MCP stdio server."""
from __future__ import annotations

import json

import pytest

from mcp.queries import McpQueries
from mcp.server import handle_message
from output import write_both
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
