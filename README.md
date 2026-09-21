# Me/Them Recorder

**Record any call or meeting, get a clean transcript that already knows who said
what — you vs. everyone else — and turn it into a summary, action items, and
answerable notes. All on your own machine.**

In the spirit of Granola / Tactiq, but **local-first**: your audio is captured,
transcribed, and stored on your PC. Nothing leaves the machine unless you
explicitly choose cloud transcription, summary, or Q&A.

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
- **Plug your meetings into AI assistants.** One click registers a local,
  read-only MCP server (stdio) that lets Claude Desktop or Cursor list,
  search, and quote your saved meetings. The server itself never sends
  anything anywhere — though a connected cloud assistant will, of course,
  process what it reads with its own model.
- **Ask during the call.** While live transcription is running, ask a question
  about the draft right from the recorder drawer; the answer stays in the
  meeting's Questions tab, and the whole Q&A chat is saved with the meeting
  like the summary.
- **Keeps your history.** Every saved meeting is searchable by title, date,
  text, speaker, and the model that transcribed it, re-openable, directly
  copyable, and exportable to Markdown. Each row names the engine and model that
  produced its transcript.
- **Nothing gets missed.** Warnings and errors also land in a session message log
  behind the titlebar chip, so one you looked away from is still there after the
  banner disappears.
- **Reusable glossary templates.** Save canonical names and technical terms
  with alternate spellings, apply them before transcription, clean an existing
  transcript with preview and Undo, or re-transcribe while source audio exists.
  One hub manages the global list and every template, the Recorder opens the
  same editor for the current meeting, and a live terms/prompt-budget counter
  warns before the 1024-character prompt budget starts dropping terms.
- **15 interface languages.** English, Russian, German, Spanish, French,
  Portuguese, Chinese, Japanese, Korean, Turkish, Italian, Polish, Ukrainian,
  Indonesian, and Vietnamese are switchable at runtime.

<!-- screenshot: summary / Q&A workspace -->
<!-- ![Summary and Q&A](docs/images/workspace.png) -->

## What it can do

- **Three capture modes** — *Call* (mic + system sound, perfect me/them split),
  *Room* (single mic, speakers separated by pyannote), and *Online room* (your
  mic plus system sound, with remote participants separated by pyannote).
- **Four transcription engines** — *Local* (WhisperX, offline), *Groq*
  (cloud, very fast), *Nemotron* (fast local: instant streaming draft on
  any GPU or the processor, then a faster-than-realtime offline decode after
  Stop; on Room recordings the final falls back to the Whisper pipeline
  because speaker separation needs it), and *Parakeet/GigaAM* (final-only
  offline native: Parakeet TDT 0.6B v3 in 25 European languages, Parakeet
  v2/110M in English, or Russian GigaAM, decoded after Stop by the same small
  native sidecar — Call needs neither the Torch runtime nor a Whisper model,
  while Room/Online pair it with pyannote). Pick them in one sidebar flow — a
  **Type** segment (Local/Cloud) and one grouped **Model** list (WhisperX
  sizes, Nemotron quants, and the Parakeet/GigaAM offline models under Local,
  Groq under Cloud); the picked model
  decides the engine and its live behavior, and each local engine is
  remembered when you switch to Cloud and back. Local Runtime offers CUDA/NVIDIA GPU
  and CPU variants; CPU uses an efficient int8 path and supports Call mode
  only.
- **Choose how live text appears** in Call and Online room modes: WhisperX and
  Groq run the existing periodic chunks or stay Off, while a Nemotron quant
  always streams (true native streaming, selected as the sidebar Model).
  Streaming keeps one model loaded with independent
  `Me` (microphone) and `Them` (system audio) states; Online room combines remote
  voices under `Them`, while Room remains a post-Stop diarization workflow.
  Stop immediately freezes capture, the timer, and controls, then produces a
  complete **Quick transcript**. On the Nemotron engine the post-Stop default
  instead runs a fast **offline decode** of the saved tracks (a better draft,
  honestly labeled — one click on **Improve** still reaches full WhisperX/Groq
  accuracy with a glossary); Ask offers three actions: keep the quick draft,
  run the offline decode, or Improve. Ask, always improve, or keep Quick is
  the user's choice on every engine. **Improve transcript** can later re-run
  WhisperX/Groq from retained
  source audio with no glossary, the current meeting glossary, or a template,
  and optional supported speaker separation — or replay a downloaded Nemotron
  quant as an improved draft without glossary or speaker separation
  (Call/Online keep their channel split; a Room meeting cannot get its speaker
  names back). Quick stays usable unless and until
  the improved result succeeds. Concurrent Start actions from the button,
  keyboard, or global hotkey are admitted only once, so they cannot launch
  competing capture and native-streaming workers.
  If writing source audio fails, the stopped recording remains frozen in memory:
  the recorder shows **Retry**, does not start transcription or another meeting,
  and refuses a normal app exit until the same buffers are saved successfully.
  Any track that already completed its atomic write is kept instead of deleted.
  Long final passes show an indeterminate processing pulse while a model or
  cloud chunk is still running instead of leaving an old percentage on screen.
  The final Call/Online pass skips a channel that contains only raw digital
  silence or very low room tone, preventing Whisper from inventing lines on an
  unused input while preserving quiet speech and short closing replies. When a
  Quick draft gives concrete Russian-language evidence, an Auto Improve pass
  reuses that hint instead of misdetecting code-mixed Russian as English; other
  Cyrillic languages remain on automatic detection.
  Consecutive Local Online/Room improvements keep only the main Whisper ASR
  model hot: temporary alignment and pyannote CUDA allocations are released
  before and after each full operation, preventing a prior diarization pass
  from exhausting a 4 GB GPU on the next recording. Installed builds terminate
  the backward-compatible Local Runtime v3 worker after diarization so its
  process-owned CUDA cache is released without a multi-gigabyte runtime rebuild.
  An active re-transcription can be stopped from the same progress panel: the
  previous transcript and meeting context return immediately, late worker
  results are discarded, and source audio stays available for retry.
- **Selectable source-audio storage** — Settings → General offers compact
  Ogg Opus (recommended/default), lossless FLAC, or uncompressed WAV. Existing
  recordings remain readable and are never converted automatically.
- **Transcribe an existing audio file** — pick any WAV/FLAC/OGG/Opus/MP3/M4A/AAC/WMA/AIFF
  file from the idle recorder and transcribe it directly. When a downloaded
  pyannote model and a GPU runtime are available, a toggle splits speakers into
  `me`/`them`; otherwise it transcribes as plain text, so even a Groq/Call setup
  with no local models can import audio. The chosen file is copied into the
  recordings folder so retry, save, and cleanup work just like a real recording.
  After Room/Online-room/import transcription, every detected voice is shown separately as
  **Speaker 1**, **Speaker 2**, **Speaker 3**, and so on, and can be renamed in
  one editor. An unsplit import honestly shows one speaker because it contains
   no diarization boundaries. Before a Room or Online-room recording or split import, **Maximum
  speakers** can stay on Auto or cap pyannote at 2–10 voices; short phone calls
  usually benefit from a cap of 2. A failed speaker-separation pass keeps the
  plain transcript and shows an explicit warning instead of silently pretending
  that diarization succeeded. Names remain attached to that meeting.
  The same picker also supports **multi-select batch transcription**: choose
  several audio files at once and each is transcribed in turn through its own
  background job that never touches the current workspace — with an overall
  progress bar, per-file status, Stop, and failure isolation — then auto-saved
  to the output folder under the source filename and listed in meeting history.
- **Meeting analysis & Q&A** via OpenRouter or any compatible Custom API
  (opt-in), with adaptive recovery from truncated or incompatible model
  responses. Finished summaries are saved to the meeting automatically
  (toggle in Settings → General), so there is no extra Save click. A **Cancel** button aborts an in-flight summary or question at the
  next cooperative checkpoint (between chunk parts, between retries, or right
  after the provider responds); transcripts, analysis, and `.env` tokens are
  written atomically (temp file + rename) so a crash mid-write can never
  truncate a saved meeting or wipe other keys.
- **Meeting history** — searchable list of saved transcripts with title/date/text/
  speaker search, one-click restore, direct full-transcript copy, and Markdown
  export. Saved speaker names remain attached when an older meeting is saved again.
  Rename and delete use themed in-app dialogs that follow the visual style and
  theme (instead of the OS-drawn prompt/confirm windows). The same themed
  dialog backs every other confirmation in the app — downloading a missing
  local model from the sidebar, clearing source audio, deleting models, and
  the paid-model / data-training consents in Settings.
- **System tray and hotkeys** — the title-bar × hides the window and removes its
  taskbar button while recording and background work continue. `Alt+R` starts
  recording and `Alt+S` stops it by default; both can be changed or disabled in
  Settings. The tray tooltip shows Recording, Saving, or the idle version.
- **Live audio health meters** and a persistent warning if a channel is silent,
  missing, or its captured timeline finishes over a minute short of the meeting;
  the final warning reports the approximate amount of missing audio so an
  interrupted capture never looks successful.
- **Meeting meta during recording** — set the meeting name and the
  interlocutor's name in the right sidebar before or during the call
  (paused included). The name applies to the final transcript, the title is
  saved with the auto-saved or manually saved meeting, and both are frozen at
  Stop. The live draft keeps its
  default labels while you type. Opening a saved meeting from history prefills
  the same fields with its stored title and (Call mode) interlocutor name, and
  edits there persist straight into that meeting — renaming the "them" speaker
  rewrites the transcript, the title updates its `.meta.json` — so history
  stays editable too.
- **Output** — `.txt` and `.json` transcripts, draft-aware recovery files,
  optional `.summary.md` / `.analysis.json`, and one-file `.export.md` Markdown
  exports. Exporting the current meeting includes its generated summary even if
  the separate analysis files have not yet been saved.
- **Local model management** — download and delete Whisper and pyannote models
  from Settings → Models (the sidebar's model picker chooses the active one),
  while AI providers have their own
  Settings → AI models tab. A compact status strip links to recognition, live,
  speaker, and AI readiness. Local downloads include progress, cancel, and
  a Compute device selector (Auto / NVIDIA GPU / CPU), plus a detected-device
  hint and an explicit Room/Online-room guard for CPU runtime,
  an explicit `start_recording` gate that refuses to record when the active
  model is not on disk (no silent GB-scale auto-download during
  transcription). Completed downloads are size-validated before use. A model
  picked in the sidebar shows its approximate size and asks whether to download
  it immediately—Cancel keeps the previous model. After consent it downloads
  with visible progress and is prewarmed into VRAM in the background; the first
  recording is hot, not a 3-4 minute cold load. Changing the transcription
  language safely refreshes only the tokenizer, keeping that model hot; Auto
  detects each independent input instead of inheriting the previous channel's
  language. Reinstalling the app can safely reuse the original `cu121-v1`
  Local Runtime: unsupported optional prompt fields are omitted from its legacy
  wire payload instead of breaking transcription. A glossary prompt is sent to
  local inference only when the selected runtime advertises that capability.
  **Clear all** really removes every local model and the next Start points back
  to this screen.
- **Small base installer, optional local runtime** — the Windows Setup contains
  the UI, recording, Groq, and analysis features without bundling Torch/CUDA.
  On first launch, the app lists every missing component, the combined download
  and installed sizes, and offers **Download and enable Local** or
  **Later — use Groq**. Choosing Later explicitly switches to Call + Groq and
  opens API-key settings when needed. Selecting Local or Room later shows the
  same consent dialog again; downloads are resumable, SHA-256 verified, safely
  extracted, and retained across normal app updates. A failed terminal
  verification or extraction removes all downloaded parts and partial files;
  an interruption while reading a response remains resumable, while terminal
  HTTP, disk-space, size, checksum, redirect, and filesystem failures remove
  stale partials;
  multipart release manifests treat `assets` as the authoritative runtime list.
  The `local-runtime-v3` release contains both `cu121-v3` and `cpu-v3` indexes and
  archive parts; `cu121-v1` remains compatible for existing installations.
- **Safe update notifications** — installed builds check the public release
  channel at most once per day; downloading and installation always require
  your confirmation and the Setup is SHA-256 verified before launch.
- **Direct support contacts** — Settings → General includes consistent
  copy buttons for Telegram and email, with no browser redirects.

## Get started (Windows)

1. Run **`MeThemRecorder-<version>-Setup.exe`**.
2. It installs for the current user, adds a Start-menu entry, and offers a
   desktop shortcut. No Python, Node.js, or CUDA Toolkit needed on the target
   machine.
3. Launch **Me/Them Recorder** from the Start menu. The first-run guide picks
   the local path by hardware: an NVIDIA GPU keeps the Whisper card (Whisper
   small, ≈0.5 GB, downloads first; larger sizes stay in the sidebar), while
   a processor-only machine
   gets the light Nemotron card (~570 MB — Live Runtime plus a 0.6B model, no
   Torch stack, no keys; honest "slower on processor" note) with the Whisper
   card still one reveal away. A final step picks the theme, summary
   auto-save, source-audio retention, and your display name — every choice
   has a default, so continuing is always a complete answer. Choose
   **Later** for the smaller Groq-only
   setup; Groq requires internet and an API key and receives the recorded
   audio.

Requirements: Windows 10 22H2 (64-bit) or later. The local engine can use a
supported NVIDIA GPU/driver or the CPU Local Runtime; Auto detects NVIDIA from
Windows,  while explicit device choice is available in Settings → Models.
CPU runtime is slower and supports Call only. Groq transcription works without
a local GPU. The Local Runtime, Whisper, and diarization models are downloaded
 explicitly into your user profile. Room and Online room modes need the CUDA runtime and pyannote
even when Groq does the transcription. No separate CUDA Toolkit or `ffmpeg`
installation is required. Runtime releases may be split into several
sub-2-GiB assets; the app downloads, resumes, verifies, and installs the chosen
variant automatically.

> The alpha installer is not code-signed yet, so Windows SmartScreen may show an
> unknown-publisher warning.

### Updates

Installed builds can check automatically once per day or manually from
**Settings → General → Updates**. When a release is available,
the version badge opens its release notes and download controls. The app
supports resuming a mid-response interruption, verifies its size and SHA-256, then
offers **Install and restart**. Installation is unavailable while a recording or
processing job is active. Source/dev runs do not contact the update service.

## How to use it

1. Pick a **mode** (Call / Room / Online room) and **engine** (Local /
   Nemotron / Groq). If local components are missing, confirm the
   component-and-size-aware setup dialog (on Nemotron the components are the
   native Live Runtime plus the selected quant).
   **Later** keeps the current selection on repeat prompts; on first launch it
   explicitly selects Call + Groq.
2. Additional Whisper sizes and the pyannote bundle remain manageable in
   **Settings → Models**.
3. Choose your **microphone**. In Call and Online room modes, system sound defaults to **Auto**
   (follows the current Windows output).
4. Optionally choose **Settings → General → Recording**: Opus for
   small files, FLAC for lossless compression, or WAV for compatibility.
5. In the **sidebar**, pick the engine **Type** and **Model** — Nemotron always
   streams live; Whisper and Groq can run live in chunks or stay off. In
   **Settings → Transcription**, choose what happens after Stop. Press
   **● Start**, talk, then **■ Stop** —
   capture and the timer freeze immediately. Live text becomes a usable Quick
   transcript; choose **Improve** when you want a full-source WhisperX/Groq pass.
6. For a finished Room or imported transcript, use **Speaker names** to rename
   each detected numbered speaker, then **Save transcript** to write `.txt` + `.json`.
7. *(Optional)* Configure OpenRouter or an OpenAI-compatible Custom API in
   **Settings → AI models**, then **Create meeting summary** and **Ask a
   question** about the transcript.
8. Open **Meeting history** to search, copy, and reopen past meetings. Use
   **Export Markdown** in the meeting workspace to create a combined export;
   the current generated summary is included without a separate analysis save.

Global recording shortcuts default to **Alt+R** (start) and **Alt+S** (stop).
They work while the app is minimized to the tray and can be changed in
**Settings → General → Hotkeys**; an empty value disables a shortcut.

Cloud keys (Groq / Hugging Face / OpenRouter / Cerebras) are entered in
**Settings → API keys** and stored in a private, git-ignored `.env`. Custom API
is configured as named profiles in its AI-model panel: one entry per endpoint
(name, base URL, model), each with its own key stored as
`CUSTOM_API_KEY_<ID>` in the same private file — optional for local servers.
The configuration saves whether or not the server is reachable, a key can be
set ahead of time, and "save now, pick a model later" is fine: the provider
simply stays inactive until the selected profile has a base URL and a model.
Hugging Face is only
needed to download the gated Room/Online-room diarization bundle; later
inference is offline. Groq is only needed for the Groq engine; OpenRouter,
Cerebras, and Custom API are used for summaries and Q&A (Cerebras also powers
glossary drafts, like the other analysis providers). A Custom base URL must
point at the API root (for example `http://localhost:1234/v1`); the app calls
`/models` and `/chat/completions` below it.

With Periodic chunks plus Groq, each live chunk is uploaded. A later Groq Improve
uploads the saved source tracks separately and uses additional API requests.
The selected source format is stored in `settings.json` as
`recording_audio_format` (`opus`, `flac`, or `wav`; default `opus`). Older
settings files receive the default automatically. The existing
`delete_wav_after` key is intentionally retained for compatibility and now
deletes source audio in any of the three formats after a successful save.
`local_runtime_prompt_seen` remembers only that the first-run Local/Groq choice
was made; deleting the runtime does not silently change it, and selecting Local
or Room prompts again when components are missing. `first_run_guide_done`
remembers that the first-run guide was completed and `launch_count` counts app
launches to pace it; both default to off/zero and old settings files receive
those defaults automatically. A fresh install (no `settings.json` yet) seeds
`ui_language` from the Windows display language when it is one of the 15
supported UI languages; upgraded installs without an explicit choice stay on
English, and any saved choice always wins. `local_device` stores
`auto`, `cuda`, or `cpu`; Auto prefers NVIDIA when the Windows PCI registry
detects it.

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

- **Meeting analysis and Q&A need a Chat Completions server.** OpenRouter is
  cloud-only, while Custom API can point to a local OpenAI-compatible server.
  Only `GET /models` and `POST /chat/completions` are supported in this release.
- **Live transcription** is available for Call and Online room modes; realtime
  diarization for Room mode is not implemented. Shorter Periodic chunks update
  sooner but have less speech context; 30–60 seconds is recommended. Native
  streaming drains available audio without an extra 100-ms delay after every
  frame, which keeps the Q8 model from accumulating avoidable backlog. Native
  streaming Japanese/Chinese are beta. The native Live Runtime is published
  under the immutable `live-runtime-v1` release tag and is SHA-256-verified
  by the app before install.
- **Clock drift** between mic and loopback can reach ~50 ms per hour on long
  meetings; it is compensated but not perfectly.
- **Bluetooth HFP** headsets expose no loopback — the app warns when selected.

## Support and feedback

Contact **Naliahach Yakau**:

- Telegram: [@Jkstons](https://t.me/Jkstons)
- Email: [mr.nalegach@gmail.com](mailto:mr.nalegach@gmail.com)

---

## For developers

Source development needs **Python 3.12**, **Node.js LTS**, and a current NVIDIA
driver or CPU-capable environment for the local engine.

```powershell
.\Install.cmd        # creates .venv, installs CUDA deps, builds frontend, makes shortcuts
python app.py        # run (loads frontend/dist)
ME_THEM_DEV=1 python app.py   # dev: loads the Vite dev server (run `npm run dev` in frontend/)
launch.bat           # run with a visible console for diagnostics
```

```bash
pytest tests/ -v     # 1249 tests; external APIs mocked + local Custom API smoke
                     # run inside .venv (Windows: .venv\Scripts\python.exe -m pytest ...);
                     # the system Python lacks the pinned deps and fails on import, not on code
node --test --test-concurrency=1 frontend/tests/*.test.mjs
                     # 24 frontend test files (543 tests): i18n, Stop/retry state, progress, local models, glossary (editor operations, prompt budget, exclusion flag, normalization, auto-apply card, AI draft flow), speaker labels, theme contrast audit, calendar helpers (incl. date-format parity, history search haystacks, and recency day groups), source-audio playback helpers, focus-trap primitives, transcription progress decoding, live Q&A, the live sidebar, the first-run guide step machine, the participation tab, the message log, the compiled-cache lock (no venv needed), the summary-generation phase reducer, workspace tab readiness, recent-question suggestions (store folding + QuestionsView empty/conversation states + the sidebar question plate), a static undeclared-identifier guard, the AI-provider panels with named Custom API profiles (one save/activate button and one toast per provider, saving with the server down, and the active profile named in the header pill), the summary footer's profile chip, and a Settings-dialog mount smoke test (the dialog the app opens, incl. the Models tab)
tools/review.sh      # review the staged diff before committing
```

```powershell
.\BuildRelease.cmd   # lightweight app Setup + smoke tests; reuses published runtime
# only for a new LOCAL_RUNTIME_VERSION:
.\BuildRuntime.cmd           # CUDA + CPU runtime artifacts and smoke tests
.\tools\publish_runtime.ps1  # publish both variants together, once per runtime tag
# only for a new native streaming runtime (requires CMake + MSVC/Vulkan SDK):
.\BuildLiveRuntime.cmd       # transcribe.cpp runtime archive + release index
# after a canonical app build:
.\tools\publish_release.ps1 -NotesFile .\release-notes.md
```

**Repository layout:**

```
app.py              entry point → gui.host.run()
BuildRelease.cmd    lightweight app/Setup release
BuildRuntime.cmd    rare full CUDA + CPU Local Runtime release
gui/                pywebview host, localized Windows tray, and web bridge (web_api.py composition root + webapi/ per-domain mixins)
mcp/                read-only meeting queries, dependency-free stdio MCP server, registration for Claude/Cursor/ZCode/OpenCode/Codex
hotkey.py           configurable Windows global recording hotkeys
frontend/           Vite + Svelte 5 web UI (recorder + transcript/summary/Q&A workspace)
config.py           paths, sample rates, constants, APP_VERSION
settings.py         per-user settings.json
templates.py/json   reusable glossary-template store + bundled starter templates
credentials.py      API tokens in private .env
storage.py          frozen writable paths + legacy-state migration
system_proxy.py     startup mirror of the Windows (WinINET) proxy into the environment
updater.py          GitHub release selection, resumable download, SHA-256 verification
model_manager.py    local model catalog, disk scan, download/delete
runtime_manager.py  optional Local Runtime release/download/atomic installation
local_runtime_client.py JSON-lines proxy to the persistent local inference worker
local_runtime_worker.py separately frozen Torch/WhisperX/pyannote process
live_model_manager.py verified streaming/offline GGUF catalog/download/delete
live_runtime_manager.py native Live Runtime release/download/atomic install
live_runtime_client.py JSON-lines proxy to MeThemLiveRuntime.exe
live-runtime/       pinned transcribe.cpp C++ sidecar source
audio/              device enumeration, capture, WAV/FLAC/Ogg Opus I/O, playback media server
transcribe/         WhisperX + Groq + Nemotron + native Parakeet/GigaAM engines, pipeline, chunk/native live coordination, offline replay
diarize/            pyannote diarization, merge, me/them assignment
analysis/           shared analysis core + OpenRouter/Custom API transports
output.py           transcript + analysis file writing, source-audio cleanup
logger.py           rotating logs (logs/app.log)
tests/              pytest suite
docs/               product requirements, acceptance criteria, test plan, and manual scenarios
PLANS.md            roadmap working notes (agreed feature priorities)
tools/ | packaging/ installers, release builder, review gate, Inno Setup
```

Verified stack: Windows 11, Python 3.12, NVIDIA CUDA 12.1 (RTX 3050 class),
`torch 2.3.1+cu121`, `whisperx 3.3.1`, `pyannote.audio 3.3.2`. All versions are
pinned in `requirements.txt`. Deeper docs: [`ARCHITECTURE.md`](./ARCHITECTURE.md),
[`FRONTEND.md`](./FRONTEND.md), [`BACKEND.md`](./BACKEND.md), and
[`AGENTS.md`](./AGENTS.md). Product requirements and QA documentation live in
[`docs/README.md`](./docs/README.md).

## Status

Current release: **v0.1.0-alpha.243** — named Custom API profiles and one
provider button: Custom API now keeps several endpoints side by side (name,
base URL, model, own key in `.env`), saving with the server down, rotating a
key ahead of time, and activating only when the chosen profile is complete;
the existing single Custom configuration migrates into profile #1 on first
load. All four provider panels also share one activation button ("Save and
use" / "Provider active") and one success toast, and the model pick in each
panel persists as soon as it is chosen.

The active profile is visible where decisions are made: the provider pill in
the Settings header names it, and each new summary records the profile that
produced it in the result footer.

The single source of truth is `config.APP_VERSION` — keep the version line
above in sync with it, and state each new release's changes here in a few
lines, not paragraphs: the full release-by-release story through α.240
lives in [`docs/RELEASE_HISTORY.md`](./docs/RELEASE_HISTORY.md) (frozen
archive). Authenticode signing and clean-machine release certification are
still pending.
