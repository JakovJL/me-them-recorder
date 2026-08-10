import queue
import threading
from types import SimpleNamespace

from gui.web_api import WebApi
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


def test_list_glossary_templates_returns_snapshot(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)

    result = api.list_glossary_templates()

    assert result["ok"] is True
    assert result["templates"] == api._templates["templates"]
    result["templates"].append({"name": "mutated", "terms": []})
    assert len(api._templates["templates"]) == 2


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


def test_save_glossary_template_rejected_while_locked(monkeypatch):
    api = _api(monkeypatch)
    api.session = SimpleNamespace()

    result = api.save_glossary_template("Acme", ["x"])

    assert result["ok"] is False
    assert result["error"]["key"] == "warn.settingsLocked"
    assert api._templates["templates"] == []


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
    assert api.list_glossary_templates()["templates"][0]["terms"] == ["private"]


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
    api._initial_local_setup_plan = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["glossary_templates"] == api._templates["templates"]
    assert state["meeting_glossary"] == ["Meeting"]


# ------------------------------------------------------------ post apply


def _transcript_api(monkeypatch):
    api = _api(monkeypatch)
    api._templates = _template_store(api)
    api._last_segments = [
        Segment(start=0.0, end=1.0, text="Обсудили митинг"),
        Segment(start=1.0, end=2.0, text="acme corp финал"),
    ]
    api._last_stem = "import_123"
    api._last_mode = "room"
    return api


def test_apply_template_to_transcript_preview_returns_changes_without_mutating(monkeypatch):
    api = _transcript_api(monkeypatch)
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


def test_apply_template_to_transcript_rewrites_and_emits_done(monkeypatch):
    api = _transcript_api(monkeypatch)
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
    assert events["done"][3] == {"draft": False, "finalizing": False}
    assert api._content_gen == before_gen + 1
    assert api._transcript_content_dirty is True
    assert api._last_analysis is None
    assert api._question_history == []


def test_apply_template_to_transcript_no_matches_is_noop(monkeypatch):
    api = _transcript_api(monkeypatch)
    api._last_segments = [Segment(start=0.0, end=1.0, text="ничего не меняется")]

    result = api.apply_template_to_transcript("Acme")

    assert result == {"ok": True, "applied": 0, "changes": [], "preview": False}
    assert api.poll() == []


def test_undo_template_apply_restores_original_and_emits_done(monkeypatch):
    api = _transcript_api(monkeypatch)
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


def test_undo_template_apply_without_snapshot_is_noop(monkeypatch):
    api = _transcript_api(monkeypatch)

    result = api.undo_template_apply()

    assert result == {"ok": True, "undone": False}
    assert api.poll() == []


def test_undo_template_apply_cleared_after_noop_apply(monkeypatch):
    api = _transcript_api(monkeypatch)
    api._last_segments = [Segment(start=0.0, end=1.0, text="ничего не меняется")]
    api.apply_template_to_transcript("Acme")

    assert api.undo_template_apply() == {"ok": True, "undone": False}


def test_apply_template_to_transcript_unknown_template(monkeypatch):
    api = _transcript_api(monkeypatch)

    result = api.apply_template_to_transcript("nope")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.templateNotFound"


def test_apply_template_to_transcript_no_segments(monkeypatch):
    api = _transcript_api(monkeypatch)
    api._last_segments = []

    result = api.apply_template_to_transcript("Acme")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.noDataToSave"


def _retranscribe_api(monkeypatch, tmp_path):
    api = _api(monkeypatch)
    api._templates = _template_store(api)
    wav = tmp_path / "source.wav"
    wav.write_bytes(b"RIFF")
    api._last_wavs = {"me": str(wav)}
    api._last_stem = "meeting_2026-01-01_10-00-00"
    api._last_mode = "room"
    api._last_with_diarization = True
    api._last_max_speakers = 4
    api._meeting_glossary = []
    started = []

    def fake_start(*args, **kwargs):
        started.append((args, kwargs))
        return True

    api._start_transcription = fake_start
    return api, started


def test_re_transcribe_with_template_seeds_glossary_and_restores_meeting(monkeypatch, tmp_path):
    api, started = _retranscribe_api(monkeypatch, tmp_path)

    result = api.re_transcribe_with_template("Acme")

    assert result == {"ok": True}
    assert api._meeting_glossary == [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
    ]
    assert api._meeting_template == {
        "name": "Acme",
        "entries": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
    }
    assert started and started[0][0][0] == api._last_wavs
    assert started[0][0][1] == "meeting_2026-01-01_10-00-00"
    assert started[0][1]["mode_key"] == "room"
    assert started[0][1]["with_diarization"] is True
    assert started[0][1]["max_speakers"] == 4
    assert started[0][1]["invalidate_saved_analysis"] is True


def test_re_transcribe_with_template_refuses_without_audio(monkeypatch, tmp_path):
    api, started = _retranscribe_api(monkeypatch, tmp_path)
    api._last_wavs = {}  # source audio was deleted since the meeting was saved

    result = api.re_transcribe_with_template("Acme")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.retranscribeNoAudio"
    assert started == []
    assert api._meeting_glossary == []


def test_re_transcribe_with_template_guards_and_unknown_template(monkeypatch, tmp_path):
    api, started = _retranscribe_api(monkeypatch, tmp_path)

    api.session = SimpleNamespace()
    assert api.re_transcribe_with_template("Acme")["error"]["key"] == "error.stopRecordingFirst"

    api.session = None
    api._transcribing = True
    assert api.re_transcribe_with_template("Acme")["error"]["key"] == "error.waitTranscription"

    api._transcribing = False
    api._batch_running = True
    assert api.re_transcribe_with_template("Acme")["error"]["key"] == "error.batchRunning"

    api._batch_running = False
    assert api.re_transcribe_with_template("nope")["error"]["key"] == "error.templateNotFound"
    assert started == []
    assert api._meeting_glossary == []


def test_apply_template_to_transcript_guards(monkeypatch):
    api = _transcript_api(monkeypatch)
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
    api = _transcript_api(monkeypatch)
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
    api._initial_local_setup_plan = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["glossary"] == ["Global"]
    assert state["meeting_glossary"] == ["Meeting"]
