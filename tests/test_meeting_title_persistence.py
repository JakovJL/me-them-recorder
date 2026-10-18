"""BUG-001 family regressions: meeting-title persistence around commits.

The register entry (plans_bugs.md, 2026-10-14): after a recording was
committed the workspace kept ``loaded: false``, so a title typed on the
finished result answered ``ok`` but only ever reached the RAM pending
buffer - the saved meeting never got it, and the orphaned value leaked
into the *next* recording's meta. The commit paths now mark the saved
meeting as the open workspace and consume the pending title atomically.
"""
from __future__ import annotations

import queue
import threading

from gui.web_api import WebApi
from settings import Settings
from transcribe.types import Segment


def _title_api(**overrides):
    """Bare bridge harness with the title lifecycle wired up."""
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._meeting_title = ""
    api._them_name = ""
    api._meeting_glossary = []
    api._meeting_template = None
    api._last_wavs = {}
    api._last_stem = ""
    api._loaded_stem = None
    api._transcribing = False
    api._question_history = []
    api._apply_role_display_names = lambda segments, preserve_existing=True: None
    api._emit_meeting_history = lambda: None
    for key, value in overrides.items():
        setattr(api, key, value)
    return api


def _commit_quick(api, stem, segments=None):
    return api._commit_quick_transcript(
        list(
            segments if segments is not None
            else [Segment(0, 1, "hi", speaker="me")]
        ),
        stem,
        {},
        method="streaming",
        model_id="model",
        mode_key="call",
        engine="nemotron",
    )


def _context_events(api):
    return [
        event["payload"] for event in api.poll()
        if event["kind"] == "meeting_context"
    ]


def test_history_rename_refreshes_open_meeting_context(isolated_output_dir):
    from output import load_meeting_title, save_meeting_title

    api = _title_api(_last_stem="open", _loaded_stem="open")
    save_meeting_title("open", "Old title", out_dir=isolated_output_dir)
    assert api.rename_meeting("open", "  New title  ") == {
        "ok": True, "title": "New title"
    }
    assert _context_events(api)[-1]["meeting_title"] == "New title"
    assert load_meeting_title("open", out_dir=isolated_output_dir) == "New title"
    assert api._meeting_title == ""


def test_history_rename_does_not_replace_another_workspace_or_pending_title(
    isolated_output_dir,
):
    api = _title_api(
        _last_stem="open", _loaded_stem="open", _meeting_title="Pending"
    )
    assert api.rename_meeting("other", "Other title")["ok"] is True
    assert _context_events(api) == []
    assert api._meeting_title == "Pending"


def test_history_rename_failure_keeps_current_context(monkeypatch):
    api = _title_api(_last_stem="open", _loaded_stem="open")

    def fail(*args, **kwargs):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr("output.save_meeting_title", fail)
    assert api.rename_meeting("open", "New title")["ok"] is False
    assert _context_events(api) == []


def test_title_typed_after_quick_commit_persists_and_does_not_leak(
    isolated_output_dir,
):
    """The register's exact repro: name the finished result after Stop."""
    from output import load_meeting_title

    api = _title_api()
    assert _commit_quick(api, "bug001_meeting_a") is True

    result = api.set_meeting_title("Моя встреча 14 окт")

    assert result["ok"] is True
    assert api._loaded_stem == "bug001_meeting_a"
    assert load_meeting_title(
        "bug001_meeting_a", out_dir=isolated_output_dir
    ) == "Моя встреча 14 окт"
    assert api._meeting_title == ""

    _commit_quick(api, "bug001_meeting_b")
    assert load_meeting_title(
        "bug001_meeting_b", out_dir=isolated_output_dir
    ) == ""
    contexts = _context_events(api)
    assert contexts
    assert contexts[-1]["loaded"] is True


def test_title_set_during_transcription_consumed_by_final_autosave(
    isolated_output_dir,
):
    """A name typed while the final pass runs is persisted by its auto-save."""
    from output import load_meeting_title

    api = _title_api(_last_stem="bug001_final")
    api._transcribing = True
    assert api.set_meeting_title("Ночное ревью")["ok"] is True
    assert api._meeting_title == "Ночное ревью"  # pending, not lost
    api._transcribing = False

    ok = api._auto_save_transcript(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="bug001_final",
    )

    assert ok is True
    assert load_meeting_title(
        "bug001_final", out_dir=isolated_output_dir
    ) == "Ночное ревью"
    assert api._meeting_title == ""
    assert api._loaded_stem == "bug001_final"


def test_cancel_restore_of_loaded_meeting_emits_disk_title(isolated_output_dir):
    """BUG-001a: a restored loaded meeting must push its persisted values.

    The pre-fix restore pushed the RAM buffer (empty, because load_meeting
    clears it) with ``loaded: true``; the sidebar echoed it back and
    ``save_meeting_title("")`` deleted the stored title key.
    """
    from output import load_meeting_title, save_meeting_title

    api = _title_api()
    save_meeting_title(
        "bug001_loaded", "Хорошее имя", out_dir=isolated_output_dir
    )
    snapshot = {
        "segments": [
            Segment(0, 1, "hi", speaker="them", speaker_name="Carol")
        ],
        "stem": "bug001_loaded",
        "loaded_stem": "bug001_loaded",
        "meeting_title": "",  # RAM buffer of a loaded meeting is empty
        "them_name": "",
        "wavs": {"me": "x.wav"},
        "mode": "call",
        "has_transcript": True,
    }

    api._restore_transcription_snapshot(snapshot)

    contexts = _context_events(api)
    assert contexts
    assert contexts[-1]["loaded"] is True
    assert contexts[-1]["meeting_title"] == "Хорошее имя"
    assert contexts[-1]["them_name"] == "Carol"
    # And nothing erased the stored value.
    assert load_meeting_title(
        "bug001_loaded", out_dir=isolated_output_dir
    ) == "Хорошее имя"


def test_cancel_restore_flushes_title_typed_during_retranscription(
    isolated_output_dir,
):
    """A pending name typed during a re-transcription belongs to that meeting.

    Real sequence (F2): while the pass runs the workspace is transcribing,
    so the setter can only buffer the name in RAM; the cancel restore must
    capture that live value BEFORE the snapshot overwrites the buffer.
    """
    from output import load_meeting_title

    api = _title_api()
    api._transcribing = True
    assert api.set_meeting_title("Набрано при ретранскрибации")["ok"] is True
    assert api._meeting_title == "Набрано при ретранскрибации"
    api._transcribing = False
    snapshot = {
        "segments": [Segment(0, 1, "hi", speaker="me")],
        "stem": "bug002_flush",
        "loaded_stem": "bug002_flush",
        "meeting_title": "",  # RAM buffer of a loaded meeting at pass start
        "wavs": {},
        "mode": "call",
        "has_transcript": True,
    }

    api._restore_transcription_snapshot(snapshot)

    assert load_meeting_title(
        "bug002_flush", out_dir=isolated_output_dir
    ) == "Набрано при ретранскрибации"
    assert api._meeting_title == ""
    contexts = _context_events(api)
    assert contexts[-1]["meeting_title"] == "Набрано при ретранскрибации"


def test_final_autosave_takes_title_inside_the_write_lock(
    monkeypatch, isolated_output_dir,
):
    """F5: a generation bump between the write and the take cannot strand
    the typed name — the take runs in the same lock section as the write."""
    import gui.web_api as web_api
    from output import load_meeting_title
    from output import write_both as real_write_both
    from settings import Settings
    from transcribe.types import Segment

    api = _title_api(
        _meeting_title="Финальное имя",
        _last_stem="bug001_f5",
    )
    api.settings = Settings()
    monkeypatch.setattr(web_api, "OUTPUT_DIR", isolated_output_dir)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})

    def bumping_write_both(segments, stem, _out_dir=None, wav_paths=None, delete_wav=False, *, draft=False):
        # A cancel lands mid-write: it bumps the generation the autosave
        # was validated against.
        with api._gen_lock:
            api._gen += 1
        return real_write_both(
            segments, stem, out_dir=isolated_output_dir,
            wav_paths=wav_paths, delete_wav=delete_wav, draft=draft,
        )

    monkeypatch.setattr("output.write_both", bumping_write_both)

    ok = api._auto_save_transcript(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="bug001_f5",
        generation=api._gen,
    )

    assert ok is True
    assert load_meeting_title(
        "bug001_f5", out_dir=isolated_output_dir
    ) == "Финальное имя"
    assert api._meeting_title == ""
    assert api._loaded_stem == "bug001_f5"


def test_manual_save_emits_disk_values_for_loaded_meeting(
    isolated_output_dir,
):
    """F3: after a manual Save of an open saved meeting the meeting_context
    push carries the persisted title / segment them name, not the (empty)
    RAM buffers — the sidebar field must not blank."""
    from output import load_meeting_title, save_meeting_title

    api = _title_api(
        _last_stem="bug001_f3",
        _loaded_stem="bug001_f3",
        _last_segments=[
            Segment(0, 1, "hi", speaker="them", speaker_name="Carol")
        ],
    )
    save_meeting_title("bug001_f3", "Сохранённое имя", out_dir=isolated_output_dir)

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is True
    assert load_meeting_title(
        "bug001_f3", out_dir=isolated_output_dir
    ) == "Сохранённое имя"
    contexts = _context_events(api)
    assert contexts
    assert contexts[-1]["loaded"] is True
    assert contexts[-1]["meeting_title"] == "Сохранённое имя"
    assert contexts[-1]["them_name"] == "Carol"


def test_draft_autosave_keeps_pending_title(isolated_output_dir):
    """BUG-001c: a draft written after a failed final pass keeps the name."""
    from output import load_meeting_title

    api = _title_api(
        _meeting_title="Черновое имя",
        _last_stem="bug001_draft",
    )

    api._auto_save_draft(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="bug001_draft",
    )

    assert load_meeting_title(
        "bug001_draft", out_dir=isolated_output_dir
    ) == "Черновое имя"
    # Peeked, not consumed: a later successful final pass still owns the
    # authoritative write.
    assert api._meeting_title == "Черновое имя"


def test_manual_save_consumes_pending_title_and_marks_loaded(
    isolated_output_dir,
):
    from output import load_meeting_title

    api = _title_api(
        _meeting_title="Ручное сохранение",
        _last_stem="bug001_manual",
    )
    api._last_segments = [Segment(0, 1, "hi", speaker="me")]

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is True
    assert load_meeting_title(
        "bug001_manual", out_dir=isolated_output_dir
    ) == "Ручное сохранение"
    assert api._meeting_title == ""
    assert api._loaded_stem == "bug001_manual"


def test_prepare_close_flushes_pending_title(isolated_output_dir, monkeypatch):
    """A typed name must not die with the process (BUG-001, edge flows)."""
    import gui.web_api as web_api
    from output import load_meeting_title

    api = _title_api(
        _meeting_title="Название перед выходом",
        _last_stem="bug001_close",
    )
    api._closing = False
    api._interview_handle_prepare_close = lambda: True
    api._local_setup_cancel = threading.Event()
    api._batch_cancel = None
    api._analysis_cancel = threading.Event()
    api._question_cancel = threading.Event()
    api._choice_info = lambda kind, label=None: None
    api._current_device_label = lambda kind: ""
    api._persist_settings = lambda: None
    monkeypatch.setattr(web_api, "device_identity", lambda choice: None)

    assert api.prepare_close() is True

    assert load_meeting_title(
        "bug001_close", out_dir=isolated_output_dir
    ) == "Название перед выходом"
    assert api._meeting_title == ""
