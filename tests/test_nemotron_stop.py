"""Tests for the post-Stop Nemotron offline final wired into ``gui.web_api``.

``decode_recording`` and the Whisper pipeline are mocked so the suite stays
runtime/model-free. The focus is the Stop-flow contract: the resolved
``nemotron_final`` action replays both saved channels through the offline
decoder and commits a ``final``/``offline`` transcript, Room keeps the
Whisper pipeline on the Local engine behind an explicit warning (the
stop-flow fallback, the migrated ``auto_improve`` value, and the Retry
entry point all follow that rule, and the banner persists in the workspace
warning state), an explicit ``auto_improve`` on Call/Online stays a
full-source Whisper pass with the glossary, a failed decode leaves the
quick transcript and its source audio intact, and an improve pass over a
final transcript keeps the final badge.
"""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from conftest import DeferredThread, ImmediateThread
from gui.web_api import WebApi
from settings import Settings
from transcribe.offline import OfflineDecodeError
from transcribe.types import Segment


# -- helpers ---------------------------------------------------------------


def _make_stop_api(monkeypatch, tmp_path, *, mode: str = "call") -> tuple[WebApi, dict]:
    """WebApi whose ``stop_recording`` runs the real routing synchronously.

    Mirrors the fixture style of ``tests/test_live_worker.py`` (attribute
    seeding via ``__new__``) plus the stop-flow extras of
    ``tests/test_web_api_recording.py``'s ``_quick_stop_api``.
    """
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode=mode,
        engine="nemotron",
        live_transcription=True,
        live_transcription_method="streaming",
        post_stop_transcription="auto",
    )
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._transcribing = False
    api._transcription_state = "idle"
    api._transcription_cancel = None
    api._transcription_cancel_snapshot = None
    api._transcription_warning = ""
    api._has_transcript = False
    api._last_segments = []
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._last_transcript_quality = ""
    api._last_transcription_method = ""
    api._last_transcription_model_id = ""
    api._last_transcription_language = ""
    api._last_remote_speakers_combined = False
    api._last_stem = ""
    api._last_mode = mode
    api._last_wavs = {}
    api._last_meeting_glossary = []
    api._meeting_glossary = []
    api._meeting_template = None
    api._meeting_speaker_names = {}
    api._meeting_title = ""
    api._them_name = ""
    api._template_apply_undo = None
    api._transcript_content_dirty = False
    api._loaded_stem = None
    api._live_gen = 0
    api._live_question_history = []
    api._question_history = []
    api._groq_key = ""
    api._hf_key = ""
    api._openrouter_key = ""
    api._capture_warning = ""
    api._closing = False
    api._recording_stem = "meeting_nemotron"
    api._recording_mode = mode
    api._recording_max_speakers = None
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._live_attempted = True
    api._live_failed = False
    api._live_segments = [Segment(0.0, 1.0, "quick text", speaker="me")]
    api._live_segments_lock = threading.Lock()
    api._update_tray_tooltip = lambda *_args: None
    api._set_capture_warning = lambda value: setattr(api, "_capture_warning", value)
    api._stop_live_worker = lambda: None
    api._channel_health = lambda _session: {
        "mode": mode,
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._log_channel_health = lambda _health: None
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._auto_save_transcript = lambda put, **kwargs: True
    api.session = SimpleNamespace(
        stop=lambda: None,
        elapsed=lambda: 2.0,
        streams=lambda: ["me", "them"],
        loopback=None if mode == "room" else object(),
    )

    if mode == "room":
        paths = {"me": str(tmp_path / "meeting_nemotron_room.wav")}
    else:
        paths = {
            "me": str(tmp_path / "meeting_nemotron_me.wav"),
            "them": str(tmp_path / "meeting_nemotron_them.wav"),
        }
    for value in paths.values():
        Path(value).write_bytes(b"RIFF")
    monkeypatch.setattr(
        "audio.io.save_session", lambda streams, stem, audio_format: paths
    )
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)

    def commit_quick(
        segments,
        stem,
        wavs,
        *,
        method,
        model_id,
        mode_key,
        engine="",
        remote_speakers_combined=False,
    ):
        # Mirrors the locked state block of the real method; the file writes
        # are irrelevant to the routing under test.
        api._last_segments = list(segments)
        api._last_transcript_is_draft = False
        api._last_transcript_quality = "quick"
        api._last_transcription_engine = str(engine or "")
        api._last_transcription_method = str(method or "")
        api._last_transcription_model_id = str(model_id or "")
        api._last_remote_speakers_combined = bool(remote_speakers_combined)
        api._last_stem = stem
        api._last_mode = mode_key
        api._has_transcript = bool(segments)
        api._transcription_state = "ready"
        return True

    api._commit_quick_transcript = commit_quick
    return api, paths


def _patch_decode(monkeypatch, segments=None, error: Exception | None = None):
    calls: list[dict] = []

    def fake_decode(
        paths,
        model_id,
        language,
        *,
        context_right=13,
        progress=None,
        cancel=None,
    ):
        calls.append(
            {
                "paths": dict(paths),
                "model_id": model_id,
                "language": language,
                "context_right": context_right,
                "cancel": cancel,
            }
        )
        if error is not None:
            raise error
        if progress is not None:
            progress(0.5)
        return list(
            segments
            if segments is not None
            else [
                Segment(0.0, 2.0, "final me", speaker="me"),
                Segment(2.0, 4.0, "final them", speaker="them"),
            ]
        )

    monkeypatch.setattr("transcribe.offline.decode_recording", fake_decode)
    return calls


def _last_event(events, kind):
    matched = [event for event in events if event["kind"] == kind]
    return matched[-1] if matched else None


# -- tests ------------------------------------------------------------------


def test_auto_post_stop_runs_nemotron_final(monkeypatch, tmp_path):
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine)
        or SimpleNamespace(ok=True, reason=""),
    )
    token_calls = []
    monkeypatch.setattr(
        "credentials.activate_tokens", lambda *args: token_calls.append(args)
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    # The replay replaced the Whisper/Groq pipeline: exactly one offline
    # decode over both saved channels at the default 13 s context.
    assert len(decode_calls) == 1
    assert set(decode_calls[0]["paths"]) == {"me", "them"}
    assert {
        key: str(value) for key, value in decode_calls[0]["paths"].items()
    } == paths
    assert decode_calls[0]["context_right"] == 13
    assert decode_calls[0]["model_id"] == api.settings.live_streaming_model
    # No cloud probe and no credential activation for the local replay.
    assert probe_calls == []
    assert token_calls == []
    # The committed transcript is the offline final.
    assert api._last_transcript_quality == "final"
    assert api._last_transcription_method == "offline"
    assert api._last_transcription_model_id.startswith("nemotron-3.5")
    assert api._transcription_state == "ready"
    events = api.poll()
    done = _last_event(events, "done")
    assert done["payload"][3]["quality"] == "final"
    # The replay's fraction maps onto the worker's (done, total) progress.
    assert any(
        event["payload"] == (500, 1000)
        for event in events
        if event["kind"] == "progress"
    )


def test_nemotron_final_failure_keeps_quick(monkeypatch, tmp_path):
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    decode_calls = _patch_decode(
        monkeypatch,
        error=OfflineDecodeError("live model unavailable: nope"),
    )
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(decode_calls) == 1
    # The quick draft stays visible and complete, never demoted to a draft.
    assert api._last_transcript_quality == "quick"
    assert api._last_segments[0].text == "quick text"
    assert api._last_transcript_is_draft is False
    assert api._transcription_state == "error"
    assert api._has_transcript is True
    # Source audio is retained for a retry.
    assert api._last_wavs == paths
    for value in paths.values():
        assert Path(value).exists()
    assert any(event["kind"] == "error" for event in api.poll())


def test_room_mode_nemotron_falls_back_to_local_engine(monkeypatch, tmp_path):
    api, paths = _make_stop_api(monkeypatch, tmp_path, mode="room")
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine)
        or SimpleNamespace(ok=True, reason=""),
    )
    warmed_engine = object()
    engine_calls = []
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: engine_calls.append((engine, model))
        or warmed_engine,
    )
    room_calls = []
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_room",
        lambda *args, **kwargs: room_calls.append(kwargs)
        or [
            Segment(0.0, 1.0, "room me", speaker="SPEAKER_00"),
            Segment(1.0, 2.0, "room them", speaker="SPEAKER_01"),
        ],
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    # Room has no channel identity: the Whisper pipeline runs, not the replay.
    assert decode_calls == []
    assert len(room_calls) == 1
    assert room_calls[0]["engine"] is warmed_engine
    assert engine_calls == [("local", api.settings.whisper_model)]
    assert probe_calls == ["local"]
    assert api._last_transcript_quality == "improved"
    assert api._last_transcription_method == "final"
    # The fallback banner is the last warning the UI sees: it must outlive
    # ``_start_transcription``'s own warning-channel reset.
    warning = _last_event(api.poll(), "transcription_warning")
    assert warning["payload"] == {"key": "warn.nemotronRoomFallback", "params": {}}
    # It also persists in the workspace warning state like a diarization
    # warning, surviving the consumed event stream.
    assert api._transcription_warning == {
        "key": "warn.nemotronRoomFallback",
        "params": {},
    }


def test_auto_improve_room_mode_nemotron_falls_back_to_local_engine(
    monkeypatch, tmp_path,
):
    """A migrated explicit ``auto_improve`` follows the same Room rule.

    The resolver passes explicit post-Stop values through unchanged, so the
    Room fallback must key on engine+mode — not on the resolved action — or
    this legacy value would slip a mono source into the channel-pair replay
    and commit a speaker-less ``final`` without the fallback banner.
    """
    api, paths = _make_stop_api(monkeypatch, tmp_path, mode="room")
    api.settings.post_stop_transcription = "auto_improve"
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine)
        or SimpleNamespace(ok=True, reason=""),
    )
    warmed_engine = object()
    engine_calls = []
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: engine_calls.append((engine, model))
        or warmed_engine,
    )
    room_calls = []
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_room",
        lambda *args, **kwargs: room_calls.append(kwargs)
        or [
            Segment(0.0, 1.0, "room me", speaker="SPEAKER_00"),
            Segment(1.0, 2.0, "room them", speaker="SPEAKER_01"),
        ],
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    # The Whisper pipeline ran on the Local engine — not a mono replay.
    assert decode_calls == []
    assert len(room_calls) == 1
    assert room_calls[0]["engine"] is warmed_engine
    assert engine_calls == [("local", api.settings.whisper_model)]
    assert probe_calls == ["local"]
    assert api._last_transcript_quality == "improved"
    assert api._last_transcription_method == "final"
    warning = _last_event(api.poll(), "transcription_warning")
    assert warning["payload"] == {"key": "warn.nemotronRoomFallback", "params": {}}
    # The banner also persists in the workspace warning state (survives the
    # event stream being consumed), mirroring diarization warnings.
    assert api._transcription_warning == {
        "key": "warn.nemotronRoomFallback",
        "params": {},
    }


def test_auto_improve_call_nemotron_runs_local_engine(monkeypatch, tmp_path):
    """Decision 4: explicit ``auto_improve`` stays the WhisperX/Groq pass.

    With a nemotron settings engine the call/online branch must pin the
    LOCAL engine — otherwise the worker resolves the settings engine and
    "improves" into the identical offline replay, dropping the glossary.
    """
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    api.settings.post_stop_transcription = "auto_improve"
    api.settings.glossary = ["Helion"]
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine)
        or SimpleNamespace(ok=True, reason=""),
    )
    warmed_engine = object()
    engine_calls = []
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: engine_calls.append((engine, model))
        or warmed_engine,
    )
    call_calls = []

    def fake_transcribe_call(*args, **kwargs):
        call_calls.append({"args": args, "kwargs": kwargs})
        return [
            Segment(0.0, 1.0, "improved me", speaker="me"),
            Segment(1.0, 2.0, "improved them", speaker="them"),
        ]

    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_call", fake_transcribe_call
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    # No replay: the pass ran the Whisper pipeline on the LOCAL engine with
    # the pooled engine and the whisper_model size (not the live quant).
    assert decode_calls == []
    assert len(call_calls) == 1
    assert call_calls[0]["args"] == (paths["me"], paths["them"], "local")
    assert engine_calls == [("local", api.settings.whisper_model)]
    assert probe_calls == ["local"]
    # The glossary prompt reached the pass parameters.
    assert (
        call_calls[0]["kwargs"]["params"].initial_prompt
        == "Familiar terms: Helion."
    )
    assert api._last_transcript_quality == "improved"
    assert api._last_transcription_method == "final"
    assert api._transcription_state == "ready"
    # No Room fallback banner on the call path.
    assert api._transcription_warning == ""


def test_transcribe_last_room_retry_uses_local_engine_and_banner(
    monkeypatch, tmp_path,
):
    """Decision 7 governs Retry too: a Room meeting under a nemotron settings
    engine re-runs the Whisper pipeline with the fallback banner instead of
    silently succeeding as a mono replay "final"."""
    api, paths = _make_stop_api(monkeypatch, tmp_path, mode="room")
    api.session = None
    # A finished Room meeting waiting in the workspace (Retry / "Transcribe
    # again"), with its source audio retained.
    api._last_wavs = dict(paths)
    api._last_stem = "meeting_nemotron_room"
    api._last_segments = [Segment(0.0, 1.0, "room me", speaker="SPEAKER_00")]
    api._last_transcript_is_draft = False
    decode_calls = _patch_decode(monkeypatch)
    probe_calls = []
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: probe_calls.append(engine)
        or SimpleNamespace(ok=True, reason=""),
    )
    warmed_engine = object()
    engine_calls = []
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: engine_calls.append((engine, model))
        or warmed_engine,
    )
    room_calls = []

    def fake_transcribe_room(*args, **kwargs):
        room_calls.append({"args": args, "kwargs": kwargs})
        return [
            Segment(0.0, 1.0, "room me", speaker="SPEAKER_00"),
            Segment(1.0, 2.0, "room them", speaker="SPEAKER_01"),
        ]

    monkeypatch.setattr("transcribe.pipeline.transcribe_room", fake_transcribe_room)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.transcribe_last()

    assert result == {"ok": True}
    assert decode_calls == []
    assert len(room_calls) == 1
    assert room_calls[0]["args"] == (paths["me"], "local")
    assert engine_calls == [("local", api.settings.whisper_model)]
    assert probe_calls == ["local"]
    assert api._last_transcript_quality == "improved"
    assert api._last_transcription_method == "final"
    # The banner lands on the event stream after the start...
    warning = _last_event(api.poll(), "transcription_warning")
    assert warning["payload"] == {"key": "warn.nemotronRoomFallback", "params": {}}
    # ...and persists in the workspace warning state.
    assert api._transcription_warning == {
        "key": "warn.nemotronRoomFallback",
        "params": {},
    }


def test_online_nemotron_marks_remote_speakers_combined(monkeypatch, tmp_path):
    """The replay never diarizes: an online final is always one combined
    remote voice, so the me/them banner payload is committed even though
    the pass ran with the default ``with_diarization``."""
    api, paths = _make_stop_api(monkeypatch, tmp_path, mode="online")
    decode_calls = _patch_decode(monkeypatch)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(decode_calls) == 1
    assert api._last_transcript_quality == "final"
    assert api._last_remote_speakers_combined is True
    events = api.poll()
    done = _last_event(events, "done")
    assert done["payload"][3]["remote_speakers_combined"] is True


def test_improve_over_final_preserves_quality_badge(monkeypatch):
    api = WebApi.__new__(WebApi)
    api.settings = Settings(engine="nemotron")
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._transcribing = False
    api._transcription_state = "idle"
    api._last_segments = []
    api._last_transcript_is_draft = False
    api._last_transcript_quality = "final"
    api._last_stem = ""
    api._last_mode = "call"
    api._last_wavs = {}
    api._them_name = ""
    api._live_question_history = []
    api._groq_key = ""
    api._hf_key = ""
    api._openrouter_key = ""
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)

    started = api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
        draft_segments=[Segment(0.0, 1.0, "final text", speaker="me")],
        preserved_quality="final",
    )

    assert started is True
    # While the replacement runs, the visible transcript keeps its final
    # badge instead of being demoted to a draft.
    assert api._last_transcript_quality == "final"
    assert api._last_transcript_is_draft is False
    done = _last_event(api.poll(), "done")
    assert done["payload"][3] == {"draft": False, "finalizing": True, "quality": "final"}


def test_no_live_draft_nemotron_replays_final(monkeypatch, tmp_path):
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    api._live_attempted = False
    api._live_segments = []
    decode_calls = _patch_decode(monkeypatch)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_call",
        lambda *args, **kwargs: pytest.fail("pipeline must not run for nemotron"),
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(decode_calls) == 1
    assert {
        key: str(value) for key, value in decode_calls[0]["paths"].items()
    } == paths
    assert api._last_transcript_quality == "final"
    assert api._last_transcription_method == "offline"
    assert api._last_transcription_model_id.startswith("nemotron-3.5")
    assert api._transcription_state == "ready"


def test_no_live_draft_room_warns_and_uses_local(monkeypatch, tmp_path):
    api, paths = _make_stop_api(monkeypatch, tmp_path, mode="room")
    api._live_attempted = False
    api._live_segments = []
    decode_calls = _patch_decode(monkeypatch)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    warmed_engine = object()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: warmed_engine,
    )
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_room",
        lambda *args, **kwargs: [Segment(0.0, 1.0, "room", speaker="SPEAKER_00")],
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.stop_recording()

    assert result["ok"] is True
    assert decode_calls == []
    assert api._last_transcription_method == "final"
    assert api._transcription_state == "ready"
    warning = _last_event(api.poll(), "transcription_warning")
    assert warning["payload"] == {"key": "warn.nemotronRoomFallback", "params": {}}
    assert api._transcription_warning == {
        "key": "warn.nemotronRoomFallback",
        "params": {},
    }


def test_nemotron_improve_worker_commits_improved_offline(monkeypatch, tmp_path):
    """A real Nemotron Improve pass commits improved/offline provenance.

    The argument-level wiring is covered elsewhere (``_start_transcription``
    receives ``result_quality="improved"``); this test drives the worker so
    the committed badge and method are pinned end to end.
    """
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    api.session = None
    api._last_wavs = dict(paths)
    api._last_stem = "meeting_nemotron"
    api._last_segments = [Segment(0.0, 1.0, "quick text", speaker="me")]
    replay_calls = []

    def fake_replay(wavs, language, put, cancel_event, progress, model_id):
        replay_calls.append({"wavs": dict(wavs), "model_id": model_id})
        return [Segment(0.0, 2.0, "improved text", speaker="me")]

    monkeypatch.setattr(api, "_replay_offline", fake_replay)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    result = api.improve_transcript(
        engine="nemotron",
        model=api.settings.live_streaming_model,
        with_diarization=False,
    )

    assert result == {"ok": True}
    assert len(replay_calls) == 1
    assert replay_calls[0]["model_id"] == api.settings.live_streaming_model
    assert api._last_transcript_quality == "improved"
    assert api._last_transcription_method == "offline"
    assert api._last_transcription_engine == "nemotron"
    done = _last_event(api.poll(), "done")
    assert done["payload"][3]["quality"] == "improved"


def test_nemotron_worker_without_result_quality_commits_final(monkeypatch, tmp_path):
    """The post-Stop replay keeps its ``final`` badge when no improve
    override was requested — the worker's own default, without going through
    ``stop_recording``."""
    api, paths = _make_stop_api(monkeypatch, tmp_path)
    monkeypatch.setattr(
        api,
        "_replay_offline",
        lambda *args: [Segment(0.0, 2.0, "final text", speaker="me")],
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    started = api._start_transcription(
        dict(paths),
        "meeting_nemotron",
        mode_key="call",
        engine_override="nemotron",
        with_diarization=False,
    )

    assert started is True
    assert api._last_transcript_quality == "final"
    assert api._last_transcription_method == "offline"


def test_start_transcription_rejects_unsupported_result_quality():
    api = WebApi.__new__(WebApi)
    with pytest.raises(ValueError, match="unsupported result_quality"):
        api._start_transcription(
            {"me": "me.wav", "them": "them.wav"},
            "meeting_invalid_quality",
            mode_key="call",
            result_quality="final",
        )
