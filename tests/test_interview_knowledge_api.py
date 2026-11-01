"""Knowledge preparation bridge: persistence, reports and native folder picker."""
from __future__ import annotations

import copy
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import webview

from analysis import knowledge
from gui.webapi.interview_trace import InterviewTraceWriter
from test_interview_bridge import _begin_session, _make_api
from test_web_api_misc import _api_with_initial_state

_Thread = threading.Thread


@pytest.mark.parametrize("folder", ["", "D:\\Знания Interview"])
def test_saved_folder_reaches_the_initial_frontend_snapshot(monkeypatch, folder):
    api = _api_with_initial_state(monkeypatch)
    api.settings.interview_knowledge_dir = folder
    assert api.get_initial_state()["interview_knowledge_dir"] == folder


def _base(folder):
    folder.mkdir()
    (folder / "index.md").write_text("- [CV](cv.md)\n- [Missing](gone.md)\n", encoding="utf-8")
    (folder / "cv.md").write_text("Candidate facts\n", encoding="utf-8")
    return str(folder)


@pytest.fixture()
def prepared(monkeypatch, tmp_path):
    folder = _base(tmp_path / "Знания Interview")
    api = _make_api(monkeypatch, settings_over={"interview_knowledge_dir": folder})
    api._interview_ensure()
    api._interview_trace_store = InterviewTraceWriter(lambda *_args: None)
    saved = []
    monkeypatch.setattr("gui.web_api.save", lambda settings: saved.append(settings.interview_knowledge_dir))
    original = knowledge.KnowledgeStore.load_index

    def load(store):
        assert not api._interview_lock._is_owned(), "Knowledge reads must run outside the interview lock"
        return original(store)

    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", load)
    yield api, folder, saved
    api.cancel_interview_answer()
    api._interview_trace_store.close()


def test_set_persists_and_returns_the_complete_report(monkeypatch, prepared):
    api, folder, saved = prepared
    profile = copy.deepcopy(api.settings.interview_profile)
    api.settings.interview_knowledge_dir = ""
    result = api.set_interview_knowledge_dir(folder)
    assert result["ok"] is True and result["dir"] == folder
    assert result["report"]["status"] == "ok"
    assert result["report"]["summary"]["ok"] == 1
    assert result["report"]["summary"]["problems"] == 1
    assert result["report"]["problems"][0]["status"] == "missing"
    assert saved == [folder] and api.settings.interview_knowledge_dir == folder
    assert api.settings.interview_profile == profile
    assert [event for event in api.poll() if event["kind"] == "settings"] == [
        {"kind": "settings", "payload": {"interview_knowledge_dir": folder}},
    ]


def test_clear_disables_the_preparation_base(prepared):
    api, _folder, saved = prepared
    result = api.set_interview_knowledge_dir("")
    assert result["ok"] is True and result["dir"] == ""
    assert result["report"]["status"] == "disabled"
    assert result["report"]["summary"] == {"ok": 0, "problems": 0}
    assert saved == [""] and api.settings.interview_knowledge_dir == ""


def test_missing_folder_is_saved_so_it_can_be_repaired_later(prepared, tmp_path):
    api, _folder, saved = prepared
    missing = str(tmp_path / "not-created")
    result = api.set_interview_knowledge_dir(missing)
    assert result["ok"] is True and result["dir"] == missing
    assert result["report"]["status"] == "missing_dir"
    assert saved == [missing]


@pytest.mark.parametrize("value", [None, False, 7, [], {}])
def test_invalid_path_types_are_rejected_without_saving(prepared, value):
    api, folder, saved = prepared
    result = api.set_interview_knowledge_dir(value)
    assert result["ok"] is False and result["error"]["key"] == "error.unexpected"
    assert api.settings.interview_knowledge_dir == folder and saved == []
    assert api.poll() == []


def test_check_reads_live_saved_folder_without_persisting_or_publishing(prepared):
    api, folder, saved = prepared
    first = api.check_interview_knowledge()
    (Path(folder) / "index.md").write_text("- [CV](cv.md)\n", encoding="utf-8")
    second = api.check_interview_knowledge()
    assert first["ok"] is True and second["ok"] is True
    assert second["dir"] == folder
    assert first["report"]["index_sha256"] != second["report"]["index_sha256"]
    assert second["report"]["summary"]["problems"] == 0
    assert saved == [] and api.poll() == []
    assert api._interview_kb_store is None and api._interview_kb_report is None


def _picker(monkeypatch, api, selected):
    calls = []

    def dialog(*args, **kwargs):
        assert not api._interview_lock._is_owned()
        calls.append((args, kwargs))
        return selected

    monkeypatch.setattr(webview, "windows", [SimpleNamespace(create_file_dialog=dialog)])
    return calls


@pytest.mark.parametrize("shape", ["list", "tuple", "string"])
def test_choose_saves_the_selected_folder_and_checks_it(monkeypatch, prepared, tmp_path, shape):
    api, previous, saved = prepared
    folder = _base(tmp_path / "Another base")
    selected = [folder] if shape == "list" else (folder,) if shape == "tuple" else folder
    calls = _picker(monkeypatch, api, selected)
    result = api.choose_interview_knowledge_dir()
    assert calls == [((webview.FOLDER_DIALOG, previous, False), {})]
    assert result["ok"] is True and result["dir"] == folder
    assert result["report"]["summary"]["ok"] == 1 and saved == [folder]


@pytest.mark.parametrize("selected", [None, [], (), ""])
def test_cancelled_picker_does_not_save_check_or_publish(monkeypatch, prepared, selected):
    api, folder, saved = prepared
    _picker(monkeypatch, api, selected)

    def forbidden(_store):
        pytest.fail("Cancelling a picker must not read the knowledge base")

    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", forbidden)
    result = api.choose_interview_knowledge_dir()
    assert result == {"ok": True, "cancelled": True, "dir": folder, "report": None}
    assert api.settings.interview_knowledge_dir == folder
    assert saved == [] and api.poll() == []


def test_picker_failure_is_reported_without_changing_the_folder(monkeypatch, prepared):
    api, folder, saved = prepared

    def broken(*_args):
        raise RuntimeError("Picker unavailable")

    monkeypatch.setattr(webview, "windows", [SimpleNamespace(create_file_dialog=broken)])
    result = api.choose_interview_knowledge_dir()
    assert result["ok"] is False and result["error"]["key"] == "error.unexpected"
    assert saved == [] and api.settings.interview_knowledge_dir == folder


def test_failed_settings_save_rolls_back_without_checking_or_announcing_new_path(monkeypatch, prepared):
    api, folder, _saved = prepared

    def broken(_settings):
        raise OSError("Disk full")

    def forbidden(_store):
        pytest.fail("An unsaved folder must not be checked")

    monkeypatch.setattr("gui.web_api.save", broken)
    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", forbidden)
    result = api.set_interview_knowledge_dir("new folder")
    assert result["ok"] is False and result["error"]["key"] == "warn.settingsSaveFailed"
    assert api.settings.interview_knowledge_dir == folder
    assert not [event for event in api.poll() if event["kind"] == "settings"]


@pytest.mark.parametrize("action", ["set", "check"])
def test_unexpected_read_failure_becomes_a_report_not_a_lost_setting(monkeypatch, prepared, action):
    api, folder, saved = prepared

    def broken(_store):
        raise OSError("Unavailable drive")

    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", broken)
    result = api.set_interview_knowledge_dir(folder) if action == "set" else api.check_interview_knowledge()
    assert result["ok"] is True and result["dir"] == folder
    assert result["report"]["status"] == "error"
    assert result["report"]["summary"]["problems"] == 1
    assert api.settings.interview_knowledge_dir == folder
    assert saved == ([folder] if action == "set" else [])


def test_change_during_recording_applies_only_to_the_next_session(monkeypatch, prepared, tmp_path):
    api, original, saved = prepared
    _begin_session(api, "first")
    state = api._interview_kb_session
    assert state.ready.wait(2)
    report = copy.deepcopy(api.get_interview_session()["session"]["knowledge"])
    store = api._interview_kb_store
    folder = _base(tmp_path / "Next session")
    result = api.set_interview_knowledge_dir(folder)
    assert result["ok"] and saved == [folder]
    assert api.check_interview_knowledge()["dir"] == folder
    assert state.dir == original and api._interview_kb_store is store
    assert api.get_interview_session()["session"]["knowledge"] == report
    _begin_session(api, "second")
    assert api._interview_kb_session.ready.wait(2)
    assert api._interview_kb_session.dir == folder


def test_concurrent_setters_do_not_rollback_a_newer_success(monkeypatch, prepared):
    api, _folder, _saved = prepared
    entered, release = threading.Event(), threading.Event()
    results = {}

    def save(settings):
        if settings.interview_knowledge_dir == "failing":
            entered.set()
            assert release.wait(2)
            raise OSError("Disk full")

    monkeypatch.setattr("gui.web_api.save", save)
    first = _Thread(target=lambda: results.update(first=api.set_interview_knowledge_dir("failing")))
    second = _Thread(target=lambda: results.update(second=api.set_interview_knowledge_dir("newer")))
    first.start()
    try:
        assert entered.wait(1)
        second.start()
    finally:
        release.set()
        first.join(3)
        if second.ident is not None:
            second.join(3)
    assert not first.is_alive() and not second.is_alive()
    assert results["first"]["ok"] is False and results["second"]["ok"] is True
    assert api.settings.interview_knowledge_dir == "newer"
