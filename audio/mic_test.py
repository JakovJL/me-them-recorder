"""Short non-recording microphone probe for the first-run guide.

Opens one input device and streams RMS levels to a callback. Nothing is
written to disk — this is not a recording session.
"""
from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd


class MicTest:
    def __init__(self) -> None:
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._on_level = lambda value: None

    def start(self, device: int | None, on_level) -> None:
        with self._lock:
            if self._stream is not None:
                return
            self._on_level = on_level
            self._stream = sd.InputStream(
                device=device, channels=1, dtype="float32", samplerate=16000,
                callback=self._on_audio,
            )
            self._stream.start()

    def _on_audio(self, indata, frames, time_info, status) -> None:
        # ``np.square(indata)`` alone only accepts real ndarrays / sequences;
        # flatten through an iterable so any callback block shape works.
        samples = np.fromiter(
            (sample for row in indata for sample in row), dtype=np.float32
        )
        rms = float(np.sqrt(np.mean(np.square(samples))))
        self._on_level(min(1.0, rms * 4.0))

    def stop(self) -> None:
        with self._lock:
            if self._stream is None:
                return
            self._stream.stop()
            self._stream.close()
            self._stream = None
