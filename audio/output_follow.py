"""Keep automatic system-sound capture on the output that is actually playing.

In automatic mode Start records the loopback of the Windows default output.
A call can still play elsewhere: a headset connects after Start and becomes
the default, or the call app plays to the communications device or a speaker
picked in its own settings. The "them" channel then records an idle device
for the whole meeting (BUG-100). ``OutputFollower`` watches the peak level of
every playback endpoint during the recording and moves the loopback capture
to the endpoint that carries sound once the captured one has gone quiet.

Decisions live in the pure ``ActiveOutputTracker`` so they are testable
without Windows audio.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Callable, Optional

log = logging.getLogger(__name__)

LOOPBACK_SUFFIX = " [Loopback]"

# Poll interval of the output meters.
FOLLOW_POLL_SECONDS = 0.25
# A meter reading at or above this linear peak (about -46 dBFS) is sound.
FOLLOW_ACTIVE_PEAK = 0.005
# Another endpoint must carry sound in at least this many polls within the
# window before capture moves to it: a notification blip never qualifies.
FOLLOW_WINDOW_SECONDS = 4.0
FOLLOW_ACTIVE_POLLS = 6
# How long the captured endpoint must be quiet before capture leaves it. A
# move to the current Windows default output needs less: the default changed
# under the recording, which is the usual way a call ends up elsewhere.
FOLLOW_QUIET_SECONDS = 10.0
FOLLOW_QUIET_SECONDS_TO_DEFAULT = 3.0
# After a failed move, leave that endpoint alone for this long.
FOLLOW_RETRY_SECONDS = 30.0


def endpoint_name(loopback_name: str) -> str:
    """The Core Audio endpoint name behind a PyAudioWPatch loopback name."""
    if loopback_name.endswith(LOOPBACK_SUFFIX):
        return loopback_name[: -len(LOOPBACK_SUFFIX)]
    return loopback_name


class ActiveOutputTracker:
    """Decide when the "them" capture should move to another endpoint.

    ``observe`` takes one meter snapshot (``peaks``: endpoint name -> linear
    peak, ``default``: the Windows default output) and returns the endpoint
    to move to, or ``None``. The caller reports the outcome with
    ``moved``/``failed``.
    """

    def __init__(self, current: str, now: float) -> None:
        self.current = current
        self._quiet_since_start = now
        self._last_sound: dict[str, float] = {}
        self._sound_polls: dict[str, collections.deque[float]] = {}
        self._retry_after: dict[str, float] = {}

    def observe(
        self, now: float, peaks: dict[str, float], default: Optional[str],
    ) -> Optional[str]:
        for name, peak in peaks.items():
            if peak >= FOLLOW_ACTIVE_PEAK:
                self._last_sound[name] = now
                self._sound_polls.setdefault(name, collections.deque()).append(now)
        horizon = now - FOLLOW_WINDOW_SECONDS
        for polls in self._sound_polls.values():
            while polls and polls[0] < horizon:
                polls.popleft()

        def available(name: str) -> bool:
            return name in peaks and now >= self._retry_after.get(name, 0.0)

        if self.current not in peaks:
            # The captured endpoint is gone (unplugged/disabled): follow the
            # default output, or failing that whichever endpoint is playing.
            if default and default != self.current and available(default):
                return default
            playing = [n for n in peaks if n != self.current and available(n)
                       and len(self._sound_polls.get(n, ())) >= FOLLOW_ACTIVE_POLLS]
            return max(playing, key=lambda n: len(self._sound_polls[n]), default=None)

        quiet_for = now - self._last_sound.get(self.current, self._quiet_since_start)
        # An endpoint that has played nothing in this recording is almost
        # certainly not the call: leave it as fast as for a default change.
        never_played = self.current not in self._last_sound
        best: Optional[str] = None
        best_polls = 0
        for name, polls in self._sound_polls.items():
            if name == self.current or not available(name):
                continue
            if len(polls) < FOLLOW_ACTIVE_POLLS:
                continue
            needed = (
                FOLLOW_QUIET_SECONDS_TO_DEFAULT if never_played or name == default
                else FOLLOW_QUIET_SECONDS
            )
            if quiet_for < needed:
                continue
            if len(polls) > best_polls:
                best, best_polls = name, len(polls)
        return best

    def moved(self, name: str, now: float) -> None:
        self.current = name
        self._last_sound.setdefault(name, now)

    def failed(self, name: str, now: float) -> None:
        self._retry_after[name] = now + FOLLOW_RETRY_SECONDS


class OutputFollower:
    """Background watcher that moves a session's loopback to the playing output.

    ``switch`` is ``RecordingSession.switch_loopback_endpoint``: it returns
    whether capture now records the requested endpoint. ``current`` names the
    endpoint captured at Start. ``meters_factory`` builds the Core Audio
    reader on the watcher thread (COM is per thread).
    """

    def __init__(
        self,
        current: str,
        switch: Callable[[str], bool],
        meters_factory: Optional[Callable[[], object]] = None,
        poll_seconds: float = FOLLOW_POLL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._current = current
        self._switch = switch
        self._meters_factory = meters_factory
        self._poll_seconds = poll_seconds
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="capture-output-follow", daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def _run(self) -> None:
        factory = self._meters_factory
        if factory is None:
            from audio.output_meters import OutputMeters

            factory = OutputMeters
        try:
            meters = factory()
        except Exception:  # noqa: BLE001 - following is best effort
            log.info("capture: output follow unavailable", exc_info=True)
            return
        try:
            tracker = ActiveOutputTracker(self._current, self._clock())
            while not self._stop.wait(self._poll_seconds):
                try:
                    snapshot = meters.read()
                except Exception:  # noqa: BLE001
                    log.debug("capture: output meters read failed", exc_info=True)
                    continue
                now = self._clock()
                target = tracker.observe(now, snapshot.peaks, snapshot.default)
                if target is None or self._stop.is_set():
                    continue
                if self._switch(target):
                    tracker.moved(target, now)
                else:
                    tracker.failed(target, now)
        finally:
            try:
                meters.close()
            except Exception:  # noqa: BLE001
                log.debug("capture: output meters close failed", exc_info=True)
