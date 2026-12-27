# AGENTS.md — Guide for AI coding agents

Entry point for any coding agent (Claude Code, Codex, Cursor, Copilot, etc.).
Read this file, then only the sections of the deeper docs your change touches.

**Scope.** This file governs `C:\MyFolder\Projects\MeThemRecorder`. The separate
`D:\PROGS\proj\AGENTS.md` (with `SOUL.md`, `HEARTBEAT.md`, `IDENTITY.md`, …)
belongs to the OpenClaw personal-assistant workspace. Its heartbeat,
group-chat, emoji, daily-memory and "commit and push your own changes" rules
do not apply in this repository; where the two files disagree, this one wins.

## What this project is

**Me/Them Recorder** is a local-first Windows desktop app: it records the
microphone plus system (loopback) sound, or a single mic, transcribes it,
saves the text in a `me/them` speaker split and runs LLM analysis over it.
Think Granola / Tactiq, but local-first.

- Platform: Windows 10/11, Python 3.12, NVIDIA GPU with CUDA 12.6 (RTX 3050
  class; torch 2.8 wheels bundle cuDNN 9, required by ctranslate2 >= 4.5).
- Current version: `config.APP_VERSION` — the single source of truth.
  The current release delta is `release-notes.md`; the per-release story
  through α.240 is frozen in [`docs/RELEASE_HISTORY.md`](./docs/RELEASE_HISTORY.md).
- GUI: Vite + Svelte 5 frontend in a `pywebview` window. `app.py` →
  `gui.host.run()`; `gui/web_api.py` is the js_api bridge (`WebApi`)
  composed from the per-domain mixins in `gui/webapi/`. Long work runs in
  background daemon threads.

### Capability map

- **Engines** — `local` WhisperX (GPU), `nemotron` native streaming GGUF
  (live always on; post-Stop `auto` = faster-than-realtime offline replay),
  `native` Parakeet/GigaAM (final-only offline), `groq` cloud. Picked by one
  atomic `set_engine(engine, model)` from the sidebar Type + Model controls;
  the `local_engine` key remembers the local engine across a Cloud session.
  Native engines run in the Live Runtime sidecar (`live-runtime/`); frozen
  builds run WhisperX/pyannote in the separate Local Runtime worker.
- **Live transcript** — Periodic chunks or native streaming, VRAM prewarm,
  deduplicated Start admission (concurrent intents never create competing
  workers).
- **Diarization** — pyannote for Room/Online modes and split imports, stable
  numbered speakers, honest fallback to the plain transcript.
- **Analysis** — summary / title-only / Q&A / glossary drafts via OpenRouter, Groq,
  Cerebras or a Custom OpenAI-compatible server; SSE streaming, cancel closes
  the provider connection, real token usage and cost in the result footer.
- **Interview + Ghost** — answer suggestions on Call recordings, Nemotron
  only; Ghost is a compact capture-excluded window with Quick/Full answer
  tiers. Per-meeting `.interview.json` and `.interview.trace.jsonl`. Real
  call/provider acceptance is still pending — see
  `docs/testing/2026-10-18-interview-ghost-mode.md`.
- **Glossary** — templates with canonical terms + variants (250 max), AI
  drafting, optional auto-apply to saved transcripts with one-level Undo.
- **Sharing** — the meeting page copies the recording (both voices in one
  file), summary, transcript and answers as files for a chat or an email; every
  new meeting gets a readable folder; edits the user makes there are never
  overwritten (`meeting_folder.py`, `gui/webapi/share.py`).
- **Meetings** — searchable history, Markdown export, meta editing, batch
  import, source-audio player, provenance in the `.meta.json` sidecar.
- **Integrity (do not break)** — every save is atomic (temp file +
  same-directory rename); draft recovery after a final-pass failure; a failed
  source-audio write keeps the RAM session, offers Retry and refuses normal
  exit until it is persisted.
- **Meet auto-record** — off by default; joining a Google Meet call in a
  browser starts a recording by the meeting's remembered rule and leaving
  stops it; no Google account, no network (`meet_auto/`).
- **Shell** — tray (× hides, work continues), global hotkeys, UI in 15
  languages, completion chimes, SHA-256-verified GitHub updates, resumable
  runtime/model downloads, read-only MCP server, WinINET proxy bootstrap.

## Trace the failing path before you ship a fix

Walk the failing scenario from trigger to failure and confirm at each step:
**does the code I just changed actually execute here?** If your diff is not
on that chain it will not fix the bug, however green the unit tests are.
"Tests pass" proves the new code is correct, not that it runs in the
scenario that broke.

## Check facts you are not sure of (owner decision 2026-11-17)

Before you state a fact, or build a plan, a spec or setup steps for the
owner on it, ask yourself whether you are sure. If not, check it first: in
the code, in current documentation (context7, web search) or with a quick
probe. If it cannot be checked right now, write "не проверено" right next
to it where the owner reads it. This applies with full force to external
platforms (sign-in and publishing rules, token lifetimes, required pages,
quotas, prices, what an admin can block): the owner must never discover
such a requirement halfway through steps you sent them on.

## Versioning (agent-enforced)

`config.APP_VERSION` is the only place the version is written in code; when
you change it, put the same string in the README "Status" section. Format:
`MAJOR.MINOR.PATCH[-pre][.N]`. Never round down.

**Bump only for a new feature (owner decision 2026-09-23, in force since
2026-11-17).** While the version carries `-alpha` (now), the prerelease
counter goes up by one (`0.1.0-alpha.351` → `0.1.0-alpha.352`) only when:

- the change adds a new feature: something the user can do or see that did
  not exist before, even when SemVer would call it MINOR or MAJOR;
- the owner explicitly says to bump;
- a release is about to be published and the version is not yet higher
  than the last published release. The updater offers only a strictly
  higher version, so a release with fixes only still needs this one bump.

Fixes, reworks, improvements, docs, tests and build changes keep the
number. Dropping `-alpha` is a deliberate owner decision, never automatic.

MAJOR-level changes — avoid them and call them out in the commit body and
release notes: a removed/renamed `settings.json` key or a changed meaning,
an incompatible `.txt`/`.json` output format, a changed `WebApi` signature
or CLI, a removed feature.

On every release:

- README "Status": replace the previous summary with the new version plus
  1–4 lines on what it brings. No accumulated history there or here.
- `release-notes.md`: only the delta since the previous published release,
  with the base version stated ("Changes since …"); replace the contents,
  never accumulate. It is published verbatim as the release body.
- **Release notes are for users, not developers (owner decision
  2026-10-23, from the next release on):** a short checklist that fits on
  one screen (about 15 items max), grouped under "New", "Fixed" and
  "Important" (what the user must do or know: migrations, required
  downloads, known limitations). One plain-language line per item saying
  what changed for the user. No file or function names, bug IDs, test
  counts, commit hashes or internal mechanisms; those belong in commit
  messages.

## Documentation currency (agent-enforced)

`ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md` and `README.md` are the
contract (component list, bridge methods, pipeline shape). Doc drift is this
repo's recurring failure: update the matching doc **in the same commit** as
the code, never in a later catch-up commit.

| You change… | You MUST update |
|---|---|
| a `frontend/` component, store, or `lib/` module | `FRONTEND.md` (bridge contract) + `docs/FRONTEND_STRUCTURE.md` (file list) |
| a public `WebApi` method (add/remove/rename/signature) | `FRONTEND.md` "Bridge contract" |
| `settings.json` keys or `.env` token handling | `README.md` + `BACKEND.md` |
| transcription/diarization/audio pipeline | `BACKEND.md` + `ARCHITECTURE.md` |
| the test suite size (add/remove tests) | `README.md` "For developers" test counts |
| the repo map (new/removed top-level file) | "Repository map" below + `README.md` "Structure" |

Before committing, re-read the doc sections covering what you touched; if a
doc says X and the code now does Y, fix the doc. Pure `.md` commits need no
version bump.

**Keep docs lean (they are read every session).**

- Reference docs (`ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`,
  `docs/FRONTEND_STRUCTURE.md`) describe the **current** behavior. No
  "As of α.N" / "Since alpha.N" phrasing and no versions in headings; put a
  new feature into the existing section it belongs to, never as an appended
  "X additions" block. Technical history goes to the commit message.
  Exception: a data/format compatibility note a reader
  needs today ("pre-α.351 profiles load unchanged").
- A fixed bug: set **закрыт** with commit/version and move the entry
  verbatim from `docs/plans_bugs.md` to the end of
  `docs/plans_bugs_archive.md` in the same commit.
- A finished `PLANS.md` section: move it whole to the end of
  `docs/PLANS_ARCHIVE.md` in the same commit, leave any open tail as one
  line, and update the "Сейчас" overview at the top of `PLANS.md`.

**Requirements.** IDs are stable; the register is
`docs/requirements/PRODUCT_REQUIREMENTS.md`. `python tools/req.py APP-006`
prints a requirement with its acceptance criteria, traceability, manual
scenarios and mentions — use it instead of reading the register files.
`--list` shows every ID; `--check` validates the links and exits non-zero on
drift. Feature specs and `PLANS.md` items name their requirement IDs.

**Frontend build.** After any `frontend/` change run
`npm --prefix frontend run build` and confirm zero errors: the app loads
`frontend/dist/`, so stale output means the user sees old code.

## Working efficiently

- Do not re-read a file you just edited; `Edit`/`Write` already fail loudly.
- Targeted `grep` + reading the 2–3 files you need beats broad exploration
  agents; keep those for genuine "where is this even handled" questions.
- For workers and state machines, reason about ordering and edge cases
  before the first edit (e.g. must the cancel check precede the autosave?).
- After renaming a symbol or changing a return shape or contract, grep every
  call and test site and fix them in one pass before running the suite.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tests/ -q
node --test --test-concurrency=1 frontend/tests/*.test.mjs
npm --prefix frontend run build
.venv\Scripts\python.exe tools/req.py --check
```

Pick the set by the changed area. `pytest` needs the project `.venv`; the
system Python has none of the pinned dependencies, so `import webview` /
`torch` failures there are an environment problem, not a regression. External
APIs are mocked (Custom has a local mock-server smoke). Autouse `conftest.py`
guards stub settings saves and redirect every `output` writer to a per-test
temp directory (`tests/test_output_isolation.py`). Current test counts live
in `README.md` only.

Install: `.\Install.cmd` (venv, pinned CUDA deps, frontend build,
shortcuts). Manual commands are in `README.md`.

## Workflow (owner decisions 2026-10-18, 2026-10-20 and 2026-11-17)

- **One workspace:** `C:\MyFolder\Projects\MeThemRecorder`. No extra clones,
  worktrees or projects unless the owner asks. Write-capable workers run one
  at a time here; reviewers stay read-only. Build output only in the ignored
  `build/` and `release/`.
- Work on a local descriptive branch (`codex/<task>`), preserve unrelated
  changes, stage only the task's files.
- **PRs and Hoplite are paused:** do not create or update PRs, trigger
  Hoplite or monitor review status unless the owner resumes that process.
- Finished task → the lead agent reviews its own diff (changed paths,
  data loss, races, security) and runs the relevant tests and build.
  Windows/GPU/audio/NVDA and provider checks are local.
- **OpenCode/DeepSeek only on the owner's explicit instruction:** the
  subscription is not paid. Do not delegate work to OpenCode or run an
  OpenCode review on your own initiative, and do not propose it as a
  routine step.
- Before claiming a UI fix, verify in this workspace, with the built
  frontend, and the desktop shortcut target.
- Local commits may save authorized work. **Push only on the owner's
  explicit command** for the current changes; merge, release and deployment
  need separate authorization.
- Never commit `.venv/`, `models/`, `recordings/`, `output/`, `logs/` or
  `.env`. Do not force-push `main`.

Full workflow and the PR-checks description:
[`docs/DEVELOPMENT_WORKFLOW.md`](./docs/DEVELOPMENT_WORKFLOW.md).

## Conventions

- Code, identifiers, comments and commit messages are English. Every
  user-facing UI string goes into all dictionaries under
  `frontend/src/lib/i18n/locales/`; never hardcode a translation.
- Commits use a conventional prefix (`feat:`, `fix:`, `refactor:`, `docs:`,
  `test:`); a commit that bumps the version states it in the body, e.g.
  `Bump 0.1.0-alpha.351 → 0.1.0-alpha.352`.
- **No AI/tool attribution in commits** — no `Co-Authored-By:` trailers, no
  "Generated with …" lines — unless the owner explicitly asks.
- 4-space indentation, `from __future__ import annotations`, dataclasses for
  data. No external linters are configured.

## Repository map

| Path | Responsibility |
|---|---|
| `Install.cmd` | One-click Windows installer entry point |
| `BuildRelease.cmd` | Canonical lightweight app/Setup release; reuses the published Local Runtime. Wipes `build/` and `release/` first |
| `BuildRuntime.cmd` | Rare full Local Runtime build for a new runtime version |
| `BuildLiveRuntime.cmd` | Pinned transcribe.cpp native runtime archive/index build |
| `launch.bat` | Console launcher for diagnostics after installation |
| `.github/workflows/checks.yml` | PR frontend tests/build and requirement links (dormant while PRs are paused) |
| `app.py` | Thin entry → `gui.host.run()`; a frozen legacy-named launcher first forwards to `MeThem.exe` |
| `storage.py` | Frozen-release writable paths, legacy state migration, and `patiently`: a rename or replace that outwaits a file open elsewhere |
| `system_proxy.py` | Mirrors the Windows (WinINET) proxy into the process environment at startup |
| `single_instance.py` | Per-data-root single-instance guard; a second launch restores the running window and exits |
| `updater.py` | GitHub Releases check, SemVer/channel selection, resumable Setup download, SHA-256 verification |
| `model_manager.py` | Local model catalog, disk scan, download/delete (Whisper + pyannote) |
| `runtime_manager.py` | Local Runtime selection, resumable multipart/mirror download, atomic install, manifest validation |
| `local_runtime_client.py` | Persistent JSON-lines client/proxy for frozen local inference |
| `local_runtime_worker.py` | Separately packaged Torch/WhisperX/pyannote worker entry point |
| `live_model_manager.py` | Verified native streaming/offline GGUF catalog, download, deletion |
| `live_runtime_manager.py` | Native Live Runtime index/download/atomic installation |
| `live_runtime_client.py` | JSON-lines client for `MeThemLiveRuntime.exe` |
| `live-runtime/` | Pinned transcribe.cpp C++ sidecar source and CMake build |
| `packaging/` | PyInstaller onedir spec + Inno Setup; `packaging/README.md` is the release runbook (read before changing the pipeline) |
| `requirements-build.txt` | Pinned release-only build tooling |
| `pytest.ini` | pytest config (`pythonpath = tests`) |
| `gui/` | `host.py` (pywebview window), `tray.py`, `ghost_window.py` (reversible native Ghost state), `qt_window.py` (Qt UI-thread adapter), `web_api.py` (bridge composition root) + `webapi/` (per-domain mixins); no tkinter |
| `mcp/` | Read-only saved-meeting queries, dependency-free stdio MCP server, spawn launcher, client registration (Claude Desktop, Cursor, ZCode, OpenCode, Codex) |
| `meet_auto/` | Meet auto-record: browser microphone presence (Windows privacy store), Meet call identification (UI Automation), per-meeting rules, pure controller; bridge in `gui/webapi/meet_auto.py` |
| `hotkey.py` | Windows `RegisterHotKey` manager for global recording shortcuts |
| `frontend/` | Vite + Svelte 5 web UI |
| `config.py` | Paths, constants, engine/mode metadata, `APP_VERSION` |
| `settings.py` | `settings.json` load/save (user prefs) |
| `templates.py` / `templates.json` | Validated atomic glossary-template store plus bundled starter templates |
| `credentials.py` | API tokens in git-ignored `.env` (load/save/verify/delete) |
| `audio/` | Devices, `RecordingSession`, playing-output follower for automatic system sound (Core Audio meters), microphone processing mode chosen by measured loss (`mic_mode.py`), the microphone kept on the Windows default (`mic_follow.py`), kinds of devices as Windows describes them (`device_kind.py`), mic probe, sound check, WAV/FLAC/Ogg Opus I/O, both voices in one shareable file (`mixdown.py`), loopback media server for the player |
| `audio-runtime/` | Experimental opt-in Rust WASAPI capture worker, bounded writer and recoverable indexed PCM spool; build/protocol guide in its README |
| `.cargo/` | Rust build configuration; compiled output stays in ignored `build/audio-runtime/` |
| `transcribe/` | `pipeline`, WhisperX + Groq engines, `params`, `glossary`, `fallback`, `engine_pool`, `live` (Periodic chunks), `streaming` (native committed/tail), `runtime_cpu`, `silence`, `native_engine` (Parakeet/GigaAM), `offline` (Nemotron replay) |
| `diarize/` | pyannote diarization, merge, me/them assignment |
| `analysis/` | Shared analysis core, OpenRouter/Groq/Cerebras/Custom transports, `interview.py` |
| `output.py` | Write transcript/analysis files, optional source-audio cleanup |
| `meeting_folder.py` | The readable folder a meeting gets: names, plain-text files, the call shortcut, and the rules that keep the user's own changes |
| `logger.py` | Rotating logs (`logs/app.log`) |
| `tests/` | pytest suite; `frontend/tests/` holds the Node tests |
| `tools/` | Installer, release builder, Windows metadata/shortcuts, `live_benchmark.py`, `interview_replay.py` (dry-run; `--send` only on the owner's command), `interview_repeat_rate.py` (local repeat-rate check of saved suggestions, no provider calls), `admission_fixture.py` (frontend test fixture of backend admission decisions), `mic_gap_probe.py` (headless real-device frame-loss probe for BUG-102; opens a microphone only when run without `--list`/`--dry-run`, discards the audio), `req.py` |
| `docs/` | Requirements, acceptance criteria, test plan, manual scenarios, traceability, audits (`audits/README.md`), archive registry (`archive/README.md`), live superpowers plans/specs, frozen `RELEASE_HISTORY.md` |
| `docs/UNHANDLED_USE_CASES.md` | Prioritized backlog of researched unhandled edge cases (data loss, hangs, integrity) |
| `PLANS.md` | **Working roadmap — the single source for "what's next"**; open work only, with a "Сейчас" overview on top (finished sections → `docs/PLANS_ARCHIVE.md`). A feature in development gets its plan in `docs/superpowers/plans/` and spec in `docs/superpowers/specs/`; when it ships, the pair becomes one line each in `docs/archive/README.md` and the files are deleted. Long-term direction: `docs/PRODUCT_ROADMAP_KNOWLEDGE_BASE.md` |
| `docs/plans_bugs.md` | Bug register (RU): open bugs only; every found bug gets a `BUG-NNN` entry (symptom, root cause, evidence, fix direction) here first. Closed entries: `docs/plans_bugs_archive.md` |
| `docs/DESIGN.md` | Visual identity; runtime truth is `frontend/src/styles/theme.css` |
| `docs/UX-CONTRACT.md` | Durable cross-screen behavior contract (locales, accessibility, timezone, business context) |
| `premium-ui.json` | Machine-readable profile for the premium UI audit skill |

## Deeper docs

- Architecture & data flow: [`ARCHITECTURE.md`](./ARCHITECTURE.md)
- GUI / frontend: [`FRONTEND.md`](./FRONTEND.md) + [`docs/FRONTEND_STRUCTURE.md`](./docs/FRONTEND_STRUCTURE.md)
- Processing / backend: [`BACKEND.md`](./BACKEND.md)
- User-facing overview: [`README.md`](./README.md)
- Product requirements and QA: [`docs/README.md`](./docs/README.md)
- Finished plans/specs: [`docs/archive/README.md`](./docs/archive/README.md)
- Confluence articles: [`docs/CONFLUENCE_PUBLICATION_WORKFLOW.md`](./docs/CONFLUENCE_PUBLICATION_WORKFLOW.md) — read before changing any article; draft approval and publication approval are separate gates.
