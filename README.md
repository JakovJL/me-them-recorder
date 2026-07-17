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
- Automatic system-output tracking plus separate live mic/system health meters
- Persistent warning when a recording channel is missing or too quiet
- Native Windows taskbar identity and branded desktop shortcut without a
  console window
- One-click Windows installation with automatic frontend build and branded
  project/desktop shortcuts
- WAV-storage meter with a red warning above 5 GiB and confirmed cleanup
- Idempotent Stop handling: a slow save cannot create duplicate WAV pairs or
  launch duplicate transcription
- One transcription job at a time, with a persistent retryable error state
- Transcript output remains saveable while optional summary or Q&A work runs;
  a check icon appears only after `.txt` and `.json` are written successfully
- Manual speaker reassignment after diarization
- Optional **meeting analysis through free or paid OpenRouter models**: summary,
  decisions, tasks/assignees, key questions, and timestamped chapters
- **Questions about the transcript** with follow-up history and supporting
  speaker/timestamp excerpts; unsupported answers are marked as not found
- Bounded automatic retries when an OpenRouter endpoint returns a temporary
  network error, malformed structured result, or empty model answer
- **Settings** dialog: API-key CRUD with per-key verification (Groq + HF +
  OpenRouter), three focused sections for AI models, service access, and app
  preferences; complete searchable free/paid text-model list with filtering and
  sorting, current per-million-token prices plus random/manual selection,
  explicit data-policy consent, theme toggle, and WAV-deletion option. All
  accepted preferences are saved immediately and restored after restart
- Output: `.txt` (`[00:00:03] me: ...`) + `.json` with timestamps and confidence
- Optional WAV deletion after transcription (like Granola)

## Installation

Requires **Python 3.12** (not 3.14 — there are no wheels for torch/whisperx/
pyannote), an installed **Node.js LTS**, and an NVIDIA GPU with a current driver
(RTX 3050 or newer is enough).

### One-click installation

Double-click **`Install.cmd`** in the project folder. It automatically:

1. verifies Python 3.12 and Node.js;
2. creates or reuses `.venv`;
3. installs PyTorch/torchaudio for CUDA 12.1;
4. installs `requirements.txt`;
5. installs and builds the Svelte frontend;
6. creates `Me Them Recorder.lnk` with the app logo in both the project folder
   and on the desktop.

The generated `.lnk` is intentionally not stored in Git because a Windows
shortcut contains the absolute path of the current computer. Re-running
`Install.cmd` repairs the installation and refreshes both shortcuts.

### Manual installation

```powershell
# 1. Python 3.12 virtual environment
py -3.12 -m venv .venv

# 2. Install torch with CUDA 12.1 first (important — separate index):
.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu121 `
    torch==2.3.1+cu121 torchaudio==2.3.1+cu121

# 3. Remaining dependencies:
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 4. Build frontend:
Set-Location frontend
npm ci
npm run build
Set-Location ..

# 5. Generate project and desktop shortcuts:
powershell -ExecutionPolicy Bypass -File tools/create_shortcut.ps1 `
    -ShortcutPath ".\Me Them Recorder.lnk"
powershell -ExecutionPolicy Bypass -File tools/create_shortcut.ps1
```

### Tokens

Keys can be entered directly in the app and saved with **"Save keys"**. They are
stored in the local `.env`, which is excluded from Git. For development they can
also be filled in manually in a copy of `.env.example`:

```
GROQ_API_KEY=...      # https://console.groq.com/keys  (Groq engine only)
HF_TOKEN=...          # https://huggingface.co/settings/tokens  (for diarization)
OPENROUTER_API_KEY=... # https://openrouter.ai/settings/keys  (summaries and Q&A)
```

For **pyannote / WhisperX diarization**, accept the model terms once:
- https://huggingface.co/pyannote/speaker-diarization-3.1
- https://huggingface.co/pyannote/segmentation-3.0

## Running

After installation, double-click **`Me Them Recorder.lnk`** in the project
folder or on the desktop. Both shortcuts launch without a console window and
use the bundled logo.

For diagnostics with a visible console, use:

```bat
launch.bat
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
2. Select the **microphone**. In Call mode, **system sound** defaults to
   `Auto`, which follows the current Windows output; a fixed endpoint can still
   be selected manually.
3. Select the **language** (`auto` / `ru` / `en`)
4. When using Groq, enter the API key (in **Settings**); for diarization enter the HF token
5. Press **● Start** — recording begins, the timer ticks
6. **■ Stop** — the recording is saved to `recordings/` and transcription starts
   automatically. While the 48 kHz PCM-16 WAV is being written, the UI shows
   a separate saving state and repeated Stop clicks are ignored.
7. The text appears in the window; the **Save transcript** button creates
   `.txt` + `.json` in `output/`. It remains available while a summary or Q&A
   runs in the background and changes to a check after a successful save.
8. Optionally add an OpenRouter key and press **Create meeting summary**. Only
   then is the timestamped transcript sent to OpenRouter; the default
   `openrouter/free` router remains the default. Settings loads compatible free
   and paid text-result models, groups them separately, and provides search plus
   free/paid and name/reliability/context/price sorting controls. Models without
   strict JSON support remain available in a validated compatibility mode. Current
   input/output prices are shown per million tokens. Selecting a paid model requires
   confirmation; manual model ID input remains available. Long transcripts can require several
   requests, so the final charge depends on both transcript and response length.
   If OpenRouter reports no endpoint for `Free model training`, enable the
   explicit data-processing consent in app settings and allow free-model
   training in the linked OpenRouter Privacy Settings.
9. Save the analysis as `.summary.md` + `.analysis.json` if needed
10. Press **Ask a question** in the transcript, enter a question, and inspect
    the supporting timestamped excerpts. Enter sends; Shift+Enter adds a line.
11. In Room mode, after transcription you can reassign speakers

The timer is driven by the recording session, so paused time is not counted.
Configuration controls are locked during recording, transcription, analysis,
and transcript Q&A.

### Audio safeguards

Call mode shows separate live meters for the microphone and system sound. A
channel with no callback data is marked after 3 seconds; 15 seconds below
-50 dBFS is shown as a weak-signal warning. Recording and automatic
transcription continue, but an empty channel leaves a persistent warning on the
transcript so an incomplete result cannot look successful.

`settings.json` stores the selected recording mode, transcription engine and
Whisper/Groq model, OpenRouter model, language, microphone and loopback,
`loopback_auto`, delete-WAV preference, privacy consent, and theme. Every
accepted change is written immediately with an atomic file replacement and is
restored through the real desktop bridge on the next launch; normal window close
saves the same state once more. The browser-only development API is compiled out
of production and cannot replace stored values with its defaults.
If the settings file cannot be written, the app keeps the change for the current
session and shows a warning instead of interrupting the settings screen.
Old settings files gain missing defaults automatically. Selecting a concrete
loopback device sets `loopback_auto` to `false` without changing the existing
`loopback_device` identity format. `openrouter_model` defaults to
`openrouter/free`. Before the model picker saves a paid ID, it displays a cost
warning and asks for confirmation. Loading the current public model catalogue
does not send a transcript or require an OpenRouter key. Catalogue prices can
change; OpenRouter billing is authoritative.
`openrouter_allow_data_collection` defaults to `false`. When disabled,
OpenRouter requests use `data_collection=deny`; enabling it requires a warning
confirmation because a free provider may retain the transcript or use it for
training. A stricter OpenRouter account setting still takes precedence.
The selected `theme` (`dark` or `light`) is persisted across application
restarts; old settings files default to `dark`.

### Recording storage

The sidebar shows the total size of source `recordings/*.wav` files against a
5 GiB warning level. It turns red above that level and shows the folder path.
**Clear WAV** asks for confirmation and removes only WAV files from
`recordings/`; saved `.txt`/`.json` results in `output/` are untouched. Cleanup
is disabled while recording, transcription, analysis, or Q&A is active.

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

Optional analysis creates two additional files without changing the transcript
formats: `meeting_….summary.md` and `meeting_….analysis.json`.

## Structure

```
app.py              entry point → gui.host.run()
Install.cmd         one-click Windows dependency/frontend/shortcut installer
launch.bat          console launcher for diagnostics
gui/                pywebview host (host.py) + web bridge (web_api.py)
frontend/           Vite + Svelte web UI (recorder plus tabbed transcript/summary/Q&A workspace)
frontend/src/lib/   bridge.js (pywebview calls), store.js (Svelte stores), recorder.js (controls), meeting.js (timestamp navigation)
tools/              install.ps1 + review gate + branded shortcut generator
credentials.py      API tokens in git-ignored .env (load/save/verify/delete)
config.py           paths, sample rates, defaults
settings.py         settings.json (load/save)
logger.py           rotating logging (logs/app.log, 5MB x 3)
audio/              devices, capture, preprocessing, WAV I/O
transcribe/         WhisperX, Groq, anti-hallucination params, pipeline, fallback
diarize/            pyannote, merge, me/them assignment
analysis/           optional OpenRouter meeting analysis and transcript Q&A
output.py           transcript .txt/.json + analysis .md/.json, WAV deletion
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
pytest tests/ -v         # 137 tests; Groq/HF/OpenRouter are mocked, no network/model downloads
```

## Distribution (PyInstaller) — not done

Building a single `.exe` is tracked separately: a bundle with torch+CUDA is
~1.5–2 GB, which makes moving the CUDA DLLs to a machine without the
CUDA-Toolkit problematic. For now, running from the venv is recommended. A
standalone build is a separate task if needed.

## Limitations

- **Meeting analysis and Q&A are cloud-only in this release:** they are opt-in
  and use a selected OpenRouter model. Free models can be unavailable or rate
  limited; paid models consume the user's OpenRouter balance. A fully local LLM
  backend is not implemented yet.
- **Streaming / realtime** is not implemented — recording and transcription are
  sequential. Realtime transcription is a possible future extension.
- **Clock drift**: the mic and loopback are independent clocks; for meetings
  over an hour, drift of up to ~50 ms is possible. It is compensated using
  chunk timestamps, but not perfectly.
- **Bluetooth HFP**: hands-free headsets do not provide loopback — the app warns
  when such a device is selected.
- **Groq overlap**: a continuous speech span that crosses a 600-second boundary
  uses a 2-second overlap; duplicates at the seam are removed by a heuristic
  (`_dedupe_overlap`), but not perfectly.

## Status

✅ Stages 0–5 complete: recording, transcription (WhisperX/Groq), diarization,
   output, version pinning.
📦 Current release: **v0.1.0-alpha.29** — restores persisted preferences only
   after the real desktop bridge is ready, so selected AI models and other
   settings are no longer replaced by browser-development defaults at startup.
   The canonical number lives in `config.APP_VERSION`; keep this line in sync with it.
   The PyInstaller build is a separate task.
