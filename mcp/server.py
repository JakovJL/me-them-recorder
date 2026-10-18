"""Minimal dependency-free MCP server over stdio (newline-delimited JSON-RPC).

Implements just enough of the Model Context Protocol for a tool-only server:
``initialize``, ``notifications/initialized``, ``ping``, ``tools/list`` and
``tools/call``. All meeting access goes through :mod:`mcp.queries`, so this
module is protocol-only and unit-testable without I/O. Read-only by design:
no tool mutates anything on disk.
"""
from __future__ import annotations

import json
from typing import Any

from config import APP_VERSION
from mcp.queries import McpQueries

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "me-them-recorder", "version": APP_VERSION}

_TOOLS_DICT: dict[str, dict[str, Any]] = {tool["name"]: tool for tool in (
    {
        "name": "list_meetings",
        "description": (
            "List locally saved meeting transcripts of the Me/Them Recorder "
            "app: titles, dates, duration, speakers, and a short excerpt. "
            "Read-only, local files only."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "search_meetings",
        "description": (
            "Full-text search across all locally saved meetings (title, "
            "transcript text, analysis including chapters, and saved Q&A). "
            "Returns matching meetings with a short snippet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Text to search for"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of results (default 20)",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_meeting",
        "description": (
            "Return one saved meeting in full: transcript with speaker "
            "labels and timestamps, plus the saved summary, decisions, "
            "tasks, questions, chapters, saved Q&A and interview suggestions "
            "when present. Interview preparation profiles are excluded. Use list_meetings "
            "first to get the exact stem."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "stem": {
                    "type": "string",
                    "description": "Meeting id from list_meetings, e.g. meeting_2026-09-01_10-30-00",
                },
            },
            "required": ["stem"],
        },
    },
)}

TOOLS: list[dict[str, Any]] = list(_TOOLS_DICT.values())


def _rpc_result(request_id: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _rpc_error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_text(payload: Any) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}


def _call_tool(name: str, arguments: dict, queries: McpQueries) -> dict:
    if name == "list_meetings":
        return _tool_text(queries.list_meetings())
    if name == "search_meetings":
        query = arguments.get("query")
        limit = arguments.get("limit", 20)
        if not isinstance(query, str):
            return _tool_text({"error": "query must be a string"})
        return _tool_text(queries.search_meetings(query, limit))
    if name == "get_meeting":
        stem = arguments.get("stem")
        if not isinstance(stem, str):
            return _tool_text({"error": "stem must be a string"})
        try:
            return _tool_text(queries.get_meeting(stem))
        except ValueError as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}


def handle_message(request: Any, queries: McpQueries) -> dict | None:
    """Handle one decoded JSON-RPC message; ``None`` means "no response"."""
    if not isinstance(request, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    request_id = request.get("id")
    method = request.get("method")
    if not isinstance(method, str):
        return None if request_id is None else _rpc_error(request_id, -32600, "Invalid Request")
    params = request.get("params") if isinstance(request.get("params"), dict) else {}

    if method == "initialize":
        return _rpc_result(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return _rpc_result(request_id, {})
    if method == "tools/list":
        return _rpc_result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        if not isinstance(name, str) or name not in _TOOLS_DICT:
            return _rpc_error(request_id, -32602, f"Unknown tool: {name!r}")
        return _rpc_result(request_id, _call_tool(name, arguments, queries))
    if request_id is None:
        return None  # unknown notification: per JSON-RPC, stay silent
    return _rpc_error(request_id, -32601, f"Method not found: {method}")
