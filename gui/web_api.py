"""Web bridge: a pywebview js_api that ports the former App GUI logic.

No tkinter. State/events are pushed onto self._events (queue.Queue) and
drained by poll(), which the frontend calls on a timer. The transcription
worker and generation-token guard are preserved from the old App class.
"""
from __future__ import annotations

import copy
import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional

import webview

from credentials import current_tokens, delete_token, TOKEN_NAMES

from config import (
    APP_VERSION,
    ENGINES,
    GROQ_MODELS,
    MODES,
    RECORDINGS_DIR,
    WHISPER_MODELS,
)
from settings import Settings, load, save

log = logging.getLogger(__name__)

POLL_MS = 200

CF_UNICODETEXT = 13  # Standard clipboard format for UTF-16 text (Windows).
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.OpenClipboard.argtypes = (ctypes.wintypes.HWND,)
_user32.OpenClipboard.restype = ctypes.wintypes.BOOL
_user32.EmptyClipboard.argtypes = ()
_user32.EmptyClipboard.restype = ctypes.wintypes.BOOL
_user32.SetClipboardData.argtypes = (ctypes.wintypes.UINT, ctypes.wintypes.HANDLE)
_user32.SetClipboardData.restype = ctypes.wintypes.HANDLE
_user32.CloseClipboard.argtypes = ()
_user32.CloseClipboard.restype = ctypes.wintypes.BOOL
_kernel32.GlobalAlloc.argtypes = (ctypes.wintypes.UINT, ctypes.c_size_t)
_kernel32.GlobalAlloc.restype = ctypes.wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = (ctypes.wintypes.HGLOBAL,)
_kernel32.GlobalLock.restype = ctypes.wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = (ctypes.wintypes.HGLOBAL,)
_kernel32.GlobalUnlock.restype = ctypes.wintypes.BOOL


def _set_clipboard(text: str) -> None:
    """Copy text to the Windows clipboard via Win32 API (no extra deps).

    Raises OSError/WindowsError if the clipboard is unavailable (e.g. held by
    another app). The clipboard takes ownership of the allocated HGLOBAL.
    """
    size = (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar)
    hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not hmem:
        raise ctypes.WinError()
    ptr = _kernel32.GlobalLock(hmem)
    try:
        ctypes.memmove(ptr, ctypes.c_wchar_p(text), size)
    finally:
        _kernel32.GlobalUnlock(hmem)
    if not _user32.OpenClipboard(0):
        raise ctypes.WinError()
    try:
        _user32.EmptyClipboard()
        if not _user32.SetClipboardData(CF_UNICODETEXT, hmem):
            raise ctypes.WinError()
    finally:
        _user32.CloseClipboard()


@dataclass
class DeviceChoice:
    label: str
    info: Optional[object]


def _key_for_label(metas, label: str) -> str:
    for m in metas:
        if m.label == label:
            return m.key
    return metas[0].key


def _label_for(metas, key: str) -> str:
    for m in metas:
        if m.key == key:
            return m.label
    return metas[0].label


def _model_values(engine_key: str) -> list[str]:
    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)


def _device_identity(device) -> Optional[dict]:
    if device is None:
        return None
    return {"name": device.name, "hostapi": device.hostapi}


class WebApi:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or load()
        self.session = None
        self._closing = False
        self._events: queue.Queue = queue.Queue()
        self._transcribe_thread: Optional[threading.Thread] = None
        self._last_wavs: dict[str, str] = {}
        self._last_segments: list = []
        self._last_segments_raw: list = []
        self._last_stem: str = ""
        self._last_mode: str = "call"
        self._input_choices: list[DeviceChoice] = []
        self._loopback_choices: list[DeviceChoice] = []
        self._gen = 0
        self._gen_lock = threading.Lock()
        self._clock_thread: Optional[threading.Thread] = None
        self._active_engine_key = self.settings.engine
        tok = current_tokens()
        self._groq_key: str = tok.get("GROQ_API_KEY", "") or ""
        self._hf_key: str = tok.get("HF_TOKEN", "") or ""
        self._populate_devices()
        self._restore_last_recording()

    # ---------------------------------------------------------- events
    def poll(self) -> list[dict]:
        events = []
        while True:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            events.append({"kind": kind, "payload": payload})
        return events

    def _put(self, kind: str, payload) -> None:
        self._events.put((kind, payload))

    # ---------------------------------------------------------- state
    def get_initial_state(self) -> dict:
        return {
            "version": APP_VERSION,
            "mode": _label_for(MODES, self.settings.mode),
            "engine": _label_for(ENGINES, self.settings.engine),
            "model": (
                self.settings.groq_model if self.settings.engine == "groq"
                else self.settings.whisper_model
            ),
            "language": self.settings.language,
            "delete_wav_after": self.settings.delete_wav_after,
            "mode_values": [m.label for m in MODES],
            "engine_values": [e.label for e in ENGINES],
            "model_values": _model_values(self.settings.engine),
            "language_values": list(__import__("config").SUPPORTED_LANGUAGES),
            "mic_values": [c.label for c in self._input_choices],
            "loopback_values": [c.label for c in self._loopback_choices],
            "mic": self._current_device_label("mic"),
            "loopback": self._current_device_label("loopback"),
            "has_last": bool(self._last_wavs),
            "last_label": self._last_label_text(),
        }

    def _current_device_label(self, which: str) -> str:
        choices = self._input_choices if which == "mic" else self._loopback_choices
        saved = (
            self.settings.input_device if which == "mic"
            else self.settings.loopback_device
        )
        if not choices:
            return "—"
        for c in choices:
            info = c.info
            if info is None:
                continue
            if isinstance(saved, dict):
                if saved.get("name") == info.name and saved.get("hostapi") == info.hostapi:
                    return c.label
            elif isinstance(saved, int) and saved == info.index:
                return c.label
            elif isinstance(saved, str) and saved in (c.label, info.name):
                return c.label
        return choices[0].label

    def _last_label_text(self) -> str:
        if not self._last_wavs:
            return ""
        return "Последняя запись готова к транскрипции."

    # ---------------------------------------------------------- settings
    def set_mode(self, value: str) -> None:
        self.settings.mode = _key_for_label(MODES, value)

    def set_engine(self, value: str) -> None:
        key = _key_for_label(ENGINES, value)
        if self._active_engine_key == "groq":
            self.settings.groq_model = self._current_model_value()
        else:
            self.settings.whisper_model = self._current_model_value()
        self.settings.engine = key
        self._active_engine_key = key
        # Pick a valid model for the new engine; the old model label does not
        # exist in the other engine's list (e.g. "medium" is not a Groq model).
        new_model = (
            self.settings.groq_model if key == "groq"
            else self.settings.whisper_model
        )
        if not new_model or new_model not in _model_values(key):
            new_model = _model_values(key)[0]
            if key == "groq":
                self.settings.groq_model = new_model
            else:
                self.settings.whisper_model = new_model
        self._put("settings", {
            "engine": _label_for(ENGINES, key),
            "model_values": _model_values(key),
            "model": new_model,
        })
        if key == "groq":
            self._put("warn", "Облачный движок: аудио отправляется на сервер Groq.")

    def set_model(self, value: str) -> None:
        if self.settings.engine == "groq":
            self.settings.groq_model = value
        else:
            self.settings.whisper_model = value

    def _current_model_value(self) -> str:
        return (
            self.settings.groq_model if self.settings.engine == "groq"
            else self.settings.whisper_model
        )

    def set_language(self, value: str) -> None:
        self.settings.language = value

    def set_theme(self, theme: str) -> None:
        self._put("theme", theme)

    def set_delete_wav(self, value: bool) -> None:
        self.settings.delete_wav_after = bool(value)

    # ---------------------------------------------------------- devices
    def _populate_devices(self) -> None:
        from audio import devices as devmod
        try:
            inputs = devmod.list_input_devices()
        except devmod.DeviceError:
            inputs = []
        try:
            loopbacks = devmod.list_loopback_devices()
        except devmod.DeviceError:
            loopbacks = []
        self._input_choices = [DeviceChoice(label=d.label, info=d) for d in inputs] or [
            DeviceChoice("— (нет устройств)", None)
        ]
        self._loopback_choices = [DeviceChoice(label=d.label, info=d) for d in loopbacks] or [
            DeviceChoice("— (нет loopback)", None)
        ]

    def list_devices(self) -> dict:
        self._populate_devices()
        return {
            "mic_values": [c.label for c in self._input_choices],
            "loopback_values": [c.label for c in self._loopback_choices],
            "mic": self._current_device_label("mic"),
            "loopback": self._current_device_label("loopback"),
        }

    def set_devices(self, mic_label: str, lb_label: str) -> None:
        self.settings.input_device = _device_identity(self._choice_info("mic", mic_label))
        self.settings.loopback_device = _device_identity(self._choice_info("loopback", lb_label))

    def _choice_info(self, which: str, label: str):
        choices = self._input_choices if which == "mic" else self._loopback_choices
        for c in choices:
            if c.label == label:
                return c.info
        return None

    def _restore_last_recording(self) -> None:
        me_files = sorted(
            RECORDINGS_DIR.glob("*_me.wav"),
            key=lambda p: p.stat().st_mtime, reverse=True,
        )
        if not me_files:
            return
        me_path = me_files[0]
        stem = me_path.stem[:-3]
        them_path = me_path.with_name(f"{stem}_them.wav")
        self._last_wavs = {"me": str(me_path)}
        if them_path.exists():
            self._last_wavs["them"] = str(them_path)
            self._last_mode = "call"
        else:
            self._last_mode = "room"
        self._last_stem = stem

    # ---------------------------------------------------------- credentials
    def save_credentials(self, groq: str, hf: str) -> dict:
        from credentials import save_tokens, verify_groq, verify_hf, current_tokens
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        try:
            save_tokens(g, h)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        self._groq_key = g
        self._hf_key = h
        return {
            "ok": True,
            "groq": verify_groq(g),
            "hf": verify_hf(h),
        }

    def verify_credentials(self, groq: str, hf: str) -> dict:
        from credentials import current_tokens, verify_groq, verify_hf
        # Mirror save_credentials: an empty field means "the stored key is kept",
        # so resolve it before verifying — otherwise the UI would always report a
        # saved key as "не указано" right after opening Settings.
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        return {"groq": verify_groq(g), "hf": verify_hf(h)}

    def get_credentials(self) -> dict:
        return current_tokens()

    def delete_credential(self, name: str) -> dict:
        if name not in TOKEN_NAMES:
            return {"ok": False, "error": f"Неизвестный токен: {name}"}
        try:
            delete_token(name)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        if name == "GROQ_API_KEY":
            self._groq_key = ""
        elif name == "HF_TOKEN":
            self._hf_key = ""
        return {"ok": True}

    # ---------------------------------------------------------- recording
    def start_recording(self) -> dict:
        if self.session is not None:
            return {"ok": False, "error": "Запись уже идёт."}
        from audio import devices as devmod
        from audio.capture import CaptureError, RecordingSession

        mic = self._choice_info("mic", self._current_device_label("mic"))
        if mic is None:
            return {"ok": False, "error": "Выберите микрофон."}
        loopback = None
        if _key_for_label(MODES, self.settings.mode) == "call":
            loopback = self._choice_info("loopback", self._current_device_label("loopback"))
            if loopback is None:
                return {"ok": False, "error": "В режиме «Звонок» нужен источник системного звука."}
        try:
            self.session = RecordingSession(mic_device=mic, loopback_device=loopback)
            self.session.start()
        except CaptureError as exc:
            self.session = None
            return {"ok": False, "error": str(exc)}
        self._put("state", "recording")
        self._put("status", "Статус: запись…")
        self._start_clock()
        return {"ok": True}

    def _start_clock(self) -> None:
        self._clock_thread = threading.Thread(target=self._run_clock, name="clock", daemon=True)
        self._clock_thread.start()

    def _run_clock(self) -> None:
        while self.session is not None and not self._closing:
            try:
                elapsed = self.session.elapsed()
            except Exception:  # noqa: BLE001
                elapsed = 0.0
            self._put("timer", elapsed)
            self._put("level", self._current_level())
            if getattr(self.session, "state", None) is not None and self.session.state.name == "STOPPED":
                break
            time.sleep(POLL_MS / 1000.0)

    def _current_level(self) -> float:
        if self.session is None:
            return 0.0
        chunks = self.session.mic.stream.chunks
        if not chunks:
            return 0.0
        import numpy as np
        samples = chunks[-1].samples.astype(np.float32)
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(samples ** 2)) / 32768.0)
        return min(1.0, rms * 3.0)

    def pause_recording(self) -> None:
        if self.session is None:
            return
        from audio.capture import SessionState
        if self.session.state == SessionState.RECORDING:
            self.session.pause()
            self._put("state", "paused")
            self._put("status", "Статус: пауза")
        elif self.session.state == SessionState.PAUSED:
            self.session.resume()
            self._put("state", "recording")
            self._put("status", "Статус: запись…")

    def stop_recording(self) -> dict:
        if self.session is None:
            return {"ok": False, "error": "Нет активной записи."}
        stem = time.strftime("meeting_%Y-%m-%d_%H-%M-%S", time.localtime())
        mode_key = _key_for_label(MODES, self.settings.mode)
        paths: dict[str, str] = {}
        try:
            self.session.stop()
            from audio.io import save_session
            saved = save_session(self.session.streams(), stem=stem)
            paths = {k: str(v) for k, v in saved.items()}
        except Exception as exc:  # noqa: BLE001
            log.exception("save failed")
            self._put("error", f"Не удалось сохранить WAV: {exc}")
        finally:
            self._last_wavs = dict(paths)
            self._last_stem = stem
            self._last_mode = mode_key
            self.session = None
            self._put("state", "idle")
            self._put("status", "Статус: запись сохранена")
            self._put("has_last", bool(paths))
            if paths:
                self._put("last_label", "Сохранено: " + ", ".join(paths.values()))
        if paths:
            self._start_transcription(paths, stem, mode_key=mode_key)
        return {"ok": True, "paths": paths}

    # ---------------------------------------------------------- transcription
    def transcribe_last(self) -> dict:
        import pathlib
        existing = {k: v for k, v in self._last_wavs.items() if pathlib.Path(v).exists()}
        if not existing:
            return {"ok": False, "error": "Сначала сделайте или выберите запись."}
        self._start_transcription(
            existing, self._last_stem or pathlib.Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
        )
        return {"ok": True}

    def _start_transcription(self, wavs, stem, mode_key=None) -> None:
        from credentials import activate_tokens
        activate_tokens(self._groq_key, self._hf_key)
        engine_key = _key_for_label(ENGINES, _label_for(ENGINES, self.settings.engine))
        language = self.settings.language
        engine_model = self._current_model_value()
        mode_key = mode_key or _key_for_label(MODES, self.settings.mode)
        if mode_key == "call":
            if "me" not in wavs or "them" not in wavs:
                self._put("error", "Нет одного из каналов для режима «Звонок».")
                return
            args = (wavs["me"], wavs["them"], engine_key)
        else:
            mono = wavs.get("me") or next(iter(wavs.values()))
            args = (mono, engine_key)

        self._put("status", "Транскрипция запущена…")
        with self._gen_lock:
            with self._events.mutex:
                # Drop stale streaming events (partial/progress/done) from a previous
                # transcription, but KEEP control-state events (state/status/has_last/...)
                # that stop_recording just pushed — otherwise the UI stays stuck "recording".
                _control = frozenset(
                    {"state", "status", "has_last", "last_label", "error", "level", "timer"}
                )
                kept = [e for e in self._events.queue if e[0] in _control]
                self._events.queue.clear()
                self._events.queue.extend(kept)
            self._last_segments = []
            self._gen += 1
            gen = self._gen

        def put(kind, payload):
            with self._gen_lock:
                if gen != self._gen:
                    return
                self._events.put((kind, payload))

        def worker():
            try:
                from transcribe.fallback import probe_cloud
                probe = probe_cloud(engine_key)
                if not probe.ok:
                    put("error", probe.reason)
                    return
                from transcribe.params import default_params
                from transcribe import pipeline
                params = default_params(language)
                if engine_key == "local":
                    put("status", f"Подготовка модели {engine_model}…")

                def progress(done, total):
                    if total:
                        put("progress", (done, total))

                if mode_key == "call":
                    segments = pipeline.transcribe_call(*args, params=params, progress=progress, engine_model=engine_model)
                else:
                    segments = pipeline.transcribe_room(*args, params=params, progress=progress, engine_model=engine_model)
                self._last_segments_raw = copy.deepcopy(segments)
                if mode_key == "room":
                    from diarize.assign import assign_me_them
                    assign_me_them(segments)
                    self._last_mode = "room"
                else:
                    self._last_mode = "call"
                self._last_segments = segments
                self._last_stem = stem
                put("done", (stem, [
                    {"start": s.start, "speaker": s.speaker, "text": s.text} for s in segments
                ], mode_key))
            except Exception as exc:  # noqa: BLE001
                log.exception("transcription failed")
                put("error", f"{type(exc).__name__}: {exc}")

        self._transcribe_thread = threading.Thread(target=worker, name="transcribe", daemon=True)
        self._transcribe_thread.start()

    # ---------------------------------------------------------- output
    def save_outputs(self, delete_wav: bool) -> dict:
        import pathlib
        from output import write_both
        if not self._last_segments:
            return {"ok": False, "error": "Нет данных для сохранения."}
        try:
            paths = write_both(
                self._last_segments, stem=self._last_stem or "meeting",
                wav_paths={k: pathlib.Path(v) for k, v in self._last_wavs.items()},
                delete_wav=bool(delete_wav),
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        self._put("status", f"Статус: сохранено {paths['txt'].name}")
        return {"ok": True, "paths": {k: str(v) for k, v in paths.items()}}

    def open_folder(self) -> None:
        from config import OUTPUT_DIR
        import subprocess, sys
        try:
            if not OUTPUT_DIR.exists():
                OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                subprocess.run(["explorer", str(OUTPUT_DIR)], check=False)
            elif sys.platform == "darwin":
                subprocess.run(["open", str(OUTPUT_DIR)], check=False)
            else:
                subprocess.run(["xdg-open", str(OUTPUT_DIR)], check=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("open output dir failed: %s", exc)

    def copy_transcript(self, text: str) -> dict:
        try:
            _set_clipboard(text)
        except Exception as exc:  # noqa: BLE001
            log.warning("copy to clipboard failed: %s", exc)
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    # ---------------------------------------------------------- remap
    def remap_speakers(self, mapping: dict) -> dict:
        if not self._last_segments_raw:
            return {"ok": False, "error": "Нет сегментов для переназначения."}
        from diarize.assign import apply_mapping
        fresh = copy.deepcopy(self._last_segments_raw)
        apply_mapping(fresh, mapping)
        self._last_segments = fresh
        self._put("done", (self._last_stem, [
            {"start": s.start, "speaker": s.speaker, "text": s.text} for s in fresh
        ], self._last_mode))
        self._put("status", "Статус: спикеры переназначены")
        return {"ok": True}

    # ---------------------------------------------------------- window control
    def minimize_window(self) -> None:
        try:
            webview.windows[0].minimize()
        except Exception:  # noqa: BLE001
            log.exception("window minimize failed")

    def close_window(self) -> None:
        self.prepare_close()
        try:
            webview.windows[0].destroy()
        except Exception:  # noqa: BLE001
            log.exception("window destroy failed")

    # ---------------------------------------------------------- close
    def prepare_close(self) -> None:
        if self._closing:
            return
        if self.session is not None and self.session.state.name in ("RECORDING", "PAUSED"):
            self.stop_recording()
        self.settings.input_device = _device_identity(self._choice_info("mic", self._current_device_label("mic")))
        self.settings.loopback_device = _device_identity(self._choice_info("loopback", self._current_device_label("loopback")))
        try:
            save(self.settings)
        except Exception:  # noqa: BLE001
            log.exception("settings save failed on close")
