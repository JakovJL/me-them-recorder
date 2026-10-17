from __future__ import annotations

import json

import numpy as np
import pytest

from tools import live_benchmark
from tools.live_benchmark import (
    BATCH_SAMPLES,
    BenchmarkSample,
    aggregate_results,
    load_manifest,
    percentile,
    run_pair,
    run_sample,
    word_error_rate,
)


def test_word_error_rate_and_percentile():
    assert word_error_rate("one two three", "one too three") == pytest.approx(1 / 3)
    assert word_error_rate("你好世界", "你好世界", "zh") == 0.0
    assert word_error_rate("你好世界", "你好世", "zh") == pytest.approx(1 / 4)
    assert word_error_rate("", "") == 0.0
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)


def test_manifest_rejects_audio_outside_its_directory(tmp_path):
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"wav")
    folder = tmp_path / "corpus"
    folder.mkdir()
    manifest = folder / "samples.jsonl"
    manifest.write_text(json.dumps({
        "audio": "../outside.wav",
        "reference": "hello",
        "language": "en",
        "mode": "call",
        "channel": "me",
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="escapes"):
        load_manifest(manifest)


def test_manifest_parses_valid_relative_audio(tmp_path):
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"wav")
    manifest = tmp_path / "samples.jsonl"
    manifest.write_text(json.dumps({
        "audio": "sample.wav",
        "reference": "hello",
        "language": "en",
        "mode": "call",
        "channel": "them",
    }), encoding="utf-8")

    sample = load_manifest(manifest)[0]
    assert sample.audio == audio.resolve()
    assert sample.channel == "them"


def test_aggregate_classifies_crashes_and_calculates_metrics():
    result = aggregate_results([
        {
            "status": "ok", "first_visible_seconds": 0.6,
            "rtf": 0.5, "wer": 0.1, "peak_rss_bytes": 100,
        },
        {
            "status": "ok", "first_visible_seconds": 1.0,
            "rtf": 0.7, "wer": 0.3, "peak_rss_bytes": 120,
        },
        {"status": "runtime_exit", "runtime_exit_status": 9},
    ])

    assert result["successful"] == 2
    assert result["crashes"] == 1
    assert result["failures"] == 1
    assert result["display_latency_p50_seconds"] == pytest.approx(0.8)
    assert result["display_latency_p95_seconds"] == pytest.approx(0.98)
    assert result["rtf_mean"] == pytest.approx(0.6)
    assert result["wer_mean"] == pytest.approx(0.2)
    assert result["peak_rss_bytes"] == 120


class _FakeClock:
    """Virtual wall clock; sleeps and client service advance it explicitly."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _FakeClient:
    def __init__(
        self, clock: _FakeClock, *, service_seconds: float = 0.0,
        text: str = "hypothesis words",
    ) -> None:
        self.clock = clock
        self.service_seconds = service_seconds
        self.text = text
        self.calls: list[tuple] = []

    def _charge(self) -> None:
        self.clock.now += self.service_seconds

    def begin(self, stream, language, context_right=None):
        self.calls.append(("begin", stream, language, context_right))
        self._charge()
        return {}

    def feed(self, stream, pcm):
        self.calls.append(("feed", stream, int(np.asarray(pcm).size)))
        self._charge()
        return {"committed": f"{self.text} {stream}", "unstable": ""}

    def finalize(self, stream):
        self.calls.append(("finalize", stream))
        self._charge()
        return {"committed": f"{self.text} {stream}"}


def _install_clock(monkeypatch, clock: _FakeClock) -> None:
    monkeypatch.setattr(live_benchmark, "_monotonic", clock.monotonic)
    monkeypatch.setattr(live_benchmark, "_sleep", clock.sleep)


def _install_pcm(monkeypatch, batch_counts: dict[str, int]) -> None:
    def load(sample):
        return np.zeros(batch_counts[sample.channel] * BATCH_SAMPLES, dtype=np.int16)

    monkeypatch.setattr(live_benchmark, "load_sample_pcm", load)


def _make_sample(tmp_path, channel: str) -> BenchmarkSample:
    audio = tmp_path / f"{channel}.wav"
    audio.write_bytes(b"wav")
    return BenchmarkSample(audio, "reference words", "en", "call", channel)


def test_sample_rtf_excludes_paced_wait(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 4})
    client = _FakeClient(clock, service_seconds=0.05)

    result = run_sample(
        client, _make_sample(tmp_path, "me"), realtime=True, context_right=13
    )

    assert result["status"] == "ok"
    assert result["context_right"] == 13
    assert result["duration_seconds"] == pytest.approx(1.28)
    assert result["service_seconds"] == pytest.approx(0.30)  # begin + 4 feeds + finalize
    assert result["rtf"] == pytest.approx(0.30 / 1.28)
    assert result["rtf"] < 0.5, "paced sleeps must not be counted as service time"
    assert result["paced_wait_seconds"] == pytest.approx(1.08)
    assert result["paced_lag_seconds"] == 0.0
    assert result["processing_seconds"] == pytest.approx(1.38)
    assert result["processing_seconds"] == pytest.approx(
        result["service_seconds"] + result["paced_wait_seconds"]
    )
    assert result["wall_rtf"] == pytest.approx(1.38 / 1.28)
    assert client.calls[0] == ("begin", "me", "en-US", 13)


def test_no_realtime_skips_pacing(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 4})
    client = _FakeClient(clock, service_seconds=0.05)

    result = run_sample(
        client, _make_sample(tmp_path, "me"), realtime=False, context_right=0
    )

    assert result["paced_wait_seconds"] == 0.0
    assert result["paced_lag_seconds"] == 0.0
    assert result["service_seconds"] == pytest.approx(0.30)
    assert result["processing_seconds"] == pytest.approx(0.30)
    assert result["wall_rtf"] == pytest.approx(0.30 / 1.28)


def test_pair_rtf_uses_wall_duration_not_summed_tracks(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 2, "them": 4})
    client = _FakeClient(clock, service_seconds=0.05)

    pair = run_pair(
        client, _make_sample(tmp_path, "me"), _make_sample(tmp_path, "them"),
        realtime=True, context_right=13,
    )

    assert pair["status"] == "ok"
    assert pair["duration_seconds"] == pytest.approx(1.28)  # the longer track
    assert pair["service_seconds"] == pytest.approx(0.50)
    assert pair["rtf"] == pytest.approx(0.50 / 1.28)
    assert pair["rtf"] != pytest.approx(0.50 / 1.92)
    assert pair["paced_wait_seconds"] == pytest.approx(0.93)
    assert pair["wall_seconds"] == pytest.approx(1.43)
    assert pair["wall_rtf"] == pytest.approx(1.43 / 1.28)
    assert [stream["channel"] for stream in pair["streams"]] == ["me", "them"]
    assert [stream["duration_seconds"] for stream in pair["streams"]] == [
        pytest.approx(0.64), pytest.approx(1.28),
    ]
    assert sum(
        stream["service_seconds"] for stream in pair["streams"]
    ) == pytest.approx(pair["service_seconds"])
    begin_calls = [call for call in client.calls if call[0] == "begin"]
    assert begin_calls == [
        ("begin", "me", "en-US", 13),
        ("begin", "them", "en-US", 13),
    ]
    assert [call for call in client.calls if call[0] == "feed"].count(
        ("feed", "me", BATCH_SAMPLES)
    ) == 2


def test_pair_failure_keeps_status_and_no_raw_text(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 1, "them": 1})

    class _FailingClient(_FakeClient):
        def feed(self, stream, pcm):
            raise RuntimeError("feed exploded")

    pair = run_pair(
        _FailingClient(clock), _make_sample(tmp_path, "me"),
        _make_sample(tmp_path, "them"), realtime=False, context_right=0,
    )

    assert pair["status"] == "failed"
    assert all(stream["status"] == "error" for stream in pair["streams"])
    assert all("feed exploded" in stream["error"] for stream in pair["streams"])
    serialized = json.dumps(pair)
    assert "hypothesis words" not in serialized
    assert "reference words" not in serialized
    assert "hypothesis_sha256" not in pair["streams"][0]


def _runtime_files(tmp_path, capabilities=("streaming", "offline-context", "offline", "cpu")):
    version = tmp_path / "runtime" / "v1"
    version.mkdir(parents=True)
    executable = version / "MeThemLiveRuntime.exe"
    executable.write_bytes(b"exe")
    (version / "runtime-manifest.json").write_text(
        json.dumps({
            "runtime_version": "v1", "executable": executable.name,
            "capabilities": list(capabilities),
            "files": [{"path": executable.name, "size": 3,
                       "sha256": live_benchmark.sha256_file(executable)}],
        }),
        encoding="utf-8",
    )
    return executable


def _corpus(tmp_path, entries):
    folder = tmp_path / "corpus"
    folder.mkdir(exist_ok=True)
    for item in entries:
        (folder / item["audio"]).write_bytes(b"wav")
    manifest = folder / "samples.jsonl"
    manifest.write_text(
        "\n".join(json.dumps(item) for item in entries), encoding="utf-8"
    )
    return manifest


def _entry(name: str, channel: str) -> dict:
    return {
        "audio": name,
        "reference": "reference words",
        "language": "en",
        "mode": "call",
        "channel": channel,
    }


def _model_file(tmp_path):
    folder = tmp_path / "models"
    folder.mkdir(exist_ok=True)
    model = folder / "model.gguf"
    model.write_bytes(b"gguf")
    return model


class _MainFakeClient:
    instances: list["_MainFakeClient"] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.calls: list[tuple] = []
        self._process = None
        _MainFakeClient.instances.append(self)

    def hello(self):
        self.calls.append(("hello",))
        return {"protocol_version": 1, "capabilities": ["streaming"]}

    def load_model(self, path, backend):
        self.calls.append(("load_model", str(path), backend))
        return {"backend": "vulkan", "architecture": "parakeet"}

    def begin(self, stream, language, context_right=None):
        self.calls.append(("begin", stream, context_right))
        return {}

    def feed(self, stream, pcm):
        self.calls.append(("feed", stream, int(np.asarray(pcm).size)))
        return {"committed": "hypothesis words", "unstable": ""}

    def finalize(self, stream):
        self.calls.append(("finalize", stream))
        return {"committed": "hypothesis words"}

    def unload_model(self):
        self.calls.append(("unload_model",))

    def shutdown(self):
        pass


def _install_main_client(monkeypatch, client_class=_MainFakeClient):
    _MainFakeClient.instances = []
    monkeypatch.setattr(live_benchmark, "LiveRuntimeClient", client_class)
    return client_class


def _main_args(tmp_path, manifest, executable, model, out, *extra):
    return [
        "--manifest", str(manifest),
        "--model", str(model),
        "--runtime", str(executable),
        "--backend", "cpu",
        "--out", str(out),
        "--no-realtime",
        *extra,
    ]


def test_main_records_resolved_backend_context_and_stays_private(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 2})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "reports" / "run.json"

    code = live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out))

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "ok"
    assert report["backend_requested"] == "cpu"
    assert report["backend_resolved"] == "vulkan"
    assert report["context_right_requested"] == 13
    assert report["cpu_affinity_requested"] is None
    assert report["runtime_capabilities"] == ["cpu", "offline", "offline-context", "streaming"]
    assert report["samples"][0]["iteration"] == 1
    assert report["aggregate"]["successful"] == 1
    client = _MainFakeClient.instances[-1]
    assert ("begin", "me", 13) in client.calls
    assert ("load_model", str(model.resolve()), "cpu") in client.calls
    assert client.kwargs["cpu_affinity"] is None
    assert client.kwargs["vulkan_devices"] is None
    serialized = out.read_text(encoding="utf-8")
    assert "reference words" not in serialized
    assert "hypothesis words" not in serialized
    assert report["samples"][0]["reference_sha256"]
    assert report["samples"][0]["hypothesis_sha256"]


def test_main_passes_child_launch_controls(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out,
        "--cpu-mask", "0x5", "--vulkan-device", "1",
    ))

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["cpu_mask_requested"] == 5
    assert report["cpu_affinity_requested"] == 5
    assert report["vulkan_devices_requested"] == [1]
    client = _MainFakeClient.instances[-1]
    assert client.kwargs["cpu_affinity"] == 5
    assert client.kwargs["vulkan_devices"] == (1,)


def test_main_cpu_policy_selects_from_allowed_topology(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    monkeypatch.setattr(live_benchmark, "cpu_sets", lambda: ["topology"])
    monkeypatch.setattr(live_benchmark, "current_affinity", lambda: 0b1111)
    seen = {}

    def select(topology, allowed, policy):
        seen.update({"topology": topology, "allowed": allowed, "policy": policy})
        return 0b0101

    monkeypatch.setattr(live_benchmark, "select_affinity", select)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out, "--cpu-policy", "physical",
    ))

    assert code == 0
    assert seen == {"topology": ["topology"], "allowed": 0b1111, "policy": "physical"}
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["cpu_policy"] == "physical"
    assert report["cpu_affinity_requested"] == 0b0101


def test_main_paired_uses_wall_duration(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 2, "them": 4})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me"), _entry("them.wav", "them")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out, "--paired",
    ))

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["paired"] is True
    assert len(report["pairs"]) == 1
    assert len(report["samples"]) == 2
    pair = report["pairs"][0]
    assert pair["iteration"] == 1
    assert pair["duration_seconds"] == pytest.approx(1.28)
    assert pair["rtf"] == pytest.approx(pair["service_seconds"] / 1.28)
    assert [stream["channel"] for stream in pair["streams"]] == ["me", "them"]


def test_main_repeat_runs_every_sample_again(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out, "--repeat", "3",
    ))

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["repeat"] == 3
    assert [sample["iteration"] for sample in report["samples"]] == [1, 2, 3]


def test_main_refuses_positive_context_without_manifest_capability(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path, capabilities=("streaming",))
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out))

    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "error"
    assert "offline-context" in report["error"]
    assert _MainFakeClient.instances == []


def test_main_allows_context_zero_without_manifest_capability(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path, capabilities=("streaming",))
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out, "--context-right", "0",
    ))

    assert code == 0
    client = _MainFakeClient.instances[-1]
    assert ("begin", "me", None) in client.calls
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["samples"][0]["context_right"] == 0


def test_main_load_failure_writes_report_and_exits_nonzero(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})

    class _FailingClient(_MainFakeClient):
        def load_model(self, path, backend):
            raise RuntimeError("load exploded")

    _install_main_client(monkeypatch, _FailingClient)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out))

    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "error"
    assert "load exploded" in report["error"]
    assert report["samples"] == []


def test_main_sample_failure_writes_report_and_exits_nonzero(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})

    class _FailingClient(_MainFakeClient):
        def feed(self, stream, pcm):
            raise RuntimeError("feed exploded")

    _install_main_client(monkeypatch, _FailingClient)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out))

    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["samples"][0]["status"] == "error"
    assert "feed exploded" in report["samples"][0]["error"]
    assert report["aggregate"]["failures"] == 1


def test_main_classifies_a_dead_worker_as_runtime_exit(monkeypatch, tmp_path):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})

    class _DeadProcess:
        returncode = 9

        def poll(self):
            return 9

    class _CrashingClient(_MainFakeClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._process = _DeadProcess()

        def feed(self, stream, pcm):
            raise RuntimeError("worker died")

    _install_main_client(monkeypatch, _CrashingClient)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out))

    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["samples"][0]["status"] == "runtime_exit"
    assert report["samples"][0]["runtime_exit_status"] == 9
    assert "cpu_affinity_actual_error" in report
    assert report["cpu_affinity_actual"] is None


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([_entry("a.wav", "me"), _entry("b.wav", "them"), _entry("c.wav", "me")],
         "exactly two"),
        ([_entry("a.wav", "me"), _entry("b.wav", "me")], "one me and one them"),
    ],
)
def test_main_paired_requires_one_me_and_one_them(monkeypatch, tmp_path, entries, message):
    _install_clock(monkeypatch, _FakeClock())
    _install_pcm(monkeypatch, {"me": 1})
    _install_main_client(monkeypatch)
    executable = _runtime_files(tmp_path)
    manifest = _corpus(tmp_path, entries)
    model = _model_file(tmp_path)
    out = tmp_path / "run.json"

    code = live_benchmark.main(_main_args(
        tmp_path, manifest, executable, model, out, "--paired",
    ))

    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "error"
    assert message in report["error"]


def test_cli_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as excinfo:
        live_benchmark.main(["--help"])
    assert excinfo.value.code == 0
    help_text = capsys.readouterr().out
    assert "--paired" in help_text
    assert "--cpu-policy" in help_text
    assert "--vulkan-device" in help_text


@pytest.mark.parametrize("target", ["model", "runtime", "manifest", "audio"])
def test_output_cannot_replace_any_input(monkeypatch, tmp_path, target):
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    executable = _runtime_files(tmp_path)
    model = _model_file(tmp_path)
    protected = {
        "model": model, "runtime": executable, "manifest": manifest,
        "audio": manifest.parent / "me.wav",
    }[target]
    before = protected.read_bytes()
    clients = _install_main_client(monkeypatch)
    with pytest.raises(SystemExit) as failure:
        live_benchmark.main(_main_args(tmp_path, manifest, executable, model, protected))
    assert failure.value.code == 2
    assert protected.read_bytes() == before
    assert clients.instances == []


def test_context_capability_is_bound_to_actual_executable(monkeypatch, tmp_path):
    manifest = _corpus(tmp_path, [_entry("me.wav", "me")])
    executable = _runtime_files(tmp_path)
    executable.write_bytes(b"different executable")
    model = _model_file(tmp_path)
    out = tmp_path / "failure.json"
    clients = _install_main_client(monkeypatch)
    assert live_benchmark.main(_main_args(tmp_path, manifest, executable, model, out)) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "error"
    assert report["runtime_capabilities"] == []
    assert clients.instances == []


def test_paced_lag_is_peak_queue_delay_instead_of_sum(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    _install_pcm(monkeypatch, {"me": 4})
    result = run_sample(
        _FakeClient(clock, service_seconds=0.4),
        _make_sample(tmp_path, "me"), realtime=True,
    )
    assert result["paced_lag_seconds"] == pytest.approx(0.32)
    assert result["paced_queue_delay_final_seconds"] == pytest.approx(0.32)
    assert result["paced_queue_delay_p95_seconds"] <= result["paced_lag_seconds"]


def test_pacing_last_partial_batch_uses_actual_audio_duration(monkeypatch, tmp_path):
    clock = _FakeClock()
    _install_clock(monkeypatch, clock)
    monkeypatch.setattr(
        live_benchmark, "load_sample_pcm", lambda _: np.zeros(100, dtype=np.int16),
    )
    result = run_sample(
        _FakeClient(clock), _make_sample(tmp_path, "me"), realtime=True,
    )
    assert result["processing_seconds"] == pytest.approx(100 / 16_000)


def test_empty_audio_cannot_report_zero_rtf_success(monkeypatch, tmp_path):
    monkeypatch.setattr(
        live_benchmark, "load_sample_pcm", lambda _: np.zeros(0, dtype=np.int16),
    )
    client = _FakeClient(_FakeClock())
    with pytest.raises(ValueError, match="must contain samples"):
        run_sample(client, _make_sample(tmp_path, "me"), realtime=False)
    assert client.calls == []


def test_device_diagnostics_exclude_protocol_payloads():
    import logging
    handler = live_benchmark._DeviceLog()
    for message in (
        'invalid stdout: {"committed":"private transcript"}',
        "ggml_vulkan: 0 = Intel Iris Xe",
    ):
        handler.emit(logging.LogRecord("live_runtime_client", logging.WARNING,
                                       "", 0, message, (), None))
    assert handler.messages == ["ggml_vulkan: 0 = Intel Iris Xe"]
