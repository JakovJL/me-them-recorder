from __future__ import annotations

import threading
import time
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from gui.web_api import WebApi
from test_nemotron_stop import _make_stop_api


def _ghost_api(monkeypatch, tmp_path, *, saving=True):
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api.settings.mode = "interview"
    api.settings.interview_enabled = True
    api.settings.interview_save_meeting = saving
    api._recording_save_materials = saving
    api._recording_fast_stop = True
    api._ghost_window = SimpleNamespace(enabled=True)
    api._live_running = True
    api._live_stop_event = threading.Event()
    api._live_thread = SimpleNamespace(is_alive=lambda: True)
    api._closing = False
    api._stop_live_worker = lambda: pytest.fail("Ghost Stop waited for the live final drain")
    api._start_transcription = lambda *a, **k: pytest.fail("Ghost Stop scheduled an offline pass")
    api._commit_quick_transcript = WebApi._commit_quick_transcript.__get__(api)
    retired = []
    monkeypatch.setattr(
        "live_runtime_client.retire_live_runtime_client",
        lambda client=None: retired.append(client), raising=False,
    )
    api._recording_live_client = object()
    return api, paths, retired


def _wait_for(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert predicate(), "background save did not reach the expected state"


def test_ghost_stop_releases_start_while_source_audio_is_still_saving(monkeypatch, tmp_path):
    api, paths, retired = _ghost_api(monkeypatch, tmp_path)
    entered, release = threading.Event(), threading.Event()
    frozen_session = api.session
    stop_event = api._live_stop_event

    def save_source(streams, stem, **kwargs):
        assert streams == frozen_session.streams()
        entered.set()
        assert release.wait(3)
        return paths

    monkeypatch.setattr("audio.io.save_session", save_source)
    try:
        result = api.stop_recording()
        assert result["ok"] and result["saving_in_background"]
        assert entered.wait(1)
        assert api.session is None and not api._saving_recording
        assert not api._transcribing
        assert stop_event.is_set() and retired == [api._recording_live_client]
        assert api._ghost_window.enabled
        assert api._recording_saves_snapshot()[0]["state"] == "saving"

        import audio.capture as capture

        class NewCapture:
            def __init__(self, mic_device, loopback_device):
                self.loopback = loopback_device

            def start(self):
                pass

        api.get_local_setup_plan = lambda: {"supported": False, "ready": True}
        api._live_setup_snapshot = lambda: {"ready": True}
        api._choice_info = lambda *args: object()
        api._current_device_label = lambda *args: "device"
        api.settings.loopback_auto = False
        api._start_clock = lambda: None
        started = []
        api._start_live_worker = lambda stem: started.append(stem)
        monkeypatch.setattr(capture, "RecordingSession", NewCapture)
        assert api.start_recording()["ok"], "the real Start admission must accept a new capture"
        new_session = api.session
        assert new_session is not frozen_session and started
        release.set()
        _wait_for(lambda: not api._recording_saves_snapshot())
        assert api.session is new_session
        assert api._last_wavs == {}, "old save completion must not give the new capture old audio"
    finally:
        release.set()
        if hasattr(api, "_recording_saves_snapshot"):
            _wait_for(lambda: not api._recording_saves_snapshot())


def test_unsaved_ghost_stop_retires_runtime_without_writing(monkeypatch, tmp_path):
    api, _, retired = _ghost_api(monkeypatch, tmp_path, saving=False)
    api._ephemeral_stems = {api._recording_stem}
    monkeypatch.setattr("audio.io.save_session", lambda *a, **k: pytest.fail("unexpected audio write"))
    result = api.stop_recording()
    assert result["ok"] and result["ephemeral"]
    assert api.session is None and retired
    assert api._has_transcript
    assert not api._recording_saves_snapshot()


def test_failed_background_save_keeps_buffers_and_retry_is_deduplicated(monkeypatch, tmp_path):
    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    frozen_session = api.session
    retry_entered, release = threading.Event(), threading.Event()
    calls = []

    def save_source(streams, stem, **kwargs):
        calls.append(streams)
        if len(calls) == 1:
            raise OSError("disk full")
        retry_entered.set()
        assert release.wait(3)
        return paths

    monkeypatch.setattr("audio.io.save_session", save_source)
    try:
        assert api.stop_recording()["ok"]
        _wait_for(lambda: api._recording_saves_snapshot()[0]["state"] == "error")
        job = api._recording_saves_snapshot()[0]
        assert "disk full" in job["error"]["params"]["message"]
        assert api.session is None and not api._saving_recording
        assert api.retry_recording_save(job["stem"])["ok"]
        assert retry_entered.wait(1)
        assert api.retry_recording_save(job["stem"])["saving"]
        assert len(calls) == 2 and calls[0] == frozen_session.streams()
        release.set()
        _wait_for(lambda: not api._recording_saves_snapshot())
        assert api._last_wavs == paths
    finally:
        release.set()


def test_close_and_deletion_protect_a_pending_background_save(monkeypatch, tmp_path):
    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    release, entered = threading.Event(), threading.Event()
    partial = Path(paths["me"])
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)

    def save_source(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return paths

    monkeypatch.setattr("audio.io.save_session", save_source)
    try:
        assert api.stop_recording()["ok"]
        assert entered.wait(1)
        assert api.prepare_close(force=True) is False
        assert api._closing is False
        assert api.delete_meeting(api._recording_stem)["ok"] is False
        cleanup = api.clear_recordings()
        assert cleanup["protected_drafts"] >= 1 and partial.exists()
    finally:
        release.set()
        if hasattr(api, "_recording_saves_snapshot"):
            _wait_for(lambda: not api._recording_saves_snapshot())


def test_a_capture_close_error_retains_the_session_for_retry(monkeypatch, tmp_path):
    api, _, retired = _ghost_api(monkeypatch, tmp_path)
    original = api.session
    original.stop = lambda: (_ for _ in ()).throw(OSError("device close failed"))
    result = api.stop_recording()
    assert not result["ok"] and result["retryable"]
    assert api.session is original and not api._saving_recording
    assert retired and not api._live_running


def test_retry_recording_save_rejects_an_unknown_stem(monkeypatch, tmp_path):
    api, _, _ = _ghost_api(monkeypatch, tmp_path)
    assert api.retry_recording_save("../unknown")["ok"] is False


def test_a_queued_old_streaming_worker_cannot_start_after_fast_stop(monkeypatch, tmp_path):
    api, _, _ = _ghost_api(monkeypatch, tmp_path, saving=False)
    api._ephemeral_stems = {api._recording_stem}
    queued = []

    class QueuedThread:
        def __init__(self, target, **kwargs):
            queued.append(target)

        def start(self):
            pass

    client = api._recording_live_client
    monkeypatch.setattr("live_runtime_client.get_live_runtime_client", lambda: client)
    monkeypatch.setattr(web_api.threading, "Thread", QueuedThread)
    api._start_live_worker(api._recording_stem)
    assert len(queued) == 1
    assert api.stop_recording()["ok"]
    current = SimpleNamespace(loopback=object())
    api.session = current
    api._live_gen += 1
    api._live_running = True
    api._live_segments = ["new recording marker"]
    queued[0]()
    assert api.session is current and api._live_running
    assert api._live_segments == ["new recording marker"]


def test_failed_text_commit_recovers_from_its_own_snapshot(monkeypatch, tmp_path):
    import output

    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    original_write = output.write_both
    calls = []
    entered, release = threading.Event(), threading.Event()

    def write_text(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            raise OSError("temporary text failure")
        return original_write(*args, **kwargs)

    def save_source(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return paths

    monkeypatch.setattr(output, "write_both", write_text)
    monkeypatch.setattr("audio.io.save_session", save_source)
    stem = api._recording_stem
    try:
        assert api.stop_recording()["ok"]
        assert entered.wait(1)
        api._gen += 1
        api._last_stem = "different_meeting"
        api._last_segments = []
        release.set()
        _wait_for(lambda: not api._recording_saves_snapshot())
        assert "quick text" in (web_api.OUTPUT_DIR / f"{stem}.txt").read_text(encoding="utf-8")
        assert api._last_stem == "different_meeting" and api._last_segments == []
    finally:
        release.set()


def test_late_finalize_after_fast_stop_cannot_replace_the_frozen_text(monkeypatch, tmp_path):
    from transcribe.types import Segment

    api, _, _ = _ghost_api(monkeypatch, tmp_path)
    api._live_running = False
    api._live_gen = 5
    frozen = [Segment(0, 1, "committed at Stop", speaker="me")]
    api._live_segments = list(frozen)
    api._streaming_drain_once = lambda *args: (0, 0)
    api._log_live_start_conditions = lambda *args: None

    class Coordinator:
        def __init__(self, client, emit, **kwargs):
            pass

        def start(self, *args, **kwargs):
            pass

        def finalize(self):
            api._live_gen += 1
            api._live_discard_before = api._live_gen
            return [Segment(0, 1, "late discarded result", speaker="me")]

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", Coordinator)
    monkeypatch.setattr("live_runtime_client.get_live_runtime_client", lambda: object())
    monkeypatch.setattr("live_model_manager.validate_model", lambda *args: tmp_path / "model.gguf")
    monkeypatch.setattr("live_runtime_manager.supports_offline_context", lambda: False)
    api._run_streaming_live(api._recording_stem)
    assert api._live_segments == frozen


def test_an_old_clock_never_follows_the_next_recording(monkeypatch, tmp_path):
    api, _, _ = _ghost_api(monkeypatch, tmp_path)
    old = api.session
    new = object()

    def elapsed():
        api.session = new
        return 99.0

    old.elapsed = elapsed
    api._run_clock(old)
    assert not any(event["kind"] == "timer" for event in api.poll())


def test_fast_stop_without_committed_text_keeps_the_audio_as_a_draft(monkeypatch, tmp_path):
    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    api._live_segments = []
    monkeypatch.setattr("audio.io.save_session", lambda *args, **kwargs: paths)
    stem = api._recording_stem
    assert api.stop_recording()["ok"]
    _wait_for(lambda: not api._recording_saves_snapshot())
    assert api._last_transcript_is_draft
    payload = json.loads((web_api.OUTPUT_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    assert payload == {"draft": True, "segments": []}
    assert api._last_wavs == paths


def test_background_recovery_uses_the_isolated_output_profile(monkeypatch, tmp_path, isolated_output_dir):
    api, paths, _ = _ghost_api(monkeypatch, tmp_path)
    accidental_profile = tmp_path / "real_profile"
    monkeypatch.setattr(web_api, "OUTPUT_DIR", accidental_profile)
    api._live_segments = []
    monkeypatch.setattr("audio.io.save_session", lambda *args, **kwargs: paths)
    assert api.stop_recording()["ok"]
    _wait_for(lambda: not api._recording_saves_snapshot())
    assert (isolated_output_dir / f"{api._recording_stem}.json").exists()
    assert not accidental_profile.exists()
