"""Benchmark the native streaming runtime without storing transcript text.

The manifest is JSON-lines with one object per sample:
    {"audio": "audio/call.wav", "reference": "...", "language": "en",
     "mode": "call", "channel": "me"}

Audio paths must remain below the manifest directory. Output contains hashes,
metrics, timings, and failures but never raw reference or hypothesis text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

from live_runtime_client import LiveRuntimeClient
from transcribe.streaming import BATCH_SAMPLES, LANGUAGE_LOCALES, StreamingCoordinator


@dataclass(frozen=True)
class BenchmarkSample:
    audio: Path
    reference: str
    language: str
    mode: str
    channel: str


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


def run_sample(
    client: LiveRuntimeClient,
    sample: BenchmarkSample,
    *,
    realtime: bool,
) -> dict:
    import soundfile as sf  # type: ignore

    raw, source_rate = sf.read(str(sample.audio), dtype="float32", always_2d=False)
    pcm = StreamingCoordinator._mono_int16(np.asarray(raw), int(source_rate))
    duration = len(pcm) / 16_000.0
    stream = sample.channel
    client.begin(stream, LANGUAGE_LOCALES[sample.language])
    started = time.monotonic()
    first_visible = None
    peak_rss = 0
    final_text = ""
    inference_seconds = 0.0
    try:
        for offset in range(0, len(pcm), BATCH_SAMPLES):
            batch = pcm[offset:offset + BATCH_SAMPLES]
            if realtime:
                target = started + (offset + len(batch)) / 16_000.0
                delay = target - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            inference_started = time.monotonic()
            result = client.feed(stream, batch)
            inference_seconds += time.monotonic() - inference_started
            visible = str(result.get("committed") or "") + str(result.get("unstable") or "")
            if visible.strip() and first_visible is None:
                first_visible = time.monotonic() - started
            final_text = str(result.get("committed") or visible)
            peak_rss = max(peak_rss, _rss(client) or 0)
        inference_started = time.monotonic()
        result = client.finalize(stream)
        inference_seconds += time.monotonic() - inference_started
        final_text = str(result.get("committed") or final_text)
    except Exception as exc:
        process = getattr(client, "_process", None)
        exited = process is not None and process.poll() is not None
        return {
            "audio": sample.audio.name,
            "audio_sha256": sha256_file(sample.audio),
            "language": sample.language,
            "mode": sample.mode,
            "channel": sample.channel,
            "duration_seconds": duration,
            "status": "runtime_exit" if exited else "error",
            "error": f"{type(exc).__name__}: {exc}",
            "runtime_exit_status": process.returncode if exited else None,
            "peak_rss_bytes": peak_rss or None,
            "peak_vram_bytes": None,
        }
    elapsed = time.monotonic() - started
    return {
        "audio": sample.audio.name,
        "audio_sha256": sha256_file(sample.audio),
        "reference_sha256": hashlib.sha256(sample.reference.encode("utf-8")).hexdigest(),
        "hypothesis_sha256": hashlib.sha256(final_text.encode("utf-8")).hexdigest(),
        "language": sample.language,
        "mode": sample.mode,
        "channel": sample.channel,
        "duration_seconds": duration,
        "processing_seconds": elapsed,
        "first_visible_seconds": first_visible,
        "rtf": inference_seconds / duration if duration > 0 else 0.0,
        "wer": word_error_rate(sample.reference, final_text, sample.language),
        "status": "ok",
        "runtime_exit_status": None,
        "peak_rss_bytes": peak_rss or None,
        "peak_vram_bytes": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--backend", choices=("cpu", "vulkan"), required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--no-realtime", action="store_true")
    args = parser.parse_args()

    samples = load_manifest(args.manifest)
    model = args.model.resolve()
    runtime = args.runtime.resolve()
    if not model.is_file() or not runtime.is_file():
        parser.error("--model and --runtime must be files")
    client = LiveRuntimeClient(
        executable=runtime,
        model_root=model.parent,
    )
    output: dict = {
        "schema": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": model.name,
        "model_sha256": sha256_file(model),
        "runtime": runtime.name,
        "runtime_sha256": sha256_file(runtime),
        "backend": args.backend,
        "realtime": not args.no_realtime,
        "samples": [],
    }
    try:
        output["runtime_info"] = client.hello()
        client.load_model(model, args.backend)
        for sample in samples:
            output["samples"].append(
                run_sample(client, sample, realtime=not args.no_realtime)
            )
        client.unload_model()
    finally:
        client.shutdown()
    output["aggregate"] = aggregate_results(output["samples"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
