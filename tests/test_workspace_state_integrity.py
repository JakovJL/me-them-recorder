"""BUG-002 family regressions: workspace state around delete/cancel/startup.

The register entry (plans_bugs.md, 2026-10-15): after cancelling a
transcription the right sidebar could act on a deleted or foreign meeting -
stale ``_last_stem``/``_last_wavs`` kept the "Transcribe" button and the
audio player alive for a meeting whose output files no longer existed, the
cancel restore published ``_transcribing=False`` before restoring the
workspace fields, and the startup restore attached the newest wav even when
no transcript had ever been saved.
"""
from __future__ import annotations

import os
import queue
import threading

from gui.web_api import WebApi
from settings import Settings
from transcribe.types import Segment


def _workspace_api(**overrides):
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._meeting_title = ""
    api._them_name = ""
    api._meeting_glossary = []
    api._last_segments = [Segment(0, 1, "hi", speaker="me")]
    api._last_segments_raw = []
    api._last_wavs = {"me": "gone_meeting_me.wav"}
    api._last_stem = "bug002_current"
    api._last_mode = "call"
    api._loaded_stem = "bug002_current"
    api._last_transcript_is_draft = False
    api._transcript_content_dirty = False
    api._transcribing = False
    api._transcription_state = "ready"
    api._has_transcript = True
    api._question_history = []
    api._meeting_speaker_names = {}
    api._apply_role_display_names = lambda segments, preserve_existing=True: None
    api._emit_meeting_history = lambda: None
    api._update_tray_tooltip = lambda *_args: None
    for key, value in overrides.items():
        setattr(api, key, value)
    return api


def test_delete_current_meeting_detaches_workspace(isolated_output_dir):
    """BUG-002a: deleting the open meeting kills its audio and buttons."""
    import gui.web_api as web_api

    api = _workspace_api()
    api._configuration_locked = lambda **_kwargs: False
    api._interview_discard_for_deleted = lambda stem: None
    (isolated_output_dir / "bug002_current.json").write_text(
        "[]", encoding="utf-8"
    )

    result = api.delete_meeting("bug002_current")

    assert result["ok"] is True
    assert api._last_stem == ""
    assert api._last_wavs == {}
    assert api._last_mode == ""
    assert api._loaded_stem is None
    events = api.poll()
    assert any(
        event["kind"] == "has_wav" and event["payload"] is False
        for event in events
    )
    # The resurrect path is gone: no wavs, no retry; the player has no
    # tracks to serve for the deleted meeting.
    assert api.transcribe_last()["ok"] is False
    assert api.get_meeting_audio()["tracks"] == []
    assert not (isolated_output_dir / "bug002_current.json").exists()
    assert web_api is not None


def test_cancel_applies_snapshot_under_the_publish_lock(monkeypatch):
    """BUG-002b: the restore and the ``_transcribing=False`` share one lock.

    The old flow released the state lock between publishing the flag and
    restoring the ``_last_*`` fields, so a sidebar action on another bridge
    thread could mix one pass's segments with another's stem/wavs. The
    probe proves the field restore now runs inside cancel's critical
    section: a non-blocking acquire of the shared lock must fail there.
    """
    api = _workspace_api()
    api._transcribing = True
    api._transcription_cancel = threading.Event()
    api._transcription_cancel_snapshot = {
        "segments": [Segment(0, 5, "старый текст", speaker="me")],
        "stem": "bug002_restore",
        "loaded_stem": None,
        "wavs": {"me": "source.wav"},
        "mode": "room",
        "has_transcript": True,
    }

    probe = {}
    original_apply = WebApi._apply_transcription_snapshot

    def probing_apply(self, snapshot):
        probe["lock_was_free"] = self._transcribe_state_lock.acquire(
            blocking=False
        )
        if probe["lock_was_free"]:
            self._transcribe_state_lock.release()
        return original_apply(self, snapshot)

    monkeypatch.setattr(
        WebApi, "_apply_transcription_snapshot", probing_apply
    )

    assert api.cancel_transcription() == {"ok": True, "cancelled": True}

    assert probe["lock_was_free"] is False
    assert api._transcribing is False
    assert api._last_stem == "bug002_restore"
    assert api._last_segments[0].text == "старый текст"


def test_startup_restore_skips_recordings_without_transcript(
    monkeypatch, tmp_path, isolated_output_dir,
):
    """BUG-002c: only a recording with a saved transcript comes back."""
    import gui.web_api as web_api

    recordings = tmp_path / "recordings"
    recordings.mkdir()
    orphan = recordings / "bug002_orphan_me.wav"
    orphan.write_bytes(b"x" * 10)
    saved = recordings / "bug002_saved_me.wav"
    saved.write_bytes(b"x" * 10)
    # The orphan is the NEWEST recording - the pre-fix rule picked it.
    os.utime(orphan, None)
    os.utime(saved, (1000000000, 1000000000))
    (isolated_output_dir / "bug002_saved.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", recordings)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", isolated_output_dir)

    api = _workspace_api(_last_stem="", _last_wavs={}, _last_mode="")
    api._restore_last_recording()

    assert api._last_stem == "bug002_saved"
    assert api._last_wavs["me"].endswith("bug002_saved_me.wav")

    # Nothing restorable: the workspace stays empty instead of attaching
    # foreign audio.
    (isolated_output_dir / "bug002_saved.json").unlink()
    api = _workspace_api(_last_stem="", _last_wavs={}, _last_mode="")
    api._restore_last_recording()
    assert api._last_stem == ""
    assert api._last_wavs == {}


def test_save_outputs_refuses_empty_stem(isolated_output_dir):
    """BUG-002: no result may be persisted under a made-up stem."""
    api = _workspace_api(_last_stem="")

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is False
    assert not (isolated_output_dir / "meeting.json").exists()
    assert not (isolated_output_dir / "meeting.meta.json").exists()


def test_auto_save_paths_refuse_empty_stem(isolated_output_dir):
    """BUG-002: drafts and final auto-saves refuse a stemless workspace."""
    api = _workspace_api(_last_stem="")

    api._auto_save_draft(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem=None,
    )
    assert api._auto_save_transcript(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem=None,
    ) is False

    assert not (isolated_output_dir / "meeting.json").exists()
    assert not (isolated_output_dir / "meeting.txt").exists()
    assert not (isolated_output_dir / "meeting.meta.json").exists()
