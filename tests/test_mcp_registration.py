"""Tests for MCP client-config registration (Claude Desktop / Cursor)."""
from __future__ import annotations

import json
import sys

import pytest

from mcp import registration


def test_server_command_runs_the_module_in_source_mode():
    command = registration.server_command()
    assert command[0] == sys.executable
    assert command[1:] == ["-m", "mcp"]


def test_server_command_uses_sibling_exe_when_frozen(monkeypatch):
    monkeypatch.setattr(registration.sys, "frozen", True, raising=False)
    monkeypatch.setattr(registration.sys, "executable", r"C:\App\MeThemRecorder.exe")
    assert registration.server_command() == [r"C:\App\MeThemRecorder-mcp.exe"]


def test_manual_json_source_mode_has_command_and_args():
    payload = json.loads(registration.manual_json())
    entry = payload["mcpServers"]["me-them-recorder"]
    assert entry["command"] == sys.executable
    assert entry["args"] == ["-m", "mcp"]


def test_manual_json_frozen_mode_has_command_only(monkeypatch):
    monkeypatch.setattr(registration.sys, "frozen", True, raising=False)
    monkeypatch.setattr(registration.sys, "executable", r"C:\App\MeThemRecorder.exe")
    entry = json.loads(registration.manual_json())["mcpServers"]["me-them-recorder"]
    assert entry == {"command": r"C:\App\MeThemRecorder-mcp.exe"}


def test_register_and_state_roundtrip(tmp_path):
    config = tmp_path / "claude_desktop_config.json"

    registration.register_client("claude", config_path=config)
    state = registration.clients_state(
        config_paths={"claude": config, "cursor": tmp_path / "mcp.json"}
    )

    assert json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["me-them-recorder"]
    claude = next(client for client in state if client["id"] == "claude")
    cursor = next(client for client in state if client["id"] == "cursor")
    assert claude["registered"] is True
    assert cursor["registered"] is False


def test_register_preserves_other_servers_and_writes_backup(tmp_path):
    config = tmp_path / "claude_desktop_config.json"
    config.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8"
    )

    registration.register_client("claude", config_path=config)

    payload = json.loads(config.read_text(encoding="utf-8"))
    assert payload["mcpServers"]["other"] == {"command": "x"}
    assert config.with_name(config.name + ".bak").is_file()


def test_register_on_unreadable_config_raises_without_clobbering(tmp_path):
    config = tmp_path / "claude_desktop_config.json"
    config.write_text("{ not json", encoding="utf-8")

    with pytest.raises(registration.McpRegistrationError) as raised:
        registration.register_client("claude", config_path=config)

    assert raised.value.key == "error.mcpConfigUnreadable"
    assert config.read_text(encoding="utf-8") == "{ not json"


def test_disconnect_removes_only_our_entry_and_is_idempotent(tmp_path):
    config = tmp_path / "claude_desktop_config.json"
    registration.register_client("claude", config_path=config)

    registration.disconnect_client("claude", config_path=config)
    payload = json.loads(config.read_text(encoding="utf-8"))
    assert "me-them-recorder" not in payload.get("mcpServers", {})

    registration.disconnect_client("claude", config_path=config)  # no error


def test_unknown_client_is_rejected(tmp_path):
    with pytest.raises(registration.McpRegistrationError) as raised:
        registration.register_client("zeta", config_path=tmp_path / "x.json")
    assert raised.value.key == "error.mcpUnknownClient"
