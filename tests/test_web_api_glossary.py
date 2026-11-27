import copy
import json
import queue
import threading
from types import SimpleNamespace

import pytest

import gui.web_api as web_api_module
import output
from gui.web_api import WebApi, _msg
from templates import find_template
from transcribe.types import Segment


def _api(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr("gui.web_api.save_templates", lambda store: None)
    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    api._events = queue.Queue()
    api._templates = {"version": 1, "templates": []}
    api._templates_lock = threading.RLock()
    api._transcribe_state_lock = threading.RLock()
    api._content_gen = 0
    api._last_segments_raw = []
    api._last_analysis = None
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._transcript_content_dirty = False
    return api


def _events(api):
    return {ev["kind"]: ev["payload"] for ev in api.poll()}


def _template_store(api):
    return {
        "version": 1,
        "templates": [
            {"name": "Acme", "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}]},
            {"name": "Second", "terms": ["Alpha"]},
        ],
    }


# ------------------------------------------------------------ glossary templates


def test_templates_snapshot_is_a_copy_not_a_live_reference(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    snapshot = api._templates_snapshot()

    assert snapshot == api._templates["templates"]
    snapshot.append({"name": "mutated", "terms": []})
    assert len(api._templates["templates"]) == 2


@pytest.mark.parametrize("name,collision", [("Acme Club", " acme   club "), ("Straße", "STRASSE")])
def test_new_template_save_checks_backend_identity_before_overwrite(monkeypatch, name, collision):
    api = _api(monkeypatch)
    assert api.save_glossary_template(name, ["Original"], False)["ok"]
    before = copy.deepcopy(api._templates)
    api.poll()
    refused = api.save_glossary_template(collision, ["Replacement"], False)
    assert refused == {
        "ok": False, "error": _msg("error.templateNameExists"), "existing_name": name,
    }
    assert api._templates == before
    assert api.poll() == []
    assert api.save_glossary_template(collision, ["Replacement"], True)["ok"]
    assert len(api._templates["templates"]) == 1
    assert api._templates["templates"][0]["terms"] == ["Replacement"]


def test_save_glossary_template_creates_normalizes_and_emits(monkeypatch):
    api = _api(monkeypatch)

    result = api.save_glossary_template("  Acme ", [" Acme Corp ", {"term": "митап", "variants": ["митап", "митинг"]}])

    assert result["ok"] is True
    assert result["template"] == {
        "name": "Acme",
        "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
    }
    assert api._templates["templates"] == [result["template"]]
    events = _events(api)
    assert events["glossary_templates"]["templates"] == [result["template"]]


def test_save_glossary_template_keeps_prompt_flag(monkeypatch):
    api = _api(monkeypatch)

    result = api.save_glossary_template("Acme", [
        {"term": "митап", "variants": ["митинг"], "prompt": False},
        "Alpha",
    ])

    assert result["ok"] is True
    assert result["template"]["terms"] == [
        {"term": "митап", "variants": ["митинг"], "prompt": False},
        "Alpha",
    ]
    assert api._templates["templates"][0]["terms"] == result["template"]["terms"]


def test_save_glossary_template_replaces_same_name_keeping_position(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    result = api.save_glossary_template("second", ["Beta"])

    assert result["ok"] is True
    assert [t["name"] for t in api._templates["templates"]] == ["Acme", "second"]
    assert api._templates["templates"][1]["terms"] == ["Beta"]


def test_save_glossary_template_rejects_invalid_names(monkeypatch):
    api = _api(monkeypatch)

    assert api.save_glossary_template("   ", ["x"])["error"]["key"] == "error.templateNameEmpty"
    assert api.save_glossary_template("x" * 65, ["x"])["error"]["key"] == "error.templateNameTooLong"
    assert api._templates["templates"] == []


def test_save_glossary_template_allowed_during_a_recording(monkeypatch):
    # Stage 2 (2026-11-27): applied terms are copies, so no running work reads
    # the template store.
    api = _api(monkeypatch)
    api.session = SimpleNamespace()

    result = api.save_glossary_template("Acme", ["x"])

    assert result["ok"] is True
    assert [t["name"] for t in api._templates["templates"]] == ["Acme"]


def test_global_glossary_stays_locked_during_a_recording(monkeypatch):
    # Owner decision 2026-11-27: the final pass reads it at Stop.
    api = _api(monkeypatch)
    api.session = SimpleNamespace()

    result = api.set_glossary(["x"])

    assert result["ok"] is False


def test_save_glossary_template_failure_returns_error(monkeypatch):
    api = _api(monkeypatch)

    def boom(store):
        raise OSError("disk full")

    monkeypatch.setattr("gui.web_api.save_templates", boom)

    result = api.save_glossary_template("Acme", ["x"])

    # Mirrors set_glossary: the in-memory store reflects the attempted change
    # (so a later re-save persists it); the error tells the user it is not on
    # disk yet.
    assert result["ok"] is False
    assert result["error"]["key"] == "error.templateSaveFailed"
    assert api._templates["templates"] == [{"name": "Acme", "terms": ["x"]}]


def test_save_glossary_template_never_writes_local_templates(monkeypatch):
    api = _api(monkeypatch)
    api._local_template_names = {"qa (русский)"}
    api._templates = {
        "version": 1,
        "templates": [
            {"name": "QA (Русский)", "terms": ["тест-кейс"]},
            {"name": "Shared", "terms": ["Alpha"]},
        ],
    }
    saved = {}

    def capture(store):
        saved["store"] = store

    monkeypatch.setattr("gui.web_api.save_templates", capture)

    result = api.save_glossary_template("New", ["Beta"])

    # The in-memory working store keeps the merged local template, but the
    # shared file on disk never receives it (private terms stay out of the repo).
    assert result["ok"] is True
    assert {t["name"] for t in api._templates["templates"]} == {
        "QA (Русский)", "Shared", "New"
    }
    assert [t["name"] for t in saved["store"]["templates"]] == ["Shared", "New"]


def test_local_overlay_cannot_delete_shadowed_shared_template(monkeypatch):
    api = _api(monkeypatch)
    api._shared_templates = {
        "version": 1,
        "templates": [{"name": "QA", "terms": ["shared"]}],
    }
    api._local_templates = {
        "version": 1,
        "templates": [{"name": "qa", "terms": ["private"]}],
    }
    api._rebuild_template_overlay()
    saved = []
    monkeypatch.setattr(
        "gui.web_api.save_templates",
        lambda store, path=None: saved.append((store, path)),
    )

    result = api.save_glossary_template("New", ["Beta"])

    assert result["ok"] is True
    assert saved[0][1] is None
    assert saved[0][0]["templates"] == [
        {"name": "QA", "terms": ["shared"]},
        {"name": "New", "terms": ["Beta"]},
    ]
    assert api._templates_snapshot()[0]["terms"] == ["private"]


def test_renaming_local_template_writes_only_local_store(monkeypatch):
    api = _api(monkeypatch)
    api._shared_templates = _template_store(api)
    api._local_templates = {
        "version": 1,
        "templates": [{"name": "Private", "terms": ["secret"]}],
    }
    api._rebuild_template_overlay()
    saved = []
    monkeypatch.setattr(
        "gui.web_api.save_templates",
        lambda store, path=None: saved.append((store, path)),
    )

    result = api.rename_glossary_template("Private", "Personal")

    assert result["ok"] is True
    assert len(saved) == 1
    assert str(saved[0][1]).endswith("templates.local.json")
    assert saved[0][0]["templates"] == [
        {"name": "Personal", "terms": ["secret"]}
    ]
    assert find_template(api._shared_templates, "Private") is None


def test_rename_glossary_template_renames_keeping_terms(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    result = api.rename_glossary_template("acme", "Acme kickoff")

    assert result["ok"] is True
    assert result["template"]["name"] == "Acme kickoff"
    assert result["template"]["terms"] == api._templates["templates"][0]["terms"]
    events = _events(api)
    assert events["glossary_templates"]["templates"][0]["name"] == "Acme kickoff"


def test_rename_glossary_template_allows_case_variant_of_self(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    result = api.rename_glossary_template("Acme", "ACME")

    assert result["ok"] is True
    assert [t["name"] for t in api._templates["templates"]] == ["ACME", "Second"]


def test_rename_glossary_template_rejects_missing_and_collision(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    missing = api.rename_glossary_template("nope", "New")
    assert missing["ok"] is False
    assert missing["error"]["key"] == "error.templateNotFound"

    collision = api.rename_glossary_template("Acme", "second")
    assert collision["ok"] is False
    assert collision["error"]["key"] == "error.templateNameExists"

    empty = api.rename_glossary_template("Acme", "  ")
    assert empty["error"]["key"] == "error.templateNameEmpty"

    too_long = api.rename_glossary_template("Acme", "y" * 65)
    assert too_long["error"]["key"] == "error.templateNameTooLong"


def test_delete_glossary_template_removes_and_is_idempotent(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    first = api.delete_glossary_template("acme")
    assert first == {"ok": True, "deleted": True}
    assert [t["name"] for t in api._templates["templates"]] == ["Second"]
    assert _events(api)["glossary_templates"]["templates"][0]["name"] == "Second"

    second = api.delete_glossary_template("acme")
    assert second == {"ok": True, "deleted": False}
    assert api.poll() == []


def test_apply_glossary_template_seeds_meeting_glossary_and_provenance(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    result = api.apply_glossary_template("acme")

    # The meeting glossary keeps the structured entries (canonical + variants),
    # not the flattened plain list — variants survive apply and panel edits.
    assert result["ok"] is True
    assert result["meeting_glossary"] == [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
    ]
    assert api._meeting_glossary == result["meeting_glossary"]
    assert api._meeting_template == {
        "name": "Acme",
        "entries": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
    }
    assert result["template"] == api._meeting_template
    assert api.poll() == []


def test_apply_glossary_template_prompt_flattens_variants(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    api.apply_glossary_template("acme")

    # The engine prompt is the only place the glossary is flattened; variants
    # ride along as extra familiar terms so the engine can hear them.
    assert api._glossary_prompt() == "Familiar terms: Acme Corp, митап, митинг."


def test_apply_glossary_template_unknown_name_returns_error(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)
    api._meeting_glossary = []

    result = api.apply_glossary_template("nope")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.templateNotFound"
    assert api._meeting_glossary == []


def test_initial_state_exposes_glossary_templates(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)
    api._meeting_glossary = ["Meeting"]
    api._last_wavs = []
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = ""
    api._models_snapshot = lambda: {}
    api.get_local_setup_plan = lambda *a, **k: {}
    api.get_record_readiness = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["glossary_templates"] == api._templates["templates"]
    assert state["meeting_glossary"] == ["Meeting"]


# ------------------------------------------------------------ post apply


def _transcript_api(monkeypatch, tmp_path):
    api = _api(monkeypatch)
    api._templates = _template_store(api)
    api._last_segments = [
        Segment(start=0.0, end=1.0, text="Обсудили митинг"),
        Segment(start=1.0, end=2.0, text="acme corp финал"),
    ]
    api._last_stem = "import_123"
    api._last_mode = "room"
    api._output_lock = threading.Lock()
    # Keep both the writes and history/context readbacks in this sandbox.
    monkeypatch.setattr("config.OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", tmp_path / "output")
    return api


def test_apply_template_to_transcript_preview_returns_changes_without_mutating(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    before = [s.text for s in api._last_segments]

    result = api.apply_template_to_transcript("Acme", preview_only=True)

    assert result["ok"] is True
    assert result["preview"] is True
    assert result["applied"] == 2
    assert result["changes"] == [
        {"index": 0, "old": "Обсудили митинг", "new": "Обсудили митап", "count": 1},
        {"index": 1, "old": "acme corp финал", "new": "Acme Corp финал", "count": 1},
    ]
    assert [s.text for s in api._last_segments] == before
    assert api.poll() == []


def test_apply_template_to_transcript_rewrites_and_emits_done(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_analysis = {"summary": "old"}
    api._analysis_state = "ready"
    api._question_history = [{"question": "old"}]
    before_gen = api._content_gen

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is True
    assert result["applied"] == 2
    assert result["stats"] == {"Acme Corp": 1, "митап": 1}
    assert api._last_segments[0].text == "Обсудили митап"
    assert api._last_segments[1].text == "Acme Corp финал"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["done"][0] == "import_123"
    assert events["done"][1][0]["text"] == "Обсудили митап"
    assert events["done"][2] == "room"
    assert events["done"][3] == {
        "draft": False, "finalizing": False, "quality": "unknown",
        "duration": 2.0, "remote_speakers_combined": False,
    }
    assert api._content_gen == before_gen + 1
    assert api._transcript_content_dirty is False
    assert api._last_analysis == {"summary": "old"}
    assert api._question_history == [{"question": "old"}]


def test_apply_template_to_transcript_no_matches_is_noop(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_segments = [Segment(start=0.0, end=1.0, text="ничего не меняется")]

    result = api.apply_template_to_transcript("Acme")

    assert result == {"ok": True, "applied": 0, "changes": [], "preview": False}
    assert api.poll() == []


def test_undo_template_apply_restores_original_and_emits_done(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_analysis = {"summary": "original"}
    api._analysis_state = "ready"
    api.apply_template_to_transcript("Acme")
    api.poll()  # drain the apply's done event

    result = api.undo_template_apply()

    assert result == {"ok": True, "undone": True}
    assert api._last_segments[0].text == "Обсудили митинг"
    assert api._last_segments[1].text == "acme corp финал"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["done"][1][0]["text"] == "Обсудили митинг"
    assert events["done"][1][1]["text"] == "acme corp финал"
    assert events["analysis_done"] == {"summary": "original"}
    assert api._transcript_content_dirty is False


def test_undo_template_apply_without_snapshot_is_noop(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)

    result = api.undo_template_apply()

    assert result == {"ok": True, "undone": False}
    assert api.poll() == []


def test_undo_template_apply_cleared_after_noop_apply(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_segments = [Segment(start=0.0, end=1.0, text="ничего не меняется")]
    api.apply_template_to_transcript("Acme")

    assert api.undo_template_apply() == {"ok": True, "undone": False}


@pytest.mark.parametrize("quality", ["quick", "improved"])
def test_apply_and_undo_keep_quality_duration_and_remote_flag(
    monkeypatch, tmp_path, quality
):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_quality = quality
    api._last_remote_speakers_combined = True
    api._last_transcription_engine = "local"
    api._last_transcription_method = "whisperx"
    api._last_transcription_model_id = "large-v3"
    api._last_transcription_language = "ru"
    api._last_meeting_glossary = ["Acme Corp"]
    expected_meta = {
        "draft": False,
        "finalizing": False,
        "quality": quality,
        "duration": 2.0,
        "remote_speakers_combined": True,
    }

    assert api.apply_template_to_transcript("Acme")["ok"] is True

    assert _events(api)["done"][3] == expected_meta
    # The rewrite and its full provenance reached the disk together: reopening
    # must not downgrade the meeting to "unknown" or drop the remote flag.
    reopened = output.load_saved_meeting("import_123", out_dir=tmp_path / "output")
    assert reopened["transcription"] == {
        "engine": "local",
        "quality": quality,
        "method": "whisperx",
        "model_id": "large-v3",
        "language": "ru",
        "remote_speakers_combined": True,
        "meeting_glossary": ["Acme Corp"],
    }

    assert api.undo_template_apply() == {"ok": True, "undone": True}

    assert _events(api)["done"][3] == expected_meta
    assert api._last_transcript_quality == quality


def test_apply_and_undo_keep_current_summary_and_qa(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_analysis = {"summary": "original"}
    api._analysis_state = "ready"
    api._analysis_saved = True
    api._question_history = [{"question": "old", "answer": "a"}]

    assert api.apply_template_to_transcript("Acme")["ok"] is True

    # Spelling-only edits are not a new conversation: the rewrite must not
    # clear the workspace summary/Q&A or emit the clearing events.
    events = _events(api)
    assert set(events) == {"done", "meeting_context", "meeting_history"}
    assert events["meeting_context"]["loaded"] is True
    assert api._last_analysis == {"summary": "original"}
    assert api._analysis_state == "ready"
    assert api._analysis_saved is True
    assert api._question_history == [{"question": "old", "answer": "a"}]

    # A summary and a Q&A answer produced after the apply are the current
    # derived results; Undo must keep them instead of rolling back to the
    # snapshot taken before the rewrite.
    api._last_analysis = {"summary": "post-apply"}
    api._question_history = [
        {"question": "old", "answer": "a"},
        {"question": "new", "answer": "b"},
    ]

    assert api.undo_template_apply() == {"ok": True, "undone": True}

    events = _events(api)
    assert set(events) == {
        "analysis_done",
        "analysis_saved",
        "analysis_state",
        "analysis_error",
        "question_restore",
        "done",
    }
    assert events["analysis_done"] == {"summary": "post-apply"}
    assert events["analysis_saved"] is True
    assert events["analysis_state"] == "ready"
    assert events["analysis_error"] == ""
    assert events["question_restore"] == [
        {"question": "old", "answer": "a"},
        {"question": "new", "answer": "b"},
    ]
    assert api._last_analysis == {"summary": "post-apply"}
    assert api._question_history == [
        {"question": "old", "answer": "a"},
        {"question": "new", "answer": "b"},
    ]


def test_reopen_after_manual_apply_keeps_rewritten_text_provenance_and_qa(
    monkeypatch, tmp_path
):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_quality = "quick"
    api._last_transcription_engine = "local"
    api._last_transcription_method = "whisperx"
    api._last_transcription_model_id = "large-v3"
    api._last_transcription_language = "ru"
    api._last_remote_speakers_combined = True
    api._last_meeting_glossary = ["Acme Corp"]
    api._question_history = [{"question": "old", "answer": "a"}]
    out_dir = tmp_path / "output"
    output.write_analysis({"summary": "saved summary"}, "import_123", out_dir=out_dir)

    assert api.apply_template_to_transcript("Acme")["ok"] is True

    reopened = output.load_saved_meeting("import_123", out_dir=out_dir)

    assert [segment.text for segment in reopened["segments"]] == [
        "Обсудили митап",
        "Acme Corp финал",
    ]
    assert reopened["draft"] is False
    assert reopened["mode"] == "room"
    assert reopened["transcription"]["quality"] == "quick"
    assert reopened["transcription"]["remote_speakers_combined"] is True
    assert reopened["transcription"]["meeting_glossary"] == ["Acme Corp"]
    # The saved summary and Q&A still belong to the meeting: a spelling
    # rewrite never invalidates the conversation they describe.
    assert reopened["analysis"] == {"summary": "saved summary"}
    assert reopened["qa_history"] == [{"question": "old", "answer": "a"}]


def test_apply_write_failure_changes_nothing_and_emits_no_done(
    monkeypatch, tmp_path
):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_analysis = {"summary": "old"}
    assert api.apply_template_to_transcript("Acme")["ok"] is True
    api.poll()  # drain the successful apply's events
    previous_undo = api._template_apply_undo
    previous_gen = api._content_gen
    # Re-introduce a variant so the next apply has a replacement to persist.
    api._last_segments[0].text = "acme corp снова"

    def failing_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("output.write_both", failing_write)

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.unexpected"
    # The failure published nothing: the workspace, the generation counter,
    # the derived results, and the previous one-level Undo all stay as they
    # were, and the UI receives no success ``done``.
    assert api._last_segments[0].text == "acme corp снова"
    assert api._content_gen == previous_gen
    assert api._transcript_content_dirty is False
    assert api._last_analysis == {"summary": "old"}
    assert api._template_apply_undo is previous_undo
    assert api._template_apply_undo["segments"][0].text == "Обсудили митинг"
    assert api._template_apply_undo["saved_after_apply"] is True
    assert api.poll() == []


def test_manual_apply_persists_with_automatic_saving_disabled(
    monkeypatch, tmp_path
):
    api = _transcript_api(monkeypatch, tmp_path)
    api.settings.auto_save_transcript = False

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is True
    out_dir = tmp_path / "output"
    assert (out_dir / "import_123.txt").is_file()
    assert (out_dir / "import_123.meta.json").is_file()
    payload = json.loads((out_dir / "import_123.json").read_text(encoding="utf-8"))
    assert [segment["text"] for segment in payload] == [
        "Обсудили митап",
        "Acme Corp финал",
    ]
    # The explicit Apply is the save: the workspace matches the disk and is
    # no longer dirty even though automatic transcript saving is off.
    assert api._transcript_content_dirty is False


def test_undo_reopens_original_text_and_retains_qa(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_quality = "quick"
    api._question_history = [{"question": "Q", "answer": "A"}]
    assert api.apply_template_to_transcript("Acme")["ok"]
    assert api.undo_template_apply() == {"ok": True, "undone": True}
    reopened = output.load_saved_meeting("import_123", out_dir=tmp_path / "output")
    assert [s.text for s in reopened["segments"]] == ["Обсудили митинг", "acme corp финал"]
    assert reopened["qa_history"] == api._question_history
    assert reopened["transcription"]["quality"] == "quick"
    assert api._transcript_content_dirty is False


def test_failed_undo_keeps_applied_text_and_retry_buffer(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    assert api.apply_template_to_transcript("Acme")["ok"]
    api.poll()
    snapshot = api._template_apply_undo
    generation = api._content_gen
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("disk full")
        patch.setattr(output, "write_both", fail)
        result = api.undo_template_apply()
    assert result["ok"] is False
    assert api._last_segments[0].text == "Обсудили митап"
    assert api._template_apply_undo is snapshot
    assert api._content_gen == generation
    assert api.poll() == []
    assert api.undo_template_apply()["undone"] is True
    assert output.load_saved_meeting("import_123", out_dir=tmp_path / "output")["segments"][0].text == "Обсудили митинг"


@pytest.mark.parametrize("write_succeeds", [True, False])
def test_quick_auto_apply_undo_tracks_actual_save_and_keeps_live_qa(
    monkeypatch, isolated_output_dir, write_succeeds
):
    api = _worker_api(monkeypatch, engine="nemotron", mode="call")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api._question_history = [{"question": "Live Q", "answer": "Live A"}]
    if not write_succeeds:
        def fail(*args, **kwargs):
            raise OSError("disk full")
        monkeypatch.setattr(output, "write_both", fail)
    assert api._commit_quick_transcript(
        [Segment(0, 2, "acme corp", speaker="them")], "quick_undo", {},
        method="streaming", model_id="test", mode_key="call", engine="nemotron",
    ) is write_succeeds
    assert api._template_apply_undo["saved_after_apply"] is write_succeeds
    assert api._question_history == [{"question": "Live Q", "answer": "Live A"}]
    assert api.undo_template_apply()["undone"] is True
    assert api._last_segments[0].text == "acme corp"
    if write_succeeds:
        reopened = output.load_saved_meeting("quick_undo", out_dir=isolated_output_dir)
        assert reopened["segments"][0].text == "acme corp"
        assert reopened["qa_history"] == api._question_history


def test_apply_template_to_transcript_unknown_template(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)

    result = api.apply_template_to_transcript("nope")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.templateNotFound"


def test_apply_template_to_transcript_no_segments(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_segments = []

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.noDataToSave"


def test_apply_template_to_transcript_guards(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api.session = SimpleNamespace()
    assert api.apply_template_to_transcript("Acme")["error"]["key"] == "error.stopRecordingFirst"

    api.session = None
    api._transcribing = True
    assert api.apply_template_to_transcript("Acme")["error"]["key"] == "error.waitTranscription"

    api._transcribing = False
    api._batch_running = True
    assert api.apply_template_to_transcript("Acme")["error"]["key"] == "error.batchRunning"

    api._batch_running = False
    api._saving_recording = True
    assert api.apply_template_to_transcript("Acme")["error"]["key"] == "error.waitSavePrevious"

    api._saving_recording = False
    api._analyzing = True
    assert api.apply_template_to_transcript("Acme")["error"]["key"] == "error.waitCurrentOp"


def test_dirty_template_edit_deletes_stale_analysis_sidecars(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._transcript_content_dirty = True
    monkeypatch.setattr("gui.web_api.OUTPUT_DIR", tmp_path)
    for suffix in (".analysis.json", ".summary.md", ".export.md"):
        (tmp_path / f"{api._last_stem}{suffix}").write_text("old", encoding="utf-8")
    transcript = tmp_path / f"{api._last_stem}.json"
    transcript.write_text("[]", encoding="utf-8")

    api._delete_stale_analysis_after_write(api._last_stem)

    assert transcript.exists()
    assert not list(tmp_path.glob(f"{api._last_stem}.*.json"))
    assert not (tmp_path / f"{api._last_stem}.summary.md").exists()
    assert not (tmp_path / f"{api._last_stem}.export.md").exists()
    assert api._transcript_content_dirty is False


def test_set_glossary_persists_normalized_and_emits_settings(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_glossary(["  Naliahach ", "naliahach", "", 7])

    assert result == {"ok": True, "glossary": ["Naliahach"]}
    assert api.settings.glossary == ["Naliahach"]
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["glossary"] == ["Naliahach"]


def test_set_glossary_keeps_structured_entries(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_glossary([
        " Acme Corp ",
        {"term": "митап", "variants": ["митап", "митинг"]},
        7,
        {"term": "", "variants": []},
    ])

    assert result == {
        "ok": True,
        "glossary": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
    }
    assert api.settings.glossary == result["glossary"]
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["glossary"] == result["glossary"]


def test_set_glossary_round_trips_prompt_flag(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_glossary([
        {"term": "Acme", "variants": ["akme"], "prompt": False},
        {"term": "митап", "prompt": True},
        "Beta",
    ])

    assert result == {
        "ok": True,
        "glossary": [
            {"term": "Acme", "variants": ["akme"], "prompt": False},
            "митап",
            "Beta",
        ],
    }
    assert api.settings.glossary == result["glossary"]
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["glossary"] == result["glossary"]


def test_set_glossary_rejected_while_locked(monkeypatch):
    api = _api(monkeypatch)
    api.session = SimpleNamespace()

    result = api.set_glossary(["X"])

    assert result["ok"] is False
    assert api.settings.glossary == []


def test_set_meeting_glossary_is_ephemeral(monkeypatch):
    save_calls = []
    monkeypatch.setattr("gui.web_api.save", lambda settings: save_calls.append(1))
    api = _api(monkeypatch)
    monkeypatch.setattr("gui.web_api.save", lambda settings: save_calls.append(1))

    result = api.set_meeting_glossary(["  Beta ", "beta", "Alpha"])

    assert result == {"ok": True, "meeting_glossary": ["Beta", "Alpha"]}
    assert api._meeting_glossary == ["Beta", "Alpha"]
    assert api.settings.glossary == []
    assert save_calls == []
    assert api.poll() == []


def test_set_meeting_glossary_keeps_structured_entries(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_meeting_glossary([
        {"term": "тест-кейс", "variants": ["тест кейс", "тесткейс"]},
        "Спринт",
    ])

    assert result == {
        "ok": True,
        "meeting_glossary": [
            {"term": "тест-кейс", "variants": ["тест кейс", "тесткейс"]},
            "Спринт",
        ],
    }
    assert api._meeting_glossary == result["meeting_glossary"]


def test_set_meeting_glossary_keeps_prompt_flag(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_meeting_glossary([
        {"term": "тест-кейс", "variants": ["тест кейс"], "prompt": False},
        "Спринт",
    ])

    assert result == {
        "ok": True,
        "meeting_glossary": [
            {"term": "тест-кейс", "variants": ["тест кейс"], "prompt": False},
            "Спринт",
        ],
    }
    assert api._meeting_glossary == result["meeting_glossary"]


def test_initial_state_exposes_glossary_lists(monkeypatch):
    api = _api(monkeypatch)
    api.settings.glossary = ["Global"]
    api._meeting_glossary = ["Meeting"]
    api._last_wavs = []
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = ""
    api._models_snapshot = lambda: {}
    api.get_local_setup_plan = lambda *a, **k: {}
    api.get_record_readiness = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["glossary"] == ["Global"]
    assert state["meeting_glossary"] == ["Meeting"]


# ------------------------------------------------- final/improve auto-apply


def _worker_api(monkeypatch, *, engine: str = "local", mode: str = "call"):
    """WebApi stub sufficient to drive a synchronous full-source pass.

    Mirrors ``tests/test_live_worker.py``'s ``_make_api`` pattern: the
    pipeline, cloud probe, and engine pool are mocked, ``threading.Thread``
    runs the worker inline, and the auto-save is captured so tests can flip
    whether a save actually persisted.
    """
    from conftest import ImmediateThread
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode=mode, engine=engine)
    api.session = None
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
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._saving_recording = False
    api._closing = False
    api._has_transcript = False
    api._last_segments = []
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._last_transcript_quality = ""
    api._last_transcription_method = ""
    api._last_transcription_model_id = ""
    api._last_transcription_language = ""
    api._last_remote_speakers_combined = False
    api._last_with_diarization = True
    api._last_max_speakers = None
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
    api._output_lock = threading.Lock()
    api._settings_save_lock = threading.Lock()
    api._groq_key = ""
    api._hf_key = ""
    api._openrouter_key = ""
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._adopt_live_questions = lambda: None
    api._update_tray_tooltip = lambda *_args: None
    api._stop_live_worker = lambda: None
    api._recording_stop_lock = threading.Lock()
    api._recording_stem = ""
    api._live_attempted = False
    api._prewarm_thread = None

    monkeypatch.setattr(web_api_module.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine_key: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine_key, model=None: object(),
    )
    return api


def _worker_transcribe_call(segments):
    def transcribe_call(*args, **kwargs):
        return [Segment(s.start, s.end, s.text, speaker=s.speaker) for s in segments]

    return transcribe_call


def _patch_transcribe_call(monkeypatch, segments):
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_call", _worker_transcribe_call(segments)
    )


def _patch_auto_save(monkeypatch, api, saved: bool):
    calls: list[dict] = []

    def auto_save(put, **kwargs):
        calls.append(kwargs)
        return saved

    api._auto_save_transcript = auto_save
    return calls


def test_final_worker_applies_settings_and_meeting_glossary(monkeypatch):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api._meeting_glossary = [{"term": "Nemotron", "variants": ["немотрон"]}]
    api.settings.auto_save_transcript = False
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "acme corp и немотрон обсуждены", speaker="me")],
    )
    save_calls = _patch_auto_save(monkeypatch, api, saved=False)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
    ) is True

    assert api._transcribing is False
    # Applied text committed; pre-apply text in the one-level undo.
    assert api._last_segments[0].text == "acme corp и немотрон обсуждены".replace(
        "acme corp", "Acme Corp"
    ).replace("немотрон", "Nemotron")
    assert api._template_apply_undo is not None
    assert api._template_apply_undo["segments"][0].text == (
        "acme corp и немотрон обсуждены"
    )
    # No save persisted the applied text, so the workspace stays dirty.
    assert api._transcript_content_dirty is True
    assert save_calls == []  # auto-save off; not called
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["glossary_auto_applied"]["applied"] == 2
    assert events["glossary_auto_applied"]["stats"] == {
        "Acme Corp": 1,
        "Nemotron": 1,
    }


def test_final_worker_auto_save_flips_saved_after_apply(monkeypatch):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api.settings.auto_save_transcript = True
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "acme corp договор", speaker="me")],
    )
    save_calls = _patch_auto_save(monkeypatch, api, saved=True)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
    ) is True

    assert api._last_segments[0].text == "Acme Corp договор"
    assert api._transcript_content_dirty is False
    assert api._template_apply_undo["saved_after_apply"] is True
    assert len(save_calls) == 1
    # The save saw the applied text: disk and workspace agree.
    assert save_calls[0]["segments"][0].text == "Acme Corp договор"


def test_final_worker_no_glossary_is_noop(monkeypatch):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = []
    api._meeting_glossary = []
    api.settings.auto_save_transcript = False
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "обычный текст", speaker="me")],
    )

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
    ) is True

    assert api._last_segments[0].text == "обычный текст"
    assert api._template_apply_undo is None
    assert api._transcript_content_dirty is False
    assert all(
        ev["kind"] != "glossary_auto_applied" for ev in api.poll()
    )


def test_final_worker_off_setting_is_noop(monkeypatch):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = False
    api.settings.glossary = ["Acme Corp"]
    api.settings.auto_save_transcript = False
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "acme corp договор", speaker="me")],
    )

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
    ) is True

    assert api._last_segments[0].text == "acme corp договор"
    assert api._template_apply_undo is None
    assert api._transcript_content_dirty is False
    assert all(
        ev["kind"] != "glossary_auto_applied" for ev in api.poll()
    )


def test_improve_transcript_template_passes_template_entries(
    monkeypatch, tmp_path
):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["NotUsed"]
    api.settings.auto_save_transcript = False
    api._templates = {
        "version": 1,
        "templates": [
            {"name": "Acme", "terms": [{"term": "митап", "variants": ["митинг"]}]}
        ],
    }
    api._templates_lock = threading.RLock()
    wav_me = tmp_path / "improve_me.wav"
    wav_them = tmp_path / "improve_them.wav"
    wav_me.write_bytes(b"audio")
    wav_them.write_bytes(b"audio")
    api._last_wavs = {"me": str(wav_me), "them": str(wav_them)}
    api._last_segments = [
        Segment(0.0, 2.0, "митинг по acme corp", speaker="me")
    ]
    api._last_stem = "meeting_improve"
    api._last_mode = "call"
    api._last_transcript_quality = "quick"
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "митинг по acme corp", speaker="me")],
    )
    _patch_auto_save(monkeypatch, api, saved=False)

    result = api.improve_transcript(
        glossary_mode="template",
        template_name="Acme",
    )

    assert result["ok"] is True
    assert api._transcribing is False
    # The template's terms were appended after the (unused) global glossary;
    # only the template's variant maps, so "acme corp" stays untouched.
    assert api._last_segments[0].text == "митап по acme corp"
    assert api._template_apply_undo is not None
    # Undo restores the pre-apply text.
    assert api._template_apply_undo["segments"][0].text == (
        "митинг по acme corp"
    )
    assert api._content_gen > 0


def test_improve_transcript_no_glossary_skips_auto_apply(
    monkeypatch, tmp_path
):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api.settings.auto_save_transcript = False
    wav_me = tmp_path / "skip_me.wav"
    wav_them = tmp_path / "skip_them.wav"
    wav_me.write_bytes(b"audio")
    wav_them.write_bytes(b"audio")
    api._last_wavs = {"me": str(wav_me), "them": str(wav_them)}
    api._last_segments = [
        Segment(0.0, 2.0, "acme corp договор", speaker="me")
    ]
    api._last_stem = "meeting_improve"
    api._last_mode = "call"
    api._last_transcript_quality = "quick"
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "acme corp договор", speaker="me")],
    )
    _patch_auto_save(monkeypatch, api, saved=False)

    result = api.improve_transcript(glossary_mode="none")

    assert result["ok"] is True
    assert api._transcribing is False
    # The explicit "no glossary" choice also disables the deterministic
    # post pass for this transcript, even though the setting is on.
    assert api._last_segments[0].text == "acme corp договор"
    assert api._template_apply_undo is None
    assert all(
        ev["kind"] != "glossary_auto_applied" for ev in api.poll()
    )


def test_final_worker_room_rewrites_raw_segments(monkeypatch):
    api = _worker_api(monkeypatch, engine="local", mode="room")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = [{"term": "митап", "variants": ["митинг"]}]
    api.settings.auto_save_transcript = False
    from transcribe import pipeline as pipeline_module

    def transcribe_room(*args, **kwargs):
        return [
            Segment(0.0, 2.0, "митинг начался", speaker="SPEAKER_00"),
            Segment(2.0, 4.0, "митинг продолжился", speaker="SPEAKER_01"),
        ]

    monkeypatch.setattr(pipeline_module, "transcribe_room", transcribe_room)
    monkeypatch.setattr(
        "diarize.assign.assign_speaker_ids", lambda segments: None
    )
    monkeypatch.setattr(
        "diarize.assign.assign_me_them", lambda segments: None
    )
    _patch_auto_save(monkeypatch, api, saved=False)

    assert api._start_transcription(
        {"me": "room.wav"},
        "meeting_room",
        mode_key="room",
    ) is True

    assert api._last_segments[0].text == "митап начался"
    assert api._last_segments_raw[0].text == "митап начался"
    # Undo restores the pre-apply text (raw segments were rewritten by the
    # same pass, so undo restores both).
    assert api._template_apply_undo["raw_segments"][0].text == "митинг начался"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["glossary_auto_applied"]["applied"] == 2


def test_final_worker_undo_restores_pre_apply_and_redirties(monkeypatch):
    api = _worker_api(monkeypatch, engine="local")
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api.settings.auto_save_transcript = False
    _patch_transcribe_call(
        monkeypatch,
        [Segment(0.0, 2.0, "acme corp договор", speaker="me")],
    )
    _patch_auto_save(monkeypatch, api, saved=False)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_final",
        mode_key="call",
    ) is True
    assert api._last_segments[0].text == "Acme Corp договор"
    assert api._transcript_content_dirty is True

    result = api.undo_template_apply()

    assert result == {"ok": True, "undone": True}
    assert api._last_segments[0].text == "acme corp договор"
    assert api._template_apply_undo is None
    # Undo restored the pre-apply text the saved files do not hold, so the
    # workspace stays dirty for the next save.
    assert api._transcript_content_dirty is True


def test_nemotron_final_stop_applies_last_meeting_glossary(monkeypatch, tmp_path):
    import test_nemotron_stop as nemotron_helpers

    api, paths = nemotron_helpers._make_stop_api(monkeypatch, tmp_path)
    nemotron_helpers._patch_decode(
        monkeypatch,
        segments=[
            Segment(0.0, 2.0, "acme corp и немотрон обсуждены", speaker="me"),
        ],
    )
    monkeypatch.setattr(web_api_module.threading, "Thread",
                        nemotron_helpers.ImmediateThread)
    api.settings.glossary_auto_apply = True
    api.settings.glossary = ["Acme Corp"]
    api._last_meeting_glossary = [{"term": "Nemotron", "variants": ["немотрон"]}]
    api.settings.auto_save_transcript = False

    result = api.stop_recording()

    assert result["ok"] is True
    assert api._last_segments[0].text == "Acme Corp и Nemotron обсуждены"
    assert api._template_apply_undo is not None
    assert api._template_apply_undo["segments"][0].text == (
        "acme corp и немотрон обсуждены"
    )
    assert api._last_segments_raw == []
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["glossary_auto_applied"]["applied"] == 2


# --- F3: AI draft of a glossary template (bridge + readiness) ---------------


def _draft_api(monkeypatch):
    """Minimal WebApi stub for the draft bridge methods (no workspace use)."""
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._openrouter_key = ""
    api._custom_api_key = ""
    return api


def test_draft_state_reports_provider_readiness(monkeypatch):
    api = _draft_api(monkeypatch)

    # No keys, no model: nothing is ready.
    state = api.get_glossary_draft_state()
    assert state["ready"] is False

    # An OpenRouter key alone makes the default provider ready.
    api._openrouter_key = "sk-or"
    state = api.get_glossary_draft_state()
    assert state == {"ok": True, "ready": True, "provider": "openrouter"}

    # Custom readiness needs a model; the key stays optional (localhost).
    api.settings.analysis_provider = "custom"
    api.settings.custom_api_base_url = "http://localhost:1234"
    api.settings.custom_api_model = ""
    state = api.get_glossary_draft_state()
    assert state["ready"] is False
    api.settings.custom_api_model = "qwen"
    state = api.get_glossary_draft_state()
    assert state == {"ok": True, "ready": True, "provider": "custom"}


def test_generate_glossary_draft_passes_transport_and_never_persists(monkeypatch):
    import json as json_mod

    api = _draft_api(monkeypatch)
    api._openrouter_key = "sk-or"
    api.settings.analysis_provider = "openrouter"
    api.settings.openrouter_model = "test/model"

    captured = {}

    def fake_transport(payload, api_key):
        captured["payload"] = payload
        captured["api_key"] = api_key
        content = json_mod.dumps(
            {"entries": [{"term": "митап", "variants": ["митинг"]}]},
            ensure_ascii=False,
        )
        return {
            "model": "test/model",
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        }

    monkeypatch.setattr(
        "analysis.openrouter._request_json", fake_transport
    )
    # Warm the catalogue: the capability lookup must not hit the network.
    api._openrouter_models_cache = [
        {"id": "test/model", "supports_structured_output": True}
    ]

    templates_before = api._templates_snapshot()
    result = api.generate_glossary_draft("  Java   платежи  ")
    assert result["ok"] is True
    assert result["entries"] == [{"term": "митап", "variants": ["митинг"]}]
    assert captured["api_key"] == "sk-or"
    # The warmed catalogue says the model supports schemas, so the strict
    # response_format envelope reached the transport.
    assert captured["payload"]["response_format"]["type"] == "json_schema"
    # Only the description left the machine.
    blob = json_mod.dumps(captured["payload"], ensure_ascii=False)
    assert "Java платежи" in blob
    # The privacy policy travels with the request: deny unless the user
    # explicitly allowed data collection (same contract as summary/Q&A).
    assert captured["payload"]["provider"] == {"data_collection": "deny"}
    api.settings.openrouter_allow_data_collection = True
    api.generate_glossary_draft("second call")
    assert captured["payload"]["provider"] == {"data_collection": "allow"}
    # Nothing was saved.
    assert api._templates_snapshot() == templates_before
    assert api.settings.glossary == []

    # An empty description is refused before any transport call.
    refused = api.generate_glossary_draft("   ")
    assert refused == {
        "ok": False,
        "error": _msg("error.draftDescriptionRequired"),
    }


def test_generate_glossary_draft_maps_provider_failures(monkeypatch):
    from analysis.core import AnalysisError

    api = _draft_api(monkeypatch)
    api._openrouter_key = "sk-or"

    def failing_transport(payload, api_key):
        raise AnalysisError("boom")

    monkeypatch.setattr(
        "analysis.openrouter._request_json", failing_transport
    )
    result = api.generate_glossary_draft("desc")
    assert result["ok"] is False
    assert result["error"]  # localized message key


def test_generate_glossary_draft_refuses_unready_provider(monkeypatch):
    from analysis.glossary_draft import DraftProviderError

    api = _draft_api(monkeypatch)
    result = api.generate_glossary_draft("desc")
    assert result["ok"] is False
    assert result["error"] == _msg("error.draftProviderNotReady")


def test_apply_template_to_transcript_refuses_draft_commit(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_is_draft = True
    before = [s.text for s in api._last_segments]

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.draftNotFinal"
    assert [s.text for s in api._last_segments] == before


def test_apply_template_preview_remains_available_on_draft(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_is_draft = True

    result = api.apply_template_to_transcript("Acme", preview_only=True)

    assert result["ok"] is True
    assert result["preview"] is True
    assert result["applied"] == 2


def test_undo_template_apply_refuses_draft(monkeypatch, tmp_path):
    api = _transcript_api(monkeypatch, tmp_path)
    api._last_transcript_is_draft = True
    api._template_apply_undo = {"segments": []}

    result = api.undo_template_apply()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.draftNotFinal"
