"""Updates domain of the WebApi bridge: GitHub Releases check/download/install.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``UpdatesMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import copy
import logging
import os
import subprocess
import threading
import time

import updater
import webview

from config import APP_VERSION

from gui.webapi.admission import Action
from gui.webapi._common import msg

log = logging.getLogger(__name__)


class UpdatesMixin:
    """Application updates: check, download, cancel, and install."""

    def _update_snapshot(self) -> dict:
        if not hasattr(self, "_update_state_lock"):
            return {
                "state": "unsupported",
                "current_version": APP_VERSION,
                "available_version": "",
                "notes": "",
                "published_at": "",
                "release_url": "",
                "size": 0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "error": None,
                "installing": False,
            }
        with self._update_state_lock:
            return copy.deepcopy(self._update_state)

    def _set_update_state(self, state: str, *, emit: bool = True, **changes) -> None:
        with self._update_state_lock:
            self._update_state.update(changes)
            self._update_state["state"] = state
            payload = copy.deepcopy(self._update_state)
        if emit:
            self._put("update", payload)

    def _update_error(self, exc: Exception) -> dict:
        key = getattr(exc, "message_key", "error.updateUnexpected")
        detail = getattr(exc, "detail", "") or str(exc)
        return msg(key, message=detail)

    def _claim_update_job(self) -> bool:
        with self._update_job_lock:
            if self._update_job_running:
                return False
            self._update_job_running = True
            return True

    def _release_update_job(self) -> None:
        with self._update_job_lock:
            self._update_job_running = False

    def _start_update_check(self, *, manual: bool) -> bool:
        if not updater.updates_supported() or not self._claim_update_job():
            return False
        self._set_update_state(
            "checking",
            error=None,
            installing=False,
            downloaded_bytes=0,
        )

        def worker() -> None:
            try:
                release = updater.fetch_latest_release(APP_VERSION)
                # Only an up-to-date result claims the 24-hour throttle: a
                # found update must re-offer on every launch until it is
                # installed, so one missed toast cannot hide it for a day.
                if release is None:
                    self.settings.last_update_check_at = time.time()
                    self._persist_settings()
                self._update_info = release
                self._update_path = None
                log.info(
                    "update check (%s): %s",
                    "manual" if manual else "automatic",
                    f"found {release.version}" if release else "up to date",
                )
                if release is None:
                    self._set_update_state(
                        "up_to_date",
                        available_version="",
                        notes="",
                        published_at="",
                        release_url="",
                        size=0,
                        downloaded_bytes=0,
                        total_bytes=0,
                        error=None,
                    )
                    return
                payload = release.public_payload()
                candidate = updater.UPDATES_DIR / release.filename
                if updater.verify_download(candidate, release):
                    self._update_path = candidate
                    self._set_update_state(
                        "ready",
                        **payload,
                        downloaded_bytes=release.size,
                        error=None,
                    )
                else:
                    self._set_update_state(
                        "available", **payload, downloaded_bytes=0, error=None
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "update check failed (%s): %s",
                    "manual" if manual else "automatic",
                    exc,
                )
                if manual:
                    self._set_update_state("error", error=self._update_error(exc))
                else:
                    # Return the UI to idle without surfacing an automatic
                    # network failure as an error/toast.
                    self._set_update_state("idle", error=None)
            finally:
                self._release_update_job()

        self._update_thread = threading.Thread(
            target=worker, name="update-check", daemon=True
        )
        self._update_thread.start()
        return True

    def check_for_updates(self) -> dict:
        if not updater.updates_supported():
            return {"ok": False, "error": msg("error.updateUnsupported")}
        if not self._start_update_check(manual=True):
            return {"ok": False, "error": msg("error.updateAlreadyRunning")}
        return {"ok": True}

    def set_automatic_update_checks(self, enabled: bool) -> dict:
        if not isinstance(enabled, bool):
            return {"ok": False, "error": msg("error.updateInvalidSetting")}
        self.settings.automatic_update_checks = enabled
        self._persist_settings()
        self._put("settings", {"automatic_update_checks": enabled})
        return {"ok": True, "enabled": enabled}

    def download_update(self) -> dict:
        release = self._update_info
        if release is None:
            return {"ok": False, "error": msg("error.updateNotAvailable")}
        if not self._claim_update_job():
            return {"ok": False, "error": msg("error.updateAlreadyRunning")}
        self._update_cancel = threading.Event()
        payload = release.public_payload()
        self._set_update_state(
            "downloading", **payload, downloaded_bytes=0, error=None
        )

        def worker() -> None:
            last_emit = 0.0

            def progress(done: int, total: int) -> None:
                nonlocal last_emit
                now = time.monotonic()
                if done != total and now - last_emit < 0.25:
                    return
                last_emit = now
                self._set_update_state(
                    "downloading",
                    downloaded_bytes=done,
                    total_bytes=total,
                    error=None,
                )

            try:
                path = updater.download_release(
                    release, self._update_cancel, progress=progress
                )
                self._update_path = path
                self._set_update_state(
                    "ready",
                    **payload,
                    downloaded_bytes=release.size,
                    error=None,
                )
            except updater.DownloadCancelled:
                self._set_update_state(
                    "available", **payload, downloaded_bytes=0, error=None
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("update download failed: %s", exc)
                self._set_update_state(
                    "error", **payload, error=self._update_error(exc)
                )
            finally:
                self._release_update_job()

        self._update_thread = threading.Thread(
            target=worker, name="update-download", daemon=True
        )
        self._update_thread.start()
        return {"ok": True}

    def cancel_update_download(self) -> dict:
        if self._update_snapshot()["state"] != "downloading":
            return {"ok": False, "error": msg("error.updateNotDownloading")}
        self._update_cancel.set()
        return {"ok": True}

    def install_update(self) -> dict:
        release = self._update_info
        path = self._update_path
        if release is None or path is None:
            return {"ok": False, "error": msg("error.updateNotDownloaded")}
        if (not self._admit(Action.INSTALL_UPDATE).ok):
            return {"ok": False, "error": msg("error.updateBusy")}
        if not self._claim_update_job():
            return {"ok": False, "error": msg("error.updateAlreadyRunning")}
        self._set_update_state("ready", installing=True, error=None)

        def worker() -> None:
            try:
                if not updater.verify_download(path, release):
                    raise updater.UpdateError("error.updateChecksumMismatch")
                # Hand the Setup launch to a detached waiter that first waits
                # for this process to exit, so Windows has released the lock
                # on MeThemRecorder.exe before Inno Setup tries to replace it.
                # The PID is captured here, before any shutdown begins, so the
                # waiter observes the real lifetime of the running app.
                app_pid = os.getpid()
                cmd = updater.build_update_launcher(path, app_pid)
                # DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP + CREATE_BREAKAWAY_FROM_JOB
                # keep the waiter alive after this process exits even when the
                # app was launched from a job/shortcut that would otherwise pull
                # children down with it.
                creationflags = 0x00000008 | 0x00000200 | 0x01000000
                subprocess.Popen(
                    cmd,
                    cwd=str(path.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=creationflags,
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("could not launch update installer")
                self._set_update_state(
                    "error", installing=False, error=self._update_error(exc)
                )
                self._release_update_job()
                return
            self._release_update_job()
            # Full shutdown: stop the tray + hotkeys, persist settings, destroy
            # the window, and exit the event loop so the process dies promptly
            # and the detached waiter can proceed to the Setup.
            try:
                self._finish_exit()
            except Exception:  # noqa: BLE001
                log.exception("exit after update launch failed")
                # Fall back to destroying the window so the process still dies
                # and the detached Setup can run.
                try:
                    webview.windows[0].destroy()
                except Exception:  # noqa: BLE001
                    log.exception("window destroy after update launch failed")

        self._update_thread = threading.Thread(
            target=worker, name="update-install", daemon=True
        )
        self._update_thread.start()
        return {"ok": True}

