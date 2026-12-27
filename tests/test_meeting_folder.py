"""The readable folder a meeting gets: names, texts and the user's own changes (OUT-009)."""
from __future__ import annotations

import os
import re
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path

import pytest

import meeting_folder as mf
from diarize.assign import apply_display_names
from transcribe.types import Segment

RU = mf.Labels(
    folder="Встречи", recording="запись", transcript="транскрипт", summary="резюме",
    questions="вопросы", meet_link="Ссылка на Google Meet", call_link="Ссылка на звонок",
    call="Звонок", online="Групповой звонок", room="В комнате", meeting="Встреча",
    me="Я", them="Собеседник", unknown="Неизвестно", speaker="Спикер {number}", participants="Участники",
    draft="Черновик: расшифровка не закончена", decisions="Решения", tasks="Задачи",
    key_questions="Ключевые вопросы", chapters="Главы", assignee="Ответственный: {name}",
    deadline="Срок: {date}", minutes="{minutes} мин", hours="{hours} ч {minutes} мин",
)
STEM = "meeting_2026-12-23_10-30-00"


def _content(**changes) -> mf.MeetingContent:
    values = {
        "stem": STEM,
        "title": "Планирование релиза",
        "segments": [
            Segment(0.0, 8.0, "Привет! Давай пройдёмся по релизу.", speaker="them", speaker_name="Анна"),
            # The app never leaves the name empty: see ``apply_display_names``.
            Segment(9.0, 1860.0, "Давай.", speaker="me", speaker_name="me"),
        ],
        "analysis": {
            "summary": "Релиз в четверг.",
            "decisions": [{"text": "Выходим в четверг", "timestamp": "00:05:12"}],
            "tasks": [{"text": "Написать тест", "assignee": "Анна", "deadline": "вторник", "start": 65}],
            "questions": [], "chapters": [{"title": "Статус", "summary": "Сборка зелёная", "start": 0}],
        },
        "questions": [{"question": "Когда релиз?", "answer": {
            "answer": "В четверг.",
            "evidence": [{"timestamp": 312, "speaker": "them", "excerpt": "в четверг"}, {"excerpt": ""}],
        }}],
        "link": "https://meet.google.com/abc-defg-hij",
        "mode": "call",
    }
    values.update(changes)
    return mf.MeetingContent(**values)


def _build(content, library, record=None, **options):
    names = mf.names_for(content, RU, library)
    record, done, failed = mf.update_folder(record, library, names, mf.text_items(content, RU, names), **options)
    assert failed == {}
    return record, done


def _listing(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


# --------------------------------------------------------------- names
def test_folder_and_files_say_when_and_what(tmp_path):
    names = mf.names_for(_content(), RU, tmp_path)

    assert names.folder == "2026-12-23 10-30 Планирование релиза"
    assert names.recording == "2026-12-23 Планирование релиза - запись"
    assert names.transcript == "2026-12-23 Планирование релиза - транскрипт.txt"
    assert names.link == "Ссылка на Google Meet.url"
    assert mf.names_for(_content(link="https://zoom.us/j/1"), RU, tmp_path).link == "Ссылка на звонок.url"


@pytest.mark.parametrize("title, expected", [
    ("Мобильный клиент: баги", "Мобильный клиент - баги"),
    ("Созвон 10:30 / итоги", "Созвон 10-30 - итоги"),
    ('Кто? "Мы" <все>*|', "Кто Мы все-"),
    ("Точки в конце...", "Точки в конце"),
    ("  много \t пробелов\n", "много пробелов"),
    ("невидимый\u200b\u202eзнак", "невидимыйзнак"),
    ("Релиз 2.4", "Релиз 2.4"),
    (":::", ""),
])
def test_titles_become_valid_file_names(title, expected):
    assert mf.clean_name(title).rstrip("-").strip() == expected.rstrip("-").strip()
    assert not set('<>:"/\\|?*') & set(mf.clean_name(title))


def test_a_long_title_is_cut_between_words_and_paths_stay_short():
    title = "Очень длинное название встречи про планирование всего на свете и ещё немного"
    assert mf.clean_name(title) == "Очень длинное название встречи про планирование всего на"

    deep = Path("C:/") / ("папка" * 30)
    names = mf.names_for(_content(title=title), RU, deep)
    longest = max(names.transcript, f"{names.recording}.flac.part", key=len)
    assert len(str(deep / names.folder / longest)) <= 259


def test_a_meeting_without_a_title_is_named_by_its_kind_and_person():
    assert mf.display_title(_content(title=""), RU) == "Звонок, Анна"
    assert mf.display_title(_content(title=" ", segments=[], mode="room"), RU) == "В комнате"
    assert mf.display_title(_content(title="", segments=[], mode=""), RU) == "Встреча"


def _saved_segments(me: str = "", them: str = "") -> list[Segment]:
    """Two voices with the names the app itself stores for them."""
    return apply_display_names([
        Segment(0.0, 4.0, "Привет.", speaker="them"), Segment(5.0, 9.0, "Давай.", speaker="me"),
    ], me, them)


def test_the_apps_own_words_for_speakers_never_reach_the_files(tmp_path):
    analysis = {"summary": "Итог.", "tasks": [
        {"text": "Тест", "assignee": "me"}, {"text": "Отчёт", "assignee": "Them"},
        {"text": "Стенд", "assignee": "Speaker 2"}, {"text": "Письмо", "assignee": "Мария"},
    ]}
    content = _content(title="", segments=_saved_segments(), analysis=analysis)

    assert mf.names_for(content, RU, tmp_path).folder == "2026-12-23 10-30 Звонок"
    assert mf.render_transcript(content, RU).splitlines() == [
        "Звонок", "2026-12-23 10:30, 1 мин", "", "[00:00:00] Собеседник: Привет.", "[00:00:05] Я: Давай.",
    ]
    assert mf.render_summary(content, RU).splitlines()[-4:] == [
        "- Тест (Ответственный: Я)", "- Отчёт (Ответственный: Собеседник)",
        "- Стенд (Ответственный: Спикер 2)", "- Письмо (Ответственный: Мария)",
    ]
    assert "- [00:05:12] Собеседник: в четверг" in mf.render_questions(content, RU)


def test_a_later_name_replaces_the_apps_word_in_older_texts():
    # The summary and the answers were made before the speakers got names.
    analysis = {"tasks": [{"text": "Тест", "assignee": "me"}, {"text": "Отчёт", "assignee": "them"}]}
    content = _content(segments=_saved_segments("Пётр", "Анна"), analysis=analysis)

    assert mf.render_summary(content, RU).splitlines()[-2:] == [
        "- Тест (Ответственный: Пётр)", "- Отчёт (Ответственный: Анна)",
    ]
    assert "] Анна: в четверг" in mf.render_questions(content, RU)
    assert "Участники: Анна" in mf.render_transcript(content, RU).splitlines()

    # With several people on the other side "them" is nobody in particular.
    several = [*content.segments, Segment(10.0, 11.0, "Да.", speaker="them", speaker_name="Олег")]
    assert "Отчёт (Ответственный: Собеседник)" in mf.render_summary(_content(segments=several, analysis=analysis), RU)


def test_numbered_speakers_are_named_like_on_the_page():
    segments = [
        Segment(0.0, 1.0, "Раз.", speaker="unknown", speaker_id="speaker_1"),
        Segment(1.0, 2.0, "Два.", speaker="unknown", speaker_id="speaker_2", speaker_name="Speaker 2"),
        Segment(2.0, 3.0, "Три.", speaker="unknown", speaker_id="speaker_3", speaker_name="Олег"),
        Segment(3.0, 4.0, "Кто?", speaker="unknown"),
    ]
    text = mf.render_transcript(_content(segments=segments, mode="room"), RU)
    assert [line.split("] ")[1] for line in text.splitlines()[4:]] == [
        "Спикер 1: Раз.", "Спикер 2: Два.", "Олег: Три.", "Неизвестно: Кто?",
    ]
    assert text.splitlines()[2] == "Участники: Олег"


def test_the_page_sends_every_word_the_files_use():
    bridge = (Path(__file__).parents[1] / "frontend/src/lib/bridge.js").read_text(encoding="utf-8")
    sent = bridge.split("configure_share_labels({", 1)[1].split("});", 1)[0]
    assert set(re.findall(r"^\s+(\w+): ", sent, re.M)) == {field.name for field in fields(mf.Labels)}


def test_the_start_comes_from_the_recording_not_from_the_save():
    saved = datetime(2026, 12, 23, 11, 57, tzinfo=timezone.utc)
    assert mf.meeting_start(STEM, saved.isoformat()) == datetime(2026, 12, 23, 10, 30)
    # Two recordings in one second differ by a suffix.
    assert mf.meeting_start(f"{STEM}_2") == datetime(2026, 12, 23, 10, 30)
    # An imported file has no start; the save moment is shown in local time.
    assert mf.meeting_start("interview", saved.isoformat()) == saved.astimezone().replace(tzinfo=None)


def test_page_labels_replace_only_usable_words():
    labels = mf.Labels.from_payload({"folder": " Встречи ", "me": "", "them": 5, "extra": "x"})
    assert (labels.folder, labels.me, labels.them) == ("Встречи", "Me", "Other side")
    assert mf.Labels.from_payload(None) == mf.Labels()


# --------------------------------------------------------------- texts
def test_the_transcript_reads_without_the_app():
    text = mf.render_transcript(_content(), RU)
    assert text.splitlines() == [
        "Планирование релиза", "2026-12-23 10:30, 31 мин", "Участники: Анна", "",
        "[00:00:00] Анна: Привет! Давай пройдёмся по релизу.", "[00:00:09] Я: Давай.",
    ]
    assert "Черновик" in mf.render_transcript(_content(draft=True), RU)


def test_the_summary_keeps_sections_moments_and_owners():
    text = mf.render_summary(_content(), RU)
    assert text.splitlines()[4:] == [
        "Релиз в четверг.", "", "Решения", "- [00:05:12] Выходим в четверг", "",
        "Задачи", "- [00:01:05] Написать тест (Ответственный: Анна; Срок: вторник)", "",
        "Главы", "- [00:00:00] Статус — Сборка зелёная",
    ]
    only = {**_content().analysis, "focus": {"sections": ["decisions"]}}
    assert "Задачи" not in mf.render_summary(_content(analysis=only), RU)
    assert mf.render_summary(_content(analysis=None), RU) == ""
    assert mf.render_summary(_content(analysis={"summary": " "}), RU) == ""


def test_questions_keep_the_answer_and_its_quote():
    text = mf.render_questions(_content(), RU)
    assert text.splitlines()[4:] == ["Когда релиз?", "В четверг.", "- [00:05:12] Анна: в четверг"]
    assert mf.render_questions(_content(questions=[{"question": "?", "answer": None}]), RU) == ""


def test_long_meetings_show_hours_and_broken_moments_are_left_out():
    long = _content(segments=[Segment(0, 4320, "да", speaker="me")])
    assert "1 ч 12 мин" in mf.render_transcript(long, RU)
    odd = _content(analysis={"decisions": [{"text": "a", "timestamp": "скоро"}, {"text": "b", "start": float("inf")}]})
    assert "- a\n- b" in mf.render_summary(odd, RU)


# ---------------------------------------------------------------- link
@pytest.mark.parametrize("value, expected", [
    ("meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
    (" https://zoom.us/j/1?pwd=a#x ", "https://zoom.us/j/1?pwd=a#x"),
    ("", ""), (None, ""),
    ("javascript:alert(1)", None), ("file:///C:/Windows", None), ("https://", None),
    ("просто текст", None), ("https://a.b/\nX=1", None), ("https://user:pass@a.b", None),
    ("ftp://a.b/c", None), ("javascript://a.b/%0aalert(1)", None), ("https://a.b:port/", None), ("https://a.b/" + "x" * 500, None),
])
def test_only_web_addresses_are_accepted(value, expected):
    assert mf.normalize_link(value) == expected


def test_the_shortcut_opens_the_link():
    assert mf.shortcut_text("https://meet.google.com/abc-defg-hij") == (
        "[InternetShortcut]\r\nURL=https://meet.google.com/abc-defg-hij\r\n"
    )
    assert mf.shortcut_text("https://a.b/встреча").isascii()


# -------------------------------------------------------------- folder
@pytest.fixture()
def library(tmp_path) -> Path:
    path = tmp_path / "Встречи"
    path.mkdir()
    return path


def test_a_new_folder_holds_everything_the_meeting_has(library):
    record, done = _build(_content(), library)

    folder = library / "2026-12-23 10-30 Планирование релиза"
    assert _listing(folder) == [
        "2026-12-23 Планирование релиза - вопросы.txt",
        "2026-12-23 Планирование релиза - резюме.txt",
        "2026-12-23 Планирование релиза - транскрипт.txt",
        "Ссылка на Google Meet.url",
    ]
    assert set(done) == {"transcript", "summary", "questions", "link"}
    data = done["transcript"].read_bytes()
    assert data.startswith(b"\xef\xbb\xbf") and b"\r\n" in data and b"\r\r\n" not in data
    assert mf.locate(record) == folder


def test_nothing_is_rewritten_while_nothing_changed(library):
    record, done = _build(_content(), library)
    before = {path: path.stat().st_mtime_ns for path in done.values()}

    again, _ = _build(_content(), library, record)

    assert again == record
    assert before == {path: path.stat().st_mtime_ns for path in done.values()}


def test_a_new_title_renames_the_folder_and_its_files(library):
    record, _ = _build(_content(), library)

    record, done = _build(_content(title="Релиз 2.4"), library, record)

    assert [path.name for path in library.iterdir()] == ["2026-12-23 10-30 Релиз 2.4"]
    assert done["transcript"].name == "2026-12-23 Релиз 2.4 - транскрипт.txt"
    assert len(_listing(done["transcript"].parent)) == 4
    assert "Релиз 2.4" in done["transcript"].read_text(encoding="utf-8-sig")


def test_a_new_title_waits_for_a_file_that_is_open_elsewhere(library, monkeypatch):
    monkeypatch.setattr("storage._PATIENCE", (0.001,))
    record, _ = _build(_content(), library)
    folder = Path(record["path"])
    renamed = _content(title="Итоги")
    names = mf.names_for(renamed, RU, library)

    with open(folder / "Ссылка на Google Meet.url", encoding="utf-8"):
        record, done, failed = mf.update_folder(record, library, names, mf.text_items(renamed, RU, names))
    # The files are up to date, and the caller learns that a name is due.
    assert set(failed) == {"name"} and done["summary"].name == "2026-12-23 Итоги - резюме.txt"
    assert Path(record["path"]) == folder and folder.is_dir()

    record, _ = _build(renamed, library, record)
    assert _listing(library) == ["2026-12-23 10-30 Итоги"]
    assert all("Планирование" not in name for name in _listing(library / "2026-12-23 10-30 Итоги"))


def test_a_file_the_user_changed_is_theirs(library):
    record, done = _build(_content(), library)
    done["summary"].write_text("мои правки", encoding="utf-8")

    record, after = _build(_content(title="Другое", analysis={"summary": "Новое"}), library, record)

    assert after["summary"].name == "2026-12-23 Планирование релиза - резюме.txt"
    assert after["summary"].read_text(encoding="utf-8") == "мои правки"
    # The meeting lost its summary: only the app's own copy would go.
    record, _ = _build(_content(analysis=None), library, record, gone={"summary", "questions"})
    left = mf.locate(record)
    assert any("резюме" in name for name in _listing(left))
    assert mf.remove_folder(record) == left
    assert _listing(left) == ["2026-12-23 Планирование релиза - резюме.txt"]


def test_what_the_user_deleted_comes_back_only_on_request(library):
    record, done = _build(_content(), library)
    done["questions"].unlink()

    record, after = _build(_content(), library, record, asked={"transcript"})
    assert "questions" not in after and not done["questions"].exists()
    record, after = _build(_content(), library, record, asked={"questions"})
    assert after["questions"].is_file()

    folder = mf.locate(record)
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()
    same, after = _build(_content(), library, record)
    assert (same["path"], after) == (record["path"], {}) and not folder.exists()
    _, after = _build(_content(), library, record, asked={"summary"})
    assert after["transcript"].is_file() and after["summary"].is_file()


def test_a_folder_the_user_renamed_is_followed_and_keeps_its_name(library):
    record, _ = _build(_content(), library)
    renamed = mf.locate(record).rename(library / "Мой релиз")

    record, done = _build(_content(title="Релиз 2.4"), library, record)

    assert done["transcript"].parent == renamed
    assert [path.name for path in library.iterdir()] == ["Мой релиз"]


def test_a_text_the_meeting_lost_leaves_the_folder(library):
    record, done = _build(_content(), library)

    record, _ = _build(_content(analysis=None, questions=[], link=""), library, record,
                       gone={"summary", "questions", "link"})

    assert _listing(mf.locate(record)) == ["2026-12-23 Планирование релиза - транскрипт.txt"]


def test_two_meetings_with_one_name_do_not_share_a_folder(library):
    first, _ = _build(_content(), library)
    second, _ = _build(_content(stem=f"{STEM}_2"), library)
    assert mf.locate(second).name == "2026-12-23 10-30 Планирование релиза (2)"
    # The number stays while the name is taken, without endless renames.
    again, _ = _build(_content(stem=f"{STEM}_2"), library, second)
    assert again == second and mf.locate(first) != mf.locate(second)


def test_someone_elses_file_with_the_same_name_is_not_touched(library):
    record, done = _build(_content(analysis=None), library)
    foreign = done["transcript"].with_name("2026-12-23 Планирование релиза - резюме.txt")
    foreign.write_text("чужое", encoding="utf-8")

    _, after = _build(_content(), library, record)

    assert foreign.read_text(encoding="utf-8") == "чужое"
    assert after["summary"].name == "2026-12-23 Планирование релиза - резюме (2).txt"


def test_one_file_that_cannot_be_written_does_not_hold_back_the_rest(library):
    content = _content()
    names = mf.names_for(content, RU, library)
    items = mf.text_items(content, RU, names)

    def broken(path):
        raise OSError("open in another program")

    items = {"recording.mp3": mf.Item(f"{names.recording}.mp3", "s", broken), **items}
    record, done, failed = mf.update_folder(None, library, names, items)

    assert set(done) == set(record["files"]) == {"transcript", "summary", "questions", "link"}
    assert list(failed) == ["recording.mp3"]
    items["recording.mp3"] = mf.Item(f"{names.recording}.mp3", "s", lambda path: path.write_bytes(b"mp3"))
    record, done, failed = mf.update_folder(record, library, names, items)
    assert done["recording.mp3"].name == "2026-12-23 Планирование релиза - запись.mp3"
    assert failed == {} and len(list(library.iterdir())) == 1


def test_an_interrupted_update_continues_where_it_stopped(library):
    class Cancelled(Exception):
        pass

    content = _content()
    names = mf.names_for(content, RU, library)
    items = mf.text_items(content, RU, names)

    def stopped(path):
        raise Cancelled()

    items["recording.mp3"] = mf.Item(f"{names.recording}.mp3", "s", stopped)
    with pytest.raises(Cancelled) as caught:
        mf.update_folder(None, library, names, items)

    record = caught.value.record
    assert set(record["files"]) == {"transcript", "summary", "questions", "link"}
    again, _ = _build(content, library, record)
    assert again == record and len(list(library.iterdir())) == 1


def test_removing_a_meeting_removes_its_folder(library):
    record, _ = _build(_content(), library)
    assert mf.remove_folder(record) is None
    assert list(library.iterdir()) == []
    assert mf.remove_folder(record) is None
    assert mf.remove_folder(None) is None


def test_the_audio_source_changes_with_the_tracks(library):
    track = library / "m_me.wav"
    track.write_bytes(b"one")
    first = mf.audio_source([track])
    assert first and first == mf.audio_source([track])
    track.write_bytes(b"other")
    os.utime(track, ns=(1, 1))
    assert mf.audio_source([track]) not in ("", first)
    assert mf.audio_source([track, library / "gone.wav"]) == ""
    assert mf.audio_source([]) == ""
