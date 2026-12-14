"""Measure synthetic audio-spool growth and RSS without opening audio devices."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from audio.capture import CapturedStream
from audio.devices import DeviceInfo
from audio.io import collect_chunk_samples
from audio.rust_capture import AudioRuntimeClient, runtime_executable
from audio.spool import SpoolChunks, open_recovery


class _MemoryCounters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
            "PagefileUsage", "PeakPagefileUsage", "PrivateUsage",
        )
    ]


def working_set(handle) -> int:
    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    function = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    function.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MemoryCounters), wintypes.DWORD]
    function.restype = wintypes.BOOL
    if not function(handle, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counters.WorkingSetSize)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--packet-frames", type=int, default=1024)
    parser.add_argument("--devices", action="store_true", help="Enumerate endpoints only; capture remains off.")
    parser.add_argument("--keep-spool", action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt":
        parser.error("this resource probe measures Windows working sets")
    if not 1 <= args.seconds <= 14400:
        parser.error("--seconds must be 1..14400")
    if not 1 <= args.packet_frames <= 48000:
        parser.error("--packet-frames must be 1..48000")
    root = Path(__file__).resolve().parents[1] / "build" / "audio-runtime-probe"
    root.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    run_root = root / run_id
    run_root.mkdir()
    executable = runtime_executable()
    client = AudioRuntimeClient(run_root, executable=executable, synthetic=not args.devices)
    streams = []
    readers = []
    stop_sampling = threading.Event()
    sampler = None
    samples = []
    sampling_errors = []
    started = time.perf_counter()
    try:
        if args.devices:
            print(json.dumps(client.request("devices"), ensure_ascii=True, indent=2))
            return 0
        required = args.seconds * 48000 * 2 * 2 + 64 * 1024 * 1024
        if shutil.disk_usage(root).free < required:
            raise OSError("not enough free disk space for the synthetic spool")
        client.request("start", {"session": "synthetic", "me": "fixture-me", "them": "fixture-them"})
        spool = run_root / "synthetic"
        for label in ("me", "them"):
            chunks = SpoolChunks(spool, label)
            readers.append(chunks)
            streams.append(CapturedStream(label, DeviceInfo(-1, "fixture", "synthetic", 1, 0, 48000.0),
                                          chunks=chunks, sample_rate=48000, channels=1))
        current_process = ctypes.WinDLL("kernel32").GetCurrentProcess
        current_process.restype = wintypes.HANDLE
        parent_handle = current_process()
        positions = [0, 0]
        read_frames = [0, 0]
        baseline_parent = working_set(parent_handle)
        baseline_worker = working_set(int(client.process._handle))

        def sample_and_consume():
            try:
                while not stop_sampling.is_set():
                    samples.append({"wall_seconds": time.perf_counter() - started,
                                    "worker_rss": working_set(int(client.process._handle)),
                                    "python_rss": working_set(parent_handle),
                                    "spool_bytes": sum(path.stat().st_size for path in spool.glob("*.pcm"))})
                    for index, stream in enumerate(streams):
                        for _ in range(32):
                            pcm, next_index = collect_chunk_samples(stream, positions[index], max_duration_s=0.32)
                            if next_index == positions[index]:
                                break
                            if not np.all(pcm == (123 if index == 0 else -456)):
                                raise AssertionError("synthetic live reader changed PCM samples")
                            positions[index] = next_index
                            read_frames[index] += len(pcm)
                    stop_sampling.wait(0.02)
            except Exception as exc:
                sampling_errors.append(str(exc))

        sampler = threading.Thread(target=sample_and_consume, name="audio-resource-probe", daemon=True)
        sampler.start()
        snapshot = client.request("generate", {"seconds": args.seconds, "packet_frames": args.packet_frames}, timeout=600)
        client.request("stop")
        stop_sampling.set()
        sampler.join(5)
        if sampling_errors:
            raise AssertionError(sampling_errors)
        if sampler.is_alive():
            raise AssertionError("resource sampler did not stop")
        for index, stream in enumerate(streams):
            while positions[index] < len(stream.chunks):
                pcm, positions[index] = collect_chunk_samples(stream, positions[index], max_duration_s=0.32)
                assert np.all(pcm == (123 if index == 0 else -456))
                read_frames[index] += len(pcm)
        client.close()
        verified_streams, verified = open_recovery(spool)
        try:
            expected_chunks = (args.seconds * 48000 + args.packet_frames - 1) // args.packet_frames
            assert all(value["verified_chunks"] == expected_chunks and not value["error"]
                       for value in verified["streams"].values())
        finally:
            for stream in verified_streams:
                stream.chunks.close()
        expected_frames = args.seconds * 48000
        assert read_frames == [expected_frames, expected_frames], (
            read_frames, expected_frames, positions, [len(stream.chunks) for stream in streams], expected_chunks)
        assert math.isclose(snapshot["duration"], args.seconds, rel_tol=0.0, abs_tol=1e-6), (snapshot["duration"], args.seconds)
        assert all(stream["pcm_bytes"] == expected_frames * 2 for stream in snapshot["streams"].values())
        if not samples:
            raise AssertionError("no RSS samples were collected")
        peak_worker = max(sample["worker_rss"] for sample in samples)
        peak_python = max(sample["python_rss"] for sample in samples)
        memory_passed = peak_worker - baseline_worker < 64 * 1024**2 and peak_python - baseline_parent < 64 * 1024**2
        report = {
            "version": 1, "synthetic": True, "physical_capture_tested": False,
            "executable": str(executable), "audio_seconds_per_channel": args.seconds,
            "packet_frames": args.packet_frames,
            "wall_seconds": round(time.perf_counter() - started, 3),
            "pcm_bytes": expected_frames * 2 * 2, "verified_frames_per_channel": read_frames,
            "worker_baseline_rss": baseline_worker, "worker_peak_rss": peak_worker,
            "python_baseline_rss": baseline_parent, "python_peak_rss": peak_python,
            "worker_last_quarter_median_rss": statistics.median(sample["worker_rss"] for sample in samples[len(samples) * 3 // 4:]),
            "bounded_memory_gate_64mib_growth": memory_passed, "samples": samples,
            "spool_retained": bool(args.keep_spool),
        }
        report_path = root / f"report-{run_id}.json"
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in report.items() if key != "samples"}, indent=2))
        print(f"Report: {report_path}")
        return 0 if memory_passed else 1
    finally:
        stop_sampling.set()
        if sampler is not None:
            sampler.join(5)
        client.close()
        for reader in readers:
            reader.close()
        if not args.keep_spool:
            # Only this newly generated fixture directory is eligible for cleanup.
            resolved = run_root.resolve()
            if resolved.parent == root.resolve() and resolved.name == run_id:
                shutil.rmtree(resolved)


if __name__ == "__main__":
    raise SystemExit(main())
