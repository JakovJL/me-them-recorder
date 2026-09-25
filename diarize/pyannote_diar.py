"""pyannote.audio speaker diarization (Groq + Room path, plan item 9).

pyannote needs a HuggingFace token and one-time model-condition acceptance
(see README). We load the pipeline lazily so importing this module doesn't
require torch/pyannote to be installed — only the Room+Groq path does.

Output: a list of SpeakerTurn (start, end, label), which merge.py consumes.
"""
from __future__ import annotations

import logging
import os
import threading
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
_CACHE_LOCK = threading.Lock()


def _resolve_device() -> str:
    try:
        import torch  # type: ignore
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def load_pipeline(use_token: Optional[str] = None) -> _CachedPipeline:
    """Load (and cache) the pyannote pipeline.

    Token resolution order: explicit arg -> HF_TOKEN env. Once the managed
    model bundle is downloaded, runtime loading is fully offline and the token
    is optional.
    """
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    with _CACHE_LOCK:
        if _CACHE is not None:
            return _CACHE

        from model_manager import (
            configure_model_cache_environment,
            is_pyannote_downloaded,
            offline_hf,
        )

        if not is_pyannote_downloaded(MODELS_CACHE):
            raise DiarizationError(
                "pyannote 3.1 не скачана. Откройте Settings -> Models."
            )
        token = use_token or os.environ.get("HF_TOKEN") or None
        configure_model_cache_environment(MODELS_CACHE)
        try:
            from pyannote.audio import Pipeline  # type: ignore
        except ImportError as exc:
            raise DiarizationError(
                "pyannote.audio не установлен. pip install pyannote.audio"
            ) from exc

        device = _resolve_device()
        log.info("pyannote: loading %s on %s", PYANNOTE_MODEL, device)
        try:
            import inspect

            with offline_hf(MODELS_CACHE / "hub"):
                # pyannote 4 renamed use_auth_token -> token; pick the kwarg
                # the installed version actually accepts (a TypeError retry
                # would mask the real error with a bogus-kwarg message).
                params = inspect.signature(Pipeline.from_pretrained).parameters
                token_kwarg = "token" if "token" in params else "use_auth_token"
                pipeline = Pipeline.from_pretrained(
                    PYANNOTE_MODEL,
                    cache_dir=str(MODELS_CACHE / "hub"),
                    **{token_kwarg: token},
                )
            if pipeline is None:
                raise RuntimeError("pyannote returned no pipeline")
            try:
                import torch  # type: ignore
                if device == "cuda":
                    pipeline.to(torch.device("cuda"))
            except Exception:
                pass  # to() is optional; CPU still works
        except Exception as exc:
            raise DiarizationError(
                f"Не удалось загрузить pyannote ({exc}). Проверьте HF_TOKEN и что "
                f"вы приняли условия модели {PYANNOTE_MODEL} (для pyannote 4 — "
                f"speaker-diarization-community-1)."
            ) from exc

        _CACHE = _CachedPipeline(pipeline=pipeline, device=device)
        return _CACHE


def diarize(audio_path: Path, min_speakers: Optional[int] = None,
            max_speakers: Optional[int] = None) -> list[SpeakerTurn]:
    """Decode source audio in process and return diarized speaker turns.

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
        import torch  # type: ignore
        from audio.io import load_audio_mono

        samples = load_audio_mono(audio_path, normalize=False)
        audio = {
            "waveform": torch.from_numpy(samples).unsqueeze(0),
            "sample_rate": 16000,
        }
        output = cached.pipeline(audio, **kwargs)
    except Exception as exc:
        raise DiarizationError(f"Диаризация не удалась: {exc}") from exc

    # pyannote 4 returns a DiarizeOutput wrapper; its turn source is the
    # exclusive-speaker Annotation. Older 3.x returned the Annotation itself.
    annotation = (
        output.exclusive_speaker_diarization
        if hasattr(output, "exclusive_speaker_diarization")
        else output
    )

    turns: list[SpeakerTurn] = []
    for turn, _, label in annotation.itertracks(yield_label=True):  # noqa: B301
        turns.append(SpeakerTurn(start=float(turn.start), end=float(turn.end), speaker=str(label)))
    turns.sort(key=lambda t: t.start)
    log.info("pyannote: %d turns, speakers=%s",
             len(turns), sorted({t.speaker for t in turns}))
    return turns
