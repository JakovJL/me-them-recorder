"""Download, validate, and install the optional frozen local-ML runtime.

Development runs keep using the normal Python environment.  Frozen builds
delegate Torch/WhisperX/pyannote work to a separately packaged worker so the
main installer stays small and normal application updates do not repeatedly
ship several gigabytes of CUDA libraries.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import tarfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Callable, Sequence
from urllib.error import HTTPError, URLError

import updater
from config import (
    IS_FROZEN,
    LOCAL_DEVICES,
    LOCAL_RUNTIME_COMPATIBLE_VERSIONS,
    LOCAL_RUNTIME_CPU_VERSION,
    LOCAL_RUNTIME_ESTIMATED_DISK_BYTES,
    LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES,
    LOCAL_RUNTIME_LEGACY_VERSION,
    LOCAL_RUNTIME_RELEASE_TAG,
    LOCAL_RUNTIME_SIZE_ESTIMATES,
    LOCAL_RUNTIME_VERSION,
    RUNTIME_DIR,
    RUNTIME_DOWNLOADS_DIR,
    UPDATE_REPOSITORY,
    local_runtime_asset_name,
    local_runtime_index_name,
)

log = logging.getLogger(__name__)

RUNTIME_PROTOCOL_VERSION = 1
SUPPORTED_RUNTIME_PROTOCOL_VERSIONS = frozenset({1})
RUNTIME_CAPABILITIES = frozenset({"initial_prompt"})
# Manifest capabilities naming the device variant a runtime was built for.
# A manifest without either entry predates the split and is a CUDA build.
RUNTIME_DEVICE_CAPABILITIES = {"cuda": "device:cuda", "cpu": "device:cpu"}
RUNTIME_DEVICE_CAPABILITY_PREFIX = "device:"
RUNTIME_MANIFEST = "runtime-manifest.json"
RUNTIME_WORKER_EXE = "MeThemLocalRuntime.exe"
RUNTIME_INDEX_SCHEMA_VERSION = 2
RUNTIME_CHECKSUM_ASSET = "LOCAL_RUNTIME_SHA256SUMS.txt"
RUNTIME_RELEASE_URL = (
    f"https://api.github.com/repos/{UPDATE_REPOSITORY}/releases/tags/"
    f"{LOCAL_RUNTIME_RELEASE_TAG}"
)
MAX_RUNTIME_RELEASE_JSON_BYTES = 2 * 1024 * 1024
MAX_RUNTIME_INDEX_BYTES = 512 * 1024
MAX_RUNTIME_PARTS = 128
_ASSET_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


class LocalRuntimeError(updater.UpdateError):
    """Runtime setup failure with a stable frontend localization key."""


class RuntimeCancelled(LocalRuntimeError):
    def __init__(self) -> None:
        super().__init__("error.localRuntimeCancelled")


@dataclass(frozen=True)
class RuntimePart:
    filename: str
    download_url: str
    size: int
    sha256: str
    mirrors: tuple[str, ...] = ()

    @property
    def download_urls(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.download_url, *self.mirrors)))


@dataclass(frozen=True)
class RuntimeRelease:
    runtime_version: str
    protocol_version: int
    capabilities: frozenset[str]
    parts: tuple[RuntimePart, ...]
    archive_size: int
    archive_sha256: str
    installed_size: int
    schema_version: int = RUNTIME_INDEX_SCHEMA_VERSION

    @property
    def download_bytes(self) -> int:
        return sum(part.size for part in self.parts)

    @property
    def disk_bytes(self) -> int:
        return self.installed_size


def runtime_path(
    directory: Path = RUNTIME_DIR, version: str = LOCAL_RUNTIME_VERSION
) -> Path:
    return directory / version


def _manifest_capabilities(manifest: dict) -> frozenset[str]:
    value = manifest.get("capabilities", [])
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return frozenset()
    return frozenset(value)


def protocol_capabilities(capabilities: frozenset[str]) -> frozenset[str]:
    """Drop non-protocol metadata (device variant) from a capability set.

    The worker/manifest consistency check must compare only protocol features
    (e.g. ``initial_prompt``); the device capability describes which hardware
    variant was installed, not what the worker binary speaks.
    """
    return frozenset(
        value
        for value in capabilities
        if not value.startswith(RUNTIME_DEVICE_CAPABILITY_PREFIX)
    )


def capabilities_device(capabilities: frozenset[str]) -> str:
    """Return the device variant a capability set describes (cuda default)."""
    if RUNTIME_DEVICE_CAPABILITIES["cpu"] in capabilities:
        return "cpu"
    return "cuda"


def manifest_device(manifest: dict) -> str:
    return capabilities_device(_manifest_capabilities(manifest))


_GPU_CACHE: bool | None = None


_NVIDIA_PCI_VENDOR = "VEN_10DE"
# Windows display-adapter device class GUID. On Optimus laptops the NVIDIA GPU
# is often not an active *display* adapter (the iGPU drives the panel), so the
# PCI enumeration below checks this class on the device's driver binding.
_DISPLAY_CLASS_GUID = "{4d36e968-e325-11ce-bfc1-08002be10318}"


def _nvidia_in_pci_registry() -> bool:
    """Scan the PCI device enumeration for an NVIDIA display-class device."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\PCI"
        ) as pci:
            index = 0
            while True:
                try:
                    device_name = winreg.EnumKey(pci, index)
                except OSError:
                    return False
                index += 1
                if not device_name.upper().startswith(_NVIDIA_PCI_VENDOR):
                    continue
                try:
                    with winreg.OpenKey(pci, device_name) as device:
                        instance_name = winreg.EnumKey(device, 0)
                        with winreg.OpenKey(device, instance_name) as instance:
                            try:
                                driver, _ = winreg.QueryValueEx(instance, "Driver")
                            except OSError:
                                return True  # NVIDIA PCI device, class unknown
                            if str(driver).lower().startswith(_DISPLAY_CLASS_GUID):
                                return True
                except OSError:
                    continue
    except OSError:
        return False


def has_nvidia_gpu() -> bool:
    """Detect an NVIDIA GPU without torch or driver tooling.

    The frozen main application has no ML stack, so the device preference must
    be resolvable from Windows alone. The PCI registry scan also sees NVIDIA
    GPUs on Optimus laptops where the display is wired through the iGPU and
    ``EnumDisplayDevicesW`` only reports Intel/AMD adapters. The result is
    cached for the session.
    """
    global _GPU_CACHE
    if _GPU_CACHE is not None:
        return _GPU_CACHE
    detected = False
    try:
        detected = _nvidia_in_pci_registry()
        if not detected:
            import ctypes

            class _DisplayDevice(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("DeviceName", ctypes.c_wchar * 32),
                    ("DeviceString", ctypes.c_wchar * 128),
                    ("StateFlags", ctypes.c_ulong),
                    ("DeviceID", ctypes.c_wchar * 128),
                    ("DeviceKey", ctypes.c_wchar * 128),
                ]

            user32 = ctypes.windll.user32
            device = _DisplayDevice()
            device.cb = ctypes.sizeof(_DisplayDevice)
            index = 0
            while user32.EnumDisplayDevicesW(None, index, ctypes.byref(device), 0):
                text = f"{device.DeviceString} {device.DeviceID}".lower()
                if "nvidia" in text or _NVIDIA_PCI_VENDOR.lower() in text:
                    detected = True
                    break
                index += 1
    except Exception:  # noqa: BLE001 - detection must never break the app
        detected = False
    _GPU_CACHE = detected
    return detected


def reset_gpu_cache() -> None:
    """Forget the cached GPU probe (tests, device hot-plug diagnostics)."""
    global _GPU_CACHE
    _GPU_CACHE = None


# One numbered key per adapter under the display-adapter device class. Each
# carries ``DriverDesc`` and the 64-bit ``HardwareInformation.qwMemorySize``,
# which is the reliable >4 GB VRAM source when no driver tooling is available.
_GPU_INFO_CACHE: dict | None = None
_DISPLAY_CLASS_KEY = (
    r"SYSTEM\CurrentControlSet\Control\Class" + "\\" + _DISPLAY_CLASS_GUID
)
_GPU_SMI_TIMEOUT_SECONDS = 5.0
# A probe must never be able to hang or crash the app; this bounds the output
# the parser sees even if a driver prints a wall of text.
_MAX_GPU_SMI_OUTPUT_CHARS = 4096


def _nvidia_smi_rows() -> str:
    """First ``nvidia-smi`` row as ``"<name>, <MiB>"``, or ``""``.

    The driver tool ships with every NVIDIA driver, so it is the cheapest
    accurate source for both the adapter name and its VRAM. The console window
    is suppressed on Windows; any failure degrades to an empty string.
    """
    import subprocess

    executable = shutil.which("nvidia-smi")
    if not executable:
        return ""
    try:
        completed = subprocess.run(
            [
                executable,
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=_GPU_SMI_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    if completed.returncode != 0:
        return ""
    lines = (completed.stdout or "")[:_MAX_GPU_SMI_OUTPUT_CHARS].splitlines()
    return lines[0].strip() if lines else ""


def _parse_smi_row(row: str) -> dict:
    """``"NVIDIA GeForce RTX 3050, 4096"`` (MiB) → the gpu_info shape."""
    name, separator, total = str(row or "").partition(",")
    name = name.strip()
    if not separator or not name:
        return {"name": "", "vram_bytes": None}
    try:
        vram_bytes = int(float(total.strip())) * 1024**2
    except ValueError:
        return {"name": name, "vram_bytes": None}
    return {"name": name, "vram_bytes": vram_bytes if vram_bytes > 0 else None}


def _reg_value(key: object, name: str) -> object | None:
    """Read one registry value, tolerating absence and odd types."""
    import winreg

    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _nvidia_registry_adapter() -> tuple[str, int] | None:
    """Adapter description + VRAM from the display-adapter class keys.

    Used on Windows when ``nvidia-smi`` is unavailable (a very old or a
    headless driver install). Returns ``None`` for anything that is not an
    NVIDIA adapter, so the caller can degrade to "no adapter detected".
    """
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _DISPLAY_CLASS_KEY) as root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    return None
                index += 1
                if not name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, name) as adapter:
                        description = str(
                            _reg_value(adapter, "DriverDesc") or ""
                        ).strip()
                        if "nvidia" not in description.lower():
                            continue
                        vram_bytes = _qw_memory_size(adapter)
                        return (description, vram_bytes) if vram_bytes else (
                            description,
                            0,
                        )
                except OSError:
                    continue
    except Exception:  # noqa: BLE001 - a probe must never break the app
        return None


def _qw_memory_size(adapter: object) -> int:
    """VRAM in bytes from the display-class memory values, or 0.

    ``HardwareInformation.qwMemorySize`` is a little-endian 64-bit REG_BINARY;
    ``HardwareInformation.MemorySize`` is the older 32-bit value that clamps at
    ~4 GB, so it is only a fallback.
    """
    for value_name in (
        "HardwareInformation.qwMemorySize",
        "HardwareInformation.MemorySize",
    ):
        raw = _reg_value(adapter, value_name)
        size = 0
        if isinstance(raw, bytes):
            size = int.from_bytes(raw[:8].ljust(8, b"\x00"), "little")
        elif isinstance(raw, int):
            size = raw
        if size > 0:
            return size
    return 0


def gpu_info() -> dict:
    """``{"name": str, "vram_bytes": int | None}``, cached for the session.

    ``nvidia-smi`` first (name + VRAM in one call), then the display-class
    registry. Both failing yields an empty name, which the UI renders as
    "processor only" — never as a wrong adapter.
    """
    global _GPU_INFO_CACHE
    if _GPU_INFO_CACHE is not None:
        return dict(_GPU_INFO_CACHE)
    info = {"name": "", "vram_bytes": None}
    try:
        parsed = _parse_smi_row(_nvidia_smi_rows())
        if parsed["name"]:
            info = parsed
        else:
            adapter = _nvidia_registry_adapter()
            if adapter:
                info = {
                    "name": adapter[0],
                    "vram_bytes": adapter[1] or None,
                }
    except Exception:  # noqa: BLE001 - a probe must never break the app
        info = {"name": "", "vram_bytes": None}
    _GPU_INFO_CACHE = dict(info)
    return dict(info)


def reset_gpu_info_cache() -> None:
    """Forget the cached adapter probe (tests, device hot-plug diagnostics)."""
    global _GPU_INFO_CACHE
    _GPU_INFO_CACHE = None


_preferred_device = "auto"


def set_preferred_device(device: str) -> None:
    """Remember the user's compute-device preference (auto | cuda | cpu)."""
    global _preferred_device
    _preferred_device = device if device in LOCAL_DEVICES else "auto"


def preferred_device() -> str:
    return _preferred_device


def resolve_device(preference: str | None = None) -> str:
    """Resolve a preference (or the stored one) to a concrete cuda/cpu device."""
    value = preference if preference in LOCAL_DEVICES else _preferred_device
    if value == "auto":
        return "cuda" if has_nvidia_gpu() else "cpu"
    return value


def runtime_version_for_device(device: str) -> str:
    return LOCAL_RUNTIME_CPU_VERSION if device == "cpu" else LOCAL_RUNTIME_VERSION


def active_runtime_path(
    directory: Path = RUNTIME_DIR,
    required_capabilities: frozenset[str] = frozenset(),
    device: str | None = None,
) -> Path | None:
    """Select the installed runtime matching the device preference.

    Preference order is ``LOCAL_RUNTIME_COMPATIBLE_VERSIONS``; a runtime whose
    device variant matches ``resolve_device(device)`` wins.  When no installed
    variant matches (e.g. only the legacy CUDA build exists on a CPU-only box)
    the newest compatible install is returned anyway: CUDA torch still runs on
    CPU, so an older install must keep working.
    """
    resolved = resolve_device(device)
    fallback: Path | None = None
    for version in LOCAL_RUNTIME_COMPATIBLE_VERSIONS:
        root = runtime_path(directory, version)
        manifest = _load_manifest(root, expected_version=version)
        if manifest is None:
            continue
        if not required_capabilities.issubset(_manifest_capabilities(manifest)):
            continue
        if not validate_runtime_at(
            root,
            expected_version=version,
            required_capabilities=required_capabilities,
        ):
            continue
        if manifest_device(manifest) == resolved:
            return root
        if fallback is None:
            fallback = root
    return fallback


def active_runtime_device(directory: Path = RUNTIME_DIR) -> str | None:
    """Return the device variant of the runtime that would be selected now."""
    root = active_runtime_path(directory)
    if root is None:
        return None
    manifest = _load_manifest(root, expected_version=root.name)
    return manifest_device(manifest or {})


def worker_path(directory: Path = RUNTIME_DIR) -> Path:
    root = active_runtime_path(directory)
    return (root or runtime_path(directory)) / RUNTIME_WORKER_EXE


def use_external_runtime() -> bool:
    """Return whether this process must delegate local inference."""
    return IS_FROZEN and os.environ.get("ME_THEM_RUNTIME_WORKER") != "1"


def _safe_member_path(
    name: str, runtime_version: str = LOCAL_RUNTIME_VERSION
) -> PurePosixPath:
    value = PurePosixPath(name.replace("\\", "/"))
    if (
        value.is_absolute()
        or not value.parts
        or ".." in value.parts
        or any(":" in part for part in value.parts)
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidArchive", name)
    if value.parts[0] != runtime_version:
        raise LocalRuntimeError("error.localRuntimeInvalidArchive", name)
    return value


def _load_manifest(root: Path, *, expected_version: str | None = None) -> dict | None:
    path = root / RUNTIME_MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    version = expected_version or LOCAL_RUNTIME_VERSION
    if data.get("runtime_version") != version:
        return None
    if data.get("protocol_version") not in SUPPORTED_RUNTIME_PROTOCOL_VERSIONS:
        return None
    capabilities = data.get("capabilities", [])
    if (
        not isinstance(capabilities, list)
        or any(not isinstance(value, str) or not value for value in capabilities)
    ):
        return None
    files = data.get("files")
    if not isinstance(files, list):
        return None
    return data


def validate_runtime(
    directory: Path = RUNTIME_DIR,
    required_capabilities: frozenset[str] = frozenset(),
) -> bool:
    """Size-validate every immutable file listed by the runtime manifest."""
    return active_runtime_path(directory, required_capabilities) is not None


def runtime_capabilities(directory: Path = RUNTIME_DIR) -> frozenset[str]:
    root = active_runtime_path(directory)
    if root is None:
        return frozenset()
    manifest = _load_manifest(root, expected_version=root.name)
    return _manifest_capabilities(manifest or {})


def runtime_snapshot(
    directory: Path = RUNTIME_DIR,
    required_capabilities: frozenset[str] = frozenset(),
) -> dict:
    active = active_runtime_path(directory)
    compatible = active_runtime_path(directory, required_capabilities)
    resolved = resolve_device()
    preferred_version = runtime_version_for_device(resolved)
    download_bytes, disk_bytes = LOCAL_RUNTIME_SIZE_ESTIMATES.get(
        preferred_version,
        (LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES, LOCAL_RUNTIME_ESTIMATED_DISK_BYTES),
    )
    return {
        "version": active.name if active is not None else preferred_version,
        "preferred_version": preferred_version,
        "installed": compatible is not None,
        "capabilities": sorted(runtime_capabilities(directory)),
        "download_bytes": download_bytes,
        "disk_bytes": disk_bytes,
        "device": resolved,
        "device_preference": preferred_device(),
        "nvidia_gpu": has_nvidia_gpu(),
        "active_device": active_runtime_device(directory),
        # Adapter identity for Settings → Models: the tab must be able to say
        # *which* GPU is used and how much VRAM it has, not just that one
        # exists. Both fields degrade to empty/None on an unknown machine.
        "gpu_name": gpu_info()["name"],
        "gpu_vram_bytes": gpu_info()["vram_bytes"],
    }


def _valid_asset_name(value: object) -> bool:
    return isinstance(value, str) and bool(_ASSET_NAME_RE.fullmatch(value))


def _asset_url(asset: dict) -> str:
    value = str(asset.get("browser_download_url") or "")
    return value if value.startswith("https://") else ""


def _fetch_verified_index(asset: dict, checksum: dict | None) -> dict:
    name = str(asset.get("name") or "")
    url = _asset_url(asset)
    size = asset.get("size")
    if not url or not isinstance(size, int) or not 0 < size <= MAX_RUNTIME_INDEX_BYTES:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    sha256 = updater._asset_digest(asset)
    if not sha256:
        try:
            sha256 = updater._checksum_from_asset(checksum, name)
        except updater.UpdateError as exc:
            raise LocalRuntimeError("error.localRuntimeConnection", exc.detail) from exc
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise LocalRuntimeError("error.localRuntimeMissingChecksum")
    try:
        with updater._open(updater._request(url), timeout=15.0) as response:
            raw = updater._read_limited(response, MAX_RUNTIME_INDEX_BYTES)
    except (HTTPError, URLError, OSError) as exc:
        raise LocalRuntimeError("error.localRuntimeConnection", str(exc)) from exc
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha256:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease", str(exc)) from exc
    if not isinstance(value, dict):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    return value


def _release_from_index(
    index: dict, assets: list[dict], version: str = LOCAL_RUNTIME_VERSION
) -> RuntimeRelease:
    if (
        index.get("schema_version") != RUNTIME_INDEX_SCHEMA_VERSION
        or index.get("runtime_version") != version
        or index.get("protocol_version") not in SUPPORTED_RUNTIME_PROTOCOL_VERSIONS
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    capabilities = index.get("capabilities", [])
    if (
        not isinstance(capabilities, list)
        or any(not isinstance(value, str) or not value for value in capabilities)
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    archive = index.get("archive")
    part_values = index.get("parts")
    installed_size = index.get("installed_size")
    if (
        not isinstance(archive, dict)
        or not isinstance(part_values, list)
        or not 0 < len(part_values) <= MAX_RUNTIME_PARTS
        or not isinstance(installed_size, int)
        or installed_size <= 0
        or installed_size > 128 * 1024**3
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    archive_size = archive.get("size")
    archive_sha256 = str(archive.get("sha256") or "").lower()
    if (
        not isinstance(archive_size, int)
        or archive_size <= 0
        or not re.fullmatch(r"[0-9a-f]{64}", archive_sha256)
    ):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")

    parts: list[RuntimePart] = []
    names: set[str] = set()
    for value in part_values:
        if not isinstance(value, dict):
            raise LocalRuntimeError("error.localRuntimeInvalidRelease")
        name = value.get("name")
        size = value.get("size")
        sha256 = str(value.get("sha256") or "").lower()
        mirrors_value = value.get("mirrors", [])
        if (
            not _valid_asset_name(name)
            or name in names
            or not isinstance(size, int)
            or size <= 0
            or not re.fullmatch(r"[0-9a-f]{64}", sha256)
            or not isinstance(mirrors_value, list)
            or len(mirrors_value) > 4
            or any(
                not isinstance(url, str) or not url.startswith("https://")
                for url in mirrors_value
            )
        ):
            raise LocalRuntimeError("error.localRuntimeInvalidRelease")
        names.add(name)
        release_asset = updater._asset_by_name(assets, name)
        release_url = _asset_url(release_asset or {})
        if release_asset is not None and release_asset.get("size") != size:
            raise LocalRuntimeError("error.localRuntimeInvalidRelease")
        urls = tuple(dict.fromkeys(([release_url] if release_url else []) + mirrors_value))
        if not urls:
            raise LocalRuntimeError("error.localRuntimeUnavailable", name)
        parts.append(RuntimePart(name, urls[0], size, sha256, urls[1:]))
    if sum(part.size for part in parts) != archive_size:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    return RuntimeRelease(
        runtime_version=version,
        protocol_version=int(index["protocol_version"]),
        capabilities=frozenset(capabilities),
        parts=tuple(parts),
        archive_size=archive_size,
        archive_sha256=archive_sha256,
        installed_size=installed_size,
    )


def _legacy_release(assets: list[dict], checksum: dict | None) -> RuntimeRelease:
    legacy_asset = local_runtime_asset_name(LOCAL_RUNTIME_LEGACY_VERSION)
    asset = updater._asset_by_name(assets, legacy_asset)
    if asset is None:
        raise LocalRuntimeError("error.localRuntimeUnavailable")
    download_url = _asset_url(asset)
    size = asset.get("size")
    if not download_url or not isinstance(size, int) or size <= 0:
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    sha256 = updater._asset_digest(asset)
    if not sha256:
        try:
            sha256 = updater._checksum_from_asset(checksum, legacy_asset)
        except updater.UpdateError as exc:
            raise LocalRuntimeError("error.localRuntimeConnection", exc.detail) from exc
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise LocalRuntimeError("error.localRuntimeMissingChecksum")
    return RuntimeRelease(
        runtime_version=LOCAL_RUNTIME_LEGACY_VERSION,
        protocol_version=RUNTIME_PROTOCOL_VERSION,
        capabilities=frozenset(),
        parts=(RuntimePart(legacy_asset, download_url, size, sha256),),
        archive_size=size,
        archive_sha256=sha256,
        installed_size=LOCAL_RUNTIME_SIZE_ESTIMATES[LOCAL_RUNTIME_LEGACY_VERSION][1],
        schema_version=1,
    )


def fetch_runtime_release(version: str = LOCAL_RUNTIME_VERSION) -> RuntimeRelease:
    """Resolve a device variant's multipart index from the runtime release.

    Only the legacy CUDA v1 falls back to the published single-asset archive;
    every newer variant must ship a verified index.
    """
    try:
        with updater._open(updater._request(RUNTIME_RELEASE_URL), timeout=15.0) as response:
            raw = updater._read_limited(response, MAX_RUNTIME_RELEASE_JSON_BYTES)
        release = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        key = "error.localRuntimeUnavailable"
        raise LocalRuntimeError(key, f"GitHub HTTP {exc.code}") from exc
    except (URLError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalRuntimeError("error.localRuntimeConnection", str(exc)) from exc
    if not isinstance(release, dict) or release.get("draft"):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise LocalRuntimeError("error.localRuntimeInvalidRelease")
    checksum = updater._asset_by_name(assets, RUNTIME_CHECKSUM_ASSET)
    index_asset = updater._asset_by_name(
        assets, local_runtime_index_name(version)
    )
    if index_asset is None:
        if version == LOCAL_RUNTIME_LEGACY_VERSION:
            return _legacy_release(assets, checksum)
        raise LocalRuntimeError("error.localRuntimeUnavailable")
    index = _fetch_verified_index(index_asset, checksum)
    return _release_from_index(index, assets, version)


class _MultipartReader(io.RawIOBase):
    """Expose ordered release parts as one read-only compressed byte stream."""

    def __init__(self, parts: Sequence[Path]) -> None:
        super().__init__()
        self._parts = iter(parts)
        self._current = None

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        view = memoryview(buffer)
        written = 0
        while written < len(view):
            if self._current is None:
                try:
                    self._current = next(self._parts).open("rb")
                except StopIteration:
                    break
            count = self._current.readinto(view[written:])
            if count:
                written += count
                continue
            self._current.close()
            self._current = None
        return written

    def close(self) -> None:
        if self._current is not None:
            self._current.close()
            self._current = None
        super().close()


def _archive_sha256(parts: Sequence[Path], cancel: Event | None = None) -> str:
    digest = hashlib.sha256()
    for path in parts:
        with path.open("rb") as handle:
            while chunk := handle.read(updater.DOWNLOAD_CHUNK_BYTES):
                if cancel is not None and cancel.is_set():
                    raise RuntimeCancelled()
                digest.update(chunk)
    return digest.hexdigest()


def _extract_runtime(
    archives: Path | Sequence[Path],
    cancel: Event,
    progress: Callable[[int, int], None] | None,
    directory: Path,
    *,
    runtime_version: str = LOCAL_RUNTIME_VERSION,
    installed_size: int = LOCAL_RUNTIME_ESTIMATED_DISK_BYTES,
    required_capabilities: frozenset[str] = frozenset(),
    exact_installed_size: bool = False,
) -> Path:
    parts = (archives,) if isinstance(archives, Path) else tuple(archives)
    if not parts:
        raise LocalRuntimeError("error.localRuntimeInvalidArchive")
    directory.mkdir(parents=True, exist_ok=True)
    staging = directory / f".{runtime_version}.installing"
    target = runtime_path(directory, runtime_version)
    backup = directory / f".{runtime_version}.previous"
    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)
    staging.mkdir(parents=True)
    try:
        import zstandard

        total = installed_size
        try:
            free = shutil.disk_usage(directory).free
        except OSError:
            free = total
        if free < total:
            raise LocalRuntimeError("error.localRuntimeNoSpace")
        with _MultipartReader(parts) as compressed:
            reader = zstandard.ZstdDecompressor().stream_reader(compressed)
            with reader, tarfile.open(fileobj=reader, mode="r|") as bundle:
                members = bundle
                done = 0
                for member in members:
                    if cancel.is_set():
                        raise RuntimeCancelled()
                    relative = _safe_member_path(member.name, runtime_version)
                    if member.issym() or member.islnk() or member.isdev():
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    destination = staging.joinpath(*relative.parts[1:])
                    if member.isdir():
                        destination.mkdir(parents=True, exist_ok=True)
                        continue
                    if not member.isfile():
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    if member.size < 0 or done + member.size > total:
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    source = bundle.extractfile(member)
                    if source is None:
                        raise LocalRuntimeError("error.localRuntimeInvalidArchive", member.name)
                    with source, destination.open("wb") as handle:
                        while chunk := source.read(updater.DOWNLOAD_CHUNK_BYTES):
                            if cancel.is_set():
                                raise RuntimeCancelled()
                            handle.write(chunk)
                            done += len(chunk)
                            if progress:
                                progress(done, total)
        if exact_installed_size and done != total:
            raise LocalRuntimeError("error.localRuntimeInvalidArchive")
        if not validate_runtime_at(
            staging,
            expected_version=runtime_version,
            required_capabilities=required_capabilities,
        ):
            raise LocalRuntimeError("error.localRuntimeValidationFailed")
        if target.exists():
            target.replace(backup)
        try:
            staging.replace(target)
        except Exception:
            if backup.exists() and not target.exists():
                backup.replace(target)
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return target
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise


def validate_runtime_at(
    root: Path,
    *,
    expected_version: str = LOCAL_RUNTIME_VERSION,
    required_capabilities: frozenset[str] = frozenset(),
) -> bool:
    """Validate a version directory directly (used before atomic install)."""
    manifest = _load_manifest(root, expected_version=expected_version)
    if manifest is None:
        return False
    if not required_capabilities.issubset(_manifest_capabilities(manifest)):
        return False
    if not (root / RUNTIME_WORKER_EXE).is_file():
        return False
    seen_worker = False
    for item in manifest["files"]:
        if not isinstance(item, dict):
            return False
        name, size = item.get("path"), item.get("size")
        if not isinstance(name, str) or not isinstance(size, int) or size < 0:
            return False
        relative = PurePosixPath(name.replace("\\", "/"))
        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or any(":" in part for part in relative.parts)
        ):
            return False
        try:
            path = root.joinpath(*relative.parts)
            if not path.is_file() or path.stat().st_size != size:
                return False
        except OSError:
            return False
        if relative.as_posix() == RUNTIME_WORKER_EXE:
            seen_worker = True
    return seen_worker


def _cleanup_runtime_downloads(
    release: RuntimeRelease,
    archives: Sequence[Path],
    downloads: Path,
) -> None:
    """Remove terminal-install downloads without touching resumable failures."""
    paths = set(archives)
    paths.update(downloads / part.filename for part in release.parts)
    for path in paths:
        for candidate in (path, path.with_suffix(path.suffix + ".part")):
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                log.warning("Could not remove runtime download %s", candidate, exc_info=True)


def _download_runtime_parts(
    release: RuntimeRelease,
    cancel: Event,
    progress: Callable[[int, int], None] | None,
    downloads: Path,
) -> tuple[Path, ...]:
    downloads.mkdir(parents=True, exist_ok=True)
    completed = 0
    paths: list[Path] = []
    try:
        for part in release.parts:
            last_error: updater.UpdateError | None = None
            for url in part.download_urls:
                try:
                    path = updater.download_release(
                        replace(part, download_url=url),
                        cancel,
                        (
                            lambda done, _total, base=completed: progress(
                                base + done, release.download_bytes
                            )
                        )
                        if progress
                        else None,
                        downloads,
                    )
                    paths.append(path)
                    completed += part.size
                    break
                except updater.DownloadCancelled:
                    raise
                except updater.DownloadInterrupted as exc:
                    last_error = exc
                    continue
                except updater.UpdateError as exc:
                    last_error = exc
                    if exc.message_key == "error.updateNoSpace":
                        raise
            else:
                assert last_error is not None
                raise last_error
    except updater.DownloadCancelled:
        _cleanup_runtime_downloads(release, paths, downloads)
        raise
    except updater.UpdateError as exc:
        if not isinstance(exc, updater.DownloadInterrupted):
            _cleanup_runtime_downloads(release, paths, downloads)
        raise
    return tuple(paths)


def cleanup_inactive_runtimes(
    directory: Path = RUNTIME_DIR, *, keep_version: str | None = None
) -> int:
    """Remove only configured inactive runtime versions and return freed bytes."""
    active = active_runtime_path(directory)
    keep = keep_version or (active.name if active is not None else "")
    freed = 0
    for version in LOCAL_RUNTIME_COMPATIBLE_VERSIONS:
        if version == keep:
            continue
        root = runtime_path(directory, version)
        if not root.is_dir() or _load_manifest(root, expected_version=version) is None:
            continue
        try:
            freed += sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
            shutil.rmtree(root)
        except OSError as exc:
            raise LocalRuntimeError("error.localRuntimeUnexpected", str(exc)) from exc
    return freed


def install_runtime(
    cancel: Event,
    progress: Callable[[str, int, int], None] | None = None,
    *,
    directory: Path = RUNTIME_DIR,
    downloads: Path = RUNTIME_DOWNLOADS_DIR,
    required_capabilities: frozenset[str] = frozenset(),
    device: str | None = None,
) -> Path:
    """Download, verify, and atomically install the runtime for a device.

    ``device`` (auto/cuda/cpu, defaulting to the stored preference) selects
    which published variant is fetched.  An already-installed compatible
    runtime is reused even when its variant differs, so a machine that loses
    its GPU never has to re-download gigabytes to keep working.
    """
    resolved = resolve_device(device)
    existing = active_runtime_path(directory, required_capabilities, device=resolved)
    if existing is not None:
        return existing
    version = runtime_version_for_device(resolved)
    release = fetch_runtime_release(version)
    if not required_capabilities.issubset(release.capabilities):
        raise LocalRuntimeError("error.localRuntimeUnavailable")
    if capabilities_device(release.capabilities) != resolved:
        raise LocalRuntimeError("error.localRuntimeUnavailable")
    try:
        archives = _download_runtime_parts(
            release,
            cancel,
            (lambda done, total: progress("download", done, total))
            if progress
            else None,
            downloads,
        )
    except updater.DownloadCancelled as exc:
        _cleanup_runtime_downloads(release, (), downloads)
        raise RuntimeCancelled() from exc
    except updater.UpdateError as exc:
        if not isinstance(exc, updater.DownloadInterrupted):
            _cleanup_runtime_downloads(release, (), downloads)
        raise LocalRuntimeError(
            exc.message_key.replace("error.update", "error.localRuntime"),
            exc.detail,
        ) from exc
    try:
        if sum(path.stat().st_size for path in archives) != release.archive_size:
            raise LocalRuntimeError("error.localRuntimeInvalidArchive")
        if _archive_sha256(archives, cancel) != release.archive_sha256:
            raise LocalRuntimeError("error.localRuntimeInvalidArchive")
        installed = _extract_runtime(
            archives,
            cancel,
            (lambda done, total: progress("install", done, total)) if progress else None,
            directory,
            runtime_version=release.runtime_version,
            installed_size=release.installed_size,
            required_capabilities=required_capabilities,
            exact_installed_size=(
                release.schema_version >= RUNTIME_INDEX_SCHEMA_VERSION
            ),
        )
    finally:
        _cleanup_runtime_downloads(release, archives, downloads)
    return installed
