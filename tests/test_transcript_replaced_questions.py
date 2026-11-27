"""BUG-094: a pass that replaces the transcript text drops the saved Q&A.

Owner decision 2026-11-27: summary and questions asked about the old text are
cleared after a successful Improve / Transcribe again, on screen and on disk.
A glossary apply only respells terms and keeps them (BUG-011).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from transcribe.types import Segment
from test_web_api_transcription_cancel import DeferredThread, _api


def _write_sidecars(out_dir, stem: str) -> None:
    for suffix in (".analysis.json", ".summary.md", ".export.md"):
        (out_dir / f"{stem}{suffix}").write_text("old", encoding="utf-8")
    (out_dir / f"{stem}.qa.json").write_text(
        json.dumps({"version": 1, "entries": [{"question": "Q", "answer": {}}]}),
        encoding="utf-8",
    )


def test_replaced_text_cleanup_drops_saved_questions(monkeypatch, isolated_output_dir):
    api = _api()
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", isolated_output_dir)
    _write_sidecars(isolated_output_dir, "meeting")
    api._transcript_content_dirty = True
    api._transcript_replaced = True

    api._delete_stale_analysis_after_write("meeting")

    assert not (isolated_output_dir / "meeting.qa.json").exists()
    assert not (isolated_output_dir / "meeting.summary.md").exists()
    assert api._transcript_content_dirty is False
    assert api._transcript_replaced is False


def test_edited_text_cleanup_keeps_saved_questions(monkeypatch, isolated_output_dir):
    """A glossary edit marks the content dirty but keeps the question thread."""
    api = _api()
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", isolated_output_dir)
    _write_sidecars(isolated_output_dir, "meeting")
    api._transcript_content_dirty = True
    api._transcript_replaced = False

    api._delete_stale_analysis_after_write("meeting")

    assert (isolated_output_dir / "meeting.qa.json").exists()
    assert not (isolated_output_dir / "meeting.summary.md").exists()


def _pass_api(monkeypatch, tmp_path):
    import credentials
    import gui.web_api as web_api
    import transcribe.fallback as fallback
    from transcribe import pipeline

    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_transcript_quality = "quick"
    DeferredThread.instances = []
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(credentials, "activate_tokens", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        fallback, "probe_cloud", lambda _engine: SimpleNamespace(ok=True, reason="")
    )
    monkeypatch.setattr(
        pipeline,
        "transcribe_room",
        lambda *args, **kwargs: [Segment(0, 2, "новый текст", speaker="speaker_1")],
    )
    return api


def _start_improve(monkeypatch, tmp_path):
    api = _pass_api(monkeypatch, tmp_path)
    assert api.improve_transcript(glossary_mode="none", with_diarization=False) == {
        "ok": True
    }
    return api


def test_successful_improve_autosave_drops_saved_questions(
    monkeypatch, tmp_path, isolated_output_dir
):
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", isolated_output_dir)
    _write_sidecars(isolated_output_dir, "meeting")
    api = _start_improve(monkeypatch, tmp_path)
    api.settings.auto_save_transcript = True
    api._transcript_content_dirty = False

    DeferredThread.instances[0].target()

    assert [s.text for s in api._last_segments] == ["новый текст"]
    assert (isolated_output_dir / "meeting.json").exists()
    assert not (isolated_output_dir / "meeting.qa.json").exists()
    assert not (isolated_output_dir / "meeting.summary.md").exists()
    assert api._question_history == []
    assert api._transcript_replaced is False


def test_transcribe_again_without_autosave_drops_questions_on_manual_save(
    monkeypatch, tmp_path, isolated_output_dir
):
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", isolated_output_dir)
    _write_sidecars(isolated_output_dir, "meeting")
    api = _pass_api(monkeypatch, tmp_path)
    api.settings.auto_save_transcript = False
    api._transcript_content_dirty = False
    assert api.transcribe_last()["ok"] is True

    DeferredThread.instances[0].target()

    assert [s.text for s in api._last_segments] == ["новый текст"]

    # Nothing written yet: the old text and its thread stay consistent on disk.
    assert (isolated_output_dir / "meeting.qa.json").exists()
    assert api._transcript_replaced is True
    # A question asked on the new text survives the manual save.
    api._question_history = [{"question": "new", "answer": {"answer": "A"}}]

    assert api.save_outputs(False)["ok"] is True

    saved = json.loads((isolated_output_dir / "meeting.qa.json").read_text("utf-8"))
    assert [e["question"] for e in saved["entries"]] == ["new"]
    assert api._transcript_replaced is False


def test_cancelled_improve_keeps_questions(monkeypatch, tmp_path, isolated_output_dir):
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", isolated_output_dir)
    _write_sidecars(isolated_output_dir, "meeting")
    api = _start_improve(monkeypatch, tmp_path)

    assert api.cancel_transcription() == {"ok": True, "cancelled": True}
    DeferredThread.instances[0].target()  # late worker is stale

    assert api._transcript_replaced is False
    assert api._question_history[0]["question"] == "Q"
    assert (isolated_output_dir / "meeting.qa.json").exists()


def _stub_start(api):
    calls = []
    api._start_transcription = lambda *args, **kwargs: calls.append(kwargs) or True
    return calls


def test_transcribe_again_over_final_text_invalidates(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    calls = _stub_start(api)

    assert api.transcribe_last()["ok"] is True
    assert calls[0]["invalidate_saved_analysis"] is True


def test_retry_over_draft_keeps_saved_results(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_transcript_is_draft = True
    calls = _stub_start(api)

    assert api.transcribe_last()["ok"] is True
    assert calls[0]["invalidate_saved_analysis"] is False


def test_transcribe_without_text_keeps_saved_results(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_segments = []
    calls = _stub_start(api)

    assert api.transcribe_last()["ok"] is True
    assert calls[0]["invalidate_saved_analysis"] is False
