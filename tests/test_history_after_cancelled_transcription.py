"""BUG-051: a stopped meeting stays in history when its transcription is cancelled.

Drives the real Stop, save, transcription-start and cancel bridge methods with
a fake capture; only the transcription thread is deferred, so the cancel lands
while the pass is running and the late worker runs afterwards.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from gui.web_api import WebApi
from test_ghost_recording_stop import _ghost_api, _wait_for
from test_nemotron_stop import _make_stop_api
from transcribe.types import Segment


class _DeferredThread:
    instances: list = []

    def __init__(self, target, **kwargs):
        self.target = target
        _DeferredThread.instances.append(self)

    def start(self):
        pass


def _history_stems(api) -> list[str]:
    return [meeting["stem"] for meeting in api._meeting_history()]


def _real_passes(api, monkeypatch):
    api._start_transcription = WebApi._start_transcription.__get__(api)
    api._check_required_models_ready = lambda **kwargs: None
    _DeferredThread.instances = []
    monkeypatch.setattr(web_api.threading, "Thread", _DeferredThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *a, **k: None)
    import transcribe.fallback as fallback

    monkeypatch.setattr(
        fallback, "probe_cloud", lambda _engine: SimpleNamespace(ok=True, reason="")
    )


def _cancel_and_run_late_workers(api):
    assert api._transcribing is True
    assert api.cancel_transcription() == {"ok": True, "cancelled": True}
    for thread in list(_DeferredThread.instances):
        thread.target()  # stale generation: must change nothing


def _interview_stopped(monkeypatch, tmp_path, committed):
    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    api._live_segments = committed
    monkeypatch.setattr("audio.io.save_session", lambda *a, **k: paths)
    stem = api._recording_stem
    assert api.stop_recording()["ok"]
    _wait_for(lambda: not api._recording_saves_snapshot())
    assert stem in _history_stems(api), "the stopped Interview meeting is listed"
    _real_passes(api, monkeypatch)
    return api, stem


@pytest.mark.parametrize("auto_save", [True, False])
def test_interview_draft_transcribe_then_cancel_keeps_the_meeting(monkeypatch, tmp_path, auto_save):
    api, stem = _interview_stopped(monkeypatch, tmp_path, [])
    api.settings.auto_save_transcript = auto_save
    assert api.transcribe_last()["ok"]

    _cancel_and_run_late_workers(api)

    assert stem in _history_stems(api)
    payload = json.loads((web_api.OUTPUT_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    assert payload["draft"] is True, "the draft stays a draft, not a phantom final"


def test_interview_quick_improve_then_cancel_keeps_the_meeting(monkeypatch, tmp_path):
    api, stem = _interview_stopped(
        monkeypatch, tmp_path, [Segment(0, 2, "hello there", speaker="them")]
    )
    assert api.improve_transcript(glossary_mode="none", with_diarization=False) == {"ok": True}

    _cancel_and_run_late_workers(api)

    assert stem in _history_stems(api)
    assert [s.text for s in api._last_segments] == ["hello there"]
    assert any(
        event["kind"] == "meeting_history"
        and stem in [m["stem"] for m in event["payload"]]
        for event in api.poll()
    ), "the page's history list still carries the meeting"


@pytest.mark.parametrize("auto_save", [True, False])
def test_call_final_pass_cancelled_keeps_the_quick_meeting(monkeypatch, tmp_path, auto_save):
    """The case stage 3 ("interrupt and start") relies on."""
    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    api.settings.auto_save_transcript = auto_save
    monkeypatch.setattr(web_api, "OUTPUT_DIR", tmp_path / "output")
    api._commit_quick_transcript = WebApi._commit_quick_transcript.__get__(api)
    api._auto_save_transcript = WebApi._auto_save_transcript.__get__(api)
    _real_passes(api, monkeypatch)
    stem = api._recording_stem

    assert api.stop_recording()["ok"]
    assert stem in _history_stems(api), "the quick text is saved before the pass"

    _cancel_and_run_late_workers(api)

    assert stem in _history_stems(api)
    assert [s.text for s in api._last_segments] == ["quick text"]
    assert api._last_wavs, "the source audio stays attached for a later Improve"
