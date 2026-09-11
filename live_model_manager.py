"""Verified GGUF catalog and storage for low-latency live transcription."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event
from typing import Callable
from urllib.parse import urlparse

import requests

from config import LIVE_DOWNLOADS_DIR, LIVE_MODELS_DIR

Progress = Callable[[int, int], None]
_MARKER_SUFFIX = ".manifest.json"


class LiveModelError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


@dataclass(frozen=True)
class LiveModelInfo:
    id: str
    family: str
    quant: str
    filename: str
    url: str
    sha256: str
    download_bytes: int
    languages: tuple[str, ...]
    streaming: bool
    timestamps: str
    runtime_protocol: int
    license: str
    speed: int
    accuracy: int
    display_name: str = ""
    chunk_seconds: int = 0


_BASE_URL = (
    "https://huggingface.co/handy-computer/"
    "nemotron-3.5-asr-streaming-0.6b-gguf/resolve/main/"
)
_LANGUAGES = ("auto", "en", "es", "de", "fr", "pt", "ru", "ja", "zh")
_NATIVE_BASE_URLS = {
    "parakeet-v3": "https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v3-gguf/resolve/main/",
    "parakeet-v2": "https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v2-gguf/resolve/main/",
    "parakeet-110m": "https://huggingface.co/handy-computer/parakeet-tdt_ctc-110m-gguf/resolve/main/",
    "gigaam": "https://huggingface.co/handy-computer/gigaam-v3-e2e-rnnt-gguf/resolve/main/",
}
_PARAKEET_V3_LANGUAGES = (
    "bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hu",
    "it", "lv", "lt", "mt", "pl", "pt", "ro", "ru", "sk", "sl", "es", "sv",
    "uk",
)
LIVE_MODEL_CATALOG: tuple[LiveModelInfo, ...] = (
    LiveModelInfo(
        id="nemotron-3.5-asr-streaming-0.6b-Q4_K_M",
        family="nemotron-3.5-asr-streaming-0.6b",
        quant="Q4_K_M",
        filename="nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf",
        url=_BASE_URL + "nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf",
        sha256="41c99fa5fb6f3d35f68e79adc3e755eca2232a8d921178bd647b71194792b8fd",
        download_bytes=495_831_520,
        languages=_LANGUAGES,
        streaming=True,
        timestamps="word",
        runtime_protocol=1,
        license="OpenMDW-1.1",
        speed=3,
        accuracy=1,
    ),
    LiveModelInfo(
        id="nemotron-3.5-asr-streaming-0.6b-Q5_K_M",
        family="nemotron-3.5-asr-streaming-0.6b",
        quant="Q5_K_M",
        filename="nemotron-3.5-asr-streaming-0.6b-Q5_K_M.gguf",
        url=_BASE_URL + "nemotron-3.5-asr-streaming-0.6b-Q5_K_M.gguf",
        sha256="86429e8c4f7fdcf9b3312269ad1ca6669478ba7805331c4aea7a2e33e9910d65",
        download_bytes=559_647_200,
        languages=_LANGUAGES,
        streaming=True,
        timestamps="word",
        runtime_protocol=1,
        license="OpenMDW-1.1",
        speed=2,
        accuracy=2,
    ),
    LiveModelInfo(
        id="nemotron-3.5-asr-streaming-0.6b-Q8_0",
        family="nemotron-3.5-asr-streaming-0.6b",
        quant="Q8_0",
        filename="nemotron-3.5-asr-streaming-0.6b-Q8_0.gguf",
        url=_BASE_URL + "nemotron-3.5-asr-streaming-0.6b-Q8_0.gguf",
        sha256="b94545b313b3223fda7b2857a52681da813935c2127643d1e9ff0c23d988089c",
        download_bytes=751_094_240,
        languages=_LANGUAGES,
        streaming=True,
        timestamps="word",
        runtime_protocol=1,
        license="OpenMDW-1.1",
        speed=1,
        accuracy=3,
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q4_K_M",
        family="parakeet",
        quant="Q4_K_M",
        filename="parakeet-tdt-0.6b-v3-Q4_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q4_K_M.gguf",
        sha256="b68557be1e3c40207fd7c4bd9d63f1d3316b963f15325bfb0cc16a8bb0ffd181",
        download_bytes=485_425_504,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=3,
        accuracy=1,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q5_K_M",
        family="parakeet",
        quant="Q5_K_M",
        filename="parakeet-tdt-0.6b-v3-Q5_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q5_K_M.gguf",
        sha256="cc722e76adc1a629fc0b2535de879d99b8160d07ad4c0215e2ca7d7ea0ae4b8f",
        download_bytes=548_946_272,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=2,
        accuracy=2,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt-0.6b-v3-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q8_0.gguf",
        sha256="5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7",
        download_bytes=739_508_576,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=1,
        accuracy=3,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v2-Q5_K_M",
        family="parakeet",
        quant="Q5_K_M",
        filename="parakeet-tdt-0.6b-v2-Q5_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v2"] + "parakeet-tdt-0.6b-v2-Q5_K_M.gguf",
        sha256="dfa904520b95451599683613fea47766c378c5fdf5d8cddf48151226b6eaec85",
        download_bytes=539_012_608,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=2,
        accuracy=2,
        display_name="Parakeet TDT 0.6B v2",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v2-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt-0.6b-v2-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v2"] + "parakeet-tdt-0.6b-v2-Q8_0.gguf",
        sha256="f0d0e99cebb6d3b83f1f7069b82b5d3c2e39a54545b0da039cb4bafd9c4e5caa",
        download_bytes=729_574_912,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=1,
        accuracy=3,
        display_name="Parakeet TDT 0.6B v2",
    ),
    LiveModelInfo(
        id="parakeet-tdt_ctc-110m-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt_ctc-110m-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-110m"] + "parakeet-tdt_ctc-110m-Q8_0.gguf",
        sha256="7dd44c74a331d788a4e5f8b16913b3feb29ced22cf5613aad0e0f6cd30516296",
        download_bytes=135_373_280,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=3,
        accuracy=1,
        display_name="Parakeet 110M",
    ),
    LiveModelInfo(
        id="gigaam-v3-e2e-rnnt-Q8_0",
        family="gigaam",
        quant="Q8_0",
        filename="gigaam-v3-e2e-rnnt-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["gigaam"] + "gigaam-v3-e2e-rnnt-Q8_0.gguf",
        sha256="78d63b47723b7f8d78c6113a6ef983b5a86e2a86f6c273e1f5cb6967b1c4467a",
        download_bytes=273_724_832,
        languages=("ru",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="MIT",
        speed=3,
        accuracy=2,
        display_name="GigaAM v3 e2e-RNNT",
        chunk_seconds=20,
    ),
)

DEFAULT_NATIVE_MODEL = "parakeet-tdt-0.6b-v3-Q5_K_M"


def native_model_ids() -> list[str]:
    return [item.id for item in LIVE_MODEL_CATALOG if not item.streaming]


def find_native_model(model_id: str) -> LiveModelInfo | None:
    info = find_live_model(model_id)
    return info if info is not None and not info.streaming else None


def is_downloaded(model_id: str, directory: Path = LIVE_MODELS_DIR) -> bool:
    info = find_live_model(model_id)
    return info is not None and _marker_valid(info, directory)


def find_live_model(model_id: str) -> LiveModelInfo | None:
    return next((item for item in LIVE_MODEL_CATALOG if item.id == model_id), None)


def model_path(model_id: str, directory: Path = LIVE_MODELS_DIR) -> Path:
    info = find_live_model(model_id)
    if info is None:
        raise LiveModelError("not_found", model_id)
    return directory / info.filename


def _marker_path(path: Path) -> Path:
    return path.with_name(path.name + _MARKER_SUFFIX)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_model(model_id: str, directory: Path = LIVE_MODELS_DIR) -> Path:
    info = find_live_model(model_id)
    if info is None:
        raise LiveModelError("not_found", model_id)
    path = directory / info.filename
    try:
        if path.stat().st_size != info.download_bytes:
            raise LiveModelError("size_mismatch", model_id)
    except OSError as exc:
        raise LiveModelError("missing", model_id) from exc
    if _sha256(path) != info.sha256:
        raise LiveModelError("checksum_mismatch", model_id)
    return path


def _marker_valid(info: LiveModelInfo, directory: Path) -> bool:
    path = directory / info.filename
    try:
        marker = json.loads(_marker_path(path).read_text(encoding="utf-8"))
        return (
            path.stat().st_size == info.download_bytes
            and marker == {
                "version": 1,
                "id": info.id,
                "size": info.download_bytes,
                "sha256": info.sha256,
            }
        )
    except (OSError, ValueError, TypeError):
        return False


def snapshot(directory: Path = LIVE_MODELS_DIR) -> dict:
    models = []
    for info in LIVE_MODEL_CATALOG:
        value = asdict(info)
        value["languages"] = list(info.languages)
        value["downloaded"] = _marker_valid(info, directory)
        value["path"] = str(directory / info.filename) if value["downloaded"] else ""
        models.append(value)
    return {"models": models, "total_bytes": sum(
        item.download_bytes for item in LIVE_MODEL_CATALOG
        if _marker_valid(item, directory)
    ), "cache_path": str(directory)}


def download_model(
    model_id: str,
    *,
    progress: Progress | None = None,
    cancel: Event | None = None,
    directory: Path = LIVE_MODELS_DIR,
    downloads: Path = LIVE_DOWNLOADS_DIR,
) -> Path:
    info = find_live_model(model_id)
    if info is None:
        raise LiveModelError("not_found", model_id)
    if urlparse(info.url).scheme.lower() != "https":
        raise LiveModelError("insecure_url", info.url)
    directory.mkdir(parents=True, exist_ok=True)
    downloads.mkdir(parents=True, exist_ok=True)
    target = directory / info.filename
    part = downloads / (info.filename + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    if existing > info.download_bytes:
        part.unlink(missing_ok=True)
        existing = 0
    free = shutil.disk_usage(directory).free
    if free < max(0, info.download_bytes - existing) + 16 * 1024 * 1024:
        raise LiveModelError("disk_full", model_id)

    headers = {"Range": f"bytes={existing}-"} if existing else {}
    try:
        response = requests.get(
            info.url,
            headers=headers,
            stream=True,
            timeout=(15, 60),
            allow_redirects=True,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise LiveModelError("network", str(exc)) from exc
    if urlparse(response.url).scheme.lower() != "https":
        response.close()
        raise LiveModelError("insecure_redirect", response.url)
    if existing and response.status_code != 206:
        existing = 0
    mode = "ab" if existing else "wb"
    done = existing
    try:
        with response, part.open(mode) as destination:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if cancel is not None and cancel.is_set():
                    raise LiveModelError("cancelled", model_id)
                if not chunk:
                    continue
                destination.write(chunk)
                done += len(chunk)
                if done > info.download_bytes:
                    raise LiveModelError("size_mismatch", model_id)
                if progress is not None:
                    progress(done, info.download_bytes)
            destination.flush()
            os.fsync(destination.fileno())
    except OSError as exc:
        raise LiveModelError("disk_full", str(exc)) from exc
    if done != info.download_bytes:
        raise LiveModelError("size_mismatch", model_id)
    if _sha256(part) != info.sha256:
        part.unlink(missing_ok=True)
        raise LiveModelError("checksum_mismatch", model_id)
    part.replace(target)
    marker = {
        "version": 1,
        "id": info.id,
        "size": info.download_bytes,
        "sha256": info.sha256,
    }
    marker_path = _marker_path(target)
    temp = marker_path.with_name(marker_path.name + ".tmp")
    temp.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    temp.replace(marker_path)
    return target


def delete_model(model_id: str, directory: Path = LIVE_MODELS_DIR) -> int:
    path = model_path(model_id, directory)
    freed = path.stat().st_size if path.is_file() else 0
    path.unlink(missing_ok=True)
    _marker_path(path).unlink(missing_ok=True)
    return freed
