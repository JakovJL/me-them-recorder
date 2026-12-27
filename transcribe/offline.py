"""Faster-than-realtime offline decode of saved tracks through the live runtime.

The post-Stop Nemotron final is a replay: the same StreamingCoordinator that
powers the live drawer is fed the decoded source files and finalized, so the
final pass reuses one proven segmentation/timestamping implementation.

The replay feeds only speech spans (α.281). Silence is gated on RAW levels
(``transcribe.silence``): peak-normalizing a saved track first adds up to
+30 dB, lifting a quiet mic's room noise above any floor, and the streaming
decoder then hallucinates a fluent speaking "me" across minutes where nobody
spoke (the α.280 native-offline bug class — on a silent observer's 34-minute
interview the old whole-track feed produced hundreds of phantom lines). The
selected spans are normalized on their own, concatenated into one continuous
stream, and the decoded timestamps are mapped back onto the true meeting
timeline. A below-floor track with real speech dynamics still decodes whole;
a flat one (silence / constant noise) contributes nothing.
"""
from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from audio.io import load_audio_mono
from config import MODEL_SAMPLE_RATE as _SAMPLE_RATE
from live_model_manager import LiveModelError, validate_model
from live_runtime_client import get_live_runtime_client
from live_runtime_manager import supports_offline_context
from transcribe.silence import prepare_speech_feed, remap_segment
from transcribe.streaming import StreamingCoordinator
from transcribe.types import Segment

_FEED_SECONDS = 1.0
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
    start_at: dict[str, float] | None = None,
    progress: Callable[[float], None] | None = None,
    cancel: threading.Event | None = None,
) -> list[Segment]:
    """Recognize saved tracks; ``start_at`` skips the first seconds of one.

    The returned lines carry the times of the whole recording either way.
    """
    skip = {
        stream_id: max(0, int(round(float(seconds) * _SAMPLE_RATE)))
        for stream_id, seconds in (start_at or {}).items()
    }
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
                duration -= skip.get(stream_id, 0) / _SAMPLE_RATE
                if not np.isfinite(duration) or duration <= 0.0:
                    break
                durations[stream_id] = duration
            if len(durations) == len(paths):
                weights = durations
        total = sum(weights.values())
        completed = 0.0
        chunk_samples = int(_FEED_SECONDS * _SAMPLE_RATE)
        span_maps: dict[str, list[tuple[float, float, float]]] = {}
        saw_audio = False
        for stream_id, path in paths.items():
            if cancel is not None and cancel.is_set():
                raise OfflineDecodeCancelled()
            pcm = feed_audio = None
            try:
                pcm = load_audio_mono(Path(path), normalize=False)
                pcm = pcm[skip.get(stream_id, 0):]
                if cancel is not None and cancel.is_set():
                    raise OfflineDecodeCancelled()
                if pcm.size:
                    saw_audio = True
                prepared = prepare_speech_feed(pcm) if pcm.size else None
                pcm = None
                if prepared is None or not prepared[0].size:
                    # Flat silence/noise: contribute nothing, but keep the
                    # progress accounting monotonic for the other channels.
                    completed += weights[stream_id]
                    if coordinator._active and progress is not None:
                        progress(min(1.0, completed / total))
                    continue
                feed_audio, span_map = prepared
                span_maps[stream_id] = span_map
                if not coordinator._active:
                    coordinator.start(
                        model_path, backend="auto", language=language, context_right=right
                    )
                for offset in range(0, feed_audio.size, chunk_samples):
                    if cancel is not None and cancel.is_set():
                        raise OfflineDecodeCancelled()
                    end = min(offset + chunk_samples, feed_audio.size)
                    samples = np.clip(
                        np.rint(np.asarray(feed_audio[offset:end], dtype=np.float32) * 32767.0),
                        -32768, 32767,
                    ).astype(np.int16)
                    try:
                        coordinator.feed(
                            stream_id, samples, _SAMPLE_RATE, timeline_start=0.0,
                        )
                    finally:
                        del samples
                    if progress is not None:
                        progress(min(1.0, (completed + weights[stream_id] * end / feed_audio.size) / total))
                completed += weights[stream_id]
            finally:
                # Release each track's buffers before the next one loads
                # (peak memory stays at one prepared track, not two).
                pcm = feed_audio = None
        if cancel is not None and cancel.is_set():
            raise OfflineDecodeCancelled()
        if not coordinator._active:
            if saw_audio:
                # Every channel was flat silence/noise: an honest empty
                # final, not a hallucinated transcript.
                return []
            raise OfflineDecodeError("no decodable audio")
        segments = coordinator.finalize()
        # Only fed channels contribute: a stream whose track was gated away
        # (or never present) has no timeline to map onto, and any result the
        # runtime still reports for it is decode noise, not meeting speech.
        lines = [
            remap_segment(segment, span_maps[segment.speaker])
            for segment in segments
            if segment.speaker in span_maps
        ]
        if not skip:
            return lines
        return [
            replace(line, start=line.start + shift, end=line.end + shift)
            for line in lines
            for shift in (skip.get(line.speaker, 0) / _SAMPLE_RATE,)
        ]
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
