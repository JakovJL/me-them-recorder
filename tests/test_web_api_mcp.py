"""Bridge tests for the MCP registration methods."""
from __future__ import annotations

import json

from gui.web_api import WebApi


def _api() -> WebApi:
    return WebApi.__new__(WebApi)


def test_get_mcp_state_lists_known_clients(monkeypatch, tmp_path):
    from mcp import registration

    monkeypatch.setattr(registration, "claude_config_path", lambda: tmp_path / "claude.json")
    monkeypatch.setattr(registration, "cursor_config_path", lambda: tmp_path / "cursor.json")

    state = _api().get_mcp_state()

    assert [client["id"] for client in state["clients"]] == [
        "claude",
        "cursor",
        "zcode",
        "opencode",
        "codex",
    ]
    assert json.loads(state["manual_json"])["mcpServers"]["me-them-recorder"]


def test_connect_roundtrip(monkeypatch, tmp_path):
    from mcp import registration

    config = tmp_path / "claude.json"
    monkeypatch.setattr(registration, "claude_config_path", lambda: config)
    api = _api()

    connected = api.connect_mcp_client("claude")
    assert connected["ok"] is True
    assert json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["me-them-recorder"]

    disconnected = api.disconnect_mcp_client("claude")
    assert disconnected["ok"] is True
    assert (
        "me-them-recorder"
        not in json.loads(config.read_text(encoding="utf-8")).get("mcpServers", {})
    )


def test_connect_maps_registration_error_to_i18n_key(monkeypatch, tmp_path):
    from mcp import registration

    broken = tmp_path / "broken.json"
    broken.write_text("{ nope", encoding="utf-8")
    monkeypatch.setattr(registration, "claude_config_path", lambda: broken)

    result = _api().connect_mcp_client("claude")

    assert result["ok"] is False
    assert result["error"] == {
        "key": "error.mcpConfigUnreadable",
        "params": {"client": "Claude Desktop"},
    }
