"""Non-recording level probe of the devices a recording would use.

Opens the selected microphone and system-sound device exactly the way a
recording does (same stream classes, sample rates and channel layout) and
reports each callback block's RMS and frequency weights. No audio is
retained or written to disk.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

import numpy as np

from audio import devices
from audio.capture import CaptureError, CaptureStream, PyAudioLoopbackCaptureStream
from audio.device_kind import Used
from audio.spectrum import meter_spectrum

log = logging.getLogger(__name__)

LevelCallback = Callable[[str, float, list[int] | None], None]


class _ProbeMixin:
    """Replace chunk recording with one meter report per callback block."""

    _on_rms: LevelCallback

    def _record_samples(
        self, samples: np.ndarray, frames: int, *, overflow: bool = False,
    ) -> None:
        # Same signature as ``CaptureStream._record_samples``: the inherited
        # callbacks pass ``overflow``; a level probe has no use for it.
        if not self._active:
            return
        squared = samples.astype(np.float32)
        np.square(squared, out=squared)
        rms = float(np.sqrt(np.mean(squared)) / 32768.0) if squared.size else 0.0
        # Skip the FFT below the meter floor (-60 dBFS).
        spectrum = meter_spectrum(samples, self.sample_rate) if rms > 0.001 else None
        self._on_rms(self.label, rms, spectrum)


class _InputProbe(_ProbeMixin, CaptureStream):
    def __init__(self, device: devices.DeviceInfo, label: str, on_rms: LevelCallback) -> None:
        super().__init__(device, label=label, session=None)  # type: ignore[arg-type]
        self._on_rms = on_rms


class _LoopbackProbe(_ProbeMixin, PyAudioLoopbackCaptureStream):
    def __init__(self, device: devices.DeviceInfo, label: str, on_rms: LevelCallback) -> None:
        super().__init__(device, label=label, session=None)  # type: ignore[arg-type]
        self._on_rms = on_rms


def _probe_for(device: devices.DeviceInfo, label: str, on_rms: LevelCallback):
    """Pick the stream class the way ``RecordingSession`` does."""
    if label == "them":
        if device.hostapi == "PyAudioWPatch":
            return _LoopbackProbe(device, label, on_rms)
        if device.max_input_channels <= 0:
            raise CaptureError("system sound device cannot be captured")
    return _InputProbe(device, label, on_rms)


class SoundCheck:
    """One microphone probe and, for two-channel modes, one system-sound probe."""

    def __init__(self) -> None:
        self._probes: list = []
        self._lock = threading.Lock()
        self.on_rms: Optional[LevelCallback] = None

    def start(
        self,
        mic: Optional[devices.DeviceInfo],
        loopback: Optional[devices.DeviceInfo],
        on_rms: LevelCallback,
    ) -> dict[str, str]:
        """Open the probes; return ``{label: error}`` for each one that failed.

        A channel that opened keeps reporting even when the other failed, so
        a broken system-sound device never hides a working microphone.
        """
        errors: dict[str, str] = {}
        with self._lock:
            if self._probes:
                return errors
        for label, device in (("me", mic), ("them", loopback)):
            if device is not None:
                errors.update(self.add(device, label, on_rms))
        return errors

    def add(
        self,
        device: devices.DeviceInfo,
        label: str,
        on_rms: LevelCallback,
    ) -> dict[str, str]:
        """Open one more probe; ``{label: error}`` when it did not open.

        Lets the microphone report while system sound is still being found.
        """
        with self._lock:
            self.on_rms = on_rms
            if any(probe.label == label for probe in self._probes):
                return {}
            try:
                probe = _probe_for(device, label, on_rms)
                probe.open()
            except CaptureError as exc:
                log.warning("sound check: %s did not open: %s", label, exc)
                return {label: str(exc)}
            self._probes.append(probe)
        return {}

    @property
    def channels(self) -> list[str]:
        with self._lock:
            return [probe.label for probe in self._probes]

    def devices_in_use(self, auto_them: bool, two_channel: bool) -> Used:
        """Which endpoints the open probes listen to."""
        with self._lock:
            probes = {probe.label: probe for probe in self._probes}
        mic, loopback = probes.get("me"), probes.get("them")
        return Used(
            me="" if mic is None else mic.endpoint_in_use(),
            them=(() if loopback is None else (loopback.endpoint_in_use(),)) if two_channel else None,
            auto_me=mic is None or mic.follows_windows, auto_them=auto_them,
        )

    def stop(self, keep: Optional[str] = None) -> None:
        """Close the probes, all but the one of channel ``keep``."""
        with self._lock:
            probes = [probe for probe in self._probes if probe.label != keep]
            self._probes = [probe for probe in self._probes if probe.label == keep]
        for probe in probes:
            try:
                probe.close()
            except Exception:  # noqa: BLE001 - closing a probe must never raise
                log.exception("sound check: closing %s failed", probe.label)
