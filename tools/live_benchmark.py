"""Benchmark the native streaming runtime without storing transcript text.

The manifest is JSON-lines with one object per sample:
    {"audio": "audio/call.wav", "reference": "...", "language": "en",
     "mode": "call", "channel": "me"}

Audio paths must remain below the manifest directory. Output contains hashes,
metrics, timings, and failures but never raw reference or hypothesis text.

Diagnostic options (2026-10-16): explicit ``--context-right`` (gated on the
runtime manifest's ``offline-context`` capability), ``--paired`` me/them runs
over one client, ``--repeat``, child-only ``--cpu-policy``/``--cpu-mask``
affinity, and a child-only Vulkan device selection. Service time (native
protocol calls), paced waiting, and wall time are reported separately. A pair's
RTF divides by the pair's wall audio duration (the longer track when the two
overlap), never by the sum of both track durations. Failed setup or samples
save a JSON failure report and exit nonzero.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from live_runtime_client import LiveRuntimeClient
from transcribe.runtime_cpu import (
    CpuTopologyError,
    current_affinity,
    cpu_sets,
    read_process_affinity,
    select_affinity,
)
from transcribe.streaming import BATCH_SAMPLES, LANGUAGE_LOCALES, StreamingCoordinator

SAMPLE_RATE = 16_000
RUNTIME_MANIFEST = "runtime-manifest.json"
CPU_POLICIES = ("default", "physical", "performance", "performance-ht")
CONTEXT_RIGHT_CHOICES = (0, 3, 6, 13)
# transcribe.cpp default_n_threads(int cap = 8) over the child's allowed CPU
# count; source-derived only, never a measured thread count.
N_THREADS_CAP = 8


@dataclass(frozen=True)
class BenchmarkSample:
    audio: Path
    reference: str
    language: str
    mode: str
    channel: str


def _monotonic() -> float:
    # perf_counter is monotonic and retains sub-millisecond resolution on
    # Python 3.12/Windows, unlike that version's GetTickCount-based clock.
    return time.perf_counter()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def load_manifest(path: Path) -> list[BenchmarkSample]:
    root = path.resolve().parent
    samples: list[BenchmarkSample] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"manifest line {number}: invalid JSON") from exc
        if not isinstance(item, dict):
            raise ValueError(f"manifest line {number}: object required")
        candidate = (root / str(item.get("audio") or "")).resolve()
        if not _inside(candidate, root):
            raise ValueError(f"manifest line {number}: audio path escapes manifest directory")
        if not candidate.is_file():
            raise ValueError(f"manifest line {number}: audio file is missing")
        reference = item.get("reference")
        language = str(item.get("language") or "")
        mode = str(item.get("mode") or "")
        channel = str(item.get("channel") or "")
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError(f"manifest line {number}: reference is required")
        if language not in LANGUAGE_LOCALES:
            raise ValueError(f"manifest line {number}: unsupported language")
        if mode not in {"call", "online"} or channel not in {"me", "them"}:
            raise ValueError(f"manifest line {number}: invalid mode/channel")
        samples.append(BenchmarkSample(candidate, reference, language, mode, channel))
    if not samples:
        raise ValueError("manifest contains no samples")
    return samples


def runtime_capabilities(
    executable: Path, *, executable_sha256: str | None = None,
) -> frozenset[str]:
    """Trust optional protocol fields only for the manifest's exact artifact."""
    try:
        manifest = json.loads(
            (executable.parent / RUNTIME_MANIFEST).read_text(encoding="utf-8")
        )
    except (OSError, ValueError, TypeError):
        return frozenset()
    if not isinstance(manifest, dict) or manifest.get("executable") != executable.name:
        return frozenset()
    files = manifest.get("files")
    if not isinstance(files, list):
        return frozenset()
    digest = executable_sha256 or sha256_file(executable)
    if not any(
        isinstance(item, dict)
        and item.get("path") == executable.name
        and item.get("size") == executable.stat().st_size
        and str(item.get("sha256") or "").lower() == digest
        for item in files
    ):
        return frozenset()
    capabilities = manifest.get("capabilities")
    if not isinstance(capabilities, list):
        return frozenset()
    return frozenset(str(value) for value in capabilities if isinstance(value, str) and value)


def normalized_words(text: str, language: str | None = None) -> list[str]:
    cleaned = "".join(
        char.casefold() if char.isalnum() else " " for char in str(text or "")
    )
    if language in {"ja", "zh"}:
        # Word boundaries are not written consistently in Japanese or Chinese.
        # Character tokens provide a stable CER-style quality signal instead of
        # treating an entire sentence as one word.
        return [char for char in cleaned if not char.isspace()]
    return cleaned.split()


def word_error_rate(
    reference: str, hypothesis: str, language: str | None = None
) -> float:
    expected = normalized_words(reference, language)
    actual = normalized_words(hypothesis, language)
    if not expected:
        return 0.0 if not actual else 1.0
    previous = list(range(len(actual) + 1))
    for row, word in enumerate(expected, 1):
        current = [row]
        for column, candidate in enumerate(actual, 1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + (word != candidate),
            ))
        previous = current
    return previous[-1] / len(expected)


def percentile(values: Iterable[float], percent: float) -> float | None:
    ordered = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not ordered:
        return None
    position = (len(ordered) - 1) * percent / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def aggregate_results(samples: list[dict]) -> dict:
    successful = [item for item in samples if item.get("status") == "ok"]
    latencies = [item["first_visible_seconds"] for item in successful
                 if item.get("first_visible_seconds") is not None]
    rtfs = [item["rtf"] for item in successful]
    wers = [item["wer"] for item in successful]
    return {
        "samples": len(samples),
        "successful": len(successful),
        "crashes": sum(item.get("status") == "runtime_exit" for item in samples),
        "failures": len(samples) - len(successful),
        "display_latency_p50_seconds": percentile(latencies, 50),
        "display_latency_p95_seconds": percentile(latencies, 95),
        "rtf_mean": statistics.fmean(rtfs) if rtfs else None,
        "wer_mean": statistics.fmean(wers) if wers else None,
        "peak_rss_bytes": max(
            (int(item.get("peak_rss_bytes") or 0) for item in samples),
            default=0,
        ) or None,
        "peak_vram_bytes": max(
            (int(item.get("peak_vram_bytes") or 0) for item in samples),
            default=0,
        ) or None,
    }


def _rss(client: LiveRuntimeClient) -> int | None:
    process = getattr(client, "_process", None)
    if process is None:
        return None
    try:
        import psutil  # type: ignore

        return int(psutil.Process(process.pid).memory_info().rss)
    except Exception:
        return None


def load_sample_pcm(sample: BenchmarkSample) -> np.ndarray:
    import soundfile as sf  # type: ignore

    raw, source_rate = sf.read(str(sample.audio), dtype="float32", always_2d=False)
    return StreamingCoordinator._mono_int16(np.asarray(raw), int(source_rate))


def _failure_status(client: LiveRuntimeClient) -> tuple[str, int | None]:
    process = getattr(client, "_process", None)
    if process is not None and process.poll() is not None:
        return "runtime_exit", process.returncode
    return "error", None


def _feed_streams(
    client: LiveRuntimeClient,
    samples: Sequence[BenchmarkSample],
    *,
    realtime: bool,
    context_right: int,
) -> tuple[list[dict], dict]:
    """Feed one or two streams through the same client and time the calls.

    Service time counts only native protocol requests; paced sleeps and the
    lateness they fail to hide are tracked separately.
    """
    pcm_list = [load_sample_pcm(sample) for sample in samples]
    if any(len(pcm) == 0 for pcm in pcm_list):
        raise ValueError("benchmark audio must contain samples")
    durations = [len(pcm) / float(SAMPLE_RATE) for pcm in pcm_list]
    wall_duration = max(durations) if durations else 0.0
    results: list[dict] = []
    for sample, duration in zip(samples, durations):
        results.append({
            "audio": sample.audio.name,
            "audio_sha256": sha256_file(sample.audio),
            "language": sample.language,
            "mode": sample.mode,
            "channel": sample.channel,
            "duration_seconds": duration,
            "context_right": int(context_right),
            "peak_rss_bytes": None,
            "peak_vram_bytes": None,
        })
    service_seconds = [0.0] * len(samples)
    first_visible: list[float | None] = [None] * len(samples)
    hypothesis = [""] * len(samples)
    peak_rss = 0
    paced_wait_seconds = 0.0
    paced_lag_seconds = 0.0
    paced_queue_delays: list[float] = []
    status = "ok"
    error: str | None = None
    exit_status: int | None = None
    started = _monotonic()
    try:
        for index, sample in enumerate(samples):
            call_started = _monotonic()
            client.begin(
                sample.channel,
                LANGUAGE_LOCALES[sample.language],
                context_right=context_right or None,
            )
            service_seconds[index] += _monotonic() - call_started
        batch_total = max(
            (len(pcm) + BATCH_SAMPLES - 1) // BATCH_SAMPLES for pcm in pcm_list
        )
        for batch_index in range(batch_total):
            offset = batch_index * BATCH_SAMPLES
            if realtime:
                target = started + min(
                    (offset + BATCH_SAMPLES) / float(SAMPLE_RATE), wall_duration,
                )
                delay = target - _monotonic()
                if delay > 0:
                    paced_wait_seconds += delay
                    _sleep(delay)
                lateness = max(0.0, _monotonic() - target)
                paced_queue_delays.append(lateness)
                paced_lag_seconds = max(paced_lag_seconds, lateness)
            for index, pcm in enumerate(pcm_list):
                batch = pcm[offset:offset + BATCH_SAMPLES]
                if batch.size == 0:
                    continue
                call_started = _monotonic()
                result = client.feed(samples[index].channel, batch)
                service_seconds[index] += _monotonic() - call_started
                visible = str(result.get("committed") or "") + str(result.get("unstable") or "")
                if visible.strip() and first_visible[index] is None:
                    first_visible[index] = _monotonic() - started
                hypothesis[index] = str(result.get("committed") or visible)
                peak_rss = max(peak_rss, _rss(client) or 0)
        for index, sample in enumerate(samples):
            call_started = _monotonic()
            result = client.finalize(sample.channel)
            service_seconds[index] += _monotonic() - call_started
            hypothesis[index] = str(result.get("committed") or hypothesis[index])
    except Exception as exc:  # noqa: BLE001
        status, exit_status = _failure_status(client)
        error = f"{type(exc).__name__}: {exc}"
    wall_seconds = _monotonic() - started
    for index, sample in enumerate(samples):
        item = results[index]
        item["service_seconds"] = service_seconds[index]
        item["first_visible_seconds"] = first_visible[index]
        item["peak_rss_bytes"] = peak_rss or None
        if status == "ok":
            item["reference_sha256"] = hashlib.sha256(
                sample.reference.encode("utf-8")
            ).hexdigest()
            item["hypothesis_sha256"] = hashlib.sha256(
                hypothesis[index].encode("utf-8")
            ).hexdigest()
            item["wer"] = word_error_rate(sample.reference, hypothesis[index], sample.language)
            item["rtf"] = (
                service_seconds[index] / durations[index] if durations[index] > 0 else 0.0
            )
            item["status"] = "ok"
            item["runtime_exit_status"] = None
        else:
            item["status"] = status
            item["error"] = error
            item["runtime_exit_status"] = exit_status
    metrics = {
        "duration_seconds": wall_duration,
        "service_seconds": sum(service_seconds),
        "wall_seconds": wall_seconds,
        "paced_wait_seconds": paced_wait_seconds,
        "paced_lag_seconds": paced_lag_seconds,
        "paced_queue_delay_p95_seconds": percentile(paced_queue_delays, 95),
        "paced_queue_delay_final_seconds": (
            paced_queue_delays[-1] if paced_queue_delays else 0.0
        ),
    }
    return results, metrics


def run_sample(
    client: LiveRuntimeClient,
    sample: BenchmarkSample,
    *,
    realtime: bool,
    context_right: int = 0,
) -> dict:
    results, metrics = _feed_streams(
        client, [sample], realtime=realtime, context_right=context_right
    )
    result = results[0]
    result["processing_seconds"] = metrics["wall_seconds"]
    result["paced_wait_seconds"] = metrics["paced_wait_seconds"]
    result["paced_lag_seconds"] = metrics["paced_lag_seconds"]
    result["paced_queue_delay_p95_seconds"] = metrics["paced_queue_delay_p95_seconds"]
    result["paced_queue_delay_final_seconds"] = metrics["paced_queue_delay_final_seconds"]
    duration = result["duration_seconds"]
    result["wall_rtf"] = (
        metrics["wall_seconds"] / duration if duration > 0 else 0.0
    )
    return result


def run_pair(
    client: LiveRuntimeClient,
    first: BenchmarkSample,
    second: BenchmarkSample,
    *,
    realtime: bool,
    context_right: int = 0,
) -> dict:
    """Run two overlapping channels over one client.

    The pair RTF denominator is the pair's wall audio duration (the longer
    track), not the sum of both track durations.
    """
    streams, metrics = _feed_streams(
        client, [first, second], realtime=realtime, context_right=context_right
    )
    duration = metrics["duration_seconds"]
    service = metrics["service_seconds"]
    return {
        "duration_seconds": duration,
        "service_seconds": service,
        "wall_seconds": metrics["wall_seconds"],
        "paced_wait_seconds": metrics["paced_wait_seconds"],
        "paced_lag_seconds": metrics["paced_lag_seconds"],
        "paced_queue_delay_p95_seconds": metrics["paced_queue_delay_p95_seconds"],
        "paced_queue_delay_final_seconds": metrics["paced_queue_delay_final_seconds"],
        "rtf": service / duration if duration > 0 else 0.0,
        "wall_rtf": metrics["wall_seconds"] / duration if duration > 0 else 0.0,
        "status": "ok" if all(item["status"] == "ok" for item in streams) else "failed",
        "streams": streams,
    }


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return number


def _mask_value(value: str) -> int:
    try:
        mask = int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "expected an integer mask (decimal or 0x hex)"
        ) from exc
    if mask <= 0:
        raise argparse.ArgumentTypeError("mask must be positive")
    return mask


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--backend", choices=("auto", "cpu", "vulkan"), required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--no-realtime", action="store_true")
    parser.add_argument(
        "--context-right", type=int, choices=CONTEXT_RIGHT_CHOICES, default=13,
        help="trained right-context frames sent per stream (default 13)",
    )
    parser.add_argument(
        "--paired", action="store_true",
        help="run the manifest's one me and one them sample together per repeat",
    )
    parser.add_argument("--repeat", type=_positive_int, default=1)
    parser.add_argument(
        "--cpu-policy", choices=CPU_POLICIES, default="default",
        help="child-only CPU selection over the currently allowed CPUs",
    )
    parser.add_argument(
        "--cpu-mask", type=_mask_value, default=None,
        help="explicit positive child affinity mask (decimal or 0x hex)",
    )
    parser.add_argument(
        "--vulkan-device", type=_non_negative_int, default=None,
        help="one enumerated Vulkan index exposed to the child; the resolved "
             "device must be confirmed from child logs",
    )
    return parser


def _validate_pair(samples: Sequence[BenchmarkSample]) -> None:
    if len(samples) != 2:
        raise ValueError("--paired requires exactly two manifest samples")
    if {sample.channel for sample in samples} != {"me", "them"}:
        raise ValueError("--paired requires one me and one them sample")


def resolve_cpu_affinity(policy: str, mask: int | None) -> int | None:
    if mask is not None:
        return mask
    if policy == "default":
        return None
    return select_affinity(cpu_sets(), current_affinity(), policy)


def _inferred_threads(allowed_mask: int) -> dict:
    return {
        "value": min(N_THREADS_CAP, bin(allowed_mask).count("1")),
        "cap": N_THREADS_CAP,
        "basis": (
            "transcribe.cpp default_n_threads(cap=8) over the child's allowed "
            "CPU count; inferred from source, not measured"
        ),
    }


def _base_output(args: argparse.Namespace) -> dict:
    return {
        "schema": 2,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "error",
        "backend_requested": args.backend,
        "backend_resolved": None,
        "paired": bool(args.paired),
        "repeat": int(args.repeat),
        "realtime": not args.no_realtime,
        "context_right_requested": int(args.context_right),
        "cpu_policy": args.cpu_policy,
        "cpu_mask_requested": args.cpu_mask,
        "cpu_affinity_requested": None,
        "cpu_affinity_actual": None,
        "vulkan_devices_requested": (
            [args.vulkan_device] if args.vulkan_device is not None else None
        ),
        "samples": [],
        "pairs": [],
    }


def _write_report(path: Path, output: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class _DeviceLog(logging.Handler):
    """Capture device identification only, never transcript/protocol payloads."""
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "ggml_vulkan:" in message or "parakeet: using " in message:
            self.messages.append(message[:8192])
            del self.messages[:-20]


def _protect_inputs(parser, args, samples: Sequence[BenchmarkSample] = ()) -> None:
    protected = {
        args.manifest.resolve(), args.model.resolve(), args.runtime.resolve(),
        (args.runtime.parent / RUNTIME_MANIFEST).resolve(),
        *(sample.audio.resolve() for sample in samples),
    }
    if args.out.resolve() in protected:
        parser.error("--out must not overwrite an input audio/model/runtime/manifest")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cpu_mask is not None and args.cpu_policy != "default":
        parser.error("--cpu-mask and --cpu-policy are mutually exclusive")
    _protect_inputs(parser, args)
    output = _base_output(args)
    return_code = 1
    client: LiveRuntimeClient | None = None
    device_log = _DeviceLog()
    runtime_logger = logging.getLogger("live_runtime_client")
    runtime_logger.addHandler(device_log)
    try:
        samples = load_manifest(args.manifest)
        _protect_inputs(parser, args, samples)
        if args.paired:
            _validate_pair(samples)
        model = args.model.resolve()
        runtime = args.runtime.resolve()
        if not model.is_file() or not runtime.is_file():
            raise ValueError("--model and --runtime must be files")
        output["model"] = model.name
        output["model_sha256"] = sha256_file(model)
        output["runtime"] = runtime.name
        output["runtime_sha256"] = sha256_file(runtime)
        capabilities = runtime_capabilities(
            runtime, executable_sha256=output["runtime_sha256"],
        )
        output["runtime_capabilities"] = sorted(capabilities)
        if args.context_right and "offline-context" not in capabilities:
            raise ValueError(
                "runtime manifest does not advertise offline-context; "
                f"refusing context_right={args.context_right}"
            )
        affinity = resolve_cpu_affinity(args.cpu_policy, args.cpu_mask)
        output["cpu_affinity_requested"] = affinity
        client = LiveRuntimeClient(
            executable=runtime,
            model_root=model.parent,
            cpu_affinity=affinity,
            vulkan_devices=(
                (args.vulkan_device,) if args.vulkan_device is not None else None
            ),
        )
        hello_started = _monotonic()
        output["runtime_info"] = client.hello()
        output["start_seconds"] = _monotonic() - hello_started
        process = getattr(client, "_process", None)
        if process is not None:
            try:
                actual_mask = read_process_affinity(process)
            except CpuTopologyError as exc:
                output["cpu_affinity_actual_error"] = str(exc)
            else:
                output["cpu_affinity_actual"] = actual_mask
                commit = str(output["runtime_info"].get("transcribe_commit") or "")
                if commit.startswith("63a44d9"):
                    output["n_threads_inferred"] = _inferred_threads(actual_mask)
                else:
                    output["n_threads_inferred"] = {
                        "value": None,
                        "basis": "unknown source default for this runtime commit",
                    }
        load_started = _monotonic()
        load_result = client.load_model(model, args.backend)
        output["load_seconds"] = _monotonic() - load_started
        output["backend_resolved"] = str(load_result.get("backend") or "")
        realtime = not args.no_realtime
        for iteration in range(1, args.repeat + 1):
            if args.paired:
                me = next(sample for sample in samples if sample.channel == "me")
                them = next(sample for sample in samples if sample.channel == "them")
                pair = run_pair(
                    client, me, them, realtime=realtime,
                    context_right=args.context_right,
                )
                pair["iteration"] = iteration
                for stream in pair["streams"]:
                    stream["iteration"] = iteration
                output["pairs"].append(pair)
                output["samples"].extend(pair["streams"])
                if pair["status"] != "ok":
                    break
            else:
                for sample in samples:
                    result = run_sample(
                        client, sample, realtime=realtime,
                        context_right=args.context_right,
                    )
                    result["iteration"] = iteration
                    output["samples"].append(result)
                    if result["status"] != "ok":
                        break
                if output["samples"][-1]["status"] != "ok":
                    break
        try:
            client.unload_model()
        except Exception as exc:  # noqa: BLE001
            # Sample statuses already carry the real failure; unload is cleanup.
            output["unload_error"] = f"{type(exc).__name__}: {exc}"
        output["aggregate"] = aggregate_results(output["samples"])
        failed = any(item.get("status") != "ok" for item in output["samples"])
        output["status"] = "failed" if failed else "ok"
        return_code = 1 if failed else 0
    except Exception as exc:  # noqa: BLE001
        output["status"] = "error"
        output["error"] = f"{type(exc).__name__}: {exc}"
        return_code = 1
    finally:
        if client is not None:
            try:
                client.shutdown()
            except Exception:  # noqa: BLE001
                pass
        runtime_logger.removeHandler(device_log)
        output["device_diagnostics"] = device_log.messages
    _write_report(args.out, output)
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
