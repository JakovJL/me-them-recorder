from __future__ import annotations

import os

import pytest

from transcribe import runtime_cpu
from transcribe.runtime_cpu import (
    CpuSet,
    CpuTopologyError,
    apply_process_affinity,
    current_affinity,
    cpu_sets,
    parse_cpu_sets,
    read_process_affinity,
    select_affinity,
)


def _topology() -> list[CpuSet]:
    # Two hyper-threaded performance cores (class 1) and one efficiency core.
    return [
        CpuSet(0, 0, 0, 1),
        CpuSet(0, 1, 0, 1),
        CpuSet(0, 2, 1, 1),
        CpuSet(0, 3, 1, 1),
        CpuSet(0, 4, 2, 0),
    ]


def test_performance_policy_selects_one_logical_per_high_class_core():
    assert select_affinity(_topology(), 0b11111, "performance") == 0b00101


def test_performance_ht_policy_includes_siblings():
    assert select_affinity(_topology(), 0b11111, "performance-ht") == 0b01111


def test_physical_policy_selects_one_logical_per_core_across_classes():
    assert select_affinity(_topology(), 0b11111, "physical") == 0b10101


def test_allowed_mask_narrows_every_selection():
    assert select_affinity(_topology(), 0b00010, "performance") == 0b00010
    assert select_affinity(_topology(), 0b01010, "performance-ht") == 0b01010
    assert select_affinity(_topology(), 0b00100, "physical") == 0b00100
    # The efficiency class is decided inside the allowed set, not globally.
    assert select_affinity(_topology(), 0b10000, "performance") == 0b10000


def test_allowed_mask_without_known_cpus_fails():
    with pytest.raises(CpuTopologyError, match="allowed mask"):
        select_affinity(_topology(), 1 << 9, "physical")


@pytest.mark.parametrize("mask", [0, -1, True, False, 1.5, "3"])
def test_invalid_masks_are_rejected(mask):
    with pytest.raises(ValueError, match="positive integer"):
        select_affinity(_topology(), mask, "physical")


def test_mask_beyond_single_group_is_rejected():
    with pytest.raises(CpuTopologyError, match="64-CPU"):
        select_affinity(_topology(), 1 << 64, "physical")


def test_unknown_policy_is_rejected():
    with pytest.raises(ValueError, match="policy"):
        select_affinity(_topology(), 0b1, "turbo")


def test_empty_topology_is_rejected():
    with pytest.raises(CpuTopologyError, match="no CPU set topology"):
        select_affinity([], 0b1, "physical")


def test_multiple_processor_groups_are_rejected():
    topology = _topology() + [CpuSet(1, 65, 3, 1)]
    with pytest.raises(CpuTopologyError, match="processor groups"):
        select_affinity(topology, 0b11111, "physical")


def test_logical_index_outside_single_group_range_is_rejected():
    with pytest.raises(CpuTopologyError, match="64-CPU"):
        select_affinity([CpuSet(0, 64, 32, 0)], 0b1, "physical")


def _record(logical: int, core: int, efficiency: int, *, group: int = 0, size: int = 32) -> bytes:
    raw = bytearray(size)
    raw[0:4] = size.to_bytes(4, "little")
    raw[4:8] = (0).to_bytes(4, "little")
    raw[12:14] = group.to_bytes(2, "little")
    raw[14] = logical
    raw[15] = core
    raw[18] = efficiency
    return bytes(raw)


def test_parse_cpu_sets_reads_fields_and_honors_record_size():
    buffer = _record(0, 0, 1) + _record(1, 0, 1) + _record(4, 2, 0, size=40)
    records = parse_cpu_sets(buffer)
    assert [
        (item.group, item.logical_index, item.core_index, item.efficiency_class)
        for item in records
    ] == [(0, 0, 0, 1), (0, 1, 0, 1), (0, 4, 2, 0)]
    assert records[0].mask == 1
    assert records[2].mask == 16


def test_parse_cpu_sets_skips_unknown_record_types():
    unknown = bytearray(_record(0, 0, 1))
    unknown[4:8] = (7).to_bytes(4, "little")
    records = parse_cpu_sets(bytes(unknown) + _record(2, 1, 1))
    assert [(item.logical_index, item.core_index) for item in records] == [(2, 1)]


@pytest.mark.parametrize(
    "buffer",
    [
        b"\x01\x00",
        (0).to_bytes(4, "little") + (0).to_bytes(4, "little"),
        (40).to_bytes(4, "little") + (0).to_bytes(4, "little"),
        (16).to_bytes(4, "little") + (0).to_bytes(4, "little") + bytes(8),
    ],
)
def test_parse_cpu_sets_rejects_malformed_buffers(buffer):
    with pytest.raises(CpuTopologyError):
        parse_cpu_sets(buffer)


class _Process:
    def __init__(self, pid: int = 1234) -> None:
        self.pid = pid


def _patch_affinity_api(monkeypatch, *, current, system=None, readback=None):
    state = {"mask": current}
    calls = {"open": [], "set": [], "close": 0}

    def open_process(pid):
        calls["open"].append(pid)
        return 99

    def close_handle(handle):
        calls["close"] += 1

    def get_affinity(handle):
        assert handle in (99, -1)
        return state["mask"], state["mask"] if system is None else system

    def set_affinity(handle, mask):
        calls["set"].append((handle, mask))
        state["mask"] = mask if readback is None else readback

    monkeypatch.setattr(runtime_cpu, "_open_process", open_process)
    monkeypatch.setattr(runtime_cpu, "_close_handle", close_handle)
    monkeypatch.setattr(runtime_cpu, "_get_affinity", get_affinity)
    monkeypatch.setattr(runtime_cpu, "_set_affinity", set_affinity)
    return calls


def test_apply_process_affinity_sets_and_reads_back(monkeypatch):
    calls = _patch_affinity_api(monkeypatch, current=0b1111)
    assert apply_process_affinity(_Process(4321), 0b0101) == 0b0101
    assert calls["open"] == [4321]
    assert calls["set"] == [(99, 0b0101)]
    assert calls["close"] == 1


def test_apply_process_affinity_rejects_cpus_outside_child_mask(monkeypatch):
    calls = _patch_affinity_api(monkeypatch, current=0b0011)
    with pytest.raises(CpuTopologyError, match="allowed mask"):
        apply_process_affinity(_Process(), 0b1100)
    assert calls["set"] == []
    assert calls["close"] == 1


def test_apply_process_affinity_rejects_cpus_outside_system_mask(monkeypatch):
    calls = _patch_affinity_api(monkeypatch, current=0b1111, system=0b0111)
    with pytest.raises(CpuTopologyError, match="system mask"):
        apply_process_affinity(_Process(), 0b1000)
    assert calls["set"] == []


def test_apply_process_affinity_reports_readback_mismatch(monkeypatch):
    _patch_affinity_api(monkeypatch, current=0b1111, readback=0b0001)
    with pytest.raises(CpuTopologyError, match="readback mismatch"):
        apply_process_affinity(_Process(), 0b0101)


def test_apply_process_affinity_validates_mask_before_opening(monkeypatch):
    calls = _patch_affinity_api(monkeypatch, current=0b1111)
    with pytest.raises(ValueError, match="positive integer"):
        apply_process_affinity(_Process(), 0)
    assert calls["open"] == []


def test_apply_process_affinity_requires_a_pid(monkeypatch):
    calls = _patch_affinity_api(monkeypatch, current=0b1111)
    with pytest.raises(CpuTopologyError, match="pid"):
        apply_process_affinity(object(), 0b1)
    assert calls["open"] == []


def test_read_process_affinity_returns_current_mask(monkeypatch):
    _patch_affinity_api(monkeypatch, current=0b1010)
    assert read_process_affinity(_Process()) == 0b1010


@pytest.mark.skipif(os.name != "nt", reason="Windows CPU set topology")
def test_real_topology_intersects_with_current_affinity():
    topology = cpu_sets()
    assert topology
    if {item.group for item in topology} != {0} or any(
        item.logical_index >= 64 for item in topology
    ):
        pytest.skip("machine spans multiple processor groups")
    allowed = current_affinity()
    assert allowed > 0
    mask = select_affinity(topology, allowed, "physical")
    assert mask > 0
    assert mask & ~allowed == 0
