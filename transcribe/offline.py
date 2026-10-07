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
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from audio.io import load_audio_mono
from audio.preprocess import robust_normalize
from live_model_manager import LiveModelError, validate_model
from live_runtime_client import get_live_runtime_client
from live_runtime_manager import supports_offline_context
from transcribe.silence import flat_dynamics, split_silence_spans
from transcribe.streaming import StreamingCoordinator
from transcribe.types import Segment

_FEED_SECONDS = 1.0
_SAMPLE_RATE = 16_000
_OFFLINE_CONTEXT_RIGHT = 13
# Spans are concatenated and streamed; only guard the runtime's own offline
# buffer against absurdly long unbroken runs.
_MAX_SPAN_SECONDS = 3600.0
# A segment whose fed start and end straddle a removed silence gap must not
# absorb the gap's duration: cap its end just past its span (mirrors the
# coordinator's commit-tail pad for delayed recognizer commits).
_SPAN_TAIL_PAD_S = 1.5


class OfflineDecodeError(RuntimeError):
    pass


class OfflineDecodeCancelled(Exception):
    pass


def _prepare_feed(samples: np.ndarray) -> tuple[np.ndarray, list[tuple[float, float, float]]] | None:
    """Gate a raw track and build the audio the runtime will hear.

    Returns ``(pcm, span_map)`` where ``pcm`` is the normalized concatenation
    of the speech spans and ``span_map`` maps fed seconds to true timeline
    seconds as contiguous ``(fed_start, true_start, true_end)`` triples, or
    ``None`` when the track is flat silence/noise with no decodable speech.
    """
    raw = np.asarray(samples, dtype=np.float32)
    spans = split_silence_spans(raw, max_seconds=_MAX_SPAN_SECONDS)
    if not spans:
        if flat_dynamics(raw):
            return None
        # Real but very quiet speech: decode the whole track, normalized.
        spans = [(0, int(raw.size))]
    pieces = []
    span_map: list[tuple[float, float, float]] = []
    fed_seconds = 0.0
    for start, end in spans:
        piece = robust_normalize(raw[start:end])
        pieces.append(piece)
        true_start = start / _SAMPLE_RATE
        true_end = end / _SAMPLE_RATE
        span_map.append((fed_seconds, true_start, true_end))
        fed_seconds += piece.size / _SAMPLE_RATE
    return np.concatenate(pieces) if len(pieces) > 1 else pieces[0], span_map


def _map_fed_time(seconds: float, span_map: list[tuple[float, float, float]]) -> float:
    for fed_start, true_start, true_end in span_map:
        if seconds <= fed_start + (true_end - true_start) + 1e-9:
            return min(true_start + max(0.0, seconds - fed_start), true_end)
    return span_map[-1][2]


def _remap_segment(segment: Segment, span_map: list[tuple[float, float, float]]) -> Segment:
    start = _map_fed_time(segment.start, span_map)
    end = _map_fed_time(segment.end, span_map)
    for fed_start, true_start, true_end in span_map:
        if fed_start <= segment.start <= fed_start + (true_end - true_start) + 1e-9:
            end = min(end, true_end + _SPAN_TAIL_PAD_S)
            break
    segment.start = start
    segment.end = max(start, end)
    return segment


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
        span_maps: dict[str, list[tuple[float, float, float]]] = {}
        saw_audio = False
        for stream_id, path in paths.items():
            if cancel is not None and cancel.is_set():
                raise OfflineDecodeCancelled()
            pcm = feed_audio = None
            try:
                pcm = load_audio_mono(Path(path), normalize=False)
                if cancel is not None and cancel.is_set():
                    raise OfflineDecodeCancelled()
                if pcm.size:
                    saw_audio = True
                prepared = _prepare_feed(pcm) if pcm.size else None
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
        return [
            _remap_segment(segment, span_maps[segment.speaker])
            for segment in segments
            if segment.speaker in span_maps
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
