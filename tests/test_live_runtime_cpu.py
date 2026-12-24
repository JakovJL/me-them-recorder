from __future__ import annotations

import os
import sys
import types

import pytest

from transcribe import runtime_cpu
from transcribe.runtime_cpu import (
    CpuSet,
    CpuTopologyError,
    apply_process_affinity,
    choose_affinity,
    cpu_model_name,
    current_affinity,
    cpu_sets,
    describe_affinity,
    parse_cpu_sets,
    read_process_affinity,
    select_affinity,
    windows_build,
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


def test_apply_process_affinity_widens_only_inside_the_explicit_limit(monkeypatch):
    # The child was narrowed to 0b0001 by the app; its launch mask was 0b0111.
    calls = _patch_affinity_api(monkeypatch, current=0b0001, system=0b1111)
    assert apply_process_affinity(_Process(), 0b0101, allowed=0b0111) == 0b0101
    with pytest.raises(CpuTopologyError, match="not a subset"):
        apply_process_affinity(_Process(), 0b1001, allowed=0b0111)
    assert calls["set"] == [(99, 0b0101)]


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


def _hybrid(p_cores: int, e_cores: int) -> list[CpuSet]:
    # Performance cores first with two siblings each, then single-thread
    # efficiency cores (the layout Windows reports on Intel hybrid CPUs).
    topology: list[CpuSet] = []
    index = 0
    for core in range(p_cores):
        for _sibling in range(2):
            topology.append(CpuSet(0, index, core, 1))
            index += 1
    for core in range(e_cores):
        topology.append(CpuSet(0, index, p_cores + core, 0))
        index += 1
    return topology


def _everything(topology: list[CpuSet]) -> int:
    mask = 0
    for cpu in topology:
        mask |= cpu.mask
    return mask


@pytest.mark.parametrize("policy", ["physical", "performance", "performance-ht"])
def test_choose_affinity_without_a_floor_matches_select_affinity(policy):
    choice = choose_affinity(_topology(), 0b11111, policy)
    assert choice.mask == select_affinity(_topology(), 0b11111, policy)
    assert choice.policy == choice.requested_policy == policy


def test_choose_affinity_keeps_performance_cores_at_the_floor():
    topology = _hybrid(4, 8)
    choice = choose_affinity(
        topology, _everything(topology), "performance", min_performance_cores=4
    )
    assert (choice.policy, choice.mask) == ("performance", 0x55)


@pytest.mark.parametrize("policy", ["performance", "performance-ht"])
def test_choose_affinity_falls_back_to_physical_below_the_floor(policy):
    topology = _hybrid(3, 8)
    everything = _everything(topology)
    choice = choose_affinity(topology, everything, policy, min_performance_cores=4)
    assert choice.requested_policy == policy
    assert choice.policy == "physical"
    assert choice.mask == select_affinity(topology, everything, "physical")


def test_floor_counts_physical_cores_not_logical_cpus():
    # Two P cores are four logical CPUs; a floor of four still applies.
    topology = _hybrid(2, 8)
    choice = choose_affinity(
        topology, _everything(topology), "performance", min_performance_cores=4
    )
    assert choice.policy == "physical"
    assert (1, 2, 4) in choice.classes


def test_floor_never_touches_the_physical_policy():
    topology = _hybrid(1, 8)
    choice = choose_affinity(
        topology, _everything(topology), "physical", min_performance_cores=99
    )
    assert (choice.policy, choice.requested_policy) == ("physical", "physical")


def test_floor_ignores_a_cpu_with_one_efficiency_class():
    topology = [CpuSet(0, index, index // 2, 0) for index in range(4)]
    choice = choose_affinity(topology, 0b1111, "performance", min_performance_cores=4)
    assert choice.policy == "performance"
    assert choice.mask == select_affinity(topology, 0b1111, "physical") == 0b0101


def test_floor_is_judged_inside_the_allowed_mask():
    topology = _hybrid(6, 8)
    # Three allowed P cores plus every E core: two classes, below the floor.
    mixed = choose_affinity(topology, 0xFF03F, "performance", min_performance_cores=4)
    assert mixed.policy == "physical"
    # Only P cores allowed: a single class, so there is nothing to choose.
    only_p = choose_affinity(topology, 0x3F, "performance", min_performance_cores=4)
    assert (only_p.policy, only_p.mask) == ("performance", 0x15)


def test_choose_affinity_reports_the_topology_it_saw():
    topology = _hybrid(6, 8)
    choice = choose_affinity(topology, _everything(topology), "performance")
    assert choice.classes == ((1, 6, 12), (0, 8, 8))
    assert (choice.logical_cpus, choice.cores, choice.selected_cpus) == (20, 14, 6)


def test_choose_affinity_still_validates_its_inputs():
    with pytest.raises(ValueError, match="policy"):
        choose_affinity(_topology(), 0b1, "turbo", min_performance_cores=4)
    with pytest.raises(CpuTopologyError, match="allowed mask"):
        choose_affinity(_topology(), 1 << 9, "performance", min_performance_cores=4)


def test_describe_affinity_is_a_stable_log_string():
    topology = _hybrid(6, 8)
    everything = _everything(topology)
    choice = choose_affinity(topology, everything, "performance", min_performance_cores=4)
    assert describe_affinity(choice, everything) == (
        "logical=20 cores=14 classes=1:6c/12t,0:8c/8t policy=performance "
        "allowed=0xfffff selected=0x555"
    )


def test_describe_affinity_names_the_fallback():
    topology = _hybrid(2, 8)
    everything = _everything(topology)
    choice = choose_affinity(topology, everything, "performance", min_performance_cores=4)
    assert "policy=physical(requested=performance)" in describe_affinity(choice, everything)


class _FakeKey:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _fake_winreg(value=None, error=None):
    def open_key(_root, path):
        if error is not None:
            raise error
        assert path == r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        return _FakeKey()

    def query_value(_key, name):
        assert name == "ProcessorNameString"
        return value, 1

    return types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=object(), OpenKey=open_key, QueryValueEx=query_value
    )


def test_cpu_model_name_collapses_registry_padding(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "winreg", _fake_winreg("  Intel(R)  Core(TM) i7   CPU @ 2.60GHz ")
    )
    assert cpu_model_name() == "Intel(R) Core(TM) i7 CPU @ 2.60GHz"


def test_cpu_model_name_is_empty_when_the_registry_is_unreadable(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", _fake_winreg(error=OSError("denied")))
    assert cpu_model_name() == ""


def test_cpu_model_name_is_empty_without_winreg(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", None)  # `import winreg` fails
    assert cpu_model_name() == ""


def test_windows_build_reports_the_build_number(monkeypatch):
    monkeypatch.setattr(
        sys, "getwindowsversion", lambda: types.SimpleNamespace(build=22631), raising=False
    )
    assert windows_build() == 22631


def test_windows_build_is_zero_when_unavailable(monkeypatch):
    def broken():
        raise OSError("unavailable")

    monkeypatch.setattr(sys, "getwindowsversion", broken, raising=False)
    assert windows_build() == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_real_cpu_identity_is_readable():
    assert isinstance(cpu_model_name(), str)
    assert windows_build() > 0
