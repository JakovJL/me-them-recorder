"""Audio device enumeration (plan item 2).

We need three kinds of devices:
  - microphone inputs (any host API)
  - WASAPI loopback inputs exposed by PyAudioWPatch
  - a Stereo Mix fallback when the driver exposes one as a real input

Windows specifics make this fiddly:
  - python-sounddevice lists WASAPI output endpoints, but cannot open those
    output-only devices as InputStream loopbacks. PyAudioWPatch provides the
    actual loopback-capable virtual input devices.
  - Bluetooth HFP hands-free devices do NOT expose loopback; the user must be
    told this clearly instead of getting a cryptic PortAudio error.

This module is dependency-light: sounddevice is imported lazily so the rest
of the app (tests, settings) keeps working if PortAudio isn't available.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

# PortAudio reads its device list once, and only with all of its streams
# closed can it read it again: a microphone connected later is unknown to it
# until then. The lock keeps a renewal apart from everything that reads the
# list, the count of streams apart from everything that opens one. This is
# about sounddevice; PyAudioWPatch has a PortAudio of its own.
_portaudio = threading.RLock()
_streams = 0
_renewals = 0


@dataclass(frozen=True)
class DeviceInfo:
    """A normalized, serializable view of an audio device."""

    index: int                 # sounddevice index, or -1 for "PA default"
    name: str
    hostapi: str               # 'WASAPI', 'MME', 'DirectSound', 'ASIO', ...
    max_input_channels: int
    max_output_channels: int
    default_sample_rate: float
    is_loopback: bool = False  # True for WASAPI output endpoints used as input

    @property
    def label(self) -> str:
        """Human-friendly label for the GUI dropdown."""
        kind = "loopback" if self.is_loopback else "input"
        return f"{self.name}  [{self.hostapi} / {kind}]"


class DeviceError(RuntimeError):
    """Raised when audio devices cannot be enumerated or opened.

    Distinct from generic OSError so the GUI can surface a friendly message.
    """


# ---------------------------------------------------------------------------
# sounddevice backend
# ---------------------------------------------------------------------------

def _sd() -> Any:
    """Import sounddevice lazily; raise DeviceError if unavailable."""
    try:
        import sounddevice  # type: ignore
    except OSError as exc:  # PortAudio DLL missing
        raise DeviceError(
            "PortAudio не найден (sounddevice не загрузил DLL). "
            "Установите sounddevice через pip install sounddevice."
        ) from exc
    return sounddevice


def _hostapi_name(hostapi_index: int) -> str:
    sd = _sd()
    try:
        return sd.query_hostapis(hostapi_index)["name"]
    except (IndexError, KeyError, OSError):
        return f"api#{hostapi_index}"


def list_input_devices() -> list[DeviceInfo]:
    """Return all devices that can record (max_input_channels > 0).

    Includes WASAPI loopback endpoints (marked is_loopback=True) so the GUI
    can present them in the system-audio dropdown. We do NOT mark regular
    microphones as loopback.
    """
    sd = _sd()
    with _portaudio:
        try:
            devices = sd.query_devices()
        except OSError as exc:
            raise DeviceError(f"Не удалось получить список устройств: {exc}") from exc

        out: list[DeviceInfo] = []
        for idx, dev in enumerate(devices):
            if dev["max_input_channels"] < 1:
                continue
            out.append(
                DeviceInfo(
                    index=idx,
                    name=str(dev["name"]),
                    hostapi=_hostapi_name(dev["hostapi"]),
                    max_input_channels=int(dev["max_input_channels"]),
                    max_output_channels=int(dev["max_output_channels"]),
                    default_sample_rate=float(dev["default_samplerate"]),
                    is_loopback=False,
                )
            )
    return out


def stream_opening() -> None:
    """Before a sounddevice stream is opened: the list stays as it is."""
    global _streams
    with _portaudio:
        _streams += 1


def stream_closed() -> None:
    """After such a stream was closed, or did not open."""
    global _streams
    with _portaudio:
        _streams -= 1


def open_streams() -> int:
    """How many sounddevice streams are open or being opened."""
    return _streams


def renew_inputs() -> bool:
    """Read the microphones again (about 30 ms); ``False`` while a stream is open."""
    global _renewals
    sd = _sd()
    with _portaudio:
        if _streams:
            return False
        _renewals += 1
        try:
            sd._terminate()
        except sd.PortAudioError:  # an earlier renewal stopped half-way
            log.debug("devices: PortAudio was not running", exc_info=True)
        try:
            sd._initialize()
        except sd.PortAudioError as exc:
            raise DeviceError(f"Не удалось обновить список устройств: {exc}") from exc
    return True


def current(device: DeviceInfo) -> DeviceInfo:
    """``device`` with its place in the present list: a renewed one is numbered anew."""
    if not _renewals:
        return device
    same = [item for item in list_input_devices()
            if (item.name, item.hostapi) == (device.name, device.hostapi)]
    if not same:
        raise DeviceError("устройство не подключено")
    return next((item for item in same if item.index == device.index), same[0])


def list_loopback_devices() -> list[DeviceInfo]:
    """Return devices that the capture layer can actually record.

    PyAudioWPatch is the primary Windows backend.  If it is unavailable, a
    driver-provided Stereo Mix input remains usable through sounddevice.  We
    intentionally do not advertise sounddevice's output-only WASAPI devices:
    opening those as InputStream is what previously made Call mode fail.
    """
    patched = _pyaudiowpatch_loopback_devices()
    if patched:
        return patched

    stereo_mix_hints = ("STEREO MIX", "СТЕРЕО МИКШЕР", "WHAT U HEAR")
    fallback: list[DeviceInfo] = []
    for dev in list_input_devices():
        if any(hint in dev.name.upper() for hint in stereo_mix_hints):
            fallback.append(
                DeviceInfo(
                    index=dev.index,
                    name=dev.name,
                    hostapi=dev.hostapi,
                    max_input_channels=dev.max_input_channels,
                    max_output_channels=dev.max_output_channels,
                    default_sample_rate=dev.default_sample_rate,
                    is_loopback=True,
                )
            )
    if fallback:
        log.warning("devices: PyAudioWPatch недоступен, используется Stereo Mix")
    return fallback


# ---------------------------------------------------------------------------
# pyaudiowpatch fallback
# ---------------------------------------------------------------------------

def _pyaudiowpatch_loopback_devices() -> list[DeviceInfo]:
    """Fallback loopback enumeration via PyAudioWPatch.

    PyAudioWPatch is a PyAudio fork with WASAPI loopback support. Devices are
    returned with their PyAudio index, which capture.py must pass to a
    PyAudio (not sounddevice) stream. The DeviceInfo.hostapi carries the
    string 'PyAudioWPatch' so capture.py can pick the right backend.

    PyAudioWPatch is an OPTIONAL dependency. If it isn't installed we return
    an empty list (the GUI shows "no loopback") rather than crashing — the
    user can still record mic-only / Room mode without it.

    If it IS installed but fails to load (corrupt DLL, PortAudio mismatch),
    we raise DeviceError so the user gets a diagnostic message instead of a
    silent "no loopback" — that case needs attention, not silent degradation.
    """
    try:
        import pyaudiowpatch as pyaudio  # type: ignore
    except ImportError:
        log.info(
            "devices: pyaudiowpatch не установлен — loopback недоступен. "
            "Установите опционально: pip install PyAudioWPatch"
        )
        return []
    except OSError as exc:
        # Package is installed but its DLL failed to load (PortAudio mismatch,
        # corrupt install, etc.). This is fixable by the user, so surface it
        # rather than silently returning [].
        raise DeviceError(
            f"PyAudioWPatch установлен, но не загрузился ({exc}). "
            f"Переустановите: pip install --force-reinstall PyAudioWPatch"
        ) from exc

    try:
        pa = pyaudio.PyAudio()
    except Exception as exc:
        raise DeviceError(
            f"Не удалось инициализировать PyAudioWPatch ({exc}). "
            "Режим «Комната» с микрофоном остаётся доступен."
        ) from exc
    out: list[DeviceInfo] = []
    try:
        default_loopback_index = None
        default_getter = getattr(pa, "get_default_wasapi_loopback", None)
        if callable(default_getter):
            try:
                default_loopback_index = int(default_getter()["index"])
            except Exception:
                log.debug("devices: default WASAPI loopback unavailable", exc_info=True)
        try:
            loopbacks = _get_loopback_list(pa)
        except Exception as exc:
            raise DeviceError(
                f"Не удалось получить loopback-устройства PyAudioWPatch ({exc})."
            ) from exc
        # Defensive: some PyAudioWPatch versions return a single device dict.
        # If we got a mapping, iterating would yield its string keys; detect
        # and normalize to a one-element list.
        if isinstance(loopbacks, dict):
            loopbacks = [loopbacks]
        for dev in loopbacks:
            if not isinstance(dev, dict) or "name" not in dev or "index" not in dev:
                continue
            out.append(
                DeviceInfo(
                    index=int(dev["index"]),
                    name=str(dev["name"]),
                    hostapi="PyAudioWPatch",
                    max_input_channels=int(dev.get("maxInputChannels", 0)),
                    max_output_channels=int(dev.get("maxOutputChannels", 0)),
                    default_sample_rate=float(dev.get("defaultSampleRate", 48000.0)),
                    is_loopback=True,
                )
            )
        out = _prefer_default_loopback(out, default_loopback_index)
    finally:
        try:
            pa.terminate()
        except Exception:
            log.debug("devices: PyAudioWPatch terminate failed", exc_info=True)
    return out


def _prefer_default_loopback(
    candidates: list[DeviceInfo], default_index: int | None,
) -> list[DeviceInfo]:
    """Put the loopback matching Windows' current output device first."""
    if default_index is None:
        return candidates
    return sorted(candidates, key=lambda device: device.index != default_index)


def _get_loopback_list(pa: Any) -> list[dict]:
    """Resolve loopback device list across PyAudioWPatch API variants."""
    getter = getattr(pa, "get_loopback_device_info_generator", None)
    if callable(getter):
        return list(getter())
    # Older / alternate API: filter the full device generator.
    return [
        d for d in pa.get_device_info_generator()
        if d.get("isLoopbackDevice")
    ]


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------

