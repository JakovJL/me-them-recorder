"""Which devices the recorder listens to, for the headset on the disc (REC-008).

One thread looks twice a second while the window is on screen or a recording
runs, and publishes ``audio_devices`` when the picture changed: what Windows
offers now, what is really listened to, and when a recording moved between
them. Before Start it also lets the level meter follow a new Windows output:
PortAudio renews its device list only when its streams are closed, so a
headset plugged in later would stay invisible to the meter (BUG-116).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Optional

from audio.device_kind import WINDOWS_DEFAULT, Used, describe
from config import capture_mode
from gui.webapi._common import device_identity, msg
from gui.webapi.admission import Action

log = logging.getLogger(__name__)

WATCH_SECONDS = 0.5
# The microphone and the sound of one headset move seconds apart: one mark.
MARK_MERGE_SECONDS = 6.0


@dataclass
class _Watch:
    """What the watcher already knows."""

    looked: Optional[tuple] = None
    idle: tuple = (None, None)  # the settings behind the last idle answer, and it
    output: Optional[str] = None
    picture: Optional[dict] = None
    session: Optional[object] = None
    on: tuple = ()
    marks: list[float] = field(default_factory=list)


class AudioDevicesMixin:
    """The ``audio_devices`` event and the way back to the Windows devices."""

    # -- the thread ----------------------------------------------------------
    def _audio_devices_watch(self) -> None:
        """Start watching, or look again at once."""
        # Created on first use: tests build the API without ``__init__``.
        lock = self.__dict__.setdefault("_audio_devices_lock", threading.Lock())
        wake = self.__dict__.setdefault("_audio_devices_wake", threading.Event())
        wake.set()
        with lock:
            thread = self.__dict__.get("_audio_devices_thread")
            if thread is not None and thread.is_alive():
                return
            self._audio_devices_thread = threading.Thread(
                target=self._run_audio_devices, args=(wake,), name="audio-devices", daemon=True,
            )
            self._audio_devices_thread.start()

    def _audio_devices_wanted(self) -> bool:
        if getattr(self, "_closing", False):
            return False
        return getattr(self, "_window_visible", True) or self._audio_devices_session() is not None

    def _run_audio_devices(self, wake: threading.Event) -> None:
        try:
            from audio.output_meters import OutputMeters

            meters = OutputMeters()  # COM is per thread
        except Exception:  # noqa: BLE001 - the disc then shows no headset
            log.info("audio devices: not watched", exc_info=True)
            return
        while True:
            # A hidden, idle app sleeps until the window or a recording is back.
            wake.wait(WATCH_SECONDS if self._audio_devices_wanted() else None)
            wake.clear()
            if not self._audio_devices_wanted():
                continue
            try:
                self._audio_devices_look(meters)
            except Exception:  # noqa: BLE001 - a device is just coming or going
                log.debug("audio devices: unreadable", exc_info=True)

    # -- one look --------------------------------------------------------------
    def _audio_devices_known(self) -> _Watch:
        return self.__dict__.setdefault("_audio_devices_state", _Watch())

    def _audio_devices_session(self):
        session = getattr(self, "session", None)
        state = getattr(getattr(session, "state", None), "name", "")
        return session if state in ("RECORDING", "PAUSED") else None

    def _audio_devices_used(self, session) -> Used:
        if session is not None:
            return session.devices_in_use()
        two_channel = capture_mode(self.settings.mode) in ("call", "online")
        automatic = bool(self.settings.loopback_auto)
        check = getattr(self, "_sound_check", None)
        if check is not None:
            return check.devices_in_use(automatic, two_channel)
        # Nothing is open: what the next recording would use.
        labels = self._current_device_label("mic"), self._current_device_label("loopback")
        watch = self._audio_devices_known()
        if watch.idle[0] != (labels, two_channel, automatic):
            watch.idle = (labels, two_channel, automatic), self._audio_devices_chosen(
                *labels, two_channel, automatic,
            )
        return watch.idle[1]

    def _audio_devices_chosen(self, mic_label: str, loopback_label: str, two_channel: bool, automatic: bool) -> Used:
        from audio import mic_mode
        from audio.output_follow import endpoint_name

        mic = self._choice_info("mic", mic_label)
        follows = mic is None or mic_mode.follows_default(mic)
        loopback = self._choice_info("loopback", loopback_label)
        chosen = () if loopback is None else (endpoint_name(loopback.name),)
        return Used(
            me=WINDOWS_DEFAULT if follows else mic.name,
            them=None if not two_channel else (WINDOWS_DEFAULT,) if automatic else chosen,
            auto_me=follows, auto_them=automatic,
        )

    def _audio_devices_look(self, meters) -> None:
        """Publish the picture of the devices when it is not the last one."""
        watch = self._audio_devices_known()
        session = self._audio_devices_session()
        output = meters.default_output_id()
        looked = (output, meters.default_input_id(), self._audio_devices_used(session), id(session))
        if looked == watch.looked:
            return
        if session is None and watch.output not in (None, output):
            self._sound_check_follow_output()
            looked = (*looked[:2], self._audio_devices_used(None), looked[3])
        picture = describe(meters.devices(), looked[2])
        self._audio_devices_mark(watch, session, picture)
        picture["marks"] = list(watch.marks)
        watch.looked, watch.output = looked, output
        if picture != watch.picture:
            watch.picture = picture
            self._put("audio_devices", picture)

    @staticmethod
    def _audio_devices_mark(watch: _Watch, session, picture: dict) -> None:
        """Note when a recording moved to the headset or away from it."""
        if session is None:
            return
        on = (picture["me"]["on"], bool(picture["them"] and picture["them"]["on"]))
        if session is not watch.session:
            watch.session, watch.marks = session, []
        elif on != watch.on:
            at = float(session.elapsed())
            if not watch.marks or at - watch.marks[-1] > MARK_MERGE_SECONDS:
                watch.marks.append(round(at, 1))
        watch.on = on

    # -- bridge ----------------------------------------------------------------
    def use_windows_devices(self) -> dict:
        """Leave both devices to Windows again, so a headset is followed."""
        if not self._admit(Action.CAPTURE_CONFIG).ok:
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        from audio import mic_mode

        mapper = next((choice.info for choice in self._input_choices
                       if choice.info is not None and mic_mode.follows_default(choice.info)), None)
        if mapper is None:
            return {"ok": False, "error": msg("error.selectMic")}
        self.settings.input_device = device_identity(mapper)
        self.settings.loopback_auto = True
        self._persist_settings()
        self._put("devices", self._device_state())
        self._audio_devices_watch()
        return {"ok": True}
