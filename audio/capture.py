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

Lost audio (BUG-052, BUG-098): a device can deliver fewer frames than the
session clock advanced — WASAPI loopback stops sending blocks while output
is idle, and an input device can drop buffers. Counting frames alone then
compresses that stream's timeline and every later block lands too early.
Each callback therefore compares the frame-counted end with the session
clock at arrival; once the frame clock trails by more than
``CAPTURE_RESYNC_SECONDS`` the block is re-anchored at its arrival time and
the difference is recorded as a gap (``CapturedStream.gap_seconds``).
Downstream, the saved track writes gaps as silence in place and the live
drain advances the recognizer over them. The comparison is cumulative, so
many small drops resync exactly like one long stall. Callback jitter below
the threshold never creates a gap.

Clock drift (item 1): over an hour the two device clocks can drift by tens
of milliseconds relative to each other. A device that runs slow relative to
the system clock is corrected by the resync above once the drift passes the
threshold; one that runs fast is not (the timeline never moves backwards).
Drift of ~50 ms/hour is acceptable for meeting transcripts.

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

Following the playing output (BUG-100): with automatic system sound
(``RecordingSession.follow_output``) an ``audio.output_follow.OutputFollower``
watches every playback endpoint and moves the WASAPI loopback to the one the
call actually plays on once the captured endpoint has gone quiet. The move
keeps the same ``CapturedStream``: the silent stretch before it is restored
as a gap by the resync above, and a device with another mix rate is
converted to the stream's original rate.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

import numpy as np

from config import CAPTURE_CHANNELS, CAPTURE_SAMPLE_RATE
from audio import devices

log = logging.getLogger(__name__)

# Block size in frames; chosen for ~21 ms latency at 48 kHz. Small enough
# that pause/resume feel instant, large enough to avoid callback starvation.
BLOCK_FRAMES = 1024

# How far a stream's frame-counted timeline may trail the session clock
# before the next block is re-anchored at its arrival time. Host buffers are
# ~0.2 s (MME "high" latency), so a callback delayed less than this still
# delivers every frame; anything beyond it has lost audio.
CAPTURE_RESYNC_SECONDS = 0.5

# PortAudio ``paInputOverflow`` status bit as PyAudio passes it to callbacks
# (sounddevice exposes the same bit as ``status.input_overflow``).
_PA_INPUT_OVERFLOW = 0x2


class SessionState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass(slots=True)
class Chunk:
    """One timestamped block of audio from one device.

    t_start / t_end are seconds relative to the session t0 (monotonic).
    Captured as int16 to halve memory vs float32; converted at read time.
    """

    t_start: float
    t_end: float
    samples: np.ndarray = field(repr=False)  # int16, shape (frames, channels)
    rms: float = field(default=0.0, kw_only=True)  # linear RMS in 0..1


@dataclass
class CapturedStream:
    """All chunks from one device plus its bookkeeping."""

    label: str                # "me" (mic) or "them" (loopback)
    device: devices.DeviceInfo
    chunks: list[Chunk] = field(default_factory=list)
    sample_rate: int = 0
    channels: int = CAPTURE_CHANNELS
    duration: float = 0.0       # compact session duration (pauses excluded)
    peak_rms: float = 0.0       # highest callback-block RMS in 0..1
    # Timeline diagnostics (BUG-098). ``gap_seconds`` is the audio the device
    # never delivered, restored as gaps between chunks by the resync;
    # ``overflows`` counts callbacks flagged with an input overflow;
    # ``max_callback_interval`` is the longest pause between two callbacks
    # since the last periodic report (``timeline_report`` resets it).
    gap_seconds: float = 0.0
    gaps: int = 0
    overflows: int = 0
    max_callback_interval: float = 0.0
    lock: threading.Lock = field(
        default_factory=threading.Lock,
        repr=False,
        compare=False,
    )

    def timeline_report(self, elapsed: float) -> dict:
        """Snapshot timeline health for the periodic capture log.

        ``behind`` is how far the newest chunk trails the session clock
        (normal callback latency is tens of milliseconds; an idle loopback
        or a stalled device grows it). The callback-interval window resets
        so each report covers only the time since the previous one.
        """
        with self.lock:
            last_end = float(self.chunks[-1].t_end) if self.chunks else 0.0
            report = {
                "chunks": len(self.chunks),
                "behind": max(0.0, float(elapsed) - last_end),
                "gap_seconds": float(self.gap_seconds),
                "gaps": int(self.gaps),
                "overflows": int(self.overflows),
                "max_callback_interval": float(self.max_callback_interval),
            }
            self.max_callback_interval = 0.0
        return report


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
        # After the first block establishes this stream's offset on the
        # shared session timeline, audio frames are contiguous.  Callback
        # arrival times are not used for later blocks unless the frame clock
        # trails the session clock by more than CAPTURE_RESYNC_SECONDS:
        # Python scheduling jitter is not a real gap in the captured audio.
        self._next_t_end: Optional[float] = None
        # Arrival time of the previous callback (any state), for the
        # callback-interval diagnostic.
        self._last_callback_at: Optional[float] = None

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

    # -- sounddevice callback (audio thread) ------------------------------
    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        # Runs on PortAudio's audio thread — must be fast and non-blocking.
        self._record_samples(
            indata, frames,
            overflow=bool(getattr(status, "input_overflow", False)),
        )

    def _record_samples(
        self, samples: np.ndarray, frames: int, *, overflow: bool = False,
    ) -> None:
        """Append one callback buffer when the owning session is recording."""
        # Read state + t0 atomically under the session lock so we never see
        # a half-updated transition (e.g. t0 changed but state didn't).
        if not self._active:
            return
        session = self.session
        now = time.monotonic()
        with session._lock:
            state = session.state
            timeline_end = session._timeline_elapsed_locked(now)
        previous_callback_at, self._last_callback_at = self._last_callback_at, now
        if state != SessionState.RECORDING:
            return  # paused or stopped — drop the block on the floor

        block_duration = frames / self.sample_rate
        # Callback buffers are owned/reused by the audio backend -> copy.
        owned_samples = samples.copy()
        squared = owned_samples.astype(np.float32)
        np.square(squared, out=squared)
        rms = float(np.sqrt(np.mean(squared)) / 32768.0) if squared.size else 0.0
        with self.stream.lock:
            if overflow:
                self.stream.overflows += 1
            if previous_callback_at is not None:
                self.stream.max_callback_interval = max(
                    self.stream.max_callback_interval, now - previous_callback_at,
                )
            if self._next_t_end is None:
                # Only the first callback uses its arrival time, to retain
                # the startup offset between the independently opened mic
                # and loopback streams.  A negative start is trimmed by the
                # WAV writer because that part predates session t0.
                t_end = timeline_end
                t_start = t_end - block_duration
            elif timeline_end - (self._next_t_end + block_duration) > CAPTURE_RESYNC_SECONDS:
                # The frame clock trails the session clock by more than any
                # host buffer can hold: audio was lost (idle loopback,
                # dropped input buffers). Re-anchor this block at its
                # arrival and keep the missing span as a gap, so later
                # speech is not timestamped minutes early.
                t_end = timeline_end
                t_start = t_end - block_duration
                self.stream.gap_seconds += t_start - self._next_t_end
                self.stream.gaps += 1
            else:
                t_start = self._next_t_end
                t_end = t_start + block_duration
            self.stream.chunks.append(
                Chunk(
                    t_start=t_start,
                    t_end=t_end,
                    samples=owned_samples,
                    rms=rms,
                )
            )
            self.stream.peak_rms = max(self.stream.peak_rms, rms)
            self._next_t_end = t_end


class _LinearResampler:
    """Stateful linear rate conversion of mono int16 blocks.

    Used only when capture moves to a loopback endpoint whose mix rate
    differs from the rate the recording started with. Output counts follow
    the cumulative input exactly, so rounding never drifts the timeline.
    """

    def __init__(self, in_rate: int, out_rate: int) -> None:
        self._in_rate = int(in_rate)
        self._out_rate = int(out_rate)
        self._in_total = 0
        self._out_total = 0

    def process(self, block: np.ndarray) -> np.ndarray:
        frames = len(block)
        if frames == 0:
            return block
        self._in_total += frames
        target = (self._in_total * self._out_rate) // self._in_rate
        count = target - self._out_total
        self._out_total = target
        if count <= 0:
            return block[:0]
        source = block[:, 0].astype(np.float32)
        positions = np.linspace(0.0, frames - 1, count) if count > 1 else np.zeros(1)
        converted = np.interp(positions, np.arange(frames, dtype=np.float32), source)
        return np.round(converted).astype(np.int16).reshape(-1, 1)


def _loopback_channels(device: devices.DeviceInfo) -> int:
    return max(1, min(2, device.max_input_channels or device.max_output_channels or 2))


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
        self._capture_channels = _loopback_channels(device)
        # ``sample_rate`` is the rate of the recorded stream and never
        # changes; ``_device_rate`` is the rate of the endpoint captured now.
        self._device_rate = sample_rate
        self._resampler: Optional[_LinearResampler] = None

    def open(self) -> None:
        if self._pa_stream is not None:
            return
        try:
            import pyaudiowpatch as pyaudio  # type: ignore

            self._pa = pyaudio.PyAudio()
            self._pa_stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=self._capture_channels,
                rate=self._device_rate,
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
                self.label, self.device.name, self._device_rate, self._capture_channels,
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
            if self._resampler is not None:
                mono = self._resampler.process(mono)
                if len(mono) == 0:
                    return (None, self._continue_flag())
            self._record_samples(
                mono, len(mono),
                overflow=bool(int(status or 0) & _PA_INPUT_OVERFLOW),
            )
        except Exception:
            log.exception("capture: loopback callback failed")
        return (None, self._continue_flag())

    def switch_to_endpoint(self, endpoint: str) -> bool:
        """Move capture to the loopback of playback endpoint ``endpoint``.

        The PortAudio stream is closed first: PortAudio enumerates devices
        only when no instance is initialized, and a headset connected after
        Start is otherwise invisible. Chunks keep landing in the same
        ``CapturedStream``. When the endpoint cannot be opened, capture goes
        back to the previous endpoint and ``False`` is returned.
        """
        from audio.output_follow import endpoint_name

        previous = self.device
        self.close()
        try:
            candidates = devices._pyaudiowpatch_loopback_devices()
        except devices.DeviceError:
            log.warning("capture: loopback devices unavailable", exc_info=True)
            candidates = []
        target = next(
            (device for device in candidates if endpoint_name(device.name) == endpoint),
            None,
        )
        if target is None:
            log.warning("capture: no loopback for output %r", endpoint)
        else:
            try:
                self._open_device(target)
            except CaptureError as exc:
                log.warning("capture: could not move %s to %r: %s", self.label, target.name, exc)
            else:
                log.info(
                    "capture: %s follows the playing output %r -> %r",
                    self.label, previous.name, target.name,
                )
                return True
        # The previous endpoint may have a new index after re-enumeration.
        fallback = next(
            (device for device in candidates if device.name == previous.name), previous,
        )
        try:
            self._open_device(fallback)
        except CaptureError:
            log.exception("capture: %s could not reopen %r", self.label, previous.name)
        return False

    def _open_device(self, device: devices.DeviceInfo) -> None:
        rate = int(device.default_sample_rate or self.sample_rate)
        self.device = device
        self._device_rate = rate
        self._capture_channels = _loopback_channels(device)
        self._resampler = (
            None if rate == self.sample_rate else _LinearResampler(rate, self.sample_rate)
        )
        with self.stream.lock:
            self.stream.device = device
        self.open()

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
        # Automatic system sound: move the loopback to the output that is
        # actually playing (BUG-100). Set by the owner before ``start``.
        self.follow_output = False
        self._follower = None
        # Serializes a loopback move with Stop, so Stop never leaves a stream
        # the follower opened behind it. Never taken by audio callbacks.
        self._device_lock = threading.Lock()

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
        self._start_output_follow()

    def _start_output_follow(self) -> None:
        if not self.follow_output or self._follower is not None:
            return
        if not isinstance(self.loopback, PyAudioLoopbackCaptureStream):
            return  # Stereo Mix already records whatever plays
        from audio.output_follow import OutputFollower, endpoint_name

        self._follower = OutputFollower(
            endpoint_name(self.loopback.device.name), self.switch_loopback_endpoint,
        )
        self._follower.start()

    def switch_loopback_endpoint(self, endpoint: str) -> bool:
        """Move the loopback capture to playback endpoint ``endpoint``."""
        loopback = self.loopback
        if not isinstance(loopback, PyAudioLoopbackCaptureStream):
            return False
        with self._device_lock:
            with self._lock:
                if (
                    self.state not in (SessionState.RECORDING, SessionState.PAUSED)
                    or not self._streams_open
                ):
                    return False
            return loopback.switch_to_endpoint(endpoint)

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
            follower, self._follower = self._follower, None
        if follower is not None:
            follower.stop()
        self.mic.close()
        if self.loopback is not None:
            with self._device_lock:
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
