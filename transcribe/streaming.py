"""Two-channel coordinator for transcribe.cpp cache-aware streaming."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from audio.preprocess import resample_linear
from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError
from transcribe.types import Segment

MODEL_SAMPLE_RATE = 16_000
BATCH_MS = 320
BATCH_SAMPLES = MODEL_SAMPLE_RATE * BATCH_MS // 1000
LANGUAGE_LOCALES = {
    "en": "en-US",
    "es": "es-ES",
    "de": "de-DE",
    "fr": "fr-FR",
    "pt": "pt-BR",
    "ru": "ru-RU",
    "ja": "ja-JP",
    "zh": "zh-CN",
    "auto": "auto",
}


@dataclass
class _StreamState:
    pending: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=np.int16)
    )
    committed_text: str = ""
    unstable_text: str = ""
    timeline_start: float | None = None
    last_segment_end: float = 0.0
    pending_committed: list[Segment] = field(default_factory=list)


class StreamingCoordinator:
    """Own one model and two independent ``me`` / ``them`` stream states."""

    def __init__(
        self,
        client: LiveRuntimeClient,
        emit: Callable[[dict], None],
        *,
        generation: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.emit = emit
        self.generation = generation
        self.clock = clock
        self._states = {"me": _StreamState(), "them": _StreamState()}
        self._segments: list[Segment] = []
        self._lock = threading.RLock()
        self._active = False
        # The first recognizer result must be visible immediately; subsequent
        # updates are rate-limited to four per second.
        self._last_emit = float("-inf")

    @property
    def segments(self) -> list[Segment]:
        with self._lock:
            return list(self._segments)

    def start(self, model_path, *, backend: str, language: str) -> None:
        locale = LANGUAGE_LOCALES.get(language)
        if locale is None:
            raise ValueError(f"unsupported streaming language: {language}")
        self.client.hello()
        self.client.load_model(model_path, backend)
        try:
            self.client.begin("me", locale)
            self.client.begin("them", locale)
        except Exception:
            self.client.unload_model()
            raise
        self._active = True

    @staticmethod
    def _mono_int16(samples: np.ndarray, source_rate: int) -> np.ndarray:
        value = np.asarray(samples)
        if value.ndim == 2:
            value = value.astype(np.float32).mean(axis=1)
        value = value.reshape(-1)
        if value.dtype != np.int16:
            if np.issubdtype(value.dtype, np.floating):
                peak = float(np.max(np.abs(value))) if value.size else 0.0
                if peak <= 1.5:
                    value = value * 32767.0
            value = np.clip(np.rint(value), -32768, 32767).astype(np.int16)
        if source_rate != MODEL_SAMPLE_RATE and value.size:
            resampled = resample_linear(
                value.astype(np.float32), source_rate, MODEL_SAMPLE_RATE
            )
            value = np.clip(np.rint(resampled), -32768, 32767).astype(np.int16)
        return value

    def feed(
        self,
        stream_id: str,
        samples: np.ndarray,
        source_rate: int,
        *,
        timeline_start: float,
    ) -> None:
        if stream_id not in self._states:
            raise ValueError("stream_id must be me or them")
        value = self._mono_int16(samples, source_rate)
        if value.size == 0:
            return
        with self._lock:
            if not self._active:
                return
            state = self._states[stream_id]
            if state.timeline_start is None:
                state.timeline_start = max(0.0, float(timeline_start))
                state.last_segment_end = state.timeline_start
            state.pending = np.concatenate((state.pending, value))
            while state.pending.size >= BATCH_SAMPLES:
                batch = state.pending[:BATCH_SAMPLES]
                state.pending = state.pending[BATCH_SAMPLES:]
                result = self.client.feed(stream_id, batch)
                self._apply_result(stream_id, result)

    def _apply_result(self, stream_id: str, result: dict, *, force: bool = False) -> None:
        state = self._states[stream_id]
        committed = str(result.get("committed") or "")
        unstable = str(result.get("unstable") or "")
        if committed.startswith(state.committed_text):
            suffix = committed[len(state.committed_text):].strip()
        else:
            raise LiveRuntimeWorkerError(
                f"live runtime rewrote committed {stream_id} text"
            )
        state.committed_text = committed
        state.unstable_text = unstable
        if suffix:
            input_ms = max(0, int(result.get("input_ms") or 0))
            start = state.last_segment_end
            end = max(start, (state.timeline_start or 0.0) + input_ms / 1000.0)
            segment = Segment(start, end, suffix, speaker=stream_id)
            self._segments.append(segment)
            self._segments.sort(key=lambda item: (item.start, item.end))
            state.last_segment_end = end
            state.pending_committed.append(segment)
        now = self.clock()
        if force or now - self._last_emit >= 0.25:
            self._last_emit = now
            self.emit({
                "generation": self.generation,
                "stream": stream_id,
                "committed": [
                    {
                        "start": item.start,
                        "end": item.end,
                        "speaker": item.speaker,
                        "text": item.text,
                    }
                    for item in state.pending_committed
                ],
                "unstable": (
                    {
                        "start": state.last_segment_end,
                        "speaker": stream_id,
                        "text": unstable,
                    }
                    if unstable
                    else None
                ),
            })
            state.pending_committed.clear()

    def finalize(self) -> list[Segment]:
        with self._lock:
            if not self._active:
                return list(self._segments)
            try:
                for stream_id, state in self._states.items():
                    if state.pending.size:
                        result = self.client.feed(stream_id, state.pending)
                        state.pending = np.zeros(0, dtype=np.int16)
                        self._apply_result(stream_id, result, force=True)
                    result = self.client.finalize(stream_id)
                    self._apply_result(stream_id, result, force=True)
            finally:
                try:
                    self.client.unload_model()
                finally:
                    self._active = False
            self._segments.sort(key=lambda item: (item.start, item.end))
            return list(self._segments)

    def abort(self) -> None:
        with self._lock:
            if not self._active:
                return
            try:
                self.client.unload_model()
            finally:
                self._active = False
