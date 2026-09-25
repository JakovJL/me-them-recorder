from __future__ import annotations

import contextlib
import errno
import fnmatch
import json
import logging
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from config import IS_FROZEN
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

WHISPER_REQUIRED_FILES = (
    "config.json",
    "model.bin",
    "tokenizer.json",
)
COMPLETE_MARKER = ".me-them-complete.json"

PYANNOTE_REPOS = (
    "pyannote/speaker-diarization-3.1",
    "pyannote/segmentation-3.0",
    "pyannote/wespeaker-voxceleb-resnet34-LM",
)
# pyannote 4.0.7 aliases speaker-diarization-3.1 to the gated community-1
# pipeline (the classic 3.1 config is EOL on pyannote 4) and resolves the
# plda files from it, so the v4 stack needs that repo too. The requirement
# is gated on the installed pyannote major (see required_pyannote_repos):
# a v3 install (pyannote 3.x, no alias) must not be told to re-download a
# gated repo it never loads.
PYANNOTE_REPOS_V4 = PYANNOTE_REPOS + (
    "pyannote/speaker-diarization-community-1",
)


_STACK_MAJOR_CACHE: Optional[int] = None
_STACK_MAJOR_KEY: Optional[tuple] = None


def pyannote_stack_major() -> int:
    """Major pyannote version of the stack that will run diarization.

    Source runs load pyannote in-process, so the process metadata is right.
    A frozen app excludes pyannote — diarization then runs inside the Local
    Runtime, whose installed manifest records the dependency versions; the
    app process has no pyannote metadata of its own to probe.

    Frozen results are memoized per (runtime root, manifest mtime): a runtime
    install or device switch changes the key, so an in-session install is
    picked up instead of poisoning the managed download with a stale major.
    A missing runtime is never cached — it can appear at any moment.
    """
    global _STACK_MAJOR_CACHE, _STACK_MAJOR_KEY
    if not IS_FROZEN:
        if _STACK_MAJOR_CACHE is None:
            try:
                from importlib.metadata import version

                _STACK_MAJOR_CACHE = int(
                    version("pyannote.audio").split(".")[0]
                )
            except Exception:  # noqa: BLE001 - probing must never break the scan
                _STACK_MAJOR_CACHE = 3
        return _STACK_MAJOR_CACHE
    try:
        from runtime_manager import (
            RUNTIME_MANIFEST,
            active_runtime_path,
            _load_manifest,
        )

        root = active_runtime_path()
        if root is None:
            return 3
        manifest_path = root / RUNTIME_MANIFEST
        try:
            key = (str(root), manifest_path.stat().st_mtime_ns)
        except OSError:
            key = (str(root), 0)
        if _STACK_MAJOR_KEY == key and _STACK_MAJOR_CACHE is not None:
            return _STACK_MAJOR_CACHE
        manifest = _load_manifest(root, expected_version=root.name) or {}
        dep = str(manifest.get("dependencies", {}).get("pyannote.audio", ""))
        value = int(dep.split(".")[0])
    except Exception:  # noqa: BLE001 - probing must never break the scan
        return 3
    _STACK_MAJOR_KEY, _STACK_MAJOR_CACHE = key, value
    return value


def required_pyannote_repos() -> tuple:
    """Repos the installed pyannote stack actually needs."""
    return PYANNOTE_REPOS_V4 if pyannote_stack_major() >= 4 else PYANNOTE_REPOS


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
    # ISO 639-1 codes the model was trained on; None means all languages.
    # The frontend badges a model only when it declares exactly one.
    languages: tuple[str, ...] | None = None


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
        id="whisper-large-v3-turbo",
        kind="whisper",
        repo="mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        size_id="large-v3-turbo",
        approx_bytes=int(1.6 * 1024**3),
        speed=2,
        accuracy=3,
        desc_key="settings.localModelsDescWhisperTurbo",
        name="Whisper large-v3-turbo",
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
        # Display/download name kept for settings continuity; on the v4 stack
        # pyannote resolves it to the community-1 pipeline.
        repo="pyannote/speaker-diarization-community-1",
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
    for info in MODEL_CATALOG:
        if info.kind == "whisper" and info.size_id == size:
            return cache / f"models--{info.repo.replace('/', '--')}"
    raise ModelError("not_found", size)


def pyannote_dirs(cache: Path) -> list[Path]:
    hub = cache / "hub"
    return [
        hub / f"models--{repo.replace('/', '--')}"
        for repo in required_pyannote_repos()
    ]


def configure_model_cache_environment(cache: Path = MODELS_CACHE) -> None:
    """Point every local-model consumer at the app-owned writable cache.

    pyannote captures ``PYANNOTE_CACHE`` in default arguments while importing,
    so callers must invoke this before importing pyannote/WhisperX. Assigning
    (rather than setdefault) keeps the runtime and the model-management UI on
    the same cache even when the parent process has unrelated HF variables.
    """
    os.environ["HF_HOME"] = str(cache)
    os.environ["TORCH_HOME"] = str(cache / "torch")
    os.environ["PYANNOTE_CACHE"] = str(cache / "hub")


def _safe_commit(value: object) -> str:
    commit = str(value or "").strip()
    if (
        not commit
        or commit in {".", ".."}
        or "/" in commit
        or "\\" in commit
        or ":" in commit
    ):
        raise ModelError("failed", "unsafe repository revision")
    return commit


def _safe_repo_file(value: object) -> str:
    path = str(value or "")
    parsed = PurePosixPath(path)
    if (
        not path
        or "\\" in path
        or ":" in path
        or parsed.is_absolute()
        or any(part in {"", ".", ".."} for part in parsed.parts)
    ):
        raise ModelError("failed", f"unsafe repository path: {path!r}")
    return parsed.as_posix()


def _snapshot_dir(repo_cache: Path) -> Optional[Path]:
    ref = repo_cache / "refs" / "main"
    try:
        commit = _safe_commit(ref.read_text(encoding="utf-8"))
    except (OSError, ModelError):
        commit = ""
    if commit:
        snapshot = repo_cache / "snapshots" / commit
        if snapshot.is_dir():
            return snapshot
    snapshots = repo_cache / "snapshots"
    if not snapshots.is_dir():
        return None
    candidates = sorted(path for path in snapshots.iterdir() if path.is_dir())
    return candidates[-1] if candidates else None


def _completion_valid(repo_cache: Path) -> bool:
    marker = repo_cache / COMPLETE_MARKER
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    if payload.get("version") != 1:
        return False
    try:
        commit = _safe_commit(payload.get("commit"))
    except ModelError:
        return False
    snapshot = repo_cache / "snapshots" / commit
    files = payload.get("files")
    if not snapshot.is_dir() or not isinstance(files, list) or not files:
        return False
    for item in files:
        if not isinstance(item, dict):
            return False
        relative = item.get("path")
        expected = item.get("size")
        if not isinstance(relative, str) or not isinstance(expected, int):
            return False
        try:
            relative = _safe_repo_file(relative)
        except ModelError:
            return False
        path = snapshot / relative
        try:
            if not path.is_file() or path.stat().st_size != expected:
                return False
        except OSError:
            return False
    return True


def is_whisper_downloaded(size: str, cache: Path = MODELS_CACHE) -> bool:
    repo_cache = whisper_cache_dir(cache, size)
    marker = repo_cache / COMPLETE_MARKER
    if marker.exists() and not _completion_valid(repo_cache):
        return False
    snapshot = _snapshot_dir(repo_cache)
    if snapshot is None:
        return False
    if not all((snapshot / name).is_file() for name in WHISPER_REQUIRED_FILES):
        return False
    return any(path.is_file() for path in snapshot.glob("vocabulary.*"))


def is_pyannote_downloaded(cache: Path = MODELS_CACHE) -> bool:
    return all(_completion_valid(path) for path in pyannote_dirs(cache))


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
    if state.get("languages") is not None:
        state["languages"] = list(state["languages"])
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


def delete_model(
    model_id: str,
    active_whisper: str,
    cache: Path = MODELS_CACHE,
    *,
    allow_active: bool = False,
) -> int:
    info = find_model(model_id)
    if info is None:
        raise ModelError("not_found", model_id)
    if info.kind == "whisper":
        if info.size_id == active_whisper and not allow_active:
            raise ModelError("active", model_id)
        target = whisper_cache_dir(cache, info.size_id)
        freed = dir_bytes(target)
        if target.exists():
            shutil.rmtree(target)
        from transcribe import engine_pool

        engine_pool.clear_engine_cache()
        return freed
    freed = 0
    # Delete every pyannote repo either stack major may have fetched (a v3↔v4
    # runtime switch flips the required set; stale dirs must not survive a
    # delete while the UI reports their bytes as freed).
    all_repos = sorted(set(PYANNOTE_REPOS) | set(PYANNOTE_REPOS_V4))
    for repo in all_repos:
        path = cache / "hub" / f"models--{repo.replace('/', '--')}"
        freed += dir_bytes(path)
        if path.exists():
            shutil.rmtree(path)
    import diarize.pyannote_diar as pyannote_diar

    pyannote_diar._CACHE = None
    return freed


def clear_all_models(cache: Path = MODELS_CACHE) -> int:
    freed = 0
    for info in MODEL_CATALOG:
        try:
            freed += delete_model(
                info.id,
                active_whisper="",
                cache=cache,
                allow_active=True,
            )
        except ModelError:
            pass
    return freed


HF_ENDPOINT = "https://huggingface.co"
DOWNLOAD_CHUNK = 1024 * 1024
PROGRESS_INTERVAL = 0.25


@contextlib.contextmanager
def offline_hf(cache_dir: Optional[Path] = None):
    """Force Hugging Face calls and imported pyannote aliases into one cache."""
    import huggingface_hub

    saved_sd = huggingface_hub.snapshot_download
    saved_dl = huggingface_hub.hf_hub_download
    managed_cache = str(cache_dir) if cache_dir is not None else None

    def _offline_snapshot(*args, **kwargs):
        kwargs["local_files_only"] = True
        if managed_cache is not None:
            kwargs["cache_dir"] = managed_cache
        return saved_sd(*args, **kwargs)

    def _offline_download(*args, **kwargs):
        kwargs["local_files_only"] = True
        if managed_cache is not None:
            kwargs["cache_dir"] = managed_cache
        return saved_dl(*args, **kwargs)

    patched: list[tuple[object, str, object]] = []

    def patch(module: object, name: str, replacement: object) -> None:
        original = getattr(module, name, None)
        if original is None:
            return
        patched.append((module, name, original))
        setattr(module, name, replacement)

    patch(huggingface_hub, "snapshot_download", _offline_snapshot)
    patch(huggingface_hub, "hf_hub_download", _offline_download)
    # pyannote imports hf_hub_download directly at module scope. Patching only
    # huggingface_hub leaves those aliases online, so patch every loaded owner
    # (pyannote 4 routes pipeline/model hub access through utils.hf_hub).
    for module_name in (
        "pyannote.audio.core.pipeline",
        "pyannote.audio.core.model",
        "pyannote.audio.pipelines.speaker_verification",
        "pyannote.audio.utils.hf_hub",
    ):
        module = sys.modules.get(module_name)
        if module is not None:
            patch(module, "hf_hub_download", _offline_download)
    try:
        yield
    finally:
        for module, name, original in reversed(patched):
            setattr(module, name, original)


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
    return _safe_commit(response.json()["sha"])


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
            path = _safe_repo_file(entry.get("path") or entry.get("rfilename"))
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
    completed_before: int,
    total_bytes: int,
    expected_size: int,
    last_emit: list,
) -> int:
    _check_cancel(cancel)
    url = f"{HF_ENDPOINT}/{repo}/resolve/main/{path}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    size = 0
    with requests.get(url, headers=_auth_headers(token), stream=True, timeout=60) as response:
        response.raise_for_status()
        with open(tmp, "wb") as out:
            for chunk in response.iter_content(chunk_size=DOWNLOAD_CHUNK):
                _check_cancel(cancel)
                if not chunk:
                    continue
                out.write(chunk)
                size += len(chunk)
                now = time.monotonic()
                if progress is not None and now - last_emit[0] >= PROGRESS_INTERVAL:
                    last_emit[0] = now
                    progress(completed_before + size, total_bytes)
    if expected_size > 0 and size != expected_size:
        tmp.unlink(missing_ok=True)
        raise ModelError(
            "network",
            f"size mismatch for {repo}/{path}: expected {expected_size}, got {size}",
        )
    tmp.replace(dest)
    if progress is not None:
        progress(completed_before + size, total_bytes)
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
    marker = repo_cache / COMPLETE_MARKER
    repo_cache.mkdir(parents=True, exist_ok=True)
    # A deliberately invalid marker distinguishes an interrupted managed
    # download from a pre-alpha legacy cache (which had no marker at all).
    # The final atomic replace below is the only point that makes this
    # repository eligible for runtime loading.
    marker.write_text(
        json.dumps({"version": 1, "complete": False}),
        encoding="utf-8",
    )
    snapshot_dir = repo_cache / "snapshots" / commit
    for old in list((repo_cache / "snapshots").glob("*")) if (repo_cache / "snapshots").exists() else []:
        if old != snapshot_dir and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    last_emit = [0.0]
    repo_total = sum(size for _, size in files)
    done = 0
    downloaded_files: list[dict] = []
    for path, expected_size in files:
        completed_before = base_done + done
        actual_size = _download_file(
            repo, path, snapshot_dir / path, token, progress, cancel,
            completed_before, base_total + repo_total, expected_size,
            last_emit,
        )
        done += actual_size
        downloaded_files.append({"path": path, "size": actual_size})
    refs = repo_cache / "refs"
    refs.mkdir(parents=True, exist_ok=True)
    (refs / "main").write_text(commit, encoding="utf-8")
    marker_tmp = marker.with_suffix(".tmp")
    marker_tmp.write_text(
        json.dumps(
            {"version": 1, "commit": commit, "files": downloaded_files},
            ensure_ascii=False,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    marker_tmp.replace(marker)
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
            for repo in required_pyannote_repos():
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
            repos = [info.repo] if info.kind == "whisper" else list(required_pyannote_repos())
            for repo in repos:
                repo_cache = _repo_cache_dir(cache, repo, info.kind)
                if repo_cache.exists():
                    shutil.rmtree(repo_cache, ignore_errors=True)
        raise _map_download_error(exc) from exc
