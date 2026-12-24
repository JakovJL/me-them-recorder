"""Windows CPU-set topology and child-process affinity helpers.

Used by the product live-runtime client (default one-logical-CPU-per-core
mask) and the diagnostics. Nothing here changes the current process or the
process-wide environment. The module reads the Win32 CPU-set topology, derives
a single-processor-group affinity bitmask, and applies or reads that mask on a
specific child process created by the caller. Multi-group (>64 logical CPUs)
topologies and non-Windows platforms raise ``CpuTopologyError`` instead of
applying a partial or guessed mask.
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Sequence

MAX_SINGLE_GROUP_CPUS = 64
POLICIES = ("physical", "performance", "performance-ht")
PERFORMANCE_POLICIES = ("performance", "performance-ht")
CPU_SET_INFORMATION = 0
_MIN_RECORD_BYTES = 32

_PROCESS_SET_INFORMATION = 0x0200
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_SET_LIMITED_INFORMATION = 0x2000
_PROCESS_ACCESS = (
    _PROCESS_SET_INFORMATION
    | _PROCESS_QUERY_LIMITED_INFORMATION
    | _PROCESS_SET_LIMITED_INFORMATION
)

_KERNEL32: ctypes.WinDLL | None = None


class CpuTopologyError(RuntimeError):
    """The topology cannot be expressed as, or applied to, a child mask."""


@dataclass(frozen=True)
class CpuSet:
    group: int
    logical_index: int
    core_index: int
    efficiency_class: int

    @property
    def mask(self) -> int:
        return 1 << self.logical_index


def parse_cpu_sets(buffer: bytes) -> list[CpuSet]:
    """Parse a GetSystemCpuSetInformation buffer into CpuSet records.

    Records are stepped by their own ``Size`` field so vendor padding is
    honored; non-CpuSetInformation record types are skipped.
    """
    records: list[CpuSet] = []
    offset = 0
    total = len(buffer)
    while offset < total:
        if offset + 8 > total:
            raise CpuTopologyError("truncated CPU set information buffer")
        size = int.from_bytes(buffer[offset:offset + 4], "little")
        record_type = int.from_bytes(buffer[offset + 4:offset + 8], "little")
        if size < 8 or offset + size > total:
            raise CpuTopologyError(f"malformed CPU set record at offset {offset}")
        if record_type == CPU_SET_INFORMATION:
            if size < _MIN_RECORD_BYTES:
                raise CpuTopologyError(f"CPU set record at offset {offset} is too small")
            records.append(CpuSet(
                group=int.from_bytes(buffer[offset + 12:offset + 14], "little"),
                logical_index=buffer[offset + 14],
                core_index=buffer[offset + 15],
                efficiency_class=buffer[offset + 18],
            ))
        offset += size
    return records


def _kernel32() -> ctypes.WinDLL:
    global _KERNEL32
    if _KERNEL32 is not None:
        return _KERNEL32
    if os.name != "nt":
        raise CpuTopologyError("Windows APIs are required for CPU topology")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetSystemCpuSetInformation.argtypes = [
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
        wintypes.HANDLE,
        wintypes.ULONG,
    ]
    kernel32.GetSystemCpuSetInformation.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetProcessAffinityMask.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.GetProcessAffinityMask.restype = wintypes.BOOL
    kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel32.SetProcessAffinityMask.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _KERNEL32 = kernel32
    return kernel32


def cpu_sets() -> list[CpuSet]:
    """Return the system CPU-set topology through GetSystemCpuSetInformation."""
    kernel32 = _kernel32()
    getter = getattr(kernel32, "GetSystemCpuSetInformation", None)
    if getter is None:
        raise CpuTopologyError("GetSystemCpuSetInformation requires Windows 10 or newer")
    returned = wintypes.ULONG(0)
    # The sizing call intentionally fails with ERROR_INSUFFICIENT_BUFFER and
    # fills in the required byte count.
    getter(None, 0, ctypes.byref(returned), None, 0)
    if not returned.value:
        raise CpuTopologyError("GetSystemCpuSetInformation returned no topology size")
    buffer = ctypes.create_string_buffer(returned.value)
    if not getter(buffer, returned.value, ctypes.byref(returned), None, 0):
        raise CpuTopologyError(
            f"GetSystemCpuSetInformation failed with error {ctypes.get_last_error()}"
        )
    return parse_cpu_sets(buffer.raw[:returned.value])


def _validate_mask(mask: int) -> int:
    if isinstance(mask, bool) or not isinstance(mask, int) or mask <= 0:
        raise ValueError("affinity mask must be a positive integer")
    if mask.bit_length() > MAX_SINGLE_GROUP_CPUS:
        raise CpuTopologyError("affinity mask exceeds a single 64-CPU processor group")
    return mask


def _one_logical_per_core(cpu_list: Sequence[CpuSet]) -> list[CpuSet]:
    chosen: dict[int, CpuSet] = {}
    for cpu in sorted(cpu_list, key=lambda item: item.logical_index):
        chosen.setdefault(cpu.core_index, cpu)
    return list(chosen.values())


def select_affinity(cpu_sets: Sequence[CpuSet], allowed_mask: int, policy: str) -> int:
    """Derive a child affinity mask from topology, allowed CPUs, and policy.

    ``physical`` selects one logical CPU from every distinct physical core;
    ``performance`` restricts to the highest efficiency class present among the
    allowed CPUs and selects one logical CPU per physical core;
    ``performance-ht`` keeps every logical sibling of those highest-class
    cores. Selections are always restricted to ``allowed_mask``.
    """
    if policy not in POLICIES:
        raise ValueError(
            f"unknown CPU policy {policy!r}; expected one of {', '.join(POLICIES)}"
        )
    allowed_mask = _validate_mask(allowed_mask)
    if not cpu_sets:
        raise CpuTopologyError("no CPU set topology is available")
    groups = {cpu.group for cpu in cpu_sets}
    if groups != {0}:
        raise CpuTopologyError(
            f"cpu topology spans processor groups {sorted(groups)}; "
            "only a single group 0 mask is supported"
        )
    if any(cpu.logical_index >= MAX_SINGLE_GROUP_CPUS for cpu in cpu_sets):
        raise CpuTopologyError("logical processor outside the 64-CPU single-group mask range")
    allowed = [cpu for cpu in cpu_sets if allowed_mask & cpu.mask]
    if not allowed:
        raise CpuTopologyError("the allowed mask does not include any known CPU")
    if policy == "physical":
        selected = _one_logical_per_core(allowed)
    else:
        best = max(cpu.efficiency_class for cpu in allowed)
        highest = [cpu for cpu in allowed if cpu.efficiency_class == best]
        selected = _one_logical_per_core(highest) if policy == "performance" else highest
    mask = 0
    for cpu in selected:
        mask |= cpu.mask
    return mask


@dataclass(frozen=True)
class AffinityChoice:
    """A selected mask plus the topology facts that explain it in a log line."""

    mask: int
    requested_policy: str
    policy: str
    logical_cpus: int
    cores: int
    # (efficiency class, physical cores, logical CPUs) among the allowed CPUs,
    # highest class first.
    classes: tuple[tuple[int, int, int], ...]

    @property
    def selected_cpus(self) -> int:
        return bin(self.mask).count("1")


def choose_affinity(
    cpu_sets: Sequence[CpuSet],
    allowed_mask: int,
    policy: str,
    *,
    min_performance_cores: int = 0,
) -> AffinityChoice:
    """``select_affinity`` with a floor on the physical performance cores.

    On a hybrid CPU (more than one efficiency class among the allowed CPUs) a
    performance policy that would leave fewer than ``min_performance_cores``
    physical cores falls back to ``physical``: a 2P+8E laptop would otherwise
    shrink the native pool to two threads. A CPU with a single class never
    falls back, because ``performance`` already equals ``physical`` there.
    """
    mask = select_affinity(cpu_sets, allowed_mask, policy)
    allowed = [cpu for cpu in cpu_sets if allowed_mask & cpu.mask]
    by_class: dict[int, list[CpuSet]] = {}
    for cpu in allowed:
        by_class.setdefault(cpu.efficiency_class, []).append(cpu)
    classes = tuple(
        (level, len({cpu.core_index for cpu in members}), len(members))
        for level, members in sorted(by_class.items(), key=lambda item: item[0], reverse=True)
    )
    used = policy
    if (
        policy in PERFORMANCE_POLICIES
        and len(classes) > 1
        and classes[0][1] < min_performance_cores
    ):
        used = "physical"
        mask = select_affinity(cpu_sets, allowed_mask, used)
    return AffinityChoice(
        mask=mask,
        requested_policy=policy,
        policy=used,
        logical_cpus=len(allowed),
        cores=len({cpu.core_index for cpu in allowed}),
        classes=classes,
    )


def describe_affinity(choice: AffinityChoice, allowed_mask: int) -> str:
    """One log-friendly string: what Windows reported and what was derived.

    ``classes`` lists ``<class>:<cores>c/<logical CPUs>t`` among the allowed
    CPUs, highest efficiency class first.
    """
    classes = ",".join(
        f"{level}:{cores}c/{cpus}t" for level, cores, cpus in choice.classes
    )
    policy = (
        choice.policy
        if choice.policy == choice.requested_policy
        else f"{choice.policy}(requested={choice.requested_policy})"
    )
    return (
        f"logical={choice.logical_cpus} cores={choice.cores} classes={classes} "
        f"policy={policy} allowed={allowed_mask:#x} selected={choice.mask:#x}"
    )


def cpu_model_name() -> str:
    """Marketing name of the first logical processor, or "" when unreadable."""
    try:
        import winreg  # ImportError off Windows

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "ProcessorNameString")
    except Exception:  # noqa: BLE001 - a diagnostic never blocks the runtime
        return ""
    return " ".join(str(value).split())


def windows_build() -> int:
    """Windows build number (for example 22631), or 0 when unknown."""
    try:
        return int(sys.getwindowsversion().build)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a diagnostic never blocks the runtime
        return 0


def _process_pid(process: object) -> int:
    pid = getattr(process, "pid", None)
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise CpuTopologyError("a live child process with a pid is required")
    return pid


def _open_process(pid: int) -> int:
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(_PROCESS_ACCESS, False, pid)
    if not handle:
        raise CpuTopologyError(
            f"OpenProcess({pid}) failed with error {ctypes.get_last_error()}"
        )
    return int(handle)


def _close_handle(handle: int) -> None:
    if handle:
        _kernel32().CloseHandle(handle)


def _get_affinity(handle: int) -> tuple[int, int]:
    kernel32 = _kernel32()
    process_mask = ctypes.c_size_t()
    system_mask = ctypes.c_size_t()
    if not kernel32.GetProcessAffinityMask(
        handle, ctypes.byref(process_mask), ctypes.byref(system_mask)
    ):
        raise CpuTopologyError(
            f"GetProcessAffinityMask failed with error {ctypes.get_last_error()}"
        )
    return int(process_mask.value), int(system_mask.value)


def _set_affinity(handle: int, mask: int) -> None:
    if not _kernel32().SetProcessAffinityMask(handle, ctypes.c_size_t(mask)):
        raise CpuTopologyError(
            f"SetProcessAffinityMask failed with error {ctypes.get_last_error()}"
        )


def current_affinity() -> int:
    """Return the current process affinity mask (single group)."""
    handle = _kernel32().GetCurrentProcess()
    process_mask, _system_mask = _get_affinity(handle)
    return process_mask


def read_process_affinity(process: object) -> int:
    """Read back the current affinity mask of a specific child process."""
    handle = _open_process(_process_pid(process))
    try:
        process_mask, _system_mask = _get_affinity(handle)
        return process_mask
    finally:
        _close_handle(handle)


def apply_process_affinity(
    process: object, mask: int, *, allowed: int | None = None,
) -> int:
    """Apply ``mask`` to a child process and verify the readback.

    The requested mask must be a subset of both the child's currently allowed
    CPUs and the system mask; anything else raises before the mask is set.
    ``allowed`` replaces the child's current mask in that check, so a caller
    that narrowed the child itself can widen it again up to the mask the child
    was launched with.
    """
    requested = _validate_mask(mask)
    handle = _open_process(_process_pid(process))
    try:
        current, system = _get_affinity(handle)
        limit = current if allowed is None else allowed
        if requested & ~limit:
            raise CpuTopologyError(
                f"requested affinity {requested:#x} is not a subset of the "
                f"child's allowed mask {limit:#x}"
            )
        if requested & ~system:
            raise CpuTopologyError(
                f"requested affinity {requested:#x} is not a subset of the "
                f"system mask {system:#x}"
            )
        _set_affinity(handle, requested)
        actual, _system = _get_affinity(handle)
    finally:
        _close_handle(handle)
    if actual != requested:
        raise CpuTopologyError(
            f"child affinity readback mismatch: requested {requested:#x}, got {actual:#x}"
        )
    return actual
