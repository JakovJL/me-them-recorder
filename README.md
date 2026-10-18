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
  questions, and chapters; ask questions and get answers with the exact quote
  and timestamp. Finished summaries auto-save (toggle) and stream in with a live
  phase card, real token usage, and cost in the result footer.
- **Live Q&A during the call** — ask about the draft straight from the recorder
  drawer; the whole Q&A chat is saved with the meeting.
- **Interview answer suggestions** — opt-in scenario on Call recordings:
  save CV, position, and answer preferences locally, then wait for the
  committed interviewer transcript and press Get answer once with no
  question input. One provider request freezes the full conversation,
  profile, and prior suggestions while recording continues; the model
  finds the latest interviewer request and answers short first-person
  with expandable details. An optional blank clarification (≤4 000
  chars, closed by default) overrides conversation mode; empty falls
  back to the conversation. Sessions persist per meeting and restore
  from history.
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
  saved meetings.

## Get started (Windows)

1. Run **`MeThemRecorder-<version>-Setup.exe`**. It installs for the current
   user; no Python, Node.js, or CUDA Toolkit needed. The alpha installer is not
   code-signed yet, so SmartScreen may show an unknown-publisher warning.
2. Launch and follow the first-run guide: it tests your microphone, picks the
   local engine by hardware (NVIDIA → Whisper small; processor-only → the light
   Nemotron path) or sets up Groq with your key, and takes theme, auto-save,
   and display-name preferences — every step has a default.
3. Requirements: Windows 10 22H2+ (64-bit). Local engine uses a supported NVIDIA
   GPU or the CPU runtime (Call mode only). Room/Online modes need the CUDA
   runtime and pyannote. Models download into your user profile.

Installed builds check GitHub Releases at most daily (Settings → General →
Updates); downloading and installing always require confirmation, and the Setup
is SHA-256 verified before launch.

## Output

`output/meeting_….txt` / `.json` (transcript with speaker, timestamps,
confidence), plus optional `.summary.md`, `.analysis.json`, `.qa.json`,
`.interview.json` (interview answer suggestions), and one-file
`.export.md`. Cloud keys live in a private, git-ignored `.env`.

## Where your data lives

Installed builds keep everything writable under
`%LOCALAPPDATA%\MeThemRecorder` — settings, credentials, logs, recordings,
downloaded models/runtimes, and `output/`. Uninstalling removes the program
folder completely; it asks separately (default: keep) before deleting this
data folder, so an uninstall never silently drops your meetings. Reinstalling
after that cleanup starts fresh with the first-run guide.

## Support and feedback

Contact **Naliahach Yakau**: Telegram [@Jkstons](https://t.me/Jkstons) or
email [mr.nalegach@gmail.com](mailto:mr.nalegach@gmail.com).

## For developers

```powershell
.\Install.cmd                  # .venv + pinned CUDA deps + frontend build + shortcuts
python app.py                  # run (loads frontend/dist)
ME_THEM_DEV=1 python app.py    # dev: loads the Vite dev server
.\BuildRelease.cmd             # lightweight app/Setup release with smoke tests
```

```bash
pytest tests/ -v               # 1585 tests, run inside .venv; external APIs mocked
node --test --test-concurrency=1 frontend/tests/*.test.mjs   # 38 files, 823 tests
tools/review.sh                # optional staged-diff review, only when explicitly asked
```

Native performance diagnostics: `python -m tools.live_benchmark --help`.
The runner compares CPU/Vulkan and overlapping channels without changing app
settings; optional affinity/device controls affect only its own native child.
See the [measurement report and target-machine procedure](docs/testing/2026-10-16-nemotron-performance.md).
The suite currently has one independently reproduced baseline failure in
`test_local_setup_plan_lists_runtime_and_active_whisper`; the diagnostic-path
tests pass. The diagnostics ship alongside the alpha.307 livefix4 runtime
change below.

Verified stack: Windows 11, Python 3.12, NVIDIA CUDA 12.6 via the bundled
 cuDNN 9 torch 2.8 wheels (RTX 3050 class); all versions pinned in
`requirements.txt`. The repository map and the deeper
docs live in [`AGENTS.md`](./AGENTS.md) (`ARCHITECTURE.md`, `FRONTEND.md`,
`BACKEND.md`; visual identity in `docs/DESIGN.md`, cross-screen behavior in
`docs/UX-CONTRACT.md`, machine-readable UI profile in `premium-ui.json`);
product requirements and QA in [`docs/README.md`](./docs/README.md).

Important features and fixes use dedicated `codex/` branches and PR review.
The owner reports when Hoplite finishes; Codex then verifies its findings.
See the [development workflow](docs/DEVELOPMENT_WORKFLOW.md).

## Structure

Full file responsibilities: [`AGENTS.md` repository map](./AGENTS.md#repository-map).
Visual identity in [`DESIGN.md`](./docs/DESIGN.md) (mirrors
`frontend/src/styles/theme.css`), cross-screen behavior in
[`UX-CONTRACT.md`](./docs/UX-CONTRACT.md), machine-readable UI profile in
[`premium-ui.json`](./premium-ui.json).

## Status

Planned, not yet published: **v0.1.0-alpha.310** — the independent-review
hardening of the title/workspace fixes (the title setter and the commit
take coordinate on one lock, so a keystroke can never be dropped mid-
commit; a manual Save pushes the open meeting's persisted title/name
instead of blanking the sidebar; the echo guard tracks acknowledged
values and cancels stale debounces), plus the pending
α.309 batch: workspace-state
integrity fixes (deleting the open meeting no longer leaves its
"Transcribe" button and audio player alive to resurrect it; cancelling a
re-transcription is atomic, so sidebar actions can never mix two passes'
state; app start no longer attaches the newest throwaway recording without
a transcript; result paths refuse to save under a made-up stem), plus the
pending α.308 batch: meeting-title
persistence fixes (a title typed on the finished result after Stop now
persists into that meeting's meta instead of vanishing into the next
recording's pending buffer; a cancelled re-transcription no longer erases
the stored title through the sidebar echo; recovery drafts carry the typed
name; a still-pending name is flushed on app close), plus the pending
α.307 batch: the native Live Runtime
is rebuilt as `livefix4` with explicit AVX2/FMA/F16C/BMI2/SSE4.2 SIMD (the
shipped conservative build contained no SIMD at all; measured ≈4× faster
strict-CPU streaming with identical transcripts). After updating, the app
offers the new runtime as an in-app download in Settings → Models; machines
without an AVX2-capable CPU (roughly pre-2013) cannot use this runtime.
The release also carries portable live-performance diagnostics
(`tools/live_benchmark` plus a shareable friend-machine bundle). The
Participation tab
became interactive (click any timeline block, moment card, or interval row
to seek the saved audio, or to jump to the highlighted transcript line
without it; a lit block plus an accent playhead track playback; honest
moment records — longest monologue, longest pause, overlapping speech —
and a per-speaker words column join the table), plus the pending α.305
batch: metadata audit fixes
(draft-retry data safety, metadata schema v2, MCP provenance/role exposure),
a low-VRAM pyannote batch cap (no more cuDNN "no engine" deaths on 4 GB
cards), a compact one-line glossary budget counter in the recording
panel (the prompt-size fraction and truncation note move to its tooltip),
interview answer suggestions scoped to the Nemotron streaming engine
only (the scenario row is hidden on every other engine and Start is
never blocked there), a unified idle-column layout (interview card,
glossary row, and the transcribe-files action share one width, with
Prepare… moved onto the Interview toggle row), and the UI/a11y stage 2
pass: history rows rebuilt as one native open button plus sibling
copy/rename/delete, APG workspace tabs (roving focus, Arrow/Home/End),
a keyboard-navigable meetings calendar (arrow day navigation, live
month announcement, wall-clock "today"), and a skip-to-main-content
first tab stop, plus the UI/a11y stage 4 pass: transcript timestamps
became keyboard-activatable seek buttons, the audio scrub slider
announces human time, both question composers carry accessible names,
Custom API field errors are announced (aria-invalid + alert), stored-key
and message-log deletion now ask through the themed confirm, delete
buttons are named as actions, and the clipboard fallback restores focus,
plus the UI/a11y stage 5 pass: byte sizes, provider costs (USD, never
converted), and token counts render their digits in the interface
language (binary units and precision unchanged), and history/transcript
search folds with the interface locale so Turkish "İlk" matches a typed
"ilk", plus the UI/a11y stage 6 pass: the quiet danger delete tone lives
in one shared icon-button recipe (scoped so the exit dialog keeps its
transport-red palette), text on solid danger fills reads the new
--on-danger token, the load-models button composes the shared button
recipe, focus rings use the readable accent ink, small remove targets
meet the 24px hit minimum, and the provider pill's pressed wash derives
from the active token, plus the UI/a11y stage 7 pass: AI answer and
summary prose, question bubbles, and the external-draft error block
break unbroken URL/token walls instead of overflowing, changing
counters (batch percent, history group counts, glossary budget) keep
tabular digits, the workspace tab strip scrolls in narrow windows, and
long profile/file names clip with a tooltip instead of bleeding, plus
the UI/a11y stage 8 pass: the reduced-motion census covers every
decorative keyframe (typing dots and the live-drawer entrance gain
static states, the hub loader composes the shared spin recipe so
Animations-off keeps it readable, the sidebar stage chip stops under
OS reduce).
The single source of truth
is `config.APP_VERSION` — keep
this line in sync; per-release stories through α.240 are frozen in
[`docs/RELEASE_HISTORY.md`](./docs/RELEASE_HISTORY.md).
