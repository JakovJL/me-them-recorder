"""Settings domain of the WebApi bridge: persistence, engine/mode/language
selection, appearance, hotkeys, devices, and credentials.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``SettingsMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import logging
import math
import threading
from contextlib import nullcontext
from typing import Optional

from config import (
    ENGINES,
    LOCAL_DEVICES,
    LOCAL_ENGINE_KEYS,
    MODES,
    POST_STOP_TRANSCRIPTION_ACTIONS,
    RECORDING_AUDIO_FORMATS,
    UI_LANGUAGES,
    LIVE_TRANSCRIPTION_METHODS,
    LIVE_STREAMING_MODELS,
    STREAMING_ENGINE_KEYS,
)

import runtime_manager

from gui.webapi._common import device_identity
from credentials import TOKEN_NAMES, current_tokens, delete_token

from gui.webapi._common import (
    DeviceChoice,
    msg,
    model_values,
)


def _root():
    """The root bridge module: home of the patchable constant seams."""
    import gui.web_api as root

    return root

log = logging.getLogger(__name__)

# Completion-sound events accepted by ``set_sound_event`` mapped to their
# Settings fields. The frontend owns the motifs and the focus check; this
# allowlist only keeps the persisted keys honest.
SOUND_EVENT_KEYS = {
    "summary": "sound_summary",
    "transcription": "sound_transcription",
    "qa": "sound_qa",
}


class SettingsMixin:
    """Settings persistence plus engine, device, appearance, and hotkey picks."""

    # ---------------------------------------------------------- settings
    def _configuration_locked(
        self, *, ignore_analysis_jobs: bool = False, ignore_capture: bool = False
    ) -> bool:
        """Whether mutating configuration should be refused right now.

        Analysis jobs (a running summary or Q&A) snapshot their provider,
        model, and key at admission, so ``ignore_analysis_jobs`` lets the
        analysis-model setters run while they finish without touching the
        in-flight run. ``ignore_capture`` lets the same AI-helper setters run
        during a live recording: live questions and interview answers also
        read the provider at admission, so the next ask simply uses the new
        choice. Saving, the final pass, a batch and local setup still lock.
        """
        local_setup_thread = getattr(self, "_local_setup_thread", None)
        capturing = getattr(self, "session", None) is not None
        if (
            bool(getattr(self, "_saving_recording", False))
            or (capturing and not ignore_capture)
            or bool(getattr(self, "_transcribing", False))
            or bool(getattr(self, "_batch_running", False))
            or bool(local_setup_thread is not None and local_setup_thread.is_alive())
        ):
            return True
        if ignore_analysis_jobs:
            return False
        return bool(getattr(self, "_analyzing", False)) or bool(
            getattr(self, "_asking_question", False)
        )

    def _effective_runtime_device(self) -> str:
        """Return the device used by the active runtime or its preference."""
        if not runtime_manager.use_external_runtime():
            return "cuda"
        return runtime_manager.active_runtime_device() or runtime_manager.resolve_device()

    def _room_blocked_by_device(self) -> bool:
        return (
            runtime_manager.use_external_runtime()
            and self._effective_runtime_device() == "cpu"
        )

    def _reject_locked_configuration(self, *, ignore_analysis_jobs: bool = False) -> bool:
        if not self._configuration_locked(ignore_analysis_jobs=ignore_analysis_jobs):
            return False
        self._put(
            "warn",
            msg("warn.settingsLocked"),
        )
        return True

    def _persist_settings(self) -> bool:
        """Write preferences without letting an I/O failure break the bridge."""
        lock = getattr(self, "_settings_save_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._settings_save_lock = lock
        try:
            with lock:
                # ``save`` resolves through the root module at call time:
                # tests patch ``gui.web_api.save`` to keep writes in memory.
                _root().save(self.settings)
        except Exception:  # noqa: BLE001
            log.exception("settings save failed")
            if getattr(self, "_events", None) is not None:
                self._put(
                    "warn",
                    msg("warn.settingsSaveFailed"),
                )
            return False
        return True

    def _output_guard(self):
        """Serialize transcript, analysis, export, and cleanup file access."""
        return getattr(self, "_output_lock", nullcontext())

    def set_mode(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        if value not in {m.key for m in MODES}:
            self._put("error", msg("error.unknownMode", value=repr(value)))
            return {"ok": False, "error": msg("error.unknownMode", value=repr(value))}
        if value in ("room", "online") and self._room_blocked_by_device():
            return {"ok": False, "error": msg("error.roomNeedsGpu")}
        # Interview answers from the live streaming transcript only, so picking
        # it on another engine switches to Nemotron (its remembered quant) and
        # says so. A missing runtime/quant returns the Nemotron plan for the
        # Interview mode: the setup completion applies engine and mode together.
        engine_switch = (
            value == "interview" and self.settings.engine not in STREAMING_ENGINE_KEYS
        )
        target_engine = STREAMING_ENGINE_KEYS[0] if engine_switch else self.settings.engine
        plan = self.get_local_setup_plan(target_engine, value)
        if plan["supported"] and not plan["ready"]:
            if engine_switch:
                self._put("warn", msg("warn.interviewEngineSetup"))
            return {"ok": False, "needs_local_setup": True, "local_setup": plan}
        engine_reply: dict = {}
        if engine_switch:
            engine_reply = self.set_engine(target_engine)
            if not engine_reply.get("ok"):
                return engine_reply
        idle_before = self._local_engine_idle_at_startup()
        previous_mode = self.settings.mode
        previous_interview = self.settings.interview_enabled
        self.settings.mode = value
        # The mode is the scenario switch: leaving Interview turns the card
        # and the session off instead of leaving a hidden armed flag behind.
        self.settings.interview_enabled = value == "interview"
        if not self._persist_settings():
            self.settings.mode = previous_mode
            self.settings.interview_enabled = previous_interview
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        if value != "interview" and getattr(self, "_ghost_window", None) is not None and self._ghost_window.enabled:
            self.set_interview_ghost_mode(False)
        self._put("settings", {"mode": value, "interview_enabled": self.settings.interview_enabled})
        self._interview_ensure()
        with self._interview_lock:
            self._interview_emit_session_locked()
        self._prewarm_if_engine_needed_again(idle_before)
        reply = {"ok": True, "mode": value}
        if engine_switch:
            self._put("warn", msg("warn.interviewEngineSwitched"))
            reply.update(
                (key, engine_reply[key])
                for key in (
                    "engine", "model", "local_engine",
                    "live_transcription", "live_transcription_method",
                )
            )
        return reply

    def set_local_device(self, value: str) -> dict:
        """Persist the Local Runtime device preference and refresh its state."""
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        if value not in LOCAL_DEVICES:
            return {
                "ok": False,
                "error": msg("error.unknownDevice", value=repr(value)),
            }

        previous = self.settings.local_device
        previous_mode = self.settings.mode
        self.settings.local_device = value
        runtime_manager.set_preferred_device(value)
        mode = self.settings.mode
        if mode in ("room", "online") and self._room_blocked_by_device():
            mode = "call"
            self.settings.mode = mode
        if not self._persist_settings():
            self.settings.local_device = previous
            runtime_manager.set_preferred_device(previous)
            self.settings.mode = previous_mode
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}

        resolved = self._effective_runtime_device()
        if previous_mode in ("room", "online") and mode == "call":
            self._put("warn", msg("warn.roomDisabledOnCpu"))
        self._put("settings", {
            "local_device": value,
            "mode": self.settings.mode,
        })
        self._put("models_state", self._models_snapshot())
        self._emit_local_setup(self.settings.engine, self.settings.mode)
        return {
            "ok": True,
            "local_device": value,
            "resolved_device": resolved,
            "mode": self.settings.mode,
        }

    def _activate_engine_selection(self, engine: str) -> dict:
        """Apply the engine's model-responsibility coupling to settings.

        Shared by ``set_engine`` and the local-setup completion paths so the
        ``local_engine`` memory and the Nemotron live coupling cannot drift when
        an engine becomes active outside the ordinary selector. Returns the
        changed live-coupling fields for the caller's settings event.
        """
        self.settings.engine = engine
        payload: dict = {}
        if engine in LOCAL_ENGINE_KEYS:
            self.settings.local_engine = engine
        if engine == "nemotron":
            if not self.settings.live_transcription:
                self.settings.live_transcription = True
                payload["live_transcription"] = True
            if self.settings.live_transcription_method != "streaming":
                self.settings.live_transcription_method = "streaming"
                payload["live_transcription_method"] = "streaming"
        elif engine == "native":
            if self.settings.live_transcription:
                self.settings.live_transcription = False
                payload["live_transcription"] = False
            if self.settings.live_transcription_method != "chunked":
                self.settings.live_transcription_method = "chunked"
                payload["live_transcription_method"] = "chunked"
        elif self.settings.live_transcription_method == "streaming":
            self.settings.live_transcription_method = "chunked"
            payload["live_transcription_method"] = "chunked"
        return payload

    def set_engine(self, value: str, model: Optional[str] = None) -> dict:
        # A running summary/question snapshots its provider, model, and key at
        # admission, so the transcription pick may change underneath it: it
        # only affects the NEXT transcription. Recording/transcription still
        # lock the selection like any other capture-chain change.
        if self._reject_locked_configuration(ignore_analysis_jobs=True):
            return {"ok": False, "error": msg("warn.settingsLocked")}
        if value not in {e.key for e in ENGINES}:
            self._put("error", msg("error.unknownEngine", value=repr(value)))
            return {"ok": False, "error": msg("error.unknownEngine", value=repr(value))}
        key = value
        previous_engine = self.settings.engine
        # Optional explicit model for the target engine (the first-run
        # guide's Whisper card promises whisper-small). It must be selected
        # BEFORE the readiness plan is built, so the returned LocalSetupDialog
        # disclosure and its installer price and download the promised model
        # instead of the previous selection. The model is part of the engine
        # intent: a user who cancels the setup dialog keeps the promised
        # local size, which no other engine reads. Invalid values are
        # ignored and the historical selection logic applies unchanged.
        requested = model if (model is not None and model in model_values(key)) else None
        if requested is not None:
            if key == "groq":
                self.settings.groq_model = requested
            elif key == "nemotron":
                self.settings.live_streaming_model = requested
            elif key == "native":
                self.settings.native_model = requested
            else:
                self.settings.whisper_model = requested
            self._persist_settings()
        # Interview needs a streaming engine: a plan for any other engine
        # targets Call, so a setup completion cannot persist the pair the
        # Interview UI can never use.
        plan_mode = (
            "call"
            if self.settings.mode == "interview" and key not in STREAMING_ENGINE_KEYS
            else self.settings.mode
        )
        plan = self.get_local_setup_plan(key, plan_mode)
        # Downloading the requested model itself is the Models-tab flow, not a
        # setup consent: the frontend confirm already names the model and its
        # size, and the follow-up download_model / download_live_model fetches
        # exactly it. The setup dialog stays for real framework components
        # (Live Runtime, Torch, Whisper, pyannote) and for any component that
        # is NOT the requested model — a plan whose only missing piece is that
        # model must not replay the first-run consent on every download.
        #
        # The component id of "the requested model" is engine-owned: the
        # Whisper component is `whisper-{size}` (a live quant id has no
        # prefix), so the exempt set mirrors the plan's naming per engine.
        #
        # The whole bypass is gated on an explicit ``requested`` model. The
        # sidebar's Type segment calls set_engine(engine) with no model and no
        # confirm behind it, so a missing remembered model there must fall
        # through to the consent dialog instead of silently activating an
        # engine with nothing to run.
        requested_component_ids = {
            "local": {f"whisper-{self.settings.whisper_model}"},
            "nemotron": {self.settings.live_streaming_model},
            "native": {self.settings.native_model},
        }.get(key, set())
        if plan["supported"] and not plan["ready"]:
            requested_model_only = (
                requested is not None
                and requested_component_ids
                and all(
                    c["id"] in requested_component_ids for c in plan["components"]
                )
            )
            if not requested_model_only:
                return {"ok": False, "needs_local_setup": True, "local_setup": plan}
        coupling = self._activate_engine_selection(key)
        if coupling:
            self._put("settings", coupling)
        if previous_engine == "local" and key != "local":
            # The pooled WhisperX engine holds device memory for the rest of the
            # session, and the engine we just switched to resolves its own
            # backend — the Nemotron live runtime can be pushed onto the CPU by
            # memory it never asked for. Leaving the local engine is the one
            # moment we know that residency is unwanted, so hand it back.
            from transcribe.engine_pool import release_local_engines

            released = release_local_engines()
            if released:
                log.info(
                    "engine_pool: released %d local engine(s) on switch %s -> %s",
                    released,
                    previous_engine,
                    key,
                )
                # Unloading a resident model is a real, user-visible consequence:
                # the next local transcription pays a cold load. Say so instead
                # of letting it look like the app got slower on its own.
                self._put("warn", msg("warn.localEngineReleased"))
        # Pick a valid model for the new engine; the old model label does not
        # exist in the other engine's list (e.g. "medium" is not a Groq model).
        model_list = model_values(key)
        new_model = self._current_model_for(key)
        if not new_model or new_model not in model_list:
            new_model = model_list[0]
            if key == "groq":
                self.settings.groq_model = new_model
            elif key == "nemotron":
                self.settings.live_streaming_model = new_model
            elif key == "native":
                self.settings.native_model = new_model
            else:
                self.settings.whisper_model = new_model
        left_interview = self.settings.mode == "interview" and key not in STREAMING_ENGINE_KEYS
        if left_interview:
            self.settings.mode = "call"
            self.settings.interview_enabled = False
        self._persist_settings()
        if left_interview:
            if getattr(self, "_ghost_window", None) is not None and self._ghost_window.enabled:
                self.set_interview_ghost_mode(False)
            self._put("settings", {"mode": "call", "interview_enabled": False})
            self._interview_ensure()
            with self._interview_lock:
                self._interview_emit_session_locked()
            self._put("warn", msg("warn.interviewModeLeft"))
        self._put("settings", {
            "engine": key,
            "local_engine": self.settings.local_engine,
            "model_values": model_list,
            "model": new_model,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        if key == "groq":
            self._put("warn", msg("warn.cloudEngine"))
            self._warn_if_cloud_unreachable()
        if key != "local":
            # Leaving the local engine makes an in-flight Whisper prewarm
            # irrelevant to the UI. The daemon thread cannot be cancelled (the
            # CUDA load has no checkpoint) and still finishes into the pooled
            # cache, but we drop the "prewarming" state now so the frontend
            # stops showing "Loading …" and unlocks recording/model controls
            # for the engine that no longer needs that model.
            lock = getattr(self, "_models_lock", None)
            cleared = False
            if lock is not None:
                with lock:
                    if (
                        getattr(self, "_download_state", None)
                        and self._download_state.get("state") == "prewarming"
                    ):
                        self._download_state = None
                        cleared = True
            elif (
                getattr(self, "_download_state", None)
                and self._download_state.get("state") == "prewarming"
            ):
                self._download_state = None
                cleared = True
            if cleared:
                self._put("models_state", self._models_snapshot())
        return {
            "ok": True,
            "engine": key,
            "model": new_model,
            "local_engine": self.settings.local_engine,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
            "mode": self.settings.mode,
        }

    def _warn_if_cloud_unreachable(self) -> None:
        """Probe the cloud engine in the background right after selection.

        The transcription worker probes again before its own pass, but that
        is after the recording: a region-blocked Groq must be known at
        selection time. probe_cloud blocks up to its join timeout, so it
        runs in a daemon thread and never stalls the bridge call; the
        failure surfaces as a second, localized warn next to
        warn.cloudEngine.
        """
        if not getattr(self, "_groq_key", ""):
            # No key: the selection stands, and the worker's probe (or the
            # key dialog) covers it later. Skipping also keeps bridge
            # fixtures without credentials offline.
            return
        if getattr(self, "_cloud_probe_active", False):
            return
        self._cloud_probe_active = True

        def _run() -> None:
            try:
                from transcribe.fallback import probe_cloud

                probe = probe_cloud("groq")
                if not probe.ok:
                    self._put("warn", probe.message)
            finally:
                self._cloud_probe_active = False

        threading.Thread(target=_run, name="cloud-select-probe", daemon=True).start()

    def set_ui_language(self, value: str) -> dict | None:
        if value not in UI_LANGUAGES:
            return
        self.settings.ui_language = value
        self._persist_settings()
        return {"ok": True, "value": value}

    def set_model(self, value: str) -> None:
        # Same analysis-job exemption as set_engine: the model only shapes the
        # next transcription, and an in-flight analysis keeps its snapshot.
        if self._reject_locked_configuration(ignore_analysis_jobs=True):
            return
        if self.settings.engine == "groq":
            self.settings.groq_model = value
        else:
            self.settings.whisper_model = value
        self._persist_settings()
        self._put("models_state", self._models_snapshot())
        if self.settings.engine == "local":
            self._prewarm_local_engine(value)

    def set_language(self, value: str) -> None:
        # Transcription language shapes the next pass only — analysis jobs
        # snapshot their inputs at admission.
        if self._reject_locked_configuration(ignore_analysis_jobs=True):
            return
        self.settings.language = value
        self._persist_settings()

    def set_theme(self, theme: str) -> None:
        if theme not in {"dark", "light"}:
            theme = "dark"
        self.settings.theme = theme
        self._persist_settings()
        self._put("theme", theme)

    def set_theme_style(self, style: str) -> None:
        if style not in {"studio", "indigo"}:
            style = "studio"
        self.settings.theme_style = style
        self._persist_settings()
        self._put("theme_style", style)

    def set_animations(self, enabled: bool) -> None:
        self.settings.animations = bool(enabled)
        self._persist_settings()
        self._put("settings", {"animations": bool(enabled)})

    def set_sound_notifications(self, enabled: bool) -> None:
        """Master switch for the completion sounds (no work lock: it is mute
        UI feedback, not configuration)."""
        self.settings.sound_notifications = bool(enabled)
        self._persist_settings()
        self._put("settings", {"sound_notifications": bool(enabled)})

    def set_sound_event(self, event: str, enabled: bool) -> dict:
        """Per-event override (summary / transcription / qa)."""
        field = SOUND_EVENT_KEYS.get(str(event or "").strip().lower())
        if field is None:
            return {"ok": False, "error": msg("error.invalidSoundEvent")}
        setattr(self.settings, field, bool(enabled))
        self._persist_settings()
        self._put("settings", {field: bool(enabled)})
        return {"ok": True, "event": event, "enabled": bool(enabled)}

    def set_sound_volume(self, value) -> dict:
        """Signal level 0..1; numbers clamp, junk is refused."""
        try:
            volume = float(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": msg("error.invalidSoundVolume")}
        if isinstance(value, bool) or not math.isfinite(volume):
            return {"ok": False, "error": msg("error.invalidSoundVolume")}
        volume = min(1.0, max(0.0, volume))
        self.settings.sound_volume = volume
        self._persist_settings()
        self._put("settings", {"sound_volume": volume})
        return {"ok": True, "value": volume}

    def set_sound_variant(self, event: str, variant) -> dict:
        """Per-event motif choice: an integer 1..3, anything else refused."""
        field = SOUND_EVENT_KEYS.get(str(event or "").strip().lower())
        if field is None:
            return {"ok": False, "error": msg("error.invalidSoundEvent")}
        if (
            isinstance(variant, bool)
            or not isinstance(variant, int)
            or variant not in (1, 2, 3)
        ):
            return {"ok": False, "error": msg("error.invalidSoundVariant")}
        setattr(self.settings, f"{field}_variant", variant)
        self._persist_settings()
        self._put("settings", {f"{field}_variant": variant})
        return {"ok": True, "event": event, "variant": variant}

    def set_delete_wav(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.delete_wav_after = bool(value)
        self._persist_settings()

    def set_recording_audio_format(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if value not in RECORDING_AUDIO_FORMATS:
            return {
                "ok": False,
                "error": msg("error.invalidAudioFormat", value=value),
            }
        self.settings.recording_audio_format = value
        self._persist_settings()
        self._put("settings", {"recording_audio_format": value})
        return {"ok": True, "value": value}

    def set_auto_save_transcript(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.auto_save_transcript = bool(value)
        self._persist_settings()
        self._put("settings", {"auto_save_transcript": self.settings.auto_save_transcript})

    def set_auto_save_analysis(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.auto_save_analysis = bool(value)
        self._persist_settings()
        self._put("settings", {"auto_save_analysis": self.settings.auto_save_analysis})

    def set_analysis_reasoning(self, value: object) -> dict:
        """Toggle the analysis model's hidden-reasoning pass for summaries.

        On by default (reasoning improves factual grounding of the summary);
        off makes hybrid-reasoning models answer in seconds. Persists
        immediately and mirrors the value through a ``settings`` event, like
        every sibling preference setter.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        self.settings.analysis_reasoning = bool(value)
        self._persist_settings()
        self._put(
            "settings",
            {"analysis_reasoning": self.settings.analysis_reasoning},
        )
        return {"ok": True, "value": self.settings.analysis_reasoning}

    def set_glossary_auto_apply(self, value: object) -> dict:
        """Toggle the deterministic post-transcript glossary rewrite.

        Persists immediately like every other preference setter and mirrors
        the value through a ``settings`` event, so a restarted frontend keeps
        the toggle in sync. Refused while the configuration is locked
        (recording/transcription/analysis in flight), like the sibling
        toggles.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        self.settings.glossary_auto_apply = bool(value)
        self._persist_settings()
        self._put(
            "settings",
            {"glossary_auto_apply": self.settings.glossary_auto_apply},
        )
        return {"ok": True, "value": self.settings.glossary_auto_apply}

    def set_live_transcription(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        if self.settings.engine in ("nemotron", "native"):
            # Nemotron is a streaming engine: live is inherent, never
            # configurable. The native offline engine has no live path at
            # all. A stale caller cannot change either.
            return
        idle_before = self._local_engine_idle_at_startup()
        self.settings.live_transcription = bool(value)
        if (
            self.settings.live_transcription
            and self.settings.live_transcription_method == "streaming"
        ):
            self.settings.live_transcription_method = "chunked"
        self._persist_settings()
        self._put("settings", {
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        self._prewarm_if_engine_needed_again(idle_before)

    def set_live_transcription_method(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if value not in LIVE_TRANSCRIPTION_METHODS:
            return {
                "ok": False,
                "error": msg("error.invalidLiveSetting", value=value),
            }
        if self.settings.engine == "nemotron":
            # Always streaming on this engine; other methods are a no-op.
            return {"ok": True, "value": self.settings.live_transcription_method}
        if value == "streaming" and self.settings.engine in (
            "local",
            "groq",
            "native",
        ):
            # Streaming is the Nemotron model's responsibility: WhisperX,
            # Groq, and the native offline engine can only run chunked live.
            # The UI does not offer this call.
            return {"ok": False, "error": msg("error.streamingNotSupported")}
        idle_before = self._local_engine_idle_at_startup()
        self.settings.live_transcription_method = value
        self._persist_settings()
        self._put("settings", {"live_transcription_method": value})
        self._prewarm_if_engine_needed_again(idle_before)
        return {"ok": True, "value": value}

    def set_live_streaming_model(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if value not in LIVE_STREAMING_MODELS:
            return {
                "ok": False,
                "error": msg("error.invalidLiveSetting", value=value),
            }
        self.settings.live_streaming_model = value
        self._persist_settings()
        self._put("settings", {"live_streaming_model": value})
        return {"ok": True, "value": value}

    def set_post_stop_transcription(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if value not in POST_STOP_TRANSCRIPTION_ACTIONS:
            return {
                "ok": False,
                "error": msg("error.invalidLiveSetting", value=value),
            }
        idle_before = self._local_engine_idle_at_startup()
        self.settings.post_stop_transcription = value
        self._persist_settings()
        self._put("settings", {"post_stop_transcription": value})
        self._prewarm_if_engine_needed_again(idle_before)
        return {"ok": True, "value": value}

    def set_live_chunk_seconds(self, value: float) -> None:
        if self._reject_locked_configuration():
            return
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            self._put(
                "warn",
                msg("warn.liveIntervalInvalid"),
            )
            return
        if not math.isfinite(seconds):
            self._put(
                "warn",
                msg("warn.liveIntervalInvalid"),
            )
            return
        if seconds < 1.0:
            seconds = 1.0
        if seconds > 600.0:
            seconds = 600.0
        self.settings.live_chunk_seconds = seconds
        self._persist_settings()
        self._put("settings", {"live_chunk_seconds": self.settings.live_chunk_seconds})

    def _reregister_hotkeys(self) -> None:
        if hasattr(self, "_ghost_update_hotkeys"):
            self._ghost_ensure()
            self._ghost_update_hotkeys()
            return
        manager = getattr(self, "_hotkey_mgr", None)
        if manager is not None:
            manager.reregister({
                "start": self.settings.global_hotkey_start,
                "stop": self.settings.global_hotkey_stop,
            })

    def set_global_hotkey_start(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        previous = self.settings.global_hotkey_start
        self.settings.global_hotkey_start = str(value or "").strip().lower()
        if not self._persist_settings():
            self.settings.global_hotkey_start = previous
            self._put("settings", {"global_hotkey_start": previous})
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        self._put("settings", {"global_hotkey_start": self.settings.global_hotkey_start})
        self._reregister_hotkeys()
        return {"ok": True, "value": self.settings.global_hotkey_start}

    def set_global_hotkey_stop(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        previous = self.settings.global_hotkey_stop
        self.settings.global_hotkey_stop = str(value or "").strip().lower()
        if not self._persist_settings():
            self.settings.global_hotkey_stop = previous
            self._put("settings", {"global_hotkey_stop": previous})
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        self._put("settings", {"global_hotkey_stop": self.settings.global_hotkey_stop})
        self._reregister_hotkeys()
        return {"ok": True, "value": self.settings.global_hotkey_stop}

    # ---------------------------------------------------------- credentials
    def _key_presence(self) -> dict:
        """Which provider keys are saved — booleans only, never the values."""
        return {
            "groq": bool(getattr(self, "_groq_key", "")),
            "openrouter": bool(getattr(self, "_openrouter_key", "")),
            "cerebras": bool(getattr(self, "_cerebras_key", "")),
            "hf": bool(getattr(self, "_hf_key", "")),
        }

    def save_credentials(self, groq: str, hf: str, openrouter: str = "", cerebras: str = "") -> dict:
        from credentials import (
            current_tokens,
            save_tokens,
            verify_cerebras,
            verify_groq,
            verify_hf,
            verify_openrouter,
        )
        # A live recording may save a key: providers read it at admission
        # (the next question, answer or final pass), so a key pasted from a
        # "no key" hint mid-call takes effect at once. Saving, the final pass,
        # a batch and local setup still lock, like the AI-helper setters.
        if self._configuration_locked(ignore_capture=True):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        o = (
            openrouter.strip()
            if openrouter and openrouter.strip()
            else (existing.get("OPENROUTER_API_KEY") or "")
        )
        cb = (
            cerebras.strip()
            if cerebras and cerebras.strip()
            else (existing.get("CEREBRAS_API_KEY") or "")
        )
        c = existing.get("CUSTOM_API_KEY") or ""
        try:
            save_tokens(
                g,
                h,
                openrouter_api_key=o,
                custom_api_key=c,
                cerebras_api_key=cb,
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        self._groq_key = g
        self._hf_key = h
        self._openrouter_key = o
        self._cerebras_key = cb
        self._put("key_presence", self._key_presence())
        return {
            "ok": True,
            "groq": verify_groq(g),
            "hf": verify_hf(h),
            "openrouter": verify_openrouter(o),
            "cerebras": verify_cerebras(cb),
        }

    def verify_credentials(self, groq: str, hf: str, openrouter: str = "", cerebras: str = "") -> dict:
        from credentials import (
            current_tokens,
            verify_cerebras,
            verify_groq,
            verify_hf,
            verify_openrouter,
        )
        # Mirror save_credentials: an empty field means "the stored key is kept",
        # so resolve it before verifying — otherwise the UI would always report a
        # saved key as "not provided" right after opening Settings.
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        o = (
            openrouter.strip()
            if openrouter and openrouter.strip()
            else (existing.get("OPENROUTER_API_KEY") or "")
        )
        cb = (
            cerebras.strip()
            if cerebras and cerebras.strip()
            else (existing.get("CEREBRAS_API_KEY") or "")
        )
        return {
            "groq": verify_groq(g),
            "hf": verify_hf(h),
            "openrouter": verify_openrouter(o),
            "cerebras": verify_cerebras(cb),
        }

    def get_credentials(self) -> dict:
        """Stored token values for the keys section and the provider panels.

        Beside the fixed provider tokens, ``custom_profiles`` maps each Custom
        API profile id to its key so the panel can show a masked placeholder
        and a reveal button for the selected profile. Values are raw, exactly
        like the other tokens here; the UI masks them.
        """
        from credentials import custom_profile_key

        settings = getattr(self, "settings", None)
        tokens = current_tokens()
        tokens["custom_profiles"] = {
            str(profile.get("id") or ""): custom_profile_key(profile)
            for profile in (getattr(settings, "custom_api_profiles", None) or [])
            if isinstance(profile, dict)
        }
        return tokens

    def delete_credential(self, name: str) -> dict:
        from credentials import is_custom_profile_token

        if self._configuration_locked():
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if name not in TOKEN_NAMES and not is_custom_profile_token(name):
            return {
                "ok": False,
                "error": msg("error.unknownToken", name=name),
            }
        try:
            delete_token(name)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(e))}
        if name == "GROQ_API_KEY":
            self._groq_key = ""
        elif name == "HF_TOKEN":
            self._hf_key = ""
        elif name == "OPENROUTER_API_KEY":
            self._openrouter_key = ""
        elif name == "CUSTOM_API_KEY":
            self._custom_api_key = ""
            self._custom_models_cache = None
            self._custom_models_cache_identity = None
        elif name == "CEREBRAS_API_KEY":
            self._cerebras_key = ""
        elif is_custom_profile_token(name):
            # The profile list survives; only its credential is gone, so the
            # next list/save reports has_key false for that profile.
            self._custom_models_cache = None
            self._custom_models_cache_identity = None
        self._put("key_presence", self._key_presence())
        return {"ok": True}

    # ---------------------------------------------------------- devices
    def _populate_devices(self) -> None:
        from audio import devices as devmod
        try:
            inputs = devmod.list_input_devices()
        except devmod.DeviceError:
            inputs = []
        try:
            loopbacks = devmod.list_loopback_devices()
        except devmod.DeviceError:
            loopbacks = []
        self._input_choices = [DeviceChoice(label=d.label, info=d) for d in inputs] or [
            DeviceChoice("—", None)
        ]
        if loopbacks:
            current = loopbacks[0]
            self._loopback_choices = [
                DeviceChoice(label=current.label, info=current, automatic=True),
                *[DeviceChoice(label=d.label, info=d) for d in loopbacks],
            ]
        else:
            self._loopback_choices = [DeviceChoice("—", None)]

    def _device_state(self) -> dict:
        return {
            "mic_values": [
                {"name": c.label, "automatic": c.automatic}
                for c in self._input_choices
            ],
            "loopback_values": [
                {"name": c.label, "automatic": c.automatic}
                for c in self._loopback_choices
            ],
            "mic": self._current_device_label("mic"),
            "loopback": self._current_device_label("loopback"),
            "loopback_auto": self.settings.loopback_auto,
        }

    def list_devices(self) -> dict:
        if self._configuration_locked():
            return self._device_state()
        self._populate_devices()
        return self._device_state()

    def set_devices(self, mic_label: str, lb_label: str) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.input_device = device_identity(self._choice_info("mic", mic_label))
        choice = self._choice("loopback", lb_label)
        self.settings.loopback_auto = bool(choice and choice.automatic)
        if choice is not None and not choice.automatic:
            self.settings.loopback_device = device_identity(choice.info)
        self._persist_settings()

    def _choice(self, which: str, label: str) -> Optional[DeviceChoice]:
        choices = self._input_choices if which == "mic" else self._loopback_choices
        for choice in choices:
            if choice.label == label:
                return choice
        return None

    def _choice_info(self, which: str, label: str):
        choice = self._choice(which, label)
        return choice.info if choice is not None else None

