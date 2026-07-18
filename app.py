"""Me/Them Recorder — application entry point.

The GUI is a web frontend (Vite + Svelte) hosted in pywebview; see gui/.
"""
from __future__ import annotations

import os
import sys


def main() -> None:
    from logger import setup
    setup()
    from storage import migrate_legacy_state
    migrate_legacy_state()
    from credentials import load_tokens
    load_tokens()
    from gui.host import run
    dev = os.environ.get("ME_THEM_DEV") == "1"
    run(dev=dev)


def release_smoke_test() -> int:
    """Verify that a frozen release contains its critical runtime pieces."""
    sys.settrace(None)
    import importlib
    import traceback

    from config import DATA_DIR, RESOURCE_DIR

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    progress_path = DATA_DIR / "release-smoke-progress.txt"

    def progress(message: str) -> None:
        with progress_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    progress("START")

    required_files = (
        RESOURCE_DIR / "frontend" / "dist" / "index.html",
        RESOURCE_DIR / "frontend" / "src" / "assets" / "logo.ico",
    )
    if any(not path.is_file() for path in required_files):
        progress("FAIL resources")
        return 2
    modules = (
        "webview",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "torch",
        "torchaudio",
        "ctranslate2",
        "whisperx",
        "pyannote.audio",
        "speechbrain",
        "pyaudiowpatch",
        "sounddevice",
        "soundfile",
    )
    try:
        for name in modules:
            progress(f"IMPORT {name}")
            importlib.import_module(name)
            progress(f"OK {name}")
    except Exception:  # noqa: BLE001 - the build needs the complete traceback
        (DATA_DIR / "release-smoke-error.txt").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        progress("FAIL import")
        return 3
    progress("COMPLETE")
    return 0


if __name__ == "__main__":
    if "--release-smoke-test" in sys.argv:
        # Importing pythonnet/WinForms can leave managed helper threads alive.
        # This mode is build-only, so terminate with the verified code instead
        # of letting those threads turn a successful smoke test into a hang.
        os._exit(release_smoke_test())
    main()
