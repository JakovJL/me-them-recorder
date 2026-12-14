"""Persist and discover source audio for recorded sessions.

Each CapturedStream becomes one WAV, FLAC, or Ogg Opus file. We use soundfile
(libsndfile) for writing and reading, so installed builds do not need an
external ffmpeg executable. The transcription stage preprocesses each format
to 16 kHz mono before inference.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from config import (
    DEFAULT_RECORDING_AUDIO_FORMAT,
    MODEL_SAMPLE_RATE,
    RECORDINGS_DIR,
)
from audio.capture import CapturedStream

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AudioFormatSpec:
    suffix: str
    container: str
    subtype: str


AUDIO_FORMAT_SPECS = {
    "opus": AudioFormatSpec(".opus", "OGG", "OPUS"),
    "flac": AudioFormatSpec(".flac", "FLAC", "PCM_16"),
    "wav": AudioFormatSpec(".wav", "WAV", "PCM_16"),
}
SOURCE_AUDIO_SUFFIXES = tuple(
    spec.suffix for spec in AUDIO_FORMAT_SPECS.values()
)
OPUS_SAMPLE_RATES = (8000, 12000, 16000, 24000, 48000)


class SessionSaveError(RuntimeError):
    """A session save failed after zero or more tracks were persisted."""

    def __init__(
        self,
        completed_paths: dict[str, Path],
        failed_label: str,
        cause: Exception,
    ) -> None:
        super().__init__(str(cause) or cause.__class__.__name__)
        self.completed_paths = dict(completed_paths)
        self.failed_label = failed_label


def _opus_sample_rate(source_rate: int) -> int:
    if source_rate in OPUS_SAMPLE_RATES:
        return source_rate
    return next(
        (rate for rate in OPUS_SAMPLE_RATES if rate >= source_rate),
        OPUS_SAMPLE_RATES[-1],
    )


def _resample_frames(
    samples: np.ndarray,
    source_rate: int,
    target_rate: int,
) -> np.ndarray:
    if source_rate == target_rate or len(samples) == 0:
        return samples
    # Keep source-audio conversion deterministic; soxr is used only for
    # inference preprocessing and this path must preserve its int16 round-trip.
    from audio.preprocess import resample_linear

    array = np.asarray(samples)
    if array.ndim == 1:
        channels = [
            resample_linear(array.astype(np.float32), source_rate, target_rate)
        ]
        result = channels[0]
    else:
        channels = [
            resample_linear(array[:, index].astype(np.float32), source_rate, target_rate)
            for index in range(array.shape[1])
        ]
        result = np.column_stack(channels)
    return np.clip(np.rint(result), -32768, 32767).astype(np.int16)


def save_stream_audio(
    stream: CapturedStream,
    path: Path,
    audio_format: str = DEFAULT_RECORDING_AUDIO_FORMAT,
) -> Path:
    """Write one captured stream while restoring its compact timeline.

    Chunks are stored int16 and placed at their compact session timestamps.
    This restores real gaps (especially loopback silence before playback)
    while application-level pauses remain excluded by RecordingSession.
    A temporary file is atomically replaced only after the encoder closes.
    """
    try:
        spec = AUDIO_FORMAT_SPECS[audio_format]
    except KeyError as exc:
        raise ValueError(f"unsupported recording audio format: {audio_format}") from exc
    try:
        import soundfile as sf  # type: ignore
    except OSError as exc:
        raise RuntimeError(
            "libsndfile не найден (soundfile не загрузил DLL). "
            "Переустановите soundfile: pip install --force-reinstall soundfile"
        ) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    output_rate = (
        _opus_sample_rate(stream.sample_rate)
        if audio_format == "opus"
        else stream.sample_rate
    )
    temp_path = path.with_name(path.name + ".part")
    cursor = 0
    try:
        with sf.SoundFile(
            str(temp_path), mode="w", samplerate=output_rate,
            channels=stream.channels, format=spec.container,
            subtype=spec.subtype,
        ) as audio_file:
            chunks = stream.chunks
            ordered = chunks if getattr(chunks, "ordered", False) else sorted(
                chunks, key=lambda item: item.t_start,
            )
            for chunk in ordered:
                samples = _resample_frames(
                    chunk.samples, stream.sample_rate, output_rate,
                )
                start = int(round(chunk.t_start * output_rate))
                if start < 0:
                    samples = samples[min(len(samples), -start):]
                    start = 0
                if start > cursor:
                    _write_silence(audio_file, start - cursor, stream.channels)
                    cursor = start
                elif start < cursor:
                    samples = samples[min(len(samples), cursor - start):]
                if len(samples):
                    audio_file.write(samples)
                    cursor += len(samples)

            duration_frames = int(round(stream.duration * output_rate))
            if duration_frames > cursor:
                _write_silence(
                    audio_file, duration_frames - cursor, stream.channels,
                )
                cursor = duration_frames
        temp_path.replace(path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    log.info(
        "audio: wrote %s (%s, %d frames, %d Hz, %d ch)",
        path, audio_format, cursor, output_rate, stream.channels,
    )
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
    audio_format: str = DEFAULT_RECORDING_AUDIO_FORMAT,
) -> dict[str, Path]:
    """Write one source-audio file per stream in the selected format.

    Returns a mapping label -> path, e.g. {"me": ..., "them": ...}.
    """
    try:
        spec = AUDIO_FORMAT_SPECS[audio_format]
    except KeyError as exc:
        raise ValueError(f"unsupported recording audio format: {audio_format}") from exc
    paths: dict[str, Path] = {}
    for s in streams:
        p = out_dir / f"{stem}_{s.label}{spec.suffix}"
        try:
            save_stream_audio(s, p, audio_format)
            paths[s.label] = p
        except Exception as exc:
            raise SessionSaveError(paths, s.label, exc) from exc
    return paths


def source_audio_files(directory: Path) -> list[Path]:
    """Return completed source-audio files, excluding temporary writes."""
    return [
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in SOURCE_AUDIO_SUFFIXES
    ]


def find_recording_audio(
    directory: Path,
    stem: str,
    label: str,
    preferred_suffix: str = "",
) -> Path | None:
    """Find one legacy or current source track for a meeting and speaker."""
    suffixes = [preferred_suffix.lower()] if preferred_suffix else []
    suffixes.extend(
        suffix for suffix in SOURCE_AUDIO_SUFFIXES if suffix not in suffixes
    )
    for suffix in suffixes:
        path = directory / f"{stem}_{label}{suffix}"
        if path.is_file():
            return path
    return None


def load_audio_mono(path: Path, *, normalize: bool = False) -> np.ndarray:
    """Decode any supported source format to 16 kHz mono float32.

    Levels are preserved by default: silence gating must see the raw signal,
    so decoders load raw audio and normalize selected spans after gating.
    Direct callers can request whole-input gain with ``normalize=True``.
    """
    import soundfile as sf  # type: ignore
    from audio.preprocess import preprocess

    samples, sample_rate = sf.read(
        str(path), dtype="float32", always_2d=False,
    )
    return preprocess(
        np.asarray(samples, dtype=np.float32),
        int(sample_rate),
        target_sr=MODEL_SAMPLE_RATE,
        normalize=normalize,
    ).samples


def chunk_gap_seconds(previous, chunk) -> float:
    """Missing audio between two consecutive capture chunks, in seconds.

    Contiguous chunks share the exact boundary value (``t_start`` is set
    from the previous ``t_end``), so anything above float noise is a gap
    the capture recorded after lost audio. Chunks without timestamps
    (test doubles) have none.
    """
    try:
        gap = float(chunk.t_start) - float(previous.t_end)
    except (AttributeError, TypeError, ValueError):
        return 0.0
    return gap if gap > 1e-6 else 0.0


def collect_chunk_samples(
    stream: CapturedStream,
    start_index: int = 0,
    max_duration_s: float | None = None,
) -> tuple[np.ndarray, int]:
    """Concatenate chunks ``[start_index:]`` into a single int16 mono buffer.

    The live-transcription worker calls this on each iteration to drain only
    the audio that arrived since the previous pass. The read happens under
    ``stream.lock`` so it stays consistent with the writer in the audio
    callback thread.

    ``max_duration_s`` optionally bounds the snapshot to whole capture
    chunks totaling about that duration (the streaming drain passes
    ~0.32 s so one channel's backlog can never monopolize the loop).
    Only whole chunks are ever consumed — audio is never sliced or
    discarded — and at least one chunk is always consumed when any is
    available, so a single oversized callback may exceed the bound.
    A bounded slice also stops before a capture gap (a chunk that starts
    after the previous one ended, see ``CAPTURE_RESYNC_SECONDS``), so the
    caller can account for the missing span before feeding what follows.
    ``None`` (the default) drains everything, preserving the existing
    chunked-live callers unchanged (a gap inside such a window is glued).

    Returns ``(samples, next_index)``. ``samples`` is int16 mono with shape
    ``(frames,)``; ``next_index`` is the new ``start_index`` to pass on the
    next call (== ``len(stream.chunks)`` for an unbounded drain, or
    ``start_index + consumed`` for a bounded one). If no new chunks are
    available, returns an empty array and the unchanged index.
    """
    with stream.lock:
        chunks_snapshot = stream.chunks[start_index:]
        # Take the end from the snapshot, never from a second len(): a disk
        # spool is appended by another process, so a chunk landing between the
        # two calls would move the index past audio that was never read.
        if chunks_snapshot:
            total_len = start_index + len(chunks_snapshot)
        else:
            total_len = min(len(stream.chunks), start_index)
        sample_rate = int(getattr(stream, "sample_rate", 0) or 0)

    if not chunks_snapshot:
        return np.zeros(0, dtype=np.int16), total_len

    consumed = chunks_snapshot
    if (
        max_duration_s is not None
        and max_duration_s > 0
        and sample_rate > 0
    ):
        max_frames = int(sample_rate * float(max_duration_s))
        if max_frames > 0:
            picked: list = []
            frames = 0
            for chunk in chunks_snapshot:
                if picked and chunk_gap_seconds(picked[-1], chunk) > 0.0:
                    break
                picked.append(chunk)
                count = getattr(chunk, "frame_count", None)
                if count is None:
                    samples_shape = getattr(chunk.samples, "shape", None)
                    try:
                        count = (
                            int(samples_shape[0])
                            if samples_shape is not None and len(samples_shape)
                            else len(chunk.samples)
                        )
                    except TypeError:
                        count = 0
                frames += max(0, count)
                if frames >= max_frames:
                    break
            consumed = picked
        next_index = start_index + len(consumed)
    else:
        next_index = total_len

    # Each chunk's samples are int16 with shape (frames, channels). Collapse
    # to mono by averaging when channels > 1 so downstream preprocess always
    # receives a 1-D signal.
    arrays: list[np.ndarray] = []
    for chunk in consumed:
        s = chunk.samples
        if s.ndim == 2 and s.shape[-1] > 1:
            s = s.mean(axis=-1)
        arrays.append(np.asarray(s, dtype=np.int16).reshape(-1))
    if not arrays:
        return np.zeros(0, dtype=np.int16), next_index
    return np.concatenate(arrays), next_index
