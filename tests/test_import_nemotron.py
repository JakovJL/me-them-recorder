"""Tests for importing audio while the Nemotron engine is selected.

A plain import replays the copied ``import_<ts>_me.<ext>`` file through the
offline decoder as one "me" stream and commits the ``final``/``offline``
transcript; ``with_diarization=True`` is refused before any copy or workspace
mutation with the locale-neutral ``error.nemotronNoDiarization`` payload. The
batch importer applies the same rule per file (a refusal isolates the file,
it never aborts the queue). ``decode_recording`` is mocked so the suite stays
runtime/model-free.
"""
from __future__ import annotations

import json as json_module
import queue
import threading

from conftest import ImmediateThread
from gui import web_api
from gui.web_api import WebApi
from settings import Settings
from transcribe.types import Segment


class _ImmediateKwargsThread:
    """``conftest.ImmediateThread``, but the batch driver is started with a
    ``kwargs={...}`` mapping that the shared helper drops — run it
    synchronously with those arguments intact."""

    def __init__(self, target=None, kwargs=None, **_extra):
        self.target = target
        self.kwargs = dict(kwargs or {})

    def start(self):
        self.target(**self.kwargs)


def _import_nemotron_api(monkeypatch, tmp_path):
    """WebApi for Nemotron imports: the import-flow guards of
    ``tests/test_web_api_import.py``'s ``_import_api`` plus the workspace
    fields ``_start_transcription``'s worker touches when the replay runs
    synchronously (``conftest.ImmediateThread``)."""
    api = WebApi.__new__(WebApi)
    api.settings = Settings(engine="nemotron", mode="call")
    api.session = None
    api._transcribing = False
    api._saving_recording = False
    api._transcription_state = "idle"
    api._transcription_cancel = None
    api._transcription_cancel_snapshot = None
    api._transcription_warning = ""
    api._has_transcript = False
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._live_question_history = []
    api._live_gen = 0
    api._groq_key = ""
    api._hf_key = ""
    api._openrouter_key = ""
    api._them_name = ""
    api._meeting_glossary = []
    api._meeting_speaker_names = {}
    api._meeting_title = ""
    api._meeting_template = None
    api._template_apply_undo = None
    api._transcript_content_dirty = False
    api._loaded_stem = None
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._last_with_diarization = True
    api._last_max_speakers = None
    api._last_segments = []
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._last_transcript_quality = ""
    api._last_transcription_method = ""
    api._last_transcription_model_id = ""
    api._last_transcription_language = ""
    api._last_remote_speakers_combined = False
    api._last_meeting_glossary = []
    api._update_tray_tooltip = lambda *_args: None
    api._auto_save_transcript = lambda put, **kwargs: True
    # Import points recordings/ at a temp directory so the test never writes
    # into the real project folder.
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})
    # Batch plumbing (transcribe_imported_batch / _run_batch_jobs).
    api._batch_lock = threading.Lock()
    api._batch_running = False
    api._batch_state = "idle"
    api._batch_jobs = []
    api._batch_current = None
    api._batch_cancel = threading.Event()
    return api


def _batch_ready(monkeypatch, tmp_path, api):
    """Redirect batch output writes and stub the batch-side collaborators."""
    out_path = tmp_path / "out"
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_path)
    api._emit_meeting_history = lambda: None
    api._apply_role_display_names = lambda segments, **kwargs: None
    # Nemotron replay readiness is the live streaming setup (never the Room
    # Whisper/pyannote stack the generic batch preflight checks).
    api._live_setup_snapshot = lambda validate=True: {
        "ready": True,
        "missing": [],
    }

    from output import save_transcription_metadata as real_save_transcription_metadata
    from output import write_both as real_write_both

    def fake_write_both(
        segments, stem, out_dir=None, wav_paths=None, delete_wav=False, *,
        draft=False,
    ):
        return real_write_both(
            segments, stem, out_dir=out_path,
            wav_paths=wav_paths, delete_wav=delete_wav, draft=draft,
        )

    def fake_save_transcription_metadata(stem, *args, out_dir=None, **kwargs):
        return real_save_transcription_metadata(
            stem, *args, out_dir=out_path, **kwargs,
        )

    monkeypatch.setattr("output.write_both", fake_write_both)
    monkeypatch.setattr(
        "output.save_transcription_metadata", fake_save_transcription_metadata
    )
    return out_path


def _patch_decode(monkeypatch, segments=None):
    """Mock the offline replay and record every decode call."""
    calls: list[dict] = []

    def fake_decode(
        paths, model_id, language, *, context_right=13, progress=None,
        cancel=None,
    ):
        calls.append(
            {
                "paths": {key: str(value) for key, value in paths.items()},
                "model_id": model_id,
                "language": language,
            }
        )
        if progress is not None:
            progress(0.5)
        return list(
            segments
            if segments is not None
            else [
                Segment(0.0, 2.0, "replay line one", speaker="me"),
                Segment(2.0, 4.0, "replay line two", speaker="me"),
            ]
        )

    monkeypatch.setattr("transcribe.offline.decode_recording", fake_decode)
    return calls


# -- single-file import ------------------------------------------------------


def test_import_nemotron_plain_replay(monkeypatch, tmp_path):
    """A plain Nemotron import replays the copied file as one "me" stream."""
    api = _import_nemotron_api(monkeypatch, tmp_path)
    src = tmp_path / "source" / "meeting.wav"
    src.parent.mkdir()
    src.write_bytes(b"RIFFxxxxWAVEfmt ")
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine) or type(
            "Probe", (), {"ok": True, "reason": ""}
        )(),
    )
    token_calls = []
    monkeypatch.setattr(
        "credentials.activate_tokens", lambda *args: token_calls.append(args)
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is True
    copied = list(tmp_path.glob("import_*_me.wav"))
    assert len(copied) == 1
    # The replay decoded exactly the copied import file as one "me" stream.
    assert len(decode_calls) == 1
    assert decode_calls[0]["paths"] == {"me": str(copied[0])}
    assert decode_calls[0]["model_id"] == api.settings.live_streaming_model
    # The replay binds no cloud credentials and runs no cloud probe.
    assert probe_calls == []
    assert token_calls == []
    # The committed transcript is the offline final: plain "me" only.
    assert api._last_transcript_quality == "final"
    assert api._last_transcription_method == "offline"
    assert api._last_transcript_is_draft is False
    assert api._last_stem.startswith("import_")
    assert [segment.speaker for segment in api._last_segments] == ["me", "me"]
    # Task 6 review pointer: a Nemotron final keeps with_diarization=True so
    # it is never routed into a diarizing local re-transcribe by accident.
    assert api._last_with_diarization is True
    assert api._transcription_state == "ready"


def test_import_nemotron_refuses_diarization(monkeypatch, tmp_path):
    """with_diarization=True is refused before any copy or transcription."""
    api = _import_nemotron_api(monkeypatch, tmp_path)
    src = tmp_path / "meeting.wav"
    src.write_bytes(b"RIFFxxxxWAVEfmt ")
    decode_calls = _patch_decode(monkeypatch)
    start_calls = []
    api._start_transcription = (
        lambda *args, **kwargs: start_calls.append((args, kwargs)) or True
    )

    result = api.transcribe_imported_file(str(src), with_diarization=True)

    assert result == {
        "ok": False,
        "error": {"key": "error.nemotronNoDiarization", "params": {}},
    }
    # Refused before the copy: no orphaned import file, no replay, no start.
    assert not list(tmp_path.glob("import_*_me.wav"))
    assert decode_calls == []
    assert start_calls == []
    # The previous workspace is untouched.
    assert api._last_stem == ""
    assert api._last_wavs == {}
    assert api._transcribing is False


# -- batch import ------------------------------------------------------------


def test_import_nemotron_batch_replays_each_file(monkeypatch, tmp_path):
    """A plain Nemotron batch replays every copied file and saves plain text."""
    api = _import_nemotron_api(monkeypatch, tmp_path)
    out_path = _batch_ready(monkeypatch, tmp_path, api)
    decode_calls = _patch_decode(monkeypatch)
    monkeypatch.setattr(web_api.threading, "Thread", _ImmediateKwargsThread)
    src = tmp_path / "notes.wav"
    src.write_bytes(b"RIFF")

    result = api.transcribe_imported_batch([str(src)], with_diarization=False)

    assert result["ok"] is True
    snapshot = api._batch_snapshot()
    assert snapshot["state"] == "ready"
    assert snapshot["done"] == 1
    assert snapshot["failed"] == 0
    copied = tmp_path / "notes_me.wav"
    assert copied.exists()
    # The replay decoded the copied batch file as one "me" stream.
    assert len(decode_calls) == 1
    assert decode_calls[0]["paths"] == {"me": str(copied)}
    # The saved meeting is plain text on the "me" speaker only.
    saved = json_module.loads(
        (out_path / "notes.json").read_text(encoding="utf-8")
    )
    assert [item["speaker"] for item in saved] == ["me", "me"]
    # The batch writes a provenance sidecar for Nemotron too: the offline
    # final, with the frozen model/language and room mode (BUG-012).
    meta = json_module.loads(
        (out_path / "notes.meta.json").read_text(encoding="utf-8")
    )
    assert meta["transcription"]["engine"] == "nemotron"
    assert meta["transcription"]["quality"] == "final"
    assert meta["transcription"]["method"] == "offline"
    assert meta["transcription"]["model_id"] == api.settings.live_streaming_model
    assert meta["transcription"]["language"] == api.settings.language
    assert meta["mode"] == "room"
    assert meta["saved_at"]


def test_import_nemotron_batch_refuses_diarization_per_file(monkeypatch, tmp_path):
    """with_diarization=True marks each file failed with the refusal payload;
    the refusal is isolated, so the queue still drains to "ready"."""
    api = _import_nemotron_api(monkeypatch, tmp_path)
    out_path = _batch_ready(monkeypatch, tmp_path, api)
    decode_calls = _patch_decode(monkeypatch)
    monkeypatch.setattr(web_api.threading, "Thread", _ImmediateKwargsThread)
    srcs = [tmp_path / "a.wav", tmp_path / "b.wav"]
    for src in srcs:
        src.write_bytes(b"RIFF")

    result = api.transcribe_imported_batch(
        [str(src) for src in srcs], with_diarization=True,
    )

    assert result["ok"] is True
    snapshot = api._batch_snapshot()
    assert snapshot["state"] == "ready"
    assert snapshot["failed"] == 2
    assert snapshot["done"] == 0
    for job in snapshot["jobs"]:
        assert job["status"] == "failed"
        assert job["error"]["key"] == "error.nemotronNoDiarization"
    # No replay ran, nothing was saved, and the refused copies were cleaned
    # up (the batch queue has no per-file retry).
    assert decode_calls == []
    assert not (out_path / "a.json").exists()
    assert not (out_path / "a.meta.json").exists()
    assert not (tmp_path / "a_me.wav").exists()
    assert not (tmp_path / "b_me.wav").exists()
    assert api._batch_running is False
