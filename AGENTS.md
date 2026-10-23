# AGENTS.md — Guide for AI coding agents

This file orients any coding agent (Claude Code, Codex, Cursor, Copilot, etc.)
working in this repository. It is the entry point — follow the links to the
deeper docs before changing the relevant area.

## What this project is

**Me/Them Recorder** is a local-first Windows desktop app that records audio
(microphone + system/loopback sound, or a single mic), transcribes it, and
saves the text in a `me/them` speaker split. Think Granola / Tactiq, but
local-first.

- Current release: **v0.1.0-alpha.351**. The canonical number lives in
  `config.APP_VERSION` — that constant is the single source of truth; the
  version line here and the `README.md` "Status" section must match it. Do
  NOT grow release narratives in either file: the per-release story through
  α.240 is frozen verbatim in
  [`docs/RELEASE_HISTORY.md`](./docs/RELEASE_HISTORY.md); from here on a
  release documents itself through the version lines, the per-release
  `release-notes.md` (published with the Setup), `PLANS.md`, and commit
  messages.
- Platform: Windows 11, Python 3.12, NVIDIA GPU with CUDA 12.6 (RTX 3050 class;
  torch 2.8 wheels bundle cuDNN 9, required by ctranslate2 >= 4.5).

### Capability map (what exists today)

- **Transcription engines** — four, all picked in one sidebar flow (a
  Local/Cloud **Type** segment + one grouped **Model** dropdown = one atomic
  `set_engine(engine, model)` call): `local` WhisperX on GPU, `nemotron`
  streaming GGUF quants (live always on; post-Stop `auto` = a
  faster-than-realtime offline replay of the saved tracks), `native`
  Parakeet/GigaAM (final-only offline, decoded by the same native Live
  Runtime), and `groq` cloud. The persisted `local_engine` key remembers the
  local engine across a Cloud session; Settings → Models is download and
  management only (no Activate buttons).
- **Live transcript** — in-recording drawer: Periodic chunks or native
  streaming (lines flush at sentence boundaries or real pauses, per-stream
  4-updates/s emit budget), background VRAM prewarm of the selected model,
  live-lag readout, deduplicated Start admission (concurrent
  button/keyboard/hotkey intents cannot create competing workers).
- **Diarization** — pyannote for Room/Online modes and split imports; stable
  numbered speaker identities, one unified per-speaker naming editor,
  pre-transcription Auto/maximum-speakers control, honest fallback to the
  plain transcript when separation fails.
- **Analysis** — summary / Q&A / glossary drafts via OpenRouter, Groq,
  Cerebras, or a Custom OpenAI-compatible server: SSE streaming with a live
  phase card, cancel that closes the provider connection (and is reachable from
  the background-job chip on any screen), per-model chunk ceilings, reasoning on/off
  toggles, and a result footer with real provider token usage and cost.
- **Interview** — opt-in answer suggestions on Call recordings, **Nemotron
  streaming engine only** (on every other engine the Call scenario row is hidden
  and Start is never blocked; choosing the Interview mode switches to Nemotron
  with a notice, and a non-streaming pick leaves Interview for Call; implemented
  α.286, one-click answers α.288, releases not yet published): locally saved
  CV/position/preferences, one-click Get answer as soon as interviewer text
  appears, including the current gray tail, with no question input (optional clarification in
  a blank closed details block, ≤4 000 chars; empty/whitespace falls back
  to the conversation; a long automatic turn never blocks), one
  self-contained provider request per press carrying the full
  conversation plus prior suggestions and a focus block after that history
  (related interviewer speech + gray tail kept apart; the model returns the
  `resolved_question` it answered, no separate extraction call/classifier),
  honest per-model context budget
  (never silent trim), and per-meeting `.interview.json` sessions
  restored from history and included in Markdown export.
- **Interview Ghost framework (alpha.335, local verification complete)** — a selectable
  Interview mode over Call capture, independent quick/full answer slots,
  compact single-window presentation, explicit native capture/hotkey status,
  reversible tray/taskbar/title/geometry state and RAM-only recording opt-out.
  `gui/ghost_window.py` owns native state, `gui/qt_window.py` queues Qt operations,
  and `gui/webapi/ghost.py` owns its bridge. Alpha.339 adds a transparent Qt
  canvas, compact controls and content-fitted answer height.
  Alpha.343 adds selectable/copyable answers and shortcut registration retry
  with Windows error diagnostics, preserving working bindings. Alpha.346 makes
  Full develop Quick (waits ≤5 s, then standalone), labels each draft by its
  owning attempt, and keeps a local `.interview.trace.jsonl` per meeting
  (`gui/webapi/interview_trace.py`).
  Capture exclusion, background alpha and reversible input/window state passed
  an isolated real WebView2 check on Windows 10 22H2. Real call/provider and
  conferencing acceptance remain pending; see the Ghost verification report.
- **Glossary** — templates with canonical terms + spelling variants (250 max)
  managed from one hub and one shared editor (global / template /
  per-meeting); AI drafting (reasoning-aware), a via-external-AI flow,
  generate-more; visible prompt-budget management; optional auto-apply that
  rewrites variants into saved transcripts with a per-term card and one-level
  Undo.
- **Meetings & history** — searchable history with recency groups and
  calendar, themed in-app confirm dialogs, direct copy / rename / delete,
  Markdown export, meta editing (title + interlocutor, also mid-recording),
  batch import transcription, a source-audio player that seeks from
  transcript timestamps, and per-meeting provenance (engine + model + quality
  + method) in the `.meta.json` sidecar.
- **Integrity** — atomic writes (temp file + same-directory rename) for
  everything saved; draft recovery after final-pass failure; a failed
  source-audio write keeps the frozen RAM session, offers an explicit Retry,
  and refuses normal exit until persistence succeeds.
- **Platform shell** — Windows tray flow (× hides the window, work
  continues), global start/stop hotkeys, UI localized in 15 languages,
  focus-gated completion chimes for a finished summary / transcript / Q&A
  answer (Web Audio, three variants per event with a listen button, per-event
  switches and volume), durable in-app message
  log, user-approved GitHub-Releases updates with
  SHA-256 verification, a deterministic one-command installer, verified
  resumable Local/Live Runtime and model downloads, a local read-only MCP
  server for external agents, and a WinINET proxy bootstrap
  (`system_proxy.py`).

## Versioning (strict, agent-enforced)

The agent MUST keep `config.APP_VERSION` accurate on every change. There is no
human-in-the-loop bump; the agent decides the next version by classifying the
change and applying SemVer strictly. Never skip a bump, never round down.

**Source of truth:** `config.APP_VERSION` only. After changing it, sync the
same string into the human-readable spots (`README.md` "Status", and the
version line in this file above). Do not edit those docs independently of the
constant.

**README `Status` is refreshed on every release:** replace the previous
release's summary with the new one — the version plus 1–4 lines on what the
release brings (user-visible changes, migrations, runtime/stack shifts). Do
not accumulate history there: the per-release story lives in `release-notes.md`
(published with the Setup), and the frozen archive is `docs/RELEASE_HISTORY.md`.

**`release-notes.md` is the diff, not a history:** it MUST describe only the
changes in the current version relative to the previously released version —
the release body is this file, published verbatim with the Setup. On every
release, replace its contents with the new delta (features, fixes,
migrations, stack shifts) and state the base version in the file ("Changes
since …"); never accumulate old sections. The full history stays in git and
on past release pages.

**Format:** `MAJOR.MINOR.PATCH[-pre][.N]`
(e.g. `0.1.0-alpha`, `0.1.0-alpha.2`, `0.2.0`, `1.0.0`).

**Classification — pick the HIGHEST level that applies:**

- **MAJOR** — breaking change to anything external:
  - user-facing behavior changes in a way old users must relearn;
  - `settings.json` key removed/renamed (old files break) or its meaning changes;
  - output file format (`.txt`/`.json`) changes incompatibly;
  - public bridge API (`WebApi` method signature) or CLI changes;
  - a feature is removed.
  - Rule: `MAJOR + 1`, `MINOR = 0`, `PATCH = 0`, drop prerelease.

- **MINOR** — new, backward-compatible capability:
  - new feature, UI screen, mode, engine, or settings key *added* (old data still loads);
  - new dependency that adds user-visible behavior;
  - meaningful UX/behavior improvement without breaking existing flows.
  - Rule: `MINOR + 1`, `PATCH = 0`. While in prerelease, stay on the same MAJOR.MINOR
    and bump the prerelease counter instead (see below).

- **PATCH** — no behavior change to the shipped product:
  - bug fixes, crash fixes, a11y/labels, logging, refactors with identical behavior;
  - tests, docs, build/config, dependency pin bumps with no user-visible change.
  - Rule: `PATCH + 1`.

**Prerelease handling (current stage = alpha):** while the version carries a
prerelease tag (`-alpha`), ANY user-facing change (feature OR fix) increments the
prerelease counter: `0.1.0-alpha` → `0.1.0-alpha.2` → … A pure docs/test/PATCH with
zero user-visible effect may stay on the same prerelease number. When a change
would, under the rules above, start a new `MINOR`/`MAJOR`, keep the prerelease tag
and just advance the counter (e.g. a new feature → `0.1.0-alpha.N`, not `0.2.0`);
drop the `-alpha` only when the project is declared stable (a deliberate MAJOR-style
decision, not an automatic bump).

**Commit message:** use the conventional prefix that reflects the level
(`feat:` → MINOR/prerelease, `fix:` → PATCH/prerelease, `refactor:`/`docs:`/`test:`
→ PATCH). State the version bump in the body, e.g. `Bump 0.1.0-alpha → 0.1.0-alpha.2`.

**No AI/tool attribution in commits:** never add assistant or tool signatures to
commit messages — no `Co-Authored-By:` trailers, no "Generated with …" lines —
unless the user explicitly asks for them. Commits carry only the author's
identity from the local git config.

## Trace the failing path before you ship a fix

Walk the failing scenario from trigger to failure, step by step, and confirm at
each step: **does the code I just changed actually execute here?** If your
diff is nowhere on that chain, it will not fix the bug — no matter that the
unit tests are green. "Tests pass" means the code you wrote is correct; it
does not mean that code runs in the scenario that broke. Those are different
claims — never treat the first as proof of the second.

## Documentation currency (strict, agent-enforced)

The agent MUST keep `ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`, and
`README.md` accurate. Doc drift is a recurring failure mode in this repo —
agents ship code changes without updating the docs that describe them, and the
next agent trusts stale docs. Do not be that agent.

**Read first (every non-trivial task):** this file, the requirement brief for
the feature, and only the sections of `ARCHITECTURE.md` / `FRONTEND.md` /
`BACKEND.md` / `README.md` that the change touches. The four docs remain the
contract — component list, bridge methods, pipeline shape — but loading them
whole per task dilutes attention and is not required. Feature specs and
`PLANS.md` items name their requirement IDs at the top.

**Requirements navigation:** requirement IDs are stable; the register lives in
`docs/requirements/PRODUCT_REQUIREMENTS.md` (`python tools/req.py --list` shows
every ID). `python tools/req.py APP-006` prints the requirement, its acceptance
criteria, traceability row, manual scenarios, and where the ID is mentioned —
use it instead of reading the register files in full. `--check` validates the
links (unknown `Covers:` IDs, broken `TC-*` references, duplicates, requirements
missing from traceability) and exits non-zero on drift.

**Update in the same commit (every code change):** any commit that adds, removes,
renames, or changes the behavior of one of the following MUST also update the
matching doc in the same commit — no separate "docs catch-up" commit later:

| You change… | You MUST update |
|---|---|
| a `frontend/` component, store, or `lib/` module | `FRONTEND.md` (bridge contract) + `docs/FRONTEND_STRUCTURE.md` (component/file list) |
| a public `WebApi` method (add/remove/rename/signature) | `FRONTEND.md` "Bridge contract" |
| `settings.json` keys or `.env` token handling | `README.md` + `BACKEND.md` |
| transcription/diarization/audio pipeline | `BACKEND.md` + `ARCHITECTURE.md` |
| the test suite size (add/remove tests) | `README.md` + `AGENTS.md` test counts |
| the repo map (new/removed top-level file) | `AGENTS.md` "Repository map" + `README.md` "Structure" |

**Self-check before committing:** re-read the sections of the docs that cover
what you touched. If a doc says X and the code now does Y, fix the doc. When
the user asks for a review-gate run, it also flags diffs with code-but-no-doc
changes; do not silence it without updating the docs.

**Pure-docs commits** (only `.md` touched) are fine and need no version bump.

**Frontend build (mandatory after any `frontend/` change):** after editing
components, stores, styles, or `lib/` modules, always run
`cd frontend && npm run build` and confirm zero errors before considering the
task done. The app loads `frontend/dist/`; stale output means the user sees old
code.

**Token discipline (agent efficiency):**

- **Read before you edit, not after.** Do **NOT** re-read a file you just edited
  to "verify" it — `Edit`/`Write` already error if the change fails. Re-reading
  burns tokens for zero new information.
- **Explore with a scalpel, not a shotgun.** Prefer targeted `grep` + `Read` of
  the 2-3 files you actually need. Do **NOT** launch "very thorough" broad-fanout
  Explore agents when the answer is in a known file or a few `file:line` refs.
  Reserve broad agents for genuinely uncertain "where is this even handled"
  questions.
- **Think harder up front, debug less later.** When writing a worker / state
  machine, reason about ordering and edge cases before the first edit — e.g.
  "does the cancel check need to precede the autosave branch?". Catching it in
  design is cheaper than catching it in a review-gate finding.
- **Renamed/repurposed a symbol? Grep every use before running tests.** When you
  rename a variable, change a function's return shape (tuple arity, dict keys),
  or repurpose an existing name to a new meaning, `grep` ALL call/test sites
  upfront and fix them in one pass. Do NOT run the suite, read a failure, fix
  one site, re-run, read the next failure — that per-failure loop burns a test
  run + file read per broken site. Same for a contract change that breaks N
  tests: `grep` the shared setup pattern (e.g. `api._analysis_state = "idle"`)
  and patch all matches at once.
- **One review-gate run per diff (when requested).** See the "Review gate"
  section: exit 2 is advisory. Do not loop the gate to chase LGTM.

## Stack

- **GUI:** A web frontend (Vite + Svelte 5) hosted in a `pywebview` window.
  `app.py` is a thin entry that calls `gui.host.run()`; `gui/web_api.py` is the
  `pywebview` js_api bridge — the composition root that defines `WebApi` and
  inherits the per-domain mixins from the `gui/webapi/` package (`_common` shared
  helpers, plus `history`, `updates`, `models`, `glossary`, `settings`,
  `analysis`, `interview`, `interview_tiers`, `ghost`, and `recording_saves` mixins). The split
  preserves existing bridge calls; Ghost adds optional tier arguments and
  presentation methods documented in `FRONTEND.md`.
  Transcription runs in a background daemon thread.
- **Audio capture:** `sounddevice` + `PyAudioWPatch` (WASAPI loopback).
- **Transcription:** four engines — WhisperX (local, GPU), native streaming
  Nemotron quants and final-only Parakeet/GigaAM (both on the native Live
  Runtime), or the Groq API (cloud).
- **Diarization:** pyannote.audio (Room and Online room modes).
- **Output:** `.txt` + `.json` transcripts.

## Quickstart

```powershell
.\Install.cmd
```

The one-click Windows installer creates the Python 3.12 environment, installs
the pinned CUDA/Python dependencies, builds the frontend, and generates branded
shortcuts in both the project root and on the desktop. Manual commands and the
verified version table remain in `README.md`.

## Tests

```bash
pytest tests/ -v      # 1826 tests; external APIs are mocked; Custom has a local mock-server smoke
node --test --test-concurrency=1 frontend/tests/*.test.mjs   # 48 files, 1004 tests
```

`pytest` needs the project virtualenv: activate `.venv` first, or on Windows call
`.venv\Scripts\python.exe -m pytest tests/ -v` directly. The system Python has
none of the pinned dependencies, so a bare `pytest` there fails on
`import webview` / `torch` / etc. — that is an environment problem, not a code
regression. The `node --test` suite (48 files, 1004 tests) is independent of the
virtualenv. Two autouse `conftest.py` guards keep the suite out of the
developer's real profile: settings saves are stubbed and every `output` writer
is redirected to a per-test temp directory (`tests/test_output_isolation.py`
pins this).

## Repository map

| Path | Responsibility |
|---|---|
| `Install.cmd` | One-click Windows installer entry point |
| `BuildRelease.cmd` | Canonical lightweight app/Setup release; reuses the published Local Runtime |
| `BuildRuntime.cmd` | Rare full Local Runtime build for a new runtime version |
| `BuildLiveRuntime.cmd` | Pinned transcribe.cpp native streaming runtime archive/index build |
| `launch.bat` | Console launcher for diagnostics after installation |
| `.github/workflows/checks.yml` | PR frontend tests/build and requirement links; skips drafts and cancels obsolete runs; backend and hardware checks stay local |
| `app.py` | Thin entry → `gui.host.run()`; a frozen legacy-named launcher first forwards to `MeThem.exe` before loading the GUI/profile |
| `storage.py` | Frozen-release writable paths and legacy state migration |
| `system_proxy.py` | Startup mirror of the Windows (WinINET / Internet Options) proxy into the process environment, so VPN clients that configure no proxy env vars are still honored |
| `single_instance.py` | Per-data-root single-instance guard: a second launch on the same writable root signals the running instance to restore its window and exits instead of becoming a second settings writer |
| `updater.py` | Public GitHub Releases check, SemVer/channel selection, resumable Setup download, and SHA-256 verification |
| `model_manager.py` | Local model catalog, disk scan, download/delete (Whisper + pyannote) |
| `runtime_manager.py` | Compatible Local Runtime selection, resumable multipart/mirror download, safe atomic install, and manifest validation |
| `local_runtime_client.py` | Persistent JSON-lines client/proxy for frozen local inference |
| `local_runtime_worker.py` | Separately packaged Torch/WhisperX/pyannote worker entry point |
| `live_model_manager.py` | Verified native streaming/offline GGUF catalog, download, and deletion |
| `live_runtime_manager.py` | Native Live Runtime index/download/atomic installation |
| `live_runtime_client.py` | JSON-lines client for `MeThemLiveRuntime.exe` |
| `live-runtime/` | Pinned transcribe.cpp C++ sidecar source and CMake build |
| `packaging/` | PyInstaller onedir spec + Inno Setup definition; `packaging/README.md` is the release build runbook (read before changing the pipeline) |
| `requirements-build.txt` | Pinned release-only build tooling |
| `pytest.ini` | pytest config (`pythonpath = tests` so test modules resolve their imports) |
| `gui/` | `host.py` (pywebview window), `tray.py` (Windows tray), `ghost_window.py` (reversible native Ghost state), `qt_window.py` (Qt UI-thread adapter), and `web_api.py` (js_api bridge composition root) plus `webapi/` (per-domain mixin modules including `interview`, `interview_tiers`, `interview_trace` and `ghost`), no tkinter |
| `mcp/` | Read-only saved-meeting queries (`queries.py`), dependency-free stdio MCP JSON-RPC server (`server.py`, `__main__.py`), cwd-independent spawn launcher (`stdio.py`), and client registration for Claude Desktop, Cursor, ZCode, OpenCode (JSON) and Codex (TOML with parse-verify + rollback) (`registration.py`) |
| `hotkey.py` | Windows `RegisterHotKey` manager for configurable global recording shortcuts |
| `frontend/` | Vite + Svelte 5 web UI (recorder plus tabbed transcript/summary/Q&A workspace, sidebars, settings, toasts) |
| `config.py` | Paths, constants, engine/mode metadata |
| `settings.py` | `settings.json` load/save (user prefs) |
| `templates.py` / `templates.json` | Validated atomic glossary-template store plus bundled starter templates |
| `credentials.py` | API tokens in git-ignored `.env` (load/save/verify/delete) |
| `audio/` | Device enumeration, `RecordingSession`, first-run mic probe, WAV/FLAC/Ogg Opus I/O, and the loopback media server that streams source audio to the player |
| `transcribe/` | `pipeline`, WhisperX + Groq engines, `params`, `glossary`, `fallback`, `engine_pool`, `live` (Periodic chunks), `streaming` (native committed/tail coordinator), `runtime_cpu` (Win32 topology and diagnostic child affinity), `silence` (shared raw-level silence gate), `native_engine` (final-only Parakeet/GigaAM offline), and `offline.py` (Nemotron offline replay) |
| `diarize/` | pyannote diarization, merge, me/them assignment |
| `analysis/` | Shared analysis core plus OpenRouter, Groq, Cerebras, and Custom API transports, plus `interview.py` (provider-neutral interview suggestions) |
| `output.py` | Write transcript/analysis files, optional source-audio cleanup |
| `logger.py` | Rotating logs (`logs/app.log`) |
| `tests/` | pytest suite (1826 tests); `frontend/tests/` has 48 Node test files (1004 tests) |
| `tools/` | Source installer, release builder, opt-in (on-request) review gate, Windows metadata/shortcuts, `live_benchmark.py` (privacy-preserving CPU/Vulkan and paired-stream diagnostics), `interview_replay.py` (dry-run focus replay of saved Interview requests; `--send` only on the owner's command), and `req.py` (requirement context pack + `--check` drift gate) |
| `docs/` | Product requirements, acceptance criteria, test plan, manual scenarios, traceability, the consolidated audit registry (`audits/README.md`), the archive registry of finished plans/specs/designs (`archive/README.md`), the live superpowers plans/specs, and the frozen `RELEASE_HISTORY.md` archive; working priorities stay in root `PLANS.md` |
| `docs/UNHANDLED_USE_CASES.md` | Backlog of researched unhandled edge cases (data loss, hangs, integrity), prioritized; last reconciled with the code 2026-10-17 (α.305), compressed 2026-09-29 |
| `PLANS.md` | **Working roadmap — the single source for "what's next"**: agreed feature priorities, user requests, research briefs, quick wins, and the per-feature process checklist (version bump, i18n, docs; review gate opt-in). When a planned feature enters development, its step-by-step implementation plan goes to `docs/superpowers/plans/` and its design spec to `docs/superpowers/specs/`; when the feature ships, the plan+spec pair is folded into `docs/archive/README.md` (one line each — full text stays in git history); long-term product direction (knowledge base) lives in `docs/PRODUCT_ROADMAP_KNOWLEDGE_BASE.md`. Update `PLANS.md` whenever priorities or user requests change. |
| `docs/plans_bugs.md` | Bug register (RU): every found bug gets a `BUG-NNN` entry with symptom, root cause, evidence (`file:line`, logs, repro steps) and fix direction; closed entries keep their commit/version. New bugs are appended here first. |
| `docs/DESIGN.md` | Recorder visual identity (colors, typography, shape, motion roles); runtime truth lives in `frontend/src/styles/theme.css` |
| `docs/UX-CONTRACT.md` | Durable cross-screen behavior contract (locales, accessibility target, timezone, business-context sources); behavior decisions only, no new runtime truth |
| `premium-ui.json` | Machine-readable UI profile for the premium UI audit skill (locales, capabilities, unit/build/audit commands) |

## Deeper docs (read the sections the change touches)

Per "Documentation currency" above, read the requirement brief and the sections
of these docs your change touches, and update the affected one(s) in the same
commit as the code:

- **Architecture & data flow:** [`ARCHITECTURE.md`](./ARCHITECTURE.md)
- **GUI / frontend:** [`FRONTEND.md`](./FRONTEND.md) + [`docs/FRONTEND_STRUCTURE.md`](./docs/FRONTEND_STRUCTURE.md) (file-by-file walkthrough)
- **Processing / backend:** [`BACKEND.md`](./BACKEND.md)
- **User-facing overview:** [`README.md`](./README.md)
- **Product requirements and QA:** [`docs/README.md`](./docs/README.md)
- **Finished plans/specs (archive registry):** [`docs/archive/README.md`](./docs/archive/README.md) — a shipped feature's plan+spec gets one line there; the files are deleted in the same commit, full text stays in git history.
- **Confluence article automation:** [`docs/CONFLUENCE_PUBLICATION_WORKFLOW.md`](./docs/CONFLUENCE_PUBLICATION_WORKFLOW.md) — read and follow before changing any Confluence article; draft approval and publication approval are separate gates.

## Development workflow — local verification and owner-controlled push

**One active project — owner decision, 2026-10-20.** Use only
`D:\PROGS\proj\me-them-recorder` for development and normal source launch.
Do not create another source copy, worktree, or project unless the owner
explicitly requests one. Run write-capable workers sequentially in this
workspace; review workers remain read-only. Keep build outputs under the
existing ignored `build/` and `release/` directories. Before claiming a UI fix,
verify this workspace, its built frontend, and the desktop shortcut target.


The owner paused PRs and Hoplite on 2026-10-18. Work locally in a descriptive
`codex/` branch, preserve unrelated work, and stage only the task's files.
Do not create or update PRs, trigger Hoplite, or monitor review status unless
the owner explicitly requests resuming that process.

Use OpenCode with the configured DeepSeek model for a bounded review of the
finished task. Codex checks each finding against the actual code and runs the
relevant local tests and required frontend build. Repeat checks or review only
when changed behavior, a failure, or materially risky fixes justify it; do not
chase LGTM. Windows/GPU/audio/NVDA and provider checks remain local.

Push only after the owner's explicit command for the current changes. Earlier
autonomous-push authorization does not override this pause. Local commits may
save authorized work; merge, release, and deployment still need separate owner
authorization. Release notes deferred by the owner remain release preparation.

The existing [PR checks](.github/workflows/checks.yml) remain available if PRs
are resumed; they are not the current verification process. `cmdc` remains
opt-in. Full workflow:
[`docs/DEVELOPMENT_WORKFLOW.md`](./docs/DEVELOPMENT_WORKFLOW.md).

## Review gate (`cmdc`) — only on the user's explicit request

The review gate is `tools/review.sh`: it pipes the staged diff into the
**Command Code CLI** (`cmdc`) in non-interactive print mode and prints a
verdict. It is **opt-in**: run it **only when the user explicitly asks for a
review — never on your own initiative**, and commits without it are the norm.
`cmdc` is a dev/review tool, not an app dependency.

Prerequisite when a review is requested (one-time): `npm i -g command-code`,
`cmdc login`, then verify with `cmdc status` (should say "Authenticated").

When requested, run it on the staged diff:

```bash
tools/review.sh         # reviews the staged diff (git diff --cached)
tools/review.sh HEAD    # reviews the last commit's diff instead
```

Exit codes from `tools/review.sh` (act on them honestly):

| Code | Meaning |
|---|---|
| `0` | `cmdc` returned `LGTM` — safe to commit |
| `1` | tool failure (`cmdc` not authed / network / server) — see below |
| `2` | `cmdc` returned findings — read them and decide whether to fix before committing |

**Exit 2 is advisory, not a gate you must pass.** Run the gate **once** per
diff, then commit. Do **NOT** re-run it hoping for exit 0 / LGTM — that treats
an advisory reviewer as a must-pass CI and burns tokens and time on each full
diff re-review with nothing gained. Concretely:

- Fix only findings you judge to be **real** (a bug, data loss, a regression,
  a contradiction with the code/tests you can point at).
- For a finding you judge **false**, do **not** "fix" it to appease the gate.
  Either ignore it and commit, or — if non-obvious — leave a one-line note in
  the commit message saying which findings were reviewed and rejected and why.
  A finding is false when the code or an existing test already prevents the
  scenario it describes; verify that against the actual code before deciding.
- Do not loop: one gate run → act on real findings → commit. Re-running on the
  same diff after cosmetic changes just re-sends the whole diff to `cmdc`.

**Exit 1: never conflate tool problems with diff problems.** Distinguish them
with at most **one** quick probe (an interactive `cmdc status` or a trivial
`cmdc -p`):

- *Environment / tool problem* — `cmdc` not on `PATH` (exit 127; on Windows
  the npm global bin is missing from a non-login `bash`, so run the gate from
  PowerShell or a login shell), `cmdc` hanging outside an interactive tty, or
  exit 3 "not auth" while an interactive `cmdc status` still reports
  Authenticated. These say nothing about the staged diff. If the single probe
  does not fix it, **stop, tell the user, and commit on their word** — do not
  burn repeated timeouts retrying a wedged tool.
- *Real auth / network problem* — an interactive `cmdc status` is also not
  authenticated, or the network is genuinely down. Fix that first, as before.

**Windows: `bash` may be WSL, not Git Bash.** If the `bash` on `PATH` is the
Windows Subsystem for Linux (common when WSL is installed), `tools/review.sh`
will not run as intended — its `set -euo pipefail` body invokes `cmdc`, which
on that box is a PowerShell script (`cmdc.ps1` in the npm global bin) and does
not execute inside WSL. Do not fight it with retries; reproduce the gate
natively in PowerShell with the same prompt the script uses:

```powershell
$diff = git diff --cached
$prompt = "You are reviewing a staged diff for a Python desktop app (Me/Them audio recorder).`nFocus ONLY on: bugs, security issues, regressions, data loss, and correctness.`nDo NOT comment on style, naming, or formatting.`nOutput a concise bullet list of findings. If there are none, output exactly: LGTM"
"$prompt`n`n--- DIFF ---`n$diff" | cmdc -p --skip-onboarding
```

Treat the printed verdict exactly like the script's exit codes (`LGTM` →
commit; findings → read and decide). This is the same gate, just invoked
without the bash wrapper. The gate also enforces the "Documentation currency"
rule: if code files changed but no `.md` did, it warns which doc likely needs
an update in the same commit.

Interactive reference (https://commandcode.ai/docs): `cmdc status` (auth /
provider check), `cmdc -p "query"` (one-shot non-interactive answer),
`cmdc -c` (continue last conversation), `cmdc --list-models`.

## Conventions (follow these)

- **Code is English; UI text is localized in every supported language.** Put
  every user-facing app string in all dictionaries under
  `frontend/src/lib/i18n/locales/`; do not hardcode a translation in a component.
  New code uses English identifiers and English comments.
- **Commit messages are English** with a conventional prefix:
  `feat: …`, `fix: …`, `docs: …`, `refactor: …`, `test: …`.
- **Review gate:** opt-in — run `tools/review.sh` on the staged diff only when
  the user explicitly asks; do not run it proactively.
- **Never commit** `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, or
  `.env` — they are git-ignored and very large.
- **Don't force-push** `main` unless the user explicitly asks (history was
  rewritten once during the alpha; that is done).
- Match the existing style: 4-space indentation, `from __future__ import
  annotations`, dataclasses for data. No external linters are configured yet.
