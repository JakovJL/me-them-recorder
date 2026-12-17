"""Measure how many source frames Windows drops from a capture endpoint (BUG-102).

Runs the Rust audio worker headless on real devices: no GUI, model or
transcription. It opens the chosen microphone (and optionally an output's
loopback), polls the worker's WASAPI device-position diagnostics and reports
how much audio Windows itself never delivered. Label every run and compare
conditions (another microphone, another USB port, a call running or not):

    python tools/mic_gap_probe.py --list
    python tools/mic_gap_probe.py --label "usb port 1, no call"
    python tools/mic_gap_probe.py --label "built-in mic" --mic "Microphone Array"
    python tools/mic_gap_probe.py --label "call running" --seconds 120 --output
    python tools/mic_gap_probe.py --label "array, effects off" --mic "Microphone Array" --raw
    python tools/mic_gap_probe.py --label "array under load" --mic "Microphone Array" --cpu-load 10
    python tools/mic_gap_probe.py --history

--raw opens the microphone as a raw stream, which skips the endpoint's
optional effects (APOs such as noise suppression), so a run with and without
it shows whether that processing drops the audio. --cpu-load N keeps N busy
processes running for the run, to compare the same device idle and loaded.
The worker logs the effects active on each stream; the report shows them.

The recorded audio is discarded: the run's spool folder is deleted unless
--keep-spool is given. Results are appended to a local history file under the
ignored build folder. The report states what Windows delivered; it does not
establish why packets are missing.
"""
from __future__ import annotations

import argparse
import datetime
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audio.capture import CaptureError
from audio.rust_capture import AudioRuntimeClient, runtime_executable

DEFAULT_WORK_DIR = Path(__file__).resolve().parents[1] / "build" / "audio-runtime-probe"
HISTORY_NAME = "mic-gap-history.jsonl"
# Run folders must never match the history file name, so cleanup stays exact.
RUN_PREFIX = "capture-run-"
_FORMAT = re.compile(r"WASAPI (me|them): source_rate=(\d+) channels=(\d+) buffer_frames=(\d+) buffer_ms=([\d.]+)")
_EFFECTS = re.compile(r"WASAPI (me|them) effects: (.*)")
# A busy loop for --cpu-load; isolated mode keeps it from importing anything local.
_BUSY_LOOP = "while True:\n    pass\n"
MAX_CPU_LOAD = 64
# More than this share of frames missing is called out as significant.
SIGNIFICANT_LOSS_PERCENT = 0.5


class SelectionError(Exception):
    """The requested endpoint is missing or ambiguous."""


class _WorkerLog(logging.Handler):
    """Collect the worker's own stderr lines (buffer format, first anomalies)."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def pick_endpoint(endpoints: list[dict], stream: str, wanted: str | None) -> dict:
    """Resolve one endpoint like the app does: unique, never a silent fallback."""
    candidates = [endpoint for endpoint in endpoints if endpoint.get("stream") == stream]
    kind = "microphone" if stream == "me" else "output"
    if wanted in (None, "default"):
        defaults = [endpoint for endpoint in candidates if endpoint.get("default") is True]
        if len(defaults) != 1:
            raise SelectionError(f"there is no single Windows default {kind}; choose one by name")
        return defaults[0]
    exact = [endpoint for endpoint in candidates if endpoint.get("name") == wanted]
    if len(exact) == 1:
        return exact[0]
    folded = wanted.casefold()
    partial = [endpoint for endpoint in candidates if folded in str(endpoint.get("name", "")).casefold()]
    if len(partial) == 1:
        return partial[0]
    available = ", ".join(repr(endpoint.get("name")) for endpoint in candidates) or "none"
    problem = "is ambiguous" if len(exact) > 1 or len(partial) > 1 else "was not found"
    raise SelectionError(f"{kind} {wanted!r} {problem}; available: {available}")


def summarize_stream(label: str, name: str, snapshot: dict, source_rate: int | None) -> dict:
    """Numbers for one stream from a worker status snapshot."""
    diagnostics = (snapshot.get("device_diagnostics") or {}).get(label) or {}
    saved = (snapshot.get("streams") or {}).get(label) or {}
    frames = int(diagnostics.get("source_frames", 0))
    missing = int(diagnostics.get("position_gap_frames", 0))
    total = frames + missing
    return {
        "device": name,
        "source_rate": source_rate,
        "packets": int(diagnostics.get("packets", 0)),
        "source_frames": frames,
        "position_gap_frames": missing,
        "lost_seconds": round(missing / source_rate, 3) if source_rate else None,
        "loss_percent": round(100.0 * missing / total, 3) if total else 0.0,
        "discontinuity_flags": int(diagnostics.get("discontinuities", 0)),
        "position_regressions": int(diagnostics.get("position_regressions", 0)),
        "timestamp_errors": int(diagnostics.get("timestamp_errors", 0)),
        "max_packet_interval_ms": round(float(diagnostics.get("max_timestamp_interval", 0.0)) * 1000.0, 1),
        "qpc_span_seconds": round(float(diagnostics.get("timestamp_span_seconds", 0.0)), 3),
        "saved_gaps": int(saved.get("gaps", 0)),
        "saved_gap_seconds": round(float(saved.get("gap_seconds", 0.0)), 3),
        "max_arrival_interval_ms": round(float(saved.get("max_callback_interval", 0.0)) * 1000.0, 1),
    }


def verdict(label: str, stream: dict) -> str:
    kind = "microphone" if label == "me" else "output loopback"
    if stream["packets"] == 0:
        if label == "them":
            return f"{kind}: no packets arrived (nothing played on this output, which is normal for loopback)"
        return f"{kind}: no packets arrived; the device delivered nothing"
    if stream["position_gap_frames"] == 0 and stream["discontinuity_flags"] == 0:
        return f"{kind}: no source-frame loss observed in this run"
    if stream["position_gap_frames"] == 0:
        flags = stream["discontinuity_flags"]
        return (
            f"{kind}: no frames missing between device positions"
            f" ({flags} discontinuity flag{'s' if flags != 1 else ''}; flags alone do not count lost frames,"
            " and one at the start is normal)"
        )
    significant = stream["loss_percent"] >= SIGNIFICANT_LOSS_PERCENT
    return (
        f"{kind}: Windows did not deliver {stream['position_gap_frames']} frames"
        f" ({stream['loss_percent']:.2f} %{', significant' if significant else ''})."
        " The cause is below this tool; compare labelled runs under other conditions"
    )


def _format_table(rows: list[list[str]]) -> str:
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(widths[column]) for column, cell in enumerate(row)).rstrip() for row in rows)


def run_mode(entry: dict) -> str:
    """How the run opened the microphone and loaded the CPU, for the history."""
    mode = "raw" if entry.get("mic_raw") else "std"
    load = int(entry.get("cpu_load") or 0)
    return f"{mode}+cpu{load}" if load else mode


def format_history(entries: list[dict]) -> str:
    rows = [["when", "label", "mode", "stream", "device", "s", "loss %", "lost s", "flags", "max gap ms"]]
    for entry in entries:
        for label, stream in entry.get("streams", {}).items():
            if not stream.get("packets"):
                continue
            rows.append([
                str(entry.get("when", ""))[:16].replace("T", " "), str(entry.get("label", "")) or "-",
                run_mode(entry), label,
                str(stream.get("device", ""))[:32], f"{entry.get('seconds', 0):.0f}",
                f"{stream.get('loss_percent', 0.0):.2f}",
                "-" if stream.get("lost_seconds") is None else f"{stream['lost_seconds']:.2f}",
                str(stream.get("discontinuity_flags", 0)), f"{stream.get('max_packet_interval_ms', 0.0):.1f}",
            ])
    return _format_table(rows) if len(rows) > 1 else "No runs with delivered packets in the history yet."


def read_history(path: Path) -> list[dict]:
    entries: list[dict] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue  # a torn line must never hide the others
    return entries


def _list_endpoints(endpoints: list[dict]) -> str:
    rows = [["kind", "default", "name"]]
    for endpoint in endpoints:
        rows.append(["microphone" if endpoint.get("stream") == "me" else "output", "yes" if endpoint.get("default") else "",
                     str(endpoint.get("name", ""))])
    return _format_table(rows)


def _source_rate(lines: list[str], label: str) -> tuple[int | None, str]:
    for line in lines:
        match = _FORMAT.search(line)
        if match and match.group(1) == label:
            return int(match.group(2)), (
                f"source_rate={match.group(2)} channels={match.group(3)} "
                f"buffer_frames={match.group(4)} buffer_ms={match.group(5)}")
    return None, ""


def _effects(lines: list[str], label: str) -> str:
    for line in lines:
        match = _EFFECTS.search(line)
        if match and match.group(1) == label:
            return match.group(2)
    return ""


def start_cpu_load(count: int) -> list[subprocess.Popen]:
    """Busy processes that keep `count` logical processors loaded."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return [subprocess.Popen([sys.executable, "-I", "-c", _BUSY_LOOP], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
            for _ in range(count)]


def stop_cpu_load(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        process.kill()
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def run(args: argparse.Namespace) -> int:
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    spool_root = work / f"{RUN_PREFIX}{run_id}"
    spool_root.mkdir()
    handler = _WorkerLog()
    worker_logger = logging.getLogger("audio.rust_capture")
    worker_logger.addHandler(handler)
    previous_level = worker_logger.level
    worker_logger.setLevel(logging.INFO)
    client = None
    load: list[subprocess.Popen] = []
    try:
        client = AudioRuntimeClient(spool_root, executable=runtime_executable(), synthetic=args.synthetic)
        endpoints = client.request("devices").get("devices", [])
        if args.list:
            print(_list_endpoints(endpoints))
            return 0
        if args.synthetic:
            mic = {"id": "synthetic-me", "name": "synthetic microphone"}
            output = {"id": "synthetic-them", "name": "synthetic output"} if args.output else None
        else:
            mic = pick_endpoint(endpoints, "me", args.mic)
            output = pick_endpoint(endpoints, "them", None if args.output == "default" else args.output) if args.output else None
        print(f"Microphone: {mic['name']}")
        if output is not None:
            print(f"Output loopback: {output['name']}")
        if args.dry_run:
            print("Dry run: nothing was opened.")
            return 0
        print(f"Opening the device(s) for {args.seconds} s. The audio is not kept"
              f"{' (kept: --keep-spool)' if args.keep_spool else ''}. Ctrl+C stops early and still reports.")
        if args.raw:
            print("Microphone mode: raw stream, the endpoint's optional effects are skipped.")
        params = {"session": run_id, "me": mic["id"]}
        if output is not None:
            params["them"] = output["id"]
        if args.raw:
            params["raw"] = ["me"]
        if args.cpu_load:
            print(f"CPU load: {args.cpu_load} busy process(es) for the run.")
            load = start_cpu_load(args.cpu_load)
        client.request("start", params)
        started = time.monotonic()
        next_progress = 10.0
        snapshot: dict = {}
        interrupted = False
        try:
            while time.monotonic() - started < args.seconds:
                time.sleep(1.0)
                snapshot = client.request("stats", timeout=5.0)
                elapsed = time.monotonic() - started
                if snapshot.get("capture_error"):
                    break
                if elapsed >= next_progress:
                    next_progress += 10.0
                    summary = summarize_stream("me", mic["name"], snapshot, None)
                    print(f"  {elapsed:5.0f} s  missing frames so far: {summary['position_gap_frames']}"
                          f"  flags: {summary['discontinuity_flags']}")
        except KeyboardInterrupt:
            interrupted = True
        final_error = ""
        try:
            snapshot = client.request("stop")
        except CaptureError as exc:
            final_error = str(exc)
        stop_cpu_load(load)
        load = []
        client.close()
        streams = {}
        for label, endpoint in (("me", mic), ("them", output)):
            if endpoint is None:
                continue
            rate, fmt = _source_rate(handler.lines, label)
            streams[label] = summarize_stream(label, endpoint["name"], snapshot, rate)
            streams[label]["worker_format"] = fmt
            streams[label]["effects"] = _effects(handler.lines, label)
        report = {
            "version": 1, "when": datetime.datetime.now().isoformat(timespec="seconds"),
            "label": args.label, "seconds": round(float(snapshot.get("duration", 0.0)), 3),
            "mic_raw": bool(args.raw), "cpu_load": args.cpu_load,
            "requested_seconds": args.seconds, "synthetic": bool(args.synthetic), "interrupted": interrupted,
            "capture_error": snapshot.get("capture_error") or final_error or None,
            "stream_errors": snapshot.get("stream_errors") or {}, "streams": streams,
        }
        print()
        for label, stream in streams.items():
            print(verdict(label, stream))
            if stream["worker_format"]:
                print(f"  format: {stream['worker_format']}")
            if stream["effects"]:
                print(f"  effects on the stream: {stream['effects']}")
            print(f"  delivered {stream['source_frames']} frames in {stream['packets']} packets;"
                  f" largest packet interval {stream['max_packet_interval_ms']} ms;"
                  f" QPC span {stream['qpc_span_seconds']} s")
        anomalies = [line for line in handler.lines if "packet:" in line][:10]
        if anomalies:
            print("\nFirst anomalous packets reported by the worker:")
            for line in anomalies:
                print("  " + line.replace("audio runtime: ", ""))
        if report["capture_error"]:
            print(f"\nCapture error: {report['capture_error']}")
        history = work / HISTORY_NAME
        with history.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(report, ensure_ascii=False) + "\n")
        print(f"\nAppended to {history}. Compare runs with: python tools/mic_gap_probe.py --history")
        return 1 if report["capture_error"] else 0
    finally:
        stop_cpu_load(load)
        if client is not None:
            client.close()
        worker_logger.removeHandler(handler)
        worker_logger.setLevel(previous_level)
        if not args.keep_spool:
            # Only this run's own newly created folder is eligible for cleanup.
            resolved = spool_root.resolve()
            if resolved.parent == work.resolve() and resolved.name == f"{RUN_PREFIX}{run_id}":
                shutil.rmtree(resolved, ignore_errors=True)
        else:
            print(f"Spool kept: {spool_root}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="List capture and output endpoints; nothing is opened.")
    parser.add_argument("--mic", metavar="NAME", help="Microphone name or unique part of it (default: Windows default input).")
    parser.add_argument("--output", nargs="?", const="default", metavar="NAME",
                        help="Also capture this output's loopback (no value: Windows default output).")
    parser.add_argument("--seconds", type=int, default=60, help="Capture length, 1..3600 (60 or more is meaningful).")
    parser.add_argument("--label", default="", help="Free text naming the condition, shown in the history.")
    parser.add_argument("--dry-run", action="store_true", help="Resolve the devices and exit without opening them.")
    parser.add_argument("--history", action="store_true", help="Print earlier runs and exit.")
    parser.add_argument("--keep-spool", action="store_true", help="Keep the recorded audio of this run.")
    parser.add_argument("--raw", action="store_true",
                        help="Open the microphone as a raw stream, skipping the endpoint's optional effects.")
    parser.add_argument("--cpu-load", type=int, default=0, metavar="N",
                        help=f"Keep N busy processes running during the capture (0..{MAX_CPU_LOAD}).")
    parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help=argparse.SUPPRESS)
    parser.add_argument("--synthetic", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if os.name != "nt":
        parser.error("the Rust audio worker captures through Windows WASAPI")
    if not 1 <= args.seconds <= 3600:
        parser.error("--seconds must be 1..3600")
    if not 0 <= args.cpu_load <= MAX_CPU_LOAD:
        parser.error(f"--cpu-load must be 0..{MAX_CPU_LOAD}")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # device names are not always console-safe
    if args.history:
        print(format_history(read_history(Path(args.work_dir) / HISTORY_NAME)))
        return 0
    try:
        return run(args)
    except SelectionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except CaptureError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
