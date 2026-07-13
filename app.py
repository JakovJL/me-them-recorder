"""Me/Them Recorder — application entry point.

Stage 0 ships only a placeholder window so the package is importable and
runnable end-to-end. Real controls (Start/Stop/Pause, device pickers, mode
and engine selectors) are added in Stage 1 onward.
"""
from __future__ import annotations

import logging

from config import APP_DIR, ENGINES, MODES
from logger import setup
from settings import load

log = logging.getLogger(__name__)


def main() -> None:
    setup()
    settings = load()
    log.info("app starting; dir=%s", APP_DIR)
    log.info("settings: mode=%s engine=%s language=%s",
             settings.mode, settings.engine, settings.language)

    # Lazy import: customtkinter is a heavy dependency and the import can
    # fail in headless environments (e.g. CI). Importing here keeps the
    # module importable for tests even if ctk isn't installed yet.
    try:
        import customtkinter as ctk
    except ImportError as exc:  # pragma: no cover - environment guard
        raise SystemExit(
            "customtkinter не установлен. Установите зависимости: "
            "pip install -r requirements.txt"
        ) from exc

    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")

    root = ctk.CTk()
    root.title("Me/Them Recorder")
    root.geometry("520x320")
    root.minsize(420, 280)

    title = ctk.CTkLabel(root, text="🎙️  Me/Them Recorder", font=ctk.CTkFont(size=22, weight="bold"))
    title.pack(pady=(40, 8))

    subtitle = ctk.CTkLabel(root, text="Этап 0: скаффолд. GUI появится в Этапе 1.")
    subtitle.pack(pady=4)

    modes_txt = "  •  ".join(m.label for m in MODES)
    engines_txt = "  •  ".join(e.label for e in ENGINES)
    ctk.CTkLabel(root, text=modes_txt, wraplength=480).pack(pady=(16, 2))
    ctk.CTkLabel(root, text=engines_txt, wraplength=480).pack(pady=2)

    root.mainloop()


if __name__ == "__main__":
    main()
