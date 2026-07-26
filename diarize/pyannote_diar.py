"""pyannote.audio speaker diarization (Groq + Room path, plan item 9).

pyannote needs a HuggingFace token and one-time model-condition acceptance
(see README). We load the pipeline lazily so importing this module doesn't
require torch/pyannote to be installed — only the Room+Groq path does.

Output: a list of SpeakerTurn (start, end, label), which merge.py consumes.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config import MODELS_CACHE
from diarize.merge import SpeakerTurn

log = logging.getLogger(__name__)

PYANNOTE_MODEL = "pyannote/speaker-diarization-3.1"


class DiarizationError(RuntimeError):
    """Raised when the diarization model can't be loaded or run."""


@dataclass
class _CachedPipeline:
    """Singleton holder so we load pyannote once per process."""

    pipeline: object
    device: str


_CACHE: Optional[_CachedPipeline] = None


def _resolve_device() -> str:
    try:
        import torch  # type: ignore
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def load_pipeline(use_token: Optional[str] = None) -> _CachedPipeline:
    """Load (and cache) the pyannote pipeline.

    Token resolution order: explicit arg -> HF_TOKEN env -> HuggingFace
    cached login. Missing token raises DiarizationError with instructions.
    """
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    token = use_token or os.environ.get("HF_TOKEN")
    if not token:
        raise DiarizationError(
            "HF_TOKEN не задан. Создайте токен на "
            "https://huggingface.co/settings/tokens и примите условия модели "
            "https://huggingface.co/pyannote/speaker-diarization-3.1"
        )

    os.environ.setdefault("HF_HOME", str(MODELS_CACHE))
    try:
        from pyannote.audio import Pipeline  # type: ignore
    except ImportError as exc:
        raise DiarizationError(
            "pyannote.audio не установлен. pip install pyannote.audio"
        ) from exc

    device = _resolve_device()
    log.info("pyannote: loading %s on %s", PYANNOTE_MODEL, device)
    try:
        from model_manager import offline_hf

        with offline_hf():
            pipeline = Pipeline.from_pretrained(PYANNOTE_MODEL, use_auth_token=token)
        try:
            import torch  # type: ignore
            if device == "cuda":
                pipeline.to(torch.device("cuda"))
        except Exception:
            pass  # to() is optional; CPU still works
    except Exception as exc:
        raise DiarizationError(
            f"Не удалось загрузить pyannote ({exc}). Проверьте HF_TOKEN и что "
            f"вы приняли условия модели {PYANNOTE_MODEL}."
        ) from exc

    _CACHE = _CachedPipeline(pipeline=pipeline, device=device)
    return _CACHE


def diarize(audio_path: Path, min_speakers: Optional[int] = None,
            max_speakers: Optional[int] = None) -> list[SpeakerTurn]:
    """Run diarization on a 16 kHz mono WAV and return speaker turns.

    min/max_speakers are optional hints; leaving them None lets pyannote
    decide automatically (recommended for meetings with unknown headcount).
    """
    cached = load_pipeline()
    log.info("pyannote: running on %s", audio_path)
    kwargs = {}
    if min_speakers is not None:
        kwargs["min_speakers"] = min_speakers
    if max_speakers is not None:
        kwargs["max_speakers"] = max_speakers
    try:
        annotation = cached.pipeline(str(audio_path), **kwargs)
    except Exception as exc:
        raise DiarizationError(f"Диаризация не удалась: {exc}") from exc

    turns: list[SpeakerTurn] = []
    for turn, _, label in annotation.itertracks(yield_label=True):
        turns.append(SpeakerTurn(start=float(turn.start), end=float(turn.end), speaker=str(label)))
    turns.sort(key=lambda t: t.start)
    log.info("pyannote: %d turns, speakers=%s",
             len(turns), sorted({t.speaker for t in turns}))
    return turns
