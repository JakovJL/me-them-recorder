"""Write finalized transcripts to disk (plan items 17, 18).

Two files per recording, named by the same stem as the source audio:
  - meeting_<timestamp>.txt  : human-readable, me/them lines with offsets
  - meeting_<timestamp>.json : fixed schema, machine-readable

Source cleanup (item 18, Granola-style): optionally delete the intermediate
audio files after a successful write. Default off; configurable in settings.
"""
from __future__ import annotations

import contextlib
import functools
import json
import logging
import math
import threading
from datetime import datetime
from pathlib import Path
from typing import Iterable

from config import APP_VERSION, OUTPUT_DIR
from analysis.core import ICON_IDS as ANALYSIS_ICON_IDS
from storage import patiently
from transcribe.types import Segment, default_speaker_label, segment_speaker_label

log = logging.getLogger(__name__)


def _safe_stem(stem: str) -> str:
    """Validate a filename stem accepted by the public history bridge."""
    value = str(stem or "").strip()
    if not value or Path(value).name != value or value in {".", ".."}:
        raise ValueError("Некорректный идентификатор встречи.")
    return value


# Stems whose saved transcript needed the end<start heal. The warning fires
# once per process per meeting so a recurring history scan (the same file is
# parsed on every refresh and MCP query) cannot spam the log the way the old
# per-scan "skipping invalid saved meeting" line did.
_MISTIMED_WARNED_STEMS: set[str] = set()


def _warn_mistimed_healed(stem: str, count: int) -> None:
    if stem in _MISTIMED_WARNED_STEMS:
        return
    _MISTIMED_WARNED_STEMS.add(stem)
    log.warning(
        "healed %d mistimed segment(s) (end < start) in saved meeting %s",
        count,
        stem,
    )


def _segments_from_payload(payload: object, stem: str = "") -> list[Segment]:
    """Convert the stable transcript JSON schema back into Segment objects."""
    if isinstance(payload, dict) and "segments" in payload:
        payload = payload["segments"]
    if not isinstance(payload, list):
        raise ValueError("Файл транскрипта имеет неверный формат.")
    segments: list[Segment] = []
    mistimed = 0
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise ValueError("Файл транскрипта содержит повреждённый сегмент.")
        try:
            start = float(item["start"])
            end = float(item["end"])
            confidence_value = item.get("confidence")
            confidence = (
                None if confidence_value is None else float(confidence_value)
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                "Файл транскрипта содержит некорректные таймкоды."
            ) from exc
        if (
            not math.isfinite(start)
            or not math.isfinite(end)
            or start < 0
            or (confidence is not None and not math.isfinite(confidence))
        ):
            raise ValueError("Файл транскрипта содержит некорректные числа.")
        # A transposed pair (end < start) heals instead of failing the file:
        # Segment's constructor swaps it, so the meeting stays visible in
        # history instead of being dropped over one bad line.
        if end < start:
            mistimed += 1
        speaker = item.get("speaker")
        speaker_name = item.get("speaker_name")
        speaker_id = item.get("speaker_id")
        language = item.get("language")
        segments.append(Segment(
            start=start,
            end=end,
            text=item["text"],
            speaker=str(speaker) if speaker else "unknown",
            confidence=confidence,
            speaker_name=(str(speaker_name) if speaker_name else None),
            speaker_id=(str(speaker_id) if speaker_id else None),
            language=(str(language) if language else None),
        ))
    if mistimed:
        _warn_mistimed_healed(stem, mistimed)
    return segments


def load_saved_meeting(
    stem: str, out_dir: Path = OUTPUT_DIR
) -> dict[str, object]:
    """Load one saved transcript and its optional analysis by exact stem."""
    return _load_saved_meeting(stem, out_dir)


def _load_saved_meeting(
    stem: str, out_dir: Path, *, for_history: bool = False
) -> dict[str, object]:
    safe_stem = _safe_stem(stem)
    transcript_path = out_dir / f"{safe_stem}.json"
    try:
        transcript_payload = json.loads(transcript_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("Сохранённая встреча не найдена.") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Не удалось прочитать сохранённый транскрипт.") from exc
    is_draft = isinstance(transcript_payload, dict) and transcript_payload.get("draft") is True
    segments = _segments_from_payload(transcript_payload, stem=safe_stem)

    analysis = None
    analysis_path = out_dir / f"{safe_stem}.analysis.json"
    if analysis_path.is_file():
        try:
            value = json.loads(analysis_path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                analysis = value
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            log.warning("saved analysis read failed for %s: %s", safe_stem, exc)
    metadata = _load_meeting_metadata_payload(safe_stem, out_dir)
    # Date chain: the persisted sidecar value wins (stable across rewrites —
    # a rename or re-save cannot move the meeting in history), then the
    # ``meeting_`` stem's local timestamp, then the file mtime for legacy
    # stems — interpreted in the LOCAL timezone, like the parsed stem above,
    # so the history day never shifts by the UTC offset.
    saved_dt: datetime | None = None
    persisted_saved_at = metadata.get("saved_at")
    if isinstance(persisted_saved_at, str) and persisted_saved_at.strip():
        try:
            saved_dt = datetime.fromisoformat(persisted_saved_at.strip())
        except ValueError:
            saved_dt = None
    if saved_dt is None:
        try:
            saved_dt = datetime.strptime(
                safe_stem, "meeting_%Y-%m-%d_%H-%M-%S"
            )
        except ValueError:
            saved_dt = datetime.fromtimestamp(
                transcript_path.stat().st_mtime
            )
    saved_dt = saved_dt.astimezone()
    saved_at = saved_dt.isoformat()
    # The local calendar day (YYYY-MM-DD) is derived from the same instant as
    # ``saved_at`` so the history calendar never re-parses timestamps or does
    # timezone math on the client.
    day = saved_dt.strftime("%Y-%m-%d")
    mode_value = metadata.get("mode")
    result = {
        "stem": safe_stem,
        "segments": segments,
        "analysis": analysis,
        "saved_at": saved_at,
        "day": day,
        "draft": is_draft,
        "mode": mode_value if mode_value in _RECORDING_MODES else "",
        "link": _link_from_payload(metadata),
        "transcription": _transcription_metadata_from_payload(metadata),
    }
    if for_history:
        result["title"] = str(metadata.get("title", "")).strip()
    else:
        result["qa_history"] = load_qa_history(safe_stem, out_dir=out_dir)
    return result


# Sidecars share the transcript stem but are not transcripts; loading one
# only produces a warning and slows large output directories.
TRANSCRIPT_SIDECAR_SUFFIXES = (
    ".analysis.json",
    ".meta.json",
    ".qa.json",
    ".interview.json",
)

# Sidecar schema history:
#   1 (implicit, pre-alpha.294): title + optional transcription block only.
#   2 (alpha.294): adds schema_version/app_version stamps, an optional
#      persisted recording ``mode`` (call/room/online — reopen no longer
#      guesses it from files), and a persisted ``saved_at`` (history dates
#      stop following the file mtime on every rewrite). Optional additive keys:
#      ``link`` (the call's web address) and ``folder`` (where the readable
#      copy lives and what the app wrote there, see ``meeting_folder``).
META_SCHEMA_VERSION = 2
_RECORDING_MODES = {"call", "room", "online"}


def list_draft_stems(out_dir: Path = OUTPUT_DIR) -> set[str]:
    """Stems whose saved transcript is still a draft (retry pending).

    Reads only the ``draft`` wrapper flag, so a large transcript is parsed
    but its segments are not materialized. Corrupt or unreadable files are
    skipped: cleanup protection must never crash on a damaged meeting.
    """
    stems: set[str] = set()
    try:
        paths = list(out_dir.glob("*.json"))
    except OSError as exc:
        log.warning("draft transcript scan failed: %s", exc)
        return stems
    for path in paths:
        if path.name.endswith(TRANSCRIPT_SIDECAR_SUFFIXES):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and payload.get("draft") is True:
            stems.add(path.stem)
    return stems


_HISTORY_PREVIEW_CHARS = 180
_SEARCH_MIN_CHARS = 2
_SEARCH_SNIPPET_CONTEXT = 60


def _summary_excerpt(analysis: object) -> str:
    """The first sentence of a generated summary, for the history row."""
    if not isinstance(analysis, dict):
        return ""
    summary = analysis.get("summary")
    if not isinstance(summary, str):
        return ""
    text = " ".join(summary.split())
    if not text:
        return ""
    for mark in (". ", "! ", "? ", "; "):
        index = text.find(mark)
        if 0 < index < _HISTORY_PREVIEW_CHARS:
            return text[: index + 1]
    return text[:_HISTORY_PREVIEW_CHARS]


def _meeting_participants(segments: list) -> list[str]:
    """Who the user talked to: every distinct NAMED speaker except "me".

    Unnamed diarization voices ("Speaker 3") say nothing about who was
    there, so they stay out, like the unnamed ``them``/``unknown`` roles.
    """
    seen: set[str] = set()
    participants: list[str] = []
    for segment in segments:
        if getattr(segment, "speaker", "") == "me":
            continue
        label = segment_speaker_label(segment)
        if label in ("unknown", "them") or label in seen:
            continue
        if label == default_speaker_label(getattr(segment, "speaker_id", None)):
            continue
        seen.add(label)
        participants.append(label)
    return participants


MEETING_PRINT_BUCKETS = 48


def meeting_print(segments: list, duration: float) -> dict[str, str]:
    """Who spoke when, as two rings of ``MEETING_PRINT_BUCKETS`` digits.

    The meeting is cut into equal time buckets. Each digit (0–9) is the share
    of its bucket covered by speech: ``outer`` holds the user's own voice and
    every unattributed line, ``inner`` everything spoken by ``them``. Any
    speech at all shows as at least 1. A ring nobody spoke on is ``""``.
    """
    buckets = MEETING_PRINT_BUCKETS
    try:
        total = float(duration)
    except (TypeError, ValueError):
        total = 0.0
    if not math.isfinite(total) or total <= 0.0:
        return {"outer": "", "inner": ""}
    width = total / buckets
    rings = {"outer": [0.0] * buckets, "inner": [0.0] * buckets}
    for segment in segments:
        try:
            start = float(segment.start)
            end = float(segment.end)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(start) and math.isfinite(end)):
            continue
        start = max(0.0, start)
        end = min(total, end)
        if end <= start:
            continue
        ring = rings["inner" if getattr(segment, "speaker", None) == "them" else "outer"]
        first = min(buckets - 1, int(start / width))
        last = min(buckets - 1, int(math.ceil(end / width)) - 1)
        for index in range(first, last + 1):
            low = index * width
            ring[index] += max(0.0, min(end, low + width) - max(start, low))

    # Float rounding at a bucket edge must not read as speech.
    floor = width * 1e-6

    def encode(ring: list[float]) -> str:
        if not any(covered > floor for covered in ring):
            return ""
        return "".join(
            str(max(1, min(9, int(round(9 * covered / width))))) if covered > floor else "0"
            for covered in ring
        )

    return {"outer": encode(rings["outer"]), "inner": encode(rings["inner"])}


def list_saved_meetings(out_dir: Path = OUTPUT_DIR) -> list[dict[str, object]]:
    """Return readable saved transcripts, newest first, for the history UI."""
    meetings: list[dict[str, object]] = []
    try:
        paths = list(out_dir.glob("*.json"))
    except OSError as exc:
        log.warning("meeting history scan failed: %s", exc)
        return meetings
    for path in paths:
        # Sidecars share the transcript stem but are not transcripts; loading
        # one only produces a warning and slows large output directories.
        if path.name.endswith(TRANSCRIPT_SIDECAR_SUFFIXES):
            continue
        try:
            loaded = _load_saved_meeting(path.stem, out_dir, for_history=True)
            segments = loaded["segments"]
            assert isinstance(segments, list)
            saved_at = str(loaded["saved_at"])
            excerpt = next(
                (segment.text.strip() for segment in segments if segment.text.strip()),
                "",
            )
            duration = max((segment.end for segment in segments), default=0.0)
            seen_speakers: set[str] = set()
            speakers: list[str] = []
            for segment in segments:
                speaker = segment_speaker_label(segment)
                if speaker not in seen_speakers:
                    seen_speakers.add(speaker)
                    speakers.append(speaker)
            analysis = loaded.get("analysis")
            analysis_icon = (
                analysis.get("icon") if isinstance(analysis, dict) else None
            )
            meetings.append({
                "stem": path.stem,
                "saved_at": saved_at,
                "day": str(loaded["day"]),
                "draft": bool(loaded["draft"]),
                "segment_count": len(segments),
                "duration": round(max(0.0, duration), 3),
                "excerpt": excerpt[:_HISTORY_PREVIEW_CHARS],
                # The first sentence of the summary says what the meeting was
                # about; the row prefers it over the opening transcript line.
                "summary_excerpt": _summary_excerpt(analysis),
                "has_analysis": loaded["analysis"] is not None,
                "has_qa": (out_dir / f"{path.stem}.qa.json").is_file(),
                "has_interview": (out_dir / f"{path.stem}.interview.json").is_file(),
                "title": loaded["title"],
                "mode": loaded["mode"],
                "link": loaded["link"],
                "speakers": speakers,
                "participants": _meeting_participants(segments),
                # The meeting's picture for the history row: who spoke when.
                "print": meeting_print(segments, duration),
                # Which engine/model produced this transcript. ``loaded`` already
                # carries the normalized sidecar, so exposing it here costs no
                # extra read; legacy meetings report empty fields.
                "transcription": loaded["transcription"],
                "analysis_icon": (
                    analysis_icon
                    if isinstance(analysis_icon, str)
                    and analysis_icon in ANALYSIS_ICON_IDS
                    else None
                ),
            })
        except (OSError, ValueError) as exc:
            log.warning("skipping invalid saved meeting %s: %s", path, exc)
    meetings.sort(key=lambda item: str(item["saved_at"]), reverse=True)
    return meetings


def search_saved_meetings(
    query: str, out_dir: Path = OUTPUT_DIR, limit: int = 200
) -> list[dict[str, object]]:
    """Full-text search over saved transcripts for the history list.

    Case-insensitive (``casefold``) substring match on segment text. Each
    matching meeting reports its match count and the first hit: the segment
    start (to open the meeting at that moment) and a short snippet with the
    match offsets inside it, so the UI can highlight without re-searching.
    Queries shorter than two characters return nothing.
    """
    needle = " ".join(str(query or "").split()).casefold()
    if len(needle) < _SEARCH_MIN_CHARS:
        return []
    results: list[dict[str, object]] = []
    try:
        paths = list(out_dir.glob("*.json"))
    except OSError as exc:
        log.warning("meeting search scan failed: %s", exc)
        return results
    for path in paths:
        if path.name.endswith(TRANSCRIPT_SIDECAR_SUFFIXES):
            continue
        try:
            loaded = _load_saved_meeting(path.stem, out_dir, for_history=True)
        except (OSError, ValueError):
            continue
        segments = loaded["segments"]
        assert isinstance(segments, list)
        first: dict[str, object] | None = None
        count = 0
        for segment in segments:
            text = " ".join(str(segment.text or "").split())
            folded = text.casefold()
            index = folded.find(needle)
            if index < 0:
                continue
            count += folded.count(needle)
            if first is None:
                start = max(0, index - _SEARCH_SNIPPET_CONTEXT)
                end = min(len(text), index + len(needle) + _SEARCH_SNIPPET_CONTEXT)
                first = {
                    "start": round(float(segment.start or 0.0), 3),
                    "snippet": text[start:end],
                    "match_start": index - start,
                    "match_length": len(needle),
                    "clipped_start": start > 0,
                    "clipped_end": end < len(text),
                }
        if first is not None:
            results.append({"stem": path.stem, "count": count, **first})
        if len(results) >= limit:
            break
    return results


def delete_saved_meeting(stem: str, out_dir: Path = OUTPUT_DIR) -> list[str]:
    """Delete all output files for a saved meeting. Returns deleted paths."""
    safe_stem = _safe_stem(stem)
    deleted: list[str] = []
    for suffix in (
        ".json", ".txt", ".analysis.json", ".summary.md", ".meta.json", ".export.md",
        ".qa.json", ".interview.json", INTERVIEW_TRACE_SUFFIX,
    ):
        path = out_dir / f"{safe_stem}{suffix}"
        if path.is_file():
            path.unlink()
            deleted.append(str(path))
            log.info("output: deleted %s", path)
    if not deleted:
        raise ValueError("Сохранённая встреча не найдена.")
    return deleted


def delete_saved_analysis(stem: str, out_dir: Path = OUTPUT_DIR) -> list[str]:
    """Remove analysis-derived files after transcript content changes.

    The transcript and meeting metadata stay intact. The combined Markdown
    export is removed too because it embeds both the old transcript and its
    old analysis.
    """
    safe_stem = _safe_stem(stem)
    deleted: list[str] = []
    for suffix in (".analysis.json", ".summary.md", ".export.md"):
        path = out_dir / f"{safe_stem}{suffix}"
        if path.is_file():
            path.unlink()
            deleted.append(str(path))
            log.info("output: deleted stale derived file %s", path)
    return deleted


def delete_saved_questions(stem: str, out_dir: Path = OUTPUT_DIR) -> bool:
    """Remove ``<stem>.qa.json`` after a pass replaced the transcript text.

    Answers in the Q&A thread cite the text they were asked against, so a
    re-transcription (Improve / Transcribe again) makes them stale. A glossary
    apply keeps them: it only respells terms in the same text.
    """
    path = out_dir / f"{_safe_stem(stem)}.qa.json"
    if not path.is_file():
        return False
    path.unlink()
    log.info("output: deleted stale question thread %s", path)
    return True


def _load_meeting_metadata_payload(stem: str, out_dir: Path) -> dict[str, object]:
    """Return the valid meeting metadata object, or an empty object.

    Title and transcription provenance share one sidecar. Centralizing the
    tolerant read prevents either writer from erasing fields owned by the
    other when an older build created only a title. Reading waits for a writer:
    a file caught in the middle of being replaced would look like no metadata.
    """
    safe_stem = _safe_stem(stem)
    meta_path = out_dir / f"{safe_stem}.meta.json"
    with _METADATA_LOCK:
        if not meta_path.is_file():
            return {}
        try:
            value = json.loads(meta_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}


# A sidecar update reads the file, changes its own fields and writes all of it
# back. The meeting-folder worker does that next to the page (a rename, a new
# summary title), and callers hold different locks: without this one the later
# write would bring back what the other had just changed.
_METADATA_LOCK = threading.RLock()


def _metadata_update(func):
    @functools.wraps(func)
    def update(*args, **kwargs):
        with _METADATA_LOCK:
            return func(*args, **kwargs)

    return update


@_metadata_update
def save_meeting_title(stem: str, title: str, out_dir: Path = OUTPUT_DIR) -> Path:
    """Persist a user-friendly title without dropping provenance fields."""
    safe_stem = _safe_stem(stem)
    meta_path = out_dir / f"{safe_stem}.meta.json"
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    if title.strip():
        payload["title"] = title.strip()
    else:
        payload.pop("title", None)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(meta_path, json.dumps(payload, ensure_ascii=False, indent=2))
    return meta_path


def load_meeting_title(stem: str, out_dir: Path = OUTPUT_DIR) -> str:
    """Return the user-friendly title for a meeting, or empty string."""
    safe_stem = _safe_stem(stem)
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    return str(payload.get("title", "")).strip()


@_metadata_update
def _save_metadata_value(stem: str, key: str, value: object, out_dir: Path) -> Path:
    """Set one sidecar field (or drop it when empty), keeping all others."""
    safe_stem = _safe_stem(stem)
    meta_path = out_dir / f"{safe_stem}.meta.json"
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    if value:
        payload[key] = value
    else:
        payload.pop(key, None)
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(meta_path, json.dumps(payload, ensure_ascii=False, indent=2))
    return meta_path


def _link_from_payload(payload: dict[str, object]) -> str:
    from meeting_folder import normalize_link

    value = payload.get("link")
    return (normalize_link(value) or "") if isinstance(value, str) else ""


def load_meeting_link(stem: str, out_dir: Path = OUTPUT_DIR) -> str:
    """The web address of the call, or ``""``."""
    return _link_from_payload(_load_meeting_metadata_payload(_safe_stem(stem), out_dir))


def save_meeting_link(stem: str, link: str, out_dir: Path = OUTPUT_DIR) -> Path:
    """Remember the call's web address; ``""`` forgets it."""
    return _save_metadata_value(stem, "link", link, out_dir)


def load_folder_record(stem: str, out_dir: Path = OUTPUT_DIR) -> dict | None:
    """What ``meeting_folder.update_folder`` last wrote for this meeting."""
    value = _load_meeting_metadata_payload(_safe_stem(stem), out_dir).get("folder")
    return value if isinstance(value, dict) else None


def save_folder_record(stem: str, record: dict | None, out_dir: Path = OUTPUT_DIR) -> Path:
    return _save_metadata_value(stem, "folder", record, out_dir)


_DEFAULT_TRANSCRIPTION_METADATA = {
    "engine": "",
    # Legacy meetings without a sidecar are honestly unknown — never a
    # fabricated "improved" that unlocks source-audio deletion and hides the
    # Improve prompt.
    "quality": "unknown",
    "method": "",
    "model_id": "",
    "language": "",
    "remote_speakers_combined": False,
    "meeting_glossary": [],
}


def _normalized_metadata_glossary(value: object) -> list:
    from templates import serialize_entries
    from transcribe.glossary import normalize_entries

    return serialize_entries(normalize_entries(value))


def load_transcription_metadata(
    stem: str, out_dir: Path = OUTPUT_DIR
) -> dict[str, object]:
    """Load normalized quick/final/improved provenance for one meeting.

    Missing or invalid metadata belongs to a legacy finalized meeting. The
    transcript JSON schema stays a plain segment array; provenance is optional
    and backward-compatible in the existing metadata sidecar.
    """
    safe_stem = _safe_stem(stem)
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    return _transcription_metadata_from_payload(payload)


def _transcription_metadata_from_payload(payload: dict[str, object]) -> dict[str, object]:
    value = payload.get("transcription")
    if not isinstance(value, dict) or value.get("quality") not in {
        "quick", "improved", "final", "unknown"
    }:
        return {**_DEFAULT_TRANSCRIPTION_METADATA, "meeting_glossary": []}
    return {
        "engine": str(value.get("engine") or ""),
        "quality": value["quality"],
        "method": str(value.get("method") or ""),
        "model_id": str(value.get("model_id") or ""),
        "language": str(value.get("language") or ""),
        "remote_speakers_combined": (
            value.get("remote_speakers_combined") is True
        ),
        "meeting_glossary": _normalized_metadata_glossary(
            value.get("meeting_glossary")
        ),
        # Present only on a quick text whose end is not recognized yet.
        **({"incomplete": True} if value.get("incomplete") is True else {}),
    }


@_metadata_update
def save_transcription_metadata(
    stem: str,
    quality: str,
    method: str,
    model_id: str,
    language: str,
    out_dir: Path = OUTPUT_DIR,
    *,
    engine: str = "",
    remote_speakers_combined: bool = False,
    meeting_glossary: object = None,
    mode: str = "",
    stamp_saved_at: bool = False,
    incomplete: bool | None = None,
) -> Path:
    """Atomically persist transcript provenance beside the meeting title.

    Also stamps the sidecar versions, and the recording ``mode`` when a known
    one is given (an unknown/``"saved"`` value never erases a stored mode).
    ``stamp_saved_at=True`` (transcription completions) records this save as
    the meeting's moment; the default preserves an existing ``saved_at`` and
    only stamps a legacy sidecar that never had one, so re-saves and renames
    cannot move a meeting's history date.

    ``incomplete`` marks a quick text whose end is not recognized yet
    (BUG-122). ``None`` keeps the stored mark while the text stays quick; any
    other quality comes from a pass over the whole recording and clears it.
    """
    if quality not in {"quick", "improved", "final", "unknown"}:
        raise ValueError(f"invalid transcription quality: {quality!r}")
    safe_stem = _safe_stem(stem)
    meta_path = out_dir / f"{safe_stem}.meta.json"
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    existing_saved_at = payload.get("saved_at")
    if stamp_saved_at or not (
        isinstance(existing_saved_at, str) and existing_saved_at.strip()
    ):
        payload["saved_at"] = datetime.now().astimezone().isoformat()
    if mode in _RECORDING_MODES:
        payload["mode"] = mode
    payload["schema_version"] = META_SCHEMA_VERSION
    payload["app_version"] = APP_VERSION
    if incomplete is None:
        stored = _transcription_metadata_from_payload(payload)
        incomplete = bool(stored.get("incomplete"))
    payload["transcription"] = {
        "engine": str(engine or ""),
        "quality": quality,
        "method": str(method or ""),
        "model_id": str(model_id or ""),
        "language": str(language or ""),
        "remote_speakers_combined": bool(remote_speakers_combined),
        "meeting_glossary": _normalized_metadata_glossary(meeting_glossary),
    }
    if incomplete and quality == "quick":
        payload["transcription"]["incomplete"] = True
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        meta_path,
        json.dumps(payload, ensure_ascii=False, indent=2),
    )
    return meta_path


@_metadata_update
def stamp_recording_metadata(
    stem: str, out_dir: Path = OUTPUT_DIR, *, mode: str = ""
) -> Path:
    """Persist recording facts without provenance (draft saves).

    Draft saves stay retryable and deliberately write no provenance; they
    still stamp the capture mode, the save moment, and the sidecar versions
    so reopening a draft and listing history stay honest.
    """
    safe_stem = _safe_stem(stem)
    meta_path = out_dir / f"{safe_stem}.meta.json"
    payload = _load_meeting_metadata_payload(safe_stem, out_dir)
    payload["saved_at"] = datetime.now().astimezone().isoformat()
    if mode in _RECORDING_MODES:
        payload["mode"] = mode
    payload["schema_version"] = META_SCHEMA_VERSION
    payload["app_version"] = APP_VERSION
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        meta_path,
        json.dumps(payload, ensure_ascii=False, indent=2),
    )
    return meta_path


def load_recording_mode(stem: str, out_dir: Path = OUTPUT_DIR) -> str:
    """Persisted capture mode; ``""`` for legacy/absent/invalid values."""
    payload = _load_meeting_metadata_payload(_safe_stem(stem), out_dir)
    value = payload.get("mode")
    return value if value in _RECORDING_MODES else ""


def _hhmmss(seconds: float) -> str:
    """Format an offset as [HH:MM:SS]. Negative/NaN/inf -> [00:00:00]."""
    try:
        s = max(0, int(round(seconds)))
    except (ValueError, TypeError, OverflowError):
        s = 0
    return f"[{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}]"


def _atomic_write_text(path: Path, data: str) -> Path:
    """Write ``data`` to ``path`` atomically.

    Writes to a sibling ``<name>.tmp`` file in the same directory and then
    ``os.replace``-s it onto the target. The temp file lives next to the target
    on purpose so the rename stays same-volume (Windows raises ``WinError 17``
    for a cross-drive ``os.replace``) and so the original file is left untouched
    if the write or the rename fails. Mirrors ``settings.save`` and
    ``audio.io.save_stream_audio``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        patiently(lambda: tmp.replace(path))
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    return path


def write_text(
    segments: Iterable[Segment], path: Path, *, draft: bool = False
) -> Path:
    """Write the human-readable me/them transcript.

    Format:
      [00:00:03] Alice: Привет, как дела?
      [00:00:07] Bob:   Хорошо, спасибо.
    The label is the frozen display name (speaker_name) when present, else the
    role (me/them), else "unknown". Segments with speaker None / "unknown" are
    labeled "unknown".
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for index, seg in enumerate(segments):
        label = segment_speaker_label(seg)
        prefix = "[DRAFT] " if draft and index == 0 else ""
        lines.append(f"{prefix}{_hhmmss(seg.start)} {label}: {seg.text}")
    _atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))
    log.info("output: wrote %s (%d lines)", path, len(lines))
    return path


def write_json(
    segments: Iterable[Segment], path: Path, *, draft: bool = False
) -> Path:
    """Write the machine-readable transcript with the fixed schema.

    Schema (plan item 17):
      [{ "start": float, "end": float, "speaker": str,
          "speaker_name": str|null, "speaker_id": str|null,
          "text": str, "confidence": float|null }, ...]
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "start": float(seg.start),
            "end": float(seg.end),
            "speaker": seg.speaker or "unknown",
            "speaker_name": seg.speaker_name,
            "speaker_id": seg.speaker_id,
            "text": seg.text,
            "confidence": (None if seg.confidence is None else float(seg.confidence)),
            "language": seg.language,
        }
        for seg in segments
    ]
    value: object = {"draft": True, "segments": payload} if draft else payload
    _atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2))
    log.info("output: wrote %s (%d segments)", path, len(payload))
    return path


def write_both(
    segments: list[Segment],
    stem: str,
    out_dir: Path = OUTPUT_DIR,
    wav_paths: dict[str, Path] | None = None,
    delete_wav: bool = False,
    *,
    draft: bool = False,
) -> dict[str, Path]:
    """Write .txt + .json and optionally delete the source audio.

    Returns a dict {"txt": ..., "json": ...} (source audio is removed only
    AFTER both writes succeed, so a write failure never loses the audio).
    """
    txt_path = out_dir / f"{stem}.txt"
    json_path = out_dir / f"{stem}.json"
    write_text(segments, txt_path, draft=draft)
    write_json(segments, json_path, draft=draft)

    if delete_wav and wav_paths:
        for label, wav in wav_paths.items():
            try:
                wav.unlink()
                log.info("output: deleted source audio %s (%s)", wav, label)
            except OSError as exc:
                log.warning("output: couldn't delete %s: %s", wav, exc)
    return {"txt": txt_path, "json": json_path}


def _analysis_item(item: dict, text_key: str = "text") -> str:
    timestamp = item.get("timestamp") or item.get("start")
    prefix = f"[{timestamp}] " if timestamp else ""
    return f"{prefix}{str(item.get(text_key) or '').strip()}".strip()


def write_analysis(
    analysis: dict, stem: str, out_dir: Path = OUTPUT_DIR
) -> dict[str, Path]:
    """Save optional meeting analysis without changing transcript schemas."""
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = out_dir / f"{stem}.summary.md"
    json_path = out_dir / f"{stem}.analysis.json"

    lines = ["# Резюме встречи", "", str(analysis.get("summary") or "—").strip()]
    sections = (
        ("Решения", "decisions"),
        ("Задачи", "tasks"),
        ("Ключевые вопросы", "questions"),
    )
    for title, key in sections:
        lines.extend(["", f"## {title}", ""])
        items = analysis.get(key) or []
        if not items:
            lines.append("—")
            continue
        for item in items:
            text = _analysis_item(item)
            if key == "tasks":
                details = []
                if item.get("assignee"):
                    details.append(f"ответственный: {item['assignee']}")
                if item.get("deadline"):
                    details.append(f"срок: {item['deadline']}")
                if details:
                    text += f" ({'; '.join(details)})"
            lines.append(f"- {text}")

    lines.extend(["", "## Главы", ""])
    chapters = analysis.get("chapters") or []
    if chapters:
        for chapter in chapters:
            title = _analysis_item(chapter, "title")
            summary = str(chapter.get("summary") or "").strip()
            lines.append(f"- **{title}** — {summary}" if summary else f"- **{title}**")
    else:
        lines.append("—")
    if analysis.get("model"):
        lines.extend(["", f"_Модель: {analysis['model']}_"])

    _atomic_write_text(markdown_path, "\n".join(lines).rstrip() + "\n")
    _atomic_write_text(
        json_path,
        json.dumps(analysis, ensure_ascii=False, indent=2) + "\n",
    )
    log.info("output: wrote meeting analysis %s and %s", markdown_path, json_path)
    return {"summary": markdown_path, "analysis": json_path}


QA_SIDECAR_VERSION = 1


def write_qa_history(
    history: list[dict], stem: str, out_dir: Path = OUTPUT_DIR
) -> Path | None:
    """Persist the workspace Q&A chat as ``<stem>.qa.json``.

    Returns the written path, or ``None`` when ``history`` is empty (an
    empty chat never creates a sidecar). The payload is versioned so a
    future schema change can migrate old files.
    """
    if not history:
        return None
    safe_stem = _safe_stem(stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{safe_stem}.qa.json"
    payload = {"version": QA_SIDECAR_VERSION, "entries": history}
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
    return path


def load_qa_history(stem: str, out_dir: Path = OUTPUT_DIR) -> list[dict]:
    """Return the saved Q&A chat for a meeting, or ``[]`` when absent/corrupt."""
    safe_stem = _safe_stem(stem)
    path = out_dir / f"{safe_stem}.qa.json"
    if not path.is_file():
        return []
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        entries = value.get("entries") if isinstance(value, dict) else None
        if not isinstance(entries, list):
            return []
        return [
            entry for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("question"), str)
        ]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        log.warning("saved Q&A read failed for %s: %s", safe_stem, exc)
        return []


INTERVIEW_SIDECAR_VERSION = 1
# Append-only Interview trace (INT-014). ``*.json`` scans never match it, so
# it stays out of history, search and export by construction.
INTERVIEW_TRACE_SUFFIX = ".interview.trace.jsonl"


def append_interview_trace(
    stem: str, lines: list[str], out_dir: Path = OUTPUT_DIR
) -> Path:
    """Append JSON lines to ``<stem>.interview.trace.jsonl``.

    The trace is the one deliberate append-only file (it only grows; readers
    skip a torn last line), written by the single trace writer thread.
    """
    safe_stem = _safe_stem(stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{safe_stem}{INTERVIEW_TRACE_SUFFIX}"
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write("".join(f"{line}\n" for line in lines))
        handle.flush()
    return path


def _normalize_interview_history_entry(entry: dict) -> dict:
    """One history entry with the additive Ghost fields normalized.

    The v1 schema stays additive: ``tier`` (``"quick"``/``"full"``),
    ``request_id`` and ``kb_files`` appear only when the generating request
    carried them, so pre-Ghost entries round-trip byte-identically. An
    unknown tier value or a non-integer request id is dropped instead of
    failing the whole sidecar. ``kb_files`` is a metadata list of relative
    paths supplied by the trusted knowledge store: strings are kept in order
    and never resolved or clipped; a non-list value is dropped.
    """
    normalized = dict(entry)
    tier = normalized.get("tier")
    if tier not in ("quick", "full"):
        normalized.pop("tier", None)
    request_id = normalized.get("request_id")
    if request_id is None:
        normalized.pop("request_id", None)
    else:
        try:
            normalized["request_id"] = int(request_id)
        except (TypeError, ValueError):
            normalized.pop("request_id", None)
    if "kb_files" in normalized:
        kb_files = normalized.get("kb_files")
        if isinstance(kb_files, list):
            normalized["kb_files"] = [
                item for item in kb_files if isinstance(item, str) and item
            ]
        else:
            normalized.pop("kb_files", None)
    return normalized


def _interview_history_entries(history: list) -> list[dict]:
    """Validated history list with additive normalization; raises ValueError."""
    if not all(
        isinstance(entry, dict) and isinstance(entry.get("question"), str)
        for entry in history
    ):
        raise ValueError("Сессия интервью содержит повреждённую историю.")
    return [_normalize_interview_history_entry(entry) for entry in history]


def _serialize_interview_segment(segment: Segment) -> dict:
    """One Segment as the stable transcript-schema dictionary."""
    return {
        "start": float(segment.start),
        "end": float(segment.end),
        "speaker": segment.speaker or "unknown",
        "speaker_name": segment.speaker_name,
        "speaker_id": segment.speaker_id,
        "text": segment.text,
        "confidence": (None if segment.confidence is None else float(segment.confidence)),
        "language": segment.language,
    }


def _coerce_interview_segments(value: object, stem: str = "") -> list[dict]:
    """Validate the sidecar segment list; accept Segment objects or dicts."""
    if not isinstance(value, list):
        raise ValueError("Файл интервью имеет неверный формат.")
    coerced: list[dict] = []
    for item in value:
        if isinstance(item, Segment):
            coerced.append(_serialize_interview_segment(item))
            continue
        if not isinstance(item, dict):
            raise ValueError("Файл интервью содержит повреждённый сегмент.")
        coerced.append(item)
    # Shape/schema validation reuses the transcript loader so a malformed
    # segment surfaces the same clear ValueError the bridge can warn about.
    _segments_from_payload(coerced, stem=stem)
    return coerced


def write_interview_session(
    stem: str, session: dict, out_dir: Path = OUTPUT_DIR
) -> Path:
    """Persist one interview session as additive ``<stem>.interview.json``.

    ``session`` carries ``{"profile", "segments", "history"}`` (plus optional
    ``version`` which must be 1). Segments are serialized Segment dictionaries
    in the stable transcript schema; history entries keep question/answer/
    details/model/usage/created_at/segments_count/snapshot_end snapshot
    metadata. The additive Ghost fields ``tier`` and ``request_id`` are
    preserved (normalized) when present; the additive ``kb_files`` metadata
    list is preserved when present. Pre-Ghost and pre-knowledge entries stay
    unchanged. The write is atomic via ``_atomic_write_text`` (concurrent
    bridge writers serialize under their ``_output_lock``). Raises ValueError
    on a bad stem or shape so the bridge can warn.
    """
    safe_stem = _safe_stem(stem)
    if not isinstance(session, dict):
        raise ValueError("Сессия интервью имеет неверный формат.")
    version = session.get("version", INTERVIEW_SIDECAR_VERSION)
    if version != INTERVIEW_SIDECAR_VERSION:
        raise ValueError("Неподдерживаемая версия сессии интервью.")
    profile = session.get("profile")
    raw_segments = session.get("segments")
    history = session.get("history")
    if not isinstance(profile, dict):
        raise ValueError("Сессия интервью не содержит профиль.")
    if not isinstance(history, list):
        raise ValueError("Сессия интервью содержит повреждённую историю.")
    normalized_history = _interview_history_entries(history)
    segments = _coerce_interview_segments(raw_segments, stem=safe_stem)
    payload = {
        "version": INTERVIEW_SIDECAR_VERSION,
        "profile": profile,
        "segments": segments,
        "history": normalized_history,
    }
    # Additive: the named preparation profile the session used.
    ref = session.get("preparation_profile")
    if isinstance(ref, dict) and isinstance(ref.get("id"), str) and isinstance(ref.get("name"), str):
        payload["preparation_profile"] = {"id": ref["id"], "name": ref["name"]}
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{safe_stem}.interview.json"
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
    log.info(
        "output: wrote interview session %s (%d history)",
        path,
        len(normalized_history),
    )
    return path


def load_interview_session(
    stem: str, out_dir: Path = OUTPUT_DIR
) -> dict | None:
    """Return the validated interview session, or None when absent.

    Raises ValueError with a clear message when the sidecar is present but
    malformed, so the bridge can warn while still opening the plain
    transcript. Never appears as a transcript in history scans.
    """
    safe_stem = _safe_stem(stem)
    path = out_dir / f"{safe_stem}.interview.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Не удалось прочитать сессию интервью.") from exc
    if not isinstance(value, dict):
        raise ValueError("Файл интервью имеет неверный формат.")
    if value.get("version") != INTERVIEW_SIDECAR_VERSION:
        raise ValueError("Неподдерживаемая версия сессии интервью.")
    profile = value.get("profile")
    history = value.get("history")
    if not isinstance(profile, dict):
        raise ValueError("Файл интервью содержит повреждённый профиль.")
    if not isinstance(history, list):
        raise ValueError("Файл интервью содержит повреждённую историю.")
    normalized_history = _interview_history_entries(history)
    segments = _coerce_interview_segments(value.get("segments"), stem=safe_stem)
    loaded = {
        "version": INTERVIEW_SIDECAR_VERSION,
        "profile": profile,
        "segments": segments,
        "history": normalized_history,
    }
    ref = value.get("preparation_profile")
    if isinstance(ref, dict) and isinstance(ref.get("id"), str) and isinstance(ref.get("name"), str):
        loaded["preparation_profile"] = {"id": ref["id"], "name": ref["name"]}
    return loaded


def _export_clock(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        clock = str(value).strip().strip("[]")
        return f"[{clock}]" if clock else ""
    return _hhmmss(seconds) if math.isfinite(seconds) and seconds >= 0 else ""


def export_markdown(
    stem: str,
    out_dir: Path = OUTPUT_DIR,
    *,
    analysis_override: dict | None = None,
    meeting_override: dict | None = None,
) -> Path:
    """Export a saved meeting as one readable Markdown document.

    ``meeting_override`` is a complete workspace snapshot, including explicit
    empty analysis/Q&A. It never requires a saved transcript or falls back to
    stale disk content. Direct/history exports read saved files as before.
    ``analysis_override`` remains available for existing direct callers.
    """
    safe_stem = _safe_stem(stem)
    loaded = (
        meeting_override if meeting_override is not None
        else load_saved_meeting(safe_stem, out_dir=out_dir)
    )
    segments = loaded["segments"]
    analysis = analysis_override if analysis_override is not None else loaded["analysis"]
    title = (
        loaded.get("title") if meeting_override is not None
        else load_meeting_title(safe_stem, out_dir=out_dir)
    ) or safe_stem

    lines: list[str] = [f"# {title}", ""]

    saved_at = str(loaded.get("saved_at", "") or "")
    if not saved_at and meeting_override is not None:
        saved_at = str(
            _load_meeting_metadata_payload(safe_stem, out_dir).get("saved_at") or ""
        )
    duration = max((segment.end for segment in segments), default=0.0)
    speakers: list[str] = []
    seen_speakers: set[str] = set()
    for segment in segments:
        speaker = segment_speaker_label(segment)
        if speaker not in seen_speakers:
            seen_speakers.add(speaker)
            speakers.append(speaker)
    metadata: list[str] = []
    if saved_at:
        metadata.append(f"**Date:** {saved_at}")
    if duration:
        metadata.append(f"**Duration:** {_hhmmss(duration)}")
    if speakers:
        metadata.append(f"**Speakers:** {', '.join(speakers)}")
    if metadata:
        lines.extend([" · ".join(metadata), ""])
    lines.extend(["---", "", "## Transcript", ""])
    for segment in segments:
        label = segment_speaker_label(segment)
        lines.append(f"{_hhmmss(segment.start)} **{label}:** {segment.text}")
    lines.append("")

    if isinstance(analysis, dict):
        summary = str(analysis.get("summary") or "").strip()
        if summary:
            lines.extend(["---", "", "## Summary", "", summary, ""])

        decisions = analysis.get("decisions") or []
        if decisions:
            lines.extend(["---", "", "## Decisions", ""])
            for item in decisions:
                lines.append(f"- {_analysis_item(item)}")
            lines.append("")

        tasks = analysis.get("tasks") or []
        if tasks:
            lines.extend(["---", "", "## Tasks", ""])
            for item in tasks:
                text = _analysis_item(item)
                details = []
                if item.get("assignee"):
                    details.append(f"assignee: {item['assignee']}")
                if item.get("deadline"):
                    details.append(f"due: {item['deadline']}")
                if details:
                    text += f" ({'; '.join(details)})"
                lines.append(f"- [ ] {text}")
            lines.append("")

        questions = analysis.get("questions") or []
        if questions:
            lines.extend(["---", "", "## Key Questions", ""])
            for item in questions:
                lines.append(f"- {_analysis_item(item)}")
            lines.append("")

        chapters = analysis.get("chapters") or []
        if chapters:
            lines.extend(["---", "", "## Chapters", ""])
            for item in chapters:
                title_text = str(item.get("title") or "").strip()
                chapter_ts = item.get("timestamp")
                if chapter_ts is None:
                    chapter_ts = item.get("start")
                clock = _export_clock(chapter_ts)
                ts_prefix = f"{clock} " if clock else ""
                chapter_summary = str(item.get("summary") or "").strip()
                lines.append(
                    f"- {ts_prefix}**{title_text}**"
                    + (f" — {chapter_summary}" if chapter_summary else "")
                )
            lines.append("")

    qa_history = loaded.get("qa_history") or []
    if qa_history:
        lines.extend(["---", "", "## Q&A", ""])
        for entry in qa_history:
            question = str(entry.get("question") or "").strip()
            answer = entry.get("answer") or {}
            answer_text = (
                str(answer.get("answer") or "").strip()
                if isinstance(answer, dict) else str(answer).strip()
            )
            lines.extend([f"### {question}", "", answer_text, ""])
            if isinstance(answer, dict):
                sources = answer.get("evidence")
                for source in sources if isinstance(sources, list) else []:
                    if not isinstance(source, dict):
                        continue
                    timestamp = source.get("timestamp")
                    if timestamp is None:
                        timestamp = source.get("start")
                    clock = _export_clock(timestamp)
                    citation = f"{clock} {str(source.get('excerpt') or '').strip()}".strip()
                    speaker = str(source.get("speaker") or "").strip()
                    lines.append(f"- {speaker + ': ' if speaker else ''}{citation}")
                lines.append("")

    if meeting_override is not None and "interview" in loaded:
        interview = loaded["interview"]
    else:
        try:
            interview = load_interview_session(safe_stem, out_dir=out_dir)
        except ValueError as exc:
            log.warning("interview export skipped for %s: %s", safe_stem, exc)
            interview = None
    if isinstance(interview, dict):
        entries = interview.get("history") or []
        entries = [entry for entry in entries if isinstance(entry, dict)]
        if entries:
            lines.extend(["---", "", "## Interview questions and suggestions", ""])
            tier_labels = {"quick": "Quick answer", "full": "Full answer"}
            for entry in entries:
                # The model's restatement beats the captured gray fragment.
                entry_question = str(
                    entry.get("resolved_question") or entry.get("question") or ""
                ).strip()
                answer = entry.get("answer")
                answer_text = (
                    str(answer.get("answer") or "").strip()
                    if isinstance(answer, dict)
                    else str(answer or "").strip()
                )
                details_text = str(entry.get("details") or "").strip()
                if entry_question:
                    lines.append(f"- Q: {entry_question}")
                # Ghost tiers are labeled by time order; pre-Ghost entries
                # (no tier) export exactly as before.
                tier_label = tier_labels.get(entry.get("tier"))
                if answer_text:
                    if tier_label:
                        lines.append(f"  - {tier_label}: {answer_text}")
                    else:
                        lines.append(f"  - Suggestion: {answer_text}")
                if details_text:
                    lines.append(f"  - Details: {details_text}")
            lines.append("")
            # Note: CV/profile preparation is intentionally never repeated
            # in the exported document.

    export_path = out_dir / f"{safe_stem}.export.md"
    _atomic_write_text(export_path, "\n".join(lines))
    log.info("output: exported meeting %s to %s", safe_stem, export_path)
    return export_path
