"""Sharing domain of the WebApi bridge (OUT-008, OUT-009, MEET-006).

``share_meeting`` builds the files the user picked in the meeting's folder and
then copies them to the Windows clipboard, as Ctrl+C in Explorer does, or
shows them in Explorer. One such job runs at a time; a newer one replaces it.

A quiet worker keeps a folder for every new meeting (``meetings_folder_auto``).
It works only while the app is idle: never next to a recording, a pass or a
batch, and it gives way to an explicit job at once and continues later. What
is up to date is decided from the files on disk, so a restart loses nothing.

The rules about the user's own changes in those folders live in
``meeting_folder``. The clipboard, Explorer and the dialog are module-level
seams: tests replace them, and no test touches the developer's own.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import logging
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

import meeting_folder
from audio.mixdown import MIX_FORMATS, MixCancelled, estimate_size, mix_tracks, tracks_duration
from config import DATA_DIR
from gui.webapi._common import msg, set_clipboard_files
from gui.webapi.admission import Action
from meeting_folder import (
    RECORDING_PREFIX, Item, Labels, MeetingContent, audio_source, clean_name, locate, meet_link,
    meeting_start, names_for, normalize_link, remove_folder, text_items, update_folder,
)

log = logging.getLogger(__name__)

# What the Share window offers, in its order; the first is one audio file.
SHARE_KINDS = ("recording", "summary", "transcript", "questions")
_AUTO_FORMAT = "mp3"
# After a meeting changed, wait for the next step (its summary, its title).
SETTLE_S = 3.0
BUSY_POLL_S = 5.0

_ids = itertools.count(1)


def _root():
    import gui.web_api as root

    return root


def reveal_in_explorer(path: Path) -> None:
    """Open the folder with ``path`` selected."""
    subprocess.Popen(f'explorer /select,"{path}"')  # noqa: S603 - our own path


def open_in_explorer(path: Path) -> None:
    subprocess.Popen(["explorer", str(path)])  # noqa: S603, S607


def ask_for_folder(start: Path) -> Optional[str]:
    """The system folder dialog; ``None`` when the user closed it."""
    import webview

    selected = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG, str(start), False)
    if isinstance(selected, (list, tuple)):
        selected = selected[0] if selected else None
    return str(selected) if selected else None


class ShareMixin:
    """The Share window, meeting folders and the call link."""

    # ------------------------------------------------------------ state
    def _share_ensure(self) -> None:
        if "_share_lock" in self.__dict__:
            return
        self._share_labels = Labels()
        self._share_job: Optional[dict] = None
        self._share_wake = threading.Event()
        self._share_stop = threading.Event()
        self._share_thread: Optional[threading.Thread] = None
        # Meetings whose folder could not be written, by what they looked like
        # then: the same failure is not repeated until something changes.
        self._share_failed: dict[str, str] = {}
        self._share_error: Optional[dict] = None
        self._share_published: Optional[dict] = None
        # One writer of meeting folders at a time, and whose folder it is.
        self._share_files_lock = threading.Lock()
        self._share_building = ""
        self._share_lock = threading.RLock()

    def configure_share_labels(self, labels: object) -> dict:
        """Words for file names and headings in the interface language.

        The page sends them once it is ready and after a language change; the
        folder worker starts with the first call, so no file ever gets a name
        in the wrong language.
        """
        self._share_ensure()
        self._share_labels = Labels.from_payload(labels)
        self._share_start()
        return {"ok": True}

    def _share_library(self) -> Path:
        value = str(getattr(self.settings, "meetings_folder", "") or "").strip()
        path = Path(value or clean_name(self._share_labels.folder, 40) or "Meetings")
        return path if path.is_absolute() else DATA_DIR / path

    def _share_prepare_library(self) -> Path:
        library = self._share_library()
        library.mkdir(parents=True, exist_ok=True)
        if not str(getattr(self.settings, "meetings_folder", "") or "").strip():
            # From now on the place is fixed: another interface language must
            # not start a second library.
            self.settings.meetings_folder = library.name
            self._persist_settings()
            self._put("settings", {"meetings_folder": library.name})
        return library

    # ---------------------------------------------------------- content
    def _share_content(self, stem: str) -> MeetingContent:
        """The meeting as the page shows it; ``ValueError`` when not saved."""
        from output import load_meeting_title, load_saved_meeting

        with self._output_guard():
            # Windows refuses to replace a file somebody reads: saves wait.
            loaded = load_saved_meeting(stem, out_dir=_root().OUTPUT_DIR)
            title = load_meeting_title(stem, out_dir=_root().OUTPUT_DIR)
        content = MeetingContent(
            stem=stem,
            title=title,
            started=meeting_start(stem, loaded["saved_at"]),
            segments=loaded["segments"],
            analysis=loaded["analysis"],
            questions=loaded["qa_history"],
            link=loaded["link"],
            mode=loaded["mode"],
            draft=bool(loaded["draft"]),
        )
        with self._transcribe_state_lock:
            if stem != getattr(self, "_last_stem", "") or not getattr(self, "_last_segments", None):
                return content
            # The open meeting may hold a summary or an answer that is not on
            # disk yet; the page shows it, so the files carry it too.
            content.segments = copy.deepcopy(self._last_segments)
            content.analysis = copy.deepcopy(getattr(self, "_last_analysis", None))
            content.questions = copy.deepcopy(getattr(self, "_question_history", []))
            content.draft = bool(getattr(self, "_last_transcript_is_draft", False))
            if self._loaded_meeting_active():
                content.title = self._loaded_meeting_context_payload()["meeting_title"]
            mode = str(getattr(self, "_last_mode", "") or "")
            content.mode = content.mode or (mode if mode in {"call", "online", "room"} else "")
        return content

    def _share_tracks(self, stem: str) -> list[Path]:
        """The meeting's source audio, the user's own voice first."""
        from audio.io import find_recording_audio

        if stem == getattr(self, "_last_stem", ""):
            wavs = dict(getattr(self, "_last_wavs", {}) or {})
            own = [Path(wavs[label]) for label in ("me", "them") if wavs.get(label)]
            if own and all(path.is_file() for path in own):
                return own
        directory = _root().RECORDINGS_DIR
        found = (find_recording_audio(directory, stem, label) for label in ("me", "them"))
        return [path for path in found if path is not None]

    # ------------------------------------------------------------ build
    def _share_signature(self, stem: str, meta: dict) -> str:
        """Changes whenever the meeting's files, title, link or audio do."""
        parts = [
            meeting_folder.TEXT_VERSION, str(meta.get("title") or ""), str(meta.get("link") or ""),
            audio_source(self._share_tracks(stem)),
        ]
        for suffix in (".json", ".analysis.json", ".qa.json"):
            try:
                stat = (_root().OUTPUT_DIR / f"{stem}{suffix}").stat()
                parts.append(f"{stat.st_size}:{stat.st_mtime_ns}")
            except OSError:
                parts.append("-")
        return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()

    def _share_meta(self, stem: str) -> dict:
        from output import _load_meeting_metadata_payload

        return _load_meeting_metadata_payload(stem, _root().OUTPUT_DIR)

    def _share_build(
        self,
        stem: str,
        formats: Iterable[str],
        *,
        asked: Iterable[str] = (),
        progress: Callable[[float], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[dict, dict[str, Path]]:
        """Bring the meeting's folder up to date. Holds ``_share_files_lock``.

        A file the user asked for that cannot be written raises; so does any
        failure when nobody asked. Otherwise the picked files are shared and
        the rest is tried again later.
        """
        record = None
        self._share_building = stem
        try:
            meta = self._share_meta(stem)
            record = meta.get("folder") if isinstance(meta.get("folder"), dict) else None
            record, done, failed = self._share_update(stem, meta, record, formats, asked, progress, cancelled)
        except Exception as exc:
            record = getattr(exc, "record", None) or record
            raise
        finally:
            self._share_remember(stem, record)
        asked = set(asked)
        for kind, error in failed.items():
            if not asked or kind in asked:
                raise error
        return record, done

    def _share_update(self, stem, meta, record, formats, asked, progress, cancelled) -> tuple[dict, dict, dict]:
        """The files themselves: what the meeting has, written into its folder."""
        # Taken before reading: a change during the build is caught next time.
        signature = self._share_signature(stem, meta)
        content = self._share_content(stem)
        library = self._share_prepare_library()
        names = names_for(content, self._share_labels, library)
        items = text_items(content, self._share_labels, names)
        tracks = self._share_tracks(stem)
        source = audio_source(tracks)
        for audio_format in formats if source else ():
            items[f"{RECORDING_PREFIX}{audio_format}"] = Item(
                f"{names.recording}{MIX_FORMATS[audio_format].suffix}", source,
                lambda path, audio_format=audio_format: mix_tracks(
                    tracks, path, audio_format, progress=progress, cancelled=cancelled,
                ),
            )
        words = hashlib.sha1("\n".join(
            f"{segment.start:.2f} {segment.speaker} {segment.text}" for segment in content.segments
        ).encode("utf-8")).hexdigest()
        gone = set()
        if record is not None:
            if not content.link:
                gone.add("link")
            if record.get("text") not in (None, words):
                # The text was replaced and its summary or answers with it.
                gone |= {"summary", "questions"} - set(items)
        record, done, failed = update_folder(record, library, names, items, gone=gone, asked=asked)
        record.update(text=words, synced="" if failed else signature)
        return record, done, failed

    def _share_remember(self, stem: str, record: dict | None) -> None:
        """End a build: store its record, or clean up after a deleted meeting.

        One step with the deletion, under ``_output_guard``: either
        ``_share_release`` finds this record, or this finds the transcript gone.
        """
        from output import save_folder_record

        out_dir = _root().OUTPUT_DIR
        built = bool(record and record.get("path"))
        with self._output_guard():
            self._share_building = ""
            saved = (out_dir / f"{stem}.json").is_file()
            if built and saved:
                save_folder_record(stem, record, out_dir=out_dir)
        if built and not saved:
            self._share_remove(record)

    def _share_release(self, stem: str) -> dict | None:
        """The folder a deletion has to take along; call under ``_output_guard``.

        None while this very meeting is being built: a deletion never waits for
        a mix, the build cleans up after itself (``_share_remember``).
        """
        from output import load_folder_record

        self._share_ensure()
        return None if self._share_building == stem else load_folder_record(stem, _root().OUTPUT_DIR)

    def _share_forget(self, stem: str, record: dict | None) -> None:
        """The meeting was deleted: its readable copy goes too."""
        self._share_ensure()
        self._share_failed.pop(stem, None)
        if record:
            self._share_remove(record)

    def _share_remove(self, record: dict) -> None:
        left = remove_folder(record)
        if left is not None:
            # The user's own files, or one that is open in another program.
            self._put("warn", msg("warn.meetingFolderKept", path=str(left)))

    # ------------------------------------------------------- share window
    def _share_ready(self, record: dict | None, kind: str) -> Path | None:
        """A file already in the folder, e.g. when the source audio is gone."""
        folder = locate(record)
        entry = (record or {}).get("files", {}).get(kind) if folder is not None else None
        path = folder / str(entry.get("name") or "") if isinstance(entry, dict) else None
        return path if path is not None and path.is_file() else None

    def get_share_info(self, stem: str) -> dict:
        """What the Share window can offer for one saved meeting."""
        self._share_ensure()
        refusal = self._admission_refusal(Action.SHARE_MEETING, stem)
        if refusal is not None:
            return refusal
        try:
            content = self._share_content(stem)
        except (OSError, ValueError):
            return {"ok": False, "error": msg("error.shareNotSaved")}
        names = names_for(content, self._share_labels, self._share_library())
        items = text_items(content, self._share_labels, names)
        record = self._share_meta(stem).get("folder")
        record = record if isinstance(record, dict) else None
        tracks = self._share_tracks(stem)
        seconds = tracks_duration(tracks) or max((segment.end for segment in content.segments), default=0.0)
        formats = {}
        for name in MIX_FORMATS:
            ready = self._share_ready(record, f"{RECORDING_PREFIX}{name}")
            if ready is not None or tracks:
                formats[name] = {
                    "size": ready.stat().st_size if ready is not None else estimate_size(seconds, name),
                    "ready": ready is not None,
                }
        folder = locate(record)
        return {
            "ok": True,
            "stem": stem,
            "formats": formats,
            "items": [
                {"kind": kind, "size": items[kind].size} for kind in SHARE_KINDS if kind in items
            ],
            "link": content.link,
            "folder": str(folder) if folder is not None else "",
        }

    def share_meeting(self, stem: str, kinds: object, audio_format: str = "mp3", action: str = "copy") -> dict:
        """Build the picked files, then ``copy`` them or ``show`` them.

        Returns at once; ``share_job`` events carry the progress and result.
        """
        self._share_ensure()
        refusal = self._admission_refusal(Action.SHARE_MEETING, stem)
        if refusal is not None:
            return refusal
        picked = set(kinds) if isinstance(kinds, (list, tuple, set)) else set()
        wanted = [kind for kind in SHARE_KINDS if kind in picked]
        if action not in ("copy", "show") or audio_format not in MIX_FORMATS or (action == "copy" and not wanted):
            return {"ok": False, "error": msg("error.shareNothing")}
        job = {
            "id": next(_ids), "stem": str(stem), "action": action, "state": "running",
            "percent": 0, "_cancel": threading.Event(),
        }
        with self._share_lock:
            previous, self._share_job = self._share_job, job
            if previous is not None:
                previous["_cancel"].set()
        threading.Thread(
            target=self._share_run, args=(job, wanted, audio_format), name="share", daemon=True,
        ).start()
        return {"ok": True, "job": job["id"]}

    def cancel_share(self) -> dict:
        self._share_ensure()
        with self._share_lock:
            job = self._share_job
            if job is not None:
                job["_cancel"].set()
        return {"ok": True, "cancelled": job is not None}

    def _share_emit(self, job: dict, **changes) -> None:
        job.update(changes)
        self._put("share_job", {key: value for key, value in job.items() if not key.startswith("_")})

    def _share_run(self, job: dict, wanted: list[str], audio_format: str) -> None:
        cancelled = job["_cancel"].is_set
        recording = f"{RECORDING_PREFIX}{audio_format}"
        keys = [recording if kind == "recording" else kind for kind in wanted]

        def progress(done: float) -> None:
            percent = min(99, int(done * 100))
            if percent != job["percent"]:
                self._share_emit(job, percent=percent)

        try:
            self._share_emit(job)
            with self._share_files_lock:
                if cancelled():
                    raise MixCancelled()
                record, done = self._share_build(
                    job["stem"], [audio_format] if recording in keys else [],
                    asked=keys, progress=progress, cancelled=cancelled,
                )
            files = []
            for kind, key in zip(wanted, keys):
                path = done.get(key) or self._share_ready(record, key)
                if path is not None:
                    files.append((kind, path))
            if cancelled():
                raise MixCancelled()
            if job["action"] == "show":
                folder = locate(record)
                if files:
                    reveal_in_explorer(files[0][1])
                elif folder is not None:
                    open_in_explorer(folder)
            elif files:
                set_clipboard_files([path for _, path in files])
            else:
                self._share_emit(job, state="error", error=msg("error.shareNothing"))
                return
            self._share_emit(
                job, state="done", percent=100, folder=str(locate(record) or ""),
                files=[{"kind": kind, "name": path.name, "size": path.stat().st_size} for kind, path in files],
            )
            log.info("share: %s %d file(s) of %s", job["action"], len(files), job["stem"])
        except MixCancelled:
            self._share_emit(job, state="cancelled")
        except Exception as exc:  # noqa: BLE001
            log.warning("share failed for %s: %s", job["stem"], exc)
            self._share_emit(job, state="error", error=msg("error.shareFailed", message=str(exc)))
        finally:
            with self._share_lock:
                if self._share_job is job:
                    self._share_job = None
            self._share_kick()

    # --------------------------------------------------------- call link
    def set_meeting_link(self, stem: str, link: object) -> dict:
        """Add, change or (with ``""``) forget the call's web address."""
        refusal = self._admission_refusal(Action.RENAME_MEETING, stem)
        if refusal is not None:
            return refusal
        value = normalize_link(link)
        if value is None:
            return {"ok": False, "error": msg("error.linkInvalid")}
        try:
            from output import _safe_stem, save_meeting_link

            out_dir = _root().OUTPUT_DIR
            if not (out_dir / f"{_safe_stem(stem)}.json").is_file():
                return {"ok": False, "error": msg("error.shareNotSaved")}
            with self._transcribe_state_lock:
                with self._output_guard():
                    save_meeting_link(stem, value, out_dir=out_dir)
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        self._emit_meeting_history()
        return {"ok": True, "link": value}

    def _share_note_call(self, stem: str, code: object) -> None:
        """Remember the Meet link of a recording that has just started.

        It goes into the sidecar at once, so it survives a crash; every later
        writer keeps fields it does not know.
        """
        if not stem or not code or stem in getattr(self, "_ephemeral_stems", set()):
            return
        try:
            from output import save_meeting_link

            with self._output_guard():
                save_meeting_link(stem, meet_link(code), out_dir=_root().OUTPUT_DIR)
        except (OSError, ValueError):
            log.warning("could not store the call link", exc_info=True)

    # ------------------------------------------------- folders by themselves
    def _share_start(self) -> None:
        """Start the folder worker once the page has sent its labels."""
        self._share_ensure()
        with self._share_lock:
            if float(getattr(self.settings, "meetings_folder_since", -1.0)) < 0:
                # Whole seconds: a meeting saved in this very moment is not an
                # earlier one, although its time stamp is rounded differently.
                self.settings.meetings_folder_since = float(int(time.time()))
                self._persist_settings()
            if self._share_thread is None or not self._share_thread.is_alive():
                self._share_thread = threading.Thread(target=self._share_loop, name="meeting-folders", daemon=True)
                self._share_thread.start()
        self._share_kick()

    def _share_kick(self) -> None:
        """Some meeting may have changed; cheap enough for every save."""
        wake = self.__dict__.get("_share_wake")
        if wake is not None:
            wake.set()

    def _share_loop(self) -> None:
        while not self._share_stop.is_set():
            self._share_wake.wait()
            if self._share_stop.wait(SETTLE_S):
                return
            self._share_wake.clear()
            try:
                self._share_catch_up()
            except Exception:  # noqa: BLE001 - one bad meeting never stops the worker
                log.exception("meeting folders: update failed")

    def _share_busy(self) -> bool:
        """Work that must not share the machine with an unasked mix."""
        if getattr(self, "_closing", False) or self._share_job is not None:
            return True
        state = self._admission_state()
        return bool(
            state.capturing or state.saving or state.transcribing or state.batch
            or state.setup or state.deferring or state.deferred_stems
        )

    def _share_pending(self, stem: str, meta: dict) -> bool:
        """Whether this meeting's folder has to be made or brought up to date."""
        record = meta.get("folder")
        if not isinstance(record, dict):
            since = float(getattr(self.settings, "meetings_folder_since", -1.0))
            return 0 <= since <= self._share_moment(stem, meta)
        if locate(record) is None:
            return False  # the user removed it
        if record.get("synced") != self._share_signature(stem, meta):
            return True
        files = record.get("files", {})
        wanted = [name for name in self._share_auto_formats(record) if f"{RECORDING_PREFIX}{name}" not in files]
        return bool(wanted and self._share_tracks(stem))

    def _share_moment(self, stem: str, meta: dict) -> float:
        value = str(meta.get("saved_at") or "")
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return meeting_start(stem).timestamp() if stem.startswith("meeting_") else 0.0

    def _share_auto_formats(self, record: dict | None) -> list[str]:
        """Audio kept in the folder: MP3, and whatever the user made there.

        With "delete the recording after transcription" on, no copy of the
        voices appears by itself.
        """
        if bool(getattr(self.settings, "delete_wav_after", False)):
            return []
        files = (record or {}).get("files", {})
        made = [name for name in MIX_FORMATS if f"{RECORDING_PREFIX}{name}" in files]
        return list(dict.fromkeys([_AUTO_FORMAT, *made]))

    def _share_scan(self) -> tuple[list[str], int]:
        """Meetings whose folder needs work (newest first), and how many older
        ones have none because the user has not asked for them."""
        from output import TRANSCRIPT_SIDECAR_SUFFIXES

        waiting: list[tuple[float, str]] = []
        older = 0
        try:
            paths = list(_root().OUTPUT_DIR.glob("*.json"))
        except OSError:
            return [], 0
        for path in paths:
            if path.name.endswith(TRANSCRIPT_SIDECAR_SUFFIXES):
                continue
            meta = self._share_meta(path.stem)
            if self._share_pending(path.stem, meta):
                if self._share_failed.get(path.stem) != self._share_signature(path.stem, meta):
                    waiting.append((self._share_moment(path.stem, meta), path.stem))
            elif not isinstance(meta.get("folder"), dict):
                older += 1
        return [stem for _, stem in sorted(waiting, reverse=True)], older

    def _share_catch_up(self) -> None:
        if not self.settings.meetings_folder_auto:
            self._share_publish()
            return
        waiting, older = self._share_scan()
        if waiting:
            self._share_publish(len(waiting), older)
        for index, stem in enumerate(waiting):
            while self._share_busy():
                if self._share_stop.wait(BUSY_POLL_S):
                    return
            if not self.settings.meetings_folder_auto:
                break
            if not self._share_sync(stem):
                self._share_kick()  # interrupted: come back to the rest
                return
            self._share_publish(len(waiting) - index - 1, older)
        self._share_publish(0, older)

    def _share_sync(self, stem: str) -> bool:
        """Update one folder without being asked; ``False`` when interrupted."""
        with self._share_files_lock:
            meta = self._share_meta(stem)
            if not (_root().OUTPUT_DIR / f"{stem}.json").is_file() or not self._share_pending(stem, meta):
                return True
            record = meta.get("folder") if isinstance(meta.get("folder"), dict) else None
            try:
                self._share_build(
                    stem, self._share_auto_formats(record),
                    cancelled=lambda: self._share_stop.is_set() or self._share_busy(),
                )
                self._share_failed.pop(stem, None)
                self._share_error = None
            except MixCancelled:
                return False
            except (OSError, ValueError) as exc:
                log.warning("meeting folders: %s not written: %s", stem, exc)
                self._share_failed[stem] = self._share_signature(stem, meta)
                self._share_error = msg("error.meetingsFolder", message=str(exc))
        return True

    # ----------------------------------------------------------- settings
    def _share_folder_payload(self, waiting: int, older: int) -> dict:
        library = self._share_library()
        return {
            "path": str(library),
            "auto": bool(self.settings.meetings_folder_auto),
            "waiting": waiting,
            "older": older,
            "error": self._share_error,
        }

    def _share_publish(self, waiting: int = 0, older: int = 0) -> None:
        payload = self._share_folder_payload(waiting, older)
        if payload != self._share_published:
            self._share_published = payload
            self._put("meetings_folder", payload)

    def get_meetings_folder_state(self) -> dict:
        """Where the folders live, how many are due and how many are missing."""
        self._share_ensure()
        waiting, older = self._share_scan()
        if not self.settings.meetings_folder_auto:
            waiting = []
        return {"ok": True, **self._share_folder_payload(len(waiting), older)}

    def set_meetings_folder_auto(self, enabled: object) -> dict:
        self._share_ensure()
        value = bool(enabled)
        if value and not self.settings.meetings_folder_auto:
            # Meetings saved while it was off count as older ones.
            self.settings.meetings_folder_since = time.time()
        self.settings.meetings_folder_auto = value
        self._persist_settings()
        self._put("settings", {"meetings_folder_auto": value})
        self._share_kick()
        return self.get_meetings_folder_state()

    def add_older_meetings_to_folder(self) -> dict:
        """The user wants folders for the meetings saved before, too."""
        self._share_ensure()
        self.settings.meetings_folder_since = 0.0
        self._share_failed.clear()
        self._persist_settings()
        self._share_kick()
        return self.get_meetings_folder_state()

    def choose_meetings_folder(self) -> dict:
        """Pick where new folders go; the ones already made stay in place."""
        self._share_ensure()
        library = self._share_library()
        try:
            selected = ask_for_folder(library if library.is_dir() else DATA_DIR)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        if selected is None:
            return {**self.get_meetings_folder_state(), "cancelled": True}
        folder = Path(selected)
        try:
            probe = folder / f"me-them-check-{time.time_ns()}.tmp"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            return {"ok": False, "error": msg("error.meetingsFolder", message=str(exc))}
        self.settings.meetings_folder = str(folder)
        self._share_failed.clear()
        self._share_error = None
        self._persist_settings()
        self._put("settings", {"meetings_folder": str(folder)})
        self._share_kick()
        return self.get_meetings_folder_state()

    def open_meetings_folder(self) -> dict:
        self._share_ensure()
        try:
            open_in_explorer(self._share_prepare_library())
        except OSError as exc:
            return {"ok": False, "error": msg("error.meetingsFolder", message=str(exc))}
        return {"ok": True}
