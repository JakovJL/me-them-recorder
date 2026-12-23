"""Naming a meeting with one small request, without a summary."""
from __future__ import annotations

import json
import queue
import threading

import pytest

from analysis import core
from gui.web_api import WebApi
from settings import Settings
from transcribe.types import Segment


def _reply(title):
    return {"choices": [{"message": {"content": json.dumps({"title": title})}}]}


def _generate(segments, reply=_reply("Release plan"), **kwargs):
    sent = []

    def request_json(payload, key):
        sent.append(payload)
        return reply

    title = core.generate_title(
        segments,
        "key",
        "vendor/model",
        provider=kwargs.pop("provider", "openrouter"),
        request_json=request_json,
        model_validator=str,
        **kwargs,
    )
    return title, sent


def test_title_request_is_small_single_and_without_reasoning():
    title, sent = _generate(
        [Segment(0, 1, "Ship on Friday", speaker="me")],
        reply=_reply('  "Release plan"  '),
        output_language="ru",
    )

    assert title == "Release plan"
    assert len(sent) == 1
    system, user = (message["content"] for message in sent[0]["messages"])
    assert "Write the title in Russian" in system
    assert "Ship on Friday" in user
    assert sent[0]["reasoning"] == {"enabled": False}
    assert sent[0]["provider"] == {"data_collection": "deny", "require_parameters": True}
    assert sent[0]["response_format"]["json_schema"]["schema"]["required"] == ["title"]


def test_long_transcript_is_sampled_from_start_middle_and_end():
    segments = [
        Segment(index, index + 1, f"line-{index:04d} " + "x" * 80, speaker="me")
        for index in range(1000)
    ]

    _, sent = _generate(segments, provider="groq")

    user = sent[0]["messages"][1]["content"]
    assert len(user) < core.MAX_TITLE_SAMPLE_CHARS + 100
    for marker in ("line-0000", "line-0500", "line-0999"):
        assert marker in user


def test_reply_without_a_title_is_an_error(monkeypatch):
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)

    with pytest.raises(core.AnalysisError):
        _generate([Segment(0, 1, "hi", speaker="me")], reply=_reply("  "))


def _api(**overrides):
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.RLock()
    api._meeting_title = ""
    api._them_name = ""
    api._meeting_glossary = []
    api._last_segments = [Segment(0, 1, "Ship on Friday", speaker="me")]
    api._last_stem = "open"
    api._loaded_stem = "open"
    api._last_mode = "call"
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._openrouter_key = "key"
    api._openrouter_supports_structured_output = lambda model: True
    api._emit_meeting_history = lambda: None
    for key, value in overrides.items():
        setattr(api, key, value)
    return api


def _saved(out_dir, stem="open", title=""):
    from output import save_meeting_title

    (out_dir / f"{stem}.json").write_text("[]", encoding="utf-8")
    if title:
        save_meeting_title(stem, title, out_dir=out_dir)


def _provider(monkeypatch, title="Release plan", during=lambda: None):
    def request_json(payload, api_key, **kwargs):
        during()
        return _reply(title)

    monkeypatch.setattr("analysis.openrouter._request_json", request_json)


def _title_on_disk(out_dir, stem="open"):
    from output import load_meeting_title

    return load_meeting_title(stem, out_dir=out_dir)


def _context_titles(api):
    return [
        event["payload"]["meeting_title"]
        for event in api.poll()
        if event["kind"] == "meeting_context"
    ]


def test_requested_title_replaces_the_saved_one_without_a_summary(
    monkeypatch, isolated_output_dir
):
    api = _api()
    _saved(isolated_output_dir, title="Old name")
    _provider(monkeypatch)

    result = api.generate_meeting_title()

    assert result == {"ok": True, "applied": True, "meeting_title": "Release plan"}
    assert _title_on_disk(isolated_output_dir) == "Release plan"
    assert _context_titles(api) == ["Release plan"]
    assert not list(isolated_output_dir.glob("*.summary*"))


def test_unsaved_meeting_keeps_the_title_until_save(monkeypatch, isolated_output_dir):
    api = _api(_loaded_stem=None)
    _provider(monkeypatch)

    assert api.generate_meeting_title()["applied"] is True
    assert api._meeting_title == "Release plan"
    assert _context_titles(api) == ["Release plan"]


def test_title_typed_while_the_request_runs_wins(monkeypatch, isolated_output_dir):
    from output import save_meeting_title

    api = _api()
    _saved(isolated_output_dir)
    _provider(
        monkeypatch,
        during=lambda: save_meeting_title("open", "Mine", out_dir=isolated_output_dir),
    )

    assert api.generate_meeting_title()["applied"] is False
    assert _title_on_disk(isolated_output_dir) == "Mine"


def test_meeting_left_during_the_request_still_gets_its_title(
    monkeypatch, isolated_output_dir
):
    api = _api()
    _saved(isolated_output_dir)

    def open_another():
        api._last_stem = api._loaded_stem = "other"

    _provider(monkeypatch, during=open_another)

    assert api.generate_meeting_title()["applied"] is True
    assert _title_on_disk(isolated_output_dir) == "Release plan"
    assert _context_titles(api) == []


@pytest.mark.parametrize(
    ("overrides", "key"),
    [
        ({"_last_segments": []}, "error.noTranscript"),
        ({"_last_transcript_is_draft": True}, "error.draftNotFinal"),
        ({"_openrouter_key": ""}, "error.noOpenrouterKey"),
        ({"_analyzing": True}, "error.waitCurrentOp"),
        ({"_titling": True}, "error.waitCurrentOp"),
    ],
)
def test_title_request_is_refused(overrides, key, isolated_output_dir):
    result = _api(**overrides).generate_meeting_title()

    assert result["ok"] is False
    assert result["error"]["key"] == key


def test_provider_failure_leaves_the_title_and_frees_the_slot(
    monkeypatch, isolated_output_dir
):
    api = _api()
    _saved(isolated_output_dir, title="Old name")

    def fail(*args, **kwargs):
        raise core.AnalysisError("offline")

    monkeypatch.setattr("analysis.openrouter._request_json", fail)

    assert api.generate_meeting_title()["ok"] is False
    assert _title_on_disk(isolated_output_dir) == "Old name"
    _provider(monkeypatch)
    assert api.generate_meeting_title()["applied"] is True
