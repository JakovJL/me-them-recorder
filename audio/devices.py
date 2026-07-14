"""Audio device enumeration (plan item 2).

We need three kinds of devices:
  - microphone inputs (any host API)
  - WASAPI loopback "inputs" (an output device captured as if it were input)
  - a fallback path via pyaudiowpatch if sounddevice cannot open loopback

Windows specifics make this fiddly:
  - WASAPI loopback devices are output endpoints exposed as inputs. sounddevice
    lists them under hostapi 'WASAPI' with max_output_channels > 0. To record
    one, we open it as an InputStream with the device's output endpoint.
  - Bluetooth HFP hands-free devices do NOT expose loopback; the user must be
    told this clearly instead of getting a cryptic PortAudio error.

This module is dependency-light: sounddevice is imported lazily so the rest
of the app (tests, settings) keeps working if PortAudio isn't available.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

# Sentinel returned by input/loopback helpers when no device matches. Callers
# should treat None as "use PortAudio default" and -1 as "no loopback found".
NO_DEVICE = -1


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


def list_loopback_devices() -> list[DeviceInfo]:
    """Return WASAPI loopback devices (outputs captured as inputs).

    On Windows with sounddevice + WASAPI, loopback endpoints show up as
    devices with max_output_channels > 0 on the WASAPI host API. We mark
    them is_loopback=True. We prefer these over the pyaudiowpatch fallback
    because sounddevice shares the PortAudio session already used for the
    mic, avoiding two separate audio stacks.

    If WASAPI isn't present (non-Windows, or no WASAPI devices), we fall
    back to pyaudiowpatch via _pyaudiowpatch_loopback_devices().
    """
    sd = _sd()
    try:
        hostapis = sd.query_hostapis()
    except OSError as exc:
        raise DeviceError(f"Не удалось получить host APIs: {exc}") from exc

    wasapi_idx = None
    for i, api in enumerate(hostapis):
        # PortAudio on Windows labels this host API 'Windows WASAPI', not
        # 'WASAPI' — match by substring so we don't miss it (regression: the
        # exact-match check used to fail and fall through to pyaudiowpatch).
        if "WASAPI" in str(api["name"]).upper():
            wasapi_idx = i
            break

    if wasapi_idx is None:
        log.info("devices: WASAPI не найден, fallback на pyaudiowpatch для loopback")
        return _pyaudiowpatch_loopback_devices()

    out: list[DeviceInfo] = []
    try:
        devices = sd.query_devices()
    except OSError as exc:
        raise DeviceError(f"Не удалось получить список устройств: {exc}") from exc

    for dev_idx in hostapis[wasapi_idx]["devices"]:
        if dev_idx < 0 or dev_idx >= len(devices):
            continue
        dev = devices[dev_idx]
        # Loopback = a WASAPI output endpoint we can capture. We require an
        # output endpoint; max_input_channels may be 0 for pure speakers,
        # which is exactly the loopback case.
        if dev["max_output_channels"] < 1:
            continue
        out.append(
            DeviceInfo(
                index=dev_idx,
                name=str(dev["name"]),
                hostapi="WASAPI",
                max_input_channels=int(dev["max_input_channels"]),
                max_output_channels=int(dev["max_output_channels"]),
                default_sample_rate=float(dev["default_samplerate"]),
                is_loopback=True,
            )
        )

    if not out:
        log.info("devices: WASAPI loopback пуст, fallback на pyaudiowpatch")
        return _pyaudiowpatch_loopback_devices()
    return out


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

    pa = pyaudio.PyAudio()
    out: list[DeviceInfo] = []
    try:
        loopbacks = _get_loopback_list(pa)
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
    finally:
        pa.terminate()
    return out


def _get_loopback_list(pa: Any) -> list[dict]:
    """Resolve loopback device list across PyAudioWPatch API variants."""
    getter = getattr(pa, "get_loopback_device_info", None)
    if callable(getter):
        try:
            return list(getter())
        except TypeError:
            # Some versions return a single dict; wrap it.
            return [getter()]
    # Older / alternate API: filter the full device generator.
    return [
        d for d in pa.get_device_info_generator()
        if d.get("isLoopbackDevice")
    ]


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------

def check_loopback_compatible(device: DeviceInfo | None) -> str | None:
    """Return a human-readable reason if a device likely can't loopback.

    Used by the GUI to warn early (Bluetooth HFP, etc.) per plan item 2.
    Returns None if the device looks fine for loopback.
    """
    if device is None:
        return None
    name_upper = device.name.upper()
    # Common Bluetooth hands-free profile names expose only telephony audio
    # (8/16 kHz mono) and don't provide a real loopback endpoint.
    bluetooth_hints = ("HANDS-FREE", "HEADSET", "HFP", "BLE")
    if any(h in name_upper for h in bluetooth_hints):
        return (
            f"«{device.name}» похоже на Bluetooth-гарнитуру (HFP). "
            "Запись системного звука с неё, как правило, невозможна — "
            "выберите реальные динамики/наушники как устройство loopback."
        )
    return None
