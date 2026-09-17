"""Faster-than-realtime offline decode of saved tracks through the live runtime.

The post-Stop Nemotron final is a replay: the same StreamingCoordinator that
powers the live drawer is fed the decoded source files and finalized, so the
final pass reuses one proven segmentation/timestamping implementation.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from audio.io import load_audio_mono
from live_model_manager import LiveModelError, validate_model
from live_runtime_client import get_live_runtime_client
from live_runtime_manager import supports_offline_context
from transcribe.streaming import StreamingCoordinator
from transcribe.types import Segment

_FEED_SECONDS = 1.0
_SAMPLE_RATE = 16_000
_OFFLINE_CONTEXT_RIGHT = 13


class OfflineDecodeError(RuntimeError):
    pass


class OfflineDecodeCancelled(Exception):
    pass


def decode_recording(
    paths: dict[str, Path],
    model_id: str,
    language: str,
    *,
    context_right: int = _OFFLINE_CONTEXT_RIGHT,
    progress: Callable[[float], None] | None = None,
    cancel: threading.Event | None = None,
) -> list[Segment]:
    try:
        model_path = validate_model(model_id)
    except LiveModelError as exc:
        raise OfflineDecodeError(f"live model unavailable: {exc.code}") from exc
    client = get_live_runtime_client()
    coordinator = StreamingCoordinator(client, lambda event: None, generation=0)
    try:
        # Optional field: preserved livefix1 runtimes decode at R=0 instead.
        right = context_right if supports_offline_context() else 0

        weights = dict.fromkeys(paths, 1.0)
        if progress is not None:
            durations = {}
            for stream_id, path in paths.items():
                if cancel is not None and cancel.is_set():
                    raise OfflineDecodeCancelled()
                try:
                    duration = float(sf.info(str(path)).duration)
                except Exception:
                    break
                if not np.isfinite(duration) or duration <= 0.0:
                    break
                durations[stream_id] = duration
            if len(durations) == len(paths):
                weights = durations
        total = sum(weights.values())
        completed = 0.0
        chunk_samples = int(_FEED_SECONDS * _SAMPLE_RATE)
        for stream_id, path in paths.items():
            if cancel is not None and cancel.is_set():
                raise OfflineDecodeCancelled()
            pcm = load_audio_mono(Path(path))
            try:
                if cancel is not None and cancel.is_set():
                    raise OfflineDecodeCancelled()
                if pcm.size and not coordinator._active:
                    coordinator.start(
                        model_path, backend="auto", language=language, context_right=right
                    )
                for offset in range(0, pcm.size, chunk_samples):
                    if cancel is not None and cancel.is_set():
                        raise OfflineDecodeCancelled()
                    end = min(offset + chunk_samples, pcm.size)
                    samples = np.clip(
                        np.rint(np.asarray(pcm[offset:end], dtype=np.float32) * 32767.0),
                        -32768, 32767,
                    ).astype(np.int16)
                    try:
                        coordinator.feed(
                            stream_id, samples, _SAMPLE_RATE, timeline_start=0.0,
                        )
                    finally:
                        del samples
                    if progress is not None:
                        progress(min(1.0, (completed + weights[stream_id] * end / pcm.size) / total))
                completed += weights[stream_id]
                if not pcm.size and coordinator._active and progress is not None:
                    progress(min(1.0, completed / total))
            finally:
                del pcm
        if cancel is not None and cancel.is_set():
            raise OfflineDecodeCancelled()
        if not coordinator._active:
            raise OfflineDecodeError("no decodable audio")
        return coordinator.finalize()
    except (OfflineDecodeCancelled, OfflineDecodeError):
        raise
    except Exception as exc:
        # One contract for every runtime/audio failure: callers catch
        # OfflineDecodeError, never a raw worker or decoder traceback.
        raise OfflineDecodeError(f"offline decode failed: {exc}") from exc
    finally:
        if coordinator._active:  # noqa: SLF001 - abort unlocks without finalize
            try:
                coordinator.abort()
            except Exception:  # noqa: BLE001 - the primary error must survive
                pass
