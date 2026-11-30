"""Admission stage 6: a pass that stops sending anything is reported, and a
worker that dies never leaves the transcription flag set (UNHANDLED_USE_CASES
1.4 and 2.12)."""
from __future__ import annotations

import pytest

import gui.web_api as web_api
from test_history_after_cancelled_transcription import _DeferredThread, _real_passes
from test_nemotron_stop import _make_stop_api
from transcribe.types import Segment


class _NoWatchdog:
    started = 0

    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        _NoWatchdog.started += 1


def _events(api) -> list:
    out = []
    while not api._events.empty():
        out.append(api._events.get_nowait())
    return out


def _stall_events(api) -> list:
    return [payload for kind, payload in _events(api) if kind == "transcription_stalled"]


def _running_pass(monkeypatch, tmp_path):
    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    _real_passes(api, monkeypatch)
    _NoWatchdog.started = 0
    monkeypatch.setattr(web_api, "_WatchdogThread", _NoWatchdog)
    api._run_pass_engine = lambda **_kw: ([Segment(0.0, 1.0, "final", speaker="me")], None)
    assert api.stop_recording()["ok"]
    assert api._transcribing
    _events(api)
    return api, _DeferredThread.instances[-1], api._gen


def test_every_pass_gets_a_watchdog(monkeypatch, tmp_path):
    _running_pass(monkeypatch, tmp_path)
    assert _NoWatchdog.started == 1


def test_silence_is_reported_after_the_threshold(monkeypatch, tmp_path):
    api, _worker, gen = _running_pass(monkeypatch, tmp_path)
    start = api._transcription_last_signal

    assert api._check_transcription_stall(gen, now=start + web_api._STALL_SECONDS - 1) is False
    assert _stall_events(api) == []

    assert api._check_transcription_stall(gen, now=start + web_api._STALL_SECONDS + 1) is True
    assert _stall_events(api) == [{"stalled": True, "seconds": int(web_api._STALL_SECONDS + 1)}]
    # Reported once, not on every check.
    assert api._check_transcription_stall(gen, now=start + web_api._STALL_SECONDS + 60) is True
    assert _stall_events(api) == []


def test_a_sign_of_life_withdraws_the_report(monkeypatch, tmp_path):
    api, _worker, gen = _running_pass(monkeypatch, tmp_path)
    api._check_transcription_stall(gen, now=api._transcription_last_signal + 1000)
    _events(api)
    api._transcription_last_signal = web_api.time.monotonic()
    assert api._check_transcription_stall(gen) is False
    assert _stall_events(api) == [{"stalled": False, "seconds": 0}]


def test_the_finished_pass_clears_it_and_stops_the_watchdog(monkeypatch, tmp_path):
    api, worker, gen = _running_pass(monkeypatch, tmp_path)
    api._check_transcription_stall(gen, now=api._transcription_last_signal + 1000)
    worker.target()
    assert api._transcription_stalled is False
    assert {"stalled": False, "seconds": 0} in _stall_events(api)
    assert api._check_transcription_stall(gen) is None


def test_cancel_clears_it(monkeypatch, tmp_path):
    api, _worker, gen = _running_pass(monkeypatch, tmp_path)
    api._check_transcription_stall(gen, now=api._transcription_last_signal + 1000)
    _events(api)
    assert api.cancel_transcription()["cancelled"] is True
    assert api._transcription_stalled is False
    assert {"stalled": False, "seconds": 0} in _stall_events(api)
    assert api._check_transcription_stall(gen) is None


def test_a_worker_killed_by_a_base_exception_releases_the_flag(monkeypatch, tmp_path):
    api, worker, _gen = _running_pass(monkeypatch, tmp_path)

    def killed(**_kw):
        raise SystemExit("runtime aborted")

    api._run_pass_engine = killed
    with pytest.raises(SystemExit):
        worker.target()
    assert api._transcribing is False, "Start and settings are not locked forever"
    assert any(kind == "error" for kind, _payload in _events(api))
