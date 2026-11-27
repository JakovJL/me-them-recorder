"""REC-006 stage 3: a new Start may interrupt the previous meeting's final pass."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from gui.web_api import WebApi
from gui.webapi.admission import Action
from test_history_after_cancelled_transcription import (
    _DeferredThread, _history_stems, _real_passes,
)
from test_nemotron_stop import _make_stop_api


def _stopped_call(monkeypatch, tmp_path, *, live=True):
    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", tmp_path / "output")
    if not live:
        api._live_segments = []
    api._commit_quick_transcript = WebApi._commit_quick_transcript.__get__(api)
    api._auto_save_transcript = WebApi._auto_save_transcript.__get__(api)
    _real_passes(api, monkeypatch)
    starts = []
    api._start_recording = lambda max_speakers=None: starts.append(max_speakers) or {"ok": True}
    monkeypatch.setattr(web_api, "_INTERRUPT_JOIN_SECONDS", 0.01)
    stem = api._recording_stem
    assert api.stop_recording()["ok"]
    assert api._transcribing, "Stop scheduled the final pass"
    return api, stem, starts


def test_start_during_the_final_pass_is_refused_but_interruptible(monkeypatch, tmp_path):
    api, _stem, _starts = _stopped_call(monkeypatch, tmp_path)
    decision = api._admit(Action.START_RECORDING)
    assert (decision.ok, decision.reason, decision.interruptible) == (
        False, "error.waitTranscription", True,
    )
    assert api._admission_payload()["actions"]["start_recording"]["interruptible"] is True
    # The plain Start keeps refusing; only the explicit interrupt goes through.
    assert api._admission_refusal(Action.START_RECORDING) == {
        "ok": False, "error": {"key": "error.waitTranscription", "params": {}},
    }


def test_interrupt_keeps_the_quick_meeting_and_starts(monkeypatch, tmp_path):
    api, stem, starts = _stopped_call(monkeypatch, tmp_path)
    worker = _DeferredThread.instances[-1]
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: False)

    assert api.interrupt_pass_and_start(3) == {"ok": True}

    assert starts == [3]
    assert api._transcribing is False
    assert stem in _history_stems(api)
    worker.target()  # the cancelled pass finishing late changes nothing
    assert [s.text for s in api._last_segments] == ["quick text"]
    assert stem in _history_stems(api)


def test_a_meeting_without_live_text_stays_as_an_empty_draft(monkeypatch, tmp_path):
    api, stem, starts = _stopped_call(monkeypatch, tmp_path, live=False)
    assert stem not in _history_stems(api), "nothing was saved before the pass"
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: False)

    assert api.interrupt_pass_and_start()["ok"]

    assert starts == [None]
    assert stem in _history_stems(api)
    history = {m["stem"]: m for m in api._meeting_history()}
    assert history[stem]["draft"] is True


def test_a_live_runtime_pass_that_holds_on_is_cut_off(monkeypatch, tmp_path):
    api, _stem, starts = _stopped_call(monkeypatch, tmp_path)
    api._transcription_engine_key = "nemotron"
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: True)
    retired = []
    monkeypatch.setattr(
        "live_runtime_client.retire_live_runtime_client",
        lambda client=None: retired.append(client),
    )

    assert api.interrupt_pass_and_start()["ok"]

    assert retired == [None], "the shared runtime is retired; the recording gets a new one"
    assert starts == [None]


def test_a_local_pass_that_holds_on_refuses_the_start(monkeypatch, tmp_path):
    api, stem, starts = _stopped_call(monkeypatch, tmp_path)
    api._transcription_engine_key = "local"
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: True)

    result = api.interrupt_pass_and_start()

    assert result == {"ok": False, "error": {"key": "error.passStillStopping", "params": {}}}
    assert starts == [], "two passes never share the local engine"
    assert api._transcribing is False, "the pass stays cancelled"
    assert stem in _history_stems(api)


@pytest.mark.parametrize("kind", ["improve", "retranscribe", "import"])
def test_only_the_post_stop_pass_is_interruptible(kind):
    api = WebApi.__new__(WebApi)
    api._transcription_kind = kind
    api._transcribing = True
    decision = api._admit(Action.START_RECORDING)
    assert decision.ok is False and decision.interruptible is False
    assert api.interrupt_pass_and_start() == {
        "ok": False, "error": {"key": "error.waitTranscription", "params": {}},
    }


def test_a_batch_is_never_interrupted():
    api = WebApi.__new__(WebApi)
    api._transcription_kind = "post_stop"
    api._transcribing = True
    api._batch_running = True
    assert api._admit(Action.START_RECORDING).interruptible is False


def test_idle_interrupt_is_a_plain_start():
    api = WebApi.__new__(WebApi)
    starts = []
    api._start_recording = lambda max_speakers=None: starts.append(max_speakers) or {"ok": True}
    assert api.interrupt_pass_and_start(2) == {"ok": True}
    assert starts == [2]
