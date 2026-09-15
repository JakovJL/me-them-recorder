import queue
import threading
from types import SimpleNamespace

from gui.web_api import WebApi
from settings import Settings
from transcribe.types import Segment


class DeferredThread:
    instances = []

    def __init__(self, target, **kwargs):
        self.target = target
        self.__class__.instances.append(self)

    def start(self):
        pass


def _api():
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.settings.engine = "local"
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 4
    api._batch_running = False
    api._transcribing = False
    api._transcription_state = "ready"
    api._transcription_cancel = None
    api._transcription_cancel_snapshot = None
    api._transcription_warning = {"key": "warn.old"}
    api._has_transcript = True
    api._last_segments = [Segment(0, 5, "старый текст", speaker="me")]
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._last_stem = "meeting"
    api._last_mode = "room"
    api._last_with_diarization = True
    api._last_max_speakers = 3
    api._last_wavs = {"me": "source.wav"}
    api._loaded_stem = "meeting"
    api._meeting_speaker_names = {"meeting": {"speaker_1": "Alice"}}
    api._meeting_glossary = ["Acme"]
    api._meeting_template = {"name": "Acme", "entries": ["Acme"]}
    api._template_apply_undo = None
    api._them_name = "Bob"
    api._meeting_title = "Demo"
    api._transcript_content_dirty = True
    api._last_analysis = {"summary": "old"}
    api._analysis_state = "ready"
    api._analysis_error = ""
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]
    api._question_state = "ready"
    api._question_error = ""
    api._update_tray_tooltip = lambda *_args: None
    api._current_model_value = lambda: "tiny"
    api._glossary_prompt = lambda: ""
    api._check_required_models_ready = lambda **_kwargs: None
    api._groq_key = api._hf_key = api._openrouter_key = ""
    return api


def test_cancel_transcription_restores_workspace_and_invalidates_worker(monkeypatch):
    import credentials
    import gui.web_api as web_api
    import transcribe.fallback as fallback
    from transcribe import pipeline

    api = _api()
    DeferredThread.instances = []
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(
        credentials,
        "activate_tokens",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        fallback,
        "probe_cloud",
        lambda _engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        pipeline,
        "transcribe_room",
        lambda *args, **kwargs: [Segment(0, 2, "новый текст", speaker="speaker_1")],
    )

    assert api._start_transcription(
        {"me": "source.wav"},
        "meeting",
        mode_key="room",
        with_diarization=False,
    ) is True
    assert api._transcribing is True
    assert api._last_segments == []

    assert api.cancel_transcription() == {"ok": True, "cancelled": True}
    assert api._transcribing is False
    assert api._transcription_state == "ready"
    assert api._last_segments[0].text == "старый текст"
    assert api._last_analysis == {"summary": "old"}
    assert api._question_history[0]["question"] == "Q"
    events = api.poll()
    assert any(e["kind"] == "transcription_state" and e["payload"] == "ready" for e in events)
    assert any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.transcriptionCancelled"
        for e in events
    )
    assert any(e["kind"] == "question_restore" for e in events)

    # The worker can return after the UI has already restored the meeting, but
    # its generation is stale and must not publish the replacement transcript.
    DeferredThread.instances[0].target()
    late_events = api.poll()
    assert api._last_segments[0].text == "старый текст"
    assert not any(e["kind"] == "done" and e["payload"] for e in late_events)


def test_cancel_transcription_when_idle_is_a_noop():
    api = _api()
    result = api.cancel_transcription()
    assert result == {"ok": True, "cancelled": False}


def test_cancel_improvement_restores_complete_quick_workspace(monkeypatch, tmp_path):
    import credentials
    import gui.web_api as web_api
    import transcribe.fallback as fallback

    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "room"
    api._last_transcript_quality = "quick"
    api._last_transcription_method = "chunked"
    api._last_transcription_model_id = "tiny"
    api._last_transcription_language = "en"
    api._last_remote_speakers_combined = False
    quick_payload = api._segment_payload(api._last_segments)
    DeferredThread.instances = []
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(credentials, "activate_tokens", lambda *_args: None)
    monkeypatch.setattr(
        fallback,
        "probe_cloud",
        lambda _engine: SimpleNamespace(ok=True, reason=""),
    )

    result = api.improve_transcript(
        glossary_mode="none",
        with_diarization=False,
    )
    assert result == {"ok": True}

    assert api.cancel_transcription() == {"ok": True, "cancelled": True}
    assert api._segment_payload(api._last_segments) == quick_payload
    assert api._last_stem == "meeting"
    assert api._last_transcript_quality == "quick"
    assert api._last_transcription_method == "chunked"
    assert api._last_wavs == {"me": str(source)}
    assert api._transcription_state == "ready"


def test_improvement_uses_frozen_quick_meeting_glossary(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "room"
    api._last_transcript_quality = "quick"
    api._last_meeting_glossary = ["Nemotron"]
    api._meeting_glossary = []
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(
        glossary_mode="meeting",
        with_diarization=False,
    )

    assert result == {"ok": True}
    assert "Nemotron" in started[0][1]["glossary_prompt_override"]


def test_improve_accepts_nemotron_quant_override(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "call"
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(
        engine="nemotron",
        model="nemotron-3.5-asr-streaming-0.6b-Q8_0",
        with_diarization=False,
    )

    assert result == {"ok": True}
    assert started[0][1]["engine_override"] == "nemotron"
    assert started[0][1]["model_override"].endswith("Q8_0")
    assert started[0][1]["result_quality"] == "improved"
    # One-off overrides never rewrite the persisted settings.
    assert api.settings.engine == "local"
    assert api.settings.live_streaming_model.endswith("Q4_K_M")


def test_improve_without_engine_on_nemotron_settings_replays_current_quant(
    tmp_path,
):
    api = _api()
    api.settings.engine = "nemotron"
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "call"
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(with_diarization=False)

    assert result == {"ok": True}
    # No explicit override: the effective engine is the settings engine, and
    # the model resolves through _current_model_for("nemotron").
    assert started[0][1]["engine_override"] is None
    assert started[0][1]["model_override"] is None
    assert started[0][1]["result_quality"] == "improved"


def test_improve_nemotron_refuses_diarization():
    api = _api()

    result = api.improve_transcript(engine="nemotron", with_diarization=True)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.nemotronNoDiarization"


def test_improve_rejects_unknown_engine():
    api = _api()
    result = api.improve_transcript(engine="turbo")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidImproveEngine"


def test_improve_local_model_override(tmp_path):
    """An explicit engine/model pair reaches _start_transcription as one-off
    overrides without touching the persisted settings."""
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(engine="local", model="medium")

    assert result == {"ok": True}
    assert started[0][1]["engine_override"] == "local"
    assert started[0][1]["model_override"] == "medium"
    # One-off overrides must never rewrite the settings engine/model.
    assert api.settings.engine == "local"
    assert api.settings.whisper_model == "large-v3-turbo"


def test_improve_rejects_unknown_model():
    api = _api()
    result = api.improve_transcript(engine="local", model="gpt-4o")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.unknownModel"


def test_improve_groq_engine_without_key_is_refused():
    api = _api()
    api.settings.engine = "groq"
    api._groq_key = ""
    result = api.improve_transcript(engine="groq")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.groqKeyMissing"


def test_cancel_recovery_pass_keeps_live_draft_and_new_handles(monkeypatch):
    """Cancelling a failed-live recovery pass must not lose the live text.

    A fresh recording whose live pass failed starts the full-source pass with
    the live draft as the fallback. The pre-run snapshot still holds the
    *previous* meeting; restoring it on cancel would silently discard the new
    recording's recognized text and point its retry handles at the old
    meeting's audio.
    """
    import credentials
    import gui.web_api as web_api

    api = _api()
    DeferredThread.instances = []
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(credentials, "activate_tokens", lambda *_args: None)

    live_draft = [Segment(0, 2, "распознанное вживую", speaker="me")]
    assert api._start_transcription(
        {"me": "rec2_me.wav", "them": "rec2_them.wav"},
        "rec_2",
        mode_key="call",
        draft_segments=live_draft,
    ) is True

    assert api.cancel_transcription() == {"ok": True, "cancelled": True}

    # The cancelled recovery keeps this recording's live text and handles.
    assert [s.text for s in api._last_segments] == ["распознанное вживую"]
    assert api._last_transcript_is_draft is True
    assert api._last_stem == "rec_2"
    assert api._last_wavs == {"me": "rec2_me.wav", "them": "rec2_them.wav"}
    # The previous meeting's Q&A must not leak into the draft workspace.
    assert api._question_history == []
    assert api._last_analysis is None
    assert api._loaded_stem is None
