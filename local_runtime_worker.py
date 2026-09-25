"""Persistent entry point packaged with the optional local-ML runtime."""
from __future__ import annotations

import json
import os
import sys
import traceback
from dataclasses import asdict
from pathlib import Path

os.environ["ME_THEM_RUNTIME_WORKER"] = "1"

from runtime_manager import RUNTIME_CAPABILITIES, RUNTIME_PROTOCOL_VERSION
from transcribe.params import TranscribeParams

_ENGINES: dict[tuple[str, str, str], object] = {}


def _params(value: dict) -> TranscribeParams:
    data = dict(value)
    data["temperatures"] = tuple(data.get("temperatures") or ())
    return TranscribeParams(**data)


def _engine(params: dict):
    from transcribe.whisperx_engine import WhisperXEngine

    key = (
        str(params["model_size"]),
        str(params["compute_type"]),
        str(params["models_cache"]),
    )
    if key not in _ENGINES:
        _ENGINES[key] = WhisperXEngine(
            model_size=key[0],
            compute_type=key[1],
            models_cache=Path(key[2]),
        )
    return _ENGINES[key]


def _emit(value: dict) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _progress(request_id: int):
    return lambda done, total: _emit({
        "id": request_id,
        "event": "progress",
        "done": done,
        "total": total,
    })


def _dispatch(request_id: int, method: str, params: dict) -> dict:
    if method == "ping":
        return {
            "protocol_version": RUNTIME_PROTOCOL_VERSION,
            "capabilities": sorted(RUNTIME_CAPABILITIES),
        }
    if method == "ensure_model":
        _engine(params)._ensure_model(_params(params["transcribe_params"]))
        return {}
    if method == "transcribe":
        segments = _engine(params).transcribe(
            Path(params["audio_path"]),
            _params(params["transcribe_params"]),
            _progress(request_id),
        )
        return {"segments": [asdict(segment) for segment in segments]}
    if method == "transcribe_array":
        import numpy as np

        samples = np.load(params["samples_path"], allow_pickle=False)
        segments = _engine(params).transcribe_array(
            samples,
            _params(params["transcribe_params"]),
            _progress(request_id),
        )
        return {"segments": [asdict(segment) for segment in segments]}
    if method == "align_and_diarize":
        segments = _engine(params).align_and_diarize(
            Path(params["audio_path"]),
            _params(params["transcribe_params"]),
            _progress(request_id),
            params.get("max_speakers"),
        )
        return {"segments": [asdict(segment) for segment in segments]}
    if method == "diarize":
        import config
        import diarize.pyannote_diar as pyannote_diar

        # The worker and main process intentionally share the same writable
        # model directory.  Override the imported constant for this request.
        config.MODELS_CACHE = Path(params["models_cache"])
        pyannote_diar.MODELS_CACHE = config.MODELS_CACHE
        turns = pyannote_diar.diarize(
            Path(params["audio_path"]),
            params.get("min_speakers"),
            params.get("max_speakers"),
        )
        return {"turns": [asdict(turn) for turn in turns]}
    raise ValueError(f"unknown method: {method}")


def main() -> int:
    if "--smoke-test" in sys.argv:
        import ctranslate2  # noqa: F401
        import pyannote.audio  # noqa: F401
        import pyannoteai  # noqa: F401  # pyannote 4 community-1 dependency
        import soundfile  # noqa: F401
        import torch  # noqa: F401
        import torchaudio  # noqa: F401
        import whisperx  # noqa: F401

        print("LOCAL_RUNTIME_SMOKE_OK")
        return 0
    for line in sys.stdin:
        try:
            request = json.loads(line)
            request_id = int(request["id"])
            method = str(request["method"])
            if method == "shutdown":
                _emit({"id": request_id, "ok": True, "result": {}})
                return 0
            result = _dispatch(request_id, method, dict(request.get("params") or {}))
            _emit({"id": request_id, "ok": True, "result": result})
        except Exception as exc:
            request_id = locals().get("request_id", 0)
            traceback.print_exc(file=sys.stderr)
            _emit({"id": request_id, "ok": False, "error": str(exc)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
