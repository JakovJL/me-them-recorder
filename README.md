# Me/Them Recorder

**Record any call or meeting, get a clean transcript that already knows who said
what — you vs. everyone else — and turn it into a summary, action items, and
answerable notes. All on your own machine.**

In the spirit of Granola / Tactiq, but **local-first**: your audio is captured,
transcribed, and stored on your PC. Nothing leaves the machine unless you
explicitly ask for a cloud summary.

<!-- screenshot: main recorder window -->
<!-- ![Me/Them Recorder — recording](docs/images/recorder.png) -->

## Why you'll like it

- **You vs. them, automatically.** In Call mode your microphone is `me` and the
  system sound is `them`, so the speaker split is 100% accurate — no guessing.
- **Private by default.** Transcribe fully offline on your GPU (WhisperX). Cloud
  is optional and opt-in.
- **See it live.** Watch the transcript build in a drawer *while* you record.
- **From talk to notes.** One click turns a meeting into a summary, decisions,
  tasks, key questions, and timestamped chapters.
- **Ask your meeting.** Type a question and get an answer grounded in the
  transcript, with the exact quote and timestamp.
- **Keeps your history.** Every saved meeting is searchable and re-openable.
- **Bilingual UI.** English and Russian, switchable at runtime.

<!-- screenshot: summary / Q&A workspace -->
<!-- ![Summary and Q&A](docs/images/workspace.png) -->

## What it can do

- **Two capture modes** — *Call* (mic + system sound, perfect me/them split) and
  *Room* (single mic, speakers separated by pyannote diarization).
- **Two transcription engines** — *Local* (WhisperX, GPU, offline) or *Groq*
  (cloud, very fast).
- **Live semi-streaming transcription** in Call mode (tunable window size),
  followed after Stop by a separate high-quality pass over the continuous WAV
  tracks. The live draft stays visible until the final text replaces it.
- **Meeting analysis & Q&A** via free or paid OpenRouter models (opt-in).
- **Meeting history** — searchable list of saved transcripts with one-click
  restore.
- **Live audio health meters** and a persistent warning if a channel is silent
  or missing, so an incomplete recording never looks successful.
- **Output** — `.txt` and `.json` transcripts, plus optional `.summary.md` and
  `.analysis.json`.

## Get started (Windows)

1. Run **`MeThemRecorder-<version>-Setup.exe`**.
2. It installs for the current user, adds a Start-menu entry, and offers a
   desktop shortcut. No Python, Node.js, or CUDA Toolkit needed on the target
   machine.
3. Launch **Me/Them Recorder** from the Start menu.

Requirements: Windows 10 22H2 (64-bit) or later. The local engine needs a
supported NVIDIA GPU/driver; Groq transcription works without a local GPU. Whisper
and diarization models download to your user profile on first use.

> The alpha installer is not code-signed yet, so Windows SmartScreen may show an
> unknown-publisher warning.

## How to use it

1. Pick a **mode** (Call / Room) and **engine** (Local / Groq).
2. Choose your **microphone**. In Call mode, system sound defaults to **Auto**
   (follows the current Windows output).
3. Press **● Start**, talk, then **■ Stop** — the recording saves and
   transcribes automatically. With live transcription enabled, its draft stays
   visible while the app creates the final version from the saved WAV tracks.
4. **Save transcript** to write `.txt` + `.json`.
5. *(Optional)* Add an OpenRouter key in Settings, then **Create meeting
   summary** and **Ask a question** about the transcript.
6. Open **Meeting history** to search and reopen past meetings.

Cloud keys (Groq / Hugging Face / OpenRouter) are entered in **Settings → API
keys** and stored in a private, git-ignored `.env`. Hugging Face is only needed
for Room-mode diarization; Groq only for the Groq engine; OpenRouter only for
summaries and Q&A.

With Groq live transcription, live chunks and the final WAV tracks are uploaded
separately. This improves the final result but uses additional Groq API requests.

<!-- screenshot: settings dialog -->
<!-- ![Settings](docs/images/settings.png) -->

## Output format

`output/meeting_2026-07-14_14-30.txt`:
```
[00:00:03] me   : Привет, как дела?
[00:00:07] them : Хорошо, спасибо. А у тебя?
```

`output/meeting_2026-07-14_14-30.json`:
```json
[
  {"start": 3.0, "end": 5.4, "speaker": "me", "text": "Привет, как дела?", "confidence": 0.92}
]
```

Optional analysis adds `meeting_….summary.md` and `meeting_….analysis.json`
without changing the transcript files.

## Limitations

- **Meeting analysis and Q&A are cloud-only** (opt-in, via OpenRouter). A fully
  local LLM backend is not implemented yet.
- **Live transcription** is Call-mode only; realtime streaming for Room mode is
  not implemented. Shorter live chunks update sooner but have less speech
  context and therefore usually produce a lower-quality draft; 30–60 seconds is
  recommended. Saving, WAV cleanup, analysis, and Q&A remain unavailable until
  the final WAV transcription succeeds.
- **Clock drift** between mic and loopback can reach ~50 ms per hour on long
  meetings; it is compensated but not perfectly.
- **Bluetooth HFP** headsets expose no loopback — the app warns when selected.

---

## For developers

Source development needs **Python 3.12**, **Node.js LTS**, and an NVIDIA GPU with
a current driver for the local engine.

```powershell
.\Install.cmd        # creates .venv, installs CUDA deps, builds frontend, makes shortcuts
python app.py        # run (loads frontend/dist)
ME_THEM_DEV=1 python app.py   # dev: loads the Vite dev server (run `npm run dev` in frontend/)
launch.bat           # run with a visible console for diagnostics
```

```bash
pytest tests/ -v     # 198 tests; Groq/HF/OpenRouter are mocked (no network/model downloads)
tools/review.sh      # review the staged diff before committing
```

```powershell
.\BuildRelease.cmd   # canonical clean Windows release (PyInstaller onedir + Inno Setup)
```

**Repository layout:**

```
app.py              entry point → gui.host.run()
gui/                pywebview host (host.py) + web bridge (web_api.py)
frontend/           Vite + Svelte 5 web UI (recorder + transcript/summary/Q&A workspace)
config.py           paths, sample rates, constants, APP_VERSION
settings.py         per-user settings.json
credentials.py      API tokens in private .env
storage.py          frozen writable paths + legacy-state migration
audio/              device enumeration, capture, WAV I/O
transcribe/         WhisperX + Groq engines, pipeline, live transcription
diarize/            pyannote diarization, merge, me/them assignment
analysis/           optional OpenRouter meeting analysis + Q&A
output.py           transcript + analysis file writing, WAV cleanup
logger.py           rotating logs (logs/app.log)
tests/              pytest suite
tools/ | packaging/ installers, release builder, review gate, Inno Setup
```

Verified stack: Windows 11, Python 3.12, NVIDIA CUDA 12.1 (RTX 3050 class),
`torch 2.3.1+cu121`, `whisperx 3.3.1`, `pyannote.audio 3.3.2`. All versions are
pinned in `requirements.txt`. Deeper docs: [`ARCHITECTURE.md`](./ARCHITECTURE.md),
[`FRONTEND.md`](./FRONTEND.md), [`BACKEND.md`](./BACKEND.md), and
[`AGENTS.md`](./AGENTS.md).

## Status

Current release: **v0.1.0-alpha.56** (the single source of truth is
`config.APP_VERSION` — keep this line in sync with it). Authenticode signing and
clean-machine release certification are still pending.
