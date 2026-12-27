"""A folder per meeting that people can read and send from (OUT-009).

``output/`` and ``recordings/`` are the app's own storage: names are
timestamps and one meeting is spread over a dozen files. This module keeps a
second copy for people: ``<library>/2026-12-23 10-30 Release planning/`` with
the recording as one file, the transcript, the summary, the answers and a
shortcut to the call.

What the user does in that folder stays theirs:

* a file they changed is never rewritten, renamed or deleted;
* a file or folder they deleted comes back only when they ask for it;
* a folder they renamed or moved inside the library keeps its new name.

Everything here is plain files and text; the bridge (``gui/webapi/share.py``)
decides when to build and what to do with the result. The words in names and
headings come from the page in the interface language (``Labels``).
"""
from __future__ import annotations

import contextlib
import hashlib
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field, fields
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Callable, Iterable, Mapping
from urllib.parse import quote, urlsplit

from storage import patiently
from transcribe.types import Segment, default_speaker_label

RECORDING_PREFIX = "recording."
# Raised when the app learns to make the same files better: folders that are
# already there follow, except for what the user changed in them.
TEXT_VERSION = "text-2"
MIX_VERSION = "mix-2"
_TITLE_LIMIT = 60
_TITLE_MIN = 8
# Explorer and many chats still refuse longer paths.
_PATH_LIMIT = 259
_LINK_LIMIT = 500
_STEM_START = re.compile(r"^meeting_(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:_\d+)?$")
_NUMBERED_SPEAKER = re.compile(r"Speaker (\d+)")


# ------------------------------------------------------------------- words
@dataclass(frozen=True)
class Labels:
    """Words in file names and headings, in the interface language."""

    folder: str = "Meetings"
    recording: str = "recording"
    transcript: str = "transcript"
    summary: str = "summary"
    questions: str = "questions"
    meet_link: str = "Google Meet link"
    call_link: str = "Call link"
    call: str = "Call"
    online: str = "Group call"
    room: str = "In the room"
    meeting: str = "Meeting"
    me: str = "Me"
    them: str = "Other side"
    unknown: str = "Unknown"
    speaker: str = "Speaker {number}"
    participants: str = "Participants"
    draft: str = "Draft: the transcript is not finished"
    decisions: str = "Decisions"
    tasks: str = "Tasks"
    key_questions: str = "Key questions"
    chapters: str = "Chapters"
    assignee: str = "Owner: {name}"
    deadline: str = "Due: {date}"
    minutes: str = "{minutes} min"
    hours: str = "{hours} h {minutes} min"

    @classmethod
    def from_payload(cls, payload: object) -> "Labels":
        """Labels sent by the page; anything unusable keeps the English word."""
        values = {}
        source = payload if isinstance(payload, Mapping) else {}
        for item in fields(cls):
            value = source.get(item.name)
            if isinstance(value, str) and value.strip():
                values[item.name] = " ".join(value.split())[:120]
        return cls(**values)


@dataclass
class MeetingContent:
    """Everything a meeting folder is made from."""

    stem: str
    title: str = ""
    started: datetime | None = None
    segments: list[Segment] = field(default_factory=list)
    analysis: dict | None = None
    questions: list[dict] = field(default_factory=list)
    link: str = ""
    mode: str = ""
    draft: bool = False


@dataclass(frozen=True)
class Item:
    """One file to keep up to date: its name, what it is made from, the writer."""

    name: str
    source: str
    write: Callable[[Path], None]
    size: int = 0


# ------------------------------------------------------------------- names
def clean_name(text: str, limit: int = _TITLE_LIMIT) -> str:
    """``text`` as a part of a Windows file name."""
    value = unicodedata.normalize("NFC", str(text or ""))
    value = re.sub(r"(?<=\d):(?=\d)", "-", value)
    value = re.sub(r"\s*:\s*", " - ", value)
    value = re.sub(r"[/\\|]", "-", value)
    value = re.sub(r'[<>"?*]', "", value)
    value = "".join(
        " " if char.isspace() else char
        for char in value
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    )
    value = " ".join(value.split())
    if len(value) > limit:
        cut = value[:limit]
        if not value[limit].isspace() and " " in cut:
            word = cut.rsplit(" ", 1)[0]
            cut = word if len(word) >= limit * 0.6 else cut
        value = cut
    return value.strip(" .-,;")


def meeting_start(stem: str, saved_at: object = "") -> datetime:
    """When the meeting began: the recording's own time stamp.

    ``saved_at`` is the moment the text was saved, so it only stands in for
    an imported file, whose name says nothing about time.
    """
    match = _STEM_START.match(str(stem or ""))
    if match:
        with contextlib.suppress(ValueError):
            return datetime.strptime(match.group(1), "%Y-%m-%d_%H-%M-%S")
    if isinstance(saved_at, datetime):
        value = saved_at
    else:
        try:
            value = datetime.fromisoformat(str(saved_at or "").strip())
        except ValueError:
            value = datetime.now()
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def _own_word(word: object, labels: Labels, roles: Mapping[str, str] | None = None) -> str:
    """The app's own word for a speaker in the reader's language, else ``""``.

    A speaker nobody has named is stored as "me", "them" or "Speaker 1", also
    in what a model wrote from the transcript. Those are not words for a file
    that other people read.
    """
    text = str(word or "").strip()
    numbered = _NUMBERED_SPEAKER.fullmatch(text)
    if numbered:
        return labels.speaker.replace("{number}", numbered.group(1))
    return (roles or {"me": labels.me, "them": labels.them}).get(text.lower(), "")


def _given_name(segment: Segment, labels: Labels) -> str:
    """The name a person gave this speaker, ``""`` while there is none."""
    name = str(segment.speaker_name or "").strip()
    return "" if _own_word(name, labels) else name


def speaker_name(segment: Segment, labels: Labels) -> str:
    return _given_name(segment, labels) or _own_word(
        default_speaker_label(segment.speaker_id) or segment.speaker_name or segment.speaker, labels,
    ) or labels.unknown


def participants(content: MeetingContent, labels: Labels) -> list[str]:
    """Named people other than the user, in the order they first speak."""
    names = (_given_name(segment, labels) for segment in content.segments if segment.speaker != "me")
    return list(dict.fromkeys(name for name in names if name))


def _roles(content: MeetingContent, labels: Labels) -> dict[str, str]:
    """Who "me" and "them" are in this meeting.

    A summary made before the other side got a name still says "them".
    """
    roles = {"me": labels.me, "them": labels.them}
    for role in roles:
        names = {_given_name(segment, labels) for segment in content.segments if segment.speaker == role}
        if len(names) == 1:
            roles[role] = names.pop() or roles[role]
    return roles


def display_title(content: MeetingContent, labels: Labels) -> str:
    """The meeting's title, or "Call, Anna" for one without a title."""
    if content.title.strip():
        return content.title.strip()
    kind = {"call": labels.call, "online": labels.online, "room": labels.room}.get(content.mode, labels.meeting)
    people = participants(content, labels)
    return f"{kind}, {people[0]}" if people else kind


def _path_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@dataclass(frozen=True)
class Names:
    folder: str
    recording: str
    transcript: str
    summary: str
    questions: str
    link: str


def names_for(content: MeetingContent, labels: Labels, library: Path) -> Names:
    """Folder and file names; long titles give way to the path limit."""
    started = content.started or meeting_start(content.stem)
    words = {
        kind: clean_name(getattr(labels, kind), 30) or kind
        for kind in ("recording", "transcript", "summary", "questions")
    }
    # The title is in the folder name and again in the file name; the rest is
    # dates, separators, the longest word, ``.flac.part`` and a `` (2)``.
    fixed = _path_units(str(library)) + 1 + 17 + 1 + 11 + 3 + max(map(len, words.values())) + 10 + 4
    limit = max(_TITLE_MIN, min(_TITLE_LIMIT, (_PATH_LIMIT - fixed) // 2))
    title = clean_name(display_title(content, labels), limit) or clean_name(labels.meeting, limit) or "Meeting"
    base = f"{started:%Y-%m-%d} {title}"
    meet = urlsplit(content.link).hostname == "meet.google.com" if content.link else True
    return Names(
        folder=f"{started:%Y-%m-%d %H-%M} {title}",
        recording=f"{base} - {words['recording']}",
        transcript=f"{base} - {words['transcript']}.txt",
        summary=f"{base} - {words['summary']}.txt",
        questions=f"{base} - {words['questions']}.txt",
        link=f"{clean_name(labels.meet_link if meet else labels.call_link, 60) or 'Link'}.url",
    )


# ------------------------------------------------------------------- texts
def _seconds(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) and value >= 0 else None
    parts = str(value).strip().strip("[]").split(":")
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    total = 0.0
    for number in numbers:
        total = total * 60 + number
    return total if math.isfinite(total) and total >= 0 else None


def _clock(value: object) -> str:
    seconds = _seconds(value)
    if seconds is None:
        return ""
    whole = int(seconds)
    return f"{whole // 3600:02d}:{whole % 3600 // 60:02d}:{whole % 60:02d}"


def _length(seconds: float, labels: Labels) -> str:
    minutes = max(1, int(round(seconds / 60)))
    if minutes < 60:
        return labels.minutes.replace("{minutes}", str(minutes))
    return labels.hours.replace("{hours}", str(minutes // 60)).replace("{minutes}", f"{minutes % 60:02d}")


def _head(content: MeetingContent, labels: Labels) -> list[str]:
    started = content.started or meeting_start(content.stem)
    duration = max((segment.end for segment in content.segments), default=0.0)
    when = f"{started:%Y-%m-%d %H:%M}"
    lines = [display_title(content, labels), f"{when}, {_length(duration, labels)}" if duration else when]
    people = participants(content, labels)
    if people:
        lines.append(f"{labels.participants}: {', '.join(people)}")
    if content.draft:
        lines.append(labels.draft)
    return [*lines, ""]


def render_transcript(content: MeetingContent, labels: Labels) -> str:
    lines = _head(content, labels)
    for segment in content.segments:
        lines.append(f"[{_clock(segment.start)}] {speaker_name(segment, labels)}: {segment.text}")
    return "\n".join(lines) + "\n"


def render_summary(content: MeetingContent, labels: Labels) -> str:
    """The generated summary as plain text; ``""`` when there is none."""
    analysis = content.analysis
    if not isinstance(analysis, dict):
        return ""
    body: list[str] = []
    roles = _roles(content, labels)
    summary = str(analysis.get("summary") or "").strip()
    if summary:
        body += [summary, ""]
    focus = analysis.get("focus")
    chosen = focus.get("sections") if isinstance(focus, dict) else None
    sections = {
        "decisions": labels.decisions, "tasks": labels.tasks,
        "questions": labels.key_questions, "chapters": labels.chapters,
    }
    for key, heading in sections.items():
        if isinstance(chosen, list) and key not in chosen:
            continue
        rows = [row for row in analysis.get(key) or [] if isinstance(row, dict)]
        lines = [line for line in (_summary_line(key, row, labels, roles) for row in rows) if line]
        if lines:
            body += [heading, *lines, ""]
    if not body:
        return ""
    return "\n".join(_head(content, labels) + body).rstrip() + "\n"


def _summary_line(key: str, row: dict, labels: Labels, roles: Mapping[str, str]) -> str:
    text = str(row.get("title" if key == "chapters" else "text") or "").strip()
    if not text:
        return ""
    if key == "chapters" and str(row.get("summary") or "").strip():
        text += f" — {str(row['summary']).strip()}"
    if key == "tasks":
        owner, due = (str(row.get(name) or "").strip() for name in ("assignee", "deadline"))
        details = [
            pattern.replace(mark, value)
            for value, pattern, mark in (
                (_own_word(owner, labels, roles) or owner, labels.assignee, "{name}"),
                (due, labels.deadline, "{date}"),
            )
            if value
        ]
        if details:
            text += f" ({'; '.join(details)})"
    moment = row.get("timestamp")
    clock = _clock(row.get("start") if moment is None else moment)
    return f"- [{clock}] {text}" if clock else f"- {text}"


def render_questions(content: MeetingContent, labels: Labels) -> str:
    """Questions asked about the meeting with their answers and quotes."""
    blocks: list[str] = []
    roles = _roles(content, labels)
    for entry in content.questions:
        question = str(entry.get("question") or "").strip()
        answer = entry.get("answer")
        text = str(answer.get("answer") or "").strip() if isinstance(answer, dict) else str(answer or "").strip()
        if not question or not text:
            continue
        lines = [question, text]
        evidence = answer.get("evidence") if isinstance(answer, dict) else None
        for source in evidence if isinstance(evidence, list) else []:
            if not isinstance(source, dict) or not str(source.get("excerpt") or "").strip():
                continue
            moment = source.get("timestamp")
            clock = _clock(source.get("start") if moment is None else moment)
            speaker = str(source.get("speaker") or "").strip()
            who = _own_word(speaker, labels, roles) or speaker
            lines.append(
                f"- {f'[{clock}] ' if clock else ''}{f'{who}: ' if who else ''}{str(source['excerpt']).strip()}"
            )
        blocks.append("\n".join(lines))
    if not blocks:
        return ""
    return "\n".join(_head(content, labels)) + "\n" + "\n\n".join(blocks) + "\n"


# -------------------------------------------------------------------- link
def normalize_link(value: object) -> str | None:
    """A web address safe to store and open, ``""`` for none, ``None`` if bad."""
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"
    if len(text) > _LINK_LIMIT or any(char.isspace() or ord(char) < 32 for char in text):
        return None
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - a bad port raises here, not in the browser
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or "." not in host or parts.username is not None:
        return None
    return text


def meet_link(code: object) -> str:
    return f"https://meet.google.com/{code}" if code else ""


def shortcut_text(link: str) -> str:
    """A Windows internet shortcut: a double click opens the browser."""
    return f"[InternetShortcut]\r\nURL={quote(link, safe=':/?#[]@!$&()*+,;=%~-._')}\r\n"


# ------------------------------------------------------------------- files
def _text_bytes(text: str) -> bytes:
    """Plain text any program opens: UTF-8 with its mark and Windows lines."""
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8-sig")


def write_shortcut(path: Path, link: str) -> None:
    _replace(path, shortcut_text(link).encode("ascii"))


def _replace(path: Path, data: bytes) -> None:
    unfinished = path.with_name(path.name + ".part")
    try:
        unfinished.write_bytes(data)
        patiently(partial(unfinished.replace, path))
    finally:
        with contextlib.suppress(OSError):
            unfinished.unlink(missing_ok=True)


def text_source(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def audio_source(tracks: Iterable[Path]) -> str:
    """Changes when a source track is replaced; ``""`` when one is missing."""
    parts = [MIX_VERSION]
    for path in tracks:
        try:
            stat = path.stat()
        except OSError:
            return ""
        parts.append(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}")
    return "|".join(parts) if len(parts) > 1 else ""


def text_items(content: MeetingContent, labels: Labels, names: Names) -> dict[str, Item]:
    """Every text the meeting has, ready to write."""
    items: dict[str, Item] = {}
    texts = {
        "transcript": (names.transcript, render_transcript(content, labels) if content.segments else ""),
        "summary": (names.summary, render_summary(content, labels)),
        "questions": (names.questions, render_questions(content, labels)),
    }
    for kind, (name, text) in texts.items():
        if text:
            data = _text_bytes(text)
            items[kind] = Item(name, text_source(text), lambda path, data=data: _replace(path, data), len(data))
    if content.link:
        items["link"] = Item(
            names.link, text_source(content.link), lambda path: write_shortcut(path, content.link),
        )
    return items


# ------------------------------------------------------------------ folder
def _identity(path: Path) -> int:
    try:
        return int(os.stat(path).st_ino)
    except OSError:
        return 0


def locate(record: object) -> Path | None:
    """The meeting's folder now, also after the user renamed it."""
    if not isinstance(record, dict) or not record.get("path"):
        return None
    path = Path(str(record["path"]))
    if path.is_dir():
        return path
    identity = record.get("id")
    if not identity:
        return None
    with contextlib.suppress(OSError):
        with os.scandir(path.parent) as entries:
            for entry in entries:
                if entry.is_dir() and _identity(Path(entry.path)) == identity:
                    return Path(entry.path)
    return None


def _free(parent: Path, name: str, *, ours: Path | None = None) -> Path:
    """``name`` in ``parent``, or ``name (2)`` when someone else holds it."""
    stem, suffix = os.path.splitext(name) if Path(name).suffix in {".txt", ".mp3", ".flac", ".wav", ".url"} else (name, "")
    for number in range(1, 1000):
        path = parent / (name if number == 1 else f"{stem} ({number}){suffix}")
        if not path.exists():
            return path
        with contextlib.suppress(OSError):
            if ours is not None and path.samefile(ours):
                return path
    raise OSError(f"no free name for {name}")


def is_untouched(path: Path, entry: Mapping) -> bool:
    """Whether ``path`` is still exactly what the app wrote."""
    try:
        stat = path.stat()
    except OSError:
        return False
    return stat.st_size == entry.get("size") and stat.st_mtime_ns == entry.get("mtime")


def _entry(path: Path, source: str) -> dict:
    stat = path.stat()
    return {"name": path.name, "size": stat.st_size, "mtime": stat.st_mtime_ns, "source": source}


def update_folder(
    record: object,
    library: Path,
    names: Names,
    items: Mapping[str, Item],
    *,
    gone: Iterable[str] = (),
    asked: Iterable[str] = (),
) -> tuple[dict, dict[str, Path], dict[str, OSError]]:
    """Bring the meeting's folder up to date.

    Returns the new record, the path of every item that is there now, and what
    could not be done: items by their kind, a new name as ``"name"`` (a file
    open in another program does not hold back the rest, it is tried again
    later). ``asked`` names the items the user wants right now:
    those come back even when the user deleted them, and so does a deleted
    folder. Everything else is only kept current. ``gone`` names texts the
    meeting no longer has. A cancelled mix or an unusable folder raises; the
    caller stores ``exc.record`` so the next run continues there.
    """
    current = dict(record) if isinstance(record, dict) else {}
    current["files"] = {
        kind: dict(entry) for kind, entry in dict(current.get("files") or {}).items() if isinstance(entry, dict)
    }
    asked = set(asked)
    done: dict[str, Path] = {}
    failed: dict[str, OSError] = {}
    try:
        folder = locate(current)
        if folder is None:
            if current.get("path") and not asked:
                return current, done, failed
            library.mkdir(parents=True, exist_ok=True)
            folder = _free(library, names.folder)
            folder.mkdir()
            current = {"path": str(folder), "name": folder.name, "files": {}}
        elif folder.name == current.get("name") and folder.name != names.folder:
            # Only a name the app gave follows the title.
            wanted = _free(folder.parent, names.folder, ours=folder)
            if wanted.name != folder.name:
                try:
                    folder = patiently(partial(folder.rename, wanted))
                    current["name"] = folder.name
                except OSError as exc:
                    failed["name"] = exc
        current.update(path=str(folder), id=_identity(folder))
        files = current["files"]

        for kind in gone:
            entry = files.get(kind)
            if entry is not None and is_untouched(folder / entry["name"], entry):
                with contextlib.suppress(OSError):
                    (folder / entry["name"]).unlink()
                    del files[kind]

        for kind, item in items.items():
            entry = files.get(kind)
            path = folder / entry["name"] if entry else None
            if path is not None and path.is_file():
                if not is_untouched(path, entry):
                    done[kind] = path
                    continue
                wanted = _free(folder, item.name, ours=path)
                if wanted.name != path.name and not _numbered(path.name, item.name):
                    try:
                        path = patiently(partial(path.rename, wanted))
                        entry["name"] = path.name
                    except OSError as exc:
                        failed["name"] = exc
                if entry["source"] == item.source:
                    done[kind] = path
                    continue
            elif path is not None and kind not in asked:
                continue
            else:
                path = _free(folder, item.name)
            try:
                item.write(path)
            except OSError as exc:
                failed[kind] = exc
                continue
            files[kind] = _entry(path, item.source)
            done[kind] = path
    except Exception as exc:
        exc.record = current  # type: ignore[attr-defined]
        raise
    return current, done, failed


def _numbered(name: str, wanted: str) -> bool:
    """``name`` is already ``wanted`` with a `` (2)``."""
    stem, suffix = os.path.splitext(wanted)
    return re.fullmatch(re.escape(stem) + r" \(\d+\)" + re.escape(suffix), name) is not None


def remove_folder(record: object) -> Path | None:
    """Delete what the app wrote; returns the folder when something stays."""
    folder = locate(record)
    if folder is None or not isinstance(record, dict):
        return None
    for entry in dict(record.get("files") or {}).values():
        path = folder / str(entry.get("name") or "")
        if is_untouched(path, entry):
            with contextlib.suppress(OSError):
                path.unlink()
    with contextlib.suppress(OSError):
        folder.rmdir()
    return folder if folder.exists() else None
