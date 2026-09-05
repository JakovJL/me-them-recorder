"""Register the MCP server entry into AI-assistant client config files.

Read-modify-write with a sibling ``.bak`` backup; an unreadable config is
never overwritten. Only stdio servers are registered: the assistant client
spawns our executable itself, so no ports are opened and no daemon runs.
All failures raise :class:`McpRegistrationError` carrying a locale-agnostic
i18n key — the backend never formats user-facing text.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SERVER_KEY = "me-them-recorder"
KNOWN_CLIENTS = ("claude", "cursor")
_CLIENT_LABELS = {"claude": "Claude Desktop", "cursor": "Cursor"}


class McpRegistrationError(RuntimeError):
    """Registration failure carrying an i18n key plus substitution params."""

    def __init__(self, key: str, **params: object) -> None:
        super().__init__(key)
        self.key = key
        self.params = params


def claude_config_path() -> Path:
    base = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
    return Path(base) / "Claude" / "claude_desktop_config.json"


def cursor_config_path() -> Path:
    return Path.home() / ".cursor" / "mcp.json"


def server_command() -> list[str]:
    """Command the assistant client should spawn (stdio transport)."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve().parent / "MeThemRecorder-mcp.exe"
        return [str(exe)]
    return [sys.executable, "-m", "mcp"]


def _server_entry() -> dict:
    parts = server_command()
    entry: dict = {"command": parts[0]}
    if len(parts) > 1:
        entry["args"] = parts[1:]
    return entry


def manual_json() -> str:
    """The exact JSON a user can paste into a client config by hand."""
    return json.dumps(
        {"mcpServers": {SERVER_KEY: _server_entry()}}, ensure_ascii=False, indent=2
    )


def _client_path(client: str, config_path: Path | None) -> Path:
    if client not in KNOWN_CLIENTS:
        raise McpRegistrationError("error.mcpUnknownClient")
    if config_path is not None:
        return config_path
    return claude_config_path() if client == "claude" else cursor_config_path()


def _load_config(path: Path, client: str) -> dict:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise McpRegistrationError(
            "error.mcpConfigUnreadable", client=_CLIENT_LABELS[client]
        ) from exc
    if not isinstance(value, dict):
        raise McpRegistrationError(
            "error.mcpConfigUnreadable", client=_CLIENT_LABELS[client]
        )
    return value


def _write_config(path: Path, payload: dict, client: str) -> None:
    # Backup, then write atomically (temp file + same-directory rename) so a
    # crash mid-write can never leave a truncated third-party config behind.
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        temp_path = path.with_name(path.name + ".tmp")
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temp_path, path)
    except OSError as exc:
        raise McpRegistrationError(
            "error.mcpConfigWriteFailed", client=_CLIENT_LABELS[client]
        ) from exc


def register_client(client: str, config_path: Path | None = None) -> Path:
    """Add/refresh our server entry, preserving everything else."""
    path = _client_path(client, config_path)
    payload = _load_config(path, client)
    servers = payload.get("mcpServers")
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        raise McpRegistrationError(
            "error.mcpConfigUnreadable", client=_CLIENT_LABELS[client]
        )
    servers[SERVER_KEY] = _server_entry()
    payload["mcpServers"] = servers
    _write_config(path, payload, client)
    return path


def disconnect_client(client: str, config_path: Path | None = None) -> Path:
    """Remove only our entry; a missing file or entry is not an error."""
    path = _client_path(client, config_path)
    payload = _load_config(path, client)
    servers = payload.get("mcpServers")
    if isinstance(servers, dict) and SERVER_KEY in servers:
        del servers[SERVER_KEY]
        _write_config(path, payload, client)
    return path


def _is_registered(client: str, path: Path) -> bool:
    try:
        payload = _load_config(path, client)
    except McpRegistrationError:
        return False
    servers = payload.get("mcpServers")
    return isinstance(servers, dict) and SERVER_KEY in servers


def clients_state(config_paths: dict[str, Path] | None = None) -> list[dict]:
    """Per-client registration status for the Settings UI."""
    config_paths = config_paths or {}
    state: list[dict] = []
    for client in KNOWN_CLIENTS:
        path = config_paths.get(client) or _client_path(client, None)
        state.append(
            {
                "id": client,
                "label": _CLIENT_LABELS[client],
                "config_path": str(path),
                "registered": _is_registered(client, path),
            }
        )
    return state
