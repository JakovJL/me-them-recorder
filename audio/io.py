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

    Chunks are stored int16 and placed at their compact session timestamps.
    This restores real gaps (especially loopback silence before playback)
    while application-level pauses remain excluded by RecordingSession.
    """
    try:
        import soundfile as sf  # type: ignore
    except OSError as exc:
        raise RuntimeError(
            "libsndfile не найден (soundfile не загрузил DLL). "
            "Переустановите soundfile: pip install --force-reinstall soundfile"
        ) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    subtype = "PCM_16"
    cursor = 0
    with sf.SoundFile(
        str(path), mode="w", samplerate=stream.sample_rate,
        channels=stream.channels, subtype=subtype,
    ) as wav:
        for chunk in sorted(stream.chunks, key=lambda item: item.t_start):
            samples = chunk.samples
            start = int(round(chunk.t_start * stream.sample_rate))
            if start < 0:
                samples = samples[min(len(samples), -start):]
                start = 0
            if start > cursor:
                _write_silence(wav, start - cursor, stream.channels)
                cursor = start
            elif start < cursor:
                samples = samples[min(len(samples), cursor - start):]
            if len(samples):
                wav.write(samples)
                cursor += len(samples)

        duration_frames = int(round(stream.duration * stream.sample_rate))
        if duration_frames > cursor:
            _write_silence(wav, duration_frames - cursor, stream.channels)
            cursor = duration_frames

    log.info("wav: wrote %s (%d frames, %d ch)", path, cursor, stream.channels)
    return path


def _write_silence(wav, frames: int, channels: int) -> None:
    """Write silence in bounded blocks so long meetings do not double RAM."""
    block_frames = 65536
    silence = np.zeros((block_frames, channels), dtype=np.int16)
    remaining = frames
    while remaining > 0:
        count = min(block_frames, remaining)
        wav.write(silence[:count])
        remaining -= count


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
