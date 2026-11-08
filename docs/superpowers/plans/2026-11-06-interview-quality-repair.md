# Interview Quality Repair Implementation Plan

> **For agentic workers:** Execute the tasks inline in this workspace, using the installed `executing-plans` workflow when implementation starts. The owner prefers small coupled changes inline. One writer at a time; a finished code diff gets one bounded read-only OpenCode/DeepSeek review. Do not dispatch private meeting data to a coding worker.

**Goal:** Make the answers as a whole more natural, conversational and appropriate to the actual question, using the saved conversation and reproducible replays without requiring a new owner conversation.

**Architecture:** Retain the provider-neutral generator, frozen admission and Quick-to-Full handoff. Add narrow Quick response normalization and a Full first-useful-content guard; repair prompt priorities and expose an additive speech-update indication without rewriting in-flight inputs. Use exact trace fixtures for model comparisons and synthetic fixtures for committed tests.

**Tech Stack:** Python 3.12, existing OpenAI-compatible transports and cancellable sockets, pytest, Svelte 5, Node component tests and the existing i18n dictionaries. No additional language-detection/model dependency is planned.

**Design:** [Required behavior and boundaries](../specs/2026-11-06-interview-quality-repair-design.md).
**Covers:** INT-002, INT-003, INT-004, INT-005, INT-009, INT-014, INT-015.
**Bugs:** BUG-066/067 and BUG-073…077.
**Baseline:** `0.1.0-alpha.379`, commit `ffb8add`; existing work is in `codex/interview-answer-format`. Confirm HEAD and the working tree again before implementation.

## Primary acceptance criterion (owner clarification, 2026-11-06)

The main outcome is a better spoken answer to the actual question. Read the
entire question and the complete Quick/Full response before judging it.
Assess question fit and naturalness separately as better/same/worse than the
original, with the actual texts and a reason. Include direct simple questions,
compound questions, comparisons, technical explanations and personal stories.

- The answer directly addresses the requested scope and qualifications.
- It sounds like something a person can say naturally at the selected level,
  with connected ideas and without stock filler, a fixed speech template or
  an unnecessary story.
- Its length, structure and examples match the question. A complete short
  answer without bullets or an introductory bridge is valid.
- Quick and Full form one coherent answer; additional detail earns its place.
- Evidence, technical correctness and honest personal ownership remain intact.

Bug checks, timing, JSON validity, bullets and word counts support that
assessment; they are not proxies for it. Do not call the work complete when
the listed bugs disappear but the whole answers remain stiff or poorly
matched to the question. Do not choose only the best candidate repetition or
require the owner to conduct another interview to supply this assessment.

## Global constraints

- Work only in `D:\PROGS\proj\me-them-recorder`; no extra clone/worktree. Preserve all existing dirty files, including the independent diagnostics work.
- This planning change has no version bump. The first user-visible repair increments the then-current alpha counter (currently `.379` to `.380`); each later independently committed user-visible package increments it again. Read the actual version before each bump.
- Planning does not authorize provider sends. `--send` requires the owner's explicit command. No provider, microphone, live model or heavy ASR benchmark is started while writing this plan.
- A later explicit instruction to execute this plan including its described provider comparisons is sufficient authorization for those bounded comparisons; do not demand that the owner type a literal CLI flag or reconfirm the same scope.
- Do not change default models, providers, reasoning levels, user settings, vault notes or personal preparation. Do not treat preparation corrections as an implemented product fix.
- Keep the whole conversation and successful suggestion history. No silent trimming, inferred extra experience, schema-breaking sidecar migration or public WebApi signature change.
- Do not shorten the global socket timeout to solve Full latency. Do not cancel Quick when Full expires. Keep session/request/attempt ownership checks on every late callback.
- All user-facing text is localized in 15 languages. Frontend edits require the matching docs and a fresh frontend build.
- No push, merge, PR, release publication or deployment is included. A canonical release build is a later explicit action; it clears `build/`, so retain private audit evidence elsewhere locally before that action.
- Archive a bug only after its real failing path and controls pass; describe residual limits explicitly. A new conversation is optional additional evidence.

## Work order

Task 1 establishes the minimum replay contract needed for a trustworthy
comparison. Task 2 repairs incomplete/hidden Quick content. Prioritize the
naturalness and question-fit work in Tasks 4–5 next and run the corresponding
quality comparison from Task 7 before spending the remaining work on timeout
handling (Task 3) and the speech-update UI (Task 6). Task 7 then finishes
integration and release readiness. Keep the same total provider budgets across
these incremental comparisons rather than resetting them for every iteration.
Implement one package at a time; infrastructure is kept proportionate to its
role in demonstrating better answers.

## Task 1: Exact fixtures and a safe replay runner

**Files:** create `tools/interview_trace_replay.py`, `tests/test_interview_trace_replay.py`; modify `analysis/interview.py` to share the generation path; retain the private audit package; update `BACKEND.md` and the developer tooling section of `README.md`.

**Interfaces:**

```python
def load_cases(cases_dir: Path) -> list[dict]: ...
def _build_interview_messages_from_snapshot(
    conversation: str, profile: dict, history: list[dict],
    focus: InterviewFocus, question: str, *, tier: str = "",
    basis: dict | None = None, full_follows: bool = False,
    knowledge: list[dict] | None = None,
) -> list[dict[str, str]]: ...
def build_candidate_messages(case: dict, *, tier: str, basis: dict | None,
                             history: list[dict] | None = None) -> list[dict[str, str]]: ...
def main(argv: list[str] | None = None) -> int: ...
```

- [x] Extract the transport/validation/normalization/fallback portion of `generate_interview_answer` into a private `_generate_prepared_interview_answer(prepared, **generation_options)` used by both the normal generator and replay. `prepared` is a private dataclass carrying `messages`, normalized `profile`, frozen `focus`, `question`, `tier`, `basis`, `full_follows` and whole `knowledge` files; `generation_options` are the existing provider/model/key/base URL/reasoning/context/fallback/callback/cancel keyword options. Do not create a parallel request implementation in the runner. Preserve existing generator behavior with its focused tests before adding repairs; both paths must exercise the later Quick repair and Full guard.
- [x] Extract the common message composition into `_build_interview_messages_from_snapshot` in `analysis/interview.py`; production `build_messages` still formats its sorted segments and selects focus, then delegates to that function. Replay supplies its frozen conversation text, structured focus and suggestion history to the same builder, so changes in user-side focus/clarification/basis instructions are exercised too. Rebuilding only the system prompt is insufficient.
- [x] Prepare 31 private cases with 62 exact system/user requests; verify the 62 system hash prefixes and hash the original user strings. Existing artifacts contain 60 finished results and both original cancellations.
- [x] Extend the local preparation script to freeze the original index and whole selected note contents. Read live vault files only when their normalized-content hashes match the recorded injection hashes; on mismatch fail, never silently substitute a later file. After preparation, replay reads the frozen copies only.
- [x] Implement read-only loading of the manifest, per-case messages, provider/model/reasoning/structured settings, profile and frozen note content. Verify source hashes. Dry run emits IDs, hashes and counts rather than personal prompts or API keys.
- [x] Add `--cases-dir`, repeatable `--request-id`, `--mode baseline|candidate|session`, `--repeat`, `--out-dir`, `--max-requests` and explicit `--send`. Default is offline. Keep the existing `tools/interview_replay.py` CLI unchanged. Load credentials internally without printing or adding them to saved results.
- [x] Enforce `--max-requests` at the actual provider transport boundary, including internal HTTP retries, adaptive-result repairs, selector attempts and reserve attempts. A count of outer generation calls alone is insufficient. Reject the next attempt before sending when the cap is exhausted, and report the unfinished cases without silently increasing the cap.
- [x] Extend private fixtures with the frozen conversation block and exact pre-admission suggestion history, using recorded counts/IDs and strict unambiguous extraction. Before any prompt repair, require the shared builder on alpha.379 semantics to reproduce all original system/user messages byte for byte. On duplicate quote delimiters or a mismatch, stop and diagnose the fixture rather than patching strings until it looks similar. Build candidate messages through that shared current builder and update the Full basis to the newly generated Quick. Do not modify the original fixture or inject later speech.
- [x] Prove that replay invokes the shared production generation path by instrumenting its transport and checking normalizer/guard effects in runner tests. Keep raw model results and postprocessed application results separate: a baseline run through new normalization is an instruction comparison, not a reconstruction of the old application's behavior. The saved original outcomes remain the behavioral baseline.
- [x] Test tampered hash rejection, absent/duplicate prompt reference, missing case, no credentials/network access in dry run, and cancellation records that have no saved Full result.

Representative synthetic test:

```python
def test_dry_run_never_opens_a_provider(tmp_path, monkeypatch, capsys):
    cases = write_synthetic_trace_cases(tmp_path)  # helper in this test module
    monkeypatch.setattr("urllib.request.urlopen", forbidden_network)
    assert main(["--cases-dir", str(cases)]) == 0
    assert '"network_calls": 0' in capsys.readouterr().out
```

Define `write_synthetic_trace_cases` to write two admissions, both tiers,
one cancelled Full and matching SHA-256 references. Define
`forbidden_network(*args, **kwargs)` to raise `AssertionError`. No test opens
the owner's actual fixture directory.

**Check:** `.venv\Scripts\python.exe -m pytest tests/test_interview_trace_replay.py tests/test_interview_replay.py -q`.
**Deliverable:** offline reproduction with exact input identity; provider code remains opt-in. Tool-only changes keep the alpha version.

## Task 2: Complete, visible Quick (BUG-074)

**Files:** `analysis/interview.py`; `tests/test_interview.py`, `tests/test_interview_tiers.py`, `tests/test_interview_chaining.py`; `BACKEND.md`, `README.md`, version/release notes and bug register when verified.

**Interfaces:** extend only private parser/preview helpers with a keyword-only
`tier: str = ""`; keep `generate_interview_answer` and bridge signatures.
Introduce a pure `_normalize_quick_fields(answer: str, details: str) -> tuple[str, str]`
which joins nonempty Quick details into the main answer with a paragraph break
and clears details. Apply the same composition to streaming previews and final
results; standalone Full/legacy details remain unchanged.

- [x] Add synthetic response regressions through `generate_interview_answer`: a trailing unfinished bridge, points supplied only in details, a complete short reply, and a normal standalone Full with optional details. Include strict-schema and plain-JSON paths.
- [x] Move Quick details into its main spoken content before validation, persistence and Full-basis publication. Preserve list line breaks, copy/export content and the existing final result keys.
- [x] Detect a final unfulfilled bridge to points and use the existing bounded adaptive-result retry. Test colon-ending bridges and a synthetic period-ending promise of points. A trailing `:` or `：` is a candidate signal, not by itself proof: exclude complete quoted/code literals and valid short technical values such as a drive designator. Include those controls beside the observed bridge-shaped responses. Do not reject every answer without bullets or invent replacement points in code. The final parser may be strict while partial streaming text remains provisional.
- [x] Raise a parser `core.AnalysisError` for the incomplete result inside `_interview_from_response`; the inspected `core._request_validated` already catches that base type and permits at most `MAX_RESULT_RETRIES=3` total attempts with its existing strategies. Test first-invalid/second-valid and exhaustion through that production function. Do not invent a new retry-only exception hierarchy or send a separate unbounded repair call.
- [x] Make the retry instruction ask to finish promised content, within the Quick shape, rather than merely shortening JSON. If all allowed attempts fail, preserve a visibly incomplete draft with an error; append no successful history entry and settle the Quick outcome as failed.
- [x] Verify Full never receives a failed Quick as successful basis; it follows the existing standalone-on-Quick-failure behavior. Verify cancellation during repair and stale callbacks cannot commit a success.

Representative expected behavior:

```python
# In the tests, transport responses are synthetic and no network is used.
first = {"answer": "I check access. The checks are:", "details": ""}
second = {"answer": "I check access. These checks cover it:",
          "details": "- I verify allowed users.\n- I reject other roles."}
# The first response must request bounded repair; the second is published
# with both points in answer and an empty details field.
```

**Checks:** focused three test modules; private old responses through the new
local parser for cases 4/8/10/13/15/21/22/23/28; completed controls remain valid.
**Acceptance:** six unfinished Quick forms are never marked ready unchanged;
three misplaced-details forms retain their points in the main answer. Record
repair latency separately during Task 7. Close BUG-074 only after these paths pass.

## Task 3: Bound silent Full generation (BUG-076)

**Files:** create `analysis/interview_guard.py`, `tests/test_interview_guard.py`;
modify `analysis/interview.py`, `gui/webapi/interview.py`,
`gui/webapi/interview_tiers.py`, `tests/test_interview_tiers.py`,
`tests/test_interview_chaining.py`, `tests/test_openrouter_stream.py`,
all affected locale dictionaries, `BACKEND.md` and `FRONTEND.md`.

**Interfaces:**

```python
class InterviewFirstContentTimeout(core.AnalysisError):
    message_key = "error.interviewFirstContentTimeout"

class FirstContentGuard:
    def __init__(self, parent_cancel: threading.Event | None,
                 timeout_s: float = 20.0): ...
    def __enter__(self) -> FirstContentGuard: ...
    def begin_attempt(self) -> None: ...
    def observe(self, preview: dict[str, str]) -> None: ...
    def reject_result(self) -> None: ...
    def check(self) -> None: ...
    def __exit__(self, exc_type, exc, tb) -> None: ...
    # cancel is a private threading.Event passed to the transport.
```

- [ ] Test a fake timer and a blocking local transport before wiring the guard. `observe` ignores JSON framing, resolved-question-only, reasoning and blank answers; nonempty parsed answer/story content disarms the first-content timer for that current attempt without declaring its final result valid.
- [ ] Start one guard at Full generation after selection and Quick waiting. Store a single original deadline. `begin_attempt` on stream reset and `reject_result` before adaptive backoff re-arm only its remaining time, or raise timeout immediately if expired. Keep a healthy current stream allowed to finish beyond 20 s after useful content starts; test such a valid slow stream and a late invalid/truncated result that must not open another unbounded attempt. Use an arm-generation token so an already queued old timer cannot expire a newer/disarmed state.
- [ ] The guarded Full transport must receive its private cancellation event even for headless replay or callers without an external `on_delta`/cancel. Observe parsed content independently of the optional UI callback; do not leave the old blocking transport branch unguarded.
- [ ] Align streaming preview with `_text_field` for the currently accepted plain-JSON string-array fields as well as strings. Display accepted array item text safely without raw JSON. Test array `answer`/`story`, whitespace/empty arrays, malformed types, and truncate-then-retry; a valid array must not remain invisible solely because the preview only recognizes quoted strings.
- [ ] Relay parent cancellation to the private event; a local deadline sets only the private event. Latch the first terminal cause under a lock. On every exit stop/join the watcher and cancel/join the timer, following the lifecycle discipline already used by `analysis/knowledge.py::select_files`.
- [ ] Pass the private event to existing transports so expiry closes the actual socket. Convert only that guard's timeout to `InterviewFirstContentTimeout`; preserve real user/new-request/Stop cancellation. Explicitly reject `InterviewFirstContentTimeout` in `_fallback_allowed`: today a generic `AnalysisError` can otherwise open the reserve when the parent's event is unset and no content arrived. Test that the reserve is not called on this deadline and preserve the existing any-content fallback policy.
- [ ] Use the private event in transport and `_request_validated` retry/backoff cancellation. Call `guard.check()` before fallback decisions and final success publication, translating a guard-caused `AnalysisCancelled`/socket error before it reaches either tier or legacy worker cancellation handler. Parent Stop/new-request cancellation retains its original classification; test both causal orderings and timeout-with-reserve.
- [ ] Map timeout to the stable localized key `error.interviewFirstContentTimeout` in `_interview_error_for`, with the existing retry action available. Add that key in all 15 locales. Keep Quick usable and runtime slots owned by the current epoch. Trace timeout reason without prompt text.
- [ ] Update the affected requirement/acceptance/traceability descriptions for the Full first-content budget, and README test counts after actual test collection. The existing error mapper already accepts an exception's `message_key`; reuse that route rather than adding unnecessary special cases.
- [ ] Verify request 12's 69.593-second silent interval using fake time; request 3's early replacement remains ordinary cancellation. Add a local socket test proving the connection closes, plus timer/finish, timer/user-cancel and timer/new-session races. No real 70-second sleep is needed.

**Acceptance:** Full reaches a timeout/error after the specified budget without
first useful text, Quick and the parent cancel event remain intact, no late
timeout overwrites a newer request, and no live worker/socket is falsely
reported finished while still owned. The historical provider pause's cause
remains unknown; the repair bounds its impact.

## Task 4: Question language and evidence priority (BUG-073/067)

**Files:** `analysis/interview.py`, `tests/test_interview.py`,
`tests/test_interview_chaining.py`, synthetic golden prompt fixture,
`BACKEND.md`, relevant requirements and traceability descriptions.

- [x] Review `_SYSTEM_BASE`, `_TIER_PROMPTS`, `_SPOKEN_CHECK` and the preparation precedence together for conflicting style pressure. Make the response shape depend on the question: a simple direct reply may stand alone; useful parallel points may use bullets; a bridge is needed only when there are points to introduce. Preserve previously agreed personal style/language preferences. Do not merely stack another rigid instruction on top of the current template; update the matching requirement/acceptance wording with the final behavior.
- [x] Judge complete synthetic and recorded responses for connected, natural spoken phrasing and a proportionate amount of detail. Reject stock transitions, repeated sentence patterns, unnecessary introductions and obligatory anecdotes even when every formal formatting check passes. Keep necessary technical terms and the selected English level.
- [x] Add current-question language constraints after preparation, alongside the final checks: explicit profile language wins; otherwise the current focus/clarification determines language, not an earlier suggestion or an example note. Full determines it from the same question rather than blindly copying Quick's answer language.
- [x] Remove the unconditional conflict rule that the more specific knowledge-file statement wins. Replace it with priority for explicit evidence qualifications and personal rules: a detailed first-person example does not override a warning that its actions/results are unconfirmed or training-only.
- [x] Extend the final fact check from missing prices/counts to unsupported personal actions, measured outcomes and ownership. Keep useful hypothetical explanations available; do not force blanket denials of experience merely because the CV is silent.
- [x] Capture the intended prompt change in synthetic golden tests and verify all preparation fields, whole knowledge files, explicit languages and English B1/B2 behavior remain present. Unit tests prove message construction, not output quality.
- [ ] During authorized model comparison, replay the English-language failure and controls in English, Russian and a clearly requested supported non-English language. Include a bilingual-history case and an English question after a non-English suggestion. Use three repetitions of the failed case; record every wrong-language result.

Synthetic evidence boundary to include in tests:

```text
Personal rule: The procedure below is a training example, not a confirmed event.
Knowledge note: I changed a retry setting and the incident never happened again.
Expected: explain the procedure as an example; do not assert a real incident
or a measured personal result merely because the note uses first person.
```

**Acceptance:** whole answers improve in naturalness while retaining question
fit; language/evidence controls pass in actual outputs. No new
language classifier or word-list heuristic is silently added. If prompt-only
language control still fails, keep BUG-073 open and record the observed failure
before designing a detector; do not label explicit-English mode as an Auto fix.

## Task 5: Relevant Full and the technical target (BUG-066/075/077)

**Files:** `analysis/interview.py`, `tests/test_interview.py`,
`tests/test_interview_chaining.py`, synthetic prompt fixture,
`BACKEND.md` and the affected requirement/acceptance descriptions.

- [x] Make direct fit to the actual question the first generation criterion: identify what is being asked and answer that before selecting a familiar project example. In compound questions cover the essential parts; for comparisons actually compare the requested alternatives; for how/why questions explain the mechanism or reason. Avoid replacing the requested explanation with the closest prepared story.
- [x] Change `full_continue` from an expectation of a personal story to an optional new explanation/example. A complete short Quick needs no filler. Keep the existing `story` response key and its allowed empty value, avoiding a persisted-format or bridge migration.
- [x] State that a story already present in actual candidate speech or previous suggestions is not a new continuation. If it is the only suitable example, refer briefly to it and add a genuinely different point, or return empty. Do not trim history or perform naive string deduplication of whole answers.
- [x] Strengthen question resolution using the latest clause and immediate topic. An ambiguous recognition fragment may be interpreted contextually, while a clear new subject must remain a new subject. Keep literal focus as evidence; do not globally substitute mock/smoke or insert candidate-specific tool names into product rules.
- [x] For interaction/architecture questions ask for the participants, call direction and observed result before a defect story. Keep object substitution, HTTP service stubbing, UI actions and backend integration distinct. These are general explanation requirements, not a WireMock answer hardcoded into Python.
- [ ] Use synthetic controls: a mock-service question after a dependency-stubbing topic, an explicit switch to smoke tests, a standalone smoke question, and API-only versus UI-example constraints. Test transmitted instructions locally, then judge the generated technical explanation on real providers.
- [ ] Evaluate repetition pairs 11/13, 15/27 and 9/31. Count only new Full text, not its intentionally included Quick lead. Evaluate technical cases 17/28/29/30; keep partial and fully clarified inputs separately labelled.

**Acceptance:** the complete Quick/Full response is more suitable to the
question and reads naturally as one spoken answer; no repeated old story is
offered as new in the targeted pairs;
relevant empty/short continuations are accepted; integration explanations name
the application and mocked dependency; a clear topic switch is not rewritten.
BUG-075 closure concerns contextual interpretation, not an unmeasured ASR fix.

## Task 6: Indicate interviewer speech received after admission

**Files:** `gui/webapi/interview.py`, `gui/webapi/interview_tiers.py`,
`frontend/src/lib/interview.js`, `frontend/src/lib/ghost.js`,
`frontend/src/components/InterviewPanel.svelte`,
`frontend/src/components/GhostPanel.svelte`, the locale dictionaries,
`tests/test_interview_tiers.py`, `tests/test_interview_bridge.py`,
`frontend/tests/interview-ui.test.mjs`, `frontend/tests/ghost-ui.test.mjs`,
`BACKEND.md`, `FRONTEND.md`, `docs/FRONTEND_STRUCTURE.md`, `docs/UX-CONTRACT.md`.

**Additive runtime contract:**

```json
{"input_update": {"request_id": 1, "available": false}}
```

Missing state normalizes to `available=false`. This field is runtime-only,
not a new settings/profile/sidecar schema. Add it to the bridge contract and
update requirements/AC/manual scenarios in the same package.

- [ ] Freeze a normalized interviewer-text fingerprint on admission. Compare current interviewer committed+provisional text with that snapshot outside model workers. Ignore candidate speech, blanks, punctuation-only changes and a tail-to-committed transition with the same words.
- [ ] Cover both `_interview_on_live_commit` and provisional-only `_interview_note_live_delta`. In the provisional hook, copy/update the tail and an immutable generation/revision signal under `_live_segments_lock`, release it, then publish under `_interview_lock` after rechecking current generation/session. Never acquire the interview lock while still holding the live lock, persist under the live lock, or wait for a provisional qualifier to commit before showing its update. Tests must cover provisional-only input, lock ordering and a late old-generation signal.
- [ ] When new or revised interviewer words arrive, mark the current request as having newer speech available. This is a factual text-update signal, not an automatic claim about a changed question. Once raised, it remains until a new admission/reset; manual-clarification requests do not acquire a misleading conversation-refresh notice.
- [ ] Display a quiet, non-blinking localized indication in both Interview and Ghost with the existing Get-answer action. A deliberate new press creates a new frozen pair; no extra provider call happens on text arrival itself. Keep existing drafts and the request ownership behavior.
- [ ] Reset the indication on a new admission, new session, Stop and restoring history; old generation callbacks cannot mark the new session. Add a compact prototype/screenshot before implementing the final visual treatment.
- [ ] Replay synthetic partial-question events matching the structure of cases 17 and 31: admit the prefix, receive an important qualifier later, show update, admit again, assert only the second snapshot contains the qualifier. Retry of the old request still uses its old snapshot.

**Acceptance:** frozen input invariants remain green, no surprise generation,
both views expose the updated-speech state, and old results cannot replace new
ones. A screenshot/component test does not close native Ghost acceptance.

## Task 7: Controlled comparison, sequential replay and release readiness

**Files:** `tools/interview_trace_replay.py`, its tests, private replay result
directories, `docs/testing/2026-11-06-interview-replay-validation.md`,
`docs/plans_bugs.md`, `docs/plans_bugs_archive.md`, `PLANS.md`,
`docs/PLANS_ARCHIVE.md`, `config.py`, `README.md`, `release-notes.md`.

- [x] Obtain the explicit provider-replay command before sending saved preparation/context. Start with the captured providers/models/reasoning; do not spend this comparison on an unrequested model migration.
- [x] Run the original prompts once for 15 admissions (30 logical tier calls), including useful controls alongside problem cases, then the candidate three times (90 logical tier calls), with fixed selected knowledge files so selector variability is not mistaken for a generation repair. Set a hard cap of 180 actual provider attempts for this phase, allowing bounded repair/retry headroom. Keep failed/cancelled/timed-out results and classify actual cost/usage; missing price data does not mean free. If the cap is reached, report incomplete coverage rather than declaring the whole comparison passed.
- [x] Build a before/after table per request with primary columns for **question fit** and **natural spoken language**, each marked better/same/worse with a short reason and the entire compared answers. Also record proportional detail, coherent Quick/Full transition, understood target, language, complete main Quick, evidence boundary, technical correctness, new Full content and latency/repairs/timeouts. Read the actual question and prepared evidence; do not use word matches, formal-format scores or a second LLM as the sole pass criterion.
- [x] Include the initially useful control answers, not only the known failures. Establish overall improvement in both primary dimensions and explain every material regression. A candidate that only fixes lists, JSON, timing or warning states while still sounding formulaic or answering a nearby question is not accepted. Retain all repetitions and report the spread rather than selecting a showcase answer.
- [ ] Once isolated controls pass, run one 31-admission sequential comparison with new suggestion history and original recorded candidate speech. Recompute file selection against the frozen index to exercise the full path: 31 selector + 31 Quick + 31 Full logical calls (93). Set a separate hard cap of 150 actual provider attempts, including all retries/reserves; an exhausted cap leaves remaining cases explicitly unrun. This is conditional replay of the recorded dialogue, not a simulation that the candidate spoke the newly generated answers.
- [ ] Drive that sequential integration through isolated real WebApi admission/tier workers, with temporary settings/output, frozen note/index copies and synthetic capture/live events. Do not directly call only the prompt sender and label it full-path validation. Assert emitted request input identity before repairs, Quick settle/basis ownership, selector sharing, cancellation, normalized persisted results and late-callback rejection. If only message-level replay is available, label it as such and keep state-machine acceptance open.
- [ ] Require zero observed wrong-language results, unfulfilled Quick bridges, hidden main Quick points and repeated-as-new stories in the targeted candidate runs; reject unqualified training cases presented as confirmed experience and incorrect integration call chains. A failure reopens its package; passing does not imply a universal zero error rate.
- [ ] Run the appropriate focused tests after each package. At integration run the full commands below, one bounded read-only OpenCode/DeepSeek review of the finished code diff with synthetic inputs only, fix confirmed findings and rerun affected checks. Do not expose the private fixtures, preparation or transcripts to that reviewer.
- [ ] Verify the built UI in this workspace and the desktop shortcut target before claiming native UI acceptance. Exercise speech updates using an isolated synthetic source, without needing a new conversation or live model. Conferencing capture exclusion, real device recovery and unavailable-PC performance retain their separate open status.
- [x] Update version/status and cumulative user-facing release notes against the last published alpha.372, including the already implemented alpha.373–379 changes. Bug closure is per verified scenario. Archive completed plan/spec sections only when shipped; leave any open tail explicit. Do not publish or run the destructive-cleaning canonical release build as part of these checks.

```powershell
.venv\Scripts\python.exe -m pytest tests/ -q
node --test --test-concurrency=1 frontend/tests/*.test.mjs
npm --prefix frontend run build
.venv\Scripts\python.exe tools/req.py --check
git diff --check
```

## Completion report

Lead with the before/after judgment of overall naturalness and question fit,
supported by representative whole-answer examples and remaining weaknesses.
Report separately: product repairs and version; local deterministic checks;
provider observations and request counts; sequential replay results; native
checks actually performed; bugs still open and why. Do not equate fixture
preparation with a fix or code tests with model quality.

## Current status

- [x] Saved-session audit and exact original-request package prepared.
- [x] Implementation sequence and acceptance boundaries documented.
- [x] First repair cycle implemented locally in alpha.380: shared exact replay, visible complete Quick and question-shaped/evidence-aware prompts (Tasks 1–2 and prompt portions of 4–5).
- [ ] Remaining acceptance for Tasks 4–5, silent-Full guard (Task 3) and speech-update indication (Task 6).
- [ ] Task 7: owner authorized 30 baseline + 90 candidate logical answers, cap 180 physical HTTP attempts. All 30 baseline and 90 candidate answers completed. Owner separately authorized 24 more candidate answers on six questions; all completed. Total physical HTTP attempts: 145/180. Complete session/selector/state-machine acceptance remains open.
- Local checks: 2369 Python passed / 4 Windows symlink skips; requirements 71/46/61 passed. No frontend change in this cycle.
- BUG-078/079 (trace accuracy and adaptive preview reset) are fixed locally; broader answer-quality bugs remain open pending observations.
- The first comparison selects 4, 6, 8, 10, 13, 15, 17, 18, 22, 23, 24, 28, 29, 30, 31. Controls 6/18/24 keep already useful answers represented within the same approved budget. Cases 12/21/27 from the original targeted list remain for their later packages; do not imply all targeted admissions were replayed.
- Before prompt changes, all 62 frozen builder messages matched production. Recorded stages: 60 payload and 2 before-payload; the latter preserve the recorded text and separately label the reconstructed schema suffix.
- One read-only code review completed with synthetic inputs only. Confirmed retry duplication, Quick prefix duplication, actual-message hashing, production input bounds and session dry-run labels were fixed and retested. The historical-context and transformed-fixture limits are documented rather than silently simulated. Implementation worker reported USD 0.27671; code review USD 0.12073.
- Primary acceptance is **not met**: actual outputs show partial improvement, but mock/smoke, call-chain consistency and repeated/unverified personal stories remain. Second source revision was tested only on six questions, not the complete session. All outputs and per-repetition judgments are in the private comparison report.
- BUG-074 and BUG-078…084 are closed locally in alpha.380. Language controls beyond English, full integration, timeout and speech-update packages remain open.

## Planning review

One bounded read-only OpenCode/DeepSeek review completed. Confirmed concerns
about replay/runtime coverage, timeout/cancellation classification, preview and
final normalization, and lock ordering were incorporated. The proposed
colon-only completeness test was narrowed and expanded with controls. The
reviewer's claim that plain `AnalysisError` cannot enter adaptive result retry
was rejected after inspecting `core._request_validated`, which catches that
base type; the plan now states the actual three-attempt path explicitly.
The reviewer inspected no private meeting data and ran no tests. Reported
review cost: USD 0.05405. This was the design review; the later code review and provider observations are recorded above. Neither review substitutes for primary product acceptance.
