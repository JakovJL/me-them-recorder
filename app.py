"""Me/Them Recorder — application entry point and GUI (Stage 1).

Stage 1 scope: device selection, mode (Call / Room), Start / Stop / Pause,
live timer, and autosave of WAV files on close-during-record (plan items
1, 2, 12, 15). Transcription wiring comes in Stage 2.
"""
from __future__ import annotations

import copy
import logging
import queue
import threading
import time
import tkinter as tk
import tkinter.messagebox as messagebox
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config import APP_DIR, ENGINES, MODES, RECORDINGS_DIR
from logger import setup
from settings import Settings, load, save

log = logging.getLogger(__name__)


@dataclass
class DeviceChoice:
    """A GUI-side pairing of a label string to a backing DeviceInfo."""

    label: str
    info: Optional[object]  # audio.devices.DeviceInfo, loosely typed to avoid import cycle


class App:
    POLL_MS = 200  # how often the main thread drains state for the UI

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.session = None           # audio.capture.RecordingSession once recording
        self._timer_id = None
        self._closing = False
        # Background transcription plumbing. The worker posts events here;
        # the UI drains them on the main thread via root.after (plan p.11).
        self._events: queue.Queue = queue.Queue()
        self._transcribe_thread: Optional[threading.Thread] = None
        self._last_wavs: dict[str, Path] = {}  # label -> path from last stop
        self._last_segments: list = []          # last transcription result (me/them)
        self._last_segments_raw: list = []      # raw pyannote labels, for remap
        self._last_stem: str = ""               # last recording stem (for output)
        self._last_mode: str = "call"           # "call" | "room"
        # Always define device collections, even when backend enumeration
        # fails.  Event handlers and window shutdown must remain usable in
        # that degraded state.
        self._input_choices: list[DeviceChoice] = []
        self._loopback_choices: list[DeviceChoice] = []
        # Monotonic generation token. The worker captures the value at start
        # and checks it before posting events, so a superseded run (user
        # started a new transcription) can't leak stale progress/results.
        # Guarded by _gen_lock so the check-then-put is atomic across threads.
        self._gen = 0
        self._gen_lock = threading.Lock()

        import customtkinter as ctk
        self.ctk = ctk

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title("Me/Them Recorder")
        self.root.geometry("760x820")
        self.root.minsize(640, 680)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._populate_devices()
        self._restore_last_recording()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        ctk = self.ctk
        root = self.root

        title = ctk.CTkLabel(root, text="🎙️  Me/Them Recorder",
                             font=ctk.CTkFont(size=24, weight="bold"))
        title.pack(pady=(18, 4))

        # --- Mode + engine frame ---
        cfg = ctk.CTkFrame(root, fg_color="transparent")
        cfg.pack(fill="x", padx=24, pady=(8, 4))

        ctk.CTkLabel(cfg, text="Режим:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.mode_var = ctk.StringVar(value=_mode_label(self.settings.mode))
        self.mode_menu = ctk.CTkOptionMenu(
            cfg, values=[m.label for m in MODES], variable=self.mode_var,
            command=self._on_mode_change, width=260,
        )
        self.mode_menu.grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(cfg, text="Движок:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        self.engine_var = ctk.StringVar(value=_engine_label(self.settings.engine))
        self.engine_menu = ctk.CTkOptionMenu(
            cfg, values=[e.label for e in ENGINES], variable=self.engine_var,
            command=self._on_engine_change, width=260,
        )
        self.engine_menu.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self._active_engine_key = self.settings.engine
        model_values = _model_values(self.settings.engine)
        initial_model = (
            self.settings.groq_model if self.settings.engine == "groq"
            else self.settings.whisper_model
        )
        if initial_model not in model_values:
            initial_model = model_values[0]
        ctk.CTkLabel(cfg, text="Модель:").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=(8, 0),
        )
        self.model_var = ctk.StringVar(value=initial_model)
        self.model_menu = ctk.CTkOptionMenu(
            cfg, values=model_values, variable=self.model_var, width=260,
        )
        self.model_menu.grid(row=2, column=1, sticky="w", pady=(8, 0))

        # --- Cloud credentials (stored in the git-ignored .env) ---
        from credentials import current_tokens
        tokens = current_tokens()
        auth = ctk.CTkFrame(root, fg_color="transparent")
        auth.pack(fill="x", padx=24, pady=(8, 2))
        ctk.CTkLabel(auth, text="Groq API key:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.groq_key_var = ctk.StringVar(value=tokens["GROQ_API_KEY"])
        self.groq_key_entry = ctk.CTkEntry(
            auth, textvariable=self.groq_key_var, show="•", width=340,
            placeholder_text="gsk_…",
        )
        self.groq_key_entry.grid(row=0, column=1, sticky="ew")
        self._enable_entry_paste(self.groq_key_entry)
        ctk.CTkLabel(auth, text="HF token:").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 0),
        )
        self.hf_token_var = ctk.StringVar(value=tokens["HF_TOKEN"])
        self.hf_token_entry = ctk.CTkEntry(
            auth, textvariable=self.hf_token_var, show="•", width=340,
            placeholder_text="hf_… (для диаризации)",
        )
        self.hf_token_entry.grid(row=1, column=1, sticky="ew", pady=(6, 0))
        self._enable_entry_paste(self.hf_token_entry)
        self.show_tokens_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            auth, text="Показать", variable=self.show_tokens_var,
            command=self._toggle_token_visibility, width=90,
        ).grid(row=0, column=2, sticky="w", padx=(10, 0))
        ctk.CTkButton(
            auth, text="Сохранить ключи", command=self._save_credentials, width=120,
        ).grid(row=1, column=2, sticky="w", padx=(10, 0), pady=(6, 0))
        ctk.CTkButton(
            auth, text="Вставить", command=lambda: self._paste_entry(self.groq_key_entry),
            width=82,
        ).grid(row=0, column=3, sticky="w", padx=(8, 0))
        ctk.CTkButton(
            auth, text="Вставить", command=lambda: self._paste_entry(self.hf_token_entry),
            width=82,
        ).grid(row=1, column=3, sticky="w", padx=(8, 0), pady=(6, 0))
        auth.grid_columnconfigure(1, weight=1)

        # --- Device pickers ---
        dev = ctk.CTkFrame(root, fg_color="transparent")
        dev.pack(fill="x", padx=24, pady=(12, 4))

        ctk.CTkLabel(dev, text="Микрофон:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.mic_var = ctk.StringVar(value="—")
        self.mic_menu = ctk.CTkOptionMenu(dev, values=["—"], variable=self.mic_var, width=320)
        self.mic_menu.grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(dev, text="Системный звук:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        self.lb_var = ctk.StringVar(value="—")
        self.lb_menu = ctk.CTkOptionMenu(dev, values=["—"], variable=self.lb_var, width=320)
        self.lb_menu.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self._toggle_loopback_picker()

        # --- Language + autotranscribe ---
        opts = ctk.CTkFrame(root, fg_color="transparent")
        opts.pack(fill="x", padx=24, pady=(8, 4))
        from config import SUPPORTED_LANGUAGES
        ctk.CTkLabel(opts, text="Язык:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.lang_var = ctk.StringVar(value=self.settings.language)
        ctk.CTkOptionMenu(
            opts, values=list(SUPPORTED_LANGUAGES), variable=self.lang_var, width=120,
        ).grid(row=0, column=1, sticky="w")
        self.autotranscribe_var = ctk.BooleanVar(value=self.settings.autotranscribe)
        ctk.CTkCheckBox(opts, text="Транскрибировать после стопа",
                        variable=self.autotranscribe_var).grid(
            row=0, column=2, sticky="w", padx=(24, 0))
        self.delete_wav_var = ctk.BooleanVar(value=self.settings.delete_wav_after)
        ctk.CTkCheckBox(opts, text="Удалять WAV",
                        variable=self.delete_wav_var).grid(
            row=1, column=2, sticky="w", padx=(24, 0), pady=(4, 0))

        # --- Timer + status ---
        center = ctk.CTkFrame(root, fg_color="transparent")
        center.pack(fill="x", padx=24, pady=(16, 4))
        self.time_label = ctk.CTkLabel(center, text="00:00:00",
                                       font=ctk.CTkFont(size=34, weight="bold"))
        self.time_label.pack()
        self.status_label = ctk.CTkLabel(center, text="Статус: готов", text_color="gray")
        self.status_label.pack(pady=(2, 8))

        # --- Buttons ---
        btns = ctk.CTkFrame(root, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(4, 8))
        self.start_btn = ctk.CTkButton(btns, text="● Запуск", command=self._on_start,
                                       fg_color="green", hover_color="#2e8b57", height=40)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.pause_btn = ctk.CTkButton(btns, text="⏸ Пауза", command=self._on_pause,
                                       height=40, state="disabled")
        self.pause_btn.pack(side="left", expand=True, fill="x", padx=4)
        self.stop_btn = ctk.CTkButton(btns, text="■ Стоп", command=self._on_stop,
                                      fg_color="#c0392b", hover_color="#922b21",
                                      height=40, state="disabled")
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(4, 0))

        # Explicit processing action: recording and transcription are two
        # separate operations, so a disabled autotranscribe checkbox can no
        # longer leave the user without a way to obtain text.
        process_row = ctk.CTkFrame(root, fg_color="transparent")
        process_row.pack(fill="x", padx=24, pady=(0, 8))
        self.transcribe_btn = ctk.CTkButton(
            process_row, text="✍ Транскрибировать последнюю запись",
            command=self._transcribe_last, height=36, state="disabled",
        )
        self.transcribe_btn.pack(fill="x")

        # --- Save transcript (enabled after a successful transcription) ---
        save_row = ctk.CTkFrame(root, fg_color="transparent")
        save_row.pack(fill="x", padx=24, pady=(0, 4))
        self.save_btn = ctk.CTkButton(
            save_row, text="💾 Сохранить транскрипт", command=self._save_outputs,
            height=36, state="disabled",
        )
        self.save_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.open_btn = ctk.CTkButton(
            save_row, text="📂 Открыть папку", command=self._open_output_dir,
            height=36, state="disabled",
        )
        self.open_btn.pack(side="left", expand=True, fill="x", padx=(4, 0))

        self.last_label = ctk.CTkLabel(root, text="", text_color="gray", wraplength=700)
        self.last_label.pack(pady=(4, 4))

        ctk.CTkLabel(root, text="Транскрипт:", anchor="w").pack(
            fill="x", padx=24, pady=(2, 2),
        )
        self.transcript_box = ctk.CTkTextbox(root, height=170, wrap="word")
        self.transcript_box.pack(fill="both", expand=True, padx=24, pady=(0, 14))
        self.transcript_box.configure(state="disabled")

    def _toggle_loopback_picker(self) -> None:
        """Hide the loopback picker in Room mode (single mic)."""
        from config import MODES
        is_call = _key_for_label(MODES, self.mode_var.get()) == "call"
        state = "normal" if is_call else "disabled"
        self.lb_menu.configure(state=state)

    def _toggle_token_visibility(self) -> None:
        show = "" if self.show_tokens_var.get() else "•"
        self.groq_key_entry.configure(show=show)
        self.hf_token_entry.configure(show=show)

    def _enable_entry_paste(self, entry) -> None:
        """Make paste work with shortcuts and a right-click menu.

        Tk's stock bindings are unreliable with some Windows keyboard layouts,
        so the API-key fields handle the physical V key explicitly as well.
        """
        entry.bind(
            "<Control-KeyPress>",
            lambda event, target=entry: self._entry_control_key(event, target),
        )
        entry.bind("<Shift-Insert>", lambda _event, target=entry: self._paste_entry(target))
        entry.bind(
            "<Button-3>",
            lambda event, target=entry: self._show_entry_context_menu(event, target),
        )

    def _entry_control_key(self, event, entry):
        # keycode 86 is the physical V key on Windows, including a Cyrillic layout.
        if event.keycode == 86 or str(event.keysym).lower() == "v":
            return self._paste_entry(entry)
        return None

    def _paste_entry(self, entry):
        """Replace the selection with clipboard text and stop Tk's default paste."""
        try:
            value = self.root.clipboard_get()
        except (tk.TclError, TypeError):
            return "break"

        try:
            entry.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        entry.insert("insert", value)
        entry.focus_set()
        return "break"

    def _show_entry_context_menu(self, event, entry):
        entry.focus_set()
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Вставить", command=lambda: self._paste_entry(entry))
        menu.add_separator()
        menu.add_command(
            label="Выделить всё",
            command=lambda: (entry.select_range(0, "end"), entry.icursor("end")),
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _save_credentials(self) -> None:
        from credentials import save_tokens

        try:
            save_tokens(self.groq_key_var.get(), self.hf_token_var.get())
        except Exception as exc:
            log.exception("credential save failed")
            messagebox.showerror("Ключи API", f"Не удалось сохранить ключи: {exc}")
            return
        parts = []
        if self.groq_key_var.get().strip():
            parts.append("Groq")
        if self.hf_token_var.get().strip():
            parts.append("Hugging Face")
        saved = " и ".join(parts) if parts else "пустые значения"
        self.status_label.configure(
            text=f"Статус: ключи сохранены ({saved})", text_color="green",
        )

    # ----------------------------------------------------------- devices
    def _populate_devices(self) -> None:
        from audio import devices as devmod

        inputs = []
        try:
            inputs = devmod.list_input_devices()
        except devmod.DeviceError as exc:
            messagebox.showerror("Устройства", str(exc))

        loopbacks = []
        try:
            loopbacks = devmod.list_loopback_devices()
        except devmod.DeviceError as exc:
            # Loopback failure must not take away microphone-only Room mode.
            messagebox.showwarning("Системный звук", str(exc))

        self._input_choices = [DeviceChoice(label=d.label, info=d) for d in inputs] or [
            DeviceChoice("— (нет устройств)", None)
        ]
        self._loopback_choices = [DeviceChoice(label=d.label, info=d) for d in loopbacks] or [
            DeviceChoice("— (нет loopback)", None)
        ]

        self.mic_menu.configure(values=[c.label for c in self._input_choices])
        self.lb_menu.configure(values=[c.label for c in self._loopback_choices])
        self.mic_var.set(self._restored_device_label(
            self._input_choices, self.settings.input_device,
        ))
        self.lb_var.set(self._restored_device_label(
            self._loopback_choices, self.settings.loopback_device,
        ))

    @staticmethod
    def _restored_device_label(choices: list[DeviceChoice], saved) -> str:
        if not choices:
            return "—"
        for choice in choices:
            info = choice.info
            if info is None:
                continue
            if isinstance(saved, dict):
                if saved.get("name") == info.name and saved.get("hostapi") == info.hostapi:
                    return choice.label
            elif isinstance(saved, int) and saved == info.index:
                return choice.label
            elif isinstance(saved, str) and saved in (choice.label, info.name):
                return choice.label
        return choices[0].label

    def _restore_last_recording(self) -> None:
        """Make the newest saved WAV transcribable after an app restart."""
        me_files = sorted(
            RECORDINGS_DIR.glob("*_me.wav"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        if not me_files:
            return
        me_path = me_files[0]
        stem = me_path.stem[:-3]  # remove the trailing _me
        them_path = me_path.with_name(f"{stem}_them.wav")
        self._last_wavs = {"me": me_path}
        if them_path.exists():
            self._last_wavs["them"] = them_path
            self._last_mode = "call"
        else:
            self._last_mode = "room"
        self._last_stem = stem
        self.transcribe_btn.configure(state="normal")
        self.last_label.configure(text=f"Последняя запись: {me_path.name}")

    # ----------------------------------------------------------- handlers
    def _on_mode_change(self, _value: str) -> None:
        from config import MODES
        self.settings.mode = _key_for_label(MODES, self.mode_var.get())
        self._toggle_loopback_picker()

    def _on_engine_change(self, _value: str) -> None:
        from config import ENGINES
        key = _key_for_label(ENGINES, self.engine_var.get())
        if self._active_engine_key == "groq":
            self.settings.groq_model = self.model_var.get()
        else:
            self.settings.whisper_model = self.model_var.get()
        self.settings.engine = key
        self._active_engine_key = key
        values = _model_values(key)
        saved = self.settings.groq_model if key == "groq" else self.settings.whisper_model
        self.model_menu.configure(values=values)
        self.model_var.set(saved if saved in values else values[0])
        if key == "groq":
            self.status_label.configure(
                text="⚠️ Облачный движок: аудио отправляется на сервер Groq.",
                text_color="#b8860b",
            )

    def _selected_device(self, which: str) -> Optional[object]:
        choices = (
            getattr(self, "_input_choices", [])
            if which == "mic"
            else getattr(self, "_loopback_choices", [])
        )
        var = self.mic_var if which == "mic" else self.lb_var
        for c in choices:
            if c.label == var.get():
                return c.info
        return None

    def _on_start(self) -> None:
        from audio import devices as devmod
        from audio.capture import CaptureError, RecordingSession

        mic = self._selected_device("mic")
        if mic is None:
            messagebox.showerror("Запись", "Выберите микрофон.")
            return
        loopback = None
        if _key_for_label(MODES, self.mode_var.get()) == "call":
            loopback = self._selected_device("loopback")
            if loopback is None:
                messagebox.showerror(
                    "Запись",
                    "В режиме «Звонок» нужен источник системного звука, "
                    "но loopback-устройств не найдено.",
                )
                return
            warn = devmod.check_loopback_compatible(loopback)
            if warn:
                if not messagebox.askyesno("Loopback", warn + "\n\nПродолжить?"):
                    return
            # PyAudioWPatch enumeration is ordered with Windows' current
            # default output first. A saved non-default endpoint is a common
            # source of perfectly silent `them.wav` files.
            preferred_choice = self._loopback_choices[0] if self._loopback_choices else None
            preferred = preferred_choice.info if preferred_choice is not None else None
            if (
                preferred is not None
                and loopback.hostapi == "PyAudioWPatch"
                and preferred.hostapi == "PyAudioWPatch"
                and loopback.index != preferred.index
            ):
                switch = messagebox.askyesno(
                    "Системный звук",
                    f"Windows сейчас выводит звук через «{preferred.name}», а для "
                    f"записи выбрано «{loopback.name}».\n\n"
                    "Переключить захват на текущее устройство Windows?",
                )
                if switch:
                    loopback = preferred
                    self.lb_var.set(preferred_choice.label)

        try:
            self.session = RecordingSession(mic_device=mic, loopback_device=loopback)
            self.session.start()
        except CaptureError as exc:
            messagebox.showerror("Запись", str(exc))
            self.session = None
            return

        self._set_controls(recording=True)
        self.status_label.configure(text="Статус: запись…", text_color="red")
        self._tick_timer()

    def _on_pause(self) -> None:
        if self.session is None:
            return
        from audio.capture import SessionState
        if self.session.state == SessionState.RECORDING:
            self.session.pause()
            self.pause_btn.configure(text="▶ Продолжить")
            self.status_label.configure(text="Статус: пауза", text_color="#b8860b")
        elif self.session.state == SessionState.PAUSED:
            self.session.resume()
            self.pause_btn.configure(text="⏸ Пауза")
            self.status_label.configure(text="Статус: запись…", text_color="red")

    def _on_stop(self, suppress_transcription: bool = False) -> None:
        if self.session is None:
            return
        stem = time.strftime("meeting_%Y-%m-%d_%H-%M-%S", time.localtime())
        mode_key = _key_for_label(MODES, self.mode_var.get())
        paths: dict[str, Path] = {}
        loopback_received_no_blocks = False
        loopback_name = ""
        try:
            self.session.stop()
            if mode_key == "call" and self.session.loopback is not None:
                loopback_received_no_blocks = not self.session.loopback.stream.chunks
                loopback_name = self.session.loopback.device.name
            from audio.io import save_session
            paths = save_session(self.session.streams(), stem=stem)
        except Exception as exc:
            log.exception("save failed")
            messagebox.showerror("Сохранение", f"Не удалось сохранить WAV: {exc}")
            paths = {}
        finally:
            self._last_wavs = {k: v for k, v in paths.items()}
            self._last_stem = stem
            self._last_mode = mode_key
            self.last_label.configure(text="Сохранено: " + ", ".join(str(p) for p in paths.values()))
            self.status_label.configure(text="Статус: запись сохранена", text_color="gray")
            self._set_controls(recording=False)
            self.transcribe_btn.configure(state="normal" if paths else "disabled")
            self.session = None

        if loopback_received_no_blocks and not suppress_transcription:
            messagebox.showwarning(
                "Системный звук не записан",
                f"Устройство «{loopback_name}» не передало ни одного блока звука. "
                "Канал собеседника сохранён как тишина.\n\n"
                "Выберите loopback того устройства, через которое реально слышен "
                "собеседник (динамики или наушники).",
            )

        # Only auto-transcribe when the user explicitly stopped (not when
        # we're tearing down the window — that would spend Groq quota on
        # results the UI is about to discard).
        if not suppress_transcription and self.autotranscribe_var.get() and paths:
            self._start_transcription(paths, stem, mode_key=mode_key)

    def _transcribe_last(self) -> None:
        existing = {label: path for label, path in self._last_wavs.items() if path.exists()}
        if not existing:
            messagebox.showinfo("Транскрипция", "Сначала сделайте или выберите запись.")
            self.transcribe_btn.configure(state="disabled")
            return
        self._start_transcription(
            existing,
            self._last_stem or next(iter(existing.values())).stem,
            mode_key=self._last_mode,
        )

    # ----------------------------------------------------------- timer
    def _tick_timer(self) -> None:
        if self.session is None or self.session.state.name == "STOPPED":
            return
        elapsed = self.session.elapsed()
        self.time_label.configure(text=_hhmmss(elapsed))
        self._timer_id = self.root.after(self.POLL_MS, self._tick_timer)

    def _set_controls(self, recording: bool) -> None:
        if recording:
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal")
            self.stop_btn.configure(state="normal")
            self.transcribe_btn.configure(state="disabled")
            for w in (self.mode_menu, self.engine_menu, self.model_menu, self.mic_menu, self.lb_menu):
                w.configure(state="disabled")
        else:
            self.start_btn.configure(state="normal")
            self.pause_btn.configure(state="disabled", text="⏸ Пауза")
            self.stop_btn.configure(state="disabled")
            for w in (self.mode_menu, self.engine_menu, self.model_menu, self.mic_menu):
                w.configure(state="normal")
            self._toggle_loopback_picker()

    def _render_transcript(self, segments) -> None:
        lines = []
        for seg in segments:
            speaker = seg.speaker or "unknown"
            lines.append(f"[{_hhmmss(seg.start)}] {speaker}: {seg.text}")
        text = "\n".join(lines)
        self.transcript_box.configure(state="normal")
        self.transcript_box.delete("1.0", "end")
        self.transcript_box.insert("1.0", text or "Текст не распознан.")
        self.transcript_box.configure(state="disabled")

    # ------------------------------------------------------ save outputs
    def _save_outputs(self) -> None:
        """Write .txt + .json for the latest transcription (plan items 17, 18)."""
        from output import write_both

        if not self._last_segments:
            messagebox.showinfo("Сохранение", "Нет данных для сохранения.")
            return

        delete_wav = bool(self.delete_wav_var.get())
        if delete_wav and self._last_wavs:
            # Confirm before destroying source audio — deletion is permanent.
            if not messagebox.askyesno(
                "Удаление WAV",
                "Удалить исходные WAV-файлы после сохранения?\n"
                "Это необратимо.",
            ):
                delete_wav = False

        try:
            paths = write_both(
                self._last_segments,
                stem=self._last_stem or "meeting",
                wav_paths=self._last_wavs,
                delete_wav=delete_wav,
            )
        except Exception as exc:
            log.exception("output write failed")
            messagebox.showerror("Сохранение", f"Не удалось сохранить: {exc}")
            return
        # Disable Save so a second click can't try to unlink already-deleted
        # WAVs or rewrite stale data. A new transcription re-enables it.
        self.save_btn.configure(state="disabled")
        self.status_label.configure(
            text=f"Статус: сохранено {paths['txt'].name}", text_color="green",
        )
        self.last_label.configure(text="Файлы: " + ", ".join(str(p) for p in paths.values()))

    def _open_output_dir(self) -> None:
        """Open the output folder in the OS file explorer (cross-platform)."""
        from config import OUTPUT_DIR
        import subprocess
        import sys
        try:
            if not OUTPUT_DIR.exists():
                OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            # Dispatch by platform so this doesn't silently fail off-Windows.
            if sys.platform.startswith("win"):
                subprocess.run(["explorer", str(OUTPUT_DIR)], check=False)
            elif sys.platform == "darwin":
                subprocess.run(["open", str(OUTPUT_DIR)], check=False)
            else:
                subprocess.run(["xdg-open", str(OUTPUT_DIR)], check=False)
        except Exception as exc:
            log.warning("open output dir failed: %s", exc)

    # ------------------------------------------------------ speaker remap
    def _has_remappable_speakers(self) -> bool:
        """True if raw segments carry >=2 distinct pyannote speakers."""
        labels = {
            s.speaker for s in self._last_segments_raw
            if s.speaker and s.speaker != "unknown"
        }
        return len(labels) >= 2

    def _show_remap_dialog(self) -> None:
        """Let the user reassign each pyannote speaker to me/them (item 10).

        Operates on the RAW copy so re-running is idempotent: we always
        re-apply the chosen mapping from the original labels, never from the
        already-assigned me/them values.
        """
        if not self._last_segments_raw:
            return
        ctk = self.ctk
        raw = self._last_segments_raw
        speakers = sorted({
            s.speaker for s in raw if s.speaker and s.speaker != "unknown"
        })
        if not speakers:
            messagebox.showinfo("Спикеры", "Нет размеченных спикеров для переназначения.")
            return

        # Default mapping: first speaker -> me (matches assign_me_them).
        from diarize.assign import first_speaker
        default_me = first_speaker(raw)
        mapping: dict[str, str] = {sp: ("me" if sp == default_me else "them") for sp in speakers}

        win = ctk.CTkToplevel(self.root)
        win.title("Кто есть кто")
        win.geometry("360x320")
        win.transient(self.root)
        win.grab_set()

        ctk.CTkLabel(win, text="Сопоставьте спикеров:",
                     font=ctk.CTkFont(size=15, weight="bold")).pack(pady=(16, 8))

        vars_: dict[str, ctk.StringVar] = {}
        for sp in speakers:
            row = ctk.CTkFrame(win, fg_color="transparent")
            row.pack(fill="x", padx=24, pady=4)
            ctk.CTkLabel(row, text=sp, width=120).pack(side="left")
            v = ctk.StringVar(value=mapping[sp])
            vars_[sp] = v
            ctk.CTkOptionMenu(row, values=["me", "them"], variable=v, width=100).pack(side="right")

        def apply_and_close() -> None:
            for sp, v in vars_.items():
                mapping[sp] = v.get()
            # Rebuild from the raw copy so repeated edits stay consistent.
            from diarize.assign import apply_mapping
            fresh = copy.deepcopy(raw)
            apply_mapping(fresh, mapping)
            self._last_segments = fresh
            self._render_transcript(fresh)
            win.destroy()
            self.status_label.configure(
                text="Статус: спикеры переназначены", text_color="green",
            )

        ctk.CTkButton(win, text="Применить", command=apply_and_close).pack(pady=16)

    # ----------------------------------------------------------- close
    def _on_close(self) -> None:
        # Re-entrancy guard: a nested event loop (e.g. the "save?" dialog
        # below) can re-enter WM_DELETE_WINDOW. Bail out of the second call.
        if self._closing:
            return
        # Ask before setting _closing=True: if the user cancels the close,
        # _drain_events must keep running. Setting _closing=True here would
        # stop its reschedule loop and freeze the transcription UI.
        if self.session is not None and self.session.state.name in ("RECORDING", "PAUSED"):
            if not messagebox.askyesno(
                "Выход",
                "Идёт запись. Остановить и сохранить перед закрытием?",
            ):
                return
        # User confirmed (or nothing was recording) — commit to closing.
        self._closing = True
        if self.session is not None and self.session.state.name in ("RECORDING", "PAUSED"):
            self._on_stop(suppress_transcription=True)  # autosave WAV only (item 15)
        # Sync GUI state back into settings before persisting.
        self.settings.mode = _key_for_label(MODES, self.mode_var.get())
        self.settings.engine = _key_for_label(ENGINES, self.engine_var.get())
        if self.settings.engine == "groq":
            self.settings.groq_model = self.model_var.get()
        else:
            self.settings.whisper_model = self.model_var.get()
        self.settings.language = self.lang_var.get()
        self.settings.autotranscribe = bool(self.autotranscribe_var.get())
        self.settings.delete_wav_after = bool(self.delete_wav_var.get())
        self.settings.input_device = _device_identity(self._selected_device("mic"))
        self.settings.loopback_device = _device_identity(self._selected_device("loopback"))
        try:
            save(self.settings)
        except Exception:
            log.exception("settings save failed on close")
        finally:
            self.root.destroy()

    # ----------------------------------------------------------- run
    def run(self) -> None:
        self.root.after(self.POLL_MS, self._drain_events)
        self.root.mainloop()

    # ------------------------------------------------------ transcription
    def _start_transcription(
        self,
        wavs: dict[str, Path],
        stem: str,
        mode_key: Optional[str] = None,
    ) -> None:
        """Kick off transcription in a background thread (plan p.11, p.14).

        The worker posts events onto self._events; _drain_events runs on the
        main thread and updates widgets. The engine is chosen from the GUI's
        current selection; we probe cloud readiness first and fall back /
        surface an error per plan item 19.
        """
        from config import ENGINES
        from credentials import activate_tokens

        # Typed values work immediately; the Save button only controls
        # whether they survive an application restart.
        activate_tokens(self.groq_key_var.get(), self.hf_token_var.get())

        engine_key = _key_for_label(ENGINES, self.engine_var.get())
        # Snapshot tk variables on the main thread BEFORE anything else:
        # tkinter variables are not thread-safe.
        language = self.lang_var.get()
        engine_model = self.model_var.get()
        mode_key = mode_key or _key_for_label(MODES, self.mode_var.get())
        if mode_key == "room" and not self.hf_token_var.get().strip():
            messagebox.showwarning(
                "Диаризация",
                "HF token не задан. Текст будет распознан, но спикеры не будут "
                "разделены. Введите токен и нажмите «Сохранить ключи», чтобы "
                "включить диаризацию.",
            )

        # Bump the generation token and build the `put` helper FIRST, so that
        # every event we post on this run — including error paths below — is
        # filtered by the generation check. A previous worker (if any) is NOT
        # joined; it becomes a zombie whose later posts are dropped because
        # its captured gen != self._gen.
        with self._gen_lock:
            with self._events.mutex:
                self._events.queue.clear()
            self._last_segments = []
            self._gen += 1
            gen = self._gen

        def put(kind, payload):
            """Post an event only if this generation is still current.

            The check-and-put is under _gen_lock so a concurrent
            _start_transcription can't bump _gen + clear the queue in the
            window between our check and our put (TOCTOU).
            """
            with self._gen_lock:
                if gen != self._gen:
                    return
                self._events.put((kind, payload))

        # Resolve mode + channels. Errors here go through the generation-
        # guarded `put` so they can't leak across runs.
        if mode_key == "call":
            if "me" not in wavs or "them" not in wavs:
                put("error", "Нет одного из каналов для режима «Звонок».")
                return
            args = (wavs["me"], wavs["them"], engine_key)
        else:
            mono = wavs.get("me") or next(iter(wavs.values()))
            args = (mono, engine_key)

        put("status", "Транскрипция запущена…")
        self.start_btn.configure(state="disabled")
        self.transcribe_btn.configure(state="disabled")
        self.save_btn.configure(state="disabled")

        def worker():
            try:
                # Probe cloud readiness INSIDE the worker so a slow / failed
                # TCP connect can't freeze the UI thread (review finding).
                from transcribe.fallback import probe_cloud
                probe = probe_cloud(engine_key)
                if not probe.ok:
                    put("error", probe.reason)
                    return

                from transcribe.params import default_params
                from transcribe import pipeline
                params = default_params(language)
                if engine_key == "local":
                    put(
                        "status",
                        f"Подготовка модели {engine_model}… При первом запуске она скачивается.",
                    )

                def progress(done, total):
                    if total:
                        put("progress", (done, total))

                if mode_key == "call":
                    segments = pipeline.transcribe_call(
                        *args, params=params, progress=progress,
                        engine_model=engine_model,
                    )
                    # Call mode: speakers are already me/them by channel.
                    put("done", (stem, segments, "call"))
                else:
                    segments = pipeline.transcribe_room(
                        *args, params=params, progress=progress,
                        engine_model=engine_model,
                    )
                    # Room mode: pipeline returns RAW pyannote labels. We pass
                    # them up untouched; the UI stores a copy and applies the
                    # default me/them heuristic for display, keeping the raw
                    # copy so the remap dialog can re-map from scratch.
                    put("done", (stem, segments, "room"))
            except Exception as exc:  # surface any failure to the UI
                log.exception("transcription failed")
                put("error", f"{type(exc).__name__}: {exc}")

        self._transcribe_thread = threading.Thread(
            target=worker, name="transcribe", daemon=True
        )
        self._transcribe_thread.start()

    def _drain_events(self) -> None:
        """Process worker events on the main thread (plan p.11)."""
        # Guard against firing after the window has been torn down: once
        # WM_DELETE_WINDOW starts closing, pending `after` callbacks can still
        # fire on a half-destroyed widget and raise TclError.
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._events.get_nowait()
                # Re-check _closing on every event: a nested event loop
                # (messagebox) or a prior iteration may have started close.
                if self._closing:
                    return
                if kind == "status":
                    self.status_label.configure(text=f"Статус: {payload}", text_color="#1f6feb")
                elif kind == "progress":
                    done, total = payload
                    self.status_label.configure(
                        text=f"Статус: транскрипция… {done}/{total}", text_color="#1f6feb"
                    )
                elif kind == "error":
                    self.status_label.configure(text=f"Статус: ошибка", text_color="red")
                    messagebox.showerror("Транскрипция", str(payload))
                    # showerror runs a nested event loop; the user may have
                    # closed the main window from inside it.
                    if self._closing:
                        return
                    self.start_btn.configure(state="normal")
                    self.transcribe_btn.configure(
                        state="normal" if self._last_wavs else "disabled",
                    )
                elif kind == "done":
                    stem, segments, mode = payload
                    n = len(segments)
                    # Keep a RAW copy (pre me/them) so the remap dialog can
                    # re-assign from original pyannote labels. For call mode
                    # there are no raw labels, so the copy is unused.
                    self._last_segments_raw = copy.deepcopy(segments)
                    if mode == "room":
                        from diarize.assign import assign_me_them
                        assign_me_them(segments)
                        self._last_mode = "room"
                    else:
                        self._last_mode = "call"
                    self._last_segments = segments
                    self._last_stem = stem
                    self._render_transcript(segments)
                    self.status_label.configure(
                        text=f"Статус: готово, сегментов: {n}", text_color="green"
                    )
                    self.last_label.configure(
                        text=f"{stem}: {n} сегментов. Нажмите «Сохранить»."
                    )
                    self.save_btn.configure(state="normal" if n else "disabled")
                    self.open_btn.configure(state="normal")
                    # Offer remap for Room mode with ≥2 distinct speakers.
                    if mode == "room" and self._has_remappable_speakers():
                        if messagebox.askyesno(
                            "Спикеры",
                            "Применить автоматическое разделение me/them?\n"
                            "Можно изменить вручную сейчас.",
                        ):
                            self._show_remap_dialog()
                    self.start_btn.configure(state="normal")
                    self.transcribe_btn.configure(state="normal")
        except queue.Empty:
            pass
        finally:
            if not self._closing:
                self.root.after(self.POLL_MS, self._drain_events)


def _hhmmss(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def _key_for_label(metas, label: str) -> str:
    for m in metas:
        if m.label == label:
            return m.key
    return metas[0].key


def _engine_label(key: str) -> str:
    for e in ENGINES:
        if e.key == key:
            return e.label
    return ENGINES[0].label


def _mode_label(key: str) -> str:
    for mode in MODES:
        if mode.key == key:
            return mode.label
    return MODES[0].label


def _model_values(engine_key: str) -> list[str]:
    from config import GROQ_MODELS, WHISPER_MODELS

    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)


def _device_identity(device) -> Optional[dict[str, object]]:
    if device is None:
        return None
    return {"name": device.name, "hostapi": device.hostapi}


def main() -> None:
    setup()
    from credentials import load_tokens
    load_tokens()
    settings = load()
    log.info("app starting; dir=%s", APP_DIR)
    log.info("settings: mode=%s engine=%s language=%s",
             settings.mode, settings.engine, settings.language)
    App(settings).run()


if __name__ == "__main__":
    main()
