import queue
import threading

import pytest

from conftest import ImmediateThread
from gui.web_api import WebApi, _exception_msg


def _custom_api_bridge(monkeypatch):
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._custom_api_key = ""
    api._custom_models_cache = None
    api._custom_models_cache_at = 0.0
    api._custom_models_cache_identity = None
    api._custom_models_cache_ttl = 300.0
    return api


def test_openrouter_errors_use_stable_localized_message_keys():
    from analysis.openrouter import AnalysisPrivacyError, AnalysisTruncatedError

    assert _exception_msg(AnalysisPrivacyError("provider detail")) == {
        "key": "error.openrouterPrivacyPolicy",
        "params": {},
    }
    assert _exception_msg(AnalysisTruncatedError("provider detail")) == {
        "key": "error.analysisResponseTruncated",
        "params": {},
    }


def test_analysis_output_language_tracks_the_transcript_language():
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings(language="auto")
    segs = [Segment(0, 1, "hello", speaker="me", language="en")]
    # auto detection: the recognizer's detected language wins.
    assert api._analysis_output_language(segs) == "en"
    # a forced recognition language always wins (the transcript is on it).
    api.settings = Settings(language="ru")
    assert api._analysis_output_language(segs) == "ru"
    # unknown language (legacy file): falls back to None -> base prompt.
    api.settings = Settings(language="auto")
    assert api._analysis_output_language(
        [Segment(0, 1, "x", speaker="me")]
    ) is None


def test_set_openrouter_model_accepts_free_and_paid_models(monkeypatch):
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False

    monkeypatch.setattr(
        "analysis.list_models",
        lambda: [
            {
                "id": "example/model:free",
                "name": "Example Free",
                "context_length": 32_000,
                "expiration_date": None,
                "is_free": True,
                "prompt_price": 0,
                "completion_price": 0,
                "supports_structured_output": False,
            },
            {
                "id": "openai/gpt-4.1",
                "name": "GPT-4.1",
                "context_length": 1_000_000,
                "expiration_date": None,
                "is_free": False,
                "prompt_price": 2,
                "completion_price": 8,
                "supports_structured_output": True,
            },
        ],
    )

    rejected = api.set_openrouter_model("broken-id")
    assert api.set_openrouter_model("/model")["ok"] is False
    assert api.set_openrouter_model("provider/")["ok"] is False
    assert api.set_openrouter_model("provider/nested/model")["ok"] is False
    paid = api.set_openrouter_model("openai/gpt-4.1")
    free = api.set_openrouter_model("example/model:free")

    assert rejected["ok"] is False
    assert paid == {"ok": True, "model": "openai/gpt-4.1"}
    assert free == {"ok": True, "model": "example/model:free"}
    assert api.settings.openrouter_model == "example/model:free"
    assert api._openrouter_supports_structured_output("example/model:free") is False
    listed = api.list_openrouter_models()
    assert [model["id"] for model in listed["models"]] == [
        "openrouter/free",
        "example/model:free",
        "openai/gpt-4.1",
    ]
    assert api._openrouter_supports_structured_output("openrouter/free") is True
    assert api._openrouter_supports_structured_output("custom/model") is False
    api._openrouter_models_cache = None
    api._openrouter_models_cache_at = 0.0
    api._openrouter_models_cache_ttl = 300.0
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    assert api._openrouter_supports_structured_output("custom/model") is False
    consent = api.set_openrouter_data_collection(True)
    assert consent == {"ok": True, "enabled": True}
    assert api.settings.openrouter_allow_data_collection is True


def test_custom_model_catalogue_is_cached_and_force_refreshes(monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    calls = []
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: calls.append((base_url, key)) or [
            {"id": "local-model", "name": "Local Model"}
        ],
    )

    first = api.list_custom_models("http://localhost:1234/v1/", "secret")
    cached = api.list_custom_models("http://localhost:1234/v1", "secret")
    refreshed = api.list_custom_models(
        "http://localhost:1234/v1", "secret", force_refresh=True
    )

    assert first["ok"] is True and cached == first and refreshed == first
    assert calls == [
        ("http://localhost:1234/v1", "secret"),
        ("http://localhost:1234/v1", "secret"),
    ]


def test_custom_model_catalogue_uses_saved_key_when_field_is_blank(monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    api._custom_api_key = "saved-secret"
    seen = {}
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: seen.update(key=key) or [
            {"id": "local-model", "name": "Local Model"}
        ],
    )

    result = api.list_custom_models("http://localhost:1234/v1", "")

    assert result["ok"] is True
    assert seen["key"] == "saved-secret"


def _isolate_env(tmp_path, monkeypatch):
    """Point credentials at a throwaway .env and clear every Custom key var."""
    import os

    import credentials as credmod

    env = tmp_path / ".env"
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    for name in list(os.environ):
        if name.startswith("CUSTOM_API_KEY"):
            monkeypatch.delenv(name, raising=False)
    return env


# ---- named Custom API profiles (the owner's 2026-09-18 request) ------------


def test_custom_profile_saves_without_a_live_server(tmp_path, monkeypatch):
    """Invariant 1: the configuration saves with the server down.

    ``save_custom_profile`` never calls ``/models``, so a machine that is off,
    asleep, or missing the endpoint still keeps the profile — and the key can
    be stored ahead of time.
    """
    api = _custom_api_bridge(monkeypatch)
    env = _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: pytest.fail("save_custom_profile must not fetch /models"),
    )

    result = api.save_custom_profile(
        "", "Router", "http://localhost:8080/v1/", "", "router-key"
    )

    assert result["ok"] is True
    assert result["activated"] is False
    assert result["active_id"] == "ROUTER"
    # The panel mirrors the answer: an incomplete profile leaves the provider
    # exactly where it was, and the payload says so.
    assert result["provider"] == "openrouter"
    assert result["profile"] == {
        "id": "ROUTER", "name": "Router", "base_url": "http://localhost:8080/v1",
        "model": "", "active": True, "has_key": True,
    }
    # "Save now, pick a model later": the profile exists, the provider does not
    # switch (it has nothing to run yet).
    assert api.settings.analysis_provider == "openrouter"
    assert api.settings.custom_api_base_url == "http://localhost:8080/v1"
    assert api.settings.custom_api_model == ""
    assert 'CUSTOM_API_KEY_ROUTER="router-key"' in env.read_text(encoding="utf-8")


def test_custom_profile_with_url_and_model_activates_the_provider(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)

    result = api.save_custom_profile(
        "", "Router", "http://localhost:8080/v1", "qwen3:8b", "router-key"
    )

    assert result["activated"] is True
    assert result["provider"] == "custom"
    assert api.settings.analysis_provider == "custom"
    assert api._active_custom_profile_key() == "router-key"
    assert api.set_analysis_provider("custom") == {"ok": True, "provider": "custom"}


def test_save_custom_profile_names_the_offending_field(tmp_path, monkeypatch):
    """Validation highlights a field instead of just disabling the button."""
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)

    missing_name = api.save_custom_profile("", "  ", "http://x/v1", "m")
    assert missing_name["ok"] is False
    assert missing_name["field"] == "name"
    assert missing_name["error"]["key"] == "error.customProfileName"

    bad_url = api.save_custom_profile("", "Router", "not a url", "m")
    assert bad_url["field"] == "base_url"
    assert bad_url["error"]["key"] == "error.customApiInvalidUrl"

    unknown = api.save_custom_profile("NOPE", "Router", "http://x/v1", "m")
    assert unknown["field"] == "id"
    assert unknown["error"]["key"] == "error.customProfileMissing"

    assert api.settings.custom_api_profiles == []


def test_save_custom_profile_caps_the_list(tmp_path, monkeypatch):
    from settings import MAX_CUSTOM_PROFILES

    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)
    for index in range(MAX_CUSTOM_PROFILES):
        assert api.save_custom_profile(
            "", f"Server {index}", "http://localhost:8080/v1", "m"
        )["ok"] is True

    overflow = api.save_custom_profile("", "One too many", "http://x/v1", "m")

    assert overflow["ok"] is False
    assert overflow["error"]["key"] == "error.customProfileLimit"
    assert len(api.settings.custom_api_profiles) == MAX_CUSTOM_PROFILES


def test_save_custom_profile_keeps_the_stored_key_when_the_field_is_blank(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)
    api.save_custom_profile("", "Router", "http://x/v1", "m", "first-key")

    result = api.save_custom_profile("ROUTER", "Router", "http://x/v1", "m", "")
    assert result["ok"] is True
    assert result["profile"]["has_key"] is True
    assert api._active_custom_profile_key() == "first-key"

    # An explicit new key replaces it.
    api.save_custom_profile("ROUTER", "Router", "http://x/v1", "m", "rotated")
    assert api._active_custom_profile_key() == "rotated"


def test_select_custom_profile_switches_the_transport_target(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)
    api.save_custom_profile("", "First", "http://first/v1", "m1", "key-one")
    api.save_custom_profile("", "Second", "http://second/v1", "m2", "key-two")
    # Saving makes the saved profile the active one, so the panel keeps
    # editing what the user just wrote.
    assert api.settings.custom_api_active_id == "SECOND"

    result = api.select_custom_profile("FIRST")

    assert result["ok"] is True
    assert result["active_id"] == "FIRST"
    assert api.settings.custom_api_base_url == "http://first/v1"
    assert api.settings.custom_api_model == "m1"
    assert api._active_custom_profile_key() == "key-one"
    # Selecting a profile is not activation: the choice is the panel's.
    assert api.settings.analysis_provider == "custom"
    assert api.select_custom_profile("MISSING")["error"]["key"] == "error.customProfileMissing"


def test_delete_custom_profile_removes_its_key_and_promotes_the_next(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    env = _isolate_env(tmp_path, monkeypatch)
    api.save_custom_profile("", "First", "http://first/v1", "m1", "key-one")
    api.save_custom_profile("", "Second", "http://second/v1", "m2", "key-two")
    api.select_custom_profile("FIRST")

    result = api.delete_custom_profile("FIRST")

    assert result["ok"] is True
    assert result["deleted"] == "FIRST"
    assert [item["id"] for item in result["profiles"]] == ["SECOND"]
    assert result["active_id"] == "SECOND"
    content = env.read_text(encoding="utf-8")
    assert "CUSTOM_API_KEY_FIRST" not in content
    assert 'CUSTOM_API_KEY_SECOND="key-two"' in content
    assert api._active_custom_profile_key() == "key-two"

    # Deleting the last profile leaves no active id and an empty projection.
    assert api.delete_custom_profile("SECOND")["profiles"] == []
    assert api.settings.custom_api_active_id == ""
    assert api.settings.custom_api_base_url == ""


def test_delete_custom_profile_key_keeps_the_profile(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    env = _isolate_env(tmp_path, monkeypatch)
    api.save_custom_profile("", "Local", "http://localhost:11434/v1", "qwen", "local-key")

    result = api.delete_custom_profile_key("LOCAL")

    assert result["ok"] is True
    assert result["profiles"][0]["has_key"] is False
    assert api.settings.custom_api_profiles[0]["base_url"] == "http://localhost:11434/v1"
    assert "CUSTOM_API_KEY_LOCAL" not in env.read_text(encoding="utf-8")
    assert api._active_custom_profile_key() == ""


def test_migrated_profile_moves_its_key_to_the_canonical_variable(tmp_path, monkeypatch):
    """Profile #1 (migrated) starts on the legacy variable and moves on save."""
    api = _custom_api_bridge(monkeypatch)
    env = _isolate_env(tmp_path, monkeypatch)
    env.write_text('CUSTOM_API_KEY="legacy-key"\n', encoding="utf-8")
    monkeypatch.setenv("CUSTOM_API_KEY", "legacy-key")
    api.settings.custom_api_profiles = [{
        "id": "CUSTOM", "name": "Custom", "base_url": "http://localhost:1234/v1",
        "model": "local-model", "key_env": "CUSTOM_API_KEY",
    }]
    api.settings.custom_api_active_id = "CUSTOM"
    assert api._active_custom_profile_key() == "legacy-key"

    result = api.save_custom_profile("CUSTOM", "Custom", "http://localhost:1234/v1", "local-model", "saved-key")

    assert result["ok"] is True
    content = env.read_text(encoding="utf-8")
    assert 'CUSTOM_API_KEY_CUSTOM="saved-key"' in content
    # The legacy variable is moved, not duplicated: a stale copy would
    # resurface as this profile's key after a later delete.
    assert "CUSTOM_API_KEY=" not in content
    assert api._active_custom_profile_key() == "saved-key"


def test_custom_provider_needs_base_url_and_model(tmp_path, monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)
    api.save_custom_profile("", "Router", "http://localhost:8080/v1", "", "router-key")

    refused = api.set_analysis_provider("custom")

    assert refused == {
        "ok": False,
        "error": {"key": "error.customApiNotConfigured", "params": {}},
    }
    api.save_custom_profile("ROUTER", "Router", "http://localhost:8080/v1", "m")
    assert api.set_analysis_provider("custom") == {"ok": True, "provider": "custom"}


def test_custom_profile_mutations_are_not_locked_by_a_running_pass(tmp_path, monkeypatch):
    """Analysis jobs snapshot their provider at admission (stage 2, 2026-11-27)."""
    api = _custom_api_bridge(monkeypatch)
    _isolate_env(tmp_path, monkeypatch)
    api._transcribing = True

    for call in (
        api.save_custom_profile("", "Router", "http://x/v1", "m"),
        api.select_custom_profile("ROUTER"),
        api.delete_custom_profile("ROUTER"),
        api.delete_custom_profile_key("ROUTER"),
    ):
        assert call.get("error") != {"key": "error.waitCurrentOp", "params": {}}


def test_custom_provider_cannot_activate_before_configuration(monkeypatch):
    api = _custom_api_bridge(monkeypatch)

    result = api.set_analysis_provider("custom")

    assert result == {
        "ok": False,
        "error": {"key": "error.customApiNotConfigured", "params": {}},
    }


def test_analyze_transcript_routes_to_custom_provider_without_key(monkeypatch):
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    seen = {}
    expected = {
        "summary": "Ready",
        "decisions": [],
        "tasks": [],
        "questions": [],
        "chapters": [],
        "model": "local-model",
        "provider": "custom",
    }

    def fake_analysis(segments, key, *, base_url, model, progress, cancel=None,
                      output_language=None, focus=None, disable_reasoning=False,
                      on_event=None):
        seen.update(key=key, base_url=base_url, model=model)
        progress(1, 1)
        return expected

    monkeypatch.setattr("analysis.custom_api.analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Text", speaker="me")]
    api._last_stem = "meeting"
    api._custom_api_key = ""
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]

    result = api.analyze_transcript()

    assert result == {"ok": True}
    assert seen == {
        "key": "",
        "base_url": "http://localhost:1234/v1",
        "model": "local-model",
    }
    assert api._last_analysis["provider"] == "custom"
    assert api._last_analysis["model_name"] == "Local Model"


def test_analyze_transcript_records_the_active_custom_profile_name(monkeypatch):
    """The summary footer names the profile that ran it, not just "Custom".

    Endpoint, model, and key all live per profile, so the result carries the
    active profile's name; two profiles are installed to prove the active one
    wins over the first entry of the list.
    """
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    def fake_analysis(segments, key, *, base_url, model, progress, cancel=None,
                      output_language=None, focus=None, disable_reasoning=False,
                      on_event=None):
        progress(1, 1)
        return {
            "summary": "Ready",
            "decisions": [],
            "tasks": [],
            "questions": [],
            "chapters": [],
            "model": model,
            "provider": "custom",
        }

    monkeypatch.setattr("analysis.custom_api.analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_profiles=[
            {
                "id": "MAIN",
                "name": "Main router",
                "base_url": "http://main/v1",
                "model": "m1",
            },
            {
                "id": "LOCAL",
                "name": "Local GPU",
                "base_url": "http://localhost:1234/v1",
                "model": "local-model",
            },
        ],
        custom_api_active_id="LOCAL",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Text", speaker="me")]
    api._last_stem = "meeting"
    api._custom_api_key = ""
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]

    assert api.analyze_transcript() == {"ok": True}

    assert api._last_analysis["profile_name"] == "Local GPU"


def test_analyze_transcript_records_no_profile_name_for_other_providers(monkeypatch):
    """A Groq run never claims a Custom profile, even while one is installed.

    The profile is provenance for the custom transport only; putting it on a
    Groq result would credit the wrong service in the footer.
    """
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    def fake_analysis(segments, key, **kwargs):
        kwargs["progress"](1, 1)
        return {
            "summary": "Ready",
            "decisions": [],
            "tasks": [],
            "questions": [],
            "chapters": [],
            "model": kwargs["model"],
            "provider": "groq",
        }

    monkeypatch.setattr("analysis.groq.analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="groq",
        groq_analysis_model="groq/compound",
        custom_api_profiles=[
            {
                "id": "LOCAL",
                "name": "Local GPU",
                "base_url": "http://localhost:1234/v1",
                "model": "local-model",
            },
        ],
        custom_api_active_id="LOCAL",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Text", speaker="me")]
    api._last_stem = "meeting"
    api._groq_key = "groq-secret"

    assert api.analyze_transcript() == {"ok": True}

    assert api._last_analysis["provider"] == "groq"
    assert "profile_name" not in api._last_analysis


def test_ask_transcript_routes_to_custom_provider(monkeypatch):
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    seen = {}

    def fake_answer(
        segments, key, question, *, base_url, model, history, progress, cancel=None, on_answer=None
    ):
        seen.update(
            key=key,
            question=question,
            base_url=base_url,
            model=model,
            history=history,
        )
        return {
            "answer": "Friday",
            "not_found": False,
            "evidence": [],
            "model": model,
            "provider": "custom",
        }

    monkeypatch.setattr("analysis.custom_api.answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_job_gen = 0
    api._last_segments = [Segment(0, 1, "We ship on Friday", speaker="them")]
    api._last_stem = "meeting"
    api._custom_api_key = "optional-secret"
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]

    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    result = api.ask_transcript("When do we ship?")

    assert result == {"ok": True, "recent_questions": ["When do we ship?"]}
    assert seen == {
        "key": "optional-secret",
        "question": "When do we ship?",
        "base_url": "http://localhost:1234/v1",
        "model": "local-model",
        "history": [],
    }
    assert api._question_history[0]["answer"]["provider"] == "custom"


def test_analyze_transcript_runs_worker_and_emits_result(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    expected = {
        "summary": "Готово",
        "decisions": [],
        "tasks": [],
        "questions": [],
        "chapters": [],
        "model": "model:free",
    }
    seen = {}

    def fake_analysis(
        segments,
        key,
        model,
        progress,
        allow_data_collection,
        structured_output,
        cancel=None,
        output_language=None,
        focus=None,
        disable_reasoning=False,
        max_chunk_chars=None,
        on_event=None,
    ):
        seen.update(
            segments=segments,
            key=key,
            model=model,
            allow_data_collection=allow_data_collection,
            structured_output=structured_output,
        )
        progress(1, 1)
        return expected

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"

    result = api.analyze_transcript()
    events = api.poll()

    assert result == {"ok": True}
    assert seen["key"] == "sk-or-key"
    assert seen["model"] == "openrouter/free"
    assert seen["allow_data_collection"] is False
    assert seen["structured_output"] is True
    assert api._last_analysis == expected
    assert api._analysis_state == "ready"
    assert any(e["kind"] == "analysis_progress" for e in events)
    assert any(e["kind"] == "analysis_done" and e["payload"] == expected for e in events)


def test_analyze_transcript_requires_key():
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._last_segments = [Segment(0, 1, "Текст")]
    api._openrouter_key = ""

    result = api.analyze_transcript()

    assert result["ok"] is False
    assert result["error"] == {"key": "error.noOpenrouterKey", "params": {}}


def test_ask_transcript_runs_worker_and_appends_history(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    expected = {
        "answer": "В пятницу",
        "not_found": False,
        "evidence": [{
            "timestamp": "00:00:05",
            "speaker": "them",
            "excerpt": "В пятницу",
        }],
        "model": "model:free",
    }
    seen = {}

    def fake_answer(
        segments,
        key,
        question,
        model,
        history,
        progress,
        allow_data_collection,
        structured_output,
        cancel=None,
        max_chunk_chars=None,
        on_answer=None,
    ):
        seen.update(
            key=key,
            question=question,
            model=model,
            history=history,
            allow_data_collection=allow_data_collection,
            structured_output=structured_output,
        )
        progress(1, 1)
        return expected

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = [{"question": "Раньше?", "answer": {"answer": "Да"}}]
    api._question_job_gen = 0
    api._last_segments = [Segment(5, 7, "В пятницу", speaker="them")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"

    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    result = api.ask_transcript("Когда релиз?")
    events = api.poll()

    assert result == {"ok": True, "recent_questions": ["Когда релиз?"]}
    assert seen["question"] == "Когда релиз?"
    assert len(seen["history"]) == 1
    assert seen["allow_data_collection"] is False
    assert seen["structured_output"] is True
    assert api._question_state == "ready"
    assert api._question_history[-1] == {
        "question": "Когда релиз?",
        "answer": expected,
    }
    assert any(e["kind"] == "question_progress" for e in events)
    assert any(e["kind"] == "question_done" for e in events)


def _stale_api(monkeypatch, tmp_path, stem="meeting_left"):
    """An api whose analysis worker will see the workspace as already moved on."""
    import config as config_module
    import output as output_module
    from settings import Settings
    from transcribe.types import Segment

    monkeypatch.setattr(config_module, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(output_module, "OUTPUT_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = stem
    api._openrouter_key = "sk-or-key"
    api._emit_meeting_history = lambda: None
    return api


def test_summary_names_the_current_unsaved_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    payload = {
        "summary": "Итоги", "title": "Релиз в четверг", "model": "model:free",
    }

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return payload

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._meeting_title == "Релиз в четверг"
    contexts = [e["payload"] for e in events if e["kind"] == "meeting_context"]
    assert contexts[-1]["meeting_title"] == "Релиз в четверг"
    assert contexts[-1]["loaded"] is False
    assert not (tmp_path / "meeting_left.meta.json").exists()


def test_summary_keeps_a_manual_pending_title(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    api._meeting_title = "Моё название"

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "title": "Другое", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._meeting_title == "Моё название"
    assert not any(
        e["kind"] == "meeting_context"
        and e["payload"]["meeting_title"] == "Другое"
        for e in events
    )


def test_summary_names_the_open_saved_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_meeting_title

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    api._loaded_stem = "meeting_left"
    api._meeting_title = ""
    history = []
    api._emit_meeting_history = lambda: history.append(True)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "title": "Релиз в четверг", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert load_meeting_title("meeting_left", out_dir=tmp_path) == "Релиз в четверг"
    contexts = [e["payload"] for e in events if e["kind"] == "meeting_context"]
    assert contexts[-1]["meeting_title"] == "Релиз в четверг"
    assert contexts[-1]["loaded"] is True
    assert history


def test_summary_does_not_overwrite_a_saved_meeting_title(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_meeting_title, save_meeting_title

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    save_meeting_title("meeting_left", "Ручное название", out_dir=tmp_path)
    api._loaded_stem = "meeting_left"

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "title": "Другое", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert load_meeting_title("meeting_left", out_dir=tmp_path) == "Ручное название"


def test_stale_summary_names_the_original_saved_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_meeting_title

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1
        return {"summary": "Итоги", "title": "Релиз в четверг", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert load_meeting_title("meeting_left", out_dir=tmp_path) == "Релиз в четверг"


def test_stale_summary_updates_the_loaded_meeting_context(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_meeting_title

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    api._loaded_stem = "meeting_left"

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1
        return {"summary": "Итоги", "title": "Релиз в четверг", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert load_meeting_title("meeting_left", out_dir=tmp_path) == "Релиз в четверг"
    contexts = [e["payload"] for e in events if e["kind"] == "meeting_context"]
    assert contexts[-1]["meeting_title"] == "Релиз в четверг"
    assert contexts[-1]["loaded"] is True


def test_stale_summary_does_not_overwrite_a_saved_meeting_title(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_meeting_title, save_meeting_title

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    save_meeting_title("meeting_left", "Ручное название", out_dir=tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1
        return {"summary": "Итоги", "title": "Другое", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert load_meeting_title("meeting_left", out_dir=tmp_path) == "Ручное название"


def test_stale_summary_leaves_an_unsaved_meeting_alone(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1
        return {"summary": "Итоги", "title": "Релиз в четверг", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert not (tmp_path / "meeting_left.meta.json").exists()


def test_summary_without_a_title_changes_nothing(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert getattr(api, "_meeting_title", "") == ""
    assert not any(e["kind"] == "meeting_context" for e in events)


def test_stale_analysis_autosaves_to_original_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    payload = {
        "summary": "Итоги", "decisions": [], "tasks": [],
        "questions": [], "chapters": [], "model": "model:free",
    }

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1  # the user moved to another meeting mid-flight
        return payload

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._analyzing is False
    assert api._last_analysis is None  # never published to the new workspace
    # The stale worker leaves the workspace's own analysis state untouched.
    assert (tmp_path / "meeting_left.analysis.json").is_file()
    assert (tmp_path / "meeting_left.summary.md").is_file()
    assert any(
        e["kind"] == "status"
        and e["payload"] == {"key": "status.analysisAutosaved",
                             "params": {"stem": "meeting_left"}}
        for e in events
    )


def test_cancelled_analysis_is_not_autosaved_even_when_job_stale(monkeypatch, tmp_path):
    """A user cancel must discard the result even if the job went stale.

    Regression guard: the cancel check must precede the close/stale autosave
    branch, so pressing Cancel and then browsing to another meeting never
    persists the cancelled summary to the original meeting's files.
    """
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1  # the user moved to another meeting mid-flight
        cancel.set()  # ...and pressed Cancel
        return {"summary": "не должно сохраниться", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._analyzing is False
    assert api._analysis_state == "idle"
    # No autosave files for the original meeting.
    assert not (tmp_path / "meeting_left.analysis.json").is_file()
    assert not (tmp_path / "meeting_left.summary.md").is_file()
    # No autosaved status — only the cancel status.
    assert not any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.analysisAutosaved"
        for e in events
    )
    assert any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.analysisCancelled"
        for e in events
    )
    # load_meeting gates "running" on (_analyzing AND _analysis_job_stem == stem).
    # Both must be cleared together after a cancel so the original meeting never
    # resurrects a stuck "running" workspace with no live worker.
    assert api._analyzing is False
    assert api._analysis_job_stem is None


def test_stale_analysis_dropped_when_transcript_unsaved(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)  # no meeting_left.json on disk

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._content_gen += 1
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert api._analyzing is False
    assert api._last_analysis is None
    assert not (tmp_path / "meeting_left.analysis.json").exists()


def test_analysis_publishes_live_when_user_returns_to_same_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)  # _last_stem == "meeting_left"
    # This test pins live publishing versus the STALE autosave; the fresh
    # auto-save has its own tests below.
    api.settings.auto_save_analysis = False
    payload = {"summary": "Итоги", "model": "model:free"}

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        # The user browses to another meeting and then back to this one. That
        # changes the stem transiently but not the transcript content, so the
        # result must still publish here rather than be auto-saved.
        api._last_stem = "other_meeting"
        api._last_stem = "meeting_left"
        return payload

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    assert api._analyzing is False
    assert api._last_analysis == payload  # published to the current workspace
    assert not (tmp_path / "meeting_left.analysis.json").exists()  # not auto-saved


def test_fresh_analysis_autosaves_to_the_open_meeting(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)  # default settings: auto_save_analysis
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    payload = {"summary": "Итоги", "model": "model:free"}

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return payload  # the user stays on this meeting the whole time

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._analyzing is False
    assert api._last_analysis == payload  # still published to the workspace
    assert api._analysis_saved is True
    assert (tmp_path / "meeting_left.analysis.json").is_file()
    assert (tmp_path / "meeting_left.summary.md").is_file()
    assert any(
        e["kind"] == "analysis_saved" and e["payload"] is True
        for e in events
    )
    assert any(
        e["kind"] == "status"
        and e["payload"] == {"key": "status.analysisSaved",
                             "params": {"name": "meeting_left.summary.md"}}
        for e in events
    )


def test_fresh_analysis_autosave_disabled_keeps_manual_save(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    api.settings.auto_save_analysis = False
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._last_analysis is not None
    assert api._analysis_saved is False
    assert any(
        e["kind"] == "analysis_saved" and e["payload"] is False
        for e in events
    )
    assert not (tmp_path / "meeting_left.analysis.json").exists()
    assert any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.analysisReady"
        for e in events
    )


def test_analysis_job_signal_spans_the_run(monkeypatch, tmp_path):
    """`analysis_job` is True from admission to retirement — the sidebar
    chip's anchor that survives the workspace state being re-pointed."""
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    kinds = [(e["kind"], e["payload"]) for e in api.poll()]

    assert ("analysis_job", True) in kinds
    job_true = kinds.index(("analysis_job", True))
    done_idx = next(
        i for i, (kind, payload) in enumerate(kinds)
        if kind == "analysis_done" and payload
    )
    job_false = max(
        i for i, (kind, payload) in enumerate(kinds)
        if kind == "analysis_job" and payload is False
    )
    assert job_true < done_idx < job_false


def test_manual_save_analysis_emits_saved_flag(monkeypatch, tmp_path):
    """The manual Save is what flips `analysis_saved` back to True when the
    auto-save did not run — the frontend's disabled "nothing to save" state."""
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)
    api.settings.auto_save_analysis = False
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    api.poll()
    assert api._analysis_saved is False

    assert api.save_analysis()["ok"] is True
    save_events = api.poll()
    assert api._analysis_saved is True
    assert any(
        e["kind"] == "analysis_saved" and e["payload"] is True
        for e in save_events
    )


def test_fresh_analysis_autosave_skipped_without_saved_transcript(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _stale_api(monkeypatch, tmp_path)  # no meeting_left.json on disk

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}
    events = api.poll()

    assert api._analysis_state == "ready"
    assert not (tmp_path / "meeting_left.analysis.json").exists()
    assert any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.analysisReady"
        for e in events
    )


def test_fresh_analysis_autosave_failure_keeps_ready(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api
    import output as output_module

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    def broken_write(result, stem, out_dir=None):
        raise OSError("disk full")

    monkeypatch.setattr(output_module, "write_analysis", broken_write)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    # The failed write must not fail the job: the result stays ready for a
    # manual Save and the ordinary ready status is announced instead.
    assert api._analysis_state == "ready"
    assert api._last_analysis is not None
    events = api.poll()
    assert any(
        e["kind"] == "status"
        and e["payload"].get("key") == "status.analysisReady"
        for e in events
    )


def test_analysis_progress_suppressed_after_user_leaves(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from pathlib import Path

    api = _stale_api(monkeypatch, Path("."))  # _last_stem == "meeting_left"

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        api._last_stem = "other_meeting"  # user browsed away mid-flight
        progress(1, 2)  # must be suppressed: job no longer current
        api._last_stem = "meeting_left"  # user came back
        progress(2, 2)  # must be emitted again
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    assert api.analyze_transcript() == {"ok": True}

    payloads = [
        e["payload"] for e in api.poll() if e["kind"] == "analysis_progress"
    ]
    assert (1, 2) not in payloads  # suppressed while the user was elsewhere
    assert (2, 2) in payloads  # emitted again once the user returned


def test_autosave_and_delete_serialize_on_output_lock(monkeypatch, tmp_path):
    import output as output_module

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")

    saw_lock_held = {}

    def fake_write_analysis(analysis, stem, out_dir):
        saw_lock_held["write"] = api._output_lock.locked()
        (out_dir / f"{stem}.analysis.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(output_module, "write_analysis", fake_write_analysis)
    api._autosave_stale_analysis({"summary": "x"}, "meeting_left")
    assert saw_lock_held["write"] is True  # check+write happens under the lock

    saw_lock_held.clear()

    def fake_delete(stem, out_dir=None):
        saw_lock_held["delete"] = api._output_lock.locked()
        return []

    monkeypatch.setattr(output_module, "delete_saved_meeting", fake_delete)
    api._last_stem = ""  # deleting a non-current meeting
    api.delete_meeting("meeting_left")
    assert saw_lock_held["delete"] is True  # delete happens under the same lock


def test_stale_question_is_dropped(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from pathlib import Path

    api = _stale_api(monkeypatch, Path("."))

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        api._content_gen += 1  # the user moved on mid-flight
        return {"answer": "Ответ", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    assert api.ask_transcript("Когда?") == {"ok": True, "recent_questions": ["Когда?"]}

    assert api._asking_question is False
    assert api._question_history == []  # answer never reached the new workspace


def test_ask_transcript_validates_question_and_key():
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._last_segments = [Segment(0, 1, "Текст")]
    api._openrouter_key = ""

    assert api.ask_transcript("Что?")["error"] == {
        "key": "error.noOpenrouterKey",
        "params": {},
    }
    api._openrouter_key = "key"
    assert api.ask_transcript("  ")["error"] == {
        "key": "error.emptyQuestion",
        "params": {},
    }


def test_clear_questions_resets_history_and_emits_event():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._question_state = "ready"
    api._question_error = "old"
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]

    api._clear_questions()

    assert api._question_history == []
    assert api._question_state == "idle"
    assert api._question_error == ""
    assert any(e["kind"] == "question_reset" for e in api.poll())


def test_list_openrouter_models_serves_fresh_cache_without_network(monkeypatch):
    from settings import Settings
    import time as time_module

    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "cached/model", "name": "Cached"}]
    api._openrouter_models_cache_at = time_module.monotonic()
    api._openrouter_models_cache_ttl = 300.0
    api._openrouter_key = ""
    api.settings = Settings()
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: pytest.fail("fresh cache must not hit the network"),
    )

    result = api.list_openrouter_models()

    cached_ids = [model["id"] for model in result["models"]]
    assert "cached/model" in cached_ids
    assert result["ok"] is True


def test_list_openrouter_models_refreshes_when_cache_is_stale(monkeypatch):
    from settings import Settings
    import time as time_module

    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "stale/model"}]
    api._openrouter_models_cache_at = time_module.monotonic() - 600
    api._openrouter_models_cache_ttl = 300.0
    api._openrouter_key = ""
    api.settings = Settings()
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: [{"id": "fresh/model", "name": "Fresh"}],
    )

    result = api.list_openrouter_models()

    cached_ids = [model["id"] for model in result["models"]]
    assert "stale/model" not in cached_ids
    assert "fresh/model" in cached_ids


def test_resolve_model_name_uses_cached_catalogue_without_network(monkeypatch):
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [
        {"id": "cohere/north-mini-code:free", "name": "Cohere: North Mini Code (free)"},
    ]
    api._openrouter_models_cache_at = 0.0
    api._openrouter_models_cache_ttl = 300.0
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: pytest.fail("resolve must use cache, not network"),
    )

    assert api._resolve_model_name("cohere/north-mini-code:free") == (
        "Cohere: North Mini Code (free)"
    )


def test_resolve_model_name_falls_back_to_id_when_cache_empty():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = None

    assert api._resolve_model_name("provider/model:free") == "provider/model:free"


def test_resolve_model_name_free_router_stays_locale_agnostic():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = None

    assert api._resolve_model_name("openrouter/free") == "openrouter/free"


def test_resolve_model_name_falls_back_to_id_for_unknown_model():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "other/model", "name": "Other"}]

    assert api._resolve_model_name("unknown/model") == "unknown/model"


# --------------------------------------------------------------------------
# Cancellation (backlog item 1.2)
# --------------------------------------------------------------------------

def _cancel_api(monkeypatch):
    """A minimal WebApi wired for analysis/question cancel tests."""
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_thread = None
    api._analysis_cancel = threading.Event()
    api._analysis_job_gen = 0
    api._closing = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_thread = None
    api._question_cancel = threading.Event()
    api._question_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст встречи", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"
    api._emit_meeting_history = lambda: None
    return api


@pytest.mark.parametrize("outcome", ["cancel", "error"])
def test_summary_refresh_preserves_previous_result_on_failure(monkeypatch, outcome):
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import DeferredThread

    api = _cancel_api(monkeypatch)
    previous = {"summary": "Previous saved summary", "model": "test"}
    api._last_analysis = previous
    api._analysis_saved = True

    def replacement(*args, **kwargs):
        if outcome == "error":
            raise RuntimeError("Provider unavailable")
        return {"summary": "Cancelled replacement", "model": "test"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", replacement)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    assert api.analyze_transcript() == {"ok": True}
    assert api._last_analysis is previous
    assert api._analysis_saved is True
    assert not any(
        event["kind"] in ("analysis_done", "analysis_saved")
        for event in api.poll()
    ), "starting a refresh must not clear the visible saved result"

    if outcome == "cancel":
        api.cancel_analysis()
    api._analysis_thread.target()
    assert api._last_analysis is previous
    assert api._analysis_saved is True
    assert api._analysis_state == ("idle" if outcome == "cancel" else "error")
    assert not any(
        event["kind"] == "analysis_done" for event in api.poll()
    ), "neither a failed nor a late cancelled result may replace the old one"


def test_cancel_analysis_releases_slot_immediately(monkeypatch):
    """cancel_analysis() frees the slot at once, without waiting for the worker.

    The UI gets analysis_state=idle immediately and the slot reopens so a new
    summary can start right away. The still-running worker is told (via the
    cancel event + a job-gen bump) to discard its result later.
    """
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import DeferredThread

    api = _cancel_api(monkeypatch)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        # The worker would normally block on a provider request here; it is
        # deferred, so this body runs only when replayed below.
        return {"summary": "не должно дойти", "model": model}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)

    assert api.analyze_transcript() == {"ok": True}
    assert api._analyzing is True
    api.poll()  # drain the "running" events

    # Cancel: the slot must release synchronously, before the worker returns.
    assert api.cancel_analysis() == {"ok": True}
    assert api._analyzing is False
    assert api._analysis_state == "idle"
    events = api.poll()
    assert any(e["kind"] == "analysis_state" and e["payload"] == "idle" for e in events)
    assert any(
        e["kind"] == "status" and e["payload"].get("key") == "status.analysisCancelled"
        for e in events
    )

    # Later the deferred worker finally returns its result. It must detect it is
    # no longer the active generation and discard silently — no publish, no
    # state change, no second "cancelled" status.
    api._analysis_thread.target()
    late_events = api.poll()
    assert api._analysis_state == "idle"
    assert not any(e["kind"] == "analysis_done" and e["payload"] for e in late_events)


def test_cancel_then_restart_analysis_passes_admission(monkeypatch):
    """After an immediate cancel a new analyze_transcript() starts right away."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from tests.conftest import DeferredThread, ImmediateThread

    api = _cancel_api(monkeypatch)
    api.settings = Settings()
    api._openrouter_key = "sk-or-key"

    # First job: deferred (worker never runs yet), then cancelled immediately.
    monkeypatch.setattr(analysis_module, "analyze_transcript", lambda *a, **k: {})
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    assert api.analyze_transcript() == {"ok": True}
    assert api.cancel_analysis() == {"ok": True}
    api.poll()

    # A brand-new job must be admitted (slot is free) and publish its result.
    payload = {"summary": "новое", "model": "openrouter/free"}
    monkeypatch.setattr(
        analysis_module, "analyze_transcript",
        lambda segments, key, model, progress, allow_data_collection,
        structured_output, cancel=None, output_language=None, focus=None,
        disable_reasoning=False, max_chunk_chars=None, on_event=None: payload,
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    assert api.analyze_transcript() == {"ok": True}
    assert api._analysis_state == "ready"
    assert api._last_analysis == payload


def test_stale_worker_does_not_override_new_job(monkeypatch):
    """A late-returning worker from a cancelled job must not clobber a newer one.

    Regression guard for the core race: job A starts (deferred), is cancelled;
    job B starts and publishes; then A's worker finally returns. A must see its
    generation is stale and stay silent — B's 'ready' state survives.
    """
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import DeferredThread, ImmediateThread

    api = _cancel_api(monkeypatch)

    # Job A: deferred. Capture its thread so we can replay it after B finishes.
    monkeypatch.setattr(
        analysis_module, "analyze_transcript",
        lambda *a, **k: {"summary": "A", "model": "m"},
    )
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    assert api.analyze_transcript() == {"ok": True}
    worker_a = api._analysis_thread
    assert api.cancel_analysis() == {"ok": True}
    api.poll()

    # Job B: runs inline and publishes 'ready'.
    monkeypatch.setattr(
        analysis_module, "analyze_transcript",
        lambda segments, key, model, progress, allow_data_collection,
        structured_output, cancel=None, output_language=None, focus=None,
        disable_reasoning=False, max_chunk_chars=None, on_event=None: {"summary": "B", "model": "m"},
    )
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    assert api.analyze_transcript() == {"ok": True}
    assert api._analysis_state == "ready"
    assert api._last_analysis["summary"] == "B"

    # Now A's worker finally returns. It must NOT overwrite B's result/state.
    api.poll()
    worker_a.target()
    late_events = api.poll()

    assert api._analysis_state == "ready"
    assert api._last_analysis["summary"] == "B"
    assert not any(
        e["kind"] == "analysis_done" and e["payload"]
        and e["payload"].get("summary") == "A"
        for e in late_events
    )


def test_cancel_question_drops_answer_and_resets_to_idle(monkeypatch):
    """cancel_question() frees the slot at once and discards the pending answer."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import DeferredThread

    api = _cancel_api(monkeypatch)

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        return {"answer": "не должно дойти", "model": model}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    assert api.ask_transcript("Когда?") == {"ok": True, "recent_questions": ["Когда?"]}
    assert api._asking_question is True
    api.poll()
    # Capture the deferred worker BEFORE cancel (cancel_question clears the ref).
    worker = api._question_thread

    assert api.cancel_question() == {"ok": True}
    assert api._asking_question is False
    assert api._question_state == "idle"
    events = api.poll()
    assert any(e["kind"] == "question_state" and e["payload"] == "idle" for e in events)
    assert any(
        e["kind"] == "status" and e["payload"].get("key") == "status.questionCancelled"
        for e in events
    )

    # The deferred worker returns later and must discard silently (gen stale).
    worker.target()
    late_events = api.poll()
    assert api._question_state == "idle"
    assert api._question_history == []  # answer discarded
    assert not any(e["kind"] == "question_done" for e in late_events)


def test_question_job_signal_spans_the_run_and_its_cancel(monkeypatch):
    """BUG-038: ``question_job`` is True from admission until the job retires
    (here by cancel), independent of the workspace's question_state."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import DeferredThread

    api = _cancel_api(monkeypatch)

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        return {"answer": "late", "model": model}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    api.ask_transcript("Когда?")
    assert ("question_job", True) in [(e["kind"], e["payload"]) for e in api.poll()]
    assert api._question_job_active is True

    api.cancel_question()
    assert ("question_job", False) in [(e["kind"], e["payload"]) for e in api.poll()]
    assert api._question_job_active is False


def test_question_job_retires_when_its_meeting_left(monkeypatch):
    """A question whose meeting left the workspace frees the chip too."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from pathlib import Path

    api = _stale_api(monkeypatch, Path("."))

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        api._content_gen += 1  # the user moved on mid-flight
        return {"answer": "Ответ", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    api.ask_transcript("Когда?")
    kinds = [(e["kind"], e["payload"]) for e in api.poll()]
    assert kinds.index(("question_job", True)) < kinds.index(("question_job", False))
    assert api._question_job_active is False


def test_background_question_answer_is_saved_to_its_own_meeting(monkeypatch, tmp_path):
    """BUG-038 follow-up: a question whose meeting is no longer open keeps its
    answer in that meeting's chat (like a stale summary) instead of dropping it."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from output import load_qa_history, write_qa_history

    api = _stale_api(monkeypatch, tmp_path)
    (tmp_path / "meeting_left.json").write_text("[]", encoding="utf-8")
    write_qa_history([{"question": "Earlier?", "answer": {"answer": "Yes"}}], "meeting_left",
                     out_dir=tmp_path)

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        api._last_stem = "another_meeting"  # the user opened another meeting
        return {"answer": "Ответ", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])

    api.ask_transcript("Когда?")
    saved = load_qa_history("meeting_left", out_dir=tmp_path)
    assert [entry["question"] for entry in saved] == ["Earlier?", "Когда?"]
    assert api._question_history == [], "the open meeting's chat is untouched"
    assert api._question_job_active is False


def test_cancel_analysis_fresh_event_per_job(monkeypatch):
    """A new analysis job gets a fresh cancel event; stale set() doesn't abort it."""
    import analysis as analysis_module
    import gui.web_api as web_api
    from tests.conftest import ImmediateThread

    api = _cancel_api(monkeypatch)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        # If the event were stale-set from a previous run, this would raise.
        assert not cancel.is_set(), "cancel event must be fresh per job"
        progress(1, 1)
        return {"summary": "ОК", "model": model}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)

    # Simulate a leftover set() from a prior cancelled run.
    api._analysis_cancel.set()
    assert api.analyze_transcript() == {"ok": True}
    assert api._analysis_state == "ready"


def test_prepare_close_sets_analysis_and_question_cancel(monkeypatch):
    """prepare_close() signals in-flight analysis/question to abort at next checkpoint."""
    api = _cancel_api(monkeypatch)
    api._analysis_cancel.clear()
    api._question_cancel.clear()
    # Minimal fields prepare_close touches.
    api._local_setup_cancel = threading.Event()
    api._input_choices = []
    api._loopback_choices = []
    api.settings.loopback_auto = True
    api._persist_settings = lambda: None

    api.prepare_close()

    assert api._analysis_cancel.is_set()
    assert api._question_cancel.is_set()


def test_analyze_transcript_forwards_focus_to_provider(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    expected = {
        "summary": "Готово",
        "decisions": [], "tasks": [], "questions": [], "chapters": [],
        "model": "model:free",
    }
    seen = {}

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None, focus=None, disable_reasoning=False,
                      max_chunk_chars=None, on_event=None):
        seen.update(segments=segments, key=key, focus=focus)
        progress(1, 1)
        return expected

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"

    result = api.analyze_transcript({
        "sections": ["tasks"],
        "emphasis": "detailed",
        "instructions": "подчеркни дедлайны",
    })

    assert result == {"ok": True}
    assert seen["focus"] == {
        "sections": ["tasks"],
        "emphasis": "detailed",
        "instructions": "подчеркни дедлайны",
    }

    # A malformed focus is normalized instead of crashing the worker.
    seen.clear()
    assert api.analyze_transcript({"sections": "nope", "emphasis": None}) == {"ok": True}
    assert seen["focus"] == {"sections": [], "emphasis": "standard", "instructions": ""}


def test_set_analysis_focus_default_persists_and_emits(monkeypatch):
    import gui.web_api as web_api
    from settings import Settings

    saved = {}
    monkeypatch.setattr("gui.web_api.save", lambda settings: saved.update(focus=settings.analysis_focus))
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()

    result = api.set_analysis_focus_default(["tasks", "bogus"], "concise")

    assert result["ok"] is True
    assert api.settings.analysis_focus == {"sections": ["tasks"], "emphasis": "concise"}
    assert saved["focus"] == api.settings.analysis_focus
    assert any(
        e["kind"] == "settings"
        and e["payload"]["analysis_focus"] == api.settings.analysis_focus
        for e in api.poll()
    )


# --------------------------------------------------------------------------
# Cancel/publish ordering regression (cancel sets the event inside the lock
# so a worker passing its own lock block can never then publish a 'ready'
# result that clobbers the 'idle' state the cancel just emitted).
# --------------------------------------------------------------------------

class _CancelOrderLock:
    """A wrapper around an RLock that records whether the protected critical
    section released the lock before setting a watched event.

    Used to verify the cancel/publish happens-before invariant: a cancel must
    set its event BEFORE releasing the state lock, so any worker that acquired
    the same lock afterwards (or is already past it and reaches its
    ``cancel.is_set()`` checkpoint) observes a set event and takes the cancel
    path instead of publishing.
    """

    def __init__(self, inner, event):
        self._inner = inner
        self._event = event
        self.released_before_event = False

    def __enter__(self):
        self._inner.acquire()
        return self

    def __exit__(self, *exc):
        if not self._event.is_set():
            self.released_before_event = True
        self._inner.release()
        return False


def test_cancel_analysis_sets_event_before_releasing_lock(monkeypatch):
    """cancel_analysis() must set the cancel event while the lock is held.

    Regression for the cancel/publish race: the worker reaches its
    ``cancel.is_set()`` checkpoint right after releasing the lock, so if the
    cancel set the event only AFTER releasing its lock, the worker could slip
    through the window and publish a 'ready' result that clobbers the emitted
    'idle'. Setting the event under the same lock makes the order
    happens-before and closes the window.
    """
    api = _cancel_api(monkeypatch)
    api._analyzing = True  # pretend a worker is mid-flight
    api._analysis_job_stem = "meeting"

    watched = _CancelOrderLock(threading.RLock(), api._analysis_cancel)
    api._transcribe_state_lock = watched

    assert api.cancel_analysis() == {"ok": True}

    assert api._analyzing is False
    assert api._analysis_state == "idle"
    assert api._analysis_cancel.is_set()
    # The critical section must not have released the lock before the event
    # was set — that is the invariant the fix enforces.
    assert watched.released_before_event is False, (
        "cancel_analysis() released the state lock before setting the cancel "
        "event; a worker passing its own lock block could then publish a "
        "'ready' result that clobbers the emitted 'idle'."
    )


def test_cancel_question_sets_event_before_releasing_lock(monkeypatch):
    """cancel_question() must set the cancel event while the lock is held.

    Symmetric regression guard to ``cancel_analysis`` for the Q&A path.
    """
    api = _cancel_api(monkeypatch)
    api._asking_question = True
    api._question_job_stem = "meeting"
    api._question_thread = object()

    watched = _CancelOrderLock(threading.RLock(), api._question_cancel)
    api._transcribe_state_lock = watched

    assert api.cancel_question() == {"ok": True}

    assert api._asking_question is False
    assert api._question_state == "idle"
    assert api._question_cancel.is_set()
    assert watched.released_before_event is False, (
        "cancel_question() released the state lock before setting the cancel "
        "event; a worker passing its own lock block could then publish a "
        "'ready' answer that clobbers the emitted 'idle'."
    )


# --------------------------------------------------------------------------
# Live summary phases (`analysis_phase` bridge event)
# --------------------------------------------------------------------------

class _FakeClock:
    """Deterministic ``time.monotonic`` stand-in advancing by a fixed step."""

    def __init__(self, step):
        self._step = step
        self._now = 0.0

    def monotonic(self):
        self._now += self._step
        return self._now


def _phase_api(monkeypatch, tmp_path):
    """A minimal openrouter-provider WebApi wired for analysis worker tests.

    ``OUTPUT_DIR`` is redirected to ``tmp_path`` so the live-publish autosave
    can never touch (or be gated by) the developer's real ``output/`` data.
    """
    import config as config_module
    import gui.web_api as web_api
    import output as output_module
    from settings import Settings
    from transcribe.types import Segment

    monkeypatch.setattr(config_module, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(output_module, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.settings.auto_save_analysis = False
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"
    return api


def _phase_payloads(api):
    return [
        event["payload"]
        for event in api.poll()
        if event["kind"] == "analysis_phase"
    ]


def test_analysis_phase_passes_whitelist_and_lands_send_event(monkeypatch, tmp_path):
    import analysis as analysis_module
    from gui.web_api import _TRANSCRIPTION_CONTROL_EVENTS

    # The event must survive the workspace-generation queue drops, which keep
    # only whitelisted control events.
    assert "analysis_phase" in _TRANSCRIPTION_CONTROL_EVENTS

    api = _phase_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"phase": "send", "part": 1, "parts": 2})
        progress(1, 2)
        on_event({"phase": "merge"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    assert {"phase": "send", "part": 1, "parts": 2} in phases
    assert {"phase": "merge"} in phases


def test_analysis_phase_emits_windows_and_written_counter(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _phase_api(monkeypatch, tmp_path)
    # Every delta lands a full fake-second apart, so each passes the ≤4/s
    # throttle — yet the 1 Hz rate stays under the bound, and the final
    # window/counter values are observable without any real timing.
    monkeypatch.setattr(web_api, "time", _FakeClock(step=1.0))

    texts = ["a" * 200, "b" * 200, "c" * 200]  # 600 chars concatenated

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"type": "reset", "text": ""})
        for text in texts:
            on_event({"type": "reasoning", "text": text})
        on_event({"type": "content", "text": "hello "})
        on_event({"type": "content", "text": "world"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    reasoning = [p for p in phases if p.get("type") == "reasoning"]
    assert len(reasoning) == 3
    # Each emission carries the full rolling window, capped at the last 350
    # characters of everything reasoned so far.
    assert all(len(p["text"]) <= 350 for p in reasoning)
    assert reasoning[-1]["text"] == ("".join(texts))[-350:]

    content = [p for p in phases if p.get("type") == "content"]
    assert content
    assert content[-1]["written"] == len("hello world")


def test_analysis_phase_reasoning_carries_part_progress(monkeypatch, tmp_path):
    """Reasoning deltas name the part they belong to, so a restored card can
    meter the run even when the coarse `send` event predates it."""
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _phase_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "time", _FakeClock(step=1.0))

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"phase": "send", "part": 2, "parts": 3})
        on_event({"type": "reasoning", "text": "thinking"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    reasoning = [
        p for p in _phase_payloads(api) if p.get("type") == "reasoning"
    ]
    assert reasoning
    assert reasoning[-1]["part"] == 2
    assert reasoning[-1]["parts"] == 3


def test_analysis_phase_throttles_to_four_per_second(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _phase_api(monkeypatch, tmp_path)
    # 60 deltas × 0.05 s = a 3 s burst on the fake clock; at ≤4 emissions/s
    # no more than ~12 may leave the bridge.
    monkeypatch.setattr(web_api, "time", _FakeClock(step=0.05))

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"type": "reset", "text": ""})
        for _ in range(60):
            on_event({"type": "reasoning", "text": "x"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    reasoning = [
        p for p in _phase_payloads(api) if p.get("type") == "reasoning"
    ]
    assert 1 <= len(reasoning) <= 12  # 3 s of fake time at ≤4/s
    assert len(reasoning) < 60  # throttled: not one emission per delta


def test_analysis_phase_reset_discards_window_and_counter(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _phase_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "time", _FakeClock(step=1.0))

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"type": "reset", "text": ""})
        on_event({"type": "reasoning", "text": "abc"})
        on_event({"type": "content", "text": "xyz"})
        on_event({"type": "reset", "text": ""})  # adaptive retry: start over
        on_event({"type": "reasoning", "text": "de"})
        on_event({"type": "content", "text": "fg"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    reasoning = [p["text"] for p in phases if p.get("type") == "reasoning"]
    # First attempt's window was emitted, then the reset dropped it: the
    # post-reset window reflects only the second attempt's text.
    assert reasoning == ["abc", "de"]
    written = [p["written"] for p in phases if p.get("type") == "content"]
    assert written == [3, 2]  # counter restarts at the reset too


def test_analysis_phase_counter_is_cumulative_across_parts(monkeypatch, tmp_path):
    import analysis as analysis_module
    import gui.web_api as web_api

    api = _phase_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api, "time", _FakeClock(step=1.0))

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        # Part 1 accepts 3 characters, part 2 adds 2, the merge pass adds 1,
        # then the merge is retried: only the retried pass restarts.
        on_event({"phase": "send", "part": 1, "parts": 2})
        on_event({"type": "reset", "text": ""})
        on_event({"type": "content", "text": "abc"})
        on_event({"phase": "send", "part": 2, "parts": 2})
        on_event({"type": "reset", "text": ""})  # new attempt, not a retry
        on_event({"type": "content", "text": "de"})
        on_event({"phase": "merge"})
        on_event({"type": "reset", "text": ""})
        on_event({"type": "content", "text": "f"})
        on_event({"type": "reset", "text": ""})  # retry of the merge pass
        on_event({"type": "content", "text": "gh"})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    written = [p["written"] for p in phases if p.get("type") == "content"]
    # Parts and the merge add up (3, 3+2, 3+2+1); the merge retry discards
    # only its own partial pass (3+2+2).
    assert written == [3, 5, 6, 7]


def test_analysis_phase_unknown_delta_type_is_ignored(monkeypatch, tmp_path):
    import analysis as analysis_module

    api = _phase_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"type": "hologram", "text": "from the future"})
        on_event({"phase": "send", "part": 1, "parts": 1})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    assert all(p.get("type") != "hologram" for p in phases)
    assert {"phase": "send", "part": 1, "parts": 1} in phases
    assert api._analysis_state == "ready"  # no crash, result still published


def test_analysis_phase_finalize_arrives_before_the_published_result(monkeypatch, tmp_path):
    import analysis as analysis_module

    api = _phase_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"phase": "send", "part": 1, "parts": 1})
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    events = [
        (event["kind"], event["payload"]) for event in api.poll()
    ]
    finalize_index = events.index(("analysis_phase", {"phase": "finalize"}))
    done_index = next(
        i for i, (kind, payload) in enumerate(events)
        if kind == "analysis_done" and payload
    )
    assert finalize_index < done_index


def test_analysis_phase_resets_to_idle_on_error(monkeypatch, tmp_path):
    import analysis as analysis_module

    api = _phase_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"phase": "send", "part": 1, "parts": 1})
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    # The last phase event is the error path's idle reset (after the send).
    assert phases[-1] == {"phase": "idle"}
    assert api._analysis_state == "error"


def test_analysis_phase_callback_failure_does_not_kill_generation(monkeypatch, tmp_path):
    import analysis as analysis_module

    api = _phase_api(monkeypatch, tmp_path)
    original_put = api._put

    def exploding_put(kind, payload):
        # Poison exactly the puts the on_event callback itself makes (delta
        # events); worker-body puts (finalize/idle) keep flowing.
        if kind == "analysis_phase" and (
            "type" in payload or payload.get("phase") in ("send", "merge")
        ):
            raise RuntimeError("bridge queue is dead")
        original_put(kind, payload)

    api._put = exploding_put

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        # The callback swallows the broken _put: the transport must never
        # see an exception, or the paid generation dies.
        on_event({"phase": "send", "part": 1, "parts": 1})
        on_event({"type": "reset", "text": ""})
        on_event({"type": "reasoning", "text": "thinking"})
        progress(1, 1)
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}
    api.poll()  # drains fine: non-phase puts went through the original queue

    assert api._analysis_state == "ready"
    assert api._last_analysis["summary"] == "Итоги"


def test_analysis_phase_suppressed_after_user_leaves(monkeypatch, tmp_path):
    """Phase events obey the same meeting-currency gate as progress events."""
    import analysis as analysis_module

    api = _phase_api(monkeypatch, tmp_path)

    def fake_analysis(segments, key, model, progress, allow_data_collection,
                      structured_output, cancel=None, output_language=None,
                      focus=None, disable_reasoning=False, max_chunk_chars=None,
                      on_event=None):
        on_event({"phase": "send", "part": 1, "parts": 2})  # visible
        api._last_stem = "other_meeting"  # user browsed away mid-flight
        on_event({"phase": "merge"})  # must be suppressed
        api._last_stem = "meeting"  # user came back
        on_event({"phase": "send", "part": 2, "parts": 2})  # emitted again
        return {"summary": "Итоги", "model": "model:free"}

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)

    assert api.analyze_transcript() == {"ok": True}

    phases = _phase_payloads(api)
    assert {"phase": "merge"} not in phases
    assert {"phase": "send", "part": 1, "parts": 2} in phases
    assert {"phase": "send", "part": 2, "parts": 2} in phases


def test_ask_transcript_remembers_recent_questions(monkeypatch, tmp_path):
    """Every admitted ask joins the ring: newest first, case-insensitive dedupe.

    The real sidecar function runs against a temp file — the bridge must call
    the seam and hand the fresh ring back to the UI.
    """
    import analysis as analysis_module
    import gui.web_api as web_api
    import settings as settings_module
    from settings import Settings
    from transcribe.types import Segment

    def fake_answer(segments, key, question, model, history, progress,
                    allow_data_collection, structured_output, cancel=None,
                    max_chunk_chars=None, on_answer=None):
        return {"answer": "Ответ", "model": "model:free"}

    ring_path = tmp_path / "recent_questions.json"
    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(
        web_api,
        "record_recent_question",
        lambda q: settings_module.record_recent_question(q, ring_path),
    )

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "key"

    result = api.ask_transcript("Когда релиз?")
    api.ask_transcript("  КОГДА релиз?  ")
    api.ask_transcript("Кто виноват?")

    # The case-variant repeat collapses into one entry, keeping the newest
    # spelling; the fresh question lands on top.
    assert settings_module.load_recent_questions(ring_path) == [
        "Кто виноват?", "КОГДА релиз?",
    ]
    assert result["recent_questions"] == ["Когда релиз?"]



def test_set_openrouter_model_ignores_running_analysis_jobs(monkeypatch):
    """A running summary/Q&A must not block analysis-model picks: both
    snapshot their model at admission, so the pick can land mid-flight."""
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: [{"id": "example/model:free", "is_free": True}],
    )
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._transcribing = False
    api._batch_running = False
    api._saving_recording = False
    api._local_setup_thread = None
    api._analyzing = True
    api._asking_question = True

    result = api.set_openrouter_model("example/model:free")

    assert result == {"ok": True, "model": "example/model:free"}
    assert api.settings.openrouter_model == "example/model:free"

    # Neither a live recording nor a final pass locks the pick (stage 2,
    # 2026-11-27): no transcription reads the analysis provider.
    api.session = object()
    assert api.set_openrouter_model("example/model:free")["ok"] is True
    api.session = None
    api._transcribing = True
    assert api.set_openrouter_model("example/model:free")["ok"] is True


def test_ai_helper_choice_is_allowed_during_a_recording(monkeypatch):
    # The sidebar's AI-helper picker works while capture runs: live questions
    # and interview answers read the provider at admission, so the next ask
    # simply uses the new choice.
    api = _custom_api_bridge(monkeypatch)
    api.session = object()
    api._asking_question = True

    assert api.set_analysis_provider("groq") == {"ok": True, "provider": "groq"}
    assert api.set_groq_analysis_model(api.settings.groq_analysis_model)["ok"] is True
    assert api.set_analysis_provider("openrouter") == {"ok": True, "provider": "openrouter"}
    assert api.settings.analysis_provider == "openrouter"


@pytest.mark.parametrize("busy", ["_transcribing", "_saving_recording", "_batch_running"])
def test_ai_helper_choice_does_not_wait_for_save_final_pass_or_batch(monkeypatch, busy):
    # Stage 2 (2026-11-27): none of them reads the analysis provider.
    api = _custom_api_bridge(monkeypatch)
    setattr(api, busy, True)

    assert api.set_analysis_provider("groq") == {"ok": True, "provider": "groq"}
    assert api.settings.analysis_provider == "groq"


def test_capture_still_locks_ordinary_configuration(monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    api.session = object()

    from gui.webapi.admission import Action

    assert api._admit(Action.CAPTURE_CONFIG).ok is False
    assert api._admit(Action.ENGINE_CONFIG).ok is False
    assert api._admit(Action.AI_SWITCH).ok is True
