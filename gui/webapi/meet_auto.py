"""Meet auto-record domain of the WebApi bridge (MEET-001…006).

A daemon thread ticks every ``TICK_S`` while ``meet_auto_record`` is on: it
reads which browsers hold the microphone, lets the pure ``MeetController``
decide, and turns its actions into side effects — switching the meeting's
engine/mode/profile through the ordinary setters, dispatching ``meet-start`` /
``meet-stop`` to the frontend (the global-hotkey channel), remembering rules.

The frontend starts the recording through its usual ``start()`` and then
claims the session with the one-time token. Only a claimed session can be
discarded (first ``DISCARD_LIMIT_S``) or stopped on leave. Nothing here sends
anything over the network, and titles, tab names and addresses never reach
the log.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Callable, Optional

from gui.webapi.admission import Action
from gui.webapi._common import msg
from meet_auto import identify as _identify
from meet_auto import presence as _presence
from meet_auto import rules as _rules
from meet_auto.controller import CLAIM_TIMEOUT_S, MeetController, StartCall, Tick

log = logging.getLogger(__name__)

TICK_S = 2.0
DISCARD_S = 30.0
# The card offers "Don't record" for 30 s; the click may arrive a moment later.
DISCARD_LIMIT_S = 35.0
SUMMARY_WAIT_S = 30 * 60.0
_SESSION_FILE_SUFFIXES = (
    ".json", ".txt", ".analysis.json", ".summary.md", ".meta.json", ".export.md",
    ".qa.json", ".interview.json", ".interview.trace.jsonl",
)


class MeetAutoMixin:
    """Watch thread, rules and the claimed-session lifecycle."""

    # ------------------------------------------------------------ state
    def _meet_ensure(self) -> None:
        if "_meet_lock" in self.__dict__:
            return
        self._meet_lock = threading.RLock()
        self._meet_controller = MeetController()
        self._meet_thread: Optional[threading.Thread] = None
        self._meet_stop_event = threading.Event()
        self._meet_paused = False
        self._meet_pending: Optional[dict] = None
        self._meet_session = None
        self._meet_session_meta: Optional[dict] = None
        self._meet_restore: Optional[dict] = None
        self._meet_summary: Optional[dict] = None
        self._meet_last_payload: Optional[dict] = None
        self._meet_dispatch: Optional[Callable[[str, dict], None]] = None
        # Seams (tests replace them).
        self._meet_presence: Callable[[], Optional[frozenset[str]]] = _presence.browsers_holding_mic
        self._meet_identify = _identify.identify_meet
        self._meet_clock: Callable[[], float] = time.monotonic

    def set_window_event_dispatcher(self, dispatch: Callable[[str, dict], None]) -> None:
        """Host hook: deliver a CustomEvent to the frontend window."""
        self._meet_ensure()
        self._meet_dispatch = dispatch

    def _meet_startup(self) -> None:
        self._meet_ensure()
        if bool(getattr(self.settings, "meet_auto_record", False)):
            self._meet_start_thread()

    def _meet_start_thread(self) -> None:
        self._meet_ensure()
        with self._meet_lock:
            if self._meet_thread is not None and self._meet_thread.is_alive():
                return
            self._meet_controller = MeetController()
            self._meet_stop_event = threading.Event()
            stop_event = self._meet_stop_event
            self._meet_thread = threading.Thread(
                target=self._meet_loop, args=(stop_event,), name="meet-auto", daemon=True
            )
            self._meet_thread.start()
        log.info("meet auto-record: watching")

    def _meet_stop_thread(self) -> None:
        self._meet_ensure()
        with self._meet_lock:
            self._meet_stop_event.set()
            self._meet_thread = None
            self._meet_controller = MeetController()
            self._meet_pending = None
        self._meet_publish(force=True)

    def _meet_loop(self, stop_event: threading.Event) -> None:
        last_error = 0.0
        while not stop_event.wait(TICK_S):
            if getattr(self, "_closing", False):
                # Shutdown in progress: no auto start may race it. A refused
                # close resets ``_closing`` and watching simply resumes.
                continue
            try:
                self._meet_tick()
            except Exception:  # noqa: BLE001 - one bad tick never stops watching
                now = time.monotonic()
                if now - last_error > 60.0:
                    log.exception("meet auto-record tick failed")
                    last_error = now

    # ------------------------------------------------------------ tick
    def _meet_busy(self) -> bool:
        return bool(
            getattr(self, "session", None) is not None
            or getattr(self, "_saving_recording", False)
            or getattr(self, "_transcribing", False)
            or getattr(self, "_batch_running", False)
        )

    def _meet_tick(self) -> None:
        self._meet_ensure()
        now = self._meet_clock()
        browsers = self._meet_presence()
        with self._meet_lock:
            current = getattr(self, "session", None)
            mine = self._meet_session
            claimed = mine is not None and current is mine
            if claimed and self._meet_session_meta is not None:
                # Remember the latest form values: the context resets at Stop.
                self._meet_session_meta["title_seen"] = str(getattr(self, "_meeting_title", "") or "")
                self._meet_session_meta["them_seen"] = str(getattr(self, "_them_name", "") or "")
            if mine is not None and current is not mine:
                self._meet_on_session_end_locked(now)
            tick = Tick(
                now=now,
                browsers=browsers,
                busy=self._meet_busy(),
                claimed=claimed,
                paused=self._meet_paused,
                new_meeting=self.settings.meet_new_meeting,
                stop_mode=self.settings.meet_stop,
            )
            actions = self._meet_controller.tick(tick, self._meet_identify, self.settings.meet_rules)
        for action in actions:
            kind = action[0]
            if kind == "start":
                self._meet_begin_start(action[1])
            elif kind == "stop":
                log.info("meet auto-record: left the call, stopping")
                self._meet_send("meet-stop", {})
            elif kind == "log":
                self._meet_note_skip(action[1])
        self._meet_try_restore()
        self._meet_try_summary(now)
        self._meet_publish()

    def _meet_note_skip(self, reason: str) -> None:
        log.info("meet auto-record: skipped (%s)", reason)
        if reason == "busy":
            self._put("warn", msg("warn.meetSkippedBusy"))
        elif reason == "startFailed":
            self._put("warn", msg("warn.meetStartFailed"))

    def _meet_send(self, name: str, detail: dict) -> bool:
        dispatch = self._meet_dispatch
        if dispatch is None:
            return False
        try:
            dispatch(name, detail)
            return True
        except Exception:  # noqa: BLE001
            log.debug("meet auto-record: could not dispatch %s", name, exc_info=True)
            return False

    # ------------------------------------------------------------ start
    def _meet_target_mode(self, rule: Optional[dict]) -> str:
        if rule is not None and rule.get("mode") == "interview":
            return "interview"
        return "online" if self.settings.mode == "online" else "call"

    def _meet_apply_config(self, rule: Optional[dict]) -> Optional[dict]:
        """Switch engine/mode/profile for this meeting; None when not ready."""
        changed: dict = {}
        target_mode = self._meet_target_mode(rule)
        if self.settings.meet_engine == "nemotron" and self.settings.engine != "nemotron":
            plan = self.get_local_setup_plan("nemotron", target_mode)
            if not (plan.get("supported") and not plan.get("ready")):
                previous = self.settings.engine
                if self.set_engine("nemotron").get("ok"):
                    changed["engine"] = (previous, "nemotron")
        if self.settings.mode != target_mode:
            previous_mode = self.settings.mode
            engine_before = self.settings.engine
            reply = self.set_mode(target_mode)
            if not reply.get("ok"):
                self._meet_restore = changed or None
                return None
            changed["mode"] = (previous_mode, target_mode)
            # Interview switches a non-streaming engine to Nemotron itself.
            if "engine" not in changed and self.settings.engine != engine_before:
                changed["engine"] = (engine_before, self.settings.engine)
        if target_mode == "interview" and rule and rule.get("interview_profile"):
            previous = str(getattr(self.settings, "interview_active_profile", "") or "")
            wanted = rule["interview_profile"]
            if wanted != previous and self.select_interview_profile(wanted).get("ok"):
                changed["profile"] = (previous, wanted)
        return changed

    def _meet_begin_start(self, start: StartCall) -> None:
        changed = self._meet_apply_config(start.rule)
        if changed is None:
            with self._meet_lock:
                self._meet_controller.on_start_failed("setupNeeded")
            self._put("warn", msg("warn.meetSetupNeeded"))
            self._meet_try_restore()
            return
        rule = start.rule or {}
        token = uuid.uuid4().hex
        title = rule.get("title") or start.call.title
        with self._meet_lock:
            self._meet_restore = changed or None
            self._meet_pending = {
                "token": token,
                "issued": self._meet_clock(),
                # Files older than this moment were never this session's.
                "issued_wall": time.time(),
                "gen": int(getattr(self, "_content_gen", 0) or 0),
                "code": start.call.code,
                "title": title,
                "summary": bool(rule.get("summary", False)),
            }
            if start.remember and start.call.code:
                self._meet_save_rule_locked(start.call.code, {
                    "record": "always", "title": start.call.title, "them_name": "",
                    "mode": self._meet_target_mode(None), "interview_profile": "",
                    "summary": False, "last_seen": time.time(),
                })
        log.info("meet auto-record: starting (code known: %s)", bool(start.call.code))
        sent = self._meet_send("meet-start", {
            "token": token,
            "title": title,
            "them_name": rule.get("them_name", ""),
            "ask": start.ask,
            "can_remember": bool(start.call.code),
            "notify": bool(self.settings.meet_notify),
        })
        if not sent:
            with self._meet_lock:
                self._meet_pending = None
                self._meet_controller.on_start_failed()

    def claim_meet_session(self, token: object) -> dict:
        """Bind the just-started recording to the auto-record start token."""
        self._meet_ensure()
        with self._meet_lock:
            pending = self._meet_pending
            session = getattr(self, "session", None)
            now = self._meet_clock()
            if (
                not pending
                or not isinstance(token, str)
                or token != pending["token"]
                or now - pending["issued"] > CLAIM_TIMEOUT_S
                or session is None
                or int(getattr(self, "_content_gen", 0) or 0) <= pending["gen"]
            ):
                return {"ok": False}
            stem = str(getattr(self, "_recording_stem", "") or "")
            self._meet_session = session
            self._meet_session_meta = {
                "code": pending["code"],
                "stem": stem,
                "issued_wall": pending["issued_wall"],
                "summary": pending["summary"],
                "title_seen": "",
                "them_seen": "",
            }
            self._meet_pending = None
            self._meet_controller.on_claimed(now)
            code = pending["code"]
            rule = self.settings.meet_rules.get(code) if code else None
            if rule is not None:
                updated = dict(rule)
                updated["last_seen"] = time.time()
                self._meet_save_rule_locked(code, updated)
            title = pending["title"]
        self._share_note_call(stem, code)
        log.info("meet auto-record: recording claimed")
        self._update_tray_tooltip(f"Me/Them Recorder — Meet: {title}" if title else "Me/Them Recorder — Meet")
        self._put("status", msg("status.meetRecording"))
        self._meet_publish(force=True)
        return {"ok": True}

    # ------------------------------------------------------------ end
    def _meet_on_session_end_locked(self, now: float) -> None:
        meta = self._meet_session_meta or {}
        self._meet_session = None
        self._meet_session_meta = None
        if meta.get("discarded"):
            return
        code = meta.get("code")
        rule = self.settings.meet_rules.get(code) if code else None
        if rule is not None and rule.get("record") == "always":
            updated = dict(rule)
            if meta.get("title_seen"):
                updated["title"] = meta["title_seen"]
            if meta.get("them_seen"):
                updated["them_name"] = meta["them_seen"]
            if updated != rule:
                self._meet_save_rule_locked(code, updated)
        if meta.get("summary") and meta.get("stem"):
            self._meet_summary = {"stem": meta["stem"], "deadline": now + SUMMARY_WAIT_S}

    def _meet_try_restore(self) -> None:
        with self._meet_lock:
            restore = self._meet_restore
            if not restore or self._meet_busy() or self._meet_pending is not None:
                return
            if (not self._admit(Action.CAPTURE_CONFIG).ok):
                return
            self._meet_restore = None
        if "profile" in restore:
            previous, applied = restore["profile"]
            if previous and getattr(self.settings, "interview_active_profile", "") == applied:
                self.select_interview_profile(previous)
        if "mode" in restore:
            previous, applied = restore["mode"]
            if self.settings.mode == applied:
                self.set_mode(previous)
        if "engine" in restore:
            previous, applied = restore["engine"]
            if self.settings.engine == applied:
                self.set_engine(previous)

    def _meet_try_summary(self, now: float) -> None:
        with self._meet_lock:
            pending = self._meet_summary
            if not pending:
                return
            if now > pending["deadline"]:
                self._meet_summary = None
                return
            if (self._meet_busy() or getattr(self, "_analyzing", False)
                    or str(getattr(self, "_last_stem", "") or "") != pending["stem"]
                    or getattr(self, "_last_transcript_is_draft", False)
                    or pending["stem"] in self._deferred_stems()
                    or not getattr(self, "_last_segments", None)):
                return
            self._meet_summary = None
        reply = self.analyze_transcript()
        if not reply.get("ok") and reply.get("error"):
            self._put("warn", reply["error"])

    # ------------------------------------------------------------ discard
    def discard_recording(self) -> dict:
        """Drop the auto-started recording in its first seconds; no files."""
        self._meet_ensure()
        with self._meet_lock:
            session = self._meet_session
            meta = self._meet_session_meta
        if session is None or meta is None or getattr(self, "session", None) is not session:
            return {"ok": False, "error": msg("error.meetDiscardUnavailable")}
        try:
            elapsed = float(session.elapsed())
        except Exception:  # noqa: BLE001
            elapsed = DISCARD_LIMIT_S + 1
        if elapsed > DISCARD_LIMIT_S:
            return {"ok": False, "error": msg("error.meetDiscardExpired")}
        stop_lock = getattr(self, "_recording_stop_lock", None)
        if stop_lock is None:
            stop_lock = self._recording_stop_lock = threading.Lock()
        with stop_lock:
            if getattr(self, "session", None) is not session or getattr(self, "_saving_recording", False):
                return {"ok": False, "error": msg("error.meetDiscardUnavailable")}
            self._saving_recording = True
            stem = meta["stem"]
        try:
            self._interview_handle_stop_begin(stem)
            stop_capture = getattr(session, "stop_for_discard", session.stop)
            stop_capture()
            self._stop_live_worker()
            with stop_lock:
                self._live_gen = getattr(self, "_live_gen", 0) + 1
                self._live_discard_before = self._live_gen
            with self._live_segments_lock:
                self._live_segments = []
            self._interview_trace_forget(stem)
            discard_spool = getattr(session, "discard_spool", None)
            if callable(discard_spool):
                discard_spool()
            self._meet_delete_session_files(stem, meta)
            with stop_lock:
                if self.session is session:
                    self.session = None
            self._live_attempted = False
            self._last_wavs = {}
            self._finish_recording_context(session)
            with self._meet_lock:
                meta["discarded"] = True
                self._meet_controller.answer_prompt()
            from config import APP_VERSION

            self._put("state", "idle")
            self._put("has_wav", False)
            self._put("timer", 0.0)
            self._put("status", msg("status.meetDiscarded"))
            self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
            log.info("meet auto-record: recording discarded after %.1f s", elapsed)
            return {"ok": True, "discarded": True}
        except Exception as exc:  # noqa: BLE001
            log.exception("meet auto-record: discard failed")
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        finally:
            with stop_lock:
                self._saving_recording = False
            self._meet_publish(force=True)

    def _meet_delete_session_files(self, stem: str, meta: dict) -> None:
        """Delete files this session created; never an older meeting's file.

        The Interview trace is written as soon as the session starts (before
        the claim), so ownership is decided by age: only files modified since
        the auto start was issued (2 s slack for coarse file times) go.
        """
        if not stem:
            return
        since = float(meta.get("issued_wall") or 0.0) - 2.0
        out_dir = self._interview_out_dir()
        with self._output_guard():
            for suffix in _SESSION_FILE_SUFFIXES:
                path = out_dir / f"{stem}{suffix}"
                try:
                    if not path.is_file():
                        continue
                    if path.stat().st_mtime < since:
                        log.warning("meet auto-record: kept an older file of the same stem")
                        continue
                    path.unlink()
                except OSError:
                    log.warning("meet auto-record: could not delete a discarded file", exc_info=True)
                    raise

    # ------------------------------------------------------------ rules
    def _meet_save_rule_locked(self, code: str, rule: dict) -> bool:
        clean = _rules.normalize_rule(rule)
        if clean is None:
            return False
        rules = dict(self.settings.meet_rules)
        rules[code] = clean
        previous = self.settings.meet_rules
        self.settings.meet_rules = _rules.cap_rules(rules)
        if not self._persist_settings():
            self.settings.meet_rules = previous
            return False
        return True

    def answer_meet_prompt(self, choice: object) -> dict:
        """New-meeting card: "always" | "now" | "never"."""
        self._meet_ensure()
        if choice not in ("always", "now", "never"):
            return {"ok": False, "error": msg("error.meetRuleInvalid")}
        with self._meet_lock:
            call = self._meet_controller.call
            if not self._meet_controller.answer_prompt():
                return {"ok": False}
            code = call.code if call else None
            if code and choice in ("always", "never"):
                self._meet_save_rule_locked(code, {
                    "record": choice,
                    "title": call.title,
                    "them_name": "",
                    "mode": self._meet_target_mode(None),
                    "interview_profile": "",
                    "summary": False,
                    "last_seen": time.time(),
                })
        log.info("meet auto-record: new meeting answered %s", choice)
        reply: dict = {"ok": True}
        if choice == "never":
            reply["discarded"] = bool(self.discard_recording().get("ok"))
        self._meet_publish(force=True)
        return reply

    def set_meet_rule(self, code: object, patch: object) -> dict:
        self._meet_ensure()
        clean_code = _rules.valid_code(code)
        if clean_code is None or not isinstance(patch, dict):
            return {"ok": False, "error": msg("error.meetRuleInvalid")}
        with self._meet_lock:
            rule = _rules.merge_rule(self.settings.meet_rules.get(clean_code), patch)
            if rule is None or not self._meet_save_rule_locked(clean_code, rule):
                return {"ok": False, "error": msg("error.meetRuleInvalid")}
        return self.get_meet_auto_state()

    def delete_meet_rule(self, code: object) -> dict:
        self._meet_ensure()
        clean_code = _rules.valid_code(code)
        with self._meet_lock:
            if clean_code is None or clean_code not in self.settings.meet_rules:
                return {"ok": False, "error": msg("error.meetRuleInvalid")}
            previous = self.settings.meet_rules
            self.settings.meet_rules = {k: v for k, v in previous.items() if k != clean_code}
            if not self._persist_settings():
                self.settings.meet_rules = previous
                return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        return self.get_meet_auto_state()

    # ------------------------------------------------------------ settings
    def set_meet_auto_settings(self, patch: object) -> dict:
        self._meet_ensure()
        if not isinstance(patch, dict):
            return {"ok": False, "error": msg("error.meetRuleInvalid")}
        allowed = {
            "enabled": ("meet_auto_record", (True, False)),
            "notify": ("meet_notify", (True, False)),
            "new_meeting": ("meet_new_meeting", _rules.NEW_MEETING_CHOICES),
            "stop": ("meet_stop", _rules.STOP_CHOICES),
            "engine": ("meet_engine", _rules.ENGINE_CHOICES),
        }
        updates = {}
        for key, value in patch.items():
            if key not in allowed or value not in allowed[key][1] or (
                key in ("enabled", "notify") and not isinstance(value, bool)
            ):
                return {"ok": False, "error": msg("error.meetRuleInvalid")}
            updates[allowed[key][0]] = value
        previous = {name: getattr(self.settings, name) for name in updates}
        for name, value in updates.items():
            setattr(self.settings, name, value)
        if not self._persist_settings():
            for name, value in previous.items():
                setattr(self.settings, name, value)
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        if "meet_auto_record" in updates:
            if updates["meet_auto_record"]:
                self._meet_start_thread()
            else:
                self._meet_paused = False
                self._meet_stop_thread()
            self._meet_refresh_tray()
        return self.get_meet_auto_state()

    def set_meet_paused(self, paused: object) -> dict:
        self._meet_ensure()
        if not isinstance(paused, bool):
            return {"ok": False, "error": msg("error.meetRuleInvalid")}
        self._meet_paused = paused
        log.info("meet auto-record: %s", "paused" if paused else "resumed")
        self._meet_refresh_tray()
        self._meet_publish(force=True)
        return self.get_meet_auto_state()

    def notify_meet_recording(self, title: object, message: object) -> dict:
        """Windows notification for an auto start (frontend-localized text).

        The frontend calls it only for a claimed auto start while the window
        is hidden or unfocused and ``meet_notify`` is on.
        """
        self._meet_ensure()
        if not bool(self.settings.meet_notify) or self._meet_session is None:
            return {"ok": False}
        if not isinstance(title, str) or not isinstance(message, str):
            return {"ok": False, "error": msg("error.meetRuleInvalid")}
        controller = getattr(self, "_tray_controller", None)
        notify = getattr(controller, "notify", None)
        if not callable(notify):
            return {"ok": False}
        return {"ok": bool(notify(title.strip()[:63], message.strip()[:255]))}

    def configure_tray_meet(self, label: object) -> dict:
        self._meet_ensure()
        controller = getattr(self, "_tray_controller", None)
        if controller is None or not hasattr(controller, "set_meet_item"):
            return {"ok": False}
        controller.set_meet_item(
            str(label or "").strip(),
            visible=lambda: bool(self.settings.meet_auto_record),
            checked=lambda: not self._meet_paused,
            toggle=lambda: self.set_meet_paused(not self._meet_paused),
        )
        return {"ok": True}

    def _meet_refresh_tray(self) -> None:
        controller = getattr(self, "_tray_controller", None)
        refresh = getattr(controller, "refresh_menu", None)
        if callable(refresh):
            refresh()

    # ------------------------------------------------------------ state out
    def _meet_payload(self) -> dict:
        self._meet_ensure()
        now = self._meet_clock()
        with self._meet_lock:
            snapshot = self._meet_controller.snapshot(now)
            discard_seconds = 0
            session = self._meet_session
            if session is not None and getattr(self, "session", None) is session:
                try:
                    discard_seconds = max(0, int(DISCARD_S - float(session.elapsed())))
                except Exception:  # noqa: BLE001
                    discard_seconds = 0
            watching = self._meet_thread is not None and self._meet_thread.is_alive()
        return {
            **snapshot,
            "enabled": bool(self.settings.meet_auto_record),
            "watching": watching,
            "paused": bool(self._meet_paused),
            "claimed": session is not None and getattr(self, "session", None) is session,
            "discard_seconds": discard_seconds,
        }

    def _meet_publish(self, force: bool = False) -> None:
        payload = self._meet_payload()
        if not force and payload == self._meet_last_payload:
            return
        self._meet_last_payload = payload
        self._put("meet_state", payload)

    def get_meet_auto_state(self) -> dict:
        """Settings, remembered meetings and the live state for the UI."""
        self._meet_ensure()
        rules = [
            {"code": code, **rule}
            for code, rule in sorted(
                self.settings.meet_rules.items(),
                key=lambda item: item[1].get("last_seen", 0.0),
                reverse=True,
            )
        ]
        enabled = bool(self.settings.meet_auto_record)
        return {
            "ok": True,
            "settings": {
                "enabled": enabled,
                "notify": bool(self.settings.meet_notify),
                "new_meeting": self.settings.meet_new_meeting,
                "stop": self.settings.meet_stop,
                "engine": self.settings.meet_engine,
            },
            "rules": rules,
            "state": self._meet_payload(),
            # Read only while the feature is on: off means it touches nothing.
            "available": (self._meet_presence() is not None) if enabled else None,
        }
