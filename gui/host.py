"""pywebview host: build the window and start the event loop."""
from __future__ import annotations

import os

import webview

from config import APP_VERSION
from gui.web_api import WebApi
from settings import load

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(os.path.dirname(HERE), "frontend", "dist", "index.html")


def run(dev: bool = False) -> None:
    settings = load()
    api = WebApi(settings)
    if dev:
        url = os.environ.get("VITE_DEV_URL", "http://localhost:5173")
    else:
        url = DIST if os.path.exists(DIST) else "http://localhost:5173"
    window = webview.create_window(
        f"Me/Them Recorder {APP_VERSION}",
        url=url,
        js_api=api,
        width=1100,
        height=760,
        min_size=(900, 640),
        frameless=True,
        easy_drag=False,
        text_select=True,
    )
    window.events.closed += api.prepare_close
    webview.start()
