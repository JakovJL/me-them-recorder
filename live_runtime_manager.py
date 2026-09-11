"""Install and validate the small native transcribe.cpp Live Runtime."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Callable
from urllib.parse import urlparse

import requests

from config import (
    LIVE_DOWNLOADS_DIR,
    LIVE_RUNTIME_DIR,
    LIVE_RUNTIME_VERSION,
    UPDATE_REPOSITORY,
)

LIVE_RUNTIME_PROTOCOL = 1
LIVE_RUNTIME_EXE = "MeThemLiveRuntime.exe"
LIVE_RUNTIME_MANIFEST = "runtime-manifest.json"
LIVE_RUNTIME_RELEASE_TAG = "live-runtime-v1"
LIVE_RUNTIME_ASSET = f"MeThemRecorder-LiveRuntime-{LIVE_RUNTIME_VERSION}.zip"
LIVE_RUNTIME_INDEX = f"MeThemRecorder-LiveRuntime-{LIVE_RUNTIME_VERSION}.index.json"
LIVE_RUNTIME_INDEX_URL = (
    f"https://github.com/{UPDATE_REPOSITORY}/releases/download/"
    f"{LIVE_RUNTIME_RELEASE_TAG}/{LIVE_RUNTIME_INDEX}"
)
MAX_INDEX_BYTES = 128 * 1024
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_INSTALLED_BYTES = 1024 * 1024 * 1024
MAX_FILES = 128


class LiveRuntimeError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def runtime_path(directory: Path = LIVE_RUNTIME_DIR) -> Path:
    return directory / LIVE_RUNTIME_VERSION


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(value: object) -> Path:
    raw = str(value or "")
    posix = PurePosixPath(raw)
    if (
        not raw
        or "\\" in raw
        or ":" in raw
        or posix.is_absolute()
        or any(part in {"", ".", ".."} for part in posix.parts)
    ):
        raise LiveRuntimeError("unsafe_archive", raw)
    return Path(*posix.parts)


def validate_install(path: Path) -> dict:
    manifest_path = path / LIVE_RUNTIME_MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise LiveRuntimeError("invalid_manifest", str(exc)) from exc
    if (
        manifest.get("runtime_version") != LIVE_RUNTIME_VERSION
        or manifest.get("protocol_version") != LIVE_RUNTIME_PROTOCOL
        or manifest.get("executable") != LIVE_RUNTIME_EXE
    ):
        raise LiveRuntimeError("incompatible", str(path))
    files = manifest.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        raise LiveRuntimeError("invalid_manifest", "files")
    for item in files:
        if not isinstance(item, dict):
            raise LiveRuntimeError("invalid_manifest", "file entry")
        relative = _safe_relative(item.get("path"))
        expected_size = item.get("size")
        expected_hash = item.get("sha256")
        if (
            not isinstance(expected_size, int)
            or expected_size < 0
            or not isinstance(expected_hash, str)
            or len(expected_hash) != 64
        ):
            raise LiveRuntimeError("invalid_manifest", str(relative))
        candidate = path / relative
        try:
            if candidate.stat().st_size != expected_size:
                raise LiveRuntimeError("size_mismatch", str(relative))
        except OSError as exc:
            raise LiveRuntimeError("missing_file", str(relative)) from exc
        if _sha256(candidate) != expected_hash.lower():
            raise LiveRuntimeError("checksum_mismatch", str(relative))
    executable = path / LIVE_RUNTIME_EXE
    if not executable.is_file():
        raise LiveRuntimeError("missing_file", LIVE_RUNTIME_EXE)
    return manifest


def executable_path(directory: Path = LIVE_RUNTIME_DIR) -> Path:
    path = runtime_path(directory)
    validate_install(path)
    return path / LIVE_RUNTIME_EXE


def snapshot(directory: Path = LIVE_RUNTIME_DIR) -> dict:
    path = runtime_path(directory)
    try:
        manifest = validate_install(path)
        return {
            "ready": True,
            "version": LIVE_RUNTIME_VERSION,
            "protocol_version": LIVE_RUNTIME_PROTOCOL,
            "path": str(path),
            "capabilities": list(manifest.get("capabilities", [])),
        }
    except LiveRuntimeError as exc:
        return {
            "ready": False,
            "version": LIVE_RUNTIME_VERSION,
            "protocol_version": LIVE_RUNTIME_PROTOCOL,
            "path": str(path),
            "capabilities": [],
            "error": exc.code,
        }


def supports_offline_context(directory: Path = LIVE_RUNTIME_DIR) -> bool:
    """Whether the installed runtime accepts the offline context_right field."""
    return "offline-context" in snapshot(directory).get("capabilities", [])


def supports_offline(directory: Path = LIVE_RUNTIME_DIR) -> bool:
    """Whether the installed runtime exposes the offline decode methods."""
    return "offline" in snapshot(directory).get("capabilities", [])


def _download(
    url: str,
    target: Path,
    expected_size: int,
    expected_hash: str,
    *,
    progress: Callable[[int, int], None] | None,
    cancel: Event | None,
) -> Path:
    if urlparse(url).scheme.lower() != "https":
        raise LiveRuntimeError("insecure_url", url)
    part = target.with_name(target.name + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    if existing > expected_size:
        part.unlink(missing_ok=True)
        existing = 0
    headers = {"Range": f"bytes={existing}-"} if existing else {}
    try:
        response = requests.get(
            url, headers=headers, stream=True, timeout=(15, 60), allow_redirects=True
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise LiveRuntimeError("network", str(exc)) from exc
    if urlparse(response.url).scheme.lower() != "https":
        response.close()
        raise LiveRuntimeError("insecure_redirect", response.url)
    if existing and response.status_code != 206:
        existing = 0
    done = existing
    mode = "ab" if existing else "wb"
    try:
        with response, part.open(mode) as destination:
            for chunk in response.iter_content(1024 * 1024):
                if cancel is not None and cancel.is_set():
                    raise LiveRuntimeError("cancelled")
                if not chunk:
                    continue
                destination.write(chunk)
                done += len(chunk)
                if done > expected_size:
                    raise LiveRuntimeError("size_mismatch")
                if progress is not None:
                    progress(done, expected_size)
            destination.flush()
            os.fsync(destination.fileno())
    except OSError as exc:
        raise LiveRuntimeError("disk_full", str(exc)) from exc
    if done != expected_size:
        raise LiveRuntimeError("size_mismatch")
    if _sha256(part) != expected_hash.lower():
        part.unlink(missing_ok=True)
        raise LiveRuntimeError("checksum_mismatch")
    part.replace(target)
    return target


def fetch_release_index(url: str = LIVE_RUNTIME_INDEX_URL) -> dict:
    if urlparse(url).scheme.lower() != "https":
        raise LiveRuntimeError("insecure_url", url)
    try:
        response = requests.get(url, timeout=(15, 30), allow_redirects=True)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise LiveRuntimeError("unavailable", str(exc)) from exc
    if urlparse(response.url).scheme.lower() != "https":
        raise LiveRuntimeError("insecure_redirect", response.url)
    if len(response.content) > MAX_INDEX_BYTES:
        raise LiveRuntimeError("invalid_index", "too large")
    try:
        value = response.json()
    except ValueError as exc:
        raise LiveRuntimeError("invalid_index", str(exc)) from exc
    if not isinstance(value, dict):
        raise LiveRuntimeError("invalid_index")
    return value


def install_archive(
    archive: Path,
    *,
    directory: Path = LIVE_RUNTIME_DIR,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="live-runtime-", dir=directory) as temp_name:
        temp = Path(temp_name)
        try:
            with zipfile.ZipFile(archive) as bundle:
                members = bundle.infolist()
                if len(members) > MAX_FILES:
                    raise LiveRuntimeError("unsafe_archive", "too many files")
                installed_bytes = sum(
                    member.file_size for member in members if not member.is_dir()
                )
                if installed_bytes > MAX_INSTALLED_BYTES:
                    raise LiveRuntimeError("unsafe_archive", "expanded archive too large")
                for member in members:
                    relative = _safe_relative(member.filename)
                    if member.is_dir():
                        (temp / relative).mkdir(parents=True, exist_ok=True)
                        continue
                    destination = temp / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(member) as source, destination.open("wb") as output:
                        shutil.copyfileobj(source, output)
        except (OSError, zipfile.BadZipFile) as exc:
            raise LiveRuntimeError("invalid_archive", str(exc)) from exc
        validate_install(temp)
        target = runtime_path(directory)
        backup = directory / (LIVE_RUNTIME_VERSION + ".old")
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            target.replace(backup)
        try:
            shutil.move(str(temp), str(target))
        except Exception:
            if backup.exists() and not target.exists():
                backup.replace(target)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        return target


def download_and_install(
    *,
    progress: Callable[[int, int], None] | None = None,
    cancel: Event | None = None,
    directory: Path = LIVE_RUNTIME_DIR,
    downloads: Path = LIVE_DOWNLOADS_DIR,
    index_url: str = LIVE_RUNTIME_INDEX_URL,
) -> Path:
    index = fetch_release_index(index_url)
    if (
        index.get("runtime_version") != LIVE_RUNTIME_VERSION
        or index.get("protocol_version") != LIVE_RUNTIME_PROTOCOL
    ):
        raise LiveRuntimeError("incompatible")
    url = index.get("url")
    size = index.get("size")
    sha256 = index.get("sha256")
    if (
        not isinstance(url, str)
        or not isinstance(size, int)
        or size <= 0
        or size > MAX_ARCHIVE_BYTES
        or not isinstance(sha256, str)
        or len(sha256) != 64
    ):
        raise LiveRuntimeError("invalid_index")
    downloads.mkdir(parents=True, exist_ok=True)
    archive = _download(
        url,
        downloads / LIVE_RUNTIME_ASSET,
        size,
        sha256,
        progress=progress,
        cancel=cancel,
    )
    try:
        return install_archive(archive, directory=directory)
    finally:
        # The verified ZIP is only staging input; retaining it would waste up to
        # hundreds of MiB and `_download` resumes from `.part`, not this file.
        archive.unlink(missing_ok=True)
