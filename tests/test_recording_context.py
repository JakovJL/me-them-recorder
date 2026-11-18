from __future__ import annotations

import queue
import threading
from types import SimpleNamespace

import pytest

from gui.web_api import DeviceChoice, WebApi
from settings import Settings


@pytest.fixture
def context_api():
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call", engine="groq", live_transcription=False,
                            loopback_auto=False, auto_save_transcript=False)
    # Groq keeps these tests off local models; a cloud capture needs its key.
    api._groq_key = "test-key"
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._loaded_stem = "previous"
    api._last_stem = "previous"
    api._last_mode = "call"
    api._last_wavs = {"me": "previous.wav"}
    api._last_segments = []
    api._meeting_title = ""
    api._them_name = ""
    api._transcribing = False
    api._saving_recording = False
    api._batch_running = False
    return api


def put_draft(api, title="Next call", name="Next person"):
    current = api.get_recording_context()
    result = api.set_recording_context({
        **current, "revision": current["revision"] + 1,
        "meeting_title": title, "them_name": name,
    })
    assert result["ok"], result
    return result["recording_context"]


def prepare_start(api, monkeypatch, *, failure=False):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    loopback = DeviceInfo(2, "Output", "PyAudioWPatch", 2, 0, 48000.0, True)
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice(loopback.label, loopback)]
    api.get_local_setup_plan = lambda *a: {"supported": False, "ready": True}
    api._check_required_models_ready = lambda *a, **kw: None
    api._channel_health = lambda session: {"mode": "call", "me": None, "them": None}
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None

    class FakeSession:
        state = SimpleNamespace(name="RECORDING")

        def __init__(self, **kwargs):
            pass

        def start(self):
            if failure:
                raise capture_mod.CaptureError("unavailable device")

    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)


def test_next_draft_never_routes_through_loaded_meeting(context_api, monkeypatch):
    api = context_api
    monkeypatch.setattr(api, "_save_loaded_meeting_title", lambda *a: pytest.fail("old title written"))
    monkeypatch.setattr(api, "_apply_loaded_them_name", lambda *a: pytest.fail("old speaker written"))
    result = put_draft(api)
    assert result["phase"] == "draft"
    assert api._loaded_stem == "previous"
    assert api._meeting_title == api._them_name == ""


def test_history_and_workspace_events_do_not_replace_next_draft(context_api):
    api = context_api
    expected = put_draft(api)
    api._loaded_stem = api._last_stem = "another_saved_meeting"
    api._meeting_title = api._them_name = ""
    api._put("meeting_context", {"loaded": True, "meeting_title": "Other"})
    assert api.get_recording_context() == expected


def test_old_revision_cannot_restore_an_earlier_keystroke(context_api):
    api = context_api
    first = put_draft(api, "N")
    latest = put_draft(api, "Next")
    response = api.set_recording_context({**first, "meeting_title": "N"})
    assert response.get("stale")
    assert api.get_recording_context() == latest


@pytest.mark.parametrize("change", [
    {"revision": True}, {"revision": -1}, {"revision": "2"},
    {"meeting_title": "x" * 121}, {"them_name": "x" * 61},
])
def test_invalid_draft_is_rejected_without_partial_changes(context_api, change):
    api = context_api
    before = api.get_recording_context()
    response = api.set_recording_context({**before, "revision": 1, **change})
    assert not response["ok"]
    assert api.get_recording_context() == before


def test_start_adopts_draft_after_success_and_rotates_owner(context_api, monkeypatch):
    api = context_api
    draft = put_draft(api)
    prepare_start(api, monkeypatch)
    assert api.start_recording()["ok"]
    active = api.get_recording_context()
    assert (api._meeting_title, api._them_name) == ("Next call", "Next person")
    assert active["phase"] == "recording"
    assert active["generation"] > draft["generation"]
    assert active["owner"] != draft["owner"]
    assert api._loaded_stem is None
    late = api.set_recording_context({**draft, "revision": 99, "meeting_title": "late"})
    assert late.get("stale")
    assert api._meeting_title == "Next call"


def test_failed_capture_start_preserves_draft_and_previous_workspace(context_api, monkeypatch):
    api = context_api
    draft = put_draft(api)
    prepare_start(api, monkeypatch, failure=True)
    assert not api.start_recording()["ok"]
    assert api.session is None
    assert api._loaded_stem == api._last_stem == "previous"
    assert api._last_wavs == {"me": "previous.wav"}
    assert api._meeting_title == api._them_name == ""
    assert api.get_recording_context() == draft


def test_active_edit_updates_only_its_recording(context_api, monkeypatch):
    api = context_api
    put_draft(api)
    prepare_start(api, monkeypatch)
    assert api.start_recording()["ok"]
    active = put_draft(api, "During call", "Current person")
    assert active["phase"] == "recording"
    assert (api._meeting_title, api._them_name) == ("During call", "Current person")


def test_stop_prepares_new_draft_without_touching_frozen_pipeline_values(context_api, monkeypatch):
    api = context_api
    put_draft(api)
    prepare_start(api, monkeypatch)
    assert api.start_recording()["ok"]
    session = api.session
    old = api.get_recording_context()
    api.session = None
    api._finish_recording_context(session)
    fresh = api.get_recording_context()
    assert fresh["phase"] == "draft"
    assert fresh["meeting_title"] == fresh["them_name"] == ""
    assert fresh["generation"] > old["generation"]
    put_draft(api, "Following call", "Following person")
    assert (api._meeting_title, api._them_name) == ("Next call", "Next person")
    late = api.set_recording_context({**old, "revision": 99, "meeting_title": "late"})
    assert late.get("stale")
    assert api.get_recording_context()["meeting_title"] == "Following call"


def test_late_old_stop_cannot_clear_a_newer_draft(context_api, monkeypatch):
    api = context_api
    prepare_start(api, monkeypatch)
    put_draft(api)
    assert api.start_recording()["ok"]
    first_session = api.session
    api.session = None
    api._finish_recording_context(first_session)
    newest = put_draft(api, "Following")
    api._finish_recording_context(first_session)
    assert api.get_recording_context() == newest


def test_stale_workspace_edit_cannot_fall_through_into_recording(context_api, monkeypatch):
    api = context_api
    put_draft(api)
    prepare_start(api, monkeypatch)
    assert api.start_recording()["ok"]
    response = api.set_workspace_context("previous", "meeting_title", "Wrong target")
    assert response.get("stale")
    assert api._meeting_title == "Next call"


def test_workspace_title_write_preserves_independent_next_draft(context_api, monkeypatch):
    api = context_api
    draft = put_draft(api)
    saved = []
    monkeypatch.setattr(api, "_save_loaded_meeting_title", lambda stem, title: (
        saved.append((stem, title)) or {"ok": True, "meeting_title": title}
    ))
    response = api.set_workspace_context("previous", "meeting_title", "Renamed previous")
    assert response["ok"]
    assert saved == [("previous", "Renamed previous")]
    assert api.get_recording_context() == draft


@pytest.mark.parametrize("accepted", [True, False])
def test_single_import_adopts_draft_only_on_admission(monkeypatch, tmp_path, accepted):
    from test_web_api_import import _import_api

    api = _import_api(monkeypatch, tmp_path)
    api._last_stem = api._loaded_stem = "previous"
    api._meeting_title = ""
    draft = put_draft(api)
    captured = []

    def start_import(*args, **kwargs):
        captured.append((api._meeting_title, api._them_name))
        return accepted

    api._start_transcription = start_import
    source = tmp_path / "input.wav"
    source.write_bytes(b"RIFF")
    result = api.transcribe_imported_file(str(source), False)
    assert result["ok"] is accepted
    assert captured == [("Next call", "Next person")]
    if accepted:
        assert api.get_recording_context()["meeting_title"] == ""
        assert api.get_recording_context()["owner"] != draft["owner"]
    else:
        assert api.get_recording_context() == draft
        assert api._loaded_stem == api._last_stem == "previous"
        assert api._meeting_title == api._them_name == ""


def test_stop_call_freezes_latest_metadata_and_prepares_next_draft(monkeypatch, tmp_path):
    from test_nemotron_stop import _make_stop_api

    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    put_draft(api)
    with api._transcribe_state_lock:
        api._activate_recording_context_locked(api.session)
    active = api.get_recording_context()
    frozen = []
    api._commit_quick_transcript = lambda *a, **kw: frozen.append((api._meeting_title, api._them_name))
    result = api.stop_recording_with_context({
        **active, "revision": active["revision"] + 1,
        "meeting_title": "Last character!", "them_name": "Last name!",
    })
    assert result["ok"]
    assert frozen == [("Last character!", "Last name!")]
    assert api.get_recording_context()["phase"] == "draft"
    assert api.get_recording_context()["meeting_title"] == ""


def test_source_save_retry_keeps_its_owner_and_metadata(monkeypatch, tmp_path):
    from test_nemotron_stop import _make_stop_api

    api, paths = _make_stop_api(monkeypatch, tmp_path)
    put_draft(api)
    with api._transcribe_state_lock:
        api._activate_recording_context_locked(api.session)
    active = api.get_recording_context()
    monkeypatch.setattr("audio.io.save_session", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))
    result = api.stop_recording_with_context({**active, "revision": 1, "meeting_title": "Retry title"})
    assert result["retryable"]
    assert api.get_recording_context()["owner"] == active["owner"]
    assert api.get_recording_context()["meeting_title"] == "Retry title"
    api.session.state = SimpleNamespace(name="STOPPED")
    rejected = api.set_recording_context({**api.get_recording_context(), "revision": 2, "meeting_title": "Cannot edit frozen"})
    assert not rejected["ok"]
    frozen = []
    api._commit_quick_transcript = lambda *a, **kw: frozen.append(api._meeting_title)
    monkeypatch.setattr("audio.io.save_session", lambda *a, **kw: paths)
    assert api.stop_recording()["ok"]
    assert frozen == ["Retry title"]
    assert api.get_recording_context()["phase"] == "draft"


def test_old_stop_owner_cannot_stop_a_new_recording(context_api, monkeypatch):
    api = context_api
    prepare_start(api, monkeypatch)
    put_draft(api)
    assert api.start_recording()["ok"]
    old = api.get_recording_context()
    first_session = api.session
    api.session = None
    api._finish_recording_context(first_session)
    put_draft(api, "Second")
    assert api.start_recording()["ok"]
    latest_session = api.session
    monkeypatch.setattr(api, "stop_recording", lambda: pytest.fail("old owner stopped new capture"))
    response = api.stop_recording_with_context({**old, "revision": 99})
    assert response.get("stale")
    assert api.session is latest_session


def test_stop_rechecks_session_if_another_capture_started_after_metadata_ack(context_api, monkeypatch):
    api = context_api
    prepare_start(api, monkeypatch)
    put_draft(api)
    assert api.start_recording()["ok"]
    old = api.get_recording_context()
    first_session = api.session
    original_set = api.set_recording_context
    stopped = []

    def replace_after_ack(request):
        result = original_set(request)
        api.session = None
        api._finish_recording_context(first_session)
        following = api.get_recording_context()
        assert original_set({**following, "revision": 1, "meeting_title": "Following"})["ok"]
        assert api.start_recording()["ok"]
        return result

    monkeypatch.setattr(api, "set_recording_context", replace_after_ack)
    monkeypatch.setattr(api, "stop_recording", lambda: stopped.append(api.session) or {"ok": True})
    result = api.stop_recording_with_context({**old, "revision": 1})
    assert not stopped, "a context validated for the first session must not stop its replacement"
    assert result.get("stale")
    assert api.get_recording_context()["meeting_title"] == "Following"


def test_late_interview_save_cannot_change_the_following_draft(monkeypatch, tmp_path):
    from test_ghost_recording_stop import _ghost_api, _wait_for
    from output import load_meeting_title

    api, paths, _retired = _ghost_api(monkeypatch, tmp_path)
    put_draft(api)
    with api._transcribe_state_lock:
        api._activate_recording_context_locked(api.session)
    active = api.get_recording_context()
    entered, release = threading.Event(), threading.Event()

    def save_source(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return paths

    monkeypatch.setattr("audio.io.save_session", save_source)
    try:
        result = api.stop_recording_with_context({**active, "revision": 1, "meeting_title": "Frozen interview"})
        assert result["saving_in_background"]
        assert entered.wait(1)
        following = put_draft(api, "Following", "Following person")
        release.set()
        _wait_for(lambda: not api._recording_saves_snapshot())
        assert api.get_recording_context() == following
        assert load_meeting_title(api._recording_stem, out_dir=tmp_path / "output") == "Frozen interview"
    finally:
        release.set()
        _wait_for(lambda: not api._recording_saves_snapshot())
