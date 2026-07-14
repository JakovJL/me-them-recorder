"""Me/Them Recorder — application entry point.

The GUI is a web frontend (Vite + Svelte) hosted in pywebview; see gui/.
"""
from __future__ import annotations

import os

from logger import setup


def main() -> None:
    setup()
    from credentials import load_tokens
    load_tokens()
    from gui.host import run
    dev = os.environ.get("ME_THEM_DEV") == "1"
    run(dev=dev)


if __name__ == "__main__":
    main()
