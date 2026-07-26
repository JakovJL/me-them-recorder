from __future__ import annotations

import contextlib
import errno
import fnmatch
import json
import logging
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from config import MODELS_CACHE

log = logging.getLogger(__name__)

WHISPER_ALLOW_PATTERNS = [
    "config.json",
    "preprocessor_config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.*",
]

PYANNOTE_REPOS = (
    "pyannote/speaker-diarization-3.1",
    "pyannote/segmentation-3.0",
    "pyannote/wespeaker-voxceleb-resnet34-LM",
)


@dataclass(frozen=True)
class ModelInfo:
    id: str
    kind: str
    repo: str
    size_id: str
    approx_bytes: int
    speed: int
    accuracy: int
    desc_key: str
    name: str


MODEL_CATALOG: tuple[ModelInfo, ...] = (
    ModelInfo(
        id="whisper-small",
        kind="whisper",
        repo="Systran/faster-whisper-small",
        size_id="small",
        approx_bytes=480 * 1024**2,
        speed=3,
        accuracy=1,
        desc_key="settings.localModelsDescWhisperSmall",
        name="Whisper small",
    ),
    ModelInfo(
        id="whisper-medium",
        kind="whisper",
        repo="Systran/faster-whisper-medium",
        size_id="medium",
        approx_bytes=int(1.5 * 1024**3),
        speed=2,
        accuracy=2,
        desc_key="settings.localModelsDescWhisperMedium",
        name="Whisper medium",
    ),
    ModelInfo(
        id="whisper-large-v3",
        kind="whisper",
        repo="Systran/faster-whisper-large-v3",
        size_id="large-v3",
        approx_bytes=int(3.1 * 1024**3),
        speed=1,
        accuracy=3,
        desc_key="settings.localModelsDescWhisperLarge",
        name="Whisper large-v3",
    ),
    ModelInfo(
        id="pyannote-3.1",
        kind="pyannote",
        repo="pyannote/speaker-diarization-3.1",
        size_id="",
        approx_bytes=200 * 1024**2,
        speed=0,
        accuracy=0,
        desc_key="settings.localModelsDescPyannote",
        name="pyannote 3.1",
    ),
)


def find_model(model_id: str) -> Optional[ModelInfo]:
    for info in MODEL_CATALOG:
        if info.id == model_id:
            return info
    return None


def whisper_cache_dir(cache: Path, size: str) -> Path:
    return cache / f"models--Systran--faster-whisper-{size}"


def pyannote_dirs(cache: Path) -> list[Path]:
    hub = cache / "hub"
    return [hub / f"models--{repo.replace('/', '--')}" for repo in PYANNOTE_REPOS]


def is_whisper_downloaded(size: str, cache: Path = MODELS_CACHE) -> bool:
    snapshots = whisper_cache_dir(cache, size) / "snapshots"
    return any(snapshots.glob("*/model.bin"))


def is_pyannote_downloaded(cache: Path = MODELS_CACHE) -> bool:
    return all(any(path.glob("snapshots/*")) for path in pyannote_dirs(cache))


def dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file() and not entry.is_symlink():
            try:
                total += entry.stat().st_size
            except OSError:
                pass
    return total


def _model_state(info: ModelInfo, cache: Path) -> dict:
    if info.kind == "whisper":
        downloaded = is_whisper_downloaded(info.size_id, cache)
        disk = dir_bytes(whisper_cache_dir(cache, info.size_id))
    else:
        downloaded = is_pyannote_downloaded(cache)
        disk = sum(dir_bytes(path) for path in pyannote_dirs(cache))
    state = asdict(info)
    state["downloaded"] = downloaded
    state["disk_bytes"] = disk
    return state


def scan_models(cache: Path = MODELS_CACHE) -> dict:
    return {
        "models": [_model_state(info, cache) for info in MODEL_CATALOG],
        "total_bytes": dir_bytes(cache),
        "cache_path": str(cache),
    }


import shutil


class ModelError(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


def delete_model(model_id: str, active_whisper: str, cache: Path = MODELS_CACHE) -> int:
    info = find_model(model_id)
    if info is None:
        raise ModelError("not_found", model_id)
    if info.kind == "whisper":
        if info.size_id == active_whisper:
            raise ModelError("active", model_id)
        target = whisper_cache_dir(cache, info.size_id)
        freed = dir_bytes(target)
        if target.exists():
            shutil.rmtree(target)
        from transcribe import engine_pool

        engine_pool.clear_engine_cache()
        return freed
    freed = 0
    for path in pyannote_dirs(cache):
        freed += dir_bytes(path)
        if path.exists():
            shutil.rmtree(path)
    import diarize.pyannote_diar as pyannote_diar

    pyannote_diar._CACHE = None
    return freed


def clear_all_models(active_whisper: str, cache: Path = MODELS_CACHE) -> int:
    freed = 0
    for info in MODEL_CATALOG:
        if info.kind == "whisper" and info.size_id == active_whisper:
            continue
        try:
            freed += delete_model(info.id, active_whisper=active_whisper, cache=cache)
        except ModelError:
            pass
    return freed


HF_ENDPOINT = "https://huggingface.co"
DOWNLOAD_CHUNK = 1024 * 1024
PROGRESS_INTERVAL = 0.25


@contextlib.contextmanager
def offline_hf():
    import huggingface_hub

    saved_sd = huggingface_hub.snapshot_download
    saved_dl = huggingface_hub.hf_hub_download

    def _offline_snapshot(*args, **kwargs):
        kwargs["local_files_only"] = True
        return saved_sd(*args, **kwargs)

    def _offline_download(*args, **kwargs):
        kwargs["local_files_only"] = True
        return saved_dl(*args, **kwargs)

    huggingface_hub.snapshot_download = _offline_snapshot
    huggingface_hub.hf_hub_download = _offline_download
    try:
        yield
    finally:
        huggingface_hub.snapshot_download = saved_sd
        huggingface_hub.hf_hub_download = saved_dl


def _map_download_error(exc: Exception) -> ModelError:
    if isinstance(exc, ModelError):
        return exc
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (
        errno.ENOSPC,
        errno.EDQUOT,
    ):
        return ModelError("disk_full", str(exc))
    if isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == 401:
            return ModelError("no_token", str(exc))
        if status == 403:
            return ModelError("gated", str(exc))
        return ModelError("network", str(exc))
    if isinstance(
        exc,
        (requests.exceptions.ConnectionError, requests.exceptions.Timeout),
    ):
        return ModelError("network", str(exc))
    return ModelError("failed", f"{type(exc).__name__}: {exc}")


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _check_cancel(cancel: Optional[threading.Event]) -> None:
    if cancel is not None and cancel.is_set():
        raise ModelError("cancelled")


def _repo_cache_dir(cache: Path, repo: str, kind: str) -> Path:
    base = cache if kind == "whisper" else cache / "hub"
    return base / f"models--{repo.replace('/', '--')}"


def _fetch_commit(repo: str, token: str) -> str:
    response = requests.get(
        f"{HF_ENDPOINT}/api/models/{repo}/revision/main",
        headers=_auth_headers(token),
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["sha"]


def _fetch_tree(repo: str, token: str, allow_patterns: Optional[list[str]]) -> list[tuple[str, int]]:
    url = f"{HF_ENDPOINT}/api/models/{repo}/tree/main"
    headers = _auth_headers(token)
    files: list[tuple[str, int]] = []
    params: dict = {"recursive": "true"}
    while url:
        response = requests.get(url, headers=headers, params=params or None, timeout=30)
        response.raise_for_status()
        for entry in response.json():
            if entry.get("type") != "file":
                continue
            path = entry.get("path") or entry.get("rfilename")
            if not path:
                continue
            if allow_patterns and not any(
                fnmatch.fnmatch(path, pat) for pat in allow_patterns
            ):
                continue
            files.append((path, int(entry.get("size") or 0)))
        link = response.headers.get("Link", "")
        url = ""
        params = {}
        for part in link.split(","):
            if 'rel="next"' in part:
                url = part.split(";")[0].strip().strip("<>")
    return files


def _download_file(
    repo: str,
    path: str,
    dest: Path,
    token: str,
    progress: Optional[Callable[[int, int], None]],
    cancel: Optional[threading.Event],
    base_done: int,
    base_total: int,
    started: float,
    last_emit: list,
) -> int:
    _check_cancel(cancel)
    url = f"{HF_ENDPOINT}/{repo}/resolve/main/{path}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    size = 0
    with requests.get(url, headers=_auth_headers(token), stream=True, timeout=60) as response:
        response.raise_for_status()
        total = int(response.headers.get("Content-Length") or 0)
        with open(tmp, "wb") as out:
            for chunk in response.iter_content(chunk_size=DOWNLOAD_CHUNK):
                _check_cancel(cancel)
                if not chunk:
                    continue
                out.write(chunk)
                size += len(chunk)
                now = time.monotonic()
                if progress is not None and (total == 0 or now - last_emit[0] >= PROGRESS_INTERVAL):
                    last_emit[0] = now
                    progress(base_done + size, base_total + total)
    tmp.replace(dest)
    if progress is not None:
        progress(base_done + size, base_total + total)
    return size


def _download_repo(
    repo: str,
    kind: str,
    cache: Path,
    token: str,
    progress: Optional[Callable[[int, int], None]],
    cancel: Optional[threading.Event],
    base_done: int,
    base_total: int,
) -> tuple[int, int]:
    commit = _fetch_commit(repo, token)
    files = _fetch_tree(repo, token, WHISPER_ALLOW_PATTERNS if kind == "whisper" else None)
    if not files:
        raise ModelError("failed", f"empty file list for {repo}")
    repo_cache = _repo_cache_dir(cache, repo, kind)
    snapshot_dir = repo_cache / "snapshots" / commit
    for old in list((repo_cache / "snapshots").glob("*")) if (repo_cache / "snapshots").exists() else []:
        if old != snapshot_dir and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    last_emit = [0.0]
    repo_total = sum(size for _, size in files)
    done = 0
    for path, _size in files:
        done += _download_file(
            repo, path, snapshot_dir / path, token, progress, cancel,
            base_done + done, base_total + repo_total, started, last_emit,
        )
    refs = repo_cache / "refs"
    refs.mkdir(parents=True, exist_ok=True)
    (refs / "main").write_text(commit, encoding="utf-8")
    return done, repo_total


def download_model(
    model_id: str,
    token: str = "",
    cache: Path = MODELS_CACHE,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
) -> None:
    info = find_model(model_id)
    if info is None:
        raise ModelError("not_found", model_id)
    if info.kind == "pyannote" and not token:
        raise ModelError("no_token")
    base_done = 0
    base_total = 0
    try:
        if info.kind == "whisper":
            done, total = _download_repo(
                info.repo, "whisper", cache, token, progress, cancel, base_done, base_total
            )
            base_done += done
            base_total += total
        else:
            for repo in PYANNOTE_REPOS:
                _check_cancel(cancel)
                done, total = _download_repo(
                    repo, "pyannote", cache, token, progress, cancel, base_done, base_total
                )
                base_done += done
                base_total += total
        if progress is not None:
            progress(base_done, base_total)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, ModelError) and exc.reason == "cancelled":
            for repo in [info.repo] if info.kind == "whisper" else list(PYANNOTE_REPOS):
                repo_cache = _repo_cache_dir(cache, repo, info.kind)
                if repo_cache.exists():
                    shutil.rmtree(repo_cache, ignore_errors=True)
        raise _map_download_error(exc) from exc
