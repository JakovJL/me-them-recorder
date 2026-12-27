"""The Share window, the call link and meeting folders on the bridge (OUT-008, OUT-009, MEET-006).

Real files in the suite's isolated directories; the clipboard, Explorer and
the folder dialog are replaced (``conftest`` refuses the developer's own).
"""
from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import meeting_folder
import output
from gui.web_api import WebApi
from gui.webapi import share
from gui.webapi._common import dropped_files_block
from settings import Settings
from transcribe.types import Segment

STEM = "meeting_2026-12-23_10-30-00"
LABELS = {"folder": "Встречи", "recording": "запись", "transcript": "транскрипт",
          "summary": "резюме", "questions": "вопросы", "meet_link": "Ссылка на Google Meet"}
BASE = "2026-12-23 Планирование релиза"


@pytest.fixture()
def recordings(tmp_path, monkeypatch) -> Path:
    import gui.web_api as root

    path = tmp_path / "recordings"
    path.mkdir()
    monkeypatch.setattr(root, "RECORDINGS_DIR", path)
    return path


@pytest.fixture()
def desktop(monkeypatch) -> dict:
    """What the user would find on the clipboard and on the screen."""
    seen = {"copied": [], "revealed": [], "opened": []}
    monkeypatch.setattr(share, "set_clipboard_files", lambda paths: seen["copied"].append(list(paths)))
    monkeypatch.setattr(share, "reveal_in_explorer", seen["revealed"].append)
    monkeypatch.setattr(share, "open_in_explorer", seen["opened"].append)
    return seen


@pytest.fixture()
def api(recordings, desktop) -> WebApi:
    app = WebApi.__new__(WebApi)
    app.settings = Settings(meetings_folder_since=0.0)
    app._events = queue.Queue()
    app._transcribe_state_lock = threading.Lock()
    app._output_lock = threading.Lock()
    app._gen_lock = threading.Lock()
    app._content_gen = app._gen = 0
    app._last_stem = ""
    app._loaded_stem = None
    app._last_segments = []
    app._last_wavs = {}
    app.configure_share_labels(LABELS)
    return app


def _voice(path: Path, seconds: float = 2.0, hertz: float = 440) -> Path:
    t = np.arange(int(48000 * seconds)) / 48000
    sf.write(str(path), (0.1 * np.sin(2 * np.pi * hertz * t)).astype(np.float32), 48000)
    return path


def _save_meeting(out_dir: Path, recordings: Path | None = None, *, stem: str = STEM,
                  title: str = "Планирование релиза", analysis: bool = True, text: str = "Привет") -> None:
    output.write_both(
        [Segment(0, 2, text, speaker="them", speaker_name="Анна"), Segment(2, 4, "Да", speaker="me")],
        stem, out_dir=out_dir,
    )
    output.save_transcription_metadata(stem, "final", "", "", "ru", out_dir=out_dir, mode="call", stamp_saved_at=True)
    if title:
        output.save_meeting_title(stem, title, out_dir=out_dir)
    if analysis:
        output.write_analysis({"summary": "Релиз в четверг."}, stem, out_dir=out_dir)
    if recordings is not None:
        _voice(recordings / f"{stem}_me.wav")
        _voice(recordings / f"{stem}_them.wav", hertz=1000)


def _events(api, kind: str) -> list:
    found = []
    while not api._events.empty():
        name, payload = api._events.get_nowait()
        if name == kind:
            found.append(payload)
    return found


def _share(api, *args, **kwargs) -> dict:
    """Run one job to its end and return its last event."""
    reply = api.share_meeting(*args, **kwargs)
    assert reply["ok"], reply
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        jobs = [event for event in _events(api, "share_job") if event["id"] == reply["job"]]
        if jobs and jobs[-1]["state"] != "running":
            return jobs[-1]
        time.sleep(0.01)
    raise AssertionError("the job never finished")


# ------------------------------------------------------------- copying
def test_picked_files_are_copied_together(api, desktop, isolated_output_dir, recordings, tmp_path):
    _save_meeting(isolated_output_dir, recordings)

    result = _share(api, STEM, ["summary", "recording"], "mp3")

    folder = tmp_path / "data" / "Встречи" / "2026-12-23 10-30 Планирование релиза"
    assert result["state"] == "done" and result["folder"] == str(folder)
    assert [Path(path).name for path in desktop["copied"][0]] == [f"{BASE} - запись.mp3", f"{BASE} - резюме.txt"]
    assert [entry["kind"] for entry in result["files"]] == ["recording", "summary"]
    assert all(entry["size"] == (folder / entry["name"]).stat().st_size for entry in result["files"])
    assert sf.info(str(desktop["copied"][0][0])).duration == pytest.approx(2.0, abs=0.15)
    # The folder is complete, not only the picked files; the place is fixed.
    assert (folder / f"{BASE} - транскрипт.txt").is_file()
    assert api.settings.meetings_folder == "Встречи"
    api.configure_share_labels({**LABELS, "folder": "Meetings"})
    assert api._share_library() == tmp_path / "data" / "Встречи"


def test_show_selects_the_file_in_its_folder(api, desktop, isolated_output_dir):
    _save_meeting(isolated_output_dir)

    assert _share(api, STEM, ["transcript"], action="show")["state"] == "done"
    assert desktop["revealed"][0].name == f"{BASE} - транскрипт.txt"
    assert _share(api, STEM, [], action="show")["state"] == "done"
    assert desktop["opened"][0].name == "2026-12-23 10-30 Планирование релиза"
    assert desktop["copied"] == []


def test_the_open_meeting_is_shared_as_the_page_shows_it(api, desktop, isolated_output_dir):
    _save_meeting(isolated_output_dir, analysis=False)
    api._last_stem = STEM
    api._last_segments = [Segment(0, 1, "Исправленный текст", speaker="me")]
    api._last_analysis = {"summary": "Ещё не сохранено"}
    api._question_history = [{"question": "Кто?", "answer": {"answer": "Анна"}}]

    _share(api, STEM, ["summary", "transcript", "questions"])

    texts = [Path(path).read_text(encoding="utf-8-sig") for path in desktop["copied"][0]]
    assert "Ещё не сохранено" in texts[0]
    assert "Исправленный текст" in texts[1]
    assert "Анна" in texts[2]


def test_a_recording_already_in_the_folder_outlives_its_source(api, desktop, isolated_output_dir, recordings):
    _save_meeting(isolated_output_dir, recordings)
    _share(api, STEM, ["recording"], "mp3")
    for path in recordings.iterdir():
        path.unlink()

    info = api.get_share_info(STEM)
    assert list(info["formats"]) == ["mp3"] and info["formats"]["mp3"]["ready"] is True
    assert _share(api, STEM, ["recording"], "mp3")["state"] == "done"
    assert desktop["copied"][1][0].name.endswith("запись.mp3")
    result = _share(api, STEM, ["recording"], "wav")
    assert (result["state"], result["error"]["key"]) == ("error", "error.shareNothing")


def test_a_newer_job_replaces_the_older_one(api, desktop, isolated_output_dir, recordings, monkeypatch):
    _save_meeting(isolated_output_dir, recordings)
    started, real = threading.Event(), share.mix_tracks

    def slow(tracks, path, audio_format, *, progress=None, cancelled=None):
        started.set()
        while not cancelled():
            time.sleep(0.005)
        return real(tracks, path, audio_format, progress=progress, cancelled=cancelled)

    monkeypatch.setattr(share, "mix_tracks", slow)
    first = api.share_meeting(STEM, ["recording"], "mp3")
    assert started.wait(5)

    result = _share(api, STEM, ["transcript"])

    assert result["state"] == "done" and result["id"] != first["job"]
    assert [path.name for path in desktop["copied"][0]] == [f"{BASE} - транскрипт.txt"]
    assert len(desktop["copied"]) == 1


def test_a_cancelled_job_copies_nothing(api, desktop, isolated_output_dir, recordings, monkeypatch):
    _save_meeting(isolated_output_dir, recordings)

    def cancelled_mix(tracks, path, audio_format, *, progress=None, cancelled=None):
        api.cancel_share()
        assert cancelled()
        raise share.MixCancelled()

    monkeypatch.setattr(share, "mix_tracks", cancelled_mix)

    assert _share(api, STEM, ["recording"], "mp3")["state"] == "cancelled"
    assert desktop["copied"] == [] and api._share_job is None
    assert api.cancel_share() == {"ok": True, "cancelled": False}


def test_a_job_cancelled_after_the_files_are_ready_leaves_the_clipboard_alone(api, desktop, isolated_output_dir, monkeypatch):
    _save_meeting(isolated_output_dir)
    build = WebApi._share_build

    def cancelled_at_the_end(self, *args, **kwargs):
        result = build(self, *args, **kwargs)
        self.cancel_share()
        return result

    monkeypatch.setattr(WebApi, "_share_build", cancelled_at_the_end)

    assert _share(api, STEM, ["summary"])["state"] == "cancelled"
    assert desktop["copied"] == []


def test_a_failure_is_reported_and_only_for_what_was_asked(api, desktop, isolated_output_dir, recordings, monkeypatch):
    _save_meeting(isolated_output_dir, recordings)

    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(share, "mix_tracks", full)
    result = _share(api, STEM, ["recording"], "mp3")
    assert result["error"] == {"key": "error.shareFailed", "params": {"message": "disk full"}}
    assert _share(api, STEM, ["summary"])["state"] == "done"

    monkeypatch.setattr(share, "set_clipboard_files", full)
    assert _share(api, STEM, ["summary"])["state"] == "error"


@pytest.mark.parametrize("args", [([], "mp3", "copy"), (["summary"], "ogg", "copy"), (["summary"], "mp3", "send"), ("summary", "mp3", "copy")])
def test_an_impossible_request_is_refused(api, isolated_output_dir, args):
    _save_meeting(isolated_output_dir)
    assert api.share_meeting(STEM, *args)["error"]["key"] == "error.shareNothing"


def test_the_window_knows_what_can_be_shared(api, isolated_output_dir, recordings):
    _save_meeting(isolated_output_dir, recordings, analysis=False)
    output.save_meeting_link(STEM, "https://meet.google.com/abc-defg-hij", out_dir=isolated_output_dir)

    info = api.get_share_info(STEM)

    assert [item["kind"] for item in info["items"]] == ["transcript"]
    assert info["items"][0]["size"] > 50
    assert info["formats"]["mp3"] == {"size": 12000, "ready": False}
    assert info["formats"]["wav"]["size"] > info["formats"]["flac"]["size"] > info["formats"]["mp3"]["size"]
    assert info["link"] == "https://meet.google.com/abc-defg-hij" and info["folder"] == ""
    assert api.get_share_info("meeting_unknown")["error"]["key"] == "error.shareNotSaved"
    assert api.get_share_info("../secret")["ok"] is False


def test_copied_files_look_like_explorers():
    block = dropped_files_block([Path("C:/Встречи/а.mp3"), Path("C:/b.txt")])
    assert block[:20] == (20).to_bytes(4, "little") + bytes(12) + (1).to_bytes(4, "little")
    assert block[20:].decode("utf-16-le") == "C:\\Встречи\\а.mp3\0C:\\b.txt\0\0"


# ---------------------------------------------------------------- link
def test_a_link_can_be_added_changed_and_forgotten(api, isolated_output_dir):
    _save_meeting(isolated_output_dir)

    assert api.set_meeting_link(STEM, "meet.google.com/abc-defg-hij") == {
        "ok": True, "link": "https://meet.google.com/abc-defg-hij",
    }
    row = _events(api, "meeting_history")[-1][0]
    assert (row["link"], row["title"]) == ("https://meet.google.com/abc-defg-hij", "Планирование релиза")
    assert api.set_meeting_link(STEM, "javascript:alert(1)")["error"]["key"] == "error.linkInvalid"
    assert output.load_meeting_link(STEM, out_dir=isolated_output_dir).endswith("hij")
    assert api.set_meeting_link(STEM, "")["link"] == ""
    assert "link" not in json.loads((isolated_output_dir / f"{STEM}.meta.json").read_text(encoding="utf-8"))
    assert api.set_meeting_link("meeting_unknown", "https://a.b")["error"]["key"] == "error.shareNotSaved"
    assert not (isolated_output_dir / "meeting_unknown.meta.json").exists()


def test_a_meet_recording_keeps_its_link_through_every_save(api, isolated_output_dir):
    api._share_note_call(STEM, "abc-defg-hij")
    assert output.list_saved_meetings(out_dir=isolated_output_dir) == []

    _save_meeting(isolated_output_dir)
    output.stamp_recording_metadata(STEM, out_dir=isolated_output_dir, mode="call")

    assert output.load_meeting_link(STEM, out_dir=isolated_output_dir) == "https://meet.google.com/abc-defg-hij"
    api._share_note_call("meeting_other", None)
    api._ephemeral_stems = {"meeting_private"}
    api._share_note_call("meeting_private", "abc-defg-hij")
    assert not list(isolated_output_dir.glob("meeting_other*")) + list(isolated_output_dir.glob("meeting_private*"))


# ------------------------------------------------- folders by themselves
def _library(tmp_path) -> Path:
    return tmp_path / "data" / "Встречи"


def _names(tmp_path) -> list[str]:
    library = _library(tmp_path)
    return sorted(path.name for path in library.rglob("*")) if library.is_dir() else []


def test_every_new_meeting_gets_a_folder(api, isolated_output_dir, recordings, tmp_path):
    _save_meeting(isolated_output_dir, recordings)

    api._share_catch_up()

    assert _names(tmp_path) == [
        "2026-12-23 10-30 Планирование релиза",
        f"{BASE} - запись.mp3", f"{BASE} - резюме.txt", f"{BASE} - транскрипт.txt",
    ]
    states = _events(api, "meetings_folder")
    assert [state["waiting"] for state in states] == [1, 0]
    # Up to date: nothing is scanned as waiting and nothing is written again.
    assert api._share_scan() == ([], 0)


def test_the_folder_follows_the_meeting(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()

    output.save_meeting_title(STEM, "Релиз 2.4", out_dir=isolated_output_dir)
    output.save_meeting_link(STEM, "https://meet.google.com/abc-defg-hij", out_dir=isolated_output_dir)
    api._share_catch_up()

    assert _names(tmp_path) == [
        "2026-12-23 10-30 Релиз 2.4", "2026-12-23 Релиз 2.4 - резюме.txt",
        "2026-12-23 Релиз 2.4 - транскрипт.txt", "Ссылка на Google Meet.url",
    ]
    # Improve replaced the text and dropped the summary made from the old one.
    _save_meeting(isolated_output_dir, title="Релиз 2.4", analysis=False, text="Новый текст")
    output.delete_saved_analysis(STEM, out_dir=isolated_output_dir)
    api._share_catch_up()
    assert "2026-12-23 Релиз 2.4 - резюме.txt" not in _names(tmp_path)


def test_folders_made_by_an_earlier_version_are_brought_up_to_date(api, isolated_output_dir, recordings, tmp_path, monkeypatch):
    without_audio = "meeting_2026-12-22_16-00-00"
    _save_meeting(isolated_output_dir, recordings)
    _save_meeting(isolated_output_dir, stem=without_audio, title="Другая")
    with monkeypatch.context() as earlier:
        earlier.setattr(meeting_folder, "TEXT_VERSION", "text-1")
        earlier.setattr(meeting_folder, "MIX_VERSION", "mix-1")
        earlier.setattr(meeting_folder, "speaker_name", lambda segment, labels: "them")
        earlier.setattr(share, "mix_tracks", lambda tracks, path, audio_format, **options: path.write_bytes(b"earlier"))
        api._share_catch_up()
        assert api._share_scan() == ([], 0)
    folder = _library(tmp_path) / "2026-12-23 10-30 Планирование релиза"
    other = _library(tmp_path) / "2026-12-22 16-00 Другая" / "2026-12-22 Другая - транскрипт.txt"
    assert "them: Привет" in other.read_text(encoding="utf-8-sig")
    (folder / f"{BASE} - резюме.txt").write_text("Мои правки", encoding="utf-8")

    assert set(api._share_scan()[0]) == {STEM, without_audio}
    api._share_catch_up()

    assert "them: " not in other.read_text(encoding="utf-8-sig")
    assert "them: " not in (folder / f"{BASE} - транскрипт.txt").read_text(encoding="utf-8-sig")
    assert (folder / f"{BASE} - запись.mp3").read_bytes() != b"earlier"
    # What the user changed is theirs, whatever the app has learned since.
    assert (folder / f"{BASE} - резюме.txt").read_text(encoding="utf-8") == "Мои правки"
    assert len(list(folder.iterdir())) == 3 and api._share_scan() == ([], 0)


def test_an_unsaved_summary_that_was_shared_stays_in_the_folder(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir, analysis=False)
    api._last_stem, api._last_segments = STEM, output.load_saved_meeting(STEM, out_dir=isolated_output_dir)["segments"]
    api._last_analysis = {"summary": "Ещё не сохранено"}
    _share(api, STEM, ["summary"])
    api._last_stem, api._last_segments = "", []

    output.save_meeting_link(STEM, "https://a.b/c", out_dir=isolated_output_dir)
    api._share_catch_up()

    assert f"{BASE} - резюме.txt" in _names(tmp_path)


def test_meetings_from_before_wait_until_the_user_asks(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir)
    api.settings.meetings_folder_since = time.time() + 60

    api._share_catch_up()
    assert _names(tmp_path) == []
    assert (api.get_meetings_folder_state()["waiting"], api.get_meetings_folder_state()["older"]) == (0, 1)

    assert api.add_older_meetings_to_folder()["waiting"] == 1
    api._share_catch_up()
    assert len(_names(tmp_path)) == 3
    assert api.get_meetings_folder_state()["older"] == 0


def test_a_folder_the_user_deleted_stays_deleted(api, isolated_output_dir, tmp_path):
    import shutil

    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    shutil.rmtree(_library(tmp_path) / "2026-12-23 10-30 Планирование релиза")

    output.save_meeting_title(STEM, "Другое", out_dir=isolated_output_dir)
    api._share_catch_up()

    assert _names(tmp_path) == []
    assert _share(api, STEM, ["transcript"])["state"] == "done"
    assert "2026-12-23 10-30 Другое" in _names(tmp_path)


def test_switched_off_nothing_appears_by_itself(api, isolated_output_dir, tmp_path):
    api.set_meetings_folder_auto(False)
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    assert _names(tmp_path) == []

    # Switching it on is about meetings from now on.
    state = api.set_meetings_folder_auto(True)
    assert (state["auto"], state["waiting"], state["older"]) == (True, 0, 1)
    assert {"meetings_folder_auto": True} in _events(api, "settings")


def test_no_copy_of_the_voices_when_recordings_are_to_be_deleted(api, isolated_output_dir, recordings, tmp_path):
    api.settings.delete_wav_after = True
    _save_meeting(isolated_output_dir, recordings)

    api._share_catch_up()

    assert not [name for name in _names(tmp_path) if name.endswith(".mp3")]
    assert api._share_scan() == ([], 0)


def test_a_recording_interrupts_the_quiet_work(api, isolated_output_dir, recordings, tmp_path, monkeypatch):
    _save_meeting(isolated_output_dir, recordings)
    real = share.mix_tracks

    def during_recording(tracks, path, audio_format, *, progress=None, cancelled=None):
        api.session = object()
        return real(tracks, path, audio_format, progress=progress, cancelled=cancelled)

    monkeypatch.setattr(share, "mix_tracks", during_recording)
    api._share_wake.clear()
    api._share_catch_up()

    assert not [name for name in _names(tmp_path) if ".mp3" in name]
    assert api._share_wake.is_set(), "the rest is done later"
    assert api._share_busy()
    api.session = None
    monkeypatch.setattr(share, "mix_tracks", real)
    api._share_catch_up()
    assert f"{BASE} - запись.mp3" in _names(tmp_path)


@pytest.mark.parametrize("flag", ["session", "_saving_recording", "_transcribing", "_batch_running", "_closing", "_share_job"])
def test_the_worker_waits_for_other_work(api, flag):
    assert api._share_busy() is False
    setattr(api, flag, object() if flag in ("session", "_share_job") else True)
    assert api._share_busy() is True


def test_a_failure_is_shown_and_not_repeated_until_something_changes(api, isolated_output_dir, recordings, monkeypatch):
    _save_meeting(isolated_output_dir, recordings)
    tries = []

    def full(*args, **kwargs):
        tries.append(True)
        raise OSError("disk full")

    monkeypatch.setattr(share, "mix_tracks", full)
    api._share_catch_up()
    api._share_catch_up()

    assert len(tries) == 1
    assert _events(api, "meetings_folder")[-1]["error"]["key"] == "error.meetingsFolder"
    output.save_meeting_title(STEM, "Другое", out_dir=isolated_output_dir)
    api._share_catch_up()
    assert len(tries) == 2


def test_deleting_a_meeting_deletes_its_folder(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None

    assert api.delete_meeting(STEM)["ok"] is True

    assert _names(tmp_path) == [] and _events(api, "warn") == []


def test_the_users_own_file_keeps_the_folder_of_a_deleted_meeting(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    folder = _library(tmp_path) / "2026-12-23 10-30 Планирование релиза"
    (folder / "мои заметки.docx").write_bytes(b"mine")
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None

    api.delete_meeting(STEM)

    assert [path.name for path in folder.iterdir()] == ["мои заметки.docx"]
    assert _events(api, "warn") == [{"key": "warn.meetingFolderKept", "params": {"path": str(folder)}}]


def test_a_meeting_deleted_during_the_build_leaves_no_folder(api, isolated_output_dir, recordings, tmp_path, monkeypatch):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()  # the folder exists already, the recording comes later
    _voice(recordings / f"{STEM}_me.wav")
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None
    real = share.mix_tracks

    def deleted_meanwhile(tracks, path, audio_format, **options):
        assert api.delete_meeting(STEM)["ok"]
        return real(tracks, path, audio_format, **options)

    monkeypatch.setattr(share, "mix_tracks", deleted_meanwhile)
    api._share_catch_up()

    assert _names(tmp_path) == [] and _events(api, "warn") == []
    assert not (isolated_output_dir / f"{STEM}.meta.json").exists()


def test_a_meeting_deleted_just_before_the_build_leaves_no_folder(api, isolated_output_dir, tmp_path, monkeypatch):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    output.save_meeting_title(STEM, "Другое", out_dir=isolated_output_dir)
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None
    content = WebApi._share_content

    def deleted_first(self, stem):
        self.delete_meeting(stem)
        return content(self, stem)

    monkeypatch.setattr(WebApi, "_share_content", deleted_first)
    api._share_catch_up()

    assert _names(tmp_path) == []


def test_a_folder_finished_while_the_deletion_starts_goes_too(api, isolated_output_dir, tmp_path):
    _save_meeting(isolated_output_dir)
    api._interview_discard_for_deleted = lambda stem: None
    # The worker ends between the click and the deletion of the files.
    api._interview_trace_forget = lambda stem: api._share_catch_up()

    assert api.delete_meeting(STEM)["ok"]

    assert _names(tmp_path) == [] and _events(api, "warn") == []


def test_a_meeting_deleted_as_its_build_ends_leaves_no_folder(api, isolated_output_dir, recordings, tmp_path, monkeypatch):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()  # an older record knows only the texts
    _voice(recordings / f"{STEM}_me.wav")
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None
    remember = WebApi._share_remember

    def deleted_first(self, stem, record):
        assert self.delete_meeting(stem)["ok"]
        remember(self, stem, record)

    monkeypatch.setattr(WebApi, "_share_remember", deleted_first)
    api._share_catch_up()

    # Nothing stays, and nobody is told that a folder was kept.
    assert _names(tmp_path) == [] and _events(api, "warn") == []


def test_deleting_does_not_wait_for_another_meetings_recording(api, isolated_output_dir, recordings, tmp_path, monkeypatch):
    other = "meeting_2026-12-22_16-00-00"
    _save_meeting(isolated_output_dir, stem=other, title="Другая")
    api._share_catch_up()
    _save_meeting(isolated_output_dir, recordings)
    api._interview_trace_forget = api._interview_discard_for_deleted = lambda stem: None
    mixing, finish = threading.Event(), threading.Event()

    def long_mix(tracks, path, audio_format, **options):
        mixing.set()
        assert finish.wait(20)
        path.write_bytes(b"mp3")

    monkeypatch.setattr(share, "mix_tracks", long_mix)
    worker = threading.Thread(target=api._share_catch_up)
    worker.start()
    try:
        assert mixing.wait(10)
        assert api.delete_meeting(other)["ok"]
        assert not [name for name in _names(tmp_path) if "Другая" in name]
        assert worker.is_alive()
    finally:
        finish.set()
        worker.join(20)
    assert f"{BASE} - запись.mp3" in _names(tmp_path)


# ------------------------------------------------------------ settings
def test_the_user_chooses_where_folders_go(api, isolated_output_dir, tmp_path, monkeypatch):
    chosen = tmp_path / "Мои встречи"
    chosen.mkdir()
    monkeypatch.setattr(share, "ask_for_folder", lambda start: str(chosen))

    state = api.choose_meetings_folder()

    assert state["ok"] and state["path"] == str(chosen) and list(chosen.iterdir()) == []
    assert {"meetings_folder": str(chosen)} in _events(api, "settings")
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    assert [path.name for path in chosen.iterdir()] == ["2026-12-23 10-30 Планирование релиза"]

    monkeypatch.setattr(share, "ask_for_folder", lambda start: None)
    assert api.choose_meetings_folder()["cancelled"] is True
    monkeypatch.setattr(share, "ask_for_folder", lambda start: str(tmp_path / "нет такой"))
    assert api.choose_meetings_folder()["error"]["key"] == "error.meetingsFolder"
    assert api.settings.meetings_folder == str(chosen)


def test_opening_the_folder_makes_it_first(api, desktop, tmp_path):
    assert api.open_meetings_folder() == {"ok": True}
    assert desktop["opened"] == [_library(tmp_path)] and _library(tmp_path).is_dir()


def test_the_worker_runs_after_labels_and_wakes_on_every_change(api, isolated_output_dir, monkeypatch, tmp_path):
    """The real thread, once: started by labels, woken by a rename, stopped."""
    monkeypatch.setattr(share, "SETTLE_S", 0.01)

    def appears(name: str) -> bool:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if name in _names(tmp_path):
                return True
            time.sleep(0.02)
        return False

    api.settings.meetings_folder_since = -1.0
    WebApi._share_start.__wrapped__(api)
    try:
        assert api.settings.meetings_folder_since > 0
        _save_meeting(isolated_output_dir)
        api._emit_meeting_history()
        assert appears(f"{BASE} - резюме.txt")
        assert api.rename_meeting(STEM, "Релиз 2.4")["ok"]
        assert appears("2026-12-23 Релиз 2.4 - резюме.txt")
    finally:
        api._share_stop.set()
        api._share_kick()
        api._share_thread.join(30)
    assert not api._share_thread.is_alive()
    assert len(_names(tmp_path)) == 3
    assert output.load_meeting_title(STEM, out_dir=isolated_output_dir) == "Релиз 2.4"


def test_a_meeting_saved_in_the_moment_of_the_start_is_not_an_earlier_one(api, isolated_output_dir, monkeypatch):
    """One clock tick, two roundings: the time stamp may come out a hair earlier."""
    started = 1798382381.2695436
    api.settings.meetings_folder_since = -1.0
    with monkeypatch.context() as clock:
        clock.setattr(share.time, "time", lambda: started)
        clock.setattr(share.threading.Thread, "start", lambda self: None)
        WebApi._share_start.__wrapped__(api)

    assert api._share_pending(STEM, {"saved_at": datetime.fromtimestamp(1798382381.269543).astimezone().isoformat()})
    assert not api._share_pending(STEM, {"saved_at": datetime.fromtimestamp(started - 60).astimezone().isoformat()})


def test_a_name_that_could_not_change_yet_is_not_counted_as_done(api, isolated_output_dir, tmp_path, monkeypatch):
    _save_meeting(isolated_output_dir)
    api._share_catch_up()
    output.save_meeting_title(STEM, "Итоги", out_dir=isolated_output_dir)
    with monkeypatch.context() as busy:
        busy.setattr("storage._PATIENCE", ())
        busy.setattr(Path, "rename", lambda self, target: (_ for _ in ()).throw(PermissionError(13, "in use")))
        api._share_catch_up()
        assert "2026-12-23 10-30 Планирование релиза" in _names(tmp_path)
        # Sharing works all the same; only the name is late.
        assert _share(api, STEM, ["transcript"])["state"] == "done"
    assert output.load_folder_record(STEM, out_dir=isolated_output_dir)["synced"] == ""

    api._share_failed.clear()  # a restart, or any change of the meeting
    api._share_catch_up()
    assert _names(tmp_path)[0] == "2026-12-23 10-30 Итоги" and len(_names(tmp_path)) == 3


def test_reading_a_meeting_takes_turns_with_saving_it(api, isolated_output_dir):
    """A save would be refused while the folder worker has the file open."""
    _save_meeting(isolated_output_dir)
    read = threading.Event()
    reader = threading.Thread(target=lambda: (api._share_content(STEM), read.set()))
    with api._output_lock:
        reader.start()
        assert not read.wait(0.1)
    assert read.wait(10)
    reader.join(10)


def test_a_rename_and_the_worker_never_undo_each_other(isolated_output_dir, monkeypatch):
    """Both rewrite the same sidecar; slow reads make a lost update certain."""
    _save_meeting(isolated_output_dir)
    real = output._load_meeting_metadata_payload

    def slow(stem, out_dir):
        payload = real(stem, out_dir)
        time.sleep(0.002)
        return payload

    monkeypatch.setattr(output, "_load_meeting_metadata_payload", slow)
    writers = [
        lambda i: output.save_meeting_title(STEM, f"Название {i}", out_dir=isolated_output_dir),
        lambda i: output.save_folder_record(STEM, {"path": str(i)}, out_dir=isolated_output_dir),
        lambda i: output.save_meeting_link(STEM, f"https://a.b/{i}", out_dir=isolated_output_dir),
        lambda i: output.stamp_recording_metadata(STEM, out_dir=isolated_output_dir, mode="call"),
    ]
    threads = [threading.Thread(target=lambda write=write: [write(i) for i in range(25)]) for write in writers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    meta = real(STEM, isolated_output_dir)
    assert (meta["title"], meta["folder"], meta["link"]) == ("Название 24", {"path": "24"}, "https://a.b/24")


def test_settings_survive_bad_values(tmp_path):
    import settings

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "meetings_folder": 5, "meetings_folder_auto": "yes", "meetings_folder_since": "now",
    }), encoding="utf-8")
    loaded = settings.load(path)
    assert (loaded.meetings_folder, loaded.meetings_folder_auto, loaded.meetings_folder_since) == ("", True, -1.0)
