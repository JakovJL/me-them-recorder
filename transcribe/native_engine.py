"""Offline native-engine ASR through the transcribe.cpp Live Runtime.

The engine is final-only: it accumulates decoded 16 kHz PCM in the sidecar
and runs one ``transcribe_run`` per span. Single-language models always get
their own language; the multilingual Parakeet v3 gets the app's language when
supported and no hint otherwise. GigaAM is split at silence because it is
trained for utterances up to ~25 s.

Silence gating operates on RAW levels, before any normalization: normalizing
a near-silent track first (up to +30 dB) lifts its noise floor above the
absolute silence floor, and the decoder then hallucinates fluent text across
what is really room noise. Each selected span is normalized on its own just
before the decode.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

import numpy as np

from audio.io import load_audio_mono
from audio.preprocess import robust_normalize
from live_model_manager import LiveModelError, find_live_model, validate_model
from transcribe.params import TranscribeParams
from transcribe.types import Segment

_SAMPLE_RATE = 16_000
_FEED_SECONDS = 20.0
_SILENCE_WINDOW_SECONDS = 1.0
_SILENCE_FLOOR = 10.0 ** (-50.0 / 20.0)
_MIN_SPAN_SECONDS = 0.5
# A fallback track (nothing clears the silence floor) is decoded only when
# its loudest tail clearly rises over the median level. Real speech, however
# quiet, peaks far above the noise floor; a flat profile is constant noise
# or digital silence, where a normalized decode only hallucinates.
_QUIET_SPEECH_DYNAMIC_RANGE_DB = 15.0
# The runtime's offline encoder/decoder buffers scale with the span length,
# and on Vulkan a single multi-minute span asks for gigabytes of device
# memory (a 3050-class 4 GiB GPU fails the ~3 GiB allocation and the worker
# dies). Models without a catalog chunk cap — the final-only Parakeets — are
# therefore decoded in silence-respecting spans no longer than this.
_MAX_SPAN_SECONDS = 120.0


class NativeOfflineError(RuntimeError):
    pass


def _collapse_runtime_call(operation: Callable, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except NativeOfflineError:
        raise
    except Exception as exc:
        raise NativeOfflineError(f"offline decode failed: {exc}") from exc


def language_hint_for(model_id: str, requested: Optional[str]) -> tuple[str, bool]:
    """Return ``(hint, fell_back)`` for a native model.

    A single-language model always uses its language. A multilingual model
    uses ``requested`` when supported; an explicit unsupported request falls
    back to no hint and reports it so the caller can warn.
    """
    info = find_live_model(model_id)
    if info is None:
        raise NativeOfflineError(f"unknown native model: {model_id}")
    languages = tuple(code for code in info.languages if code != "auto")
    if len(languages) == 1:
        return languages[0], False
    if requested and requested in languages:
        return requested, False
    if requested:
        return "", True
    return "", False


def split_silence_spans(samples: np.ndarray, max_seconds: float) -> list[tuple[int, int]]:
    """Split audio into speech runs no longer than ``max_seconds``.

    Silence-delimited runs are kept whole, so the split never cuts through a
    pause; a single run longer than the cap is hard-split.
    """
    if samples.size and samples.size < int(_SAMPLE_RATE * _MIN_SPAN_SECONDS):
        return [(0, int(samples.size))]
    window = max(1, int(_SAMPLE_RATE * _SILENCE_WINDOW_SECONDS))
    max_samples = max(1, int(_SAMPLE_RATE * max_seconds))
    runs: list[tuple[int, int]] = []
    start: int | None = None
    count = (samples.size + window - 1) // window
    for index in range(count):
        frame = np.asarray(
            samples[index * window:min(samples.size, (index + 1) * window)],
            dtype=np.float32,
        )
        loud = float(np.sqrt(np.mean(np.square(frame)))) > _SILENCE_FLOOR
        if loud and start is None:
            start = index * window
        if not loud and start is not None:
            end = index * window
            if end - start >= int(_SAMPLE_RATE * _MIN_SPAN_SECONDS):
                runs.append((start, end))
            start = None
    if start is not None:
        end = min(samples.size, count * window)
        if end - start >= int(_SAMPLE_RATE * _MIN_SPAN_SECONDS):
            runs.append((start, end))
    if not runs:
        return []
    spans: list[tuple[int, int]] = []
    for run_start, run_end in runs:
        for offset in range(run_start, run_end, max_samples):
            spans.append((offset, min(run_end, offset + max_samples)))
    return spans


def _flat_dynamics(samples: np.ndarray) -> bool:
    """Return True when the loudest tail barely rises over the median level."""
    data = np.abs(np.asarray(samples, dtype=np.float32))
    if data.size == 0:
        return True
    peak = float(np.percentile(data, 99.9))
    if peak < 1e-6:
        return True
    median = float(np.percentile(data, 50.0))
    dynamic_range_db = 20.0 * np.log10((peak + 1e-12) / (median + 1e-12))
    return dynamic_range_db < _QUIET_SPEECH_DYNAMIC_RANGE_DB


class NativeOfflineEngine:
    """Engine-compatible wrapper over the Live Runtime offline protocol."""

    def __init__(self, model_id: str, *, client: object | None = None) -> None:
        self.model_id = model_id
        self._client = client

    def _runtime_client(self):
        if self._client is not None:
            return self._client
        from live_runtime_client import get_live_runtime_client

        return get_live_runtime_client()

    def transcribe(
        self,
        audio_path: Path,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        info = find_live_model(self.model_id)
        if info is None:
            raise NativeOfflineError(f"unknown native model: {self.model_id}")
        try:
            model_path = validate_model(self.model_id)
        except LiveModelError as exc:
            raise NativeOfflineError(f"native model unavailable: {exc.code}") from exc

        requested = params.language_for("native") if params is not None else None
        hint, _fell_back = language_hint_for(self.model_id, requested)
        # RAW levels: the silence floor below is absolute, so the track must
        # not be amplified (robust_normalize adds up to +30 dB) before the
        # gate runs — a quiet mic track would have its noise floor lifted
        # above the floor and decode as hallucinated speech.
        samples = load_audio_mono(Path(audio_path), normalize=False)
        if samples is None or samples.size == 0:
            return []

        client = self._runtime_client()
        _collapse_runtime_call(client.load_model, model_path, backend="auto")
        if stage is not None:
            stage("transcribing")

        cap_seconds = (
            float(info.chunk_seconds) if info.chunk_seconds else _MAX_SPAN_SECONDS
        )
        max_samples = max(1, int(_SAMPLE_RATE * cap_seconds))
        spans = split_silence_spans(samples, max_seconds=cap_seconds)
        if not spans and _flat_dynamics(samples):
            # Nothing clears the floor and the level is flat: constant noise
            # or silence. Decoding it normalized would only produce fluent
            # hallucinated text, so save an honest empty transcript instead.
            return []
        if not spans:
            # A real but very quiet recording: decode the whole input in
            # cap-sized slices instead of skipping the model and silently
            # saving an empty transcript.
            size = int(samples.size)
            spans = [
                (offset, min(size, offset + max_samples))
                for offset in range(0, size, max_samples)
            ]
        if not spans:
            return []

        total = int(samples.size)
        segments: list[Segment] = []
        feed_samples = int(_FEED_SECONDS * _SAMPLE_RATE)
        for span_start, span_end in spans:
            chunk = robust_normalize(
                np.asarray(samples[span_start:span_end], dtype=np.float32)
            )
            _collapse_runtime_call(client.offline_begin, hint)
            for offset in range(0, chunk.size, feed_samples):
                piece = chunk[offset:offset + feed_samples]
                pcm16 = np.clip(
                    np.rint(piece * 32767.0), -32768, 32767
                ).astype(np.int16)
                _collapse_runtime_call(client.offline_feed, pcm16)
            result = _collapse_runtime_call(
                client.offline_run,
                duration_seconds=chunk.size / _SAMPLE_RATE,
            )
            offset_seconds = span_start / _SAMPLE_RATE
            runtime_language = str(result.get("language") or "").strip()
            effective_language = runtime_language or hint or None
            for row in result.get("segments", []):
                text = str(row.get("text") or "").strip()
                if not text:
                    continue
                start = offset_seconds + float(row.get("t0_ms", 0)) / 1000.0
                end = offset_seconds + float(row.get("t1_ms", 0)) / 1000.0
                segments.append(
                    Segment(
                        start=start,
                        end=max(end, start),
                        text=text,
                        language=effective_language,
                    )
                )
            if progress is not None:
                # Progress units are "spans decoded out of the span plan" —
                # small counts that survive the frontend's phase encoding
                # (raw sample counts read as thousands of phases).
                progress(spans.index((span_start, span_end)) + 1, len(spans))

        segments.sort(key=lambda item: item.start)
        return segments
