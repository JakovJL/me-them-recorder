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
        if self._configuration_locked(ignore_analysis_jobs=True):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        # SoundCheck is resolved through the root module at call time: tests
        # monkeypatch ``gui.web_api.SoundCheck`` and the patch must apply here.
        import gui.web_api as _root

        mode_key = capture_mode(self.settings.mode)
        two_channel = mode_key in ("call", "online")
        # Auto system sound follows the current Windows output, as Start does.
        if two_channel and self.settings.loopback_auto:
            self._populate_devices()
            self._put("devices", self._device_state())
        mic = self._choice_info("mic", self._current_device_label("mic"))
        loopback = (
            self._choice_info("loopback", self._current_device_label("loopback"))
            if two_channel else None
        )
        if mic is None and loopback is None:
            return {"ok": False, "error": msg("error.selectMic")}

        last_emit: dict[str, float] = {}
        peak: dict[str, float] = {}

        def on_rms(label: str, rms: float) -> None:
            # Runs on an audio thread: keep the loudest block of each short
            # window and publish it, so quick syllables are not dropped.
            peak[label] = max(peak.get(label, 0.0), float(rms))
            now = time.monotonic()
            if now - last_emit.get(label, 0.0) < SOUND_CHECK_EMIT_SECONDS:
                return
            last_emit[label] = now
            level = round(level_from_rms(peak.pop(label, 0.0)), 3)
            self._put("sound_check_level", {"channel": label, "level": level})

        check = _root.SoundCheck()
        errors = check.start(mic, loopback, on_rms)
        channels = check.channels
        if not channels:
            check.stop()
            message = next(iter(errors.values()), "")
            return {"ok": False, "error": msg("error.micTestFailed", message=message)}
        # A recording that began while the devices were opening owns them.
        if self._configuration_locked(ignore_analysis_jobs=True):
            check.stop()
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        self._sound_check = check
        return {"ok": True, "channels": channels}

    def sound_check_stop(self) -> dict:
        """Close the probes (idempotent: no check running means success)."""
        with self._sound_check_guard():
            check = getattr(self, "_sound_check", None)
            if check is not None:
                self._sound_check = None
                check.stop()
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
