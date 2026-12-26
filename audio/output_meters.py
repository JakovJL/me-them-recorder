"""Live output levels of every Windows playback device (Core Audio, ctypes).

The "them" channel records one WASAPI loopback endpoint. Which endpoint the
call is actually playing on is not always the Windows default output: the
default can change after Start (a headset connects), and call apps may play
to a device of their own choosing (the communications default or an
explicit speaker selection). ``OutputMeters`` reads the current peak level
of each active render endpoint through ``IAudioMeterInformation`` so the
capture can tell where sound is really playing, without opening any audio
stream.

Raw COM through ctypes keeps the app free of comtypes/pycaw. All COM calls
must happen on the thread that created the ``OutputMeters`` instance.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import uuid
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Callable, Optional

from audio.device_kind import Devices, Endpoint

log = logging.getLogger(__name__)

_E_RENDER = 0
_E_CAPTURE = 1
_E_CONSOLE = 0
_DEVICE_STATE_ACTIVE = 0x1
_STGM_READ = 0
_CLSCTX_ALL = 0x17
_COINIT_MULTITHREADED = 0x0
_VT_UI4 = 19
_VT_LPWSTR = 31
_VT_CLSID = 72
_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106: thread already in another apartment


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> _GUID:
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    # vt + three reserved words, then the value union (pointer-sized and
    # padded to 16 bytes on x64, 8 on x86).
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("reserved1", wintypes.WORD),
        ("reserved2", wintypes.WORD),
        ("reserved3", wintypes.WORD),
        ("pointer", ctypes.c_void_p),
        ("padding", ctypes.c_void_p),
    ]


_CLSID_MM_DEVICE_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IID_IMM_DEVICE_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_IID_IAUDIO_METER_INFORMATION = _guid("C02216F6-8C67-4B5B-9D00-D008E73E0064")
_IID_IAUDIO_SESSION_MANAGER2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
_IID_IAUDIO_SESSION_CONTROL2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
_AUDIO_SESSION_STATE_ACTIVE = 1
_PKEY_DEVICE_FRIENDLY_NAME = _PROPERTYKEY(
    _guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14,
)
_PKEY_INTERFACE_FRIENDLY_NAME = _PROPERTYKEY(
    _guid("026E516E-B814-414B-83CD-856D6FEF4822"), 2,
)
_PKEY_FORM_FACTOR = _PROPERTYKEY(_guid("1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E"), 0)
_PKEY_JACK_SUBTYPE = _PROPERTYKEY(_guid("1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E"), 8)
_PKEY_CONTAINER_ID = _PROPERTYKEY(_guid("8C7ED206-3F8A-4827-B3AB-AE9E1FAEFC6C"), 2)


@dataclass(frozen=True)
class OutputSnapshot:
    """Peak level (0..1) per active playback endpoint, by friendly name."""

    peaks: dict[str, float] = field(default_factory=dict)
    default: Optional[str] = None  # current Windows default output, if any


def _call(pointer: ctypes.c_void_p, index: int, restype, *args):
    """Call vtable method ``index`` of the COM interface at ``pointer``."""
    argtypes = [ctypes.c_void_p]
    values = [pointer]
    for argtype, value in args:
        argtypes.append(argtype)
        values.append(value)
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(restype, *argtypes)
    return prototype(vtable[index])(*values)


def _release(pointer: ctypes.c_void_p) -> None:
    if pointer:
        _call(pointer, 2, wintypes.ULONG)


class OutputMeters:
    """Peak meters of all active playback endpoints.

    Create, ``read`` and ``close`` on one thread: the instance initializes
    COM for that thread and owns an ``IMMDeviceEnumerator``.
    """

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Core Audio output meters need Windows")
        self._ole32 = ctypes.windll.ole32
        self._ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        self._ole32.CoInitializeEx.restype = ctypes.c_long
        self._ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
        ]
        self._ole32.CoCreateInstance.restype = ctypes.HRESULT
        self._ole32.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]
        self._ole32.PropVariantClear.restype = ctypes.HRESULT
        self._ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self._ole32.CoTaskMemFree.restype = None
        result = self._ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        # S_OK / S_FALSE must be balanced by CoUninitialize; a thread that is
        # already in another apartment can still use COM but is not ours.
        self._uninitialize = result in (0, 1)
        if result < 0 and result != _RPC_E_CHANGED_MODE:
            raise OSError(f"CoInitializeEx failed: 0x{result & 0xFFFFFFFF:08X}")
        self._enumerator = ctypes.c_void_p()
        try:
            self._ole32.CoCreateInstance(
                ctypes.byref(_CLSID_MM_DEVICE_ENUMERATOR), None, _CLSCTX_ALL,
                ctypes.byref(_IID_IMM_DEVICE_ENUMERATOR),
                ctypes.byref(self._enumerator),
            )
        except OSError:
            self.close()
            raise

    def close(self) -> None:
        enumerator, self._enumerator = self._enumerator, ctypes.c_void_p()
        _release(enumerator)
        if self._uninitialize:
            self._uninitialize = False
            self._ole32.CoUninitialize()

    def read(self) -> OutputSnapshot:
        """Current peak of each active playback endpoint plus the default."""
        peaks: dict[str, float] = {}

        def add(name: str, device: ctypes.c_void_p) -> None:
            peaks[name] = max(peaks.get(name, 0.0), self._peak(device))

        self._each_endpoint(_E_RENDER, add)
        return OutputSnapshot(peaks=peaks, default=self._default_name())

    def microphone_readers(self, endpoint: str) -> set[int]:
        """Process ids that are reading the microphone ``endpoint`` right now."""
        readers: set[int] = set()

        def add(name: str, device: ctypes.c_void_p) -> None:
            if name == endpoint:
                readers.update(self._active_sessions(device))

        self._each_endpoint(_E_CAPTURE, add)
        return readers

    def microphones(self) -> dict[str, set[int]]:
        """Every active microphone and the process ids reading it (1.6 ms)."""
        found: dict[str, set[int]] = {}
        self._each_endpoint(
            _E_CAPTURE,
            lambda name, device: found.setdefault(name, set()).update(self._active_sessions(device)),
        )
        return found

    def _each_endpoint(self, flow: int, visit: Callable[[str, ctypes.c_void_p], None]) -> None:
        """``visit(friendly name, device)`` for every active endpoint."""
        collection = ctypes.c_void_p()
        _call(
            self._enumerator, 3, ctypes.HRESULT,
            (ctypes.c_int, flow), (wintypes.DWORD, _DEVICE_STATE_ACTIVE),
            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(collection)),
        )
        try:
            count = wintypes.UINT()
            _call(collection, 3, ctypes.HRESULT,
                  (ctypes.POINTER(wintypes.UINT), ctypes.byref(count)))
            for position in range(count.value):
                device = ctypes.c_void_p()
                try:
                    _call(
                        collection, 4, ctypes.HRESULT, (wintypes.UINT, position),
                        (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(device)),
                    )
                    name = self._friendly_name(device)
                    if name:
                        visit(name, device)
                except OSError:
                    log.debug("audio endpoint %d unreadable", position, exc_info=True)
                finally:
                    _release(device)
        finally:
            _release(collection)

    @staticmethod
    def _active_sessions(device: ctypes.c_void_p) -> set[int]:
        """Process ids of the audio sessions running on one endpoint."""
        found: set[int] = set()
        manager, sessions = ctypes.c_void_p(), ctypes.c_void_p()
        _call(
            device, 3, ctypes.HRESULT,
            (ctypes.POINTER(_GUID), ctypes.byref(_IID_IAUDIO_SESSION_MANAGER2)),
            (wintypes.DWORD, _CLSCTX_ALL), (ctypes.c_void_p, None),
            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(manager)),
        )
        try:
            _call(manager, 5, ctypes.HRESULT,
                  (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(sessions)))
            count = ctypes.c_int()
            _call(sessions, 3, ctypes.HRESULT, (ctypes.POINTER(ctypes.c_int), ctypes.byref(count)))
            for position in range(count.value):
                control, details = ctypes.c_void_p(), ctypes.c_void_p()
                try:
                    _call(sessions, 4, ctypes.HRESULT, (ctypes.c_int, position),
                          (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(control)))
                    state = ctypes.c_int()
                    _call(control, 3, ctypes.HRESULT,
                          (ctypes.POINTER(ctypes.c_int), ctypes.byref(state)))
                    if state.value != _AUDIO_SESSION_STATE_ACTIVE:
                        continue
                    _call(control, 0, ctypes.HRESULT,
                          (ctypes.POINTER(_GUID), ctypes.byref(_IID_IAUDIO_SESSION_CONTROL2)),
                          (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(details)))
                    pid = wintypes.DWORD()
                    _call(details, 14, ctypes.HRESULT,
                          (ctypes.POINTER(wintypes.DWORD), ctypes.byref(pid)))
                    if pid.value:
                        found.add(int(pid.value))
                except OSError:
                    log.debug("audio session %d unreadable", position, exc_info=True)
                finally:
                    _release(details)
                    _release(control)
        finally:
            _release(sessions)
            _release(manager)
        return found

    def _default_name(self, flow: int = _E_RENDER) -> Optional[str]:
        return self._default(flow, self._friendly_name)

    def _default(self, flow: int, read: Callable[[ctypes.c_void_p], str]) -> Optional[str]:
        device = ctypes.c_void_p()
        try:
            _call(
                self._enumerator, 4, ctypes.HRESULT,
                (ctypes.c_int, flow), (ctypes.c_int, _E_CONSOLE),
                (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(device)),
            )
            return read(device) or None
        except OSError:
            return None  # no such device at all
        finally:
            _release(device)

    def default_input_name(self) -> Optional[str]:
        """Friendly name of the current Windows default microphone."""
        return self._default_name(_E_CAPTURE)

    def default_input_id(self) -> Optional[str]:
        """Endpoint id of the current Windows default microphone."""
        return self._default(_E_CAPTURE, self._identifier)

    def _identifier(self, device: ctypes.c_void_p) -> str:
        text = ctypes.c_void_p()
        _call(device, 5, ctypes.HRESULT,
              (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(text)))
        try:
            return ctypes.wstring_at(text) if text else ""
        finally:
            self._ole32.CoTaskMemFree(text)

    def default_output_id(self) -> Optional[str]:
        """Endpoint id of the current Windows default output."""
        return self._default(_E_RENDER, self._identifier)

    def devices(self) -> Devices:
        """Every active endpoint with its kind, and the Windows defaults (3 ms)."""
        found: dict[int, tuple[Endpoint, ...]] = {}
        for flow in (_E_RENDER, _E_CAPTURE):
            endpoints: list[Endpoint] = []
            self._each_endpoint(
                flow, lambda name, device, into=endpoints: into.append(self._endpoint(name, device)),
            )
            found[flow] = tuple(endpoints)

        def default(flow: int) -> Optional[Endpoint]:
            identifier = self._default(flow, self._identifier)
            return next((item for item in found[flow] if item.id == identifier), None)

        return Devices(
            outputs=found[_E_RENDER], microphones=found[_E_CAPTURE],
            output=default(_E_RENDER), microphone=default(_E_CAPTURE),
        )

    def _endpoint(self, name: str, device: ctypes.c_void_p) -> Endpoint:
        form, jack, container, adapter = self._properties(
            device, _PKEY_FORM_FACTOR, _PKEY_JACK_SUBTYPE, _PKEY_CONTAINER_ID,
            _PKEY_INTERFACE_FRIENDLY_NAME,
        )
        return Endpoint(
            id=self._identifier(device), name=name,
            form=form if isinstance(form, int) else None,
            jack=str(jack or "").strip("{}").lower(),
            container=str(container or "").lower(), adapter=str(adapter or ""),
        )

    def _friendly_name(self, device: ctypes.c_void_p) -> str:
        name = self._properties(device, _PKEY_DEVICE_FRIENDLY_NAME)[0]
        return name if isinstance(name, str) else ""

    def _properties(self, device: ctypes.c_void_p, *keys: _PROPERTYKEY) -> list:
        """Values of an endpoint: text, numbers and GUIDs; ``None`` when absent."""
        store = ctypes.c_void_p()
        _call(device, 4, ctypes.HRESULT, (wintypes.DWORD, _STGM_READ),
              (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(store)))
        values: list = []
        try:
            for key in keys:
                value = _PROPVARIANT()
                _call(
                    store, 5, ctypes.HRESULT,
                    (ctypes.POINTER(_PROPERTYKEY), ctypes.byref(key)),
                    (ctypes.POINTER(_PROPVARIANT), ctypes.byref(value)),
                )
                try:
                    values.append(self._plain(value))
                finally:
                    self._ole32.PropVariantClear(ctypes.byref(value))
        finally:
            _release(store)
        return values

    @staticmethod
    def _plain(value: _PROPVARIANT):
        if value.vt == _VT_UI4:
            return int(value.pointer or 0) & 0xFFFFFFFF
        if not value.pointer:
            return None
        if value.vt == _VT_LPWSTR:
            return ctypes.wstring_at(value.pointer)
        if value.vt == _VT_CLSID:
            return str(uuid.UUID(bytes_le=ctypes.string_at(value.pointer, 16)))
        return None

    @staticmethod
    def _peak(device: ctypes.c_void_p) -> float:
        meter = ctypes.c_void_p()
        _call(
            device, 3, ctypes.HRESULT,
            (ctypes.POINTER(_GUID), ctypes.byref(_IID_IAUDIO_METER_INFORMATION)),
            (wintypes.DWORD, _CLSCTX_ALL), (ctypes.c_void_p, None),
            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(meter)),
        )
        try:
            peak = ctypes.c_float()
            _call(meter, 3, ctypes.HRESULT, (ctypes.POINTER(ctypes.c_float), ctypes.byref(peak)))
            return float(peak.value)
        finally:
            _release(meter)


def microphone_readers(endpoint: str) -> set[int]:
    """One-off ``OutputMeters.microphone_readers``, on any thread."""
    meters = OutputMeters()
    try:
        return meters.microphone_readers(endpoint)
    finally:
        meters.close()


def default_input_name() -> Optional[str]:
    """One-off read of the Windows default microphone, on any thread."""
    meters = OutputMeters()
    try:
        return meters.default_input_name()
    finally:
        meters.close()
