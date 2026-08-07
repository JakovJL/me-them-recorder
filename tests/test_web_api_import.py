"""Tests for the "transcribe a chosen audio file" import flow (Stage 2 import).

Covers the relaxed model check (``with_diarization=False`` skips the Room-only
pyannote/GPU requirements), the native file picker bridge method, and the
importer that copies the source into ``recordings/`` and starts transcription.
"""
import queue
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from gui import web_api
from gui.web_api import WebApi


def _import_api(monkeypatch, tmp_path):
    """Build a minimal WebApi with the fields the import flow touches."""
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(engine="groq", mode="call")
    api.session = None
    api._transcribing = False
    api._saving_recording = False
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._them_name = ""
    api._meeting_glossary = []
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._last_with_diarization = True
    api._last_max_speakers = None
    api._transcription_warning = ""
    # Recording import points the importer at a temp directory so the test does
    # not write into the real project recordings folder.
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})
    return api


# ---------------------------------------------------------------------------
# _check_required_models_ready(with_diarization=...)
# ---------------------------------------------------------------------------


def test_room_without_diarization_skips_pyannote_and_gpu(monkeypatch):
    """A no-split Room import must not require pyannote or a GPU.

    Groq/Call setups (no local models, CPU-only runtime) must still be able to
    transcribe a single imported file as plain text.
    """
    api = WebApi.__new__(WebApi)
    api.settings = SimpleNamespace(engine="groq", mode="room", whisper_model="medium")
    api._transcribing = False
    api._room_blocked_by_device = lambda: True
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: False)

    error = api._check_required_models_ready(mode_key="room", with_diarization=False)

    assert error is None


def test_room_with_diarization_still_requires_pyannote(monkeypatch):
    api = WebApi.__new__(WebApi)
    api.settings = SimpleNamespace(engine="groq", mode="room", whisper_model="medium")
    api._room_blocked_by_device = lambda: False
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: False)

    error = api._check_required_models_ready(mode_key="room", with_diarization=True)

    assert error is not None
    assert error["key"] == "error.localModelNotDownloaded"


def test_room_without_diarization_still_requires_whisper_for_local(monkeypatch):
    """Local engine still needs its Whisper model even without diarization."""
    api = WebApi.__new__(WebApi)
    api.settings = SimpleNamespace(engine="local", mode="room", whisper_model="medium")
    api._room_blocked_by_device = lambda: True
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda size, cache: False)
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: False)

    error = api._check_required_models_ready(mode_key="room", with_diarization=False)

    assert error is not None
    assert error["key"] == "error.localModelNotDownloaded"


# ---------------------------------------------------------------------------
# pick_audio_file
# ---------------------------------------------------------------------------


def test_pick_audio_file_returns_cancelled_when_dialog_returns_none(monkeypatch):
    api = _import_api(monkeypatch, None)
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: None,
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])

    result = api.pick_audio_file()

    assert result["ok"] is True
    assert result["cancelled"] is True
    assert result["path"] == ""


def test_pick_audio_file_reports_diarization_available(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._room_blocked_by_device = lambda: False
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: ["/tmp/clip.wav"],
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)

    result = api.pick_audio_file()

    assert result["ok"] is True
    assert result["cancelled"] is False
    assert Path(result["path"]).name == "clip.wav"
    assert result["name"] == "clip.wav"
    assert result["diarization_available"] is True


def test_pick_audio_file_reports_diarization_unavailable_without_pyannote(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._room_blocked_by_device = lambda: False
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: ["/tmp/clip.mp3"],
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: False)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)

    result = api.pick_audio_file()

    assert result["diarization_available"] is False


def test_pick_audio_file_refuses_while_transcribing(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._transcribing = True

    result = api.pick_audio_file()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.waitTranscription"


# ---------------------------------------------------------------------------
# transcribe_imported_file
# ---------------------------------------------------------------------------


def test_transcribe_imported_file_copies_and_starts(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "source" / "clip.wav"
    src.parent.mkdir()
    src.write_bytes(b"RIFFxxxxWAVEfmt ")

    captured = {}

    def fake_start(wavs, stem, mode_key=None, with_diarization=True, **kw):
        captured["wavs"] = dict(wavs)
        captured["stem"] = stem
        captured["mode_key"] = mode_key
        captured["with_diarization"] = with_diarization
        captured["max_speakers"] = kw.get("max_speakers")
        return True

    api._start_transcription = fake_start

    result = api.transcribe_imported_file(
        str(src), with_diarization=False, max_speakers=3
    )

    assert result["ok"] is True
    # The source was copied into recordings/ with an import_<ts>_me.wav stem.
    copied = list(tmp_path.glob("import_*_me.wav"))
    assert len(copied) == 1
    assert copied[0].read_bytes() == src.read_bytes()
    assert captured["wavs"] == {"me": str(copied[0])}
    assert captured["stem"].startswith("import_")
    assert captured["mode_key"] == "room"
    assert captured["with_diarization"] is False
    assert captured["max_speakers"] is None
    # The in-session flag and last-mode are tracked for consistent retry.
    assert api._last_mode == "room"
    assert api._last_with_diarization is False
    assert api._last_stem == captured["stem"]


def test_transcribe_imported_file_passes_diarization_flag_when_split(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "clip.flac"
    src.write_bytes(b"fLaC")
    captured = {}
    api._start_transcription = lambda wavs, stem, mode_key=None, with_diarization=True, **kw: (
        captured.update(
            with_diarization=with_diarization,
            max_speakers=kw.get("max_speakers"),
        ) or True
    )

    api.transcribe_imported_file(
        str(src), with_diarization=True, max_speakers=2
    )

    assert captured["with_diarization"] is True
    assert captured["max_speakers"] == 2
    assert api._last_with_diarization is True
    assert api._last_max_speakers == 2


def test_transcribe_imported_file_rejects_missing_path(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)

    result = api.transcribe_imported_file(str(tmp_path / "nope.wav"), with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.importMissingFile"


def test_transcribe_imported_file_rejects_unsupported_format(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "notes.txt"
    src.write_bytes(b"hello")

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.importUnsupportedFormat"


def test_transcribe_imported_file_refuses_while_transcribing(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "clip.wav"
    src.write_bytes(b"RIFF")
    api._transcribing = True

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.waitTranscription"


def test_transcribe_imported_file_emits_has_wav_and_meeting_context(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "clip.ogg"
    src.write_bytes(b"OggS")
    api._start_transcription = lambda *a, **k: True
    api._them_name = "Guest"
    api._meeting_glossary = ["Project Atlas"]

    api.transcribe_imported_file(str(src), with_diarization=False)

    events = api.poll()
    kinds = {e["kind"] for e in events}
    assert "has_wav" in kinds
    assert "meeting_context" in kinds
    assert "storage" in kinds
    context = next(e["payload"] for e in events if e["kind"] == "meeting_context")
    assert context == {
        "meeting_glossary": ["Project Atlas"],
        "them_name": "Guest",
    }


def test_transcribe_imported_file_restores_prior_state_when_start_fails(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    # Simulate a prior retryable recording the import must not clobber.
    api._last_wavs = {"me": str(tmp_path / "prev_me.wav")}
    api._last_stem = "prev"
    api._last_mode = "room"
    api._last_with_diarization = True
    src = tmp_path / "clip.wav"
    src.write_bytes(b"RIFF")
    api._start_transcription = lambda *a, **k: False

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is False
    # The prior retryable source and identity are restored.
    assert api._last_wavs == {"me": str(tmp_path / "prev_me.wav")}
    assert api._last_stem == "prev"
    assert api._last_mode == "room"
    assert api._last_with_diarization is True
    # The orphaned import copy is removed from recordings/.
    assert not list(tmp_path.glob("import_*_me.wav"))
    # has_wav reflects the restored (truthy) prior state, not the import.
    events = api.poll()
    has_wav_events = [e for e in events if e["kind"] == "has_wav"]
    assert has_wav_events and has_wav_events[-1]["payload"] is True


def test_transcribe_imported_file_unlinks_partial_copy_when_copy_fails(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "clip.wav"
    src.write_bytes(b"RIFF")

    def fake_copyfile(s, d, *, follow_symlinks=True):
        # Simulate a mid-copy failure: write a partial file then raise.
        Path(d).write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(web_api.shutil, "copyfile", fake_copyfile)

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.importCopyFailed"
    # No truncated import file is left behind for a retry or scan to pick up.
    assert not list(tmp_path.glob("import_*_me.wav"))


def test_transcribe_imported_file_does_not_bump_gen_on_synchronous_start_failure(
    monkeypatch, tmp_path
):
    """A synchronous ``_start_transcription`` refusal must not bump ``_gen``.

    The generation guard is owned by ``_begin_transcription`` (called inside
    ``_start_transcription``), which bumps atomically only when it actually
    starts a worker. A preemptive bump here would double-increment the worker's
    generation for a following transcription and silently drop its final commit.
    """
    api = _import_api(monkeypatch, tmp_path)
    src = tmp_path / "clip.wav"
    src.write_bytes(b"RIFF")
    api._gen = 7
    api._content_gen = 3
    api._start_transcription = lambda *a, **k: False

    result = api.transcribe_imported_file(str(src), with_diarization=False)

    assert result["ok"] is False
    assert api._gen == 7
    assert api._content_gen == 3
