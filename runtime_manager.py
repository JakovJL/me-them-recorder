"""Download, validate, and install the optional frozen local-ML runtime.

Development runs keep using the normal Python environment.  Frozen builds
delegate Torch/WhisperX/pyannote work to a separately packaged worker so the
main installer stays small and normal application updates do not repeatedly
ship several gigabytes of CUDA libraries.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Callable
from urllib.error import HTTPError, URLError

import updater
from config import (
    IS_FROZEN,
    LOCAL_RUNTIME_ASSET,
    LOCAL_RUNTIME_ESTIMATED_DISK_BYTES,
    LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES,
    LOCAL_RUNTIME_RELEASE_TAG,
    LOCAL_RUNTIME_VERSION,
    RUNTIME_DIR,
    RUNTIME_DOWNLOADS_DIR,
    UPDATE_REPOSITORY,
)

RUNTIME_PROTOCOL_VERSION = 1
RUNTIME_MANIFEST = "runtime-manifest.json"
RUNTIME_WORKER_EXE = "MeThemLocalRuntime.exe"
RUNTIME_RELEASE_URL = (
    f"https://api.github.com/repos/{UPDATE_REPOSITORY}/releases/tags/"
    f"{LOCAL_RUNTIME_RELEASE_TAG}"
)
MAX_RUNTIME_RELEASE_JSON_BYTES = 2 * 1024 * 1024


class LocalRuntimeError(updater.UpdateError):
    """Runtime setup failure with a stable frontend localization key."""


class RuntimeCancelled(LocalRuntimeError):
    def __init__(self) -> None:
        super().__init__("error.localRuntimeCancelled")


@dataclass(frozen=True)
class RuntimeRelease:
    download_url: str
    size: int
    sha256: str
    filename: str = LOCAL_RUNTIME_ASSET


def runtime_path(directory: Path = RUNTIME_DIR) -> Path:
    return directory / LOCAL_RUNTIME_VERSION


def worker_path(directory: Path = RUNTIME_DIR) -> Path:
    return runtime_path(directory) / RUNTIME_WORKER_EXE


def use_external_runtime() -> bool:
    """Return whether this process must delegate local inference."""
    return IS_FROZEN and os.environ.get("ME_THEM_RUNTIME_WORKER") != "1"


def _safe_member_path(name: str) -> PurePosixPath:
    value = PurePosixPath(name.replace("\\", "/"))
    if (
        value.is_absolute()
        or not value.parts
        or ".." in value.parts
        or any(":" in part for part in value.parts)
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidArchive", name)
    if value.parts[0] != LOCAL_RUNTIME_VERSION:
        raise LocalRuntimeError("error.localRuntimeInvalidArchive", name)
    return value


def _load_manifest(root: Path) -> dict | None:
    path = root / RUNTIME_MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("runtime_version") != LOCAL_RUNTIME_VERSION:
        return None
    if data.get("protocol_version") != RUNTIME_PROTOCOL_VERSION:
        return None
    files = data.get("files")
    if not isinstance(files, list):
        return None
    return data


def validate_runtime(directory: Path = RUNTIME_DIR) -> bool:
    """Size-validate every immutable file listed by the runtime manifest."""
    root = runtime_path(directory)
    manifest = _load_manifest(root)
    if manifest is None:
        return False
    seen_worker = False
    for item in manifest["files"]:
        if not isinstance(item, dict):
            return False
        name = item.get("path")
        size = item.get("size")
        if not isinstance(name, str) or not isinstance(size, int) or size < 0:
            return False
        relative = PurePosixPath(name.replace("\\", "/"))
        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or any(":" in part for part in relative.parts)
        ):
            return False
        file_path = root.joinpath(*relative.parts)
        try:
            if not file_path.is_file() or file_path.stat().st_size != size:
                return False
        except OSError:
            return False
        if relative.as_posix() == RUNTIME_WORKER_EXE:
            seen_worker = True
    return seen_worker


def runtime_snapshot(directory: Path = RUNTIME_DIR) -> dict:
    installed = validate_runtime(directory)
    return {
        "version": LOCAL_RUNTIME_VERSION,
        "installed": installed,
        "download_bytes": LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES,
        "disk_bytes": LOCAL_RUNTIME_ESTIMATED_DISK_BYTES,
    }


def fetch_runtime_release() -> RuntimeRelease:
    """Resolve the immutable runtime asset and its GitHub SHA-256 digest."""
    try:
        with updater._open(updater._request(RUNTIME_RELEASE_URL), timeout=15.0) as response:
            raw = updater._read_limited(response, MAX_RUNTIME_RELEASE_JSON_BYTES)
        release = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        key = "error.localRuntimeUnavailable"
        raise LocalRuntimeError(key, f"GitHub HTTP {exc.code}") from exc
    except (URLError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalRuntimeError("error.localRuntimeConnection", str(exc)) from exc
    if not isinstance(release, dict) or release.get("draft"):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    asset = updater._asset_by_name(assets, LOCAL_RUNTIME_ASSET)
    checksum = updater._asset_by_name(assets, "LOCAL_RUNTIME_SHA256SUMS.txt")
    if asset is None:
        raise LocalRuntimeError("error.localRuntimeUnavailable")
    download_url = str(asset.get("browser_download_url") or "")
    size = asset.get("size")
    if not download_url.startswith("https://") or not isinstance(size, int) or size <= 0:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    sha256 = updater._asset_digest(asset)
    if not sha256:
        try:
            sha256 = updater._checksum_from_asset(checksum, LOCAL_RUNTIME_ASSET)
        except updater.UpdateError as exc:
            raise LocalRuntimeError("error.localRuntimeConnection", exc.detail) from exc
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise LocalRuntimeError("error.localRuntimeMissingChecksum")
    return RuntimeRelease(download_url=download_url, size=size, sha256=sha256)


def _extract_runtime(
    archive: Path,
    cancel: Event,
    progress: Callable[[int, int], None] | None,
    directory: Path,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    staging = directory / f".{LOCAL_RUNTIME_VERSION}.installing"
    target = runtime_path(directory)
    backup = directory / f".{LOCAL_RUNTIME_VERSION}.previous"
    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)
    staging.mkdir(parents=True)
    try:
        import zstandard

        total = LOCAL_RUNTIME_ESTIMATED_DISK_BYTES
        try:
            free = shutil.disk_usage(directory).free
        except OSError:
            free = total
        if free < total:
            raise LocalRuntimeError("error.localRuntimeNoSpace")
        with archive.open("rb") as compressed:
            reader = zstandard.ZstdDecompressor().stream_reader(compressed)
            with reader, tarfile.open(fileobj=reader, mode="r|") as bundle:
                members = bundle
                done = 0
                for member in members:
                    if cancel.is_set():
                        raise RuntimeCancelled()
                    relative = _safe_member_path(member.name)
                    if member.issym() or member.islnk() or member.isdev():
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    destination = staging.joinpath(*relative.parts[1:])
                    if member.isdir():
                        destination.mkdir(parents=True, exist_ok=True)
                        continue
                    if not member.isfile():
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    source = bundle.extractfile(member)
                    if source is None:
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    with source, destination.open("wb") as handle:
                        while chunk := source.read(updater.DOWNLOAD_CHUNK_BYTES):
                            if cancel.is_set():
                                raise RuntimeCancelled()
                            handle.write(chunk)
                            done += len(chunk)
                            if progress:
                                progress(done, total)
        if not validate_runtime_at(staging):
            raise LocalRuntimeError("error.localRuntimeValidationFailed")
        if target.exists():
            target.replace(backup)
        try:
            staging.replace(target)
        except Exception:
            if backup.exists() and not target.exists():
                backup.replace(target)
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return target
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise


def validate_runtime_at(root: Path) -> bool:
    """Validate a version directory directly (used before atomic install)."""
    manifest = _load_manifest(root)
    if manifest is None:
        return False
    if not (root / RUNTIME_WORKER_EXE).is_file():
        return False
    for item in manifest["files"]:
        if not isinstance(item, dict):
            return False
        name, size = item.get("path"), item.get("size")
        if not isinstance(name, str) or not isinstance(size, int) or size < 0:
            return False
        relative = PurePosixPath(name.replace("\\", "/"))
        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or any(":" in part for part in relative.parts)
        ):
            return False
        try:
            path = root.joinpath(*relative.parts)
            if not path.is_file() or path.stat().st_size != size:
                return False
        except OSError:
            return False
    return True


def install_runtime(
    cancel: Event,
    progress: Callable[[str, int, int], None] | None = None,
    *,
    directory: Path = RUNTIME_DIR,
    downloads: Path = RUNTIME_DOWNLOADS_DIR,
) -> Path:
    """Download, verify, and atomically install the optional runtime."""
    if validate_runtime(directory):
        return runtime_path(directory)
    release = fetch_runtime_release()
    try:
        archive = updater.download_release(
            release,
            cancel,
            (lambda done, total: progress("download", done, total)) if progress else None,
            downloads,
        )
    except updater.DownloadCancelled as exc:
        raise RuntimeCancelled() from exc
    except updater.UpdateError as exc:
        raise LocalRuntimeError(
            exc.message_key.replace("error.update", "error.localRuntime"),
            exc.detail,
        ) from exc
    installed = _extract_runtime(
        archive,
        cancel,
        (lambda done, total: progress("install", done, total)) if progress else None,
        directory,
    )
    archive.unlink(missing_ok=True)
    return installed
