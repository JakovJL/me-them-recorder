"""Two-stream audio capture (plan item 1) with Pause and autosave (12, 15).

Design notes
------------
The mic and the WASAPI loopback are two *different* physical devices with
independent clocks. You cannot merge them into one stereo InputStream.
Instead we run two capture streams, each producing a list of timestamped
chunks. A shared ``t0 = time.monotonic()`` anchors the first block from each
stream; later blocks advance by their exact frame counts. This keeps both
streams on one timeline without turning callback scheduling jitter into
audio gaps.

Clock drift (item 1): over an hour the two device clocks can drift by tens
of milliseconds relative to each other. We DO NOT compensate in real time.
The initial shared offset is preserved, while each stream subsequently
follows its own sample clock. This is the documented limitation; drift
beyond ~50 ms/hour is rare on WASAPI and acceptable for meeting transcripts.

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
    duration: float = 0.0       # compact session duration (pauses excluded)


class CaptureError(RuntimeError):
    """Raised when a stream cannot be opened."""


class CaptureStream:
    """Records one device into a CapturedStream via sounddevice.InputStream.

    Regular input devices and driver-provided Stereo Mix inputs use
    sounddevice. Native WASAPI loopback uses PyAudioLoopbackCaptureStream.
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
        # After the first block establishes this stream's offset on the
        # shared session timeline, audio frames are contiguous.  Callback
        # arrival times are deliberately not used for later blocks: Python
        # scheduling jitter is not a real gap in the captured audio.
        self._next_t_end: Optional[float] = None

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

    # -- sounddevice callback (audio thread) ------------------------------
    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        # Runs on PortAudio's audio thread — must be fast and non-blocking.
        self._record_samples(indata, frames)

    def _record_samples(self, samples: np.ndarray, frames: int) -> None:
        """Append one callback buffer when the owning session is recording."""
        # Read state + t0 atomically under the session lock so we never see
        # a half-updated transition (e.g. t0 changed but state didn't).
        if not self._active:
            return
        session = self.session
        with session._lock:
            state = session.state
            timeline_end = session._timeline_elapsed_locked(time.monotonic())
        if state != SessionState.RECORDING:
            return  # paused or stopped — drop the block on the floor

        block_duration = frames / self.sample_rate
        # Callback buffers are owned/reused by the audio backend -> copy.
        owned_samples = samples.copy()
        with self._chunk_lock:
            if self._next_t_end is None:
                # Only the first callback uses its arrival time, to retain
                # the startup offset between the independently opened mic
                # and loopback streams.  A negative start is trimmed by the
                # WAV writer because that part predates session t0.
                t_end = timeline_end
                t_start = t_end - block_duration
            else:
                t_start = self._next_t_end
                t_end = t_start + block_duration
            self.stream.chunks.append(
                Chunk(
                    t_start=t_start,
                    t_end=t_end,
                    samples=owned_samples,
                    sample_rate=self.sample_rate,
                    device_index=self.device.index,
                )
            )
            self._next_t_end = t_end


class PyAudioLoopbackCaptureStream(CaptureStream):
    """Capture a WASAPI loopback device exposed by PyAudioWPatch."""

    def __init__(
        self,
        device: devices.DeviceInfo,
        label: str,
        session: "RecordingSession",
    ) -> None:
        sample_rate = int(device.default_sample_rate or CAPTURE_SAMPLE_RATE)
        super().__init__(
            device=device,
            label=label,
            session=session,
            sample_rate=sample_rate,
            channels=1,
        )
        self._pa = None
        self._pa_stream = None
        self._capture_channels = max(
            1, min(2, device.max_input_channels or device.max_output_channels or 2)
        )

    def open(self) -> None:
        if self._pa_stream is not None:
            return
        try:
            import pyaudiowpatch as pyaudio  # type: ignore

            self._pa = pyaudio.PyAudio()
            self._pa_stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=self._capture_channels,
                rate=self.sample_rate,
                input=True,
                input_device_index=self.device.index,
                frames_per_buffer=BLOCK_FRAMES,
                stream_callback=self._pa_callback,
                start=False,
            )
            self._active = True
            self._pa_stream.start_stream()
            log.info(
                "capture: opened %s device=%r sr=%d source_ch=%d backend=PyAudioWPatch",
                self.label, self.device.name, self.sample_rate, self._capture_channels,
            )
        except Exception as exc:
            self.close()
            raise CaptureError(
                f"Не удалось открыть системный звук «{self.device.name}»: {exc}"
            ) from exc

    def _pa_callback(self, in_data, frame_count: int, time_info, status):
        try:
            raw = np.frombuffer(in_data, dtype=np.int16)
            usable = (len(raw) // self._capture_channels) * self._capture_channels
            if usable == 0:
                return (None, self._continue_flag())
            shaped = raw[:usable].reshape(-1, self._capture_channels)
            if self._capture_channels > 1:
                mono = shaped.astype(np.int32).mean(axis=1).astype(np.int16).reshape(-1, 1)
            else:
                mono = shaped
            self._record_samples(mono, len(mono))
        except Exception:
            log.exception("capture: loopback callback failed")
        return (None, self._continue_flag())

    @staticmethod
    def _continue_flag() -> int:
        import pyaudiowpatch as pyaudio  # type: ignore

        return pyaudio.paContinue

    def close(self) -> None:
        self._active = False
        stream, self._pa_stream = self._pa_stream, None
        if stream is not None:
            try:
                if stream.is_active():
                    stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        pa, self._pa = self._pa, None
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass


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
        self._paused_total: float = 0.0
        self._pause_started: Optional[float] = None
        self._stopped_elapsed: float = 0.0
        self._lock = threading.RLock()

        self.mic = CaptureStream(mic_device, label="me", session=self)
        if loopback_device is None:
            self.loopback: Optional[CaptureStream] = None
        elif loopback_device.hostapi == "PyAudioWPatch":
            self.loopback = PyAudioLoopbackCaptureStream(
                loopback_device, label="them", session=self,
            )
        elif loopback_device.max_input_channels > 0:
            # Driver-provided Stereo Mix is a real input and works through sd.
            self.loopback = CaptureStream(loopback_device, label="them", session=self)
        else:
            raise CaptureError(
                "Выбранное устройство системного звука не поддерживает захват. "
                "Установите PyAudioWPatch и обновите список устройств."
            )
        self._streams_open = False

    # -- transitions -------------------------------------------------------
    def start(self) -> None:
        # Do not hold _lock while starting/stopping PortAudio streams. Their
        # callback threads read the same lock; waiting for a callback while
        # holding it would deadlock (notably with PyAudioWPatch.stop_stream).
        with self._lock:
            if self.state == SessionState.RECORDING:
                return
            needs_open = not self._streams_open
        if needs_open:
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
            with self._lock:
                self._streams_open = True
        with self._lock:
            # Anchor the timeline *after* both streams are open so the first
            # block on each side is timestamped from a common instant.
            self.t0 = time.monotonic()
            self._paused_total = 0.0
            self._pause_started = None
            self._stopped_elapsed = 0.0
            self.state = SessionState.RECORDING
            log.info("session: RECORDING (t0=%.3f)", self.t0)

    def pause(self) -> None:
        with self._lock:
            if self.state == SessionState.RECORDING:
                self.state = SessionState.PAUSED
                self._pause_started = time.monotonic()
                log.info("session: PAUSED at +%.3fs", time.monotonic() - self.t0)

    def resume(self) -> None:
        with self._lock:
            if self.state == SessionState.PAUSED:
                now = time.monotonic()
                if self._pause_started is not None:
                    self._paused_total += now - self._pause_started
                self._pause_started = None
                self.state = SessionState.RECORDING
                log.info("session: RESUMED at +%.3fs", now - self.t0)

    def stop(self) -> None:
        """Stop recording and close device streams. Read results via .streams()."""
        with self._lock:
            if self.state in (SessionState.STOPPED, SessionState.IDLE):
                return
            self._stopped_elapsed = self._timeline_elapsed_locked(time.monotonic())
            self.state = SessionState.STOPPED
        self.mic.close()
        if self.loopback is not None:
            self.loopback.close()
        with self._lock:
            self._streams_open = False
            for captured in self.streams():
                captured.duration = self._stopped_elapsed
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
        with self._lock:
            if self.state == SessionState.IDLE:
                return 0.0
            if self.state == SessionState.STOPPED:
                return self._stopped_elapsed
            return self._timeline_elapsed_locked(time.monotonic())

    def _timeline_elapsed_locked(self, now: float) -> float:
        """Return session time with application-level pauses removed."""
        if self.state == SessionState.IDLE or not self.t0:
            return 0.0
        effective_now = (
            self._pause_started
            if self.state == SessionState.PAUSED and self._pause_started is not None
            else now
        )
        return max(0.0, effective_now - self.t0 - self._paused_total)

    def _last_chunk_end(self) -> float:
        ends = [c.t_end for s in self.streams() for c in s.chunks]
        return max(ends) if ends else 0.0
