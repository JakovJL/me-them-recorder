"""Run an isolated experimental CPU-versus-GPU comparison on public audio.

This developer experiment does not alter the recorder's backend or settings.
Run it only while the recorder and other inference jobs are idle.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from tools import live_benchmark
from tools.live_backend_compare import compare_reports
from live_runtime_client import DEFAULT_CPU_POLICY


def run_comparison(
    *, manifest: Path, model: Path, runtime: Path,
    vulkan_device: int | None = None, baseline_policy: str = DEFAULT_CPU_POLICY,
    cpu_policy: str = DEFAULT_CPU_POLICY, repeat: int = 3,
) -> dict:
    """Compare both candidates in forward and reverse order in isolated sidecars."""
    if repeat < 3:
        raise ValueError("at least three paired runs are required")
    if vulkan_device is not None and vulkan_device < 0:
        raise ValueError("Vulkan device index must be non-negative")
    with tempfile.TemporaryDirectory(prefix="me-them-live-compare-") as temp:
        reports = []
        baseline_backend = "auto" if vulkan_device is None else "vulkan"
        for label, backend, policy in (
            ("baseline-first", baseline_backend, baseline_policy),
            ("cpu-first", "cpu", cpu_policy),
            ("cpu-second", "cpu", cpu_policy),
            ("baseline-second", baseline_backend, baseline_policy),
        ):
            target = Path(temp) / f"{label}.json"
            args = [
                "--manifest", str(manifest), "--model", str(model),
                "--runtime", str(runtime), "--backend", backend,
                "--cpu-policy", policy, "--paired", "--repeat", str(repeat),
                "--context-right", "13", "--no-realtime", "--out", str(target),
            ]
            if label.startswith("baseline-") and vulkan_device is not None:
                args.extend(["--vulkan-device", str(vulkan_device)])
            code = live_benchmark.main(args)
            if code != 0 or not target.is_file():
                raise RuntimeError(f"{label} benchmark failed (exit {code})")
            reports.append(json.loads(target.read_text(encoding="utf-8")))
        for report in (reports[0], reports[3]):
            if not str(report.get("backend_resolved", "")).lower().startswith("vulkan"):
                raise ValueError("baseline did not resolve to a Vulkan device")
        for report in (reports[1], reports[2]):
            if str(report.get("backend_resolved", "")).lower() != "cpu":
                raise ValueError("candidate did not resolve to CPU")
        for first, second in ((reports[0], reports[3]), (reports[1], reports[2])):
            if (first.get("backend_resolved") != second.get("backend_resolved")
                    or first.get("cpu_affinity_actual") != second.get("cpu_affinity_actual")):
                raise ValueError("candidate backend or affinity changed between test orders")
        result = compare_reports(reports[0], reports[1])
        reverse = compare_reports(reports[3], reports[2])
        first_decision = result["decision"]
        result["reverse_comparison"] = reverse
        if first_decision == "inconclusive" or reverse["decision"] == "inconclusive":
            result["decision"] = "inconclusive"
            result["reason"] = "at least one comparison found both candidates slower than real time"
        elif first_decision != "candidate" or reverse["decision"] != "candidate":
            result["decision"] = "baseline"
            result["reason"] = "candidate did not win in both test orders"
        else:
            result["reason"] = "candidate showed a preliminary advantage in both test orders"
        result["baseline_cpu_affinity"] = reports[0]["cpu_affinity_actual"]
        result["candidate_cpu_affinity"] = reports[1]["cpu_affinity_actual"]
        result["baseline_vulkan_device_requested"] = vulkan_device
        result["applied_to_recorder"] = False
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--vulkan-device", type=int)
    parser.add_argument("--baseline-policy", choices=live_benchmark.CPU_POLICIES, default=DEFAULT_CPU_POLICY)
    parser.add_argument("--cpu-policy", choices=live_benchmark.CPU_POLICIES, default=DEFAULT_CPU_POLICY)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    try:
        result = run_comparison(
            manifest=args.manifest, model=args.model, runtime=args.runtime,
            vulkan_device=args.vulkan_device, baseline_policy=args.baseline_policy,
            cpu_policy=args.cpu_policy, repeat=args.repeat,
        )
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
