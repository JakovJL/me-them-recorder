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


def collect_chunk_samples(
    stream: CapturedStream,
    start_index: int = 0,
) -> tuple[np.ndarray, int]:
    """Concatenate chunks ``[start_index:]`` into a single int16 mono buffer.

    The live-transcription worker calls this on each iteration to drain only
    the audio that arrived since the previous pass. The read happens under
    ``stream.lock`` so it stays consistent with the writer in the audio
    callback thread.

    Returns ``(samples, next_index)``. ``samples`` is int16 mono with shape
    ``(frames,)``; ``next_index`` is the new ``start_index`` to pass on the
    next call (== ``len(stream.chunks)`` at the moment of the snapshot). If
    no new chunks are available, returns an empty array and the unchanged
    index.
    """
    with stream.lock:
        chunks_snapshot = stream.chunks[start_index:]
        next_index = len(stream.chunks)

    if not chunks_snapshot:
        return np.zeros(0, dtype=np.int16), next_index

    # Each chunk's samples are int16 with shape (frames, channels). Collapse
    # to mono by averaging when channels > 1 so downstream preprocess always
    # receives a 1-D signal.
    arrays: list[np.ndarray] = []
    for chunk in chunks_snapshot:
        s = chunk.samples
        if s.ndim == 2 and s.shape[-1] > 1:
            s = s.mean(axis=-1)
        arrays.append(np.asarray(s, dtype=np.int16).reshape(-1))
    if not arrays:
        return np.zeros(0, dtype=np.int16), next_index
    return np.concatenate(arrays), next_index
