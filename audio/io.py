"""Persist captured chunks to WAV files.

Each CapturedStream becomes one mono WAV at its capture sample rate. We use
soundfile (libsndfile) for writing — it handles int16 PCM cleanly and is a
project dependency. The transcription stage reads these back and runs the
preprocess stage (16 kHz mono normalize) before inference.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from config import RECORDINGS_DIR
from audio.capture import CapturedStream

log = logging.getLogger(__name__)


def save_stream_wav(stream: CapturedStream, path: Path) -> Path:
    """Concatenate the stream's chunks and write a single WAV.

    Chunks are stored int16; we write them verbatim at the capture sample
    rate. Returns the written path. Empty streams produce a valid but silent
    WAV so downstream code doesn't need a special case.
    """
    try:
        import soundfile as sf  # type: ignore
    except OSError as exc:
        raise RuntimeError(
            "libsndfile не найден (soundfile не загрузил DLL). "
            "Переустановите soundfile: pip install --force-reinstall soundfile"
        ) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    if stream.chunks:
        data = np.concatenate([c.samples for c in stream.chunks], axis=0)
    else:
        data = np.zeros((0, stream.channels), dtype=np.int16)

    subtype = "PCM_16"
    sf.write(str(path), data, stream.sample_rate, subtype=subtype)
    log.info("wav: wrote %s (%d frames, %d ch)", path, len(data), stream.channels)
    return path


def save_session(
    streams: list[CapturedStream],
    stem: str,
    out_dir: Path = RECORDINGS_DIR,
) -> dict[str, Path]:
    """Write one WAV per stream, named ``{stem}_{label}.wav``.

    Returns a mapping label -> path, e.g. {"me": ..., "them": ...}.
    """
    paths: dict[str, Path] = {}
    for s in streams:
        p = out_dir / f"{stem}_{s.label}.wav"
        save_stream_wav(s, p)
        paths[s.label] = p
    return paths
