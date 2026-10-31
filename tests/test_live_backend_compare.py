from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.live_backend_compare import compare_reports
from tools.live_auto_compare import run_comparison


def test_experiment_module_starts_without_pythonpath():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-m", "tools.live_auto_compare", "--help"],
        cwd=Path(__file__).resolve().parents[1], env=env,
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "--manifest" in result.stdout


def _report(backend, rtfs, *, wer=0.0):
    def channel(name):
        return {
            "status": "ok", "channel": name, "audio_sha256": "audio",
            "reference_sha256": "reference", "language": "en", "wer": wer,
        }

    return {
        "status": "ok", "paired": True, "realtime": False,
        "backend_resolved": backend, "cpu_affinity_actual": 85,
        "model_sha256": "model", "runtime_sha256": "runtime",
        "context_right_requested": 13,
        "pairs": [
            {"status": "ok", "rtf": rtf, "streams": [channel("me"), channel("them")]}
            for rtf in rtfs
        ],
    }


def test_warm_two_channel_cpu_result_must_improve_repeatedly():
    gpu = _report("Vulkan0", [0.9, 0.35, 0.40])
    cpu = _report("CPU", [1.0, 0.27, 0.29])
    result = compare_reports(gpu, cpu)
    assert result["decision"] == "candidate"
    assert result["baseline_warm_median_rtf"] == pytest.approx(0.375)
    assert result["candidate_warm_median_rtf"] == pytest.approx(0.28)
    assert "not live UI latency" in result["limitations"]


def test_no_switch_for_small_or_unstable_gain():
    gpu = _report("Vulkan0", [0.9, 0.35, 0.40])
    assert compare_reports(gpu, _report("CPU", [0.3, 0.32, 0.33]))["decision"] == "baseline"
    assert compare_reports(gpu, _report("CPU", [0.3, 0.20, 0.37]))["decision"] == "baseline"


def test_cannot_recommend_live_when_both_candidates_lag_realtime():
    assert compare_reports(_report("Vulkan0", [3, 3, 3]), _report("CPU", [2, 2, 2]))["decision"] == "inconclusive"


def test_worse_quality_on_one_channel_cannot_be_hidden_by_the_other():
    baseline = _report("Vulkan0", [0.4, 0.4, 0.4])
    candidate = _report("CPU", [0.2, 0.2, 0.2])
    for pair in baseline["pairs"]:
        pair["streams"][0]["wer"] = 0.05
    for pair in candidate["pairs"]:
        pair["streams"][0]["wer"] = 0.05
        pair["streams"][1]["wer"] = 0.05
    with pytest.raises(ValueError, match="them"):
        compare_reports(baseline, candidate)


@pytest.mark.parametrize("change", [
    "model", "runtime", "audio", "reference", "quality", "missing_pair",
    "failed", "nonfinite", "unknown_affinity", "paced", "missing_backend",
])
def test_incomparable_or_invalid_runs_never_choose_a_backend(change):
    baseline = _report("Vulkan0", [0.4, 0.4, 0.4])
    candidate = copy.deepcopy(_report("CPU", [0.2, 0.2, 0.2]))
    if change == "model":
        candidate["model_sha256"] = "other"
    elif change == "runtime":
        candidate["runtime_sha256"] = "other"
    elif change in {"audio", "reference"}:
        candidate["pairs"][1]["streams"][0][f"{change}_sha256"] = "other"
    elif change == "quality":
        candidate["pairs"][1]["streams"][0]["wer"] = 0.03
    elif change == "missing_pair":
        candidate["pairs"].pop()
    elif change == "failed":
        candidate["pairs"][1]["status"] = "failed"
    elif change == "nonfinite":
        candidate["pairs"][1]["rtf"] = float("nan")
    elif change == "unknown_affinity":
        candidate["cpu_affinity_actual"] = None
    elif change == "paced":
        candidate["realtime"] = True
    elif change == "missing_backend":
        candidate["backend_resolved"] = ""
    with pytest.raises(ValueError):
        compare_reports(baseline, candidate)


def test_experiment_runs_candidates_sequentially_without_applying_result(monkeypatch, tmp_path):
    calls = []

    def fake_benchmark(args):
        calls.append(list(args))
        target = Path(args[args.index("--out") + 1])
        backend = args[args.index("--backend") + 1]
        report = _report("CPU" if backend == "cpu" else "Vulkan0", [0.4, 0.4, 0.4] if backend != "cpu" else [0.2, 0.2, 0.2])
        target.write_text(json.dumps(report), encoding="utf-8")
        return 0

    monkeypatch.setattr("tools.live_auto_compare.live_benchmark.main", fake_benchmark)
    result = run_comparison(
        manifest=tmp_path / "public.jsonl", model=tmp_path / "model.gguf",
        runtime=tmp_path / "runtime.exe", vulkan_device=0,
    )
    assert [call[call.index("--backend") + 1] for call in calls] == ["vulkan", "cpu", "cpu", "vulkan"]
    assert all(call[call.index("--cpu-policy") + 1] == "performance" for call in calls)
    assert "--vulkan-device" in calls[0] and "--vulkan-device" not in calls[1]
    assert "--vulkan-device" not in calls[2] and "--vulkan-device" in calls[3]
    assert result["decision"] == "candidate"
    assert result["applied_to_recorder"] is False
    assert all(not Path(call[call.index("--out") + 1]).exists() for call in calls)


def test_experiment_stops_if_first_candidate_fails(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "tools.live_auto_compare.live_benchmark.main",
        lambda args: calls.append(args) or 1,
    )
    with pytest.raises(RuntimeError, match="baseline-first benchmark failed"):
        run_comparison(manifest=tmp_path / "m", model=tmp_path / "model", runtime=tmp_path / "runtime")
    assert len(calls) == 1


def test_experiment_requires_advantage_in_both_orders(monkeypatch, tmp_path):
    calls = []
    def fake_benchmark(args):
        calls.append(args)
        target = Path(args[args.index("--out") + 1])
        backend = args[args.index("--backend") + 1]
        rtf = 0.2 if backend == "cpu" and len(calls) == 2 else 0.4
        target.write_text(json.dumps(_report("CPU" if backend == "cpu" else "Vulkan0", [rtf] * 3)), encoding="utf-8")
        return 0
    monkeypatch.setattr("tools.live_auto_compare.live_benchmark.main", fake_benchmark)
    result = run_comparison(manifest=tmp_path / "m", model=tmp_path / "model", runtime=tmp_path / "runtime", vulkan_device=0)
    assert result["decision"] == "baseline"
    assert result["reverse_comparison"]["decision"] == "baseline"
