# Interview Knowledge Base Implementation Plan

**Goal:** Interview/Ghost answers use a local knowledge folder: a hand-written
`index.md` lists `.md`/`.txt` files; one selector call per press picks 0–3 of
them, Quick, Full and Retry of that press include the same files whole in the
system prompt, and every step of the choice is recorded in the trace (INT-015).

**Spec:** `../specs/2026-10-30-interview-knowledge-base-design.md` (owner
decisions 1–14 in §2; section numbers below refer to it).

**Tech Stack:** Python 3.12, pywebview, Svelte 5, Node tests, pytest.

## Global Constraints

- Only `D:\PROGS\proj\me-them-recorder`. The feature lives on the local
  branch `codex/interview-knowledge-base`, cut from local `main` at
  `aca823b` with only this spec/plan. **Precondition for code:** the dirty
  Nemotron/Ghost work on `codex/nemotron-live-adaptive-performance` is
  committed or parked by the owner first (it touches the same Interview
  files and the working copy is shared). No worktrees, no parallel writers.
- No commits, push, PR, release or deployment without the owner's explicit
  command. No live provider calls; every provider is mocked in tests.
- Tasks run in order; each ends with its targeted tests green.
- With `interview_knowledge_dir` empty, every Interview prompt stays byte for
  byte as before — a regression test pins this from Task 3 on.
- One version bump at the end: the branch's `config.APP_VERSION` → the next
  free prerelease number at implementation time (other branches may have
  taken numbers meanwhile).
- Routine packages (15-locale strings, doc updates, extra regression tests)
  may go to OpenCode per the owner's workflow; the lead agent reviews the
  diff.

### Task 1: Index parser, file reader, check report (§4, §6)

**Files:** new `analysis/knowledge.py`; new `tests/test_interview_knowledge.py`.

**Interfaces:**

- `KB_INDEX_NAME = "index.md"`, `MAX_INDEX_CHARS = 32_000`,
  `MAX_ENTRIES = 200`, `MAX_FILE_CHARS = 15_000`, `MAX_FILES_PER_ANSWER = 3`,
  `ALLOWED_SUFFIXES = (".md", ".txt")`.
- `@dataclass KnowledgeEntry(id: int | None, path: str, title: str, notes: str,
  status: str, chars: int = 0, mtime: str = "", legacy: bool = False)`;
  statuses `ok`, `missing`, `outside`, `unsupported`, `too_large`,
  `not_utf8`, `empty`, `duplicate`.
- `@dataclass KnowledgeIndex(dir: str, status: str, sha256: str, chars: int,
  entries: list[KnowledgeEntry], selector_text: str)`; index statuses `ok`,
  `disabled`, `missing_dir`, `missing_index`, `index_too_large`,
  `index_not_utf8`, `no_entries`.
- `parse_index(text: str) -> list[RawEntry]` — pure: list items with
  `[title](path)` + optional `: notes`; legacy `title (path.md)`; headings and
  paragraphs kept for `selector_text`.
- `class KnowledgeStore(dir)` — per-session cache: `load_index() ->
  KnowledgeIndex` and `read(entry) -> FileContent | DropReason`, both keyed by
  absolute path + `mtime_ns` + size.
- `count_chars(text)` — CRLF→LF, BOM stripped, `len()` (§4.3).
- `report(index) -> dict` — the check report of §4.4 (summary + problem list).

Steps:

- [x] Failing tests for every parse case of §4.2: link, link + notes, legacy
      form, `*`/`+`/`1.` bullets, headings/paragraphs preserved in
      `selector_text` with entries replaced by `[N] title: notes`, duplicate
      path, absolute path, `http://`, anchor-only, `..` escape, junction/
      symlink escaping the folder (skip on hosts without privilege), `.pdf`,
      `index.md` itself, `%20` decoding, `\` separators.
- [x] Failing tests for limits and encoding: index > 32 000, > 200 entries,
      file > 15 000 (counted after CRLF→LF, BOM excluded), cp1251 file →
      `not_utf8`, empty file, Cyrillic/emoji counting.
- [x] Failing cache tests: changed `mtime_ns`/size re-reads; unchanged does
      not touch the disk (patched `open`); index change yields a new `sha256`.
- [x] Implement; `realpath` + `os.path.commonpath` for the inside-folder check.
- [x] `pytest tests/test_interview_knowledge.py -q`.

### Task 2: Selector request and tolerant parse (§5)

**Files:** `analysis/knowledge.py`; `analysis/interview.py` (provider
resolution extraction only); `tests/test_interview_knowledge.py` (selector
section); this plan and the spec's §5.2. Provider modules and defaults stay
unchanged; existing Interview tests stay unchanged.

**Interfaces:**

- `build_selector_messages(index: KnowledgeIndex, *, clarification: str,
  focus: InterviewFocus, recent: list[dict]) -> list[dict]` — system rules
  of §5.3 and `<index>`, `<question>`, `<recent>` (≤2 entries:
  `resolved_question` + `kb_files` ids).
- `parse_selection(raw: str, index) -> Selection(selected: list[int],
  rejected: list[dict], status: str)` — first JSON object/array, fences and
  prose allowed, ids as int/"3"/"[3]" or matching path; unknown →
  `unknown_id`, beyond 3 → `over_limit`, duplicates collapsed.
- `_resolve_interview_transport(provider, model, api_key, base_url)` in
  `analysis/interview.py` returns the normalized provider, transport module,
  selected model and provider name. Move only the existing key/provider/model
  and Custom URL checks out of `attempt()`; both callers reuse them without
  changing Interview behavior, error text or validation order.
- `select_files(index, *, clarification, focus, recent, primary: dict,
  fallback: dict | None, cancel, timeout_s=20.0) -> SelectionResult` — one
  selector operation through `transport._request_json(payload, key,
  on_delta=..., cancel=selector_cancel)` (Custom also gets `base_url`). The
  callback does not publish drafts; it only latches content for INT-010 and
  captures partial raw text on failure. Parse the assembled response once;
  do not use `core._request_validated` or retry an `unparsed` result.
  Reasoning `off` uses `core.REASONING_DISABLE_FIELDS.get(provider)` in
  `core._payload`, with `structured_output=False`; do not use
  `_apply_reasoning_level`. A separate `threading.Event` is set by an
  external-cancel watcher or one `threading.Timer(timeout_s)`, after recording
  which source fired. The timer covers primary, reserve and internal retries,
  and is cancelled in `finally`. Reserve only on failure before any content;
  a stream reset never clears that latch. Timeout/cancel never start a
  reserve (INT-010). Result carries `status`, `raw`, `selected`,
  `rejected`, `provider`, `model`, `fallback_used`, `latency_s`, `usage`,
  `messages`, `error`.

Steps:

- [x] Failing tests for `parse_selection`: every form of §5.4 and statuses
      `ok`, `empty`, `unparsed`.
- [x] Failing tests for `select_files` with a fake transport: success,
      provider error → reserve, reserve also fails → `error`, timeout →
      `timeout` (0.1 s watchdog), cancel → `cancelled`, no entries → no request
      (`no_entries`), streaming kwargs and reasoning-off fields, no reserve
      after content/reset/privacy refusal, no retry on `unparsed`, shared
      timeout through backoff/reserve and timer cleanup.
- [x] Prompt snapshot test for `build_selector_messages` (clarification wins
      over focus; problem entries absent from `<index>`).
- [x] Extract only provider resolution, implement the selector, and run
      `pytest tests/test_interview_knowledge.py tests/test_interview.py
      tests/test_interview_tiers.py tests/test_interview_chaining.py -q`.
      Existing Interview tests pass without edits; provider files/defaults
      are unchanged.

### Task 3: Knowledge block in the answer prompt (§7)

**Files:** `analysis/interview.py`; `tests/test_interview.py`,
`tests/test_interview_tiers.py`, `tests/test_interview_chaining.py`;
`tests/fixtures/interview_no_knowledge_messages.json` (captured before
implementation from `a172174`); `BACKEND.md`, README test count.

**Interfaces:**

- `build_messages(..., knowledge: list[dict] | None = None)` and
  `generate_interview_answer(..., knowledge: list[dict] | None = None)`;
  `knowledge` items `{"path", "title", "content"}`.
- `_interview_system_prompt(..., knowledge=None)` appends the
  `Candidate knowledge base …` block with `<kb_file path= title=>` right after
  the CV part.
- Knowledge-specific priority/conflict wording is conditional on a nonempty
  list: preparation includes the knowledge base, CV/file conflicts use the
  more specific fact without blending, and Full's new story includes the
  files. The no-knowledge `_SYSTEM_BASE` stays unchanged to satisfy the golden
  compatibility check.
- Budget: when `_check_prompt_budget` fails with knowledge and passes
  without, rebuild without it and return `knowledge_dropped: "budget"` in the
  result; otherwise the existing error. Check both the initial messages and
  the actual payload (schema/adaptive instructions and reserve context),
  preserving those suffixes when removing knowledge. Drop once for the whole
  generation. Emit `kb_dropped` (`reason: budget`) once and include the drop
  flag on knowledge-enabled request events, recorded after the actual budget
  check. No-knowledge event shape/timing stays unchanged.

Steps:

- [x] Golden test first: with `knowledge=None` and `[]` the messages equal the
      current output for Quick, Full-continuing, Full-standalone and legacy.
- [x] Failing tests: block position and escaping of `path`/`title`
      attributes; budget fallback both ways; `knowledge_dropped` in result.
- [x] Implement; `pytest tests/test_interview.py tests/test_interview_tiers.py
      tests/test_interview_chaining.py -q`.

### Task 4: Settings key, session freeze, per-press selection, trace (§4.1, §5.1, §8)

**Files:** `settings.py`, `gui/webapi/interview.py`,
`gui/webapi/interview_tiers.py`, new `gui/webapi/interview_knowledge.py`
(session/press lifecycle and trace helpers), `gui/webapi/interview_trace.py` (only if a
helper is needed), `output.py` (sidecar `kb_files`); new
`tests/test_interview_knowledge_wiring.py`, adjusted
`tests/test_interview_tiers*.py`, `tests/test_settings*.py`.

**Interfaces:**

- `Settings.interview_knowledge_dir: str = ""` with type validation; missing
  key loads as `""`.
- At session start (next to the profile freeze in `gui/webapi/interview.py`)
  freeze the dir, create `self._interview_kb_store = KnowledgeStore(dir)` or
  `None`, load the index off the capture thread, keep
  `self._interview_kb_report` and record `kb_index`. The snapshot gains
  `knowledge: {"enabled", "status", "summary", "problems"}`.
- Group-level selection: `_interview_tier_freeze_locked` adds
  `group["kb"] = {"done": threading.Event(), "lock": threading.Lock(),
  "result": None}`. New `_interview_kb_resolve(group, cancel) -> list[dict]`:
  the first worker of the press runs `select_files` (Quick tier config via
  `_interview_tier_resolve_locked("quick")`, else Full) **outside**
  `_interview_lock`, the other waits on `done`; reads the files via the
  store; records `kb_select` once. Retry jobs reuse `group["kb"]["result"]`.
  A new press or cancel sets the selector's cancel.
- Full enters the shared selector before waiting for Quick. Its existing
  15-second deadline from admission remains unchanged. Pending-selector
  cancellation retires the group's consumers; after selection, named-tier
  cancellation remains independent. Legacy retry keeps its group separately
  from the deep-copied snapshot. An oversized index disables the base until
  the next session; the Start report remains frozen for the warning.
- `kb_index` is refreshed when the validated report changes, including file
  availability and ID changes without an edit to the raw index text.
- Every attempt records `kb_inject` next to its `request` event (files with
  `chars`, `sha256`, `mtime`; `dropped`; `budget_dropped`). Selector messages
  go through `prompt_ref`.
- The legacy Interview panel path (`_interview_run_job`) uses the same
  `_interview_kb_resolve` with a one-off group.
- Successful history entries gain `kb_files` (relative paths); `.interview.json`
  stays v1, the field is additive. `<recent>` for the selector is built from
  the last two entries.
- One `app.log` INFO line per press: status, file count, latency.

Steps:

- [x] Failing tests: empty dir → no selector call, `kb_index`/`kb_select`
      with `disabled` and empty `kb_inject` records as specified in §5/§8;
      Quick+Full press → exactly one selector
      call and identical `knowledge` in both `generate_interview_answer`
      calls; Full-only press → one call; Retry → zero new calls, same files;
      new press cancels the old selector; selector failure → answer without
      knowledge and `kb_select` with the status; file deleted between select
      and read → `dropped`.
- [x] Failing tests: trace event shapes of §8 (no credentials, `request_id`/
      `attempt_id` links); `kb_files` written and an old sidecar without it
      loads; settings round-trip and validation.
- [x] Implement; keep provider I/O and file reads off the capture thread and
      outside `_interview_lock`.
- [x] `pytest tests/test_interview_knowledge_wiring.py tests/test_interview_tiers.py
      tests/test_interview_chaining.py tests/test_interview.py
      tests/test_web_api_misc.py -q`.

### Task 5: Bridge methods (§10)

**Files:** `gui/webapi/interview.py`, `gui/web_api.py` (initial settings snapshot),
`frontend/src/lib/bridge.js`;
`tests/test_web_api_misc.py` (or a new focused test file).

**Interfaces:** `choose_interview_knowledge_dir()` (folder dialog, pattern of
`gui/webapi/logs.py` `create_file_dialog`), `set_interview_knowledge_dir(path)`,
`check_interview_knowledge()`; all return `{ok, dir, report}` or `{ok: false,
error}`; settings saved through `_persist_settings` with rollback, emitted via
`_put("settings", …)`. Changing the dir during a recording affects only the
next session (the live one keeps its frozen dir).
The native picker cancellation returns `{ok: true, cancelled: true, dir,
report: null}` without saving, checking or emitting a settings event. A check
uses a separate store; an unexpected read failure is an `error` report while
the saved path remains available. Folder writes/rollbacks are serialized
outside `_interview_lock`; `get_initial_state` includes the saved key.

Steps:

- [x] Failing tests: set/clear/missing dir/check without saving/dialog
      cancelled/settings save failure rolls back/live session unaffected.
- [x] Implement; bridge wrappers in `bridge.js`.

### Task 6: Frontend (§9)

**Files:** `frontend/src/components/InterviewSetup.svelte`,
new `frontend/src/components/InterviewKnowledge.svelte`,
`frontend/src/components/InterviewPanel.svelte`,
`frontend/src/components/GhostPanel.svelte`, `frontend/src/lib/store.js`,
`frontend/src/lib/interview.js`, new `frontend/src/lib/interview-knowledge.js`,
`frontend/src/lib/bridge.js` (directory-event revision and browser mock), all 15
`frontend/src/lib/i18n/locales/*`; tests in `frontend/tests/`.

Owner clarification (2026-11-01): the warning's Preparation link works during
recording/paused capture. CV/folder edits are for the next session; saving
during capture keeps the current window presentation. Native
directory events carry a client revision so even a batched change-and-revert
supersedes a stale check reply. Ghost dismissal lives outside the component,
keyed to the session, and survives presentation changes.

Steps:

- [x] Preparation: "Knowledge base" block under the CV — path, Choose
      folder…, Clear, Check; summary line (`aria-live="polite"` on completion
      only) and a disclosure with the problem list; hint on link format and
      descriptions; "How the index works" help with the §4.2 example.
- [x] Interview panel: quiet warning when `knowledge.status != ok` or
      problems > 0 at Start, linking to Preparation.
- [x] Ghost: one dimmed, non-blinking line with the problem count when the
      Start check found problems or the base did not load; a close button
      hides it until the session ends; nothing for per-press failures.
- [x] Strings in all 15 locales (OpenCode package allowed); no hardcoded text.
- [x] Compiled-component tests: block states (off/ok/problems), Ghost line
      shown/closed/absent, warning in the panel.
- [x] `node --test --test-concurrency=1 frontend/tests/*.test.mjs` and
      `npm --prefix frontend run build` with zero errors.

### Task 7: Requirements, docs, version, verification (§12, §14)

**Files:** `docs/requirements/PRODUCT_REQUIREMENTS.md`,
`docs/requirements/ACCEPTANCE_CRITERIA.md` (+ traceability and manual
scenarios where the register keeps them), `README.md`, `BACKEND.md`,
`ARCHITECTURE.md`, `FRONTEND.md`, `docs/FRONTEND_STRUCTURE.md`, `config.py`,
`release-notes.md`, `PLANS.md`, `docs/PLANS_ARCHIVE.md`,
`docs/archive/README.md`.

Verification also extends `tests/test_req_tool.py` for the real INT-015 links.
Two Windows `EPERM` failures reproduced a test-cache cleanup bug (BUG-065):
`frontend/tests/compiled-lock.test.mjs` holds a real exclusive file handle;
`frontend/tests/svelte-components.mjs` now awaits bounded cleanup retries.
Its closed record is in `docs/plans_bugs_archive.md`. Native check evidence is
in `docs/testing/2026-11-01-interview-knowledge-base.md`.

Steps:

- [x] INT-015 with the §12 text, acceptance criteria 1–12, manual scenarios
      М1–М4; `python tools/req.py --check` green.
- [x] Docs per the AGENTS.md currency table: settings key and index format
      (README, BACKEND), selector in the Interview pipeline (BACKEND,
      ARCHITECTURE), three bridge methods (FRONTEND), new module/test files
      (FRONTEND_STRUCTURE, README test counts).
- [x] `config.APP_VERSION` + README "Status"; `release-notes.md` with "New"
      and "Important" (how to write `index.md`, UTF-8 only, limits).
- [x] Full checks: `pytest tests/ -q`, Node tests, frontend build,
      `req.py --check`.
- [x] One bounded read-only OpenCode/DeepSeek review of the diff; verify
      each finding against the code, fix confirmed ones, rerun the affected
      tests.
      Final feature review: cmdc / DeepSeek V4 Flash completed with no confirmed
      correctness findings. It was read-only and did not replace local tests
      or owner/provider acceptance.
- [x] Manual check in the built app (desktop shortcut target): Preparation
      block, check report on a folder with a broken link/PDF/large file,
      Ghost line. Native local checks on alpha.370 used a synthetic session
      and local mock provider; owner/provider acceptance М1–М3 and owner
      confirmation of М4 remain open.
- [ ] After shipping: PLANS.md section → `docs/PLANS_ARCHIVE.md`, spec/plan
      pair → one line each in `docs/archive/README.md`, files deleted.
      Deferred until owner acceptance and the separately authorized shipment.

### Owner follow-up: role indexes inside an Obsidian vault (2026-11-01)

- [x] Failing tests for shared relative links, nearest/frozen vault boundary,
      and actual Windows junction escapes (including index-directory retarget).
- [x] Resolve linked files within that frozen vault; keep the index in its
      selected folder. Plain directories retain their previous boundary.
- [x] Help/error wording in all 15 locales; docs and INT-015 updated.
- [x] Full tests, build, requirement check and one bounded read-only review.
      Python: 2202 passed, 3 symlink checks skipped; Node: 1093 passed.
      Build and requirement links passed; review had no confirmed findings.
      Native alpha.371 check read the real role index: 19 ready, 0 problems.

The real Frontetica index stays under ForCV and links to shared Innowise_trainee
modules. No general index or course-note copies under the CV folder are needed.
