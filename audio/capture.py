"""Two-stream audio capture (plan item 1) with Pause and autosave (12, 15).

Design notes
------------
The mic and the WASAPI loopback are two *different* physical devices with
independent clocks. You cannot merge them into one stereo InputStream.
Instead we run two capture streams, each producing a list of timestamped
chunks. A shared ``t0 = time.monotonic()`` anchors every chunk's wall-time
so the two streams can be merged on a common timeline later (by the
transcription / merge stage).

Clock drift (item 1): over an hour the two device clocks can drift by tens
of milliseconds relative to each other. We DO NOT compensate in real time —
instead every chunk carries its own monotonic timestamp, so post-processing
can re-align segments to within one block (~21 ms at 48 kHz / 1024 frames).
This is the documented limitation; drift beyond ~50 ms/hour is rare on
WASAPI and acceptable for meeting transcripts.

Threading model
---------------
- One ``CaptureStream`` per device, each with its own PortAudio callback
  thread.
- A single ``RecordingSession`` owns both streams and exposes start/stop/
  pause/resume plus a thread-safe state.
- CaptureStream holds a back-reference to its session and reads state under
  the session lock. We deliberately avoid threading.local / contextvars
  because PortAudio dispatches callbacks on its own threads where those
  context values are not propagated.

Pause (item 12): we stop *accumulating* chunks but keep the streams open so
resuming is gap-free on the device side. Paused intervals are simply absent
from the timeline (their timestamps never get recorded), which matches user
expectation ("pause = nothing recorded").
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Optional

import numpy as np

from config import CAPTURE_CHANNELS, CAPTURE_SAMPLE_RATE
from audio import devices

if TYPE_CHECKING:  # avoid runtime cycle for the type-only reference
    from audio.capture import RecordingSession  # noqa: F401

log = logging.getLogger(__name__)

# Block size in frames; chosen for ~21 ms latency at 48 kHz. Small enough
# that pause/resume feel instant, large enough to avoid callback starvation.
BLOCK_FRAMES = 1024


class SessionState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass
class Chunk:
    """One timestamped block of audio from one device.

    t_start / t_end are seconds relative to the session t0 (monotonic).
    Captured as int16 to halve memory vs float32; converted at read time.
    """

    t_start: float
    t_end: float
    samples: np.ndarray = field(repr=False)  # int16, shape (frames, channels)
    sample_rate: int
    device_index: int


@dataclass
class CapturedStream:
    """All chunks from one device plus its bookkeeping."""

    label: str                # "me" (mic) or "them" (loopback)
    device: devices.DeviceInfo
    chunks: list[Chunk] = field(default_factory=list)
    sample_rate: int = 0
    channels: int = CAPTURE_CHANNELS


class CaptureError(RuntimeError):
    """Raised when a stream cannot be opened."""


class CaptureStream:
    """Records one device into a CapturedStream via sounddevice.InputStream.

    For WASAPI loopback via sounddevice we open the output endpoint as an
    InputStream with the device index. PyAudioWPatch loopback would use a
    separate subclass; not implemented yet (added when a device needs it).
    """

    def __init__(
        self,
        device: devices.DeviceInfo,
        label: str,
        session: "RecordingSession",
        sample_rate: int = CAPTURE_SAMPLE_RATE,
        channels: int = CAPTURE_CHANNELS,
    ) -> None:
        self.device = device
        self.label = label
        self.session = session
        self.sample_rate = sample_rate
        self.channels = channels
        self.stream: CapturedStream = CapturedStream(
            label=label, device=device, sample_rate=sample_rate, channels=channels
        )
        self._sd_stream = None  # type: ignore[assignment]
        self._active = False
        self._chunk_lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> None:
        if self._sd_stream is not None:
            return
        sd = devices._sd()
        try:
            self._sd_stream = sd.InputStream(
                device=self.device.index,
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                blocksize=BLOCK_FRAMES,
                callback=self._callback,
            )
            self._sd_stream.start()
            self._active = True
            log.info(
                "capture: opened %s device=%r sr=%d ch=%d",
                self.label, self.device.name, self.sample_rate, self.channels,
            )
        except OSError as exc:
            raise CaptureError(
                f"Не удалось открыть устройство «{self.device.name}»: {exc}"
            ) from exc

    def close(self) -> None:
        self._active = False
        if self._sd_stream is None:
            return
        for method in ("stop", "close"):
            try:
                getattr(self._sd_stream, method)()
            except OSError:
                pass
        self._sd_stream = None

    @property
    def active(self) -> bool:
        return self._active

    # -- recording (called under the session lock from callback) ----------
    def _append(self, samples: np.ndarray, t_start: float, t_end: float) -> None:
        with self._chunk_lock:
            self.stream.chunks.append(
                Chunk(
                    t_start=t_start,
                    t_end=t_end,
                    samples=samples,
                    sample_rate=self.sample_rate,
                    device_index=self.device.index,
                )
            )

    # -- sounddevice callback (audio thread) ------------------------------
    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        # Runs on PortAudio's audio thread — must be fast and non-blocking.
        # Read state + t0 atomically under the session lock so we never see
        # a half-updated transition (e.g. t0 changed but state didn't).
        if not self._active:
            return
        session = self.session
        with session._lock:
            state = session.state
            t0 = session.t0
        if state != SessionState.RECORDING:
            return  # paused or stopped — drop the block on the floor
        t_end = time.monotonic() - t0
        t_start = t_end - frames / self.sample_rate
        # indata is a PortAudio-owned buffer reused between calls -> copy.
        self._append(indata.copy(), t_start=t_start, t_end=t_end)


class RecordingSession:
    """Owns one or two CaptureStreams and a shared timeline.

    Lifecycle: IDLE -> RECORDING -> (PAUSED <-> RECORDING)* -> STOPPED.
    All transitions are thread-safe via a single RLock.
    """

    def __init__(
        self,
        mic_device: devices.DeviceInfo,
        loopback_device: Optional[devices.DeviceInfo],
    ) -> None:
        # NOTE: streams get a back-reference to *this* session; built below
        # after the attributes they read are defined.
        self.state = SessionState.IDLE
        self.t0: float = 0.0
        self._lock = threading.RLock()

        self.mic = CaptureStream(mic_device, label="me", session=self)
        self.loopback: Optional[CaptureStream] = (
            CaptureStream(loopback_device, label="them", session=self)
            if loopback_device
            else None
        )
        self._streams_open = False

    # -- transitions -------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self.state == SessionState.RECORDING:
                return
            if not self._streams_open:
                # Open streams one by one. If any fails after another has
                # already opened, close the survivors so we never leak an
                # active PortAudio stream that the caller can no longer stop.
                try:
                    self.mic.open()
                    if self.loopback is not None:
                        self.loopback.open()
                except Exception:
                    self.mic.close()
                    if self.loopback is not None:
                        self.loopback.close()
                    raise
                self._streams_open = True
            # Anchor the timeline *after* both streams are open so the first
            # block on each side is timestamped from a common instant.
            self.t0 = time.monotonic()
            self.state = SessionState.RECORDING
            log.info("session: RECORDING (t0=%.3f)", self.t0)

    def pause(self) -> None:
        with self._lock:
            if self.state == SessionState.RECORDING:
                self.state = SessionState.PAUSED
                log.info("session: PAUSED at +%.3fs", time.monotonic() - self.t0)

    def resume(self) -> None:
        with self._lock:
            if self.state == SessionState.PAUSED:
                self.state = SessionState.RECORDING
                log.info("session: RESUMED at +%.3fs", time.monotonic() - self.t0)

    def stop(self) -> None:
        """Stop recording and close device streams. Read results via .streams()."""
        with self._lock:
            if self.state in (SessionState.STOPPED, SessionState.IDLE):
                return
            self.state = SessionState.STOPPED
            self.mic.close()
            if self.loopback is not None:
                self.loopback.close()
            self._streams_open = False
            log.info(
                "session: STOPPED — mic=%d chunks, lb=%s",
                len(self.mic.stream.chunks),
                None if self.loopback is None else len(self.loopback.stream.chunks),
            )

    # -- accessors ---------------------------------------------------------
    def streams(self) -> list[CapturedStream]:
        out = [self.mic.stream]
        if self.loopback is not None:
            out.append(self.loopback.stream)
        return out

    def elapsed(self) -> float:
        """Wall-time elapsed since t0 (frozen when stopped)."""
        if self.state == SessionState.IDLE:
            return 0.0
        if self.state == SessionState.STOPPED:
            return max(0.0, self._last_chunk_end())
        return max(0.0, time.monotonic() - self.t0)

    def _last_chunk_end(self) -> float:
        ends = [c.t_end for s in self.streams() for c in s.chunks]
        return max(ends) if ends else 0.0
