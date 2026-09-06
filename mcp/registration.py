"""Register the MCP server entry into AI-assistant client config files.

Read-modify-write with a sibling ``.bak`` backup; an unreadable config is
never overwritten. Only stdio servers are registered: the assistant client
spawns our executable itself, so no ports are opened and no daemon runs.
All failures raise :class:`McpRegistrationError` carrying a locale-agnostic
i18n key — the backend never formats user-facing text.

Supported clients and config shapes:

- ``claude`` — JSON ``%APPDATA%/Claude/claude_desktop_config.json``, key ``mcpServers``
- ``cursor`` — JSON ``~/.cursor/mcp.json``, key ``mcpServers``
- ``zcode``  — JSON ``~/.zcode/cli/config.json``, key ``mcp`` → ``servers`` with
  ``{command, args, env}`` entries (ZCode's native user config; its documented
  ``~/.agents/mcp.json`` fallback is only loaded when ``.zcode`` defines no
  servers, so our legacy entry there is cleaned up on connect/disconnect)
- ``opencode`` — JSON ``~/.config/opencode/opencode.json``, key ``mcp`` with
  ``{type: "local", command: [...], enabled: true}`` entries
- ``codex``  — TOML ``~/.codex/config.toml``, table ``[mcp_servers.<key>]``
  with ``command``/``args``; TOML is rewritten with a parse-verify + rollback
  from the backup so a failed write can never leave a broken config
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tomllib
from pathlib import Path

SERVER_KEY = "me-them-recorder"
KNOWN_CLIENTS = ("claude", "cursor", "zcode", "opencode", "codex")
_CLIENT_LABELS = {
    "claude": "Claude Desktop",
    "cursor": "Cursor",
    "zcode": "ZCode",
    "opencode": "OpenCode",
    "codex": "Codex",
}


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


def zcode_config_path() -> Path:
    """ZCode's native user-scope config (the file the ZCode UI itself edits)."""
    return Path.home() / ".zcode" / "cli" / "config.json"


def zcode_legacy_agents_path() -> Path:
    """Legacy ``.agents`` compatibility file; kept clean so the fallback
    can never re-register a stale copy of our server."""
    return Path.home() / ".agents" / "mcp.json"


def opencode_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base) / "opencode" / "opencode.json"


def codex_config_path() -> Path:
    return Path.home() / ".codex" / "config.toml"


def server_command() -> list[str]:
    """Command the assistant client should spawn (stdio transport).

    In source/dev mode we must not record the GUI's ``pythonw.exe`` (it has
    no console stdio, so the server would die at spawn with "connection
    closed"), and ``python -m mcp`` only works from the app root — clients
    spawn from their own cwd. So: force the console interpreter that lives
    next to the recorded one and run the path-independent launcher script
    ``mcp/stdio.py``. Frozen mode stays a single sibling exe.
    """
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve().parent / "MeThemRecorder-mcp.exe"
        return [str(exe)]
    interpreter = Path(sys.executable)
    if interpreter.name.lower() == "pythonw.exe":
        console = interpreter.with_name("python.exe")
        if console.is_file():
            interpreter = console
    launcher = Path(__file__).resolve().parent / "stdio.py"
    return [str(interpreter), str(launcher)]


def _server_entry() -> dict:
    parts = server_command()
    entry: dict = {"command": parts[0]}
    if len(parts) > 1:
        entry["args"] = parts[1:]
    return entry


def _opencode_entry() -> dict:
    parts = server_command()
    entry: dict = {"type": "local", "command": parts, "enabled": True}
    return entry


def _zcode_entry() -> dict:
    """Entry shape documented by ZCode: ``{command, args?, env}``."""
    parts = server_command()
    entry: dict = {"command": parts[0], "env": {}}
    if len(parts) > 1:
        entry["args"] = parts[1:]
    return entry


def _zcode_servers(payload: dict, client: str) -> dict:
    """The ``mcp.servers`` dict inside a ZCode native config, created if absent."""
    label = _CLIENT_LABELS[client]
    mcp = payload.get("mcp")
    if mcp is None:
        mcp = {}
        payload["mcp"] = mcp
    if not isinstance(mcp, dict):
        raise McpRegistrationError("error.mcpConfigUnreadable", client=label)
    servers = mcp.get("servers")
    if servers is None:
        servers = {}
        mcp["servers"] = servers
    if not isinstance(servers, dict):
        raise McpRegistrationError("error.mcpConfigUnreadable", client=label)
    return servers


def _drop_legacy_zcode_entry() -> None:
    """Best-effort removal of our entry from the ``.agents`` fallback file.

    The native ``.zcode`` config now owns registration. Because ZCode skips
    ``.agents`` only while ``.zcode`` defines any server, a leftover fallback
    entry would resurrect our server after a disconnect (and duplicate it for
    other generic ``.agents`` consumers). Failures here are non-fatal: the
    primary native config was already written successfully.
    """
    try:
        path = zcode_legacy_agents_path()
        payload = _load_config(path, "zcode")
        servers = payload.get("mcpServers")
        if isinstance(servers, dict) and SERVER_KEY in servers:
            del servers[SERVER_KEY]
            _write_json_config(path, payload, "zcode")
    except (McpRegistrationError, OSError):
        pass


def manual_json() -> str:
    """The exact JSON a user can paste into a Claude-style client config."""
    return json.dumps(
        {"mcpServers": {SERVER_KEY: _server_entry()}}, ensure_ascii=False, indent=2
    )


def _client_path(client: str, config_path: Path | None) -> Path:
    if client not in KNOWN_CLIENTS:
        raise McpRegistrationError("error.mcpUnknownClient")
    if config_path is not None:
        return config_path
    resolvers = {
        "claude": claude_config_path,
        "cursor": cursor_config_path,
        "zcode": zcode_config_path,
        "opencode": opencode_config_path,
        "codex": codex_config_path,
    }
    return resolvers[client]()


def _write_json_config(path: Path, payload: dict, client: str) -> None:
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


# --------------------------------------------------------------------------
# TOML (Codex). Python's stdlib has tomllib (read-only) but no writer, so we
# rewrite only our own table with a block-based text edit, then re-parse the
# whole file to prove it is still valid; any failure restores the backup.
# --------------------------------------------------------------------------

def _format_toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _format_toml_inline_array(items: list[str]) -> str:
    return "[" + ", ".join(_format_toml_value(item) for item in items) + "]"


def _render_mcp_server_table(server_key: str, entry: dict) -> str:
    lines = [f"[mcp_servers.{server_key}]"]
    for key, value in entry.items():
        if isinstance(value, list):
            lines.append(f"{key} = {_format_toml_inline_array([str(v) for v in value])}")
        else:
            lines.append(f"{key} = {_format_toml_value(value)}")
    return "\n".join(lines) + "\n"


def _rewrite_toml_table(
    text: str, server_key: str, table_text: str, client: str
) -> str:
    """Replace our own ``[mcp_servers.<key>]`` block in-place, others untouched."""
    header = f"[mcp_servers.{server_key}]"
    lines = text.splitlines(keepends=True)
    start: int | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped == header or stripped.startswith(header + " "):
            start = index
            break
    if start is not None:
        end = len(lines)
        for index in range(start + 1, len(lines)):
            if lines[index].lstrip().startswith("["):
                end = index
                break
        lines[start:end] = [table_text]
        return "".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    if text.strip():
        text += "\n"
    return text + table_text


def _write_toml_config(path: Path, entry: dict, client: str) -> None:
    label = _CLIENT_LABELS[client]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            original_text = path.read_text(encoding="utf-8") if path.is_file() else ""
        except UnicodeError as exc:
            raise McpRegistrationError("error.mcpConfigUnreadable", client=label) from exc
        if path.is_file():
            try:
                tomllib.loads(original_text)  # refuse to touch a file we can't parse
            except tomllib.TOMLDecodeError as exc:
                raise McpRegistrationError("error.mcpConfigUnreadable", client=label) from exc
        backup = path.with_name(path.name + ".bak")
        updated = _rewrite_toml_table(
            original_text, SERVER_KEY, _render_mcp_server_table(SERVER_KEY, entry), client
        )
        try:
            tomllib.loads(updated)  # verify the rewrite parses before touching disk
        except tomllib.TOMLDecodeError as exc:
            raise McpRegistrationError("error.mcpConfigWriteFailed", client=label) from exc
        if path.is_file():
            shutil.copy2(path, backup)
        temp_path = path.with_name(path.name + ".tmp")
        temp_path.write_text(updated, encoding="utf-8")
        os.replace(temp_path, path)
        try:
            tomllib.loads(path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeError) as exc:
            shutil.copy2(backup, path)  # rollback on the improbable race
            raise McpRegistrationError("error.mcpConfigWriteFailed", client=label) from exc
    except McpRegistrationError:
        raise
    except OSError as exc:
        raise McpRegistrationError("error.mcpConfigWriteFailed", client=label) from exc


def register_client(client: str, config_path: Path | None = None) -> Path:
    """Add/refresh our server entry, preserving everything else."""
    path = _client_path(client, config_path)
    if client == "codex":
        _write_toml_config(path, _server_entry(), client)
        return path
    payload = _load_config(path, client)
    if client == "zcode":
        servers = _zcode_servers(payload, client)
        servers[SERVER_KEY] = _zcode_entry()
        _write_json_config(path, payload, client)
        _drop_legacy_zcode_entry()
        return path
    if client == "opencode":
        servers = payload.get("mcp")
        if servers is None:
            servers = {}
        if not isinstance(servers, dict):
            raise McpRegistrationError(
                "error.mcpConfigUnreadable", client=_CLIENT_LABELS[client]
            )
        servers[SERVER_KEY] = _opencode_entry()
        payload["mcp"] = servers
    else:
        servers = payload.get("mcpServers")
        if servers is None:
            servers = {}
        if not isinstance(servers, dict):
            raise McpRegistrationError(
                "error.mcpConfigUnreadable", client=_CLIENT_LABELS[client]
            )
        servers[SERVER_KEY] = _server_entry()
        payload["mcpServers"] = servers
    _write_json_config(path, payload, client)
    return path


def disconnect_client(client: str, config_path: Path | None = None) -> Path:
    """Remove only our entry; a missing file or entry is not an error."""
    path = _client_path(client, config_path)
    if client == "codex":
        _disconnect_codex(path)
        return path
    payload = _load_config(path, client)
    if client == "zcode":
        mcp = payload.get("mcp")
        servers = mcp.get("servers") if isinstance(mcp, dict) else None
        if isinstance(servers, dict) and SERVER_KEY in servers:
            del servers[SERVER_KEY]
            _write_json_config(path, payload, client)
        _drop_legacy_zcode_entry()
        return path
    container_key = "mcp" if client == "opencode" else "mcpServers"
    servers = payload.get(container_key)
    if isinstance(servers, dict) and SERVER_KEY in servers:
        del servers[SERVER_KEY]
        _write_json_config(path, payload, client)
    return path


def _disconnect_codex(path: Path) -> None:
    if not path.is_file():
        return
    label = _CLIENT_LABELS["codex"]
    try:
        text = path.read_text(encoding="utf-8")
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise McpRegistrationError("error.mcpConfigUnreadable", client=label) from exc
    except UnicodeError as exc:
        raise McpRegistrationError("error.mcpConfigUnreadable", client=label) from exc
    except OSError as exc:
        raise McpRegistrationError("error.mcpConfigWriteFailed", client=label) from exc
    servers = data.get("mcp_servers")
    if not (isinstance(servers, dict) and SERVER_KEY in servers):
        return  # nothing of ours to remove
    try:
        updated = _rewrite_toml_table(text, SERVER_KEY, "", "codex")
        tomllib.loads(updated)
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
        temp_path = path.with_name(path.name + ".tmp")
        temp_path.write_text(updated, encoding="utf-8")
        os.replace(temp_path, path)
    except (OSError, tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise McpRegistrationError("error.mcpConfigWriteFailed", client=label) from exc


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


def _is_registered(client: str, path: Path) -> bool:
    try:
        if client == "codex":
            if not path.is_file():
                return False
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            servers = data.get("mcp_servers")
            return isinstance(servers, dict) and SERVER_KEY in servers
        payload = _load_config(path, client)
    except (McpRegistrationError, tomllib.TOMLDecodeError, OSError, UnicodeError):
        return False
    if client == "zcode":
        mcp = payload.get("mcp")
        servers = mcp.get("servers") if isinstance(mcp, dict) else None
        return isinstance(servers, dict) and SERVER_KEY in servers
    container_key = "mcp" if client == "opencode" else "mcpServers"
    servers = payload.get(container_key)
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
