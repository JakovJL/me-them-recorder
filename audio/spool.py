"""Read indexed PCM from the Rust recorder without retaining meeting audio in RAM."""
from __future__ import annotations

import json
import math
import struct
import threading
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from audio.capture import CapturedStream
from audio.devices import DeviceInfo

_HEADER = struct.Struct("<8sII")
_RECORD = struct.Struct("<QQddfIII")
# The same record for reading many at once.
_RECORDS = np.dtype([
    ("offset", "<u8"), ("frames", "<u8"), ("start", "<f8"), ("end", "<f8"),
    ("rms", "<f4"), ("flags", "<u4"), ("pcm", "<u4"), ("checksum", "<u4"),
])
_MAGIC = b"MTCAP001"
SPOOL_SAMPLE_RATE = 48_000


@dataclass(frozen=True, slots=True)
class SpoolChunk:
    store: "SpoolChunks"
    offset: int
    frame_count: int
    t_start: float
    t_end: float
    rms: float
    flags: int
    checksum: int

    @property
    def samples(self) -> np.ndarray:
        data = self.store.read_pcm(self.offset, self.frame_count * 2)
        if zlib.crc32(data) != self.checksum:
            raise OSError("capture PCM checksum mismatch")
        return np.frombuffer(data, dtype="<i2").reshape(-1, 1)


class _ChunkView(Sequence):
    """A snapshot of index positions, including slices, with no sample reads."""

    def __init__(self, store: "SpoolChunks", positions: range) -> None:
        self.store = store
        self.positions = positions

    def __len__(self) -> int:
        return len(self.positions)

    def __getitem__(self, key):
        positions = self.positions[key]
        return _ChunkView(self.store, positions) if isinstance(key, slice) else self.store[positions]

    def __iter__(self) -> Iterator[SpoolChunk]:
        return (self.store[position] for position in self.positions)


class SpoolChunks(Sequence):
    """Append-only, ordered disk index implementing the capture chunk interface.

    Readers share seek locks, not an audio cache. Slices retain a fixed range
    of positions so concurrent appends cannot extend a drain or final save.
    """

    ordered = True

    def __init__(self, directory: Path, label: str) -> None:
        if label not in {"me", "them"}:
            raise ValueError("invalid capture stream label")
        self.directory = Path(directory)
        self._lock = threading.RLock()
        self._limit: int | None = None
        self.published_count: int | None = None
        self._index = None
        self._pcm = None
        try:
            self._index = (self.directory / f"{label}.idx").open("rb", buffering=0)
            self._pcm = (self.directory / f"{label}.pcm").open("rb", buffering=0)
            header = self._index.read(_HEADER.size)
            if len(header) != _HEADER.size or _HEADER.unpack(header) != (_MAGIC, SPOOL_SAMPLE_RATE, 1):
                raise ValueError("unsupported capture index header")
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        with self._lock:
            for handle in (self._index, self._pcm):
                if handle is not None:
                    handle.close()

    def __len__(self) -> int:
        import os

        count = max(0, (os.fstat(self._index.fileno()).st_size - _HEADER.size) // _RECORD.size)
        if self.published_count is not None:
            count = min(count, self.published_count)
        return count if self._limit is None else min(count, self._limit)

    def __getitem__(self, key):
        count = len(self)
        if isinstance(key, slice):
            return _ChunkView(self, range(*key.indices(count)))
        position = int(key)
        if position < 0:
            position += count
        if position < 0 or position >= count:
            raise IndexError(position)
        with self._lock:
            self._index.seek(_HEADER.size + position * _RECORD.size)
            data = self._index.read(_RECORD.size)
        if len(data) != _RECORD.size or zlib.crc32(data[:-4]) != struct.unpack("<I", data[-4:])[0]:
            raise OSError("capture index is incomplete or corrupt")
        offset, frames, start, end, rms, flags, checksum, _ = _RECORD.unpack(data)
        if (
            not 0 < frames <= SPOOL_SAMPLE_RATE
            or offset % 2
            or not all(math.isfinite(value) for value in (start, end, rms))
            or start < -1.0 or end <= start or not 0 <= rms <= 1
            or abs((end - start) - frames / SPOOL_SAMPLE_RATE) > 1e-6
        ):
            raise OSError("invalid capture index record")
        return SpoolChunk(self, offset, frames, start, end, rms, flags, checksum)

    def __iter__(self) -> Iterator[SpoolChunk]:
        return (self[position] for position in range(len(self)))

    def loudest_since(self, cutoff: float) -> float:
        """Loudest block RMS from ``cutoff`` on, in one read.

        The level meter asks five times a second about the last 15 seconds;
        going through up to 1500 blocks one by one cost a tenth of a processor
        core. The answer steers a picture, so checksums are not verified.
        """
        loudest = 0.0
        count = len(self)
        while count > 0:
            first = max(0, count - 2048)
            with self._lock:
                self._index.seek(_HEADER.size + first * _RECORD.size)
                data = self._index.read((count - first) * _RECORD.size)
            blocks = np.frombuffer(data, dtype=_RECORDS, count=len(data) // _RECORD.size)
            rms = blocks["rms"][(blocks["end"] >= cutoff) & (blocks["rms"] <= 1.0)]
            loudest = max(loudest, float(rms.max(initial=0.0)))
            if not len(blocks) or blocks["end"][0] < cutoff:
                break
            count = first
        return loudest

    def read_pcm(self, offset: int, length: int) -> bytes:
        with self._lock:
            self._pcm.seek(offset)
            data = self._pcm.read(length)
        if len(data) != length:
            raise OSError("capture PCM is truncated")
        return data

    def verified_prefix(self) -> dict:
        """Freeze this reader at the first unverified record; never modify files."""
        import os

        available = len(self)
        valid = 0
        end = 0.0
        pcm_end = 0
        error = ""
        peak = 0.0
        gaps = 0
        gap_seconds = 0.0
        for index in range(available):
            try:
                chunk = self[index]
                if chunk.offset != pcm_end or (index and chunk.t_start < end - 1e-6):
                    raise OSError("capture index ordering mismatch")
                _ = chunk.samples
            except (OSError, ValueError) as exc:
                error = str(exc)
                break
            if index and chunk.t_start > end + 1e-6:
                gaps += 1
                gap_seconds += chunk.t_start - end
            end = chunk.t_end
            pcm_end = chunk.offset + chunk.frame_count * 2
            peak = max(peak, chunk.rms)
            valid += 1
        trailing_index = max(0, os.fstat(self._index.fileno()).st_size - _HEADER.size - valid * _RECORD.size)
        trailing_pcm = max(0, os.fstat(self._pcm.fileno()).st_size - pcm_end)
        self._limit = valid
        return {
            "available_chunks": available, "verified_chunks": valid,
            "duration": max(0.0, end), "peak_rms": peak,
            "gaps": gaps, "gap_seconds": gap_seconds,
            "ignored_index_bytes": trailing_index, "ignored_pcm_bytes": trailing_pcm,
            "error": error,
        }


def open_recovery(directory: Path) -> tuple[list[CapturedStream], dict]:
    """Validate a spool and expose a bounded, read-only verified-prefix snapshot."""
    directory = Path(directory).resolve(strict=True)
    with (directory / "session.json").open("rb") as handle:
        raw = handle.read(65_537)
    if len(raw) > 65_536:
        raise ValueError("capture manifest exceeds the size limit")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict):
        raise ValueError("unsupported capture manifest")
    labels = manifest.get("streams")
    if (
        manifest.get("version") != 1 or manifest.get("sample_rate") != SPOOL_SAMPLE_RATE
        or manifest.get("channels") != 1 or labels not in (["me"], ["me", "them"])
    ):
        raise ValueError("unsupported capture manifest")
    streams = []
    report = {"directory": str(directory), "streams": {}}
    try:
        for label in labels:
            chunks = SpoolChunks(directory, label)
            try:
                verified = chunks.verified_prefix()
            except Exception:
                chunks.close()
                raise
            device = DeviceInfo(-1, f"Recovered {label}", "Rust/WASAPI", 1, 0, float(SPOOL_SAMPLE_RATE))
            stream = CapturedStream(
                label=label, device=device, sample_rate=SPOOL_SAMPLE_RATE, channels=1,
                duration=verified["duration"], peak_rms=verified["peak_rms"],
                gaps=verified["gaps"], gap_seconds=verified["gap_seconds"],
            )
            stream.chunks = chunks
            streams.append(stream)
            report["streams"][label] = verified
    except Exception:
        for stream in streams:
            stream.chunks.close()
        raise
    return streams, report
