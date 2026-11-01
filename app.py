"""Me/Them Recorder — application entry point.

The GUI is a web frontend (Vite + Svelte) hosted in pywebview; see gui/.
"""
from __future__ import annotations

import os
import sys


def forward_legacy_launcher() -> bool:
    """Keep old installed shortcuts working without a second GUI process.

    The bundle ships an identical legacy-named PE for existing shortcuts.
    Forward before importing settings, credentials or the GUI, preserving the
    inherited environment, working directory and exact argument boundaries.
    """
    if not getattr(sys, "frozen", False):
        return False
    from pathlib import Path

    executable = Path(sys.executable).resolve()
    if executable.name.casefold() != "methemrecorder.exe":
        return False
    target = executable.with_name("MeThem.exe")
    if not target.is_file():
        raise FileNotFoundError(f"The application executable is missing: {target}")
    import subprocess

    child = subprocess.Popen([str(target), *sys.argv[1:]], close_fds=True)
    if "--release-smoke-test" in sys.argv[1:]:
        # Build callers need the real child's result/COMPLETE marker rather
        # than a successful spawn. Bound the wait below the pipeline's 300 s.
        try:
            raise SystemExit(child.wait(timeout=285))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
            raise SystemExit(1)
    return True


def log_startup_banner() -> None:
    """First line of a session in logs/app.log: which build wrote the rest."""
    import logging
    import platform

    from config import APP_VERSION

    logging.getLogger("app").info(
        "Me/Them Recorder %s starting (%s, %s)",
        APP_VERSION,
        "installed build" if getattr(sys, "frozen", False) else "from source",
        platform.platform(),
    )


def main() -> None:
    from logger import setup
    setup()
    log_startup_banner()
    # VPN clients often configure WinINET (Internet Options) rather than
    # proxy environment variables; Python ignores that path when NO_PROXY is
    # set, so mirror the system proxy into the environment before any cloud
    # client (Groq SDK, urllib, httpx) is created.
    from system_proxy import apply_system_proxy
    apply_system_proxy()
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
        "pystray",
        "webview",
        "webview.platforms.qt",
        "gui.qt_window",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "pyaudiowpatch",
        "sounddevice",
        "soundfile",
        "zstandard",
    )
    try:
        for name in modules:
            progress(f"IMPORT {name}")
            importlib.import_module(name)
            progress(f"OK {name}")
        # Exercise the exact standalone post-stop codec path. Live
        # transcription consumes in-memory arrays, so import-only smoke tests
        # could miss a packaged app that records successfully but then fails
        # because a source codec is missing or a decoder tries to launch a
        # non-bundled ffmpeg executable.
        progress("CHECK local audio codecs")
        import numpy as np
        import soundfile as sf

        from audio.io import load_audio_mono

        probe_paths = (
            (DATA_DIR / "release-smoke-audio.wav", "WAV", "PCM_16"),
            (DATA_DIR / "release-smoke-audio.flac", "FLAC", "PCM_16"),
            (DATA_DIR / "release-smoke-audio.opus", "OGG", "OPUS"),
        )
        try:
            for probe_path, container, subtype in probe_paths:
                sf.write(
                    probe_path,
                    np.linspace(-0.25, 0.25, 4_800, dtype=np.float32),
                    48_000,
                    format=container,
                    subtype=subtype,
                )
                decoded = load_audio_mono(probe_path)
                if (
                    decoded.dtype != np.float32
                    or decoded.ndim != 1
                    or len(decoded) != 1_600
                ):
                    raise RuntimeError(
                        "unexpected audio decode result: "
                        f"{probe_path.suffix} {decoded.dtype}, "
                        f"shape={decoded.shape}"
                    )
        finally:
            for probe_path, _, _ in probe_paths:
                probe_path.unlink(missing_ok=True)
        progress("OK local audio codecs")
    except Exception:  # noqa: BLE001 - the build needs the complete traceback
        (DATA_DIR / "release-smoke-error.txt").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        progress("FAIL runtime")
        return 3
    progress("COMPLETE")
    return 0


if __name__ == "__main__":
    if forward_legacy_launcher():
        raise SystemExit(0)
    if "--release-smoke-test" in sys.argv:
        # Importing pythonnet/WinForms can leave managed helper threads alive.
        # This mode is build-only, so terminate with the verified code instead
        # of letting those threads turn a successful smoke test into a hang.
        os._exit(release_smoke_test())
    main()
