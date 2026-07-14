# AGENTS.md — Guide for AI coding agents

This file orients any coding agent (Claude Code, Codex, Cursor, Copilot, etc.)
working in this repository. It is the entry point — follow the links to the
deeper docs before changing the relevant area.

## What this project is

**Me/Them Recorder** is a Windows desktop app that records audio (microphone +
system/loopback sound, or a single mic), transcribes it, and saves the text in
a `me/them` speaker split. Think Granola / Tactiq, but local-first.

- Current release: **v0.1.0-alpha** (Stages 0–5 complete; a PyInstaller build is
  a separate, not-yet-done task).
- Platform: Windows 11, Python 3.12, NVIDIA GPU with CUDA 12.1 (RTX 3050 class).

## Stack

- **GUI:** A web frontend (Vite + Svelte 5) hosted in a `pywebview` window.
  `app.py` is a thin entry that calls `gui.host.run()`; `gui/web_api.py` is the
  `pywebview` js_api bridge (ports the former CustomTkinter `App` logic, no
  tkinter). Transcription runs in a background daemon thread.
- **Audio capture:** `sounddevice` + `PyAudioWPatch` (WASAPI loopback).
- **Transcription:** WhisperX (local, GPU) **or** Groq API (cloud).
- **Diarization:** pyannote.audio (Room mode only).
- **Output:** `.txt` + `.json` transcripts.

## Quickstart

```bash
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install --index-url https://download.pytorch.org/whl/cu121 `
    torch==2.3.1+cu121 torchaudio==2.3.1+cu121
pip install -r requirements.txt
python app.py
```

Full details and the verified version table are in `README.md`.

## Tests

```bash
pytest tests/ -v      # 59 tests; Groq is mocked, no network/model downloads
```

## Repository map

| Path | Responsibility |
|---|---|
| `app.py` | Thin entry → `gui.host.run()` (starts the pywebview window) |
| `gui/` | `host.py` (pywebview window) + `web_api.py` (js_api bridge), no tkinter |
| `frontend/` | Vite + Svelte 5 web UI (sidebar, recorder, transcript, toasts) |
| `config.py` | Paths, constants, engine/mode metadata |
| `settings.py` | `settings.json` load/save (user prefs) |
| `credentials.py` | API tokens in git-ignored `.env` |
| `audio/` | Device enumeration, `RecordingSession`, WAV I/O |
| `transcribe/` | `pipeline`, WhisperX + Groq engines, params, fallback |
| `diarize/` | pyannote diarization, merge, me/them assignment |
| `output.py` | Write `.txt`/`.json`, optional WAV cleanup |
| `logger.py` | Rotating logs (`logs/app.log`) |
| `tests/` | pytest suite (59 tests) |
| `tools/review.sh` | Pre-commit review gate |

## Deeper docs (read before changing the relevant area)

- **Architecture & data flow:** [`ARCHITECTURE.md`](./ARCHITECTURE.md)
- **GUI / frontend:** [`FRONTEND.md`](./FRONTEND.md)
- **Processing / backend:** [`BACKEND.md`](./BACKEND.md)
- **User-facing overview:** [`README.md`](./README.md)

## Conventions (follow these)

- **Code is English; UI strings and many in-code comments are Russian.** When
  editing the GUI, keep user-facing labels Russian. New code uses English
  identifiers and English comments.
- **Commit messages are English** with a conventional prefix:
  `Stage N: …`, `fix: …`, `docs: …`, `feat: …`.
- **Review gate:** run `tools/review.sh` on the staged diff before committing.
- **Never commit** `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, or
  `.env` — they are git-ignored and very large.
- **Don't force-push** `main` unless the user explicitly asks (history was
  rewritten once during the alpha; that is done).
- Match the existing style: 4-space indentation, `from __future__ import
  annotations`, dataclasses for data. No external linters are configured yet.
