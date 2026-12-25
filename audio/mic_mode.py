"""Read the microphone in the processing mode the other programs use (BUG-110).

Windows runs a separate chain of the driver's sound processing for every
mode a microphone is open in. On some laptops one chain costs half a
processor core, raw included. When the machine is slow (on battery, or busy)
a second one overruns the 10 ms period of the Windows audio engine, which
then drops whole periods for *every* program reading that microphone. A web
call opens it raw, an ordinary recorder in the default mode: side by side on
battery both lost 4-13 % of the voice, the call as well as the recording. In
the same mode, or on mains power, neither loses anything to speak of.

Windows does not say in which mode another program reads, only that one
does. So ``MicModeKeeper`` measures the loss, a move is made only while
another program shares the microphone, and ``MicModePolicy`` keeps the mode
that loses less and leaves a microphone alone that loses in both. The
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
# on an i5-1335U laptop above what a busy machine loses without any conflict
# of modes (at most 8.5 % in 2 s, 7.3 % in 3 s, 6.5 % in 6 s).
MODE_RULES = ((2.0, 0.10), (3.0, 0.08), (6.0, 0.07))
# The default mode is suspect earlier while another program shares the
# microphone: a call next to it on battery lost 4-5 % on average.
MODE_SHARED_RULES = ((4.0, 0.03), (8.0, 0.02))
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
# How soon to ask again who reads the microphone, after a move was put off.
MODE_RECHECK_SECONDS = 5.0
# A recording that starts soon after the level meter (or another recording)
# needed the raw mode starts in it, instead of losing the first seconds.
MODE_MEMORY_SECONDS = 900.0

WASAPI = "Windows WASAPI"
# MME cuts device names to 31 characters.
_MME_NAME_LENGTH = 31


class LossWindow:
    """Share of audio lost over the last seconds, from cumulative counters."""

    def __init__(
        self,
        longest: float = max(
            MODE_TRIAL_SECONDS, *(seconds for seconds, _ in (*MODE_RULES, *MODE_SHARED_RULES)),
        ),
    ) -> None:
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

    @property
    def starts_trial(self) -> bool:
        """Whether the planned move tries a mode, rather than undoing a trial."""
        return self._planned is not None and self._planned[1] is not None

    def postpone(self, until: float) -> None:
        self._planned = None
        self._hold_until = max(self._hold_until, until)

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
    Rust worker). Both return the mode to move to, or ``None``. Before a move
    the caller asks ``may_move`` with the other programs on the microphone.
    Not thread-safe: while a move is in progress the caller feeds nothing.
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
        # Whether the suspicion rests on ``MODE_RULES`` alone.
        self._strong = False
        # Programs next to which the last trial helped nothing, and until when.
        self._tried_with: Optional[frozenset[int]] = None
        self._useless_with: Optional[frozenset[int]] = None
        self._useless_until = float("-inf")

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

    def may_move(self, now: float, others: Optional[frozenset[int]]) -> bool:
        """Last word on a planned move, once it is known who shares the microphone.

        ``others`` are the process ids of the other programs reading it, or
        ``None`` when Windows did not say. With nobody there the modes cannot
        be in conflict, so the loss has another cause.
        """
        if not self._policy.starts_trial:
            return True
        if others is None:
            allowed = self._strong
        else:
            allowed = bool(others) and (
                self._strong or others != self._useless_with or now >= self._useless_until
            )
        if allowed:
            self._tried_with = others
        else:
            self._policy.postpone(now + MODE_RECHECK_SECONDS)
        return allowed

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
            target = self._policy.judge(now, loss)
            if not self._policy.proved:
                self._useless_with = self._tried_with
                self._useless_until = now + MODE_RETRY_MAX_SECONDS
            return target
        rules = MODE_RULES if self._policy.raw else (*MODE_RULES, *MODE_SHARED_RULES)
        for number, (seconds, limit) in enumerate(rules):
            loss = self._window.loss(seconds)
            if loss is None:
                continue
            self.last_loss = loss
            if loss >= limit:
                self._strong = number < len(MODE_RULES)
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


def other_readers(endpoint: str, own: tuple[int, ...] = ()) -> Optional[frozenset[int]]:
    """Other programs reading the microphone; ``None`` when Windows did not say."""
    from audio.output_meters import microphone_readers

    try:
        readers = microphone_readers(endpoint)
    except OSError:
        log.debug("microphone mode: readers unknown", exc_info=True)
        return None
    return frozenset(readers - {os.getpid(), *own})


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
