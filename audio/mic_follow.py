"""Notice when the recording is not on the microphone it should be on (BUG-118).

"The default microphone" is opened through the MME Sound Mapper, and Windows
moves such a stream by itself when a headset comes or goes. It does not always
move it to the right one: a headset plugged in again left the recording on the
laptop's own microphone, two times out of two. Windows does say which
microphones a process reads, so that is compared with the default microphone.
When they stay apart, the endpoint is opened directly. Such a stream is bound
to its endpoint, and the next change of the default is followed here as well.

A microphone the user picked by name is never replaced by another one. Its
stream dies when it is unplugged and is opened again when it is back.

The decision is pure; opening the streams belongs to ``audio.capture``.
"""
from __future__ import annotations

import os
from typing import Any, Optional

# How often to look.
MIC_LOOK_SECONDS = 0.5
# Windows needs up to 0.7 s to move a stream. Afterwards one that is still on
# another microphone stays there.
MIC_SETTLE_SECONDS = 1.0
# How long a microphone may deliver no block at all.
MIC_DEAD_SECONDS = 1.5
# How often to ask again what a stream reads that was in the right place.
MIC_CONFIRM_SECONDS = 5.0
# How long to wait after a failed attempt (doubled every time).
MIC_RETRY_SECONDS = 1.0
MIC_RETRY_MAX_SECONDS = 30.0

# Whether Windows has left a stream behind since the app started. Then the
# next one is opened directly at once.
_windows_failed = False


def note_windows_failed() -> None:
    global _windows_failed
    _windows_failed = True


def windows_failed() -> bool:
    return _windows_failed


def windows() -> Any:
    """What Windows says about the microphones, for the calling thread."""
    from audio.output_meters import OutputMeters

    return OutputMeters()


class MicFollower:
    """Decides when the microphone has to be opened again, and which one.

    ``windows`` is an ``OutputMeters`` of the calling thread. ``chosen`` names
    the endpoint the user picked, ``None`` means the Windows default.
    """

    def __init__(self, windows: Any, chosen: Optional[str] = None) -> None:
        self._windows = windows
        self._chosen = chosen
        # What a stream moved by Windows really reads: the name of an
        # endpoint, "" for none, ``None`` while that is not known.
        self.heard: Optional[str] = None
        self._wanted: Optional[str] = None
        self._apart_since: Optional[float] = None
        self._ask_at = float("-inf")
        # Reading the device list again interrupts the recording, so the
        # caller does it once and then waits until all is well.
        self.may_renew = True
        self._retry_at = float("-inf")
        self._retry_seconds = MIC_RETRY_SECONDS

    def look(self, now: float, bound: Optional[str], silent: bool) -> Optional[str]:
        """The endpoint to open now, or ``None`` when all is well.

        ``bound`` names the endpoint the stream was opened on directly,
        ``None`` leaves it to Windows. ``silent``: no block has arrived for
        ``MIC_DEAD_SECONDS``.
        """
        wanted = self._chosen or self._windows.default_input_name()
        if wanted != self._wanted:
            self._wanted, self._apart_since = wanted, None
            self._start_over(now)
        if not wanted:
            return None  # no microphone at all
        if self._chosen is not None:
            well = not silent
            lost = silent and wanted in self._windows.microphones()
        elif bound is not None:
            well = bound == wanted and not silent
            lost = not well
        else:
            lost = self._left_behind(now, wanted) or silent
            well = self.heard == wanted and not silent
        if well:
            self._start_over(now)
            return None
        return wanted if lost and now >= self._retry_at else None

    def failed(self, now: float) -> None:
        """The endpoint could not be opened."""
        self._retry_at = now + self._retry_seconds
        self._retry_seconds = min(self._retry_seconds * 2, MIC_RETRY_MAX_SECONDS)

    def _start_over(self, now: float) -> None:
        self.may_renew = True
        self._retry_at, self._retry_seconds = now, MIC_RETRY_SECONDS

    def _left_behind(self, now: float, wanted: str) -> bool:
        """Whether Windows has left the stream on another microphone."""
        if self.heard == wanted and now < self._ask_at:
            return False
        read = [name for name, readers in self._windows.microphones().items()
                if os.getpid() in readers]
        if wanted in read:
            self.heard, self._apart_since = wanted, None
            self._ask_at = now + MIC_CONFIRM_SECONDS
            return False
        if self._apart_since is None:
            self._apart_since = now
        apart = now - self._apart_since
        # Sound without a reader means that Windows does not tell.
        self.heard = read[0] if read else "" if apart < MIC_DEAD_SECONDS else None
        return bool(read) and apart >= MIC_SETTLE_SECONDS
