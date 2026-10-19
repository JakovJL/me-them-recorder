"""Tests for MCP client-config registration (Claude Desktop / Cursor)."""
from __future__ import annotations

import json
import sys

import pytest

from mcp import registration


def test_server_command_runs_the_launcher_script_in_source_mode():
    command = registration.server_command()
    assert command[0] == sys.executable
    assert command[1].endswith("mcp\\stdio.py") or command[1].endswith("mcp/stdio.py")


def test_server_command_forces_console_python_over_pythonw(monkeypatch, tmp_path):
    fake_gui = tmp_path / "pythonw.exe"
    console = tmp_path / "python.exe"
    console.write_text("")
    monkeypatch.setattr(registration.sys, "executable", str(fake_gui))

    command = registration.server_command()

    assert command[0] == str(console)  # never the console-less pythonw


@pytest.mark.parametrize("gui_exe", ["MeThem.exe", "MeThemRecorder.exe"])
def test_server_command_uses_sibling_exe_when_frozen(monkeypatch, gui_exe):
    monkeypatch.setattr(registration.sys, "frozen", True, raising=False)
    monkeypatch.setattr(registration.sys, "executable", rf"C:\App\{gui_exe}")
    assert registration.server_command() == [r"C:\App\MeThemRecorder-mcp.exe"]


def test_manual_json_source_mode_has_command_and_args():
    payload = json.loads(registration.manual_json())
    entry = payload["mcpServers"]["me-them-recorder"]
    assert entry["command"] == sys.executable
    assert entry["args"][0].endswith("stdio.py")


@pytest.mark.parametrize("gui_exe", ["MeThem.exe", "MeThemRecorder.exe"])
def test_manual_json_frozen_mode_has_command_only(monkeypatch, gui_exe):
    monkeypatch.setattr(registration.sys, "frozen", True, raising=False)
    monkeypatch.setattr(registration.sys, "executable", rf"C:\App\{gui_exe}")
    entry = json.loads(registration.manual_json())["mcpServers"]["me-them-recorder"]
    assert entry == {"command": r"C:\App\MeThemRecorder-mcp.exe"}


def test_register_and_state_roundtrip(tmp_path):
    config = tmp_path / "claude_desktop_config.json"

    registration.register_client("claude", config_path=config)
    state = registration.clients_state(
        config_paths={
            "claude": config,
            "cursor": tmp_path / "mcp.json",
            "zcode": tmp_path / "agents-mcp.json",
            "opencode": tmp_path / "opencode.json",
            "codex": tmp_path / "config.toml",
        }
    )

    assert json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["me-them-recorder"]
    by_id = {client["id"]: client for client in state}
    assert set(by_id) == {"claude", "cursor", "zcode", "opencode", "codex"}
    assert by_id["claude"]["registered"] is True
    assert by_id["cursor"]["registered"] is False
    assert by_id["zcode"]["registered"] is False
    assert by_id["opencode"]["registered"] is False
    assert by_id["codex"]["registered"] is False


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


def test_register_zcode_uses_native_cli_config(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"plugins": {"enabled": True}}), encoding="utf-8")

    registration.register_client("zcode", config_path=config)

    payload = json.loads(config.read_text(encoding="utf-8"))
    entry = payload["mcp"]["servers"]["me-them-recorder"]
    assert entry["command"] == sys.executable
    assert entry["args"][0].endswith("stdio.py")
    assert entry["env"] == {}
    assert payload["plugins"] == {"enabled": True}  # neighbors preserved


def test_disconnect_zcode_removes_native_entry_only(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "mcp": {"servers": {"other": {"command": "npx"}}},
                "provider": "glm",
            }
        ),
        encoding="utf-8",
    )

    registration.register_client("zcode", config_path=config)
    registration.disconnect_client("zcode", config_path=config)

    payload = json.loads(config.read_text(encoding="utf-8"))
    assert "other" in payload["mcp"]["servers"]
    assert "me-them-recorder" not in payload["mcp"]["servers"]
    assert payload["provider"] == "glm"


def test_zcode_state_checks_native_config(tmp_path):
    config = tmp_path / "config.json"
    state = lambda: next(
        client
        for client in registration.clients_state(config_paths={"zcode": config})
        if client["id"] == "zcode"
    )

    assert state()["registered"] is False

    registration.register_client("zcode", config_path=config)

    assert state()["registered"] is True


def test_register_zcode_cleans_legacy_agents_entry(tmp_path, monkeypatch):
    """A stale .agents fallback copy must not resurrect the server later."""
    native = tmp_path / "zcode-cli-config.json"
    legacy = tmp_path / "agents-mcp.json"
    legacy.write_text(
        json.dumps({"mcpServers": {"me-them-recorder": {"command": "old"}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(registration, "zcode_legacy_agents_path", lambda: legacy)

    registration.register_client("zcode", config_path=native)

    payload = json.loads(legacy.read_text(encoding="utf-8"))
    assert "me-them-recorder" not in payload.get("mcpServers", {})


def test_register_zcode_succeeds_even_if_legacy_cleanup_fails(tmp_path, monkeypatch):
    native = tmp_path / "zcode-cli-config.json"

    def _boom():
        raise OSError("locked")

    monkeypatch.setattr(registration, "zcode_legacy_agents_path", _boom)

    path = registration.register_client("zcode", config_path=native)

    assert path == native
    assert json.loads(native.read_text(encoding="utf-8"))["mcp"]["servers"]


def test_zcode_refuses_to_touch_unparseable_config(tmp_path):
    config = tmp_path / "config.json"
    config.write_text("{ not json", encoding="utf-8")

    with pytest.raises(registration.McpRegistrationError) as raised:
        registration.register_client("zcode", config_path=config)

    assert raised.value.key == "error.mcpConfigUnreadable"
    assert config.read_text(encoding="utf-8") == "{ not json"


def test_register_opencode_uses_local_mcp_entries(tmp_path):
    config = tmp_path / "opencode.json"
    config.write_text(
        json.dumps({"model": "anthropic/claude-sonnet-4-5"}), encoding="utf-8"
    )

    registration.register_client("opencode", config_path=config)

    payload = json.loads(config.read_text(encoding="utf-8"))
    entry = payload["mcp"]["me-them-recorder"]
    assert entry["type"] == "local"
    assert entry["command"][0] == sys.executable
    assert entry["command"][1].endswith("stdio.py")
    assert entry["enabled"] is True
    assert payload["model"] == "anthropic/claude-sonnet-4-5"  # neighbors preserved


def test_disconnect_opencode_removes_only_our_entry(tmp_path):
    config = tmp_path / "opencode.json"
    config.write_text(
        json.dumps(
            {
                "mcp": {
                    "other": {"type": "remote", "url": "https://x.example"},
                }
            }
        ),
        encoding="utf-8",
    )

    registration.register_client("opencode", config_path=config)
    registration.disconnect_client("opencode", config_path=config)

    payload = json.loads(config.read_text(encoding="utf-8"))
    assert "other" in payload["mcp"]
    assert "me-them-recorder" not in payload["mcp"]


def test_register_codex_writes_valid_toml_table(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text(
        'model = "gpt-5-codex"\n\n[mcp_servers.other]\ncommand = "uvx"\nargs = ["srv"]\n',
        encoding="utf-8",
    )

    registration.register_client("codex", config_path=config)

    import tomllib

    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert data["model"] == "gpt-5-codex"
    entry = data["mcp_servers"]["me-them-recorder"]
    assert entry["command"] == sys.executable
    assert entry["args"][0].endswith("stdio.py")
    assert data["mcp_servers"]["other"] == {"command": "uvx", "args": ["srv"]}


def test_register_codex_updates_existing_table_in_place(tmp_path):
    import tomllib

    config = tmp_path / "config.toml"
    registration.register_client("codex", config_path=config)
    before = config.read_text(encoding="utf-8")

    registration.register_client("codex", config_path=config)  # refresh, not duplicate

    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert list(data["mcp_servers"]) == ["me-them-recorder"]
    assert config.read_text(encoding="utf-8").count("[mcp_servers.me-them-recorder]") == 1
    assert "[mcp_servers.me-them-recorder]" in before


def test_disconnect_codex_removes_table_and_keeps_neighbors(tmp_path):
    import tomllib

    config = tmp_path / "config.toml"
    registration.register_client("codex", config_path=config)

    registration.disconnect_client("codex", config_path=config)

    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert "mcp_servers" not in data or "me-them-recorder" not in data["mcp_servers"]
    registration.disconnect_client("codex", config_path=config)  # idempotent


def test_codex_refuses_to_touch_unparseable_toml(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text("this is = not toml [", encoding="utf-8")

    with pytest.raises(registration.McpRegistrationError) as raised:
        registration.register_client("codex", config_path=config)

    assert raised.value.key == "error.mcpConfigUnreadable"
    assert config.read_text(encoding="utf-8") == "this is = not toml ["
