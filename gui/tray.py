"""Windows system-tray integration for the pywebview host."""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from gui.web_api import WebApi


log = logging.getLogger(__name__)


class TrayController:
    """Keep a hidden pywebview window reachable from the Windows tray."""

    def __init__(self, api: WebApi, title: str, icon_path: Path) -> None:
        self._api = api
        self._title = title
        self._icon_path = icon_path
        self._window = None
        self._icon = None
        self._open_label = title
        self._exit_label = ""
        self._lock = threading.Lock()
        self._exit_requested = False
        self._hidden = False
        # Meet auto-record pause switch; shown only while the feature is on.
        self._meet_label = ""
        self._meet_visible = lambda: False
        self._meet_checked = lambda: False
        self._meet_toggle = lambda: None
        # One-time "keeps running in the tray" notice (frontend-localized).
        self._hide_hint = ("", "")

    def bind_window(self, window) -> None:
        self._window = window

    def update_tooltip(self, text: str) -> None:
        """Update the tray icon tooltip text when the recording state changes."""
        with self._lock:
            icon = self._icon
        if icon is None:
            return
        try:
            icon.title = str(text or self._title)
            icon.update_menu()
        except Exception:  # noqa: BLE001
            log.debug("Could not update system tray tooltip", exc_info=True)

    def set_meet_item(self, label: str, *, visible, checked, toggle) -> None:
        """Localize and wire the Meet auto-record pause switch."""
        with self._lock:
            self._meet_label = str(label or "")
            self._meet_visible = visible
            self._meet_checked = checked
            self._meet_toggle = toggle
        self.refresh_menu()

    def set_hide_hint(self, title: str, message: str) -> None:
        """Localize the notice shown the first time x hides the window."""
        with self._lock:
            self._hide_hint = (str(title or "").strip(), str(message or "").strip())

    def show_hide_hint(self) -> bool:
        """Show the hide-to-tray notice; False when it could not be shown."""
        with self._lock:
            title, message = self._hide_hint
        if not title or not message:
            return False
        return self.notify(title[:63], message[:255])

    def _after_hide(self) -> None:
        hook = getattr(self._api, "_on_hidden_to_tray", None)
        if callable(hook):
            try:
                hook()
            except Exception:  # noqa: BLE001 - a notice must never block hiding
                log.exception("Could not finish hiding to the tray")

    def notify(self, title: str, message: str) -> bool:
        """Show a Windows notification from the tray icon (balloon/toast)."""
        with self._lock:
            icon = self._icon
        if icon is None or not getattr(icon, "HAS_NOTIFICATION", False):
            return False
        try:
            icon.notify(str(message or ""), str(title or "") or None)
            return True
        except Exception:  # noqa: BLE001
            log.debug("Could not show a tray notification", exc_info=True)
            return False

    def refresh_menu(self) -> None:
        with self._lock:
            icon = self._icon
        if icon is None:
            return
        try:
            icon.update_menu()
        except Exception:  # noqa: BLE001
            log.debug("Could not refresh the tray menu", exc_info=True)

    def _meet_item_visible(self) -> bool:
        try:
            return bool(self._meet_label) and bool(self._meet_visible())
        except Exception:  # noqa: BLE001
            return False

    def _meet_item_checked(self) -> bool:
        try:
            return bool(self._meet_checked())
        except Exception:  # noqa: BLE001
            return False

    def _toggle_meet_from_tray(self, _icon=None, _item=None) -> None:
        try:
            self._meet_toggle()
        except Exception:  # noqa: BLE001
            log.exception("Could not toggle Meet auto-record from the tray")
        self.refresh_menu()

    @property
    def available(self) -> bool:
        return self._icon is not None

    @property
    def hidden(self) -> bool:
        return self._hidden

    def set_hidden(self, hidden: bool) -> bool:
        with self._lock:
            if self._icon is not None:
                try:
                    self._icon.visible = not hidden
                except Exception:
                    log.warning("Could not change tray visibility", exc_info=True)
                    return False
            self._hidden = bool(hidden)
            return True

    def configure(self, open_label: str, exit_label: str) -> bool:
        """Create the tray icon on first use and refresh localized menu text."""
        if os.name != "nt":
            return False
        open_label = str(open_label or "").strip()
        exit_label = str(exit_label or "").strip()
        if not open_label or not exit_label:
            return False

        with self._lock:
            self._open_label = open_label
            self._exit_label = exit_label
            if self._icon is not None:
                self._icon.update_menu()
                return True

            try:
                import pystray
                from PIL import Image

                with Image.open(self._icon_path) as source:
                    image = source.copy()
                menu = pystray.Menu(
                    pystray.MenuItem(
                        lambda _item: self._open_label,
                        self._show_from_tray,
                        default=True,
                    ),
                    pystray.MenuItem(
                        lambda _item: self._meet_label,
                        self._toggle_meet_from_tray,
                        checked=lambda _item: self._meet_item_checked(),
                        visible=lambda _item: self._meet_item_visible(),
                    ),
                    pystray.MenuItem(
                        lambda _item: self._exit_label,
                        self._exit_from_tray,
                    ),
                )
                icon = pystray.Icon(
                    "me_them_recorder",
                    image,
                    self._title,
                    menu,
                )
                icon.run_detached(setup=lambda started: setattr(started, "visible", not self._hidden))
                self._icon = icon
                log.info("System tray icon started")
                return True
            except Exception:  # noqa: BLE001
                self._icon = None
                log.exception("Could not start system tray icon")
                return False

    def hide_to_tray(self) -> None:
        """Hide the app when the tray is ready; otherwise close safely."""
        if getattr(self._api, "_ghost_hide", lambda: False)():
            return
        if self.available and self._window is not None:
            try:
                self._window.hide()
            except Exception:  # noqa: BLE001
                log.exception("Could not hide application window")
            else:
                self._after_hide()
                return
        self.exit_application()

    def on_window_closing(self) -> Optional[bool]:
        """Cancel native close requests and hide while the tray is available."""
        if self._exit_requested:
            return None
        if getattr(self._api, "_ghost_hide", lambda: False)():
            return False
        if self.available and self._window is not None:
            try:
                self._window.hide()
            except Exception:  # noqa: BLE001
                log.exception("Could not hide application window on close")
            else:
                self._after_hide()
                return False
        if getattr(self._api, "analysis_in_flight", lambda: False)():
            # No tray to keep the app alive: this close would exit and kill the
            # in-flight summary. Cancel the close and let the exit-confirm dialog
            # (wait-and-save or exit-anyway) drive the shutdown.
            self._api.notify_exit_confirm()
            return False
        try:
            allowed = self._api.prepare_close(force=True)
        except TypeError:
            # Keep compatibility with lightweight bridge doubles and older
            # hosts that expose the original no-argument shutdown method.
            allowed = self._api.prepare_close()
        if allowed is False:
            return False
        return None

    def restore_window(self) -> None:
        """Public surface for non-tray callers (the single-instance guard)."""
        self._show_from_tray()

    def _show_from_tray(self, _icon=None, _item=None) -> None:
        if getattr(self._api, "_ghost_restore", lambda: False)():
            return
        if self._window is None:
            return
        try:
            self._window.show()
            self._window.restore()
        except Exception:  # noqa: BLE001
            log.exception("Could not restore application window")
            return
        shown = getattr(self._api, "_on_window_shown", None)
        if callable(shown):
            shown()

    def _exit_from_tray(self, _icon=None, _item=None) -> None:
        self.exit_application()

    def _confirm_exit(self) -> None:
        """Show the window and ask whether to wait for the in-flight summary."""
        self._show_from_tray()
        self._api.notify_exit_confirm()

    def exit_application(self, force: bool = False) -> Optional[bool]:
        """Perform the existing safe shutdown, then destroy the real window.

        When an analysis is still generating, a non-forced exit first asks the
        user (via the frontend exit-confirm dialog) whether to wait for it to be
        saved; ``force=True`` skips that prompt (used by the dialog's own
        wait-and-save / exit-anyway choices).
        """
        if self._exit_requested:
            return
        if not force and getattr(self._api, "analysis_in_flight", lambda: False)():
            self._confirm_exit()
            return
        self._exit_requested = True
        try:
            allowed = self._api.prepare_close(force=True)
        except TypeError:
            # Keep compatibility with lightweight bridge doubles and older
            # hosts that expose the original no-argument shutdown method.
            allowed = self._api.prepare_close()
        if allowed is False:
            self._exit_requested = False
            self._show_from_tray()
            return False
        self.stop()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:  # noqa: BLE001
                log.exception("Could not destroy application window")
        return True

    def stop(self) -> None:
        with self._lock:
            icon = self._icon
            self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                log.exception("Could not stop system tray icon")
