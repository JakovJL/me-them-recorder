# Me/Them Recorder

An app in the spirit of **Granola** / **Tactiq**: it records audio (microphone +
system sound, or a single microphone), transcribes it, and saves the text in a
`me/them` format.

## Features

- **Start / Stop / Pause** — timed recording
- Two modes:
  - **Call** — microphone = `me`, system sound = `them` (100% accurate split)
  - **Room** — single microphone, diarization (who said what) via pyannote
- Two transcription engines:
  - **Local** (WhisperX, GPU) — private, offline
  - **Groq API** (whisper-large-v3-turbo) — fast, but audio is sent to the cloud
- Language: `auto` / `ru` / `en` (selectable in the GUI)
- Manual speaker reassignment after diarization
- **Settings** dialog: API-key CRUD with per-key verification (Groq + HF),
  theme toggle, WAV-deletion option
- Output: `.txt` (`[00:00:03] me: ...`) + `.json` with timestamps and confidence
- Optional WAV deletion after transcription (like Granola)

## Installation

Requires **Python 3.12** (not 3.14 — there are no wheels for torch/whisperx/
pyannote) and an NVIDIA GPU with CUDA 12.1 (RTX 3050 or newer is enough).

```bash
# 1. Python 3.12 virtual environment
py -3.12 -m venv .venv
.venv\Scripts\activate

# 2. Install torch with CUDA 12.1 first (important — separate index):
pip install --index-url https://download.pytorch.org/whl/cu121 \
    torch==2.3.1+cu121 torchaudio==2.3.1+cu121

# 3. Remaining dependencies:
pip install -r requirements.txt

# 4. PyAudioWPatch is installed from requirements and provides WASAPI loopback.
```

### Tokens

Keys can be entered directly in the app and saved with **"Save keys"**. They are
stored in the local `.env`, which is excluded from Git. For development they can
also be filled in manually in a copy of `.env.example`:

```
GROQ_API_KEY=...      # https://console.groq.com/keys  (Groq engine only)
HF_TOKEN=...          # https://huggingface.co/settings/tokens  (for diarization)
```

For **pyannote / WhisperX diarization**, accept the model terms once:
- https://huggingface.co/pyannote/speaker-diarization-3.1
- https://huggingface.co/pyannote/segmentation-3.0

## Running

```bash
python app.py
```

## Frontend (web UI)

The GUI is a **Vite + Svelte** single-page app hosted in a `pywebview` window
(Edge WebView2 on Windows 11). All recording/transcription logic stays in
Python; the frontend talks to it through a small bridge (`gui/web_api.py`).

- **Dev (HMR):** `cd frontend && npm install && npm run dev`, then run the app
  with `ME_THEM_DEV=1 python app.py` (points pywebview at `http://localhost:5173`).
- **Build:** `cd frontend && npm run build` → `frontend/dist/`.
- **Run:** `python app.py` loads `frontend/dist/index.html` (no network at runtime).

## Usage

1. Select **mode** (Call / Room) and **engine** (Local / Groq)
2. Select the **microphone** (and **system sound** for Call mode)
3. Select the **language** (`auto` / `ru` / `en`)
4. When using Groq, enter the API key (in **Settings**); for diarization enter the HF token
5. Press **● Start** — recording begins, the timer ticks
6. **■ Stop** — the recording is saved to `recordings/` and transcription starts
   automatically
7. The text appears in the window; the **💾 Save** button creates `.txt` + `.json`
   in `output/`
8. In Room mode, after transcription you will be offered to reassign speakers

## Output format

`output/meeting_2026-07-14_14-30.txt`:
```
[00:00:03] me   : Привет, как дела?
[00:00:07] them : Хорошо, спасибо. А у тебя?
[00:00:10] me   : Тоже неплохо.
```

`output/meeting_2026-07-14_14-30.json`:
```json
[
  {"start": 3.0, "end": 5.4, "speaker": "me", "text": "Привет, как дела?", "confidence": 0.92}
]
```

## Structure

```
app.py              entry point → gui.host.run()
gui/                pywebview host (host.py) + web bridge (web_api.py)
frontend/           Vite + Svelte web UI (TopBar, Sidebar, Recorder, Transcript, RightSidebar, SettingsDialog)
frontend/src/lib/   bridge.js (pywebview calls), store.js (Svelte stores), recorder.js (timer/controls)
credentials.py      API tokens in git-ignored .env (load/save/verify/delete)
config.py           paths, sample rates, defaults
settings.py         settings.json (load/save)
logger.py           rotating logging (logs/app.log, 5MB x 3)
audio/              devices, capture, preprocessing, WAV I/O
transcribe/         WhisperX, Groq, anti-hallucination params, pipeline, fallback
diarize/            pyannote, merge, me/them assignment
output.py           .txt + .json, WAV deletion
tests/              smoke tests
```

## Working version set (verified)

Platform: **Windows 11, Python 3.12.0, NVIDIA RTX 3050 Ti Laptop (CUDA 12.1)**.

| Component | Version |
|---|---|
| torch | 2.3.1+cu121 |
| torchaudio | 2.3.1+cu121 |
| faster-whisper | 1.1.0 (pulls in whisperx) |
| whisperx | 3.3.1 |
| ctranslate2 | 4.4.0 |
| pyannote.audio | 3.3.2 |
| transformers | 4.48.3 |
| numpy | 1.26.4 |
| sounddevice | 0.5.5 |
| soundfile | 0.12.1 |
| groq | 1.5.0 |
| matplotlib | 3.11.0 (required by pyannote.audio at import) |

All versions are pinned in `requirements.txt`.

## Development

**Review gate before committing** (via `cmdc`):
```bash
git add ...
tools/review.sh          # review staged diff -> LGTM or a list of findings
git commit -m "..."
```

**Tests:**
```bash
pytest tests/ -v         # 82 tests; Groq/HF are mocked, no network/model downloads
```

## Distribution (PyInstaller) — not done

Building a single `.exe` is tracked separately: a bundle with torch+CUDA is
~1.5–2 GB, which makes moving the CUDA DLLs to a machine without the
CUDA-Toolkit problematic. For now, running from the venv is recommended. A
standalone build is a separate task if needed.

## Limitations

- **Streaming / realtime** is not implemented — recording and transcription are
  sequential. Realtime transcription is a possible future extension.
- **Clock drift**: the mic and loopback are independent clocks; for meetings
  over an hour, drift of up to ~50 ms is possible. It is compensated using
  chunk timestamps, but not perfectly.
- **Bluetooth HFP**: hands-free headsets do not provide loopback — the app warns
  when such a device is selected.
- **Groq overlap**: chunking uses a 2-second overlap; duplicates at the seams
  are removed by a heuristic (`_dedupe_overlap`), but not perfectly.

## Status

✅ Stages 0–5 complete: recording, transcription (WhisperX/Groq), diarization,
   output, version pinning.
📦 Current release: **v0.1.0-alpha.6** — all five stages led to this version.
   The canonical number lives in `config.APP_VERSION`; keep this line in sync with it.
   The PyInstaller build is a separate task.
