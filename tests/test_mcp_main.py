"""End-to-end framing tests for the stdio MCP entry point."""
from __future__ import annotations

import io
import json

from mcp.__main__ import main


def test_main_roundtrip():
    stdin = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n"
    )
    out = io.StringIO()

    assert main(stdin=stdin, stdout=out) == 0

    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [line["id"] for line in lines] == [1, 2]  # blank line and notification stay silent
    assert lines[0]["result"]["serverInfo"]["name"] == "me-them-recorder"
    assert len(lines[1]["result"]["tools"]) == 3


def test_main_reports_parse_error_and_keeps_going():
    stdin = io.StringIO(
        "{not json\n"
        + json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"})
        + "\n"
    )
    out = io.StringIO()

    main(stdin=stdin, stdout=out)

    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["id"] == 5


def test_main_survives_a_handler_crash_and_keeps_going():
    stdin = io.StringIO(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "search_meetings",
                    "arguments": {"query": "x", "limit": "abc"},
                },
            }
        )
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"})
        + "\n"
    )
    out = io.StringIO()

    main(stdin=stdin, stdout=out)

    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines[0]["id"] == 3
    assert lines[0]["result"]["content"][0]["type"] == "text"
    assert lines[1]["id"] == 4  # the loop is still alive
