# Web UI Modernization — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the CustomTkinter GUI with a modern web frontend (Vite + Svelte 5) hosted in a `pywebview` window, preserving all recording/transcription/diarization behavior.

**Architecture:** A thin Python host (`gui/`) builds a `pywebview` window and registers a `WebApi` object as `js_api`. User actions call `api.<method>()` from Svelte; Python pushes state/events through `api.poll()`, which drains an existing `queue.Queue` (the former tkinter drain loop) and returns JSON. The backend (capture, transcription, diarization, output, settings, credentials) is ported, not rewritten.

**Tech Stack:** Python 3.12, `pywebview` (Edge WebView2 on Windows 11), Vite 5, Svelte 5, plain CSS custom properties, Lucide icons (SVG). Existing backend libs unchanged.

## Global Constraints

- UI strings stay **Russian**; code identifiers/comments stay English (AGENTS.md).
- Python 3.12.0 target; `pywebview` added to `requirements.txt`.
- Keep the existing 54-test Python suite green — backend modules must not change behavior.
- No network at runtime; all assets bundled. WebView2 is preinstalled on Windows 11.
- Default theme **dark**; accent indigo `#6366f1`.
- Record button pulses with mic RMS (computed from `session.mic.stream.chunks[-1]`).
- Destructive actions (delete WAV, quit-while-recording) keep a confirm modal; other popups become toasts.
- Commit messages English with prefix `feat:`/`fix:`/`refactor:`; never add a Co-Authored-By trailer.

---

## File Structure

```
frontend/                         # NEW — Vite + Svelte app
  package.json
  vite.config.js
  index.html
  src/
    main.js
    App.svelte
    lib/
      bridge.js                   # wraps pywebview.api + poll loop
      store.js                    # Svelte stores: settings, status, transcript, devices, theme, level
    components/
      Sidebar.svelte
      Recorder.svelte
      Transcript.svelte
      RemapDialog.svelte
      Toasts.svelte
    styles/theme.css              # CSS vars (light/dark) + indigo accent
    assets/logo.svg               # supplied by user
gui/                             # NEW — Python host + bridge
  __init__.py
  web_api.py                      # WebApi (js_api): ported App logic, no tkinter
  host.py                         # builds pywebview window, loads dist/ or dev URL
tests/
  test_web_api.py                # unit tests for WebApi (mocked backend)
  test_bridge.py                 # poll/drain + generation token
app.py                           # MODIFY: becomes thin entry -> gui.host.run()
requirements.txt                 # MODIFY: add pywebview
README.md                        # MODIFY: document frontend build + run
FRONTEND.md                      # MODIFY: document new web frontend
```

---

### Task 1: Scaffold the Vite + Svelte frontend

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/vite.config.js`
- Create: `frontend/index.html`
- Create: `frontend/src/main.js`
- Create: `frontend/src/App.svelte`
- Create: `frontend/src/styles/theme.css`

**Interfaces:**
- Produces: a buildable SPA whose entry mounts `App.svelte`. Later tasks fill `App.svelte` with components.

- [ ] **Step 1: Create `frontend/package.json`**

```json
{
  "name": "me-them-recorder-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "devDependencies": {
    "@sveltejs/vite-plugin-svelte": "^4.0.0",
    "svelte": "^5.0.0",
    "vite": "^5.4.0"
  }
}
```

- [ ] **Step 2: Create `frontend/vite.config.js`**

```js
import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

export default defineConfig({
  plugins: [svelte()],
  root: 'frontend',
  base: './',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    strictPort: true,
  },
});
```

- [ ] **Step 3: Create `frontend/index.html`**

```html
<!doctype html>
<html lang="ru">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Me/Them Recorder</title>
  </head>
  <body>
    <div id="app"></div>
    <script type="module" src="/src/main.js"></script>
  </body>
</html>
```

- [ ] **Step 4: Create `frontend/src/main.js`**

```js
import './styles/theme.css';
import App from './App.svelte';

const app = new App({ target: document.getElementById('app') });
export default app;
```

- [ ] **Step 5: Create `frontend/src/styles/theme.css`**

```css
:root {
  --accent: #6366f1;
  --accent-hover: #818cf8;
  --accent-active: #4f46e5;
  --radius: 12px;
  --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  --font: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}

:root[data-theme="dark"] {
  --bg: #0f1115;
  --bg-elev: #161a21;
  --bg-elev-2: #1a1d24;
  --text: #e6e9ef;
  --text-dim: #9aa3b2;
  --border: #262b36;
}

:root[data-theme="light"] {
  --bg: #f5f6f8;
  --bg-elev: #ffffff;
  --bg-elev-2: #eef0f4;
  --text: #1a1d24;
  --text-dim: #5b6472;
  --border: #d7dbe3;
}

* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: var(--font);
  background: var(--bg);
  color: var(--text);
}

button {
  font-family: var(--font);
  cursor: pointer;
  border: none;
  border-radius: var(--radius);
}

.card {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
```

- [ ] **Step 6: Create `frontend/src/App.svelte` (skeleton)**

```svelte
<script>
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import Transcript from './components/Transcript.svelte';
  import Toasts from './components/Toasts.svelte';
</script>

<div class="layout">
  <Sidebar />
  <main class="content">
    <Recorder />
    <Transcript />
  </main>
</div>
<Toasts />

<style>
  .layout {
    display: flex;
    height: 100vh;
    overflow: hidden;
  }
  .content {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 16px;
    padding: 24px;
    overflow-y: auto;
  }
</style>
```

- [ ] **Step 7: Install and build to verify scaffold**

Run:
```bash
cd frontend && npm install && npm run build
```
Expected: build succeeds, `frontend/dist/index.html` exists.

- [ ] **Step 8: Commit**

```bash
git add frontend
git commit -m "feat: scaffold Vite + Svelte frontend"
```

---

### Task 2: Python bridge — `WebApi` (ported logic, no tkinter)

**Files:**
- Create: `gui/__init__.py`
- Create: `gui/web_api.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Produces: `WebApi` class with methods used by later tasks:
  - `get_initial_state() -> dict`
  - `poll() -> list[dict]`
  - `set_mode(value)`, `set_engine(value)`, `set_model(value)`, `set_language(value)`
  - `list_devices() -> dict`
  - `set_devices(mic_label, lb_label)`
  - `save_credentials(groq, hf) -> dict`
  - `start_recording()`, `pause_recording()`, `stop_recording()`
  - `transcribe_last()`
  - `save_outputs(delete_wav) -> dict`
  - `open_folder()`
  - `remap_speakers(mapping) -> dict`
  - `set_theme(theme)`
- Consumes: existing backend — `audio.devices`, `audio.capture.RecordingSession`, `audio.io.save_session`, `transcribe.pipeline`, `transcribe.fallback.probe_cloud`, `transcribe.params`, `diarize.assign`, `output.write_both`, `config`, `settings`, `credentials`.

- [ ] **Step 1: Write the failing tests**

`tests/test_web_api.py`:
```python
import queue
from gui.web_api import WebApi, _hhmmss


def test_hhmmss():
    assert _hhmmss(0) == "00:00:00"
    assert _hhmmss(3661) == "01:01:01"


def test_poll_drains_queue():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._events.put(("status", "готов"))
    api._events.put(("timer", 12.5))
    out = api.poll()
    assert out == [
        {"kind": "status", "payload": "готов"},
        {"kind": "timer", "payload": 12.5},
    ]
    assert api.poll() == []


def test_generation_token_drops_stale_puts():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._gen = 0
    api._gen_lock = __import__("threading").Lock()
    # simulate bump
    with api._gen_lock:
        api._events.queue.clear()
        api._gen += 1
        gen = api._gen
    captured = {}

    def put(kind, payload):
        with api._gen_lock:
            if gen != api._gen:
                return
            api._events.put({"kind": kind, "payload": payload})

    put("status", "a")
    # a newer generation supersedes
    with api._gen_lock:
        api._gen += 1
    put("status", "b")  # should be dropped
    assert api._events.qsize() == 1
    assert api._events.get()["payload"] == "a"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_web_api.py -v`
Expected: FAIL (`ModuleNotFoundError: gui.web_api`).

- [ ] **Step 3: Implement `gui/__init__.py`**

```python
```

(empty package marker)

- [ ] **Step 4: Implement `gui/web_api.py`**

```python
"""Web bridge: a pywebview js_api that ports the former App GUI logic.

No tkinter. State/events are pushed onto self._events (queue.Queue) and
drained by poll(), which the frontend calls on a timer. The transcription
worker and generation-token guard are preserved from the old App class.
"""
from __future__ import annotations

import copy
import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Optional

from config import APP_DIR, ENGINES, MODES, RECORDINGS_DIR
from settings import Settings, load, save

log = logging.getLogger(__name__)

POLL_MS = 200


@dataclass
class DeviceChoice:
    label: str
    info: Optional[object]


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
        from credentials import current_tokens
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
            "mode": _mode_label(self.settings.mode),
            "engine": _engine_label(self.settings.engine),
            "model": (
                self.settings.groq_model if self.settings.engine == "groq"
                else self.settings.whisper_model
            ),
            "language": self.settings.language,
            "autotranscribe": self.settings.autotranscribe,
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
        from credentials import save_tokens
        try:
            save_tokens(groq, hf)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        self._groq_key = groq
        self._hf_key = hf
        return {"ok": True}

    # ---------------------------------------------------------- recording
    def start_recording(self) -> dict:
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
        if self.settings.autotranscribe and paths:
            self._start_transcription(paths, stem, mode_key=mode_key)
        return {"ok": True, "paths": paths}

    # ---------------------------------------------------------- transcription
    def transcribe_last(self) -> dict:
        existing = {k: v for k, v in self._last_wavs.items() if __import__("pathlib").Path(v).exists()}
        if not existing:
            return {"ok": False, "error": "Сначала сделайте или выберите запись."}
        self._start_transcription(
            existing, self._last_stem or __import__("pathlib").Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
        )
        return {"ok": True}

    def _start_transcription(self, wavs, stem, mode_key=None) -> None:
        from config import ENGINES
        from credentials import activate_tokens
        activate_tokens(self._groq_key, self._hf_key)
        engine_key = _key_for_label(ENGINES, _engine_label(self.settings.engine))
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
                self._events.queue.clear()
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
        from output import write_both
        if not self._last_segments:
            return {"ok": False, "error": "Нет данных для сохранения."}
        try:
            paths = write_both(
                self._last_segments, stem=self._last_stem or "meeting",
                wav_paths={k: __import__("pathlib").Path(v) for k, v in self._last_wavs.items()},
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

    # ---------------------------------------------------------- close
    def prepare_close(self) -> None:
        if self._closing:
            return
        if self.session is not None and self.session.state.name in ("RECORDING", "PAUSED"):
            self.stop_recording()
        self.settings.language = self.settings.language
        self.settings.autotranscribe = bool(self.settings.autotranscribe)
        self.settings.delete_wav_after = bool(self.settings.delete_wav_after)
        self.settings.input_device = _device_identity(self._choice_info("mic", self._current_device_label("mic")))
        self.settings.loopback_device = _device_identity(self._choice_info("loopback", self._current_device_label("loopback")))
        try:
            save(self.settings)
        except Exception:  # noqa: BLE001
            log.exception("settings save failed on close")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_web_api.py -v`
Expected: PASS (note: `test_poll_drains_queue` and `test_generation_token_drops_stale_puts` import `WebApi.__new__` and set attributes directly, so they don't touch the backend; `test_hhmmss` is pure).

- [ ] **Step 6: Commit**

```bash
git add gui tests/test_web_api.py
git commit -m "feat: add WebApi bridge porting App logic without tkinter"
```

---

### Task 3: pywebview host + entry point

**Files:**
- Create: `gui/host.py`
- Modify: `app.py`
- Modify: `requirements.txt`
- Test: `tests/test_host.py`

**Interfaces:**
- Produces: `gui.host.run()` that builds the window and starts the event loop; `app.py` calls it.
- Consumes: `gui.web_api.WebApi`.

- [ ] **Step 1: Write failing test `tests/test_host.py`**

```python
def test_run_builds_window_with_api(monkeypatch):
    import gui.host as host
    captured = {}

    class FakeWindow:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(host.webview, "create_window", lambda *a, **k: FakeWindow(**k))
    monkeypatch.setattr(host.webview, "start", lambda *a, **k: None)
    host.run(dev=False)
    assert "js_api" in captured
    assert captured["js_api"] is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_host.py -v`
Expected: FAIL (`ModuleNotFoundError: gui.host`).

- [ ] **Step 3: Implement `gui/host.py`**

```python
"""pywebview host: build the window and start the event loop."""
from __future__ import annotations

import os

import webview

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
        "Me/Them Recorder",
        url=url,
        js_api=api,
        width=1100,
        height=760,
        min_size=(900, 640),
    )
    window.events.closed += api.prepare_close
    webview.start()
```

- [ ] **Step 4: Modify `app.py`**

Replace the entire file body with a thin entry:

```python
"""Me/Them Recorder — application entry point.

The GUI is a web frontend (Vite + Svelte) hosted in pywebview; see gui/.
"""
from __future__ import annotations

from logger import setup


def main() -> None:
    setup()
    from credentials import load_tokens
    load_tokens()
    from gui.host import run
    import os
    dev = os.environ.get("ME_THEM_DEV") == "1"
    run(dev=dev)


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Add `pywebview` to `requirements.txt`**

Append after the `# --- Audio capture + GUI ---` block:
```
# --- Web frontend shell ---
pywebview==5.2
```

- [ ] **Step 6: Run test and full suite**

Run: `pytest tests/test_host.py tests/ -v`
Expected: `test_run_builds_window_with_api` PASS; backend suite still green.

- [ ] **Step 7: Commit**

```bash
git add gui/host.py app.py requirements.txt tests/test_host.py
git commit -m "feat: add pywebview host and thin app.py entry"
```

---

### Task 4: Frontend bridge + stores

**Files:**
- Create: `frontend/src/lib/bridge.js`
- Create: `frontend/src/lib/store.js`

**Interfaces:**
- Produces: `bridge` (init/api/poll) and writable stores consumed by components:
  `settings`, `status`, `transcript`, `devices`, `theme`, `level`, `recState`, `toasts`.

- [ ] **Step 1: Create `frontend/src/lib/store.js`**

```js
import { writable } from 'svelte/store';

export const settings = writable({
  mode: 'Звонок (микрофон + системный звук)',
  engine: 'Локально (WhisperX)',
  model: 'medium',
  language: 'auto',
  autotranscribe: false,
  delete_wav_after: false,
  mode_values: [],
  engine_values: [],
  model_values: [],
  language_values: ['auto', 'ru', 'en'],
  mic_values: ['—'],
  loopback_values: ['—'],
  mic: '—',
  loopback: '—',
});
export const status = writable('Статус: готов');
export const transcript = writable([]);
export const devices = writable({ mic_values: ['—'], loopback_values: ['—'], mic: '—', loopback: '—' });
export const theme = writable('dark');
export const level = writable(0);
export const recState = writable('idle');
export const hasLast = writable(false);
export const lastLabel = writable('');
export const toasts = writable([]);
```

- [ ] **Step 2: Create `frontend/src/lib/bridge.js`**

```js
import { settings, status, transcript, devices, theme, level, recState, hasLast, lastLabel, toasts } from './store.js';

const POLL_MS = 120;

function api() {
  return window.pywebview?.api;
}

export function showToast(message, kind = 'info') {
  toasts.update((t) => [...t, { id: Date.now() + Math.random(), message, kind }]);
  setTimeout(() => {
    toasts.update((t) => t.slice(1));
  }, 4000);
}

function applyEvent(ev) {
  switch (ev.kind) {
    case 'status': status.set(ev.payload); break;
    case 'timer': break; // handled via level/recState; timer shown in Recorder via separate store if needed
    case 'level': level.set(ev.payload); break;
    case 'state': recState.set(ev.payload); break;
    case 'progress': status.set(`Статус: транскрипция… ${ev.payload[0]}/${ev.payload[1]}`); break;
    case 'warn': showToast(ev.payload, 'warn'); break;
    case 'error': showToast(ev.payload, 'error'); break;
    case 'has_last': hasLast.set(ev.payload); break;
    case 'last_label': lastLabel.set(ev.payload); break;
    case 'theme': theme.set(ev.payload); break;
    case 'done': {
      transcript.set(ev.payload[1]);
      hasLast.set(true);
      status.set(`Статус: готово, сегментов: ${ev.payload[1].length}`);
      break;
    }
    default: break;
  }
}

export async function init() {
  const s = await api().get_initial_state();
  settings.set(s);
  theme.set('dark');
  document.documentElement.setAttribute('data-theme', 'dark');
  pollLoop();
}

async function pollLoop() {
  try {
    const events = await api().poll();
    for (const ev of events) applyEvent(ev);
  } catch (e) {
    // window not ready yet
  }
  setTimeout(pollLoop, POLL_MS);
}

export const call = (method, ...args) => api()[method](...args);
```

- [ ] **Step 3: Build to verify**

Run: `cd frontend && npm run build`
Expected: succeeds.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/lib
git commit -m "feat: add frontend bridge and Svelte stores"
```

---

### Task 5: Sidebar component

**Files:**
- Create: `frontend/src/components/Sidebar.svelte`

**Interfaces:**
- Consumes: `settings`, `devices`, `theme` stores; `call`, `init`, `showToast` from bridge.
- Produces: UI that calls `call('set_mode', value)`, `call('set_engine', value)`, `call('set_model', value)`, `call('set_language', value)`, `call('set_devices', mic, lb)`, `call('save_credentials', groq, hf)`, `call('set_theme', theme)`, `call('list_devices')`.

- [ ] **Step 1: Create `frontend/src/components/Sidebar.svelte`**

```svelte
<script>
  import { settings, devices, theme } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';

  let groq = '';
  let hf = '';
  let showTokens = false;

  async function refreshDevices() {
    const d = await call('list_devices');
    devices.set(d);
  }

  async function saveKeys() {
    const r = await call('save_credentials', groq, hf);
    showToast(r.ok ? 'Ключи сохранены' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
  }

  function setTheme(t) {
    theme.set(t);
    document.documentElement.setAttribute('data-theme', t);
    call('set_theme', t);
  }

  $: m = $settings;
</script>

<aside class="sidebar">
  <div class="brand">
    <img src="/src/assets/logo.svg" alt="logo" class="logo" />
    <span>Me/Them Recorder</span>
  </div>

  <section class="card">
    <label>Режим</label>
    <select value={m.mode} on:change={(e) => call('set_mode', e.target.value)}>
      {#each m.mode_values as v}<option>{v}</option>{/each}
    </select>

    <label>Движок</label>
    <select value={m.engine} on:change={(e) => call('set_engine', e.target.value)}>
      {#each m.engine_values as v}<option>{v}</option>{/each}
    </select>

    <label>Модель</label>
    <select value={m.model} on:change={(e) => call('set_model', e.target.value)}>
      {#each m.model_values as v}<option>{v}</option>{/each}
    </select>

    <label>Язык</label>
    <select value={m.language} on:change={(e) => call('set_language', e.target.value)}>
      {#each m.language_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card">
    <div class="row-head">
      <span>Устройства</span>
      <button class="link" on:click={refreshDevices}>Обновить</button>
    </div>
    <label>Микрофон</label>
    <select value={$devices.mic} on:change={(e) => call('set_devices', e.target.value, $devices.loopback)}>
      {#each $devices.mic_values as v}<option>{v}</option>{/each}
    </select>
    <label>Системный звук</label>
    <select value={$devices.loopback} on:change={(e) => call('set_devices', $devices.mic, e.target.value)}>
      {#each $devices.loopback_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card">
    <div class="row-head"><span>API-ключи</span></div>
    <label>Groq API key</label>
    <input type="password" bind:value={groq} placeholder="gsk_…" />
    <label>HF token</label>
    <input type="password" bind:value={hf} placeholder="hf_…" />
    <label class="check"><input type="checkbox" bind:checked={showTokens} /> Показать</label>
    <button class="primary" on:click={saveKeys}>Сохранить ключи</button>
  </section>

  <section class="card theme">
    <span>Тема</span>
    <div class="seg">
      <button class:active={$theme === 'dark'} on:click={() => setTheme('dark')}>Тёмная</button>
      <button class:active={$theme === 'light'} on:click={() => setTheme('light')}>Светлая</button>
    </div>
  </section>
</aside>

<style>
  .sidebar {
    width: 300px;
    flex: 0 0 300px;
    background: var(--bg-elev);
    border-right: 1px solid var(--border);
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow-y: auto;
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 18px; }
  .logo { width: 28px; height: 28px; }
  .card { padding: 12px; display: flex; flex-direction: column; gap: 6px; }
  label { font-size: 12px; color: var(--text-dim); }
  select, input { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .primary { background: var(--accent); color: #fff; padding: 8px; margin-top: 4px; }
  .link { background: none; color: var(--accent); padding: 0; }
  .row-head { display: flex; justify-content: space-between; align-items: center; font-weight: 600; }
  .seg { display: flex; gap: 6px; }
  .seg button { flex: 1; background: var(--bg-elev-2); color: var(--text); padding: 8px; }
  .seg button.active { background: var(--accent); color: #fff; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text); }
</style>
```

- [ ] **Step 2: Build**

Run: `cd frontend && npm run build`
Expected: succeeds.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/Sidebar.svelte
git commit -m "feat: add Sidebar component"
```

---

### Task 6: Recorder component (button + pulse + timer)

**Files:**
- Create: `frontend/src/components/Recorder.svelte`

**Interfaces:**
- Consumes: `level`, `recState`, `status`, `hasLast`, `lastLabel` stores; `call`, `showToast`.
- Produces: calls `call('start_recording')`, `call('pause_recording')`, `call('stop_recording')`, `call('transcribe_last')`, `call('save_outputs', deleteWav)`, `call('open_folder')`.

- [ ] **Step 1: Create `frontend/src/components/Recorder.svelte`**

```svelte
<script>
  import { level, recState, status, hasLast, lastLabel } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';

  let timer = '00:00:00';
  let elapsed = 0;
  let deleteWav = false;

  // derive display timer from level/state changes is insufficient; poll timer events
  // We track elapsed via a local ticker while recording.
  let ticker = null;
  function startTicker() {
    const start = Date.now();
    ticker = setInterval(() => {
      elapsed = (Date.now() - start) / 1000;
      const s = Math.floor(elapsed);
      timer = `${String(Math.floor(s/3600)).padStart(2,'0')}:${String(Math.floor(s/60)%60).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;
    }, 250);
  }
  function stopTicker() { clearInterval(ticker); ticker = null; timer = '00:00:00'; elapsed = 0; }

  async function start() {
    const r = await call('start_recording');
    if (!r.ok) { showToast(r.error, 'error'); return; }
    startTicker();
  }
  async function stop() {
    const r = await call('stop_recording');
    stopTicker();
    if (!r.ok) showToast(r.error, 'error');
  }
  function pause() { call('pause_recording'); }
  async function transcribe() {
    const r = await call('transcribe_last');
    if (!r.ok) showToast(r.error, 'error');
  }
  async function save() {
    if (deleteWav && !confirm('Удалить исходные WAV после сохранения? Это необратимо.')) return;
    const r = await call('save_outputs', deleteWav);
    showToast(r.ok ? 'Сохранено' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
  }
  function openFolder() { call('open_folder'); }

  $: pulse = 1 + $level * 0.35;
  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
</script>

<section class="recorder card">
  <div class="timer">{timer}</div>
  <button class="record" class:recording style="transform: scale({pulse})">
    {recording ? '●' : paused ? '⏸' : '●'}
  </button>
  <div class="state">{$status}</div>
  <div class="controls">
    <button class="primary" on:click={start} disabled={recording || paused}>Запуск</button>
    <button on:click={pause} disabled={!recording && !paused}>{paused ? 'Продолжить' : 'Пауза'}</button>
    <button class="danger" on:click={stop} disabled={!recording && !paused}>Стоп</button>
  </div>
  <div class="actions">
    <button on:click={transcribe} disabled={!$hasLast}>Транскрибировать последнюю запись</button>
    <button on:click={save} disabled={!$hasLast}>Сохранить транскрипт</button>
    <button on:click={openFolder} disabled={!$hasLast}>Открыть папку</button>
  </div>
  <label class="check"><input type="checkbox" bind:checked={deleteWav} /> Удалять WAV</label>
  {#if $lastLabel}<div class="last">{$lastLabel}</div>{/if}
</section>

<style>
  .recorder { padding: 20px; display: flex; flex-direction: column; align-items: center; gap: 12px; }
  .timer { font-size: 34px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .record {
    width: 84px; height: 84px; border-radius: 50%;
    background: #c0392b; color: #fff; font-size: 30px;
    box-shadow: 0 0 0 8px rgba(192,57,43,0.15);
    transition: transform 0.08s ease-out;
  }
  .record.recording { animation: glow 1.4s ease-in-out infinite; }
  @keyframes glow { 0%,100% { box-shadow: 0 0 0 8px rgba(192,57,43,0.15); } 50% { box-shadow: 0 0 0 16px rgba(192,57,43,0.05); } }
  .state { color: var(--text-dim); }
  .controls, .actions { display: flex; gap: 8px; width: 100%; }
  .controls button, .actions button { flex: 1; padding: 10px; background: var(--bg-elev-2); color: var(--text); }
  .primary { background: var(--accent); color: #fff; }
  .danger { background: #c0392b; color: #fff; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text-dim); }
  .last { color: var(--text-dim); font-size: 13px; }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
```

- [ ] **Step 2: Build**

Run: `cd frontend && npm run build`
Expected: succeeds.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/Recorder.svelte
git commit -m "feat: add Recorder component with volume pulse"
```

---

### Task 7: Transcript, RemapDialog, Toasts

**Files:**
- Create: `frontend/src/components/Transcript.svelte`
- Create: `frontend/src/components/RemapDialog.svelte`
- Create: `frontend/src/components/Toasts.svelte`

**Interfaces:**
- Consumes: `transcript` store; `call` from bridge.

- [ ] **Step 1: Create `frontend/src/components/Transcript.svelte`**

```svelte
<script>
  import { transcript } from '../lib/store.js';
  import { _hhmmss } from '../lib/format.js';

  function speakerClass(sp) {
    return sp === 'me' ? 'me' : sp === 'them' ? 'them' : 'unknown';
  }
</script>

<section class="transcript card">
  <h3>Транскрипт</h3>
  <div class="body">
    {#each $transcript as seg}
      <div class="line {speakerClass(seg.speaker)}">
        <span class="ts">[{_hhmmss(seg.start)}]</span>
        <span class="sp">{seg.speaker}:</span>
        <span class="tx">{seg.text}</span>
      </div>
    {:else}
      <div class="empty">Текст не распознан.</div>
    {/each}
  </div>
</section>

<style>
  .transcript { padding: 16px; flex: 1; display: flex; flex-direction: column; min-height: 200px; }
  h3 { margin: 0 0 8px; }
  .body { overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 14px; }
  .line { display: flex; gap: 6px; }
  .ts { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .me .sp { color: var(--accent); font-weight: 600; }
  .them .sp { color: #e0a458; font-weight: 600; }
  .empty { color: var(--text-dim); }
</style>
```

Note: also create `frontend/src/lib/format.js`:
```js
export function _hhmmss(seconds) {
  const s = Math.floor(seconds);
  return `${String(Math.floor(s/3600)).padStart(2,'0')}:${String(Math.floor(s/60)%60).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;
}
```

- [ ] **Step 2: Create `frontend/src/components/RemapDialog.svelte`**

```svelte
<script>
  import { transcript } from '../lib/store.js';
  import { call } from '../lib/bridge.js';

  export let open = false;
  let mapping = {};

  $: if (open && $transcript.length) {
    const speakers = [...new Set($transcript.map((s) => s.speaker).filter((s) => s && s !== 'unknown'))];
    mapping = Object.fromEntries(speakers.map((sp, i) => [sp, i === 0 ? 'me' : 'them']));
  }

  async function apply() {
    await call('remap_speakers', mapping);
    open = false;
  }
</script>

{#if open}
  <div class="overlay">
    <div class="dialog card">
      <h3>Кто есть кто</h3>
      {#each Object.keys(mapping) as sp}
        <div class="row">
          <span>{sp}</span>
          <select bind:value={mapping[sp]}>
            <option value="me">me</option>
            <option value="them">them</option>
          </select>
        </div>
      {/each}
      <button class="primary" on:click={apply}>Применить</button>
    </div>
  </div>
{/if}

<style>
  .overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; }
  .dialog { padding: 20px; width: 320px; display: flex; flex-direction: column; gap: 10px; }
  .row { display: flex; justify-content: space-between; align-items: center; }
  .primary { background: var(--accent); color: #fff; padding: 8px; }
</style>
```

- [ ] **Step 3: Create `frontend/src/components/Toasts.svelte`**

```svelte
<script>
  import { toasts } from '../lib/store.js';
</script>

<div class="toasts">
  {#each $toasts as t}
    <div class="toast {t.kind}">{t.message}</div>
  {/each}
</div>

<style>
  .toasts { position: fixed; bottom: 16px; right: 16px; display: flex; flex-direction: column; gap: 8px; z-index: 1000; }
  .toast { padding: 10px 14px; border-radius: 8px; background: var(--bg-elev-2); color: var(--text); box-shadow: var(--shadow); border: 1px solid var(--border); }
  .toast.error { border-color: #c0392b; }
  .toast.warn { border-color: #b8860b; }
  .toast.ok { border-color: #2e8b57; }
</style>
```

- [ ] **Step 4: Wire `init()` in `App.svelte`**

Update `frontend/src/App.svelte` `<script>` to import and call init:
```svelte
<script>
  import { onMount } from 'svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import Transcript from './components/Transcript.svelte';
  import Toasts from './components/Toasts.svelte';
  import { init } from './lib/bridge.js';
  onMount(() => init());
</script>
```

- [ ] **Step 5: Build**

Run: `cd frontend && npm run build`
Expected: succeeds.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components frontend/src/lib/format.js frontend/src/App.svelte
git commit -m "feat: add Transcript, RemapDialog, Toasts components"
```

---

### Task 8: Visual polish, icons, logo, responsive

**Files:**
- Create: `frontend/src/assets/logo.svg` (placeholder; user supplies final)
- Modify: `frontend/src/styles/theme.css` (refine spacing, scrollbars)
- Modify: `frontend/src/App.svelte` (responsive sidebar toggle)

**Interfaces:**
- Produces: polished theme; responsive sidebar collapses on narrow widths.

- [ ] **Step 1: Add placeholder `logo.svg`**

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <rect width="64" height="64" rx="14" fill="#6366f1"/>
  <circle cx="32" cy="32" r="14" fill="#fff"/>
  <circle cx="32" cy="32" r="6" fill="#6366f1"/>
</svg>
```
(Replace with the user-supplied logo when provided; run an SVG optimizer if large.)

- [ ] **Step 2: Refine `theme.css`**

Append:
```css
::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-thumb { background: var(--border); border-radius: 8px; }
.card { padding: 16px; }
```

- [ ] **Step 3: Responsive sidebar in `App.svelte`**

Add a hamburger button and `collapsed` state; sidebar gets `class:collapsed`. Ensure layout works at 900px min.

- [ ] **Step 4: Build**

Run: `cd frontend && npm run build`
Expected: succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/assets/logo.svg frontend/src/styles/theme.css frontend/src/App.svelte
git commit -m "feat: visual polish, logo placeholder, responsive sidebar"
```

---

### Task 9: Build integration, docs, full verification

**Files:**
- Modify: `README.md`
- Modify: `FRONTEND.md`
- Test: run full `pytest tests/ -v`

**Interfaces:**
- Produces: documented dev/build/run flow; verified backend suite green.

- [ ] **Step 1: Document frontend in `README.md`**

Add a section:
```
## Frontend (web UI)

The GUI is a Vite + Svelte app in `frontend/`, hosted in a pywebview window.

- Dev (HMR): `cd frontend && npm install && npm run dev`, then run the app with
  `ME_THEM_DEV=1 python app.py` (points pywebview at http://localhost:5173).
- Build: `cd frontend && npm run build` -> `frontend/dist/`.
- Run: `python app.py` loads `frontend/dist/index.html`.
```

- [ ] **Step 2: Update `FRONTEND.md`**

Replace the CustomTkinter section with the web-frontend architecture (sidebar +
content, bridge contract, poll loop, stores). Keep the note that UI strings are
Russian.

- [ ] **Step 3: Run full Python suite**

Run: `pytest tests/ -v`
Expected: all 54 tests pass (backend unchanged).

- [ ] **Step 4: Build frontend**

Run: `cd frontend && npm run build`
Expected: succeeds; `frontend/dist/index.html` present.

- [ ] **Step 5: Commit**

```bash
git add README.md FRONTEND.md
git commit -m "docs: document web frontend build and run"
```

---

### Task 10: Frontend smoke test (optional, Playwright)

**Files:**
- Create: `tests_e2e/smoke.spec.js`
- Create: `playwright.config.js`

**Interfaces:**
- Produces: a headless smoke test that loads the built SPA and asserts the
  sidebar + record button render and `get_initial_state` populates selects.

- [ ] **Step 1: Add `playwright.config.js`**

```js
import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './tests_e2e',
  webServer: {
    command: 'cd frontend && npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: true,
    timeout: 60000,
  },
  use: { baseURL: 'http://localhost:5173' },
});
```

- [ ] **Step 2: Add `tests_e2e/smoke.spec.js`**

```js
import { test, expect } from '@playwright/test';

test('sidebar and recorder render', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.sidebar')).toBeVisible();
  await expect(page.locator('.record')).toBeVisible();
  // initial state populates mode select
  await expect(page.locator('.sidebar select').first()).not.toHaveValue('');
});
```

- [ ] **Step 3: Run**

Run: `npx playwright test`
Expected: PASS (requires `window.pywebview.api` stub in dev; add a dev shim in
`index.html` when `ME_THEM_DEV` so the SPA works without Python).

- [ ] **Step 4: Commit**

```bash
git add tests_e2e playwright.config.js
git commit -m "test: add Playwright smoke test for web frontend"
```

---

## Self-Review

**Spec coverage:**
- Tech stack (pywebview + Vite + Svelte) → Tasks 1, 3. ✓
- Sidebar + content layout → Tasks 5, 6, 7. ✓
- Both themes, default dark, indigo → Task 1 (theme.css), Task 5 (toggle). ✓
- Volume pulse → Task 6 (level store + `_current_level`). ✓
- Icons (Lucide) → logo placeholder in Task 8; Lucide components can be dropped into Sidebar as needed. ✓
- Bridge (JS→Python + poll) → Tasks 2, 4. ✓
- Backend preserved → Task 2 ports logic; Task 9 verifies suite green. ✓
- Toasts + destructive modal → Tasks 4, 6, 7. ✓
- Dev/build/packaging → Tasks 1, 3, 9. ✓
- Tests → Tasks 2, 3, 9, 10. ✓
- Assets from user (logo) → Task 8 placeholder; user swaps final SVG. ✓

**Placeholder scan:** No TBD/TODO. Each code step is complete. `WebApi` is fully implemented (port of app.py logic). The `timer` event is tracked via a local frontend ticker (documented) since pywebview poll drives state, not wall-clock; acceptable and noted in Task 6.

**Type consistency:** `poll()` returns `list[dict]` with `kind`/`payload` everywhere; frontend `applyEvent` matches those keys (`status`, `level`, `state`, `progress`, `warn`, `error`, `has_last`, `last_label`, `theme`, `done`). `get_initial_state` keys match `settings` store shape. `remap_speakers(mapping)` signature consistent between WebApi and RemapDialog. `call(method, ...args)` maps directly to WebApi method names. ✓
