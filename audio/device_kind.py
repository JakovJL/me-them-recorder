"""What the recording's devices are: a headset, built-in speakers, a display.

Windows describes every endpoint itself (form factor, the jack behind it, the
physical device it belongs to), so nothing here is guessed from a name. The
recorder's disc puts headphones on when Windows sees them and lights them up
when the recording really uses them (REC-008).

Pure data: ``audio.output_meters.OutputMeters.devices`` reads it from Windows.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

# ``EndpointFormFactor`` values of PKEY_AudioEndpoint_FormFactor.
_SPEAKERS, _HEADPHONES, _HEADSET, _HANDSET, _DISPLAY = 1, 3, 5, 6, 9
# KSNODETYPE_MICROPHONE_ARRAY: only built-in microphones are arrays.
_ARRAY = "dff21be5-f70f-11d0-b917-00a0c9223196"
# The container of everything that is part of the computer itself.
_COMPUTER = "00000000-0000-0000-ffff-ffffffffffff"
# MME cuts device names at this many characters.
_MME_NAME_LENGTH = 31

# Stands for "whatever Windows uses now" where a device is named.
WINDOWS_DEFAULT = "windows-default"


@dataclass(frozen=True)
class Endpoint:
    """One active playback or capture endpoint as Windows describes it."""

    id: str
    name: str
    form: Optional[int] = None
    jack: str = ""
    container: str = ""
    adapter: str = ""


@dataclass(frozen=True)
class Devices:
    """The active endpoints and the two Windows uses by default."""

    outputs: tuple[Endpoint, ...] = ()
    microphones: tuple[Endpoint, ...] = ()
    output: Optional[Endpoint] = None
    microphone: Optional[Endpoint] = None


@dataclass(frozen=True)
class Used:
    """What is being listened to, by endpoint id or name.

    ``me`` is ``""`` when no microphone is read right now; ``them`` is ``None``
    for a recording of the microphone alone. ``auto_*``: the user left the
    choice to Windows, so another device is followed.
    """

    me: str = WINDOWS_DEFAULT
    them: Optional[tuple[str, ...]] = (WINDOWS_DEFAULT,)
    auto_me: bool = True
    auto_them: bool = True


def on_ears(output: Optional[Endpoint]) -> bool:
    return output is not None and output.form in (_HEADPHONES, _HEADSET, _HANDSET)


def output_kind(output: Optional[Endpoint]) -> str:
    """``headphones``, ``speakers``, ``display`` or ``other``."""
    if on_ears(output):
        return "headphones"
    form = None if output is None else output.form
    return {_SPEAKERS: "speakers", _DISPLAY: "display"}.get(form, "other")


def microphone_kind(microphone: Optional[Endpoint], outputs: Iterable[Endpoint] = ()) -> str:
    """``headset``, ``built_in``, ``external`` or ``other`` (Windows does not say).

    A headset in a 3.5 mm jack is two endpoints with separate containers, so
    it is recognized by the sound card it shares with the headphones. Some
    drivers count a jack as part of the computer; then a plain microphone
    could be either one and is not claimed to be a headset's.
    """
    if microphone is None:
        return "other"
    if microphone.form == _HEADSET:
        return "headset"
    if microphone.jack == _ARRAY:
        return "built_in"
    if microphone.container in ("", _COMPUTER):
        return "other"
    for output in outputs:
        if on_ears(output) and (
            output.container == microphone.container
            or (output.adapter and output.adapter == microphone.adapter)
        ):
            return "headset"
    return "external"


def find(endpoints: Iterable[Endpoint], key: str) -> Optional[Endpoint]:
    """The endpoint with this id or name; MME names may be cut short."""
    endpoints = tuple(endpoints)
    for endpoint in endpoints:
        if key and key in (endpoint.id, endpoint.name):
            return endpoint
    if len(key) >= _MME_NAME_LENGTH:
        matches = [endpoint for endpoint in endpoints if endpoint.name.startswith(key)]
        if len(matches) == 1:
            return matches[0]
    return None


def describe(devices: Devices, used: Used) -> dict:
    """What the recorder shows about its devices (the ``audio_devices`` event).

    ``worn``/``boom`` say what is connected: headphones, and a microphone on
    them. ``on`` says the recording uses it. ``moving`` marks a channel that
    has not reached the device Windows moved to yet.
    """
    microphone = (devices.microphone if used.me == WINDOWS_DEFAULT
                  else find(devices.microphones, used.me))
    mic_kind = microphone_kind(microphone, devices.outputs)
    boom = "headset" in (mic_kind, microphone_kind(devices.microphone, devices.outputs))
    me = {
        "kind": mic_kind,
        "name": microphone.name if microphone else "",
        "on": mic_kind == "headset",
        "moving": used.auto_me and devices.microphone is not None and microphone != devices.microphone,
    }
    them = None
    if used.them is not None:
        heard = [output for output in (
            devices.output if key == WINDOWS_DEFAULT else find(devices.outputs, key)
            for key in used.them
        ) if output is not None]
        shown = devices.output if devices.output in heard else next(iter(heard), None)
        them = {
            "kind": output_kind(shown),
            "name": shown.name if shown else "",
            "on": any(on_ears(output) for output in heard),
            "moving": used.auto_them and devices.output is not None and devices.output not in heard,
        }
    return {
        "worn": boom or on_ears(devices.output) or bool(them and them["on"]),
        "boom": boom,
        "me": me,
        "them": them,
        "auto": {"me": used.auto_me, "them": used.auto_them},
    }
