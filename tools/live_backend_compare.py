"""Compare two paired benchmark reports without changing recorder settings.

Reports must come from consecutive runs on the same machine under comparable
load. This experimental tool does not select a backend for the application.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path


def _samples(report: dict) -> list[tuple]:
    pairs = report.get("pairs")
    if not isinstance(pairs, list) or len(pairs) < 3:
        raise ValueError("at least three paired runs are required")
    samples = []
    for pair in pairs:
        if not isinstance(pair, dict) or pair.get("status") != "ok":
            raise ValueError("every paired run must succeed")
        rtf = pair.get("rtf")
        if isinstance(rtf, bool) or not isinstance(rtf, (int, float)) or not math.isfinite(rtf) or rtf <= 0:
            raise ValueError("paired RTF must be finite and positive")
        streams = pair.get("streams")
        if not isinstance(streams, list) or len(streams) != 2:
            raise ValueError("each run must have two channels")
        identities = []
        for stream in streams:
            if not isinstance(stream, dict) or stream.get("status") != "ok":
                raise ValueError("each channel must succeed")
            wer = stream.get("wer")
            if isinstance(wer, bool) or not isinstance(wer, (int, float)) or not math.isfinite(wer) or wer > 0.05 or wer < 0:
                raise ValueError("channel recognition quality is insufficient")
            identity = tuple(stream.get(key) for key in ("channel", "audio_sha256", "reference_sha256", "language"))
            if any(not isinstance(value, str) or not value for value in identity):
                raise ValueError("channel identity is incomplete")
            identities.append(identity)
        if {item[0] for item in identities} != {"me", "them"}:
            raise ValueError("paired runs require me and them channels")
        samples.append((float(rtf), tuple(sorted(identities))))
    if len({identity for _, identity in samples}) != 1:
        raise ValueError("runs use different audio or references")
    return samples


def compare_reports(baseline: dict, candidate: dict) -> dict:
    """Return a conservative comparison, ignoring the first cold run.

    A candidate must improve the warm median by at least 15% and both warm
    samples must beat the baseline warm median by at least 5%. The caller is
    responsible for confirming same hardware and a representative workload.
    """
    for report in (baseline, candidate):
        if not isinstance(report, dict) or report.get("status") != "ok" or report.get("paired") is not True:
            raise ValueError("successful paired benchmark reports are required")
        if report.get("realtime") is not False:
            raise ValueError("throughput comparison requires unpaced reports")
        if not report.get("backend_resolved"):
            raise ValueError("resolved backend is required")
        if not isinstance(report.get("cpu_affinity_actual"), int) or report["cpu_affinity_actual"] <= 0:
            raise ValueError("actual CPU affinity is required")
    for key in ("model_sha256", "runtime_sha256", "context_right_requested"):
        if baseline.get(key) is None or baseline.get(key) != candidate.get(key):
            raise ValueError(f"mismatched {key}")
    for key in ("model_sha256", "runtime_sha256"):
        if not isinstance(baseline[key], str) or not baseline[key]:
            raise ValueError(f"missing {key}")
    base, choice = _samples(baseline), _samples(candidate)
    if base[0][1] != choice[0][1]:
        raise ValueError("reports use different audio or references")
    for channel in ("me", "them"):
        baseline_wer = max(stream["wer"] for pair in baseline["pairs"] for stream in pair["streams"] if stream["channel"] == channel)
        candidate_wer = max(stream["wer"] for pair in candidate["pairs"] for stream in pair["streams"] if stream["channel"] == channel)
        if candidate_wer > baseline_wer + 0.01:
            raise ValueError(f"candidate recognition quality is worse for {channel}")
    base_warm = [item[0] for item in base[1:]]
    choice_warm = [item[0] for item in choice[1:]]
    base_median = statistics.median(base_warm)
    candidate_median = statistics.median(choice_warm)
    improved = candidate_median <= base_median * 0.85 and max(choice_warm) <= base_median * 0.95
    decision = "candidate" if improved else "baseline"
    if base_median >= 1.0 and candidate_median >= 1.0:
        decision = "inconclusive"
    return {
        "decision": decision,
        "baseline_backend": baseline["backend_resolved"],
        "candidate_backend": candidate["backend_resolved"],
        "baseline_warm_median_rtf": base_median,
        "candidate_warm_median_rtf": candidate_median,
        "improvement_fraction": 1.0 - candidate_median / base_median,
        "reason": "both measured medians are slower than real time" if decision == "inconclusive" else ("candidate has a preliminary throughput advantage" if improved else "candidate advantage is insufficient or unstable"),
        "limitations": "Same-machine provenance must be verified externally; sequential tests can be affected by load and heating. This measures native throughput, not live UI latency or meeting quality.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    try:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
        result = compare_reports(baseline, candidate)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
