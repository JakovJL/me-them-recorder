"""Models domain of the WebApi bridge: local-model downloads, Local Runtime
setup, the first-run plan, prewarm, and the mic probe.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``ModelsMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from typing import Optional

from config import ENGINES, GROQ_MODELS, MODES, STREAMING_ENGINE_KEYS, resolve_post_stop_action

from gui.webapi.admission import Action
from gui.webapi._common import model_values, msg

import model_manager
import runtime_manager



_MODEL_ERROR_KEYS = {
    "not_found": "error.modelNotFound",
    "active": "error.modelDeleteActive",
    "no_token": "error.modelNoToken",
    "gated": "error.modelGated",
    "network": "error.modelNetwork",
    "disk_full": "error.modelDiskFull",
    "cancelled": "error.modelDownloadCancelled",
    "failed": "error.modelDownloadFailed",
}


def _models_error_msg(exc: "model_manager.ModelError") -> dict:
    key = _MODEL_ERROR_KEYS.get(exc.reason, "error.modelDownloadFailed")
    if key in ("error.modelDownloadFailed",):
        return msg(key, message=exc.detail or str(exc))
    if key == "error.modelNotFound":
        return msg(key, value=exc.detail or "")
    return msg(key)


log = logging.getLogger(__name__)


def _models_cache():
    """The model cache directory, read from the root module at call time.

    Tests patch ``gui.web_api.MODELS_CACHE``; reading it lazily keeps that
    patch effective for the mixin's call sites.
    """
    import gui.web_api as _root

    return _root.MODELS_CACHE


class ModelsMixin:
    """Local model management: snapshots, downloads, setup plan, prewarm."""

    # --------------------------------------------------- local models
    def _models_snapshot(self) -> dict:
        try:
            snapshot = model_manager.scan_models(_models_cache())
        except OSError as exc:
            log.warning("models scan failed: %s", exc)
            snapshot = {"models": [], "total_bytes": 0, "cache_path": str(_models_cache())}
        snapshot["active_whisper"] = self.settings.whisper_model
        snapshot["has_hf_token"] = bool(getattr(self, "_hf_key", ""))
        snapshot["runtime"] = runtime_manager.runtime_snapshot()
        lock = getattr(self, "_models_lock", None)
        if lock is not None:
            with lock:
                state = self._download_state
                snapshot["download"] = dict(state) if state else None
        else:
            snapshot["download"] = None
        try:
            import live_model_manager
            import live_runtime_manager

            live = live_model_manager.snapshot()
            live["runtime"] = live_runtime_manager.snapshot()
        except Exception as exc:  # noqa: BLE001
            log.warning("live model scan failed: %s", exc)
            live = {
                "models": [],
                "total_bytes": 0,
                "cache_path": "",
                "runtime": {"ready": False, "error": "scan_failed"},
            }
        live_lock = getattr(self, "_live_download_lock", None)
        if live_lock is not None:
            with live_lock:
                live["download"] = (
                    dict(self._live_download_state)
                    if self._live_download_state
                    else None
                )
        else:
            live["download"] = None
        live["active_model"] = self.settings.live_streaming_model
        snapshot["live_streaming"] = live
        snapshot["diarization_available"] = self._import_diarization_available()
        return snapshot

    def _live_setup_snapshot(self, validate: bool = True) -> dict:
        """Return the exact optional components required by streaming live.

        ``validate=False`` skips the SHA-256 model verification (and leaves
        the ``_live_validated_model`` cache untouched), giving callers on
        latency-sensitive paths — e.g. the startup prewarm decision — a cheap
        installed/not-installed answer. Recording start always runs the full
        validation.
        """
        import live_model_manager
        import live_runtime_manager

        runtime = live_runtime_manager.snapshot()
        models = live_model_manager.snapshot()
        selected = next(
            (
                item
                for item in models["models"]
                if item["id"] == self.settings.live_streaming_model
            ),
            None,
        )
        if selected is not None and selected.get("downloaded"):
            if validate:
                try:
                    validated = live_model_manager.validate_model(selected["id"])
                    self._live_validated_model = (selected["id"], validated)
                except live_model_manager.LiveModelError as exc:
                    self._live_validated_model = None
                    selected = dict(selected)
                    selected["downloaded"] = False
                    selected["error"] = exc.code
            # Cheap mode is purely read-only: it never touches the validated
            # cache, so a probe running beside a recording start cannot
            # clobber the entry that start just validated.
        elif validate:
            self._live_validated_model = None
        missing: list[str] = []
        if not runtime.get("ready"):
            missing.append("runtime")
        if selected is None or not selected.get("downloaded"):
            missing.append(self.settings.live_streaming_model)
        return {
            "ready": not missing,
            "missing": missing,
            "runtime": runtime,
            "model": selected,
            "language": self.settings.language,
        }

    def _start_live_download(self, component: str) -> dict:
        # The nemotron local-setup worker drives these downloads from the
        # setup thread itself; it is the configuration lock holder by
        # definition, so only callers outside that worker are refused.
        # A running analysis job does not lock a download: selecting a model
        # for the next pass may need to fetch it while the summary finishes.
        if not self._admit(Action.MODEL_DOWNLOAD).ok and threading.current_thread() is not getattr(
            self, "_local_setup_thread", None
        ):
            return {"ok": False, "error": msg("error.modelsBusy")}
        import live_model_manager

        if component != "runtime" and live_model_manager.find_live_model(component) is None:
            return {
                "ok": False,
                "error": msg("error.modelNotFound", value=repr(component)),
            }
        with self._live_download_lock:
            thread = self._live_download_thread
            if thread is not None and thread.is_alive():
                return {"ok": False, "error": msg("error.modelDownloadRunning")}
            total = 0
            if component != "runtime":
                info = live_model_manager.find_live_model(component)
                total = info.download_bytes if info is not None else 0
            self._live_download_cancel = threading.Event()
            cancel = self._live_download_cancel
            self._live_download_state = {
                "component": component,
                "done_bytes": 0,
                "total_bytes": total,
                "state": "running",
                "error": None,
            }
            thread = threading.Thread(
                target=self._run_live_download,
                args=(component, cancel),
                name="live-runtime-download",
                daemon=True,
            )
            self._live_download_thread = thread
        self._put("models_state", self._models_snapshot())
        thread.start()
        return {"ok": True}

    def download_live_runtime(self) -> dict:
        return self._start_live_download("runtime")

    def download_live_model(self, model_id: str) -> dict:
        return self._start_live_download(str(model_id or ""))

    def _run_live_download(
        self, component: str, cancel: threading.Event
    ) -> None:
        import live_model_manager
        import live_runtime_manager

        last_emit = [0.0]

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last_emit[0] < 0.25 and not (total and done >= total):
                return
            last_emit[0] = now
            with self._live_download_lock:
                if not self._live_download_state:
                    return
                self._live_download_state.update(
                    done_bytes=done,
                    total_bytes=total or done,
                )
                payload = dict(self._live_download_state)
            # Avoid re-hashing an installed native runtime for every 250 ms
            # progress tick. The complete snapshot is emitted once at the end.
            self._put("live_download", payload)

        error = None
        cancelled = False
        try:
            if component == "runtime":
                live_runtime_manager.download_and_install(
                    progress=progress, cancel=cancel
                )
            else:
                live_model_manager.download_model(
                    component, progress=progress, cancel=cancel
                )
        except (live_model_manager.LiveModelError, live_runtime_manager.LiveRuntimeError) as exc:
            cancelled = getattr(exc, "code", "") == "cancelled"
            if not cancelled:
                error = msg("error.liveDownloadFailed", message=str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("live component download failed")
            error = msg("error.liveDownloadFailed", message=str(exc))
        with self._live_download_lock:
            if error:
                self._live_download_state.update(state="error", error=error)
            else:
                self._live_download_state = None
            self._live_download_thread = None
        if cancelled:
            log.info("live component download cancelled: %s", component)
        self._put("models_state", self._models_snapshot())

    def cancel_live_download(self) -> dict:
        self._live_download_cancel.set()
        with self._live_download_lock:
            if self._live_download_state and self._live_download_state["state"] == "error":
                self._live_download_state = None
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def delete_live_model(self, model_id: str) -> dict:
        if (not self._admit(Action.MODEL_DELETE).ok):
            return {"ok": False, "error": msg("error.modelsBusy")}
        import live_model_manager

        with self._live_download_lock:
            thread = self._live_download_thread
            if thread is not None and thread.is_alive():
                return {"ok": False, "error": msg("error.modelsBusy")}
            if (
                self.settings.engine == "nemotron"
                and model_id == self.settings.live_streaming_model
            ):
                # The live runtime holds this exact GGUF open; deleting the
                # connected quant must go through an explicit engine switch
                # first, so refuse it with the standard active-model message.
                return {"ok": False, "error": msg("error.modelDeleteActive")}
            try:
                freed = live_model_manager.delete_model(model_id)
            except live_model_manager.LiveModelError as exc:
                return {
                    "ok": False,
                    "error": msg("error.modelNotFound", value=str(exc)),
                }
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def get_local_setup_plan(
        self,
        engine: Optional[str] = None,
        mode: Optional[str] = None,
        whisper_model: Optional[str] = None,
    ) -> dict:
        """Describe only the missing downloads for a requested local flow.

        ``whisper_model`` prices a specific Whisper size without persisting
        it — the first-run guide's card promises whisper-small while the
        settings default is large-v3-turbo, and the disclosure must match
        what the consent will actually install.
        """
        engine_key = engine or self.settings.engine
        mode_key = mode or self.settings.mode
        requested_whisper = whisper_model or self.settings.whisper_model
        external = runtime_manager.use_external_runtime()
        components: list[dict] = []
        download_bytes = 0
        disk_bytes = 0

        # Nemotron engine: readiness is gated by its live components — the
        # native Live Runtime plus the selected GGUF quant — for BOTH Call
        # and Online (the online final is the replay itself: mic = me,
        # loopback = one combined them). Only Room mode additionally runs
        # the local Whisper-pipeline fallback final, so ONLY its plan also
        # carries the regular Torch local-runtime component (plus pyannote
        # and the active Whisper model, which that fallback transcribes on)
        # exactly as for any other engine — a "complete" Room plan without
        # the Whisper model would be deceptive: Stop would later refuse on
        # the missing model. Decision: this branch only PREPENDS the live
        # components and falls through to the shared external branches below
        # instead of returning early, so the Torch components reuse the
        # existing external logic verbatim.
        if engine_key == "nemotron":
            import live_model_manager

            setup = self._live_setup_snapshot(validate=False)
            if not setup["runtime"].get("ready"):
                component = {
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    # Approximate archive size; download_live_runtime
                    # reports the exact progress while installing.
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            selected_model = setup.get("model")
            if selected_model is None or not selected_model.get("downloaded"):
                info = live_model_manager.find_live_model(
                    self.settings.live_streaming_model
                )
                component = {
                    "id": self.settings.live_streaming_model,
                    "name_key": "localSetup.componentNemotron",
                    "name": f"Nemotron 3.5 0.6B {info.quant}" if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Native offline engine: readiness is gated by the Live Runtime
        # (which must advertise the offline capability) plus the selected
        # GGUF quant. This branch only PREPENDS those components and falls
        # through to the shared branches below, exactly like nemotron.
        if engine_key == "native":
            import live_model_manager
            from live_runtime_manager import supports_offline

            setup = self._live_setup_snapshot(validate=False)
            if not setup["runtime"].get("ready") or not supports_offline():
                component = {
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            if not live_model_manager.is_downloaded(self.settings.native_model):
                info = live_model_manager.find_live_model(self.settings.native_model)
                component = {
                    "id": self.settings.native_model,
                    "name_key": "localSetup.componentNativeModel",
                    "name": info.display_name if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Torch runtime requirement: Local always; Room/Online for every
        # OTHER engine (their diarizing pipelines run through it). Nemotron
        # scopes it to Room ONLY — its Call/Online final is the native
        # replay and never touches Torch (a later Improve validates its own
        # path). Native needs it for Room/Online too (pyannote still runs in
        # the Local Runtime) but never for Call (the sidecar decodes it).
        needs_torch_runtime = engine_key == "local" or mode_key in ("room", "online")
        if engine_key == "nemotron":
            needs_torch_runtime = mode_key == "room"
        if engine_key == "native":
            needs_torch_runtime = mode_key in ("room", "online")
        if external and needs_torch_runtime:
            runtime = runtime_manager.runtime_snapshot()
            if not runtime["installed"]:
                component = {
                    "id": "runtime",
                    "name_key": (
                        "localSetup.componentRuntimeCpu"
                        if runtime.get("device") == "cpu"
                        else "localSetup.componentRuntime"
                    ),
                    "download_bytes": runtime["download_bytes"],
                    "disk_bytes": runtime["disk_bytes"],
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Whisper model: required by the local engine everywhere, and by
        # nemotron in Room ONLY — its final falls back to this exact local
        # Whisper pipeline (engine_override="local"), which refuses at Stop
        # when the model is missing. Nemotron Call/Online never touch
        # Whisper (the native replay is the final).
        whisper_engine = engine_key == "local" or (
            engine_key == "nemotron" and mode_key == "room"
        )
        if external and whisper_engine:
            model_id = f"whisper-{requested_whisper}"
            info = model_manager.find_model(model_id)
            if (
                info is not None
                and not model_manager.is_whisper_downloaded(
                    requested_whisper, _models_cache()
                )
            ):
                component = {
                    "id": model_id,
                    "name_key": "localSetup.componentWhisper",
                    "name": info.name,
                    "download_bytes": info.approx_bytes,
                    "disk_bytes": info.approx_bytes,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # pyannote requirement: Room/Online for every other engine, but
        # Room ONLY under nemotron (the online replay never diarizes).
        pyannote_modes = ("room",) if engine_key == "nemotron" else ("room", "online")
        if (
            external
            and mode_key in pyannote_modes
            and not model_manager.is_pyannote_downloaded(_models_cache())
        ):
            info = model_manager.find_model("pyannote-3.1")
            if info is not None:
                component = {
                    "id": info.id,
                    "name_key": "localSetup.componentPyannote",
                    "name": info.name,
                    "download_bytes": info.approx_bytes,
                    "disk_bytes": info.approx_bytes,
                    "needs_hf_token": not bool(getattr(self, "_hf_key", "")),
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        ready = not components
        # The nemotron and native engines bring their own native Live
        # Runtime, so their setup stays supported even where the Torch
        # runtime is not external (dev runs); every other engine still
        # follows the runtime packaging.
        supported = external or engine_key in ("nemotron", "native")
        with getattr(self, "_local_setup_lock", threading.Lock()):
            setup_state = copy.deepcopy(getattr(self, "_local_setup_state", {"state": "idle"}))
        return {
            "supported": supported,
            "ready": ready,
            "engine": engine_key,
            "mode": mode_key,
            "components": components,
            "download_bytes": download_bytes,
            "disk_bytes": disk_bytes,
            "has_groq_key": bool(getattr(self, "_groq_key", "")),
            "has_hf_token": bool(getattr(self, "_hf_key", "")),
            "job": setup_state,
        }

    def get_record_readiness(self) -> dict:
        """Whether the next Start records, and the one install that makes it.

        The record disc and the readiness row under it render this before
        anyone presses Start. It runs Start's own preflight (cheap mode: the
        live model is checked by presence, not hashed), so the disc never
        claims ready while Start would refuse. ``target`` is what the row
        offers: on a blank slate (nothing local usable yet), and for a cloud
        engine without a key, the recommended first path; otherwise the
        user's own selection, finished. Nothing is downloaded here.
        """
        engine = self.settings.engine
        mode = self.settings.mode
        refusal = self._recording_preflight(validate=False)
        result = {
            "ready": refusal is None,
            "engine": engine,
            "mode": mode,
            "reason": None,
            "error": None,
            "blank_slate": False,
            "target": None,
        }
        if refusal is None:
            return result
        reason, response = refusal
        result["reason"] = reason
        result["error"] = response.get("error")
        if reason == "blocked":
            result["blocked"] = "room_gpu"
            return result
        blank = self._blank_local_slate()
        result["blank_slate"] = blank
        path = (
            self._recommended_path()
            if blank or reason in ("key", "interview")
            else self._current_path()
        )
        result["target"] = self._install_target(path)
        return result

    def _blank_local_slate(self) -> bool:
        """True while no local engine could transcribe without a download."""
        import live_model_manager

        live = self._live_setup_snapshot(validate=False)
        if live["runtime"].get("ready") and any(
            item.get("downloaded") for item in live_model_manager.snapshot()["models"]
        ):
            return False
        external = runtime_manager.use_external_runtime()
        if (not external or runtime_manager.validate_runtime()) and (
            model_manager.is_whisper_downloaded(self.settings.whisper_model, _models_cache())
        ):
            return False
        return True

    def _recommended_path(self) -> dict:
        """The first transcription path for this mode and spoken language.

        Interview runs only on the streaming engine and Room's final pass is
        the Whisper + pyannote pipeline; otherwise an explicit transcription
        language decides, and with ``auto`` the interface language stands in
        (a fresh install seeds it from Windows).
        """
        from settings import FIRST_WHISPER_MODEL, first_engine_for_language

        mode = self.settings.mode
        nemotron = {"engine": "nemotron", "mode": mode, "model": self.settings.live_streaming_model}
        whisper = {"engine": "local", "mode": mode, "model": FIRST_WHISPER_MODEL}
        if mode == "interview":
            return nemotron
        if mode == "room":
            return whisper
        language = self.settings.language
        if not language or language == "auto":
            language = self.settings.ui_language
        return nemotron if first_engine_for_language(language) == "nemotron" else whisper

    def _current_path(self) -> dict:
        engine = self.settings.engine
        model = {
            "local": self.settings.whisper_model,
            "nemotron": self.settings.live_streaming_model,
            "native": self.settings.native_model,
        }.get(engine, "")
        return {"engine": engine, "mode": self.settings.mode, "model": model}

    def _install_target(self, path: dict) -> dict:
        """Price the downloads ``path`` still needs (components and sizes).

        ``install`` says how the row installs it: ``setup`` through
        ``download_local_setup`` (runtime and models in one consented job),
        ``model`` for a bare Whisper model where the runtime is not packaged
        separately (source runs), ``none`` when nothing can be offered.
        """
        engine = path["engine"]
        mode = path["mode"]
        whisper = path.get("model") if engine == "local" else None
        plan = self.get_local_setup_plan(engine, mode, whisper)
        components = list(plan["components"])
        install = "setup" if plan["supported"] and components else "none"
        if install == "none" and engine == "local" and not runtime_manager.use_external_runtime():
            size = whisper or self.settings.whisper_model
            info = model_manager.find_model(f"whisper-{size}")
            if info is not None and not model_manager.is_whisper_downloaded(size, _models_cache()):
                components = [{
                    "id": info.id,
                    "name_key": "localSetup.componentWhisper",
                    "name": info.name,
                    "download_bytes": info.approx_bytes,
                    "disk_bytes": info.approx_bytes,
                }]
                install = "model"
        return {
            "engine": engine,
            "mode": mode,
            "model": path.get("model") or "",
            "components": components,
            "download_bytes": sum(int(item.get("download_bytes") or 0) for item in components),
            "disk_bytes": sum(int(item.get("disk_bytes") or 0) for item in components),
            "install": install,
            "needs_hf_token": any(item.get("needs_hf_token") for item in components),
        }

    def _emit_local_setup(self, engine: str, mode: str) -> None:
        self._put("local_setup", self.get_local_setup_plan(engine, mode))


    def download_local_setup(self, engine: str = "local", mode: str = "call") -> dict:
        if engine not in {item.key for item in ENGINES} or mode not in {
            item.key for item in MODES
        }:
            return {"ok": False, "error": msg("error.localSetupInvalidTarget")}
        if mode in ("room", "online") and self._room_blocked_by_device():
            return {"ok": False, "error": msg("error.roomNeedsGpu")}
        if mode == "interview" and engine not in STREAMING_ENGINE_KEYS:
            # Interview runs on the streaming transcript only (``set_engine``).
            mode = "call"
        plan = self.get_local_setup_plan(engine, mode)
        if any(item.get("needs_hf_token") for item in plan["components"]):
            return {
                "ok": False,
                "needs_hf_token": True,
                "error": msg("error.modelNoToken"),
            }
        with self._models_lock:
            if (
                getattr(self, "_download_thread", None) is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
                and self._prewarm_thread.is_alive()
            ):
                return {"ok": False, "error": msg("error.modelsBusy")}
        with self._local_setup_lock:
            if self._local_setup_thread is not None and self._local_setup_thread.is_alive():
                return {"ok": False, "error": msg("error.localSetupRunning")}
            if (not self._admit(Action.MODEL_SETUP).ok):
                return {"ok": False, "error": msg("error.waitCurrentOp")}
            self._local_setup_cancel = threading.Event()
            cancel = self._local_setup_cancel
            self._local_setup_state = {
                "state": "running",
                "stage": "starting",
                "component": "",
                "done_bytes": 0,
                "total_bytes": plan["download_bytes"],
                "error": None,
            }
            # The nemotron and native engines install through the shared
            # live-download slot (native runtime + GGUF) instead of the Torch
            # runtime installer; they keep this exact job-state machine —
            # state dict, guards, and thread slot — via their own worker
            # below.
            worker = (
                self._run_nemotron_setup
                if engine in ("nemotron", "native")
                else self._run_local_setup
            )
            thread = threading.Thread(
                target=worker,
                args=(engine, mode, cancel),
                name="local-runtime-setup",
                daemon=True,
            )
            self._local_setup_thread = thread
        self._emit_local_setup(engine, mode)
        thread.start()
        # The flag was set before the thread was alive; publish the lock now.
        self._publish_admission()
        return {"ok": True}

    def _run_local_setup(
        self, engine: str, mode: str, cancel: threading.Event
    ) -> None:
        def update(stage: str, component: str, done: int, total: int) -> None:
            with self._local_setup_lock:
                self._local_setup_state.update({
                    "state": "running",
                    "stage": stage,
                    "component": component,
                    "done_bytes": done,
                    "total_bytes": total,
                    "error": None,
                })
            self._emit_local_setup(engine, mode)

        error: Optional[dict] = None
        cancelled = False
        try:
            plan = self.get_local_setup_plan(engine, mode)
            for component in plan["components"]:
                if cancel.is_set():
                    cancelled = True
                    break
                component_id = component["id"]
                if component_id == "runtime":
                    runtime_manager.install_runtime(
                        cancel,
                        lambda stage, done, total: update(
                            f"runtime_{stage}", component_id, done, total
                        ),
                        device=self.settings.local_device,
                    )
                else:
                    model_manager.download_model(
                        component_id,
                        token=self._hf_key,
                        cache=_models_cache(),
                        progress=lambda done, total, cid=component_id: update(
                            "model_download", cid, done, total
                        ),
                        cancel=cancel,
                    )
        except runtime_manager.RuntimeCancelled:
            cancelled = True
        except model_manager.ModelError as exc:
            cancelled = exc.reason == "cancelled"
            if not cancelled:
                error = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("local setup failed")
            key = getattr(exc, "message_key", "error.localRuntimeUnexpected")
            detail = getattr(exc, "detail", "") or str(exc)
            error = msg(key, message=detail)

        coupling: dict = {}
        left_interview = False
        with self._local_setup_lock:
            if error:
                self._local_setup_state.update(state="error", error=error)
            elif cancelled:
                self._local_setup_state.update(state="cancelled", error=None)
            else:
                previous = (
                    self.settings.local_runtime_prompt_seen,
                    self.settings.engine,
                    self.settings.mode,
                    self.settings.live_transcription_method,
                    self.settings.local_engine,
                )
                previous_interview = self.settings.interview_enabled
                left_interview = self.settings.mode == "interview" and mode != "interview"
                self.settings.local_runtime_prompt_seen = True
                coupling = self._activate_engine_selection(engine)
                self.settings.mode = mode
                self.settings.interview_enabled = mode == "interview"
                if self._persist_settings():
                    self._local_setup_state.update(
                        state="complete", stage="complete", component="", error=None
                    )
                else:
                    (
                        self.settings.local_runtime_prompt_seen,
                        self.settings.engine,
                        self.settings.mode,
                        self.settings.live_transcription_method,
                        self.settings.local_engine,
                    ) = previous
                    self.settings.interview_enabled = previous_interview
                    error = msg(
                        "error.localRuntimeUnexpected",
                        message="settings could not be saved",
                    )
                    self._local_setup_state.update(state="error", error=error)
            self._local_setup_thread = None
        if not error and not cancelled:
            model = self.settings.groq_model if engine == "groq" else self.settings.whisper_model
            settings_payload = {
                "mode": mode,
                "engine": engine,
                "local_engine": self.settings.local_engine,
                "model_values": model_values(engine),
                "model": model,
            }
            settings_payload["interview_enabled"] = self.settings.interview_enabled
            settings_payload.update(coupling)
            self._put("settings", settings_payload)
            self._put("models_state", self._models_snapshot())
            self._publish_setup_interview(mode, left_interview)
            if engine == "local":
                self._prewarm_local_engine(self.settings.whisper_model)
        self._emit_local_setup(engine, mode)

    def _run_nemotron_setup(
        self, engine: str, mode: str, cancel: threading.Event
    ) -> None:
        """Install the nemotron engine's missing components sequentially.

        The live components (native Live Runtime and the selected GGUF quant)
        go through the shared live-download slot — the same serialized worker
        the Settings → Models page uses — joining it between components, with
        every start result checked so a malformed quant id surfaces
        ``error.modelNotFound`` instead of vanishing. A Room plan also carries
        the regular Torch runtime, pyannote, and the active Whisper model
        components (its fallback final); each installs exactly like the local
        branch does — runtime via ``install_runtime``, models via the shared
        ``model_manager.download_model`` call. Success
        persists the target engine — applying set_engine's chunked→streaming
        coercion, which the earlier ``needs_local_setup`` return had skipped —
        with the same rollback-on-save-failure contract.
        """

        def update(stage: str, component: str, done: int, total: int) -> None:
            with self._local_setup_lock:
                self._local_setup_state.update({
                    "state": "running",
                    "stage": stage,
                    "component": component,
                    "done_bytes": done,
                    "total_bytes": total,
                    "error": None,
                })
            self._emit_local_setup(engine, mode)

        error: Optional[dict] = None
        cancelled = False
        try:
            plan = self.get_local_setup_plan(engine, mode)
            for component in plan["components"]:
                if cancel.is_set():
                    cancelled = True
                    break
                component_id = component["id"]
                # Route by plan identity, not a catalog lookup: a corrupted
                # live_streaming_model value must go back through
                # _start_live_download so its modelNotFound error surfaces.
                is_live_component = (
                    component_id == "live-runtime"
                    or component_id == self.settings.live_streaming_model
                    or component_id == self.settings.native_model
                )
                if is_live_component:
                    live_id = (
                        "runtime" if component_id == "live-runtime" else component_id
                    )
                    started = self._start_live_download(live_id)
                    if not started.get("ok"):
                        error = started.get("error") or msg(
                            "error.liveDownloadFailed", message=live_id
                        )
                        break
                    while True:
                        with self._live_download_lock:
                            live_thread = self._live_download_thread
                            live_state = (
                                dict(self._live_download_state)
                                if self._live_download_state
                                else None
                            )
                        if live_thread is None or not live_thread.is_alive():
                            break
                        if cancel.is_set():
                            # Propagate the setup cancel into the live slot
                            # so this join cannot wait out a whole download.
                            self._live_download_cancel.set()
                        if live_state is not None:
                            update(
                                "live_download",
                                component_id,
                                live_state.get("done_bytes", 0),
                                live_state.get("total_bytes", 0),
                            )
                        live_thread.join(timeout=0.2)
                    with self._live_download_lock:
                        failed = self._live_download_state or {}
                    if failed.get("state") == "error":
                        error = failed.get("error") or msg(
                            "error.liveDownloadFailed", message=live_id
                        )
                        break
                    if cancel.is_set():
                        cancelled = True
                        break
                elif component_id == "runtime":
                    runtime_manager.install_runtime(
                        cancel,
                        lambda stage, done, total: update(
                            f"runtime_{stage}", component_id, done, total
                        ),
                        device=self.settings.local_device,
                    )
                else:
                    model_manager.download_model(
                        component_id,
                        token=self._hf_key,
                        cache=_models_cache(),
                        progress=lambda done, total, cid=component_id: update(
                            "model_download", cid, done, total
                        ),
                        cancel=cancel,
                    )
        except runtime_manager.RuntimeCancelled:
            cancelled = True
        except model_manager.ModelError as exc:
            cancelled = exc.reason == "cancelled"
            if not cancelled:
                error = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("nemotron local setup failed")
            key = getattr(exc, "message_key", "error.localRuntimeUnexpected")
            detail = getattr(exc, "detail", "") or str(exc)
            error = msg(key, message=detail)

        coupling: dict = {}
        left_interview = False
        with self._local_setup_lock:
            if error:
                self._local_setup_state.update(state="error", error=error)
            elif cancelled:
                self._local_setup_state.update(state="cancelled", error=None)
            else:
                previous = (
                    self.settings.local_runtime_prompt_seen,
                    self.settings.engine,
                    self.settings.mode,
                    self.settings.live_transcription,
                    self.settings.live_transcription_method,
                    self.settings.local_engine,
                )
                previous_interview = self.settings.interview_enabled
                left_interview = self.settings.mode == "interview" and mode != "interview"
                self.settings.local_runtime_prompt_seen = True
                coupling = self._activate_engine_selection(engine)
                self.settings.mode = mode
                self.settings.interview_enabled = mode == "interview"
                if self._persist_settings():
                    self._local_setup_state.update(
                        state="complete", stage="complete", component="", error=None
                    )
                else:
                    (
                        self.settings.local_runtime_prompt_seen,
                        self.settings.engine,
                        self.settings.mode,
                        self.settings.live_transcription,
                        self.settings.live_transcription_method,
                        self.settings.local_engine,
                    ) = previous
                    self.settings.interview_enabled = previous_interview
                    error = msg(
                        "error.localRuntimeUnexpected",
                        message="settings could not be saved",
                    )
                    self._local_setup_state.update(state="error", error=error)
            self._local_setup_thread = None
        if not error and not cancelled:
            settings_payload = {
                "mode": mode,
                "engine": engine,
                "local_engine": self.settings.local_engine,
                "model_values": model_values(engine),
                "model": self._current_model_for(engine),
                "native_model": self.settings.native_model,
            }
            settings_payload["interview_enabled"] = self.settings.interview_enabled
            settings_payload.update(coupling)
            self._put("settings", settings_payload)
            self._put("models_state", self._models_snapshot())
            self._publish_setup_interview(mode, left_interview)
        self._emit_local_setup(engine, mode)

    def _publish_setup_interview(self, mode: str, left_interview: bool) -> None:
        """Refresh the Interview side after a setup completion changed the mode."""
        if mode != "interview" and not left_interview:
            return
        self._interview_ensure()
        with self._interview_lock:
            self._interview_emit_session_locked()
        if left_interview:
            self._put("warn", msg("warn.interviewModeLeft"))

    def cancel_local_setup(self) -> dict:
        self._local_setup_cancel.set()
        return {"ok": True}

    def download_model(self, model_id: str) -> dict:
        # Recording/transcription still lock downloads; an analysis job does
        # not — the sidebar may pick an undownloaded model for the next pass
        # while a summary or Q&A finishes.
        if (not self._admit(Action.MODEL_DOWNLOAD).ok):
            return {"ok": False, "error": msg("error.modelsBusy")}
        info = model_manager.find_model(model_id)
        if info is None:
            return {"ok": False, "error": msg("error.modelNotFound", value=repr(model_id))}
        if info.kind == "pyannote" and not self._hf_key:
            return {"ok": False, "error": msg("error.modelNoToken")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": msg("error.modelDownloadRunning")}
            self._download_cancel = threading.Event()
            cancel = self._download_cancel
            self._download_gen += 1
            gen = self._download_gen
            self._download_state = {
                "model_id": model_id,
                "done_bytes": 0,
                "total_bytes": info.approx_bytes,
                "speed_bps": 0.0,
                "eta_seconds": 0.0,
                "state": "running",
                "error": None,
            }
            self._download_thread = threading.Thread(
                target=self._run_download,
                args=(model_id, cancel, gen),
                name="model-download",
                daemon=True,
            )
            self._download_thread.start()
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def _run_download(self, model_id: str, cancel: threading.Event, gen: int) -> None:
        started = time.monotonic()
        last_emit = [0.0]

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last_emit[0] < 0.25 and not (total and done >= total):
                return
            last_emit[0] = now
            elapsed = max(now - started, 0.001)
            speed = done / elapsed
            eta = (total - done) / speed if speed > 0 and total else 0.0
            with self._models_lock:
                if (
                    not self._download_state
                    or self._download_state["model_id"] != model_id
                    or gen != self._download_gen
                ):
                    return
                self._download_state.update(
                    {
                        "done_bytes": done,
                        "total_bytes": total or done,
                        "speed_bps": speed,
                        "eta_seconds": eta,
                    }
                )
                payload = dict(self._download_state)
            self._put("model_download", payload)

        error_payload: Optional[dict] = None
        cancelled = False
        try:
            model_manager.download_model(
                model_id,
                token=self._hf_key,
                cache=_models_cache(),
                progress=progress,
                cancel=cancel,
            )
        except model_manager.ModelError as exc:
            if exc.reason == "cancelled":
                cancelled = True
            else:
                error_payload = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("model download failed")
            error_payload = msg(
                "error.modelDownloadFailed", message=f"{type(exc).__name__}: {exc}"
            )
        with self._models_lock:
            stale = gen != self._download_gen
            if not stale and self._download_state and self._download_state["model_id"] == model_id:
                if error_payload is not None:
                    self._download_state["state"] = "error"
                    self._download_state["error"] = error_payload
                else:
                    self._download_state = None
        if not stale:
            self._put("models_state", self._models_snapshot())
            info = model_manager.find_model(model_id)
            if (
                error_payload is None
                and not cancelled
                and info is not None
                and info.kind == "whisper"
                and self.settings.engine == "local"
                and self.settings.whisper_model == info.size_id
            ):
                self._prewarm_local_engine(info.size_id)
        if cancelled:
            log.info("model download cancelled: %s", model_id)

    def cancel_model_download(self) -> dict:
        self._download_cancel.set()
        with self._models_lock:
            if self._download_state and self._download_state["state"] == "error":
                self._download_state = None
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def delete_model(self, model_id: str) -> dict:
        if (not self._admit(Action.MODEL_DELETE).ok):
            return {"ok": False, "error": msg("error.modelsBusy")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": msg("error.modelsBusy")}
            try:
                freed = model_manager.delete_model(
                    model_id,
                    active_whisper=self.settings.whisper_model,
                    cache=_models_cache(),
                    # The active Whisper size is only in use while the Local
                    # engine is selected; on Groq/Nemotron/native it is a
                    # plain asset on disk and deleting it is legitimate. The
                    # sidebar refuses to start a Local recording whose model
                    # is missing, so switching back stays honest.
                    allow_active=self.settings.engine != "local",
                )
            except model_manager.ModelError as exc:
                return {"ok": False, "error": _models_error_msg(exc)}
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def clear_all_models(self) -> dict:
        if (not self._admit(Action.MODEL_DELETE).ok):
            return {"ok": False, "error": msg("error.modelsBusy")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": msg("error.modelsBusy")}
            try:
                freed = model_manager.clear_all_models(cache=_models_cache())
            except model_manager.ModelError as exc:
                return {"ok": False, "error": _models_error_msg(exc)}
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def _local_engine_idle_at_startup(self) -> bool:
        """True when this configuration provably never uses the local engine.

        Call/Online + streaming live with a ready native setup and a
        post-Stop action that keeps the quick transcript runs entirely on the
        sidecar: no live chunks, no full-source pass. Loading gigabytes of
        WhisperX into VRAM at startup would only compete with the Vulkan
        sidecar for memory; a later explicit Improve loads the engine on
        demand through the same pool. Anything less certain (chunked live,
        ask/auto_improve, Room mode, missing streaming components) keeps the
        warm.
        """
        if self.settings.engine == "nemotron":
            # The Nemotron engine never runs WhisperX in this session; its
            # final is the native replay. Room mode falls back to Whisper,
            # but that path loads on demand exactly like a later Improve.
            return True
        if self.settings.mode not in ("call", "online"):
            return False
        if not self.settings.live_transcription:
            return False
        if self.settings.live_transcription_method != "streaming":
            return False
        if (
            resolve_post_stop_action(
                self.settings.post_stop_transcription,
                self.settings.live_transcription_method,
                engine=self.settings.engine,
            )
            != "keep_quick"
        ):
            return False
        try:
            # Cheap readiness probe: no SHA-256 model validation here — the
            # full validate_model hash runs at recording start instead.
            return bool(
                self._live_setup_snapshot(validate=False).get("ready")
            )
        except Exception:  # noqa: BLE001
            log.debug("live setup probe failed during prewarm check", exc_info=True)
            return False

    def _prewarm_at_startup(self) -> None:
        """Warm the active local model at app start — unless the current
        configuration provably never uses it (see
        ``_local_engine_idle_at_startup``). Explicit user actions
        (``set_model`` / downloads) still warm unconditionally: picking a
        model size is intent to use it.
        """
        if self._local_engine_idle_at_startup():
            return
        self._prewarm_local_engine(self.settings.whisper_model)

    def _prewarm_if_engine_needed_again(self, idle_before: bool) -> None:
        """Re-warm after a settings change exits the idle-at-startup config.

        Startup skipped the warm because the engine was provably unused; a
        later change (Keep Quick -> improve, streaming -> chunked, live off,
        mode -> Room) makes it needed again, and nothing else would warm it.
        """
        if idle_before and not self._local_engine_idle_at_startup():
            self._prewarm_local_engine(self.settings.whisper_model)

    def _prewarm_local_engine(self, size: str) -> None:
        """Spawn a daemon thread that loads the WhisperX engine for
        ``(local, size)`` into VRAM ahead of the first transcription call,
        so the first recording is hot instead of paying a 3-4 minute
        ``whisperx.load_model`` inside the post-stop worker while the UI
        shows nothing but a spinner. Skips when the model is not on disk
        (the start_recording gate catches that case with a clear error).
        Emits a ``models_state`` with a ``prewarming`` download entry so
        the RightSidebar can show a "Loading model into memory..." stage.
        """
        from transcribe.engine_pool import get_engine
        from transcribe.params import default_params

        if (
            runtime_manager.use_external_runtime()
            and not runtime_manager.validate_runtime()
        ):
            return

        def _warm():
            next_size = None
            try:
                engine = get_engine("local", size)
                engine._ensure_model(default_params(self.settings.language or "en"))
            except Exception:  # noqa: BLE001
                log.exception("model prewarm failed (%s)", size)
            finally:
                with self._models_lock:
                    if (
                        self._download_state
                        and self._download_state.get("state") == "prewarming"
                        and self._download_state.get("model_id") == f"whisper-{size}"
                    ):
                        self._download_state = None
                    self._prewarm_thread = None
                    current_size = self.settings.whisper_model
                    if (
                        self.settings.engine == "local"
                        and current_size != size
                        and model_manager.is_whisper_downloaded(
                            current_size, _models_cache()
                        )
                    ):
                        next_size = current_size
                self._put("models_state", self._models_snapshot())
                # A prewarm that ran through an engine switch lands in the pool
                # after the switch already released it; drop it here or the
                # memory the switch gave back comes straight back. Report the
                # drop like the switch does: the user was told the model was
                # unloaded, and the next local pass pays the cold load.
                if self.settings.engine != "local":
                    from transcribe.engine_pool import release_local_engines

                    if release_local_engines():
                        self._put("warn", msg("warn.localEngineReleased"))
                if next_size is not None:
                    self._prewarm_local_engine(next_size)

        with self._models_lock:
            if self.settings.engine != "local":
                return
            if not model_manager.is_whisper_downloaded(size, _models_cache()):
                return
            if getattr(self, "_prewarm_thread", None) is not None:
                return
            download_thread = self._download_thread
            if (
                download_thread is not None
                and download_thread.is_alive()
                and download_thread is not threading.current_thread()
            ):
                return
            self._download_state = {
                "model_id": f"whisper-{size}",
                "state": "prewarming",
                "done_bytes": 0,
                "total_bytes": 0,
                "speed_bps": 0.0,
                "eta_seconds": 0.0,
                "error": None,
            }
            thread = threading.Thread(
                target=_warm, name="model-prewarm", daemon=True,
            )
            self._prewarm_thread = thread
        self._put("models_state", self._models_snapshot())
        thread.start()

    def _check_required_models_ready(
        self,
        engine_key: Optional[str] = None,
        mode_key: Optional[str] = None,
        with_diarization: bool = True,
        engine_model: Optional[str] = None,
        validate_live: bool = True,
    ) -> Optional[dict]:
        """Return a localized error when the selected flow lacks a model.

        Replaces the old ``_ensure_local_model`` silent-auto-download
        contract. A missing model is surfaced as a clear error so the frontend
        can offer an explicit download confirmation; Room mode may instead
        guide the user to Local models when pyannote or credentials are needed.
        Downloads never hide behind recording or transcription progress.

        ``with_diarization=False`` (used by the imported-audio flow) relaxes the
        Room-only checks: a single imported file transcribes as plain text on
        any engine/device, so neither the GPU device nor a downloaded pyannote
        model is required for it. The Whisper model (Local engine) and the
        external runtime are still checked.

        ``engine_model`` is the pass's effective model when it differs from the
        persisted selection (the one-off Improve override), so a downloaded
        override is not refused because the remembered selection is not
        downloaded (the native ``native_model`` or the local Whisper size).

        ``validate_live=False`` checks the Nemotron model by presence only
        (no SHA-256), for the readiness probe the record disc shows.
        """
        engine_key = engine_key or self.settings.engine
        mode_key = mode_key or self.settings.mode
        if (
            with_diarization
            and mode_key in ("room", "online")
            and self._room_blocked_by_device()
        ):
            return msg("error.roomNeedsGpu")
        # Same scoping as get_local_setup_plan: nemotron needs the Torch
        # runtime only in Room (its Whisper-pipeline fallback). The
        # Call/Online final is the native replay, which never touches the
        # Torch runtime; a later Improve pass validates its own path.
        needs_torch_runtime = engine_key == "local" or mode_key in ("room", "online")
        if engine_key == "nemotron":
            needs_torch_runtime = mode_key == "room"
        if engine_key == "native":
            needs_torch_runtime = with_diarization and mode_key in ("room", "online")
        if (
            runtime_manager.use_external_runtime()
            and needs_torch_runtime
            and not runtime_manager.validate_runtime()
        ):
            return msg("error.localRuntimeNotInstalled")
        if engine_key == "nemotron":
            if mode_key == "room":
                engine_key = "local"  # Room falls back to the Whisper pipeline
            else:
                setup = self._live_setup_snapshot(validate=validate_live)
                if not setup["ready"]:
                    return msg("error.liveStreamingNotReady")
                return None
        if engine_key == "native":
            from live_model_manager import is_downloaded
            from live_runtime_manager import supports_offline

            selected_model = engine_model or self.settings.native_model
            if not supports_offline() or not is_downloaded(selected_model):
                return msg("error.liveStreamingNotReady")
            if (
                with_diarization
                and mode_key in ("room", "online")
                and not model_manager.is_pyannote_downloaded(_models_cache())
            ):
                info = model_manager.find_model("pyannote-3.1")
                name = info.name if info is not None else "pyannote 3.1"
                return msg("error.localModelNotDownloaded", name=name)
            return None
        if engine_key == "local":
            size = engine_model or self.settings.whisper_model
            if not model_manager.is_whisper_downloaded(size, _models_cache()):
                info = model_manager.find_model(f"whisper-{size}")
                name = info.name if info is not None else size
                return msg("error.localModelNotDownloaded", name=name)
        if (
            with_diarization
            and mode_key in ("room", "online")
            and not model_manager.is_pyannote_downloaded(_models_cache())
        ):
            info = model_manager.find_model("pyannote-3.1")
            name = info.name if info is not None else "pyannote 3.1"
            return msg("error.localModelNotDownloaded", name=name)
        return None

