from __future__ import annotations

import io
import logging
import os
import threading
from pathlib import Path

import numpy as np
import pytest

import live_runtime_client as lrc
from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError
from transcribe.runtime_cpu import CpuSet, CpuTopologyError


class _StdoutProcess:
    def __init__(self, stdout: str) -> None:
        self.stdout = io.StringIO(stdout)
        self.killed = False

    def poll(self):
        return None

    def kill(self) -> None:
        self.killed = True


def test_retired_runtime_client_cannot_respawn_or_send_late_unload(monkeypatch, tmp_path):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    monkeypatch.setattr(lrc, "_CLIENT", client)
    pending, slot = threading.Event(), {}
    client._pending[1] = (pending, slot)
    process = _StdoutProcess("")
    client._process = process
    lrc.retire_live_runtime_client(client)
    assert process.killed and pending.is_set()
    assert "error" in slot
    fresh = lrc.get_live_runtime_client()
    assert fresh is not client
    monkeypatch.setattr(lrc.subprocess, "Popen", lambda *a, **k: pytest.fail("retired client respawned"))
    with pytest.raises(LiveRuntimeWorkerError, match="retired"):
        client.unload_model()
    assert lrc.get_live_runtime_client() is fresh


def test_retiring_an_old_client_does_not_detach_the_next_client(monkeypatch, tmp_path):
    old = LiveRuntimeClient(model_root=tmp_path)
    new = LiveRuntimeClient(model_root=tmp_path)
    monkeypatch.setattr(lrc, "_CLIENT", new)
    lrc.retire_live_runtime_client(old)
    assert lrc.get_live_runtime_client() is new


def test_a_process_spawned_during_retirement_is_killed_before_any_request(monkeypatch, tmp_path):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    process = _StdoutProcess("")

    def spawn(*args, **kwargs):
        client._retired = True
        return process

    monkeypatch.setattr(lrc.subprocess, "Popen", spawn)
    with pytest.raises(LiveRuntimeWorkerError, match="retired"):
        client._start()
    assert process.killed and client._process is None


def test_client_sends_two_streams_and_pcm16(monkeypatch, tmp_path):
    model_root = tmp_path / "models"
    model_root.mkdir()
    model = model_root / "model.gguf"
    model.write_bytes(b"model")
    client = LiveRuntimeClient(model_root=model_root, executable=tmp_path / "worker.exe")
    calls = []

    def request(method, params, timeout=30.0):
        calls.append((method, params))
        if method == "hello":
            return {"protocol_version": 1}
        return {"committed": "", "unstable": ""}

    monkeypatch.setattr(client, "_request", request)

    client.hello()
    client.load_model(model, "cpu")
    client.begin("me", "en-US")
    client.begin("them", "en-US")
    client.feed("me", np.array([-1, 0, 1], dtype=np.int16))
    client.finalize("them")

    assert [item[0] for item in calls] == [
        "hello", "load_model", "begin", "begin", "feed", "finalize"
    ]
    assert calls[4][1]["pcm16"] == "//8AAAEA"


def test_begin_omits_context_right_unless_requested():
    import live_runtime_client as lrc

    recorded = {}

    class Fake(lrc.LiveRuntimeClient):
        def _request(self, method, params, timeout=None):
            recorded["call"] = (method, dict(params))
            return {}

    fake = Fake()
    fake.begin("me", "ru-RU")
    assert recorded["call"] == ("begin", {"stream": "me", "language": "ru-RU"})
    fake.begin("me", "ru-RU", context_right=13)
    assert recorded["call"] == (
        "begin", {"stream": "me", "language": "ru-RU", "context_right": 13},
    )


def test_client_rejects_model_outside_root(monkeypatch, tmp_path):
    root = tmp_path / "models"
    root.mkdir()
    client = LiveRuntimeClient(model_root=root, executable=tmp_path / "worker.exe")
    monkeypatch.setattr(client, "_request", lambda *_args, **_kwargs: {})
    with pytest.raises(LiveRuntimeWorkerError):
        client.load_model(tmp_path / "outside.gguf")


def test_client_rejects_wrong_protocol(monkeypatch, tmp_path):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    monkeypatch.setattr(client, "_request", lambda *_args, **_kwargs: {"protocol_version": 2})
    monkeypatch.setattr(client, "close", lambda **_kwargs: None)
    with pytest.raises(LiveRuntimeWorkerError, match="protocol mismatch"):
        client.hello()


@pytest.mark.parametrize(
    ("stdout", "error"),
    [
        ("not-json\n", "invalid JSON"),
        ("[]\n", "object required"),
        ('{"id":99,"ok":true,"result":{}}\n', "unknown response id 99"),
    ],
)
def test_client_terminates_worker_on_protocol_desync(tmp_path, stdout, error):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    process = _StdoutProcess(stdout)
    event = threading.Event()
    slot = {}
    client._process = process
    client._pending[1] = (event, slot)

    client._read_stdout(process)

    assert process.killed is True
    assert client._process is None
    assert event.is_set()
    assert slot["error"].endswith(error)


class _FakeProcess:
    def __init__(self) -> None:
        self.stdout = io.StringIO("")
        self.stderr = io.StringIO("")
        self.stdin = io.StringIO()
        self.pid = 4242
        self.returncode = None
        self.killed = False

    def poll(self):
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


def _install_fake_popen(monkeypatch, events: list | None = None):
    created: list[tuple[tuple, dict, _FakeProcess]] = []

    def popen(args, **options):
        process = _FakeProcess()
        created.append((args, options, process))
        if events is not None:
            events.append(("popen", process))
        return process

    monkeypatch.setattr(lrc.subprocess, "Popen", popen)
    return created


def test_default_launch_keeps_old_process_options(monkeypatch, tmp_path):
    created = _install_fake_popen(monkeypatch)
    applied = []
    monkeypatch.setattr(
        lrc, "apply_process_affinity",
        lambda process, mask: applied.append((process, mask)),
    )
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")

    client._start()

    _args, options, _process = created[0]
    assert "env" not in options
    assert applied == []


def test_vulkan_devices_are_child_only_environment(monkeypatch, tmp_path):
    created = _install_fake_popen(monkeypatch)
    client = LiveRuntimeClient(
        model_root=tmp_path,
        executable=tmp_path / "worker.exe",
        vulkan_devices=(1, 3),
    )
    before = dict(os.environ)

    client._start()

    _args, options, _process = created[0]
    assert options["env"]["GGML_VK_VISIBLE_DEVICES"] == "1,3"
    assert set(os.environ).issubset(options["env"])
    assert dict(os.environ) == before


def test_cpu_affinity_applied_to_the_new_child_before_requests(monkeypatch, tmp_path):
    events: list = []
    created = _install_fake_popen(monkeypatch, events)
    monkeypatch.setattr(
        lrc, "apply_process_affinity",
        lambda process, mask: events.append(("affinity", process, mask)),
    )
    client = LiveRuntimeClient(
        model_root=tmp_path,
        executable=tmp_path / "worker.exe",
        cpu_affinity=0b0101,
    )

    client._start()

    assert events == [("popen", created[0][2]), ("affinity", created[0][2], 0b0101)]


def test_affinity_failure_kills_only_the_new_child(monkeypatch, tmp_path):
    created = _install_fake_popen(monkeypatch)

    def fail(_process, _mask):
        raise CpuTopologyError("requested CPUs are not allowed")

    monkeypatch.setattr(lrc, "apply_process_affinity", fail)
    old_process = _FakeProcess()
    old_process.returncode = 0  # already dead and abandoned
    client = LiveRuntimeClient(
        model_root=tmp_path,
        executable=tmp_path / "worker.exe",
        cpu_affinity=0b0101,
    )
    client._process = old_process

    with pytest.raises(LiveRuntimeWorkerError, match="cpu affinity failed"):
        client._start()

    new_process = created[0][2]
    assert new_process.killed is True
    assert new_process.stdin.closed is True
    assert old_process.killed is False
    assert client._process is old_process
    assert client._pending == {}


@pytest.mark.parametrize("value", [0, -1, True, "5", 1.5])
def test_cpu_affinity_must_be_a_positive_int(value):
    with pytest.raises(ValueError, match="cpu_affinity"):
        LiveRuntimeClient(cpu_affinity=value)
    with pytest.raises(ValueError, match="gpu_affinity"):
        LiveRuntimeClient(gpu_affinity=value)


@pytest.mark.parametrize("value", [(), (-1,), (1, "2"), "1", (True,)])
def test_vulkan_devices_must_be_non_negative_ints(value):
    with pytest.raises(ValueError, match="vulkan_devices"):
        LiveRuntimeClient(vulkan_devices=value)


def _smt_topology(cores: int) -> list[CpuSet]:
    # Two logical siblings per physical core: (0, 1), (2, 3), ...
    return [
        CpuSet(group=0, logical_index=index, core_index=index // 2, efficiency_class=0)
        for index in range(cores * 2)
    ]


def test_default_affinity_takes_one_logical_cpu_per_physical_core(monkeypatch):
    # BUG-047: a 4-core/8-thread laptop must run 4 native threads, not 8.
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFF)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: _smt_topology(4))

    assert lrc.default_cpu_affinity() == 0x55


def test_default_affinity_stays_inside_the_allowed_mask(monkeypatch):
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0x0F)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: _smt_topology(4))

    assert lrc.default_cpu_affinity() == 0x05


def _hybrid_topology(p_cores: int, e_cores: int) -> list[CpuSet]:
    # Performance cores first with two siblings each, then single-thread
    # efficiency cores: the layout Windows reports on Intel hybrid CPUs.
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


def _all_cpus(topology: list[CpuSet]) -> int:
    mask = 0
    for cpu in topology:
        mask |= cpu.mask
    return mask


def test_default_affinity_prefers_one_thread_per_performance_core(monkeypatch):
    # The BUG-055 machine: 6 P cores with Hyper-Threading + 8 E cores. The
    # alpha.363 `physical` mask was 0xff555; only the P cores remain.
    topology = _hybrid_topology(6, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_cpu_affinity() == 0x555


def test_default_affinity_respects_parent_allowed_mask_on_hybrid_cpu(monkeypatch):
    # P core 0 and the second E core are not allowed; four P cores remain.
    topology = _hybrid_topology(5, 2)
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0x7FC)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_cpu_affinity() == 0x154


@pytest.mark.parametrize(
    ("p_cores", "e_cores", "expected"),
    [
        (2, 8, 0xFF5),   # 2P+8E laptop: every physical core, not a 2-thread pool
        (3, 4, 0x3D5),   # just below the floor
        (4, 4, 0x55),    # at the floor: performance cores only
    ],
)
def test_default_affinity_needs_four_physical_performance_cores(
    monkeypatch, p_cores, e_cores, expected
):
    topology = _hybrid_topology(p_cores, e_cores)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_cpu_affinity() == expected


def test_default_affinity_floor_counts_only_allowed_performance_cores(monkeypatch):
    # Six P cores exist, but the parent may use three: below the floor, so the
    # allowed P and E cores are all kept (one logical CPU each).
    topology = _hybrid_topology(6, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFF03F)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_cpu_affinity() == 0xFF015


def test_default_affinity_falls_back_when_parent_allows_only_efficiency_cores(monkeypatch):
    topology = [CpuSet(0, 0, 0, 1), CpuSet(0, 1, 1, 0), CpuSet(0, 2, 2, 0)]
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0b110)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_cpu_affinity() is None


@pytest.mark.parametrize(
    ("p_cores", "e_cores", "expected"),
    # Two P cores are enough on the GPU path; one is unmeasured, and a CPU with
    # a single class has no better cores to choose.
    [(1, 8, None), (2, 8, 0x4), (3, 8, 0x10), (4, 8, 0x55), (6, 8, 0x555), (4, 0, None)],
)
def test_few_performance_cores_are_left_to_the_audio_engine_but_one(monkeypatch, p_cores, e_cores, expected):
    topology = _hybrid_topology(p_cores, e_cores)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    assert lrc.default_gpu_affinity() == expected


def test_gpu_affinity_without_topology_keeps_the_launch_mask(monkeypatch):
    def broken():
        raise CpuTopologyError("no topology")

    monkeypatch.setattr(lrc, "cpu_sets", broken)
    assert lrc.default_gpu_affinity() is None


def _client_with_backends(monkeypatch, tmp_path, backends, **options):
    """A client whose runtime reports ``backends`` for successive model loads."""
    replies = iter(backends)
    applied: list[tuple[int, int]] = []
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFFF)
    monkeypatch.setattr(
        lrc, "apply_process_affinity",
        lambda _process, mask, *, allowed: applied.append((mask, allowed)),
    )
    client = LiveRuntimeClient(model_root=tmp_path, **options)
    client._process = _FakeProcess()
    client._request = lambda method, params, timeout=None: {"backend": next(replies)}
    return client, applied


def test_affinity_follows_the_backend_of_every_model_load(monkeypatch, tmp_path):
    client, applied = _client_with_backends(
        monkeypatch, tmp_path, ["CPU", "Vulkan0", "Vulkan0", "CPU", "CPU"],
        cpu_affinity=0xFF5, gpu_affinity=0x5,
    )
    client.applied_cpu_affinity = 0xFF5  # what _start() verified
    seen = []
    for _ in range(5):
        client.load_model(tmp_path / "model.gguf")
        seen.append(client.applied_cpu_affinity)
    # Narrowed once for the GPU, widened back once for the CPU fallback.
    assert applied == [(0x5, 0xFFF), (0xFF5, 0xFFF)]
    assert seen == [0xFF5, 0x5, 0x5, 0xFF5, 0xFF5]


def test_cpu_fallback_restores_an_inherited_mask(monkeypatch, tmp_path):
    client, applied = _client_with_backends(
        monkeypatch, tmp_path, ["CPU", "Vulkan0", "CPU", "CPU"], gpu_affinity=0x5,
    )
    for _ in range(4):
        client.load_model(tmp_path / "model.gguf")
    assert applied == [(0x5, 0xFFF), (0xFFF, 0xFFF)]


@pytest.mark.parametrize("options", [{}, {"cpu_affinity": 0x55}])
def test_without_a_gpu_mask_a_model_load_never_touches_affinity(monkeypatch, tmp_path, options):
    client, applied = _client_with_backends(
        monkeypatch, tmp_path, ["Vulkan0", "CPU"], **options,
    )
    client.load_model(tmp_path / "model.gguf")
    client.load_model(tmp_path / "model.gguf")
    assert applied == []


def test_a_failed_repin_keeps_the_model_and_is_not_retried(monkeypatch, tmp_path, caplog):
    client, _applied = _client_with_backends(
        monkeypatch, tmp_path, ["Vulkan0", "CPU", "Vulkan0"],
        cpu_affinity=0xFF5, gpu_affinity=0x5,
    )
    client.applied_cpu_affinity = 0xFF5
    attempts = []

    def fail(_process, mask, *, allowed):
        attempts.append(mask)
        raise CpuTopologyError("child affinity readback mismatch")

    monkeypatch.setattr(lrc, "apply_process_affinity", fail)
    with caplog.at_level("WARNING", logger=lrc.__name__):
        assert client.load_model(tmp_path / "model.gguf") == {"backend": "Vulkan0"}
        client.load_model(tmp_path / "model.gguf")
        client.load_model(tmp_path / "model.gguf")
    assert attempts == [0x5]
    assert client.applied_cpu_affinity is None
    assert "not verified" in caplog.text


def test_a_child_restarted_without_app_affinity_is_not_repinned(monkeypatch, tmp_path):
    _install_fake_popen(monkeypatch)
    calls = []

    def fail(_process, mask, **_options):
        calls.append(mask)
        raise CpuTopologyError("child affinity readback mismatch")

    monkeypatch.setattr(lrc, "apply_process_affinity", fail)
    client = LiveRuntimeClient(
        model_root=tmp_path, executable=tmp_path / "worker.exe",
        cpu_affinity=0xFF5, gpu_affinity=0x5, strict_cpu_affinity=False,
    )
    client._start()
    client._follow_backend("Vulkan0")
    assert calls == [0xFF5]


def test_shared_client_applies_hybrid_policy_before_model_requests(monkeypatch, tmp_path):
    topology = _hybrid_topology(4, 2)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    monkeypatch.setattr(lrc, "_CLIENT", None)
    events = []
    created = _install_fake_popen(monkeypatch, events)
    monkeypatch.setattr(lrc, "apply_process_affinity", lambda process, mask: events.append(("affinity", process, mask)))
    client = lrc.get_live_runtime_client()
    client.executable = tmp_path / "worker.exe"
    client.model_root = tmp_path
    client._start()
    assert events == [("popen", created[0][2]), ("affinity", created[0][2], 0x55)]
    assert client.applied_cpu_affinity == 0x55


def test_default_affinity_leaves_a_cpu_without_siblings_unrestricted(monkeypatch):
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0x0F)
    monkeypatch.setattr(
        lrc, "cpu_sets",
        lambda: [CpuSet(group=0, logical_index=i, core_index=i, efficiency_class=0)
                 for i in range(4)],
    )

    assert lrc.default_cpu_affinity() is None


def test_default_affinity_without_topology_is_unrestricted(monkeypatch):
    def unavailable():
        raise CpuTopologyError("Windows APIs are required for CPU topology")

    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFF)
    monkeypatch.setattr(lrc, "cpu_sets", unavailable)

    assert lrc.default_cpu_affinity() is None


def _topology_log(caplog) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "live_runtime_client" and "cpu topology" in record.getMessage()
    ]


def _fixed_identity(monkeypatch) -> None:
    monkeypatch.setattr(lrc, "cpu_model_name", lambda: "Test CPU")
    monkeypatch.setattr(lrc, "windows_build", lambda: 22631)


def test_default_affinity_logs_the_topology_it_acted_on(monkeypatch, caplog):
    topology = _hybrid_topology(6, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    _fixed_identity(monkeypatch)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        lrc.default_cpu_affinity()
    assert _topology_log(caplog) == [
        "live runtime: cpu topology: cpu='Test CPU' windows_build=22631 "
        "logical=20 cores=14 classes=1:6c/12t,0:8c/8t policy=performance "
        "allowed=0xfffff selected=0x555 expected_threads=6"
    ]


def test_default_affinity_log_names_the_floor_fallback(monkeypatch, caplog):
    topology = _hybrid_topology(2, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    _fixed_identity(monkeypatch)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        lrc.default_cpu_affinity()
    assert _topology_log(caplog) == [
        "live runtime: cpu topology: cpu='Test CPU' windows_build=22631 "
        "logical=12 cores=10 classes=1:2c/4t,0:8c/8t "
        "policy=physical(requested=performance) "
        "allowed=0xfff selected=0xff5 expected_threads=8"
    ]


def test_topology_log_shows_a_flat_cpu_that_the_policy_cannot_split(monkeypatch, caplog):
    # Windows reporting a single class is the "fix has nothing to act on" case.
    topology = [CpuSet(0, index, index // 2, 0) for index in range(8)]
    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFF)
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    _fixed_identity(monkeypatch)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        assert lrc.default_cpu_affinity() == 0x55
    assert "classes=0:4c/8t policy=performance" in _topology_log(caplog)[0]


def test_topology_log_caps_the_expected_thread_count(monkeypatch, caplog):
    topology = _smt_topology(16)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    _fixed_identity(monkeypatch)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        lrc.default_cpu_affinity()
    assert _topology_log(caplog)[0].endswith("expected_threads=8")


def test_topology_log_marks_an_unreadable_cpu_and_build(monkeypatch, caplog):
    topology = _hybrid_topology(6, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)
    monkeypatch.setattr(lrc, "cpu_model_name", lambda: "")
    monkeypatch.setattr(lrc, "windows_build", lambda: 0)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        lrc.default_cpu_affinity()
    assert _topology_log(caplog)[0].startswith(
        "live runtime: cpu topology: cpu='unknown' windows_build=unknown "
    )


def test_unavailable_topology_writes_no_topology_line(monkeypatch, caplog):
    def unavailable():
        raise CpuTopologyError("Windows APIs are required for CPU topology")

    monkeypatch.setattr(lrc, "current_affinity", lambda: 0xFF)
    monkeypatch.setattr(lrc, "cpu_sets", unavailable)
    with caplog.at_level(logging.INFO, logger="live_runtime_client"):
        assert lrc.default_cpu_affinity() is None
    assert _topology_log(caplog) == []
    assert any("preferred-core affinity unavailable" in r.getMessage() for r in caplog.records)


def test_topology_log_failure_never_changes_the_launch(monkeypatch):
    topology = _hybrid_topology(6, 8)
    monkeypatch.setattr(lrc, "current_affinity", lambda: _all_cpus(topology))
    monkeypatch.setattr(lrc, "cpu_sets", lambda: topology)

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(lrc, "describe_affinity", broken)
    assert lrc.default_cpu_affinity() == 0x555


def test_shared_client_uses_the_best_effort_physical_core_default(monkeypatch):
    monkeypatch.setattr(lrc, "_CLIENT", None)
    monkeypatch.setattr(lrc, "default_cpu_affinity", lambda: 0x55)
    monkeypatch.setattr(lrc, "default_gpu_affinity", lambda: 0x5)

    client = lrc.get_live_runtime_client()

    assert client.cpu_affinity == 0x55
    assert client.gpu_affinity == 0x5
    assert client.strict_cpu_affinity is False


def test_explicit_affinity_stays_strict_by_default():
    assert LiveRuntimeClient(cpu_affinity=0b0101).strict_cpu_affinity is True


def test_applied_affinity_is_recorded_for_the_child(monkeypatch, tmp_path):
    _install_fake_popen(monkeypatch)
    monkeypatch.setattr(lrc, "apply_process_affinity", lambda _process, mask: mask)
    client = LiveRuntimeClient(
        model_root=tmp_path,
        executable=tmp_path / "worker.exe",
        cpu_affinity=0x55,
        strict_cpu_affinity=False,
    )

    client._start()

    assert client.applied_cpu_affinity == 0x55


def test_best_effort_affinity_failure_restarts_child_without_app_mask(
    monkeypatch, tmp_path, caplog,
):
    created = _install_fake_popen(monkeypatch)

    def fail(_process, _mask):
        raise CpuTopologyError("child affinity readback mismatch")

    monkeypatch.setattr(lrc, "apply_process_affinity", fail)
    client = LiveRuntimeClient(
        model_root=tmp_path,
        executable=tmp_path / "worker.exe",
        cpu_affinity=0x55,
        strict_cpu_affinity=False,
        vulkan_devices=(1,),
    )

    before = dict(os.environ)
    with caplog.at_level("WARNING", logger="live_runtime_client"):
        process = client._start()

    assert len(created) == 2
    assert created[0][2].killed is True
    assert process is created[1][2]
    assert process.killed is False
    assert client.applied_cpu_affinity is None
    assert created[0][1]["env"]["GGML_VK_VISIBLE_DEVICES"] == "1"
    assert created[1][1]["env"]["GGML_VK_VISIBLE_DEVICES"] == "1"
    assert dict(os.environ) == before
    assert any("restarted without app affinity" in record.message for record in caplog.records)


@pytest.mark.parametrize("strict", [False, True])
def test_best_effort_does_not_spawn_again_if_child_cannot_be_stopped(monkeypatch, tmp_path, strict):
    created = _install_fake_popen(monkeypatch)
    monkeypatch.setattr(lrc, "apply_process_affinity", lambda *_: (_ for _ in ()).throw(CpuTopologyError("readback failed")))
    monkeypatch.setattr(LiveRuntimeClient, "_abandon_process", lambda *_: None)
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe", cpu_affinity=1, strict_cpu_affinity=strict)
    with pytest.raises(LiveRuntimeWorkerError, match="could not stop child"):
        client._start()
    assert len(created) == 1
    assert client._process is created[0][2]
    assert client._retired is True
    with pytest.raises(LiveRuntimeWorkerError, match="retired"):
        client._start()


def test_best_effort_restart_failure_does_not_leave_first_child_alive(monkeypatch, tmp_path):
    created = []
    def spawn(*_args, **_kwargs):
        if created:
            raise OSError("spawn failed")
        process = _FakeProcess()
        created.append(process)
        return process
    monkeypatch.setattr(lrc.subprocess, "Popen", spawn)
    monkeypatch.setattr(lrc, "apply_process_affinity", lambda *_: (_ for _ in ()).throw(CpuTopologyError("readback failed")))
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe", cpu_affinity=1, strict_cpu_affinity=False)
    with pytest.raises(LiveRuntimeWorkerError, match="spawn failed"):
        client._start()
    assert created[0].killed
    assert created[0].stdin.closed


def test_shared_client_recovers_after_retired_child_exits(monkeypatch):
    old = LiveRuntimeClient()
    old._retired = True
    child = _FakeProcess()
    old._process = child
    monkeypatch.setattr(lrc, "_CLIENT", old)
    monkeypatch.setattr(lrc, "default_cpu_affinity", lambda: None)
    assert lrc.get_live_runtime_client() is old
    child.returncode = -9
    fresh = lrc.get_live_runtime_client()
    assert fresh is not old
    assert not fresh._retired


@pytest.mark.parametrize("retire_at", ["affinity", "restart"])
def test_retirement_during_best_effort_restart_does_not_leave_a_live_child(monkeypatch, tmp_path, retire_at):
    created = []
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe", cpu_affinity=1, strict_cpu_affinity=False)
    def spawn(*_args, **_kwargs):
        process = _FakeProcess()
        created.append(process)
        if len(created) == 2 and retire_at == "restart":
            client._retired = True
        return process
    def fail(*_args):
        if retire_at == "affinity":
            client._retired = True
        raise CpuTopologyError("readback failed")
    monkeypatch.setattr(lrc.subprocess, "Popen", spawn)
    monkeypatch.setattr(lrc, "apply_process_affinity", fail)
    with pytest.raises(LiveRuntimeWorkerError, match="retired"):
        client._start()
    assert len(created) == (1 if retire_at == "affinity" else 2)
    assert all(process.killed for process in created)
