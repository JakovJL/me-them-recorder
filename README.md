# Me/Them Recorder

**Record any call or meeting, get a clean transcript that already knows who said
what — you vs. everyone else — and turn it into a summary, decisions, and
answerable notes. Local-first: your audio and text live on your PC, and nothing
leaves the machine unless you explicitly pick a cloud engine.**

## What it does

- **You vs. them, automatically.** Call mode records your microphone as `me` and
  the system sound as `them`, so the speaker split is exact. Room and Online-room
  modes and split imports separate speakers with pyannote; every detected voice
  can be renamed.
- **Four transcription engines, one sidebar flow.** Local WhisperX on your GPU,
  streaming Nemotron quants (live draft while recording, faster-than-realtime
  offline decode after Stop), final-only Parakeet/GigaAM on a small native
  runtime, or the Groq cloud API. A Type toggle plus one grouped Model list;
  the live drawer shows the transcript building while you record.
- **Meeting analysis & grounded Q&A** via OpenRouter, Groq, Cerebras, or any
  OpenAI-compatible Custom API (named profiles): summary with decisions, tasks,
  questions, and chapters, or just a meeting title when that is all you need;
  ask questions and get answers with the exact quote
  and timestamp. Finished summaries auto-save (toggle) and stream in with a live
  phase card, real token usage, and cost in the result footer.
- **Live Q&A during the call** — ask about the draft straight from the recorder
  drawer; the whole Q&A chat is saved with the meeting.
- **Interview answer suggestions** — the Interview mode on the Call
  microphone + system-audio path:
  save CV, position, and answer preferences locally, then wait for the
  visible interviewer text, even while the current line is still gray, and
  press Get answer once with no
  question input. A press freezes the full conversation,
  profile, and prior suggestions while recording continues; the answer model
  receives the frozen current interviewer question and answers short first-person
  with expandable details. An optional blank clarification (≤4 000
  chars, closed by default) overrides conversation mode; empty falls
  back to the conversation. Sessions persist per meeting and restore
  from history. In Ghost mode the Quick and Full answers each have their own
  provider route and reasoning level (Off–High) in Interview preparation;
  Quick gives the complete core answer and Full adds only useful new
  explanation, illustration or a supported example, and
  answers avoid repeating examples the candidate already used.
- **Meet auto-record** (off by default) — join a Google Meet call in your
  browser and recording starts by itself; leave and it stops. A new meeting
  asks "always / only now / never" while recording, and the answer covers the
  whole recurring series; the first 30 seconds can be discarded from a
  floating strip on any screen, and a Windows notification with a short
  sound tells you when the window is hidden. No Google account and no
  network: the app sees only that the browser holds the microphone and which
  Meet tab is open.
- **Sharing** — one button on the meeting page copies the recording (both voices
  in one MP3, FLAC or WAV), the summary, the transcript and the answers as files,
  ready to paste into a chat or an email together; the call link has its own
  button. Every meeting also gets a folder named by date and title, so files are
  easy to find without the app.
- **Meeting history** — searchable by title, date, text, speaker, and model;
  calendar, recency groups, copy, rename, Markdown export, a source-audio
  player that seeks from transcript timestamps, and per-meeting provenance
  (engine, model, quality, method).
- **Glossary templates** — canonical terms with spelling variants, applied
  before transcription or used to clean an existing transcript with preview and
  Undo; AI drafting; a visible prompt-budget counter.
- **Import & batch** — transcribe existing WAV/FLAC/OGG/Opus/MP3/M4A/AAC/WMA/AIFF
  files, singly or in batches, with optional speaker separation.
- **15 interface languages**, dark/light themes, two visual styles, Windows
  tray, full-screen window mode, global start/stop hotkeys, and completion chimes for a finished
  summary, transcript, or answer (three selectable signals per event with a
  listen button, played only while the window is unfocused, with its own
  volume).
- **Local-first integrity** — atomic writes for everything saved, draft
  recovery, resumable SHA-256-verified downloads, and a local read-only MCP
  server so Claude Desktop, Cursor, ZCode, OpenCode, or Codex can search your
  saved meetings: reads include the full transcript with saved Q&A and
  interview suggestions (preparation profile/CV excluded, a damaged sidecar
  is skipped), and search covers chapter and Q&A text — queries never modify
  the files they read.

## Get started (Windows)

1. Run **`MeThemRecorder-<version>-Setup.exe`**. It installs for the current
   user; no Python, Node.js, or CUDA Toolkit needed. The alpha installer is not
   code-signed yet, so SmartScreen may show an unknown-publisher warning.
2. Launch it. There is no setup wizard: the record disc shows your
   microphone level right away, and if a speech model is still missing it says
   so with one **Download** button and its size (Nemotron for English, Spanish,
   German, French, Portuguese, Russian, Japanese and Chinese; Whisper small for
   the other languages), or lets you paste a Groq key for cloud transcription
   instead. Other settings keep their defaults until you change them.
3. Requirements: Windows 10 22H2+ (64-bit). Local engine uses a supported NVIDIA
   GPU or the CPU runtime (Call mode only). Room/Online modes need the CUDA
   runtime and pyannote. Models download into your user profile.

Installed builds check GitHub Releases at most daily (Settings → General →
Updates); downloading and installing always require confirmation, and the Setup
is SHA-256 verified before launch.

## Interview knowledge base

Open Interview → Preparation → CV and choose a folder with a hand-written
`index.md`. The app only reads your notes. List `.md` or `.txt` files using
relative Markdown links; describe the questions each file can help answer:

```markdown
# My interview notes
- [Experience, technologies and education](cv.md): questions about my background
- [Payment project and difficult bugs](projects/payments.md): architecture and incidents
```

Keep the role-specific index in its preparation folder. Inside an Obsidian
vault, its relative links may reuse notes anywhere in that same vault (the
nearest ancestor with an .obsidian directory). The index itself stays in the
selected folder; without a vault, links stay inside the selected folder.
Absolute paths and links outside that boundary remain unavailable.

Use UTF-8, with or without a BOM. The index allows 32,000 characters and 200
entries; each file allows 15,000 characters. Spaces and line breaks count,
Windows CRLF is counted as LF, and the BOM is excluded. Oversized files are
skipped whole. Check shows the ready files and problems, with help for each.

Each answer press selects up to three whole files through the Quick provider;
Quick, Full and Retry share that selection. The folder and preparation freeze
at Start; edits to those settings apply to the next recording, while edits to
the files are picked up by the next press. A missing file or failed selection
leaves answers available using the preparation fields. Clearing the folder
turns the base off and preserves the existing prompts exactly. Start problems
appear quietly in Interview and Ghost; Ghost's close button hides the warning
for that session.

## Output

`output/meeting_….txt` / `.json` (transcript with speaker, timestamps,
confidence), plus optional `.summary.md`, `.analysis.json`, `.qa.json`,
`.interview.json` (interview answer suggestions), and one-file
`.export.md`. Cloud keys live in a private, git-ignored `.env`.

`Meetings/` (named in the interface language) is the copy for people: one folder
per meeting, for example `2026-12-23 10-30 Release planning`, with the recording
as one file, the transcript, the summary, the answers and a shortcut to the call.
Files you change there stay yours: the app never rewrites or deletes them, and
what you delete does not come back by itself. Settings → Recording changes the
place, turns the automatic folders off, or adds folders for earlier meetings.

## Where your data lives

Installed builds keep everything writable under
`%LOCALAPPDATA%\MeThemRecorder` — settings, credentials, logs, recordings,
downloaded models/runtimes, and `output/`. Uninstalling removes the program
folder completely; it asks separately (default: keep) before deleting this
data folder, so an uninstall never silently drops your meetings. Reinstalling
after that cleanup starts fresh: the record disc offers the first download
again.

## Support and feedback

Contact **Naliahach Yakau**: Telegram [@Jkstons](https://t.me/Jkstons) or
email [mr.nalegach@gmail.com](mailto:mr.nalegach@gmail.com).

Interview preparation has one list of answer formats. Each format keeps Quick,
Full and their common rules together, and the screen shows the exact text in
effect. The choice is saved as `interview_profile.answer_format` and
`interview_profile.full_mode` (`auto_continue`, `manual_continue` or
`standalone`); a missing or older `full_mode` is derived from
`interview_full_autostart`. Your own formats are stored in
`interview_answer_formats` and saved together with preparation. Changes apply to
the next recording.

Personal rules carry one choice for experience the preparation does not mention,
saved as `interview_profile.experience_gap`: `approach` (say how I do it, the
default) or `own` (answer as my own experience). Preparation has no separate
Answer style section: a saved style moves into Personal rules, whose limit is
10 000 characters. The Check section answers sample questions with the current
draft through the real Quick and Full requests and saves nothing.

## For developers

```powershell
.\Install.cmd                  # .venv + pinned CUDA deps + frontend build + shortcuts
python app.py                  # run (loads frontend/dist)
ME_THEM_DEV=1 python app.py    # dev: loads the Vite dev server
.\BuildRelease.cmd             # lightweight app/Setup release with smoke tests
```

```bash
pytest tests/ -v               # 3396 tests, run inside .venv; external APIs mocked
node --test --test-concurrency=1 frontend/tests/*.test.mjs   # 77 files, 1377 tests
```

Compiled component tests serialize their shared cache. Cleanup retries brief
Windows file locks; `compiled-lock.test.mjs` covers a real exclusive file handle.

The Interview backend accepts `settings.json` key `interview_knowledge_dir`
(string, default `""` = off). The folder contains a manual UTF-8 `index.md`
with links such as `- [API testing project](projects/api.md): release checks`.
The folder freezes at Start; later presses see file edits, while Quick, Full
and Retry of one press share the selected contents. An empty folder setting
keeps the preparation prompts unchanged. The native preparation API can
choose/save/check this folder independently of the active recording; its
saved path is included in the initial settings snapshot.
Named preparation profiles live in `interview_profiles` (`[{id, name, profile,
knowledge_dir, check_questions}]`, up to 20) with the chosen one in
`interview_active_profile`; `interview_check_questions` (string, `""` = the
sample questions) holds the Check questions. `interview_profile`,
`interview_knowledge_dir` and `interview_check_questions` always hold the
active profile, so older settings and older builds keep working: without a list
the saved preparation is shown as the one profile «Main preparation». Limits and trace
details are in
[`BACKEND.md`](./BACKEND.md#meeting-analysis-analysis).
The [knowledge-base guide](#interview-knowledge-base) covers preparation and
check reports; preparation remains available during recording for the next session.

Meeting-folder keys in `settings.json`: `meetings_folder` (string, `""` until the
first folder is made, then a name inside the data folder or the absolute path the
user chose), `meetings_folder_auto` (bool, `true`: a folder for every new
meeting) and `meetings_folder_since` (epoch seconds: meetings saved before it get
a folder only when asked; `0` = all of them, `-1` = not started yet).

Meet auto-record keys in `settings.json` (all additive; older files load with
the feature off): `meet_auto_record` (bool, `false`), `meet_new_meeting`
(`"ask"` | `"record"`), `meet_stop` (`"leave"` | `"manual"`), `meet_engine`
(`"nemotron"` | `"sidebar"`), `meet_notify` (bool, `true`: Windows
notification and a short sound when a start happens while the window is
hidden or unfocused) and `meet_rules` — remembered meetings keyed by
the Meet link code (`{record: "always"|"never", title, them_name, mode:
"call"|"interview", interview_profile, summary, last_seen}`, up to 500). No
token or secret is stored; details in
[`BACKEND.md`](./BACKEND.md#meet-auto-record-meet_auto).

`tray_hide_hint_seen` (bool) records that the one-time "keeps running in the
tray" notice was shown; a file from an older build that has been launched
before loads it as `true`. A brand-new install starts on the engine its
Windows language suits (`engine` `"nemotron"` with live streaming, or
`"local"` with `whisper_model` `"small"`). `first_run_guide_done` and
`local_runtime_prompt_seen` stay in the file for older builds; nothing reads
them any more.

Exact Interview comparisons: `python tools/interview_trace_replay.py --cases-dir DIR`
verifies a private frozen case package offline and prints only metadata.
Select cases with repeated `--request-id`, or `--all`; modes are
`baseline`, `candidate` and `session`. Both instruction variants use the
current shared generator and validation; raw responses and saved original
outcomes distinguish instruction changes from old application behavior.
Only an owner's explicit command authorizes `--send`. The
`--max-requests` cap counts actual HTTP attempts including retries.
Results stay private under ignored `build/` by default. Session mode keeps
original speech and frozen file selection, so it does not prove full
admission/selector or native-call acceptance. See the
[validation procedure](docs/testing/2026-11-06-interview-replay-validation.md).

Native performance diagnostics: `python -m tools.live_benchmark --help`.
The runner compares CPU/Vulkan and overlapping channels without changing app
settings; optional affinity/device controls affect only its own native child.
The native runtime prefers one logical CPU per highest-performance allowed
physical core; when Windows reports only one core class it uses one logical
CPU per physical core. See the [affinity report](docs/testing/2026-10-23-nemotron-physical-core-affinity.md).
See the [measurement report and target-machine procedure](docs/testing/2026-10-16-nemotron-performance.md).
For a computer without Python, `powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_live_diagnostics.ps1`
builds a version-pinned portable ZIP under
`release/live-diagnostics/`. Extract it and run `Diagnose.cmd -Quick` to compare
auto/CPU backends with physical-core and performance-core policies
on the same public paired-channel fixture. `Diagnose.cmd` with no arguments
(a double-click) instead runs `cpu-performance` and `auto-performance` paced to
real time for 8 minutes each (`-Minutes N` changes it, `-Minutes 0` is the full
short set) and records CPU frequency, load and the busiest process names every
5 seconds, so heat or power-limit throttling shows up (a short run is a cold
burst and cannot). Send the generated `results-*` folder
for analysis; native throughput does not establish real-call text latency.
The suite runs green; tests are isolated from the developer's real `output/`
(BUG-005, BUG-048).

Verified stack: Windows 11, Python 3.12, NVIDIA CUDA 12.6 via the bundled
 cuDNN 9 torch 2.8 wheels (RTX 3050 class); all versions pinned in
`requirements.txt`. The repository map and the deeper
docs live in [`AGENTS.md`](./AGENTS.md) (`ARCHITECTURE.md`, `FRONTEND.md`,
`BACKEND.md`; visual identity in `docs/DESIGN.md`, cross-screen behavior in
`docs/UX-CONTRACT.md`, machine-readable UI profile in `premium-ui.json`);
product requirements and QA in [`docs/README.md`](./docs/README.md).

Important features and fixes use dedicated `codex/` branches and one PR into
`main`. Codex reads CI and the AI review directly (no owner relay, no repeated
status polling) and keeps one substantive AI review on the finished task; a
full re-review is not required after every push, and merge, release, and
deployment need separate owner authorization. See the
[development workflow](docs/DEVELOPMENT_WORKFLOW.md).

## Structure

Full file responsibilities: [`AGENTS.md` repository map](./AGENTS.md#repository-map).
`requirements-build.txt` pins the release-only freezer and hooks separately
from the application dependencies in `requirements.txt`.
`audio-runtime/` contains the experimental Rust WASAPI recorder;
`.cargo/config.toml` keeps native build output under `build/`. Build/test and
explicit opt-in instructions are in [`audio-runtime/README.md`](audio-runtime/README.md).
Rust capture continuously spools indexed PCM under `recordings/.capture/`;
the Python backend remains the default pending physical Windows acceptance.
`ME_THEM_AUDIO_BACKEND=rust` selects it and `ME_THEM_AUDIO_RUNTIME` can name
an explicit binary. With automatic system sound it records every output that
plays, not only the current one. Both recorders and the level meter choose the
microphone's processing mode by themselves, so that a call on the same
microphone loses no audio (BUG-110); `ME_THEM_AUDIO_MIC_RAW=1` fixes the raw
mode (without the driver's echo cancellation and noise suppression) and `0`
the default one. Interview with material saving disabled keeps RAM-only
Python capture. Experimental spools count toward storage usage and remain
until explicitly removed after recovery/export; they are outside normal
source-audio cleanup. [`tools/recover_capture.py`](tools/recover_capture.py)
inspects or exports their verified prefix without modifying the source.
Visual identity in [`DESIGN.md`](./docs/DESIGN.md) (mirrors
`frontend/src/styles/theme.css`), cross-screen behavior in
[`UX-CONTRACT.md`](./docs/UX-CONTRACT.md), machine-readable UI profile in
[`premium-ui.json`](./premium-ui.json). PR checks are defined in
[`.github/workflows/checks.yml`](./.github/workflows/checks.yml) (Ubuntu,
Node 24, Python 3.12: Node frontend tests, frontend build, and
`tools/req.py --check`). Backend and hardware checks remain local; branch
protection is configured separately.

## Status

Development and the desktop source shortcut use one workspace:
`C:\MyFolder\Projects\MeThemRecorder`. Create another only on the owner's
explicit request.

**0.1.0-alpha.408** — Share a meeting from its page: the recording with both
voices in one file, the summary, the transcript and the answers are copied
together and pasted into a chat or an email with Ctrl+V. Every meeting gets a
readable folder, and a Google Meet recording remembers its call link.
