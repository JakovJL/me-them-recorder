"""Read the microphone in the processing mode the other programs use (BUG-110).

Windows runs a separate chain of the driver's sound processing for every
mode a microphone is open in. On some laptops one chain costs half a
processor core, raw included. A second one overruns the 10 ms period of the
Windows audio engine, which then drops whole periods for *every* program
reading that microphone. A web call opens it raw, an ordinary recorder in
the default mode: side by side both lost about 13 % of the voice, the call
as well as the recording. In the same mode neither loses anything.

Windows does not say in which mode another program reads. What can be seen
is the loss itself, so ``MicModeKeeper`` measures it and ``MicModePolicy``
moves the microphone to the other mode when it stays high, keeps the mode
that loses less, and leaves a microphone alone that loses in both. The
default mode stays the first choice: it carries the driver's echo
cancellation and noise suppression.

The decisions are pure and testable without Windows audio; opening the
streams belongs to ``audio.capture`` and ``audio.rust_capture``.
"""
from __future__ import annotations

import collections
import ctypes
import logging
import os
import sys
import threading
import time
from typing import Any, Optional

from audio import devices

log = logging.getLogger(__name__)

# A mode is suspect when it loses this share within this many seconds. Chosen
# on an i5-1335U laptop between two measured cases: two processing modes at
# once (median 10-12 %) must be noticed in a few seconds, live recognition
# alone (at most 8.5 % in 2 s, 7.3 % in 3 s, 6.5 % in 6 s) must not be.
MODE_RULES = ((2.0, 0.10), (3.0, 0.08), (6.0, 0.07))
# The other mode is then tried for this long and kept when it loses at most
# this share of what the previous one lost.
MODE_TRIAL_SECONDS = 6.0
MODE_BETTER_SHARE = 0.8
# A longer silence between two blocks is a stalled device or a sleeping
# laptop, not the steady loss of single periods: measuring starts over.
MODE_STALL_SECONDS = 0.5
MODE_CHECK_SECONDS = 0.25
# How long a mode that helped is kept before the other one may be tried, and
# how long to wait after a move that did not help (doubled every time).
MODE_DWELL_SECONDS = 10.0
MODE_RETRY_SECONDS = 60.0
MODE_RETRY_MAX_SECONDS = 900.0
# A recording that starts soon after the level meter (or another recording)
# needed the raw mode starts in it, instead of losing the first seconds.
MODE_MEMORY_SECONDS = 900.0

WASAPI = "Windows WASAPI"
# MME cuts device names to 31 characters.
_MME_NAME_LENGTH = 31


class LossWindow:
    """Share of audio lost over the last seconds, from cumulative counters."""

    def __init__(self, longest: float = max(MODE_TRIAL_SECONDS, *(s for s, _ in MODE_RULES))) -> None:
        self._longest = longest
        self._points: collections.deque[tuple[float, float, float]] = collections.deque()

    def clear(self) -> None:
        self._points.clear()

    def add(self, now: float, got: float, lost: float) -> None:
        self._points.append((now, float(got), float(lost)))
        while len(self._points) > 1 and self._points[1][0] <= now - self._longest:
            self._points.popleft()

    @property
    def last(self) -> Optional[tuple[float, float]]:
        """The newest counters, or ``None``."""
        return self._points[-1][1:] if self._points else None

    def loss(self, seconds: float) -> Optional[float]:
        """0..1 over the last ``seconds``, or ``None`` while it is too early."""
        points = list(self._points)
        if not points or points[-1][0] - points[0][0] < seconds:
            return None
        last = points[-1]
        first = next(point for point in reversed(points) if point[0] <= last[0] - seconds)
        got, lost = last[1] - first[1], max(0.0, last[2] - first[2])
        return lost / (got + lost) if got + lost > 0 else None


class MicModePolicy:
    """Decide when the microphone should move to the other processing mode.

    ``suspect`` reports a loss above ``MODE_RULES``, ``judge`` the loss of a
    mode ``on_trial``; both return the mode to move to (``True`` = raw) or
    ``None``. The caller makes the move and reports it with ``moved`` or
    ``failed``.
    """

    def __init__(self, raw: bool = False) -> None:
        self.raw = raw
        # Whether the current mode has proved better than the other one.
        self.proved = False
        self._left_loss: Optional[float] = None
        self._planned: Optional[tuple[bool, Optional[float]]] = None
        self._hold_until = float("-inf")
        self._retry_seconds = MODE_RETRY_SECONDS

    @property
    def on_trial(self) -> bool:
        return self._left_loss is not None

    def suspect(self, now: float, loss: float) -> Optional[bool]:
        return None if now < self._hold_until else self._plan(loss)

    def judge(self, now: float, loss: float) -> Optional[bool]:
        left, self._left_loss = self._left_loss or 0.0, None
        if loss <= left * MODE_BETTER_SHARE:
            self.proved = True
            self._retry_seconds = MODE_RETRY_SECONDS
            self._hold_until = now + MODE_DWELL_SECONDS
            return None
        # The loss has another cause. Prefer the default mode, or whichever
        # lost less, and do not try again for a while.
        self._back_off(now)
        if not self.raw and loss <= left:
            return None
        return self._plan(None)

    def moved(self, raw: bool) -> None:
        planned, self._planned = self._planned, None
        self.raw = raw
        # A move the caller made for its own reasons is not a trial.
        self._left_loss = planned[1] if planned is not None and planned[0] == raw else None
        self.proved = False

    def failed(self, now: float) -> None:
        self._planned = None
        self._back_off(now)

    def _plan(self, loss: Optional[float]) -> bool:
        self._planned = (not self.raw, loss)
        return not self.raw

    def _back_off(self, now: float) -> None:
        self._hold_until = now + self._retry_seconds
        self._retry_seconds = min(self._retry_seconds * 2, MODE_RETRY_MAX_SECONDS)


class MicModeKeeper:
    """Loss measurement and mode decision for one open microphone.

    Feed it either ``delivered`` (blocks as they arrive; the loss is what is
    missing against the clock) or ``counted`` (exact frame counters of the
    Rust worker). Both return the mode to move to, or ``None``. Not
    thread-safe: while a move is in progress the caller feeds nothing.
    """

    def __init__(self, sample_rate: int, raw: bool = False, fixed: bool = False) -> None:
        self._rate = max(1, int(sample_rate))
        self._fixed = fixed
        self._policy = MicModePolicy(raw)
        self._window = LossWindow()
        self._started: Optional[float] = None
        self._last_at = 0.0
        self._checked_at = float("-inf")
        self._got = 0
        self.last_loss: Optional[float] = None

    @property
    def raw(self) -> bool:
        return self._policy.raw

    @property
    def proved(self) -> bool:
        return self._policy.proved

    def delivered(self, now: float, frames: int) -> Optional[bool]:
        if self._started is None or now - self._last_at > MODE_STALL_SECONDS:
            self._restart()
            # This block ends the unmeasured stretch and is not counted.
            self._started = self._last_at = now
            return None
        self._last_at = now
        self._got += int(frames)
        lost = max(0.0, (now - self._started) * self._rate - self._got)
        return self._judge(now, self._got, lost)

    def counted(self, now: float, got: int, lost: int) -> Optional[bool]:
        if self._window.last is not None:
            last_got, last_lost = self._window.last
            if got < last_got or lost < last_lost or lost - last_lost > MODE_STALL_SECONDS * self._rate:
                self._restart()  # a reopened stream, or one long stall
        return self._judge(now, got, lost)

    def moved(self, raw: bool) -> None:
        self._policy.moved(raw)
        self._restart()

    def failed(self, now: float) -> None:
        self._policy.failed(now)
        self._restart()

    def _restart(self) -> None:
        self._window.clear()
        self._started = None
        self._got = 0

    def _judge(self, now: float, got: float, lost: float) -> Optional[bool]:
        self._window.add(now, got, lost)
        if self._fixed or now - self._checked_at < MODE_CHECK_SECONDS:
            return None
        self._checked_at = now
        if self._policy.on_trial:
            loss = self._window.loss(MODE_TRIAL_SECONDS)
            if loss is None:
                return None
            self.last_loss = loss
            return self._policy.judge(now, loss)
        for seconds, limit in MODE_RULES:
            loss = self._window.loss(seconds)
            if loss is None:
                break
            self.last_loss = loss
            if loss >= limit:
                return self._policy.suspect(now, loss)
        return None


# ---------------------------------------------------------------------------
# which mode to start in
# ---------------------------------------------------------------------------

_memory: dict[str, float] = {}
_memory_lock = threading.Lock()


def remember(endpoint: str, raw: bool, now: Optional[float] = None) -> None:
    """Note the mode that works for ``endpoint`` right now."""
    with _memory_lock:
        if raw and endpoint:
            _memory[endpoint] = time.monotonic() if now is None else now
        else:
            _memory.pop(endpoint, None)


def recall_raw(endpoint: str, now: Optional[float] = None) -> bool:
    """Whether ``endpoint`` needed the raw mode a moment ago."""
    current = time.monotonic() if now is None else now
    with _memory_lock:
        at = _memory.get(endpoint)
        return at is not None and current - at < MODE_MEMORY_SECONDS


def anything_remembered() -> bool:
    with _memory_lock:
        return bool(_memory)


def configured_mode() -> Optional[bool]:
    """``ME_THEM_AUDIO_MIC_RAW``: 1 = always raw, 0 = never, unset = automatic."""
    value = os.environ.get("ME_THEM_AUDIO_MIC_RAW", "").strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return None


# ---------------------------------------------------------------------------
# opening the microphone raw through PortAudio
# ---------------------------------------------------------------------------

def raw_settings(sd: Any) -> Any:
    """sounddevice settings of a raw WASAPI stream.

    PortAudio supports the option, sounddevice only has no argument for it.
    Windows converts the rate and the channel count.
    """
    settings = sd.WasapiSettings(auto_convert=True)
    settings._streaminfo.streamOption = 1  # eStreamOptionRaw
    return settings


def raw_endpoint(device: devices.DeviceInfo) -> Optional[devices.DeviceInfo]:
    """The WASAPI input behind the selected microphone, if it is certain.

    Only WASAPI can open a stream raw, while the usual selection is the MME
    "Sound Mapper", which means the current Windows default. An ambiguous or
    unknown name yields ``None``: another microphone is never opened instead.
    """
    inputs = _inputs()
    matches = _named_endpoints(device, inputs)
    if not matches and follows_default(device, inputs):
        name = _default_input_name()
        matches = [item for item in inputs if item.hostapi == WASAPI and item.name == name]
    return matches[0] if len(matches) == 1 else None


def follows_default(
    device: devices.DeviceInfo, inputs: Optional[list[devices.DeviceInfo]] = None,
) -> bool:
    """Whether the selection means "the Windows default microphone".

    MME and DirectSound have such an entry (mapper, primary driver). Its name
    is localized, but PortAudio always lists it first in its host API; the
    API's "default input" is the real device behind it, not this entry.
    """
    if device.hostapi not in ("MME", "Windows DirectSound"):
        return False
    inputs = _inputs() if inputs is None else inputs
    first = next((item for item in inputs if item.hostapi == device.hostapi), None)
    return (
        first is not None and first.index == device.index
        and not _named_endpoints(device, inputs)
    )


def _inputs() -> list[devices.DeviceInfo]:
    try:
        return devices.list_input_devices()
    except devices.DeviceError:
        return []


def _named_endpoints(
    device: devices.DeviceInfo, inputs: list[devices.DeviceInfo],
) -> list[devices.DeviceInfo]:
    """WASAPI inputs with the selected device's own name."""
    cut = device.hostapi == "MME" and len(device.name) >= _MME_NAME_LENGTH
    return [
        item for item in inputs
        if item.hostapi == WASAPI
        and (item.name == device.name or (cut and item.name.startswith(device.name)))
    ]


def raw_mode_lost(device: devices.DeviceInfo, endpoint: devices.DeviceInfo) -> bool:
    """Whether the raw stream no longer reads the microphone the user chose.

    A mapper stream moves with the Windows default microphone (a headset was
    plugged in); a raw stream is bound to its endpoint and would stay behind.
    """
    if not follows_default(device):
        return False
    name = _default_input_name()
    return bool(name) and name != endpoint.name


def _default_input_name() -> Optional[str]:
    from audio.output_meters import default_input_name

    try:
        return default_input_name()
    except OSError:
        log.debug("microphone mode: default input unreadable", exc_info=True)
        return None


_com_lock = threading.Lock()
_com_ready = False


def ensure_com() -> None:
    """Let any thread open a WASAPI stream.

    PortAudio uses COM on the calling thread, and the threads that open a
    microphone here (bridge calls, the mode change) never initialized it.
    One process-wide multithreaded apartment serves them all.
    """
    global _com_ready
    if sys.platform != "win32":
        return
    with _com_lock:
        if _com_ready:
            return
        cookie = ctypes.c_void_p()
        result = ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(cookie))
        if result == 0:
            _com_ready = True
        else:
            log.debug("CoIncrementMTAUsage failed: 0x%08X", result & 0xFFFFFFFF)
