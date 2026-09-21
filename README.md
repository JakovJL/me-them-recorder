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
**Settings → API keys** and stored in a private, git-ignored `.env`. A Custom
API key is entered in its AI-model panel and stored as `CUSTOM_API_KEY` in the
same private file; it is optional for local servers. Hugging Face is only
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
pytest tests/ -v     # 1212 tests; external APIs mocked + local Custom API smoke
                     # run inside .venv (Windows: .venv\Scripts\python.exe -m pytest ...);
                     # the system Python lacks the pinned deps and fails on import, not on code
node --test --test-concurrency=1 frontend/tests/audio.test.mjs frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/messages.test.mjs frontend/tests/models.test.mjs frontend/tests/participation.test.mjs frontend/tests/phases.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recent-questions.test.mjs frontend/tests/recorder.test.mjs frontend/tests/reference-check.test.mjs frontend/tests/settings-dialog-mount.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs
                     # 24 frontend test files (531 tests): i18n, Stop/retry state, progress, control dedupe, local models, glossary (editor operations, prompt budget, exclusion flag, normalization, auto-apply card, AI draft flow), speaker labels, exit dialog, theme contrast audit, calendar helpers (incl. date-format parity, history search haystacks, and recency day groups), source-audio playback helpers, focus-trap primitives, transcription progress decoding, live Q&A, the live sidebar, the first-run guide step machine, the participation tab, the message log, the compiled-cache lock (no venv needed), the summary-generation phase reducer, recent-question suggestions (store folding + QuestionsView empty/conversation states + the sidebar question plate), a static undeclared-identifier guard, and a Settings-dialog mount smoke test (the dialog the app opens, incl. the Models tab)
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

Current release: **v0.1.0-alpha.240** — the Questions tab remembers the
questions you actually ask: every sent question (workspace Q&A and the
live drawer alike) joins a small ring in its own `recent_questions.json`
sidecar (unique by text ignoring case, 10 entries; kept outside
settings.json so routine settings saves can never wipe it), and the empty
state offers your own
questions back instead of the stock prompts — suggestions live only in
a fully clean dialog and never clutter an ongoing conversation.
Also fixed: the checkmark inside the drawn checkbox sits centered
again instead of hugging the top-left corner; and the sidebar's
"the answer appears in the Questions tab" chip stays out of the way
while that tab is open and, when the answer arrives elsewhere, becomes
an "answer ready" button that jumps to it.
Previous release: **v0.1.0-alpha.239** — the Appearance style cards
describe their look neutrally: the hardcoded "current look" /
"previous look" phrases contradicted the selection whenever Indigo
was applied — the border and checkmark already carry the state.
Previous release: **v0.1.0-alpha.238** — the Models tab got its
download progress back as a real bar with a single percent readout
to the right of it (the chip and the byte line no longer repeat it,
and a missing channel speed renders as nothing instead of NaN);
quant rows compose the same segmented control as Local/Cloud with
the amber highlight following the click (the engine result now
carries the live quant id); every downloaded model deletes through
one hover-revealed gesture — a corner ✕ on quant chips, a row-edge
trash on single-model cards; deleting the active Whisper size works
when the engine is not Local; and downloading a quant no longer
replays the first-run setup dialog, while the connected quant is
refused with an honest message. Before that:
**v0.1.0-alpha.237** — the meeting workspace tabs
mark readiness with the label color instead of badges, so the row no
longer shifts when an analysis or answers arrive; the right sidebar
keeps any running model download visible on a compact plate (name,
percent, bar, cancel) while the settings dialog is closed — with the
dialog open, the Models tab card owns the progress. Before that:
**v0.1.0-alpha.236** — every control presses: the
controls that hand-roll their own styles (meeting tabs, navigation,
calendar, chips, history row actions, menu items, source chips) gained
one-step-deeper pressed states keyed to their hover recipes, and the
danger vocabulary is unified — destructive icon buttons now speak the
shared danger tokens instead of the transport red, which stays
transport/close/exit only. Before that: **v0.1.0-alpha.235** —
buttons press: every `.btn`
variant sinks one step while held (the amber lamp dims to
`--accent-active`, quiet fills deepen to the strong one, ghost and
danger take one more tint step), and interactive motion comes from two
tokens — 0.15 s for hover/focus/press feedback, 0.28 s for small
layout moves — replacing the per-component duration mix. Before that:
**v0.1.0-alpha.234** — hover feedback is one
vocabulary: rows and quiet buttons highlight with a quiet fill, chrome
controls (top bar, tabs, settings navigation, icon buttons) with a
stronger one, and opaque surface colors no longer double as hover
fills — the light theme no longer shows hovers as dark recessed wells;
the three border-highlight strengths (full accent for controls, mid
for large cards, soft for passive chips) are named tokens now.
Before that: **v0.1.0-alpha.233** — the window no longer flashes
the default look at startup: the host process seeds the saved theme,
visual style, motion preference, and UI language through a boot URL
fragment that `index.html` applies before the first paint (WebView2
private mode wipes localStorage every launch, so the old first-paint
cache alone never covered it); the UI also speaks its saved language
from the first frame. Before that: **v0.1.0-alpha.232** — an interactive-state hygiene pass: the recorder's save-error transport, the save-recovery banner, the batch status/error colors, and the plain-transcript speaker warning now use the shared danger/success/warning tokens instead of undefined CSS variables that silently fell back to cold off-palette reds, greens, and ambers (most visible in the light theme); the dead, never-imported ActionRow component is removed. Before that: the meeting history list regroups
into recency sections under mono silk-screen heads — Today / Yesterday /
This week / This month / Earlier, each with a group count, scrolling in
flow with the ledger (a pinned plate over bordered cards slices a passing
card mid-air on every group boundary, so the heads deliberately do not
stick) — and copy, rename, and delete reveal on row hover or keyboard focus
instead of repeating on every row; the group labels ship in all 15
languages. Before that: a prose
tracking ramp on the type scale: prose heads (page titles, dialog and
section heads, list titles) tighten to −0.014 em and body text carries
−0.01 em app-wide — the large-text-sets-tighter discipline real design
systems use — while mono timecodes and silk-screen labels keep their own
spread. Before that: a performance pass over the
architecture review findings. History search no longer rebuilds every search
haystack on each keystroke, and date formatting reuses cached
`Intl.DateTimeFormat` instances (one per supported locale, output parity
covered by tests in all 15 languages). Opening the history list no longer
reads each meeting's `.qa.json` (the has_qa badge keeps its file-existence
semantics) and reads the title/provenance `.meta.json` sidecar once per
meeting instead of twice, so refresh and startup do less I/O on large
archives. The recorder's rAF loop skips writing an identical
`strokeDashoffset` instead of restyling the level ring every frame. The
Nemotron offline replay decodes, feeds, and releases one track at a time
(per-chunk int16 conversion instead of whole-track buffers for both channels,
duration-weighted progress via soundfile metadata with an all-or-nothing
fallback, the runtime starting only when the first non-empty track arrives,
and cancel checkpoints between loads and chunks) — the feed order and the
error/cancel/abort contract are unchanged. Earlier: Settings →
Models rebuilt as an
honest, inventory-first tab. A compute card leads with the detected adapter
and its VRAM (read once from `nvidia-smi`, falling back to the Windows display
registry) and states plainly which of Call, Room, and Online room the resolved
device enables; a conditional "needs attention" card lists exactly what a
first run still lacks, each reason jumping to the group (or tab) that fixes
it; filter chips narrow the list; and every model group — WhisperX, the
Nemotron streaming family, the offline Parakeet/GigaAM families, and
pyannote — renders unconditionally, so models no longer vanish when live
transcription is off (the bug this tab rewrite answers). One row per model
family carries quant chips where a choice exists, and choosing a chip means
using it: the same confirm → switch → download → rollback flow as the
sidebar's picker. The chip whose working set (download size times a
conservative residency factor) best fits the detected GPU's VRAM is starred
"fits your GPU" — the honest pointer at the best next download, suppressed
when the VRAM is unknown, the device is a CPU, or that quant already runs.
The settings accordion chevrons also turn again: every
provider row in Settings → AI models and the manual-JSON row in the
assistants card drew their chevron through a rule Svelte silently pruned
(a selector naming a class handed to a child component can never match, so the
rule never reached the bundle and the icon never rotated on open); both now
reach the icon through `:global(svg.chev)`, and a compile-level test fails if
that stops being emitted. The previous release made a Cerebras 402 read as what it
is: the provider requires active billing (there is no permanent free tier;
the $5 trial credits are granted only after a payment method is attached).
The key check and the summary/Q&A transport name the billing requirement
instead of a bare "HTTP 402". The previous release mirrored the Windows
system (WinINET / Internet Options) proxy into the process environment at
startup, because Python ignores the registry fallback once `NO_PROXY` is set;
VPN clients that configure Internet Options instead of proxy environment
variables are therefore honored by every cloud client (urllib, httpx, the
Groq SDK). That fixed Cerebras returning 403 behind such setups (Cloudflare
blocks the direct IP), and the Cerebras key check now sends the app
User-Agent for the same Cloudflare rule (error 1010) the transport already
handled. The release before that added Cerebras as a first-class analysis
provider for summary, Q&A, and glossary
drafts: its own `CEREBRAS_API_KEY`, a curated two-model catalog (qwen-3.8-27b
default, gpt-oss-120b) with per-model chunk ceilings and a strict-trial
warning, a Reasoning-effort selector (low/medium/high; the Summary toggle
still owns off — `"none"` on qwen, `"low"` on gpt-oss, which cannot disable
reasoning), catalog-price estimates, and a visible retry status when the
provider rate-limits a run. The release before that made Groq join OpenRouter and
Custom API
as a first-class analysis provider for summary, Q&A, and glossary drafts
(the panel sits right under Open Router): it reuses the transcription Groq
key, offers a curated catalog — groq/compound (default), compound-mini,
gpt-oss-120b/20b, qwen3.8-27b — with per-model chunk ceilings that respect
the free tier's tokens-per-minute windows (compound 70K → 24k-character
parts; gpt-oss/qwen 8K → 12k) and a yellow selection warning on the
strict-TPM models; qwen gets `reasoning_format: parsed` under JSON mode and
the reasoning toggle maps to `reasoning_effort` (none/low), the transport
sends an app User-Agent because Groq's Cloudflare 403s bare python-urllib,
and every pass logs the real remaining budget from the X-RateLimit headers.
The previous release made summary generation stream: the
Summary tab's loading state is a live phase card read straight off the
provider's response stream — a stepper (Sending · Reasoning · Writing ·
Merging · Polishing; Merging only for multi-part runs), a crossfading phase
icon that breathes while tokens flow, the tail of the model's live
reasoning, an accepted-characters counter over a shimmer placeholder, and a
parts meter with a flow stripe and an elapsed clock — a 90-second silence
guard replaces a fixed HTTP timeout as the stream's liveness check, and
Cancel stops the run between stream lines instantly. The release before that
made the Summary tab
honest before and
after a run: the empty state is a title, a description, and one icon-free
action row (the **Reasoning: on/off** toggle next to Create), and the result
footer reports the real provider usage — tokens summed across every HTTP pass
of the run, plus the dollar cost when the provider reports one for each
counted pass. The analysis request also adapts to the model: the transcript
chunk cap scales with the context window (24k characters by default and
floor, up to 128k for models whose context allows it; Custom APIs and the
random free router keep 24k) and the HTTP timeout grows with prompt size, so
large chunks finish instead of dying mid-generation. The previous release
added a
**Reasoning: on/off** toggle (persisted as `analysis_reasoning`): off makes
the summary request skip the model's hidden-reasoning pass
(provider-specific switches with a strip-and-retry fallback), so
hybrid-reasoning models answer in seconds. AI glossary drafting no longer stalls
in the model's hidden reasoning: the request switches reasoning off the way
each provider understands (OpenRouter's unified `reasoning` switch, GLM
endpoints' `thinking` field), so hybrid-reasoning models answer in seconds.
The glossary draft also gains two
provider-agnostic paths: **Via external AI** shows the paste-ready prompt,
you run it through any external AI and paste the JSON answer back (parsing
is local and offline; a failed parse offers its raw error text to copy back
into the AI together with the answer, so the AI fixes its own JSON), and
**Generate more…** appends fresh terms to the existing draft — a mini-dialog
asks how many (bounded by the 250-term maximum) and the prompt is steered
away from the terms the draft already contains. The draft pane is also tuned by
real use: a slider sets how many terms to generate (10–250), the template name
prefills itself from the description, Save moved into the pane header, term
rows reorder by dragging a grip handle (earlier terms get prompt priority —
no more twin arrow buttons), and the eye icon now shows the state (open = in
the prompt, crossed = excluded) instead of the action. AI glossary drafting
also works with
reasoning models (GLM flash and the like): requests set no output-token cap
(a fixed cap only fed the model's hidden reasoning and returned empty text),
the required JSON shape is stated in the prompt itself, and a truncated or
malformed answer is retried adaptively — with the attempts logged — instead
of failing with "the model returned invalid data". The glossary prompt budget
is visible and manageable: rows carry a per-term
"exclude from prompt" toggle, and the counter states exactly how many
flattened terms reach the model (X/Y) plus how many are excluded. An excluded
term spends no prompt budget, yet its spelling variants are still rewritten in
every saved transcript; overflow at the 1024-character limit is shown, never
silent. The glossary can also be applied
automatically: a Settings → Transcription toggle makes every Quick, final, or
Improved transcript silently rewrite spelling variants to canonical terms
(using the same combined glossary the pass itself used, before the transcript
is saved), with a transcript card showing what changed and a one-level Undo;
recovery drafts and loaded saved meetings are never rewritten, and an explicit
"no glossary" Improve choice skips the pass. The glossary hub can also draft a
new template with AI from a short role/topic description — nothing but that
description leaves the machine, and the draft is saved only by explicit action.
Saved meetings also gain a compact
source-audio player in the right sidebar (play/pause, clickable scrubber,
clock) whose timeline seeks from any transcript timestamp with a double
click; in Call mode the me and them tracks play in sync. Meeting history
also gains a rolling recency filter (**All / Week / Month / 3 months** — the
last 7/30/90 local days) next to the calendar toggle, composed as AND with
the calendar day and the text search, in all 15 languages. The final-only
**Parakeet/GigaAM native offline engine** joins Local, Groq, and Nemotron:
Parakeet TDT 0.6B
v3 in 25 European languages, Parakeet v2/110M in English, and Russian GigaAM
decode through the same small native sidecar, whose livefix3 release adds the
`offline_*` protocol and the `offline` capability; Call needs neither the
Torch Local Runtime nor a Whisper model, Room/Online pair the native speech
recognition with the existing pyannote merge, single-language models keep
their language, and GigaAM audio is split at silence. Glossaries now accept
up to 250 terms, and every glossary editor — global, meeting, and template —
shows a live `N/250 terms · M/1024 prompt characters` counter that switches
to a warning when the 1024-character prompt budget truncates what reaches the
model; the terms stay saved and are still applied to the transcript. The
glossary was rebuilt around one hub and one shared editor: the global list and
every template live in a single master-detail manager (Settings →
Transcription → **Manage glossary**), the Recorder keeps a compact meeting row
(quick add, Edit, counter) that opens the same editor, so all three surfaces
store and edit the same structured term-plus-variants model. (The
single source of truth is `config.APP_VERSION` — keep this line in sync with
it.) Authenticode
signing and clean-machine release certification are still pending.
