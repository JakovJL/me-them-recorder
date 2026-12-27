"""The microphone gap probe: pure helpers plus a hardware-free run of the real worker."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from audio.capture import CaptureError
from audio.rust_capture import runtime_executable

_SPEC = importlib.util.spec_from_file_location(
    "mic_gap_probe", Path(__file__).resolve().parents[1] / "tools" / "mic_gap_probe.py")
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)

ENDPOINTS = [
    {"id": "a", "name": "Microphone Array (Intel)", "stream": "me", "default": False},
    {"id": "b", "name": "Headset Microphone (Plantronics)", "stream": "me", "default": True},
    {"id": "c", "name": "Speakers (Realtek)", "stream": "them", "default": False},
    {"id": "d", "name": "Headset Earphone (Plantronics)", "stream": "them", "default": True},
]


def test_pick_endpoint_resolves_default_exact_and_unique_partial_names():
    assert probe.pick_endpoint(ENDPOINTS, "me", None)["id"] == "b"
    assert probe.pick_endpoint(ENDPOINTS, "them", "default")["id"] == "d"
    assert probe.pick_endpoint(ENDPOINTS, "me", "Microphone Array (Intel)")["id"] == "a"
    assert probe.pick_endpoint(ENDPOINTS, "me", "array")["id"] == "a"
    assert probe.pick_endpoint(ENDPOINTS, "them", "speakers")["id"] == "c"


def test_pick_endpoint_refuses_missing_and_ambiguous_names_instead_of_guessing():
    with pytest.raises(probe.SelectionError, match="was not found"):
        probe.pick_endpoint(ENDPOINTS, "me", "usb")
    with pytest.raises(probe.SelectionError, match="ambiguous"):
        probe.pick_endpoint(ENDPOINTS, "them", "e")
    twins = [dict(ENDPOINTS[0], id="x"), dict(ENDPOINTS[0], id="y")]
    with pytest.raises(probe.SelectionError, match="ambiguous"):
        probe.pick_endpoint(twins, "me", "Microphone Array (Intel)")
    with pytest.raises(probe.SelectionError, match="default"):
        probe.pick_endpoint([dict(endpoint, default=False) for endpoint in ENDPOINTS], "me", None)


def _snapshot(frames=2_652_000, missing=24_960, flags=49):
    return {
        "device_diagnostics": {"me": {
            "packets": 5525, "source_frames": frames, "position_gap_frames": missing,
            "discontinuities": flags, "position_regressions": 0, "timestamp_errors": 0,
            "max_timestamp_interval": 0.0305001, "timestamp_span_seconds": 55.7706786}},
        "streams": {"me": {"gaps": 3, "gap_seconds": 0.52, "max_callback_interval": 0.0317}},
    }


def test_summary_counts_lost_frames_from_device_positions_not_from_flags():
    stream = probe.summarize_stream("me", "Mic", _snapshot(), 48000)
    assert stream["position_gap_frames"] == 24_960
    assert stream["lost_seconds"] == pytest.approx(0.52)
    assert stream["loss_percent"] == pytest.approx(100 * 24_960 / (2_652_000 + 24_960), abs=1e-3)
    assert stream["discontinuity_flags"] == 49
    assert stream["max_packet_interval_ms"] == pytest.approx(30.5)
    assert stream["saved_gaps"] == 3 and stream["max_arrival_interval_ms"] == pytest.approx(31.7)
    # Without the rate the frame count stays exact and the seconds are not invented.
    assert probe.summarize_stream("me", "Mic", _snapshot(), None)["lost_seconds"] is None


def test_summary_of_a_stream_without_packets_is_all_zero():
    stream = probe.summarize_stream("them", "Out", {}, 48000)
    assert stream["packets"] == 0 and stream["loss_percent"] == 0.0


def test_verdict_separates_clean_flag_only_lossy_and_silent_runs():
    clean = probe.summarize_stream("me", "Mic", _snapshot(missing=0, flags=0), 48000)
    assert "no source-frame loss" in probe.verdict("me", clean)
    flags_only = probe.summarize_stream("me", "Mic", _snapshot(missing=0, flags=5), 48000)
    text = probe.verdict("me", flags_only)
    assert "no frames missing" in text and "5 discontinuity flags" in text and "flags alone do not count" in text
    one_flag = probe.summarize_stream("me", "Mic", _snapshot(missing=0, flags=1), 48000)
    assert "1 discontinuity flag;" in probe.verdict("me", one_flag)
    lossy = probe.summarize_stream("me", "Mic", _snapshot(), 48000)
    text = probe.verdict("me", lossy)
    assert "24960 frames" in text and "significant" in text and "cause is below this tool" in text
    minor = probe.summarize_stream("me", "Mic", _snapshot(frames=10_000_000, missing=480), 48000)
    assert "significant" not in probe.verdict("me", minor)
    empty = probe.summarize_stream("them", "Out", {}, 48000)
    assert "nothing played" in probe.verdict("them", empty)
    assert "delivered nothing" in probe.verdict("me", probe.summarize_stream("me", "Mic", {}, 48000))


def test_history_table_skips_silent_streams_and_torn_lines(tmp_path):
    path = tmp_path / probe.HISTORY_NAME
    good = {"when": "2026-12-14T10:00:00", "label": "usb port 1", "seconds": 60.2, "streams": {
        "me": probe.summarize_stream("me", "Headset Microphone", _snapshot(), 48000),
        "them": probe.summarize_stream("them", "Out", {}, 48000)}}
    path.write_text(json.dumps(good) + "\n{torn\n", encoding="utf-8")
    entries = probe.read_history(path)
    assert len(entries) == 1
    table = probe.format_history(entries)
    assert "usb port 1" in table and "Headset Microphone" in table and "0.52" in table
    assert "Out" not in table
    assert "No runs" in probe.format_history([])
    assert probe.read_history(tmp_path / "missing.jsonl") == []


def test_history_names_the_raw_mode_and_cpu_load():
    base = {"when": "2026-12-17T10:00:00", "label": "array", "seconds": 60.0, "streams": {
        "me": probe.summarize_stream("me", "Microphone Array", _snapshot(), 48000)}}
    assert probe.run_mode(base) == "std"
    assert probe.run_mode(dict(base, mic_raw=True)) == "raw"
    assert probe.run_mode(dict(base, mic_raw=True, cpu_load=10)) == "raw+cpu10"
    lines = probe.format_history([base, dict(base, mic_raw=True, cpu_load=4)]).splitlines()
    assert "mode" in lines[0] and "std" in lines[1] and "raw+cpu4" in lines[2]


def _worker_or_skip():
    try:
        runtime_executable()
    except CaptureError:
        pytest.skip("build the Rust audio runtime before its integration tests")


def test_synthetic_run_reports_cleans_up_and_records_history(tmp_path, capsys):
    _worker_or_skip()
    code = probe.main(["--synthetic", "--seconds", "2", "--label", "smoke", "--output",
                       "--work-dir", str(tmp_path)])
    assert code == 0
    output = capsys.readouterr().out
    assert "synthetic microphone" in output and "Appended to" in output
    entry = probe.read_history(tmp_path / probe.HISTORY_NAME)[0]
    assert entry["label"] == "smoke" and entry["synthetic"] is True
    assert set(entry["streams"]) == {"me", "them"}
    assert entry["capture_error"] is None and entry["seconds"] >= 1.0
    assert not list(tmp_path.glob("capture-run-*"))


def test_synthetic_raw_run_under_cpu_load_records_the_mode_and_stops_the_load(tmp_path, capsys, monkeypatch):
    _worker_or_skip()
    started = []
    real_start = probe.start_cpu_load

    def tracking(count):
        processes = real_start(count)
        started.extend(processes)
        return processes

    monkeypatch.setattr(probe, "start_cpu_load", tracking)
    assert probe.main(["--synthetic", "--seconds", "1", "--raw", "--cpu-load", "2",
                       "--work-dir", str(tmp_path)]) == 0
    entry = probe.read_history(tmp_path / probe.HISTORY_NAME)[0]
    assert entry["mic_raw"] is True and entry["cpu_load"] == 2
    assert len(started) == 2 and all(process.poll() is not None for process in started)
    assert "raw stream" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        probe.main(["--synthetic", "--cpu-load", str(probe.MAX_CPU_LOAD + 1), "--work-dir", str(tmp_path)])


def test_keep_spool_leaves_only_this_runs_folder(tmp_path, capsys):
    _worker_or_skip()
    unrelated = tmp_path / "capture-run-someone-elses"
    unrelated.mkdir()
    assert probe.main(["--synthetic", "--seconds", "1", "--keep-spool", "--work-dir", str(tmp_path)]) == 0
    kept = [path for path in tmp_path.glob("capture-run-*") if path != unrelated]
    assert len(kept) == 1 and (kept[0] / kept[0].name.removeprefix("capture-run-") / "me.pcm").is_file()
    assert unrelated.is_dir()
    assert "Spool kept" in capsys.readouterr().out


def test_dry_run_and_history_open_nothing(tmp_path, capsys):
    _worker_or_skip()
    assert probe.main(["--synthetic", "--dry-run", "--work-dir", str(tmp_path)]) == 0
    assert "nothing was opened" in capsys.readouterr().out
    assert not (tmp_path / probe.HISTORY_NAME).exists()
    assert probe.main(["--history", "--work-dir", str(tmp_path)]) == 0
    assert "No runs" in capsys.readouterr().out
    assert not list(tmp_path.glob("capture-run-*"))
