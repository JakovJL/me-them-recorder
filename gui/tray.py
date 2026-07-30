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

    def bind_window(self, window) -> None:
        self._window = window

    @property
    def available(self) -> bool:
        return self._icon is not None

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
                icon.run_detached()
                self._icon = icon
                log.info("System tray icon started")
                return True
            except Exception:  # noqa: BLE001
                self._icon = None
                log.exception("Could not start system tray icon")
                return False

    def hide_to_tray(self) -> None:
        """Hide the app when the tray is ready; otherwise close safely."""
        if self.available and self._window is not None:
            try:
                self._window.hide()
                return
            except Exception:  # noqa: BLE001
                log.exception("Could not hide application window")
        self.exit_application()

    def on_window_closing(self) -> Optional[bool]:
        """Cancel native close requests and hide while the tray is available."""
        if self._exit_requested:
            return None
        if self.available and self._window is not None:
            try:
                self._window.hide()
                return False
            except Exception:  # noqa: BLE001
                log.exception("Could not hide application window on close")
        self._api.prepare_close()
        return None

    def _show_from_tray(self, _icon=None, _item=None) -> None:
        if self._window is None:
            return
        try:
            self._window.show()
            self._window.restore()
        except Exception:  # noqa: BLE001
            log.exception("Could not restore application window")

    def _exit_from_tray(self, _icon=None, _item=None) -> None:
        self.exit_application()

    def exit_application(self) -> None:
        """Perform the existing safe shutdown, then destroy the real window."""
        if self._exit_requested:
            return
        self._exit_requested = True
        self._api.prepare_close()
        self.stop()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:  # noqa: BLE001
                log.exception("Could not destroy application window")

    def stop(self) -> None:
        with self._lock:
            icon = self._icon
            self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                log.exception("Could not stop system tray icon")
