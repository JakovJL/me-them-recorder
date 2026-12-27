"""Writable storage setup, migration for frozen releases, patient file moves."""
from __future__ import annotations

import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Callable, TypeVar

from config import DATA_DIR, ENV_FILE, IS_FROZEN, OUTPUT_DIR, SETTINGS_FILE

log = logging.getLogger(__name__)

_STATE_FILES = ("settings.json", ".env")
_OUTPUT_SUFFIXES = (".txt", ".json", ".md")
_PATIENCE = (0.01, 0.02, 0.05, 0.1, 0.2, 0.4)

_Result = TypeVar("_Result")


def patiently(move: Callable[[], _Result]) -> _Result:
    """Do a rename or a replace, outwaiting a short look into the file.

    Windows refuses to move or replace a file while anything has it open, and
    for a moment something often has: another part of the app, the MCP server,
    an antivirus scan of a file just written. That must not cost a save. A
    file that stays open raises ``PermissionError`` after under a second.
    """
    for pause in _PATIENCE:
        try:
            return move()
        except PermissionError:
            time.sleep(pause)
    return move()


def _legacy_candidates() -> list[Path]:
    values: list[Path] = []
    override = os.environ.get("ME_THEM_LEGACY_DATA_DIR", "").strip()
    if override:
        values.append(Path(override).expanduser())
    if IS_FROZEN:
        values.append(Path(sys.executable).resolve().parent)
        cwd = Path.cwd()
        if (cwd / "app.py").is_file():
            values.append(cwd)

    unique: list[Path] = []
    for value in values:
        try:
            resolved = value.resolve()
        except OSError:
            continue
        if resolved == DATA_DIR.resolve() or resolved in unique:
            continue
        unique.append(resolved)
    return unique


def migrate_legacy_state(
    source_dir: Path | None = None,
    destination: Path = DATA_DIR,
) -> list[Path]:
    """Copy legacy settings, tokens, and saved meeting files if missing.

    Large model caches and source WAV recordings are deliberately not copied
    during startup. Existing destination files always win, so upgrades cannot
    silently replace newer user data.
    """
    candidates = (
        [source_dir.resolve()]
        if source_dir is not None
        else _legacy_candidates()
    )
    migrated: list[Path] = []
    destination.mkdir(parents=True, exist_ok=True)
    for source in candidates:
        if not source.is_dir() or source == destination.resolve():
            continue
        for name in _STATE_FILES:
            old_path = source / name
            new_path = destination / name
            if not old_path.is_file() or new_path.exists():
                continue
            try:
                shutil.copy2(old_path, new_path)
                migrated.append(new_path)
            except OSError as exc:
                log.warning("legacy state migration failed for %s: %s", old_path, exc)

        old_output = source / "output"
        new_output = destination / "output"
        if old_output.is_dir():
            new_output.mkdir(parents=True, exist_ok=True)
            for old_path in old_output.iterdir():
                new_path = new_output / old_path.name
                if (
                    not old_path.is_file()
                    or not old_path.name.startswith("meeting_")
                    or not old_path.name.endswith(_OUTPUT_SUFFIXES)
                    or new_path.exists()
                ):
                    continue
                try:
                    shutil.copy2(old_path, new_path)
                    migrated.append(new_path)
                except OSError as exc:
                    log.warning(
                        "legacy meeting migration failed for %s: %s",
                        old_path,
                        exc,
                    )
    if migrated:
        log.info("migrated %d legacy user files to %s", len(migrated), destination)
    return migrated


def writable_paths() -> dict[str, Path]:
    """Expose stable writable locations for diagnostics and smoke tests."""
    return {
        "data": DATA_DIR,
        "settings": SETTINGS_FILE,
        "credentials": ENV_FILE,
        "output": OUTPUT_DIR,
    }
