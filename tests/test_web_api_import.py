"""Tests for the "transcribe a chosen audio file" import flow (Stage 2 import).

Covers the relaxed model check (``with_diarization=False`` skips the Room-only
pyannote/GPU requirements), the native file picker bridge method, the
importer that copies the source into ``recordings/`` and starts transcription,
and the multi-file batch importer that auto-saves every result into ``output/``.
"""
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gui import web_api
from gui.web_api import WebApi, _msg
from transcribe.types import Segment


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
    api._output_lock = threading.Lock()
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
    # Batch-transcription fields touched by the batch bridge methods.
    api._batch_lock = threading.Lock()
    api._batch_running = False
    api._batch_state = "idle"
    api._batch_jobs = []
    api._batch_current = None
    api._batch_cancel = threading.Event()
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


def test_local_required_models_ready_honours_an_improve_override(monkeypatch):
    """A downloaded Improve override is not refused for the remembered size."""
    api = WebApi.__new__(WebApi)
    api.settings = SimpleNamespace(
        engine="groq", mode="call", whisper_model="large-v3-turbo"
    )
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)
    monkeypatch.setattr(
        "model_manager.is_whisper_downloaded",
        lambda size, cache: size == "small",
    )

    error = api._check_required_models_ready(engine_key="local")
    assert error is not None
    assert error["key"] == "error.localModelNotDownloaded"
    assert (
        api._check_required_models_ready(engine_key="local", engine_model="small")
        is None
    )


# ---------------------------------------------------------------------------
# pick_audio_files (single-file import runs through the same multi picker)
# ---------------------------------------------------------------------------


def test_pick_audio_files_reports_diarization_available(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._room_blocked_by_device = lambda: False
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: ["/tmp/clip.wav"],
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)

    result = api.pick_audio_files()

    assert result["ok"] is True
    assert result["cancelled"] is False
    assert [f["name"] for f in result["files"]] == ["clip.wav"]
    assert result["diarization_available"] is True


def test_pick_audio_files_reports_diarization_unavailable_without_pyannote(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._room_blocked_by_device = lambda: False
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: ["/tmp/clip.mp3"],
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: False)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)

    result = api.pick_audio_files()

    assert result["diarization_available"] is False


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
        "meeting_title": "",
        "loaded": False,
        "mode": "room",
    }


def test_import_closes_open_saved_meeting(monkeypatch, tmp_path):
    """A new import ends the loaded-meeting edit mode for the sidebar."""
    api = _import_api(monkeypatch, tmp_path)
    api._loaded_stem = "meeting_saved"
    api._start_transcription = lambda *a, **k: True
    src = tmp_path / "clip.ogg"
    src.write_bytes(b"OggS")

    api.transcribe_imported_file(str(src), with_diarization=False)

    assert api._loaded_stem is None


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


def test_pick_audio_files_returns_cancelled_when_dialog_returns_none(monkeypatch):
    api = _import_api(monkeypatch, None)
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: None,
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])

    result = api.pick_audio_files()

    assert result["ok"] is True
    assert result["cancelled"] is True
    assert result["files"] == []


def test_pick_audio_files_returns_multiple_files(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._room_blocked_by_device = lambda: False
    fake_window = SimpleNamespace(
        create_file_dialog=lambda *a, **k: ["/tmp/a.wav", "/tmp/b.mp3"],
    )
    monkeypatch.setattr(web_api.webview, "windows", [fake_window])
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)

    result = api.pick_audio_files()

    assert result["ok"] is True
    assert [f["name"] for f in result["files"]] == ["a.wav", "b.mp3"]
    assert result["diarization_available"] is True


def test_pick_audio_files_refuses_while_batch_running(monkeypatch):
    api = _import_api(monkeypatch, None)
    api._batch_running = True

    result = api.pick_audio_files()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.batchRunning"


# ---------------------------------------------------------------------------
# transcribe_imported_batch
# ---------------------------------------------------------------------------


def _batch_api(monkeypatch, tmp_path, api=None):
    """Extend _import_api with batch plumbing and a redirected output dir."""
    out_path = tmp_path / "out"
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_path)
    api = api or _import_api(monkeypatch, tmp_path)
    api._output_lock = threading.Lock()
    api._emit_meeting_history = lambda: None

    from output import save_transcription_metadata as real_save_transcription_metadata
    from output import write_both as real_write_both

    def fake_write_both(segments, stem, out_dir=None, wav_paths=None, delete_wav=False, *, draft=False):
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
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud", lambda engine: SimpleNamespace(ok=True)
    )
    api._check_required_models_ready = lambda *a, **k: None
    api._apply_role_display_names = lambda segments, **kwargs: None
    return api, out_path


def _fake_transcribe(segments, warning=None):
    def _transcribe(
        path, *, with_diarization=True, max_speakers=None,
        progress_cb=None, stage_cb=None, context=None,
    ):
        return list(segments), warning
    return _transcribe


def _wait_batch_done(api, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not api._batch_running:
            return
        time.sleep(0.01)
    raise AssertionError("batch driver did not finish")


def test_transcribe_imported_batch_copies_transcribes_and_saves(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "notes.wav").write_bytes(b"RIFF")
    (src_dir / "call.mp3").write_bytes(b"ID3")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.2, text="hello", speaker=None)]
    )
    meta_calls = []
    monkeypatch.setattr(
        "output.save_transcription_metadata",
        lambda *args, **kwargs: meta_calls.append((args, kwargs)),
    )

    result = api.transcribe_imported_batch(
        [str(src_dir / "notes.wav"), str(src_dir / "call.mp3")],
        with_diarization=False,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    # Both sources were copied into recordings/ under filename-derived stems.
    assert (tmp_path / "notes_me.wav").exists()
    assert (tmp_path / "call_me.mp3").exists()
    # Both results were saved into output/ and appear in the batch snapshot.
    assert (out_path / "notes.json").exists()
    assert (out_path / "notes.txt").exists()
    assert (out_path / "call.json").exists()
    # Every engine writes provenance, not only native: the frozen Groq
    # engine/model/language land in the sidecar calls (BUG-012).
    assert meta_calls == [
        (
            ("notes", "improved", "final", api.settings.groq_model, "auto"),
            {"engine": "groq", "mode": "room", "stamp_saved_at": True},
        ),
        (
            ("call", "improved", "final", api.settings.groq_model, "auto"),
            {"engine": "groq", "mode": "room", "stamp_saved_at": True},
        ),
    ]
    snapshot = api._batch_snapshot()
    assert snapshot["state"] == "ready"
    assert snapshot["done"] == 2
    assert snapshot["failed"] == 0
    assert {job["stem"] for job in snapshot["jobs"]} == {"notes", "call"}
    assert api._batch_running is False


def test_transcribe_imported_batch_isolates_per_file_failures(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    for name in ("good.wav", "bad.wav", "silent.mp3"):
        (src_dir / name).write_bytes(b"RIFF" if name == "good.wav" else b"ID3")

    def _transcribe(
        path, *, with_diarization=True, max_speakers=None,
        progress_cb=None, stage_cb=None, context=None,
    ):
        if "bad" in path:
            raise web_api._BatchFileError(_msg("error.importUnsupportedFormat"))
        if "silent" in path:
            return [], None
        return [Segment(start=0.0, end=1.0, text="ok", speaker=None)], None

    api._transcribe_imported_audio = _transcribe

    result = api.transcribe_imported_batch(
        [str(src_dir / n) for n in ("good.wav", "bad.wav", "silent.mp3")],
        with_diarization=False,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    snapshot = api._batch_snapshot()
    by_name = {job["name"]: job for job in snapshot["jobs"]}
    assert by_name["good.wav"]["status"] == "done"
    assert by_name["bad.wav"]["status"] == "failed"
    assert by_name["bad.wav"]["error"]["key"] == "error.importUnsupportedFormat"
    assert by_name["silent.mp3"]["status"] == "failed"
    assert snapshot["done"] == 1
    assert snapshot["failed"] == 2
    # The successful file was saved; failed files never reached output/.
    assert (out_path / "good.json").exists()
    # Its provenance sidecar lands in the same output directory as the
    # transcripts, even though the file failed before it (BUG-012).
    assert (out_path / "good.meta.json").exists()
    assert not (out_path / "bad.json").exists()
    # Failed files' recordings/ copies are cleaned up (the queue has no retry);
    # the successful file's copy is kept (delete_wav_after is False).
    assert (tmp_path / "good_me.wav").exists()
    assert not (tmp_path / "bad_me.wav").exists()
    assert not (tmp_path / "silent_me.mp3").exists()


def test_transcribe_imported_batch_applies_me_them_roles(monkeypatch, tmp_path):
    """A diarized batch result gets the me/them split like a single import.

    Raw pyannote labels must go through assign_speaker_ids + assign_me_them
    (the same transform the single-file worker's Room branch applies) before
    being written, so history shows me/them roles instead of SPEAKER_XX.
    """
    import json as json_module

    api, out_path = _batch_api(monkeypatch, tmp_path)
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "call.wav").write_bytes(b"RIFF")
    api._transcribe_imported_audio = _fake_transcribe([
        Segment(start=0.0, end=1.0, text="Привет", speaker="SPEAKER_00"),
        Segment(start=1.0, end=2.0, text="Здравствуйте", speaker="SPEAKER_01"),
        Segment(start=2.0, end=3.0, text="До встречи", speaker="SPEAKER_00"),
    ])

    result = api.transcribe_imported_batch(
        [str(src_dir / "call.wav")], with_diarization=True,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    saved = json_module.loads((out_path / "call.json").read_text(encoding="utf-8"))
    assert [item["speaker"] for item in saved] == ["me", "them", "me"]
    assert [item["speaker_id"] for item in saved] == ["speaker_1", "speaker_2", "speaker_1"]


def test_sanitize_batch_stem_avoids_windows_reserved_names():
    """User filename stems must not become Windows device names (CON, NUL…)."""
    from gui.web_api import _sanitize_batch_stem

    for reserved in ("CON", "con", "Nul", "AUX", "PRN", "lpt1", "com9"):
        stem = _sanitize_batch_stem(reserved)
        assert stem.lower() not in ("con", "nul", "aux", "prn", "lpt1", "com9")
        assert stem
    # Ordinary stems (and dotted names, which collapse to dashes) survive.
    assert _sanitize_batch_stem("meeting-notes") == "meeting-notes"
    assert _sanitize_batch_stem("CON.wav") == "CON-wav"


def test_transcribe_imported_batch_derives_unique_stems(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "notes.wav").write_bytes(b"RIFF")
    (dir_b / "notes.flac").write_bytes(b"fLaC")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.0, text="hi", speaker=None)]
    )

    result = api.transcribe_imported_batch(
        [str(dir_a / "notes.wav"), str(dir_b / "notes.flac")],
        with_diarization=False,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    stems = sorted(job["stem"] for job in api._batch_snapshot()["jobs"])
    assert stems == ["notes", "notes-2"]
    assert (out_path / "notes.json").exists()
    assert (out_path / "notes-2.json").exists()


def test_transcribe_imported_batch_writes_native_provenance(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    api.settings.engine = "native"
    api.settings.native_model = "gigaam-v3-e2e-rnnt-Q8_0"
    api.settings.language = "ru"
    calls = []
    monkeypatch.setattr(
        "output.save_transcription_metadata",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "call.wav").write_bytes(b"RIFF")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.0, text="привет", speaker=None)]
    )

    result = api.transcribe_imported_batch(
        [str(src_dir / "call.wav")], with_diarization=False
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    assert (out_path / "call.json").exists()
    assert calls == [
        (
            ("call", "final", "offline", "gigaam-v3-e2e-rnnt-Q8_0", "ru"),
            {"engine": "native", "mode": "room", "stamp_saved_at": True},
        )
    ]


@pytest.mark.parametrize(
    ("engine", "model_attr", "quality", "method"),
    [
        ("local", "whisper_model", "improved", "final"),
        ("groq", "groq_model", "improved", "final"),
    ],
)
def test_transcribe_imported_batch_writes_engine_provenance(
    monkeypatch, tmp_path, engine, model_attr, quality, method
):
    """Every supported batch engine writes a provenanced sidecar (BUG-012)."""
    api, out_path = _batch_api(monkeypatch, tmp_path)
    api.settings.engine = engine
    api.settings.language = "ru"
    calls = []
    monkeypatch.setattr(
        "output.save_transcription_metadata",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "call.wav").write_bytes(b"RIFF")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.0, text="hi", speaker=None)]
    )

    result = api.transcribe_imported_batch(
        [str(src_dir / "call.wav")], with_diarization=False
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    assert calls == [
        (
            ("call", quality, method, getattr(api.settings, model_attr), "ru"),
            {"engine": engine, "mode": "room", "stamp_saved_at": True},
        )
    ]


def test_transcribe_imported_batch_freezes_admission_settings(monkeypatch, tmp_path):
    """A two-file batch keeps its admission settings for every file.

    The first file's mock switches engine/model/language/names/glossary/
    auto-apply/audio policy mid-batch; the frozen admission snapshot must win
    for both files' decode, names, auto-apply, audio retention and metadata
    (BUG-012).
    """
    import json as json_module

    api, out_path = _batch_api(monkeypatch, tmp_path)
    api.settings.engine = "groq"
    api.settings.language = "ru"
    api.settings.me_name = "Host"
    api._them_name = "Guest"
    api.settings.delete_wav_after = False
    admission_model = api.settings.groq_model
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    for name in ("first.wav", "second.wav"):
        (src_dir / name).write_bytes(b"RIFF")

    seen_contexts = []
    calls = {"n": 0}

    def _transcribe(
        path, *, with_diarization=True, max_speakers=None,
        progress_cb=None, stage_cb=None, context=None,
    ):
        seen_contexts.append(context)
        calls["n"] += 1
        if calls["n"] == 1:
            # The user changes everything while the queue still drains.
            api.settings.engine = "local"
            api.settings.groq_model = "changed-model"
            api.settings.language = "en"
            api.settings.me_name = "Changed"
            api._them_name = "Changed"
            api.settings.delete_wav_after = True
            api.settings.glossary = [{"term": "Acme", "variants": ["acme"]}]
            api.settings.glossary_auto_apply = True
        return [Segment(start=0.0, end=1.0, text="hello acme", speaker=None)], None

    api._transcribe_imported_audio = _transcribe
    name_calls = []
    api._apply_role_display_names = (
        lambda segments, **kwargs: name_calls.append(kwargs)
    )
    meta_calls = []
    monkeypatch.setattr(
        "output.save_transcription_metadata",
        lambda *args, **kwargs: meta_calls.append((args, kwargs)),
    )

    result = api.transcribe_imported_batch(
        [str(src_dir / n) for n in ("first.wav", "second.wav")],
        with_diarization=False,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    # Both files decoded with the admission engine/model/language/glossary.
    assert [ctx.engine for ctx in seen_contexts] == ["groq", "groq"]
    assert [ctx.model for ctx in seen_contexts] == [admission_model, admission_model]
    assert [ctx.language for ctx in seen_contexts] == ["ru", "ru"]
    # Display names and the audio policy are the frozen admission values.
    assert name_calls == [
        {"preserve_existing": True, "them_name": "Guest", "me_name": "Host"},
        {"preserve_existing": True, "them_name": "Guest", "me_name": "Host"},
    ]
    assert (tmp_path / "first_me.wav").exists()
    assert (tmp_path / "second_me.wav").exists()
    # Auto-apply was frozen off, so the live toggles rewrite nothing...
    first = json_module.loads(
        (out_path / "first.json").read_text(encoding="utf-8")
    )
    assert first[0]["text"] == "hello acme"
    # ...and both sidecars carry the frozen engine/model/language.
    assert meta_calls == [
        (
            ("first", "improved", "final", admission_model, "ru"),
            {"engine": "groq", "mode": "room", "stamp_saved_at": True},
        ),
        (
            ("second", "improved", "final", admission_model, "ru"),
            {"engine": "groq", "mode": "room", "stamp_saved_at": True},
        ),
    ]


def test_transcribe_imported_batch_auto_applies_frozen_glossary(monkeypatch, tmp_path):
    """Frozen canonical entries correct variants with no workspace mutation.

    The combined admission glossary (global + meeting) survives a live edit
    made between the two files, and the pass is a pure in-place rewrite of the
    batch-local segments: no workspace Undo, no workspace state (BUG-012).
    """
    import json as json_module

    api, out_path = _batch_api(monkeypatch, tmp_path)
    api.settings.glossary_auto_apply = True
    api.settings.glossary = [{"term": "Acme Corp", "variants": ["acme"]}]
    api._meeting_glossary = ["Project Atlas"]
    api._template_apply_undo = {"sentinel": True}
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    for name in ("first.wav", "second.wav"):
        (src_dir / name).write_bytes(b"RIFF")

    calls = {"n": 0}

    def _transcribe(
        path, *, with_diarization=True, max_speakers=None,
        progress_cb=None, stage_cb=None, context=None,
    ):
        calls["n"] += 1
        if calls["n"] == 1:
            # The live glossary is cleared mid-batch; the frozen run keeps it.
            api.settings.glossary = []
            api._meeting_glossary = []
        text = "acme grows" if calls["n"] == 1 else "project atlas kicks off"
        return [Segment(start=0.0, end=1.0, text=text, speaker=None)], None

    api._transcribe_imported_audio = _transcribe

    result = api.transcribe_imported_batch(
        [str(src_dir / n) for n in ("first.wav", "second.wav")],
        with_diarization=False,
    )

    assert result["ok"] is True
    _wait_batch_done(api)
    first = json_module.loads(
        (out_path / "first.json").read_text(encoding="utf-8")
    )
    second = json_module.loads(
        (out_path / "second.json").read_text(encoding="utf-8")
    )
    assert first[0]["text"] == "Acme Corp grows"
    assert second[0]["text"] == "Project Atlas kicks off"
    # The batch pass never creates the workspace Undo or workspace segments.
    assert api._template_apply_undo == {"sentinel": True}
    assert not hasattr(api, "_last_segments")


def test_run_batch_jobs_snapshots_context_when_called_directly(monkeypatch, tmp_path):
    """A direct ``_run_batch_jobs`` call without a context snapshots at entry."""
    api, out_path = _batch_api(monkeypatch, tmp_path)
    api.settings.engine = "groq"
    api.settings.language = "ru"
    copied = tmp_path / "solo_me.wav"
    copied.write_bytes(b"RIFF")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.0, text="hi", speaker=None)]
    )
    api._batch_jobs = [
        {
            "name": "solo.wav",
            "source": str(tmp_path / "solo.wav"),
            "dest": str(copied),
            "stem": "solo",
            "status": "pending",
            "error": None,
            "diarization_warning": None,
            "progress": None,
        }
    ]
    api._batch_state = "running"
    api._batch_running = True
    calls = []
    monkeypatch.setattr(
        "output.save_transcription_metadata",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    api._run_batch_jobs(with_diarization=False, max_speakers=None)

    snapshot = api._batch_snapshot()
    assert snapshot["state"] == "ready"
    assert snapshot["done"] == 1
    assert calls == [
        (
            ("solo", "improved", "final", api.settings.groq_model, "ru"),
            {"engine": "groq", "mode": "room", "stamp_saved_at": True},
        )
    ]
    assert api._batch_running is False


def test_transcribe_imported_batch_refuses_while_transcribing(monkeypatch, tmp_path):
    api = _import_api(monkeypatch, tmp_path)
    api._transcribing = True

    result = api.transcribe_imported_batch(["/tmp/x.wav"], with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.waitTranscription"


def test_batch_audio_helper_uses_frozen_model_for_readiness_and_decode(monkeypatch, tmp_path):
    api, _ = _batch_api(monkeypatch, tmp_path)
    api.settings.language = "ru"
    api.settings.glossary = [{"term": "Acme", "variants": []}]
    context = api._snapshot_batch_context()
    api.settings.engine = "native"
    api.settings.groq_model = "changed-model"
    api.settings.language = "en"
    api.settings.glossary = []
    api._groq_key = api._hf_key = api._openrouter_key = ""
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    readiness = []
    api._check_required_models_ready = lambda **kwargs: readiness.append(kwargs)
    decode = []

    def transcribe(path, engine_key, **kwargs):
        decode.append((engine_key, kwargs))
        return [Segment(0, 1, "Acme", speaker="me")]

    monkeypatch.setattr("transcribe.pipeline.transcribe_room", transcribe)
    result, warning = api._transcribe_imported_audio(
        "synthetic.wav", with_diarization=False, max_speakers=None, context=context
    )
    assert result[0].text == "Acme" and warning is None
    assert readiness == [{
        "engine_key": context.engine, "mode_key": "room",
        "with_diarization": False, "engine_model": context.model,
    }]
    assert decode[0][0] == "groq"
    assert decode[0][1]["engine_model"] == context.model
    assert decode[0][1]["params"].language == "ru"
    assert "Acme" in decode[0][1]["params"].initial_prompt


def test_transcribe_imported_batch_refuses_when_model_missing(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    api._check_required_models_ready = (
        lambda *a, **k: _msg("error.localModelNotDownloaded", name="medium")
    )
    src = tmp_path / "clip.wav"
    src.write_bytes(b"RIFF")

    result = api.transcribe_imported_batch([str(src)], with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.localModelNotDownloaded"
    # Nothing was copied or started.
    assert not list(tmp_path.glob("*_me.wav"))
    assert api._batch_running is False


def test_transcribe_imported_batch_rejects_unsupported_formats(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    src = tmp_path / "notes.txt"
    src.write_bytes(b"hello")

    result = api.transcribe_imported_batch([str(src)], with_diarization=False)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.importUnsupportedFormat"
    assert api._batch_running is False


def test_cancel_batch_marks_remaining_files_cancelled(monkeypatch, tmp_path):
    api, out_path = _batch_api(monkeypatch, tmp_path)
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    for name in ("a.wav", "b.wav", "c.wav"):
        (src_dir / name).write_bytes(b"RIFF")
    api._transcribe_imported_audio = _fake_transcribe(
        [Segment(start=0.0, end=1.0, text="hi", speaker=None)]
    )

    result = api.transcribe_imported_batch(
        [str(src_dir / n) for n in ("a.wav", "b.wav", "c.wav")],
        with_diarization=False,
    )

    assert result["ok"] is True
    # Cancel immediately; depending on the race the current file may already
    # be transcribed, but pending files must all end up cancelled.
    api.cancel_batch()
    _wait_batch_done(api)
    snapshot = api._batch_snapshot()
    statuses = [job["status"] for job in snapshot["jobs"]]
    assert "cancelled" in statuses
    assert all(status in ("done", "cancelled", "failed") for status in statuses)
    assert snapshot["state"] == "ready"
    assert api._batch_running is False


def test_native_required_models_ready_requires_offline_runtime(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "call"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: False)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: True
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.liveStreamingNotReady"


def test_native_required_models_ready_reports_missing_model(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "call"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: False
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.liveStreamingNotReady"


def test_native_required_models_ready_honours_an_improve_override(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "local"
    api.settings.mode = "call"
    api.settings.native_model = "parakeet-tdt-0.6b-v3-Q5_K_M"
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded",
        lambda model_id, *a, **k: model_id == "gigaam-v3-e2e-rnnt-Q8_0",
    )
    # Without an override the remembered (not downloaded) model is refused...
    error = api._check_required_models_ready(engine_key="native")
    assert error is not None and error["key"] == "error.liveStreamingNotReady"
    # ...but the downloaded Improve override is the model that will run.
    assert (
        api._check_required_models_ready(
            engine_key="native", engine_model="gigaam-v3-e2e-rnnt-Q8_0"
        )
        is None
    )


def test_native_room_requires_pyannote_but_not_whisper(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "room"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    api._room_blocked_by_device = lambda: False
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.validate_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: True
    )
    monkeypatch.setattr(
        "model_manager.is_pyannote_downloaded", lambda cache: False
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.localModelNotDownloaded"


def test_native_room_import_without_diarization_skips_torch_runtime(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "room"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    api._room_blocked_by_device = lambda: False
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.validate_runtime", lambda: False)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: True
    )

    assert api._check_required_models_ready(with_diarization=False) is None
    error = api._check_required_models_ready(with_diarization=True)
    assert error is not None and error["key"] == "error.localRuntimeNotInstalled"
