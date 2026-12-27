"""Sound levels around a recording, for the recorder's conversation disc.

Two read-only helpers: the sound check (levels of the selected devices
before Start, nothing recorded) and the capture envelope (the per-second
level history of the recording in progress, so a view that was closed or
hidden can redraw the whole trace).
"""
from __future__ import annotations

import logging
import threading
import time

from config import capture_mode
from gui.webapi.admission import Action
from gui.webapi._common import level_from_rms, msg

log = logging.getLogger(__name__)

# Levels reach the UI at most this often per channel.
SOUND_CHECK_EMIT_SECONDS = 0.05
# A day of one-second buckets: a guard, not a product limit.
ENVELOPE_MAX_SECONDS = 86_400


class SoundCheckMixin:
    """Pre-Start sound check and the live capture envelope."""

    def _sound_check_guard(self) -> threading.Lock:
        """One opener or closer at a time: Start waits for an open in flight."""
        # Created on first use: tests build the API without ``__init__``.
        return self.__dict__.setdefault("_sound_check_lock", threading.Lock())

    def sound_check_start(self) -> dict:
        """Open level probes on the devices the next recording would use."""
        with self._sound_check_guard():
            return self._sound_check_open()

    def _sound_check_open(self) -> dict:
        if getattr(self, "_sound_check", None) is not None:
            return {"ok": True, "channels": self._sound_check.channels}
        # A running summary or question does not touch the devices.
        if (not self._admit(Action.SOUND_CHECK).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        # SoundCheck is resolved through the root module at call time: tests
        # monkeypatch ``gui.web_api.SoundCheck`` and the patch must apply here.
        import gui.web_api as _root

        mode_key = capture_mode(self.settings.mode)
        two_channel = mode_key in ("call", "online")
        opened_at = time.monotonic()
        last_emit: dict[str, float] = {}
        peak: dict[str, tuple[float, list[int] | None]] = {}
        first_level: dict[str, bool] = {}

        def on_rms(label: str, rms: float, spectrum: list[int] | None = None) -> None:
            # Runs on an audio thread: keep the loudest block of each short
            # window and publish it, so quick syllables are not dropped.
            if label not in peak or rms >= peak[label][0]:
                peak[label] = (float(rms), spectrum)
            now = time.monotonic()
            if now - last_emit.get(label, 0.0) < SOUND_CHECK_EMIT_SECONDS:
                return
            last_emit[label] = now
            loudest, bands = peak.pop(label)
            payload = {"channel": label, "level": round(level_from_rms(loudest), 3)}
            if bands is not None:
                payload["spectrum"] = bands
            # Exact zeros are not a quiet room (a live microphone always
            # carries some noise): the device is muted, blocked by the
            # Windows privacy switch, or not delivering audio at all.
            if label == "me" and loudest == 0.0:
                payload["digital_silence"] = True
            self._put("sound_check_level", payload)
            if not first_level.get(label):
                first_level[label] = True
                log.info(
                    "sound check: first %s level after %.0f ms",
                    label,
                    (now - opened_at) * 1000,
                )

        # The microphone opens first, from the device list already known, and
        # reports while system sound is still being found: refreshing the
        # device list re-initialises the whole audio stack and is the slow
        # part, so the user's own voice must not wait for it.
        mic = self._choice_info("mic", self._current_device_label("mic"))
        check = _root.SoundCheck()
        errors = check.start(mic, None, on_rms) if mic is not None else {}
        loopback = None
        if two_channel:
            # Auto system sound follows the current Windows output, as Start does.
            if self.settings.loopback_auto:
                self._populate_devices()
                self._put("devices", self._device_state())
            loopback = self._choice_info("loopback", self._current_device_label("loopback"))
            if loopback is not None:
                errors.update(check.add(loopback, "them", on_rms))
        if mic is None and loopback is None:
            check.stop()
            return {"ok": False, "error": msg("error.selectMic")}
        channels = check.channels
        if not channels:
            check.stop()
            message = next(iter(errors.values()), "")
            return {"ok": False, "error": msg("error.micTestFailed", message=message)}
        # A recording that began while the devices were opening owns them.
        if (not self._admit(Action.SOUND_CHECK).ok):
            check.stop()
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        self._sound_check = check
        self._audio_devices_watch()
        return {"ok": True, "channels": channels}

    def sound_check_stop(self) -> dict:
        """Close the probes (idempotent: no check running means success)."""
        with self._sound_check_guard():
            check = getattr(self, "_sound_check", None)
            if check is not None:
                self._sound_check = None
                check.stop()
        return {"ok": True}

    def _sound_check_detach(self):
        """The running check, now the caller's to stop; waits for one opening."""
        with self._sound_check_guard():
            check, self._sound_check = getattr(self, "_sound_check", None), None
        return check

    def _sound_check_attach(self, check) -> None:
        """Give a detached check back: the recording did not start."""
        if check is None:
            return
        with self._sound_check_guard():
            if getattr(self, "_sound_check", None) is None:
                self._sound_check = check
                return
        check.stop()

    def _sound_check_follow_output(self) -> None:
        """Windows moved to another output before Start: listen to that one."""
        if getattr(self, "_sound_check", None) is None or not self.settings.loopback_auto \
                or capture_mode(self.settings.mode) not in ("call", "online"):
            return
        self._renew_devices()
        self._put("devices", self._device_state())

    def _renew_devices(self) -> None:
        """Read the device list again, with an open check left running.

        PortAudio renews its list only when no stream of its own is open, so
        the check's system sound is closed for a moment. All of it happens
        under the check's lock: PortAudio must not be renewed while Start or
        another check opens a device.
        """
        with self._sound_check_guard():
            check = getattr(self, "_sound_check", None)
            if check is not None:
                check.stop(keep="me")
            self._populate_devices()
            if check is None or capture_mode(self.settings.mode) not in ("call", "online"):
                return
            loopback = self._choice_info("loopback", self._current_device_label("loopback"))
            if loopback is not None:
                check.add(loopback, "them", check.on_rms)

    # -- window visibility --------------------------------------------------
    def _on_window_hidden(self) -> None:
        """The window left the screen: free the devices and tell the page.

        The recorder keeps a sound check open only while it is on screen.
        The page closes it itself when it notices; this is the host's own
        guarantee for hides the page may not see (hide to tray, minimize).
        """
        self._window_visible = False
        try:
            self.sound_check_stop()
        except Exception:  # noqa: BLE001 - hiding must never fail on a probe
            log.exception("sound check: closing on hide failed")
        self._put("window_visibility", {"visible": False})

    def _on_window_shown(self) -> None:
        self._window_visible = True
        self._audio_devices_watch()
        self._put("window_visibility", {"visible": True})

    def _on_hidden_to_tray(self) -> None:
        """x hid the window: free the devices; say once where the app went."""
        self._on_window_hidden()
        if self.settings.tray_hide_hint_seen:
            return
        controller = getattr(self, "_tray_controller", None)
        show = getattr(controller, "show_hide_hint", None)
        if not callable(show) or not show():
            return
        self.settings.tray_hide_hint_seen = True
        self._persist_settings()

    def configure_tray_hint(self, title: object, message: object) -> dict:
        """Localized text of the one-time hide-to-tray notice."""
        controller = getattr(self, "_tray_controller", None)
        setter = getattr(controller, "set_hide_hint", None)
        if not callable(setter):
            return {"ok": False}
        setter(str(title or ""), str(message or ""))
        return {"ok": True}

    # -- capture envelope ---------------------------------------------------
    def _note_capture_envelope(self, session, elapsed: float, health: dict) -> None:
        """Fold the clock's current levels into one-second buckets."""
        envelope = getattr(self, "_capture_envelope", None)
        if envelope is None or envelope["session"] is not session:
            envelope = {
                "session": session,
                "me": [],
                "them": [] if health.get("them") is not None else None,
            }
            self._capture_envelope = envelope
        # A paused capture keeps its clock still: levels read meanwhile belong
        # to no moment of the recording.
        if getattr(getattr(session, "state", None), "name", "") != "RECORDING":
            return
        try:
            index = int(max(0.0, float(elapsed)))
        except (TypeError, ValueError):
            return
        if index >= ENVELOPE_MAX_SECONDS:
            return
        for label in ("me", "them"):
            track = envelope[label]
            channel = health.get(label)
            if track is None or not channel:
                continue
            if len(track) <= index:
                track.extend([0] * (index + 1 - len(track)))
            level = int(round(100 * float(channel.get("level") or 0.0)))
            if level > track[index]:
                track[index] = level

    def get_capture_envelope(self) -> dict:
        """Level history (0–100, one value per second) of the current capture."""
        session = getattr(self, "session", None)
        envelope = getattr(self, "_capture_envelope", None)
        if session is None or envelope is None or envelope["session"] is not session:
            return {"ok": True, "active": False, "step": 1, "me": [], "them": None}
        them = envelope["them"]
        return {
            "ok": True,
            "active": True,
            "step": 1,
            "me": list(envelope["me"]),
            "them": list(them) if them is not None else None,
        }
