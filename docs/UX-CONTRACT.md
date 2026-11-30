# UX Contract

> Durable cross-screen behavior for Me/Them Recorder. Visual rationale and
> token values live in `DESIGN.md`; runtime truth lives in
> `frontend/src/styles/theme.css` (canonical) and the shared components below.
> Root map/docs updates stay with the final owner; this file records only
> behavior decided and implemented here.

## Product context

- Audience: interview candidates and meeting note-takers on Windows.
- Primary jobs: record a Call, read live text, get interview answer
  suggestions, review saved meetings.
- Target market(s): global desktop; no Japan-market domain evidence — Japanese
  is a supported locale, not a market scope.
- Active locales: en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi.
- Language/content register and native-review policy: plain verbs, sentence
  case; backend emits locale-agnostic `{key, params}` rendered via `$msg`;
  locale fallback is English.
- Timezone/calendar policy: local device time; history groups by local day.
- Accessibility target: WCAG 2.2 AA.

## Business-context sources

| Domain / scope | Authoritative source | Source type | Reviewed date |
|---|---|---|---|
| Interview behavior INT-001..007 | `docs/superpowers/specs/2026-10-07-interview-mode-design.md` | Product spec | 2026-10-07 |
| Interview context mechanics | `docs/research/2026-10-07-interview-context-mechanics.md` | Research | 2026-10-07 |
| Bridge snapshot/event shapes | `frontend/src/lib/interview.js` + `frontend/src/lib/bridge.js` | API contract (frontend half; backend owner implements `gui/webapi/interview.py` concurrently) | 2026-10-07 |
| Recording/transcription lifecycle | `ARCHITECTURE.md`, `BACKEND.md` | Architecture | pre-existing |

## Visual contract

- Project `DESIGN.md`: `./DESIGN.md` (this changeset).
- Token ownership model: mirror — `DESIGN.md` mirrors the existing runtime canonical.
- Runtime design-system/token source: `frontend/src/styles/theme.css`.
- Mapping/export/adapters: none (same file consumed directly, no generation).
- Token drift gate: same-changeset rule (AGENTS.md documentation currency).
- Supported themes: dark / light × studio / indigo (`data-theme`, `data-style`).
- Design-context owner/review policy: the bounded local review described in
  `docs/DEVELOPMENT_WORKFLOW.md`.

## Canonical UI Map

| Capability | Canonical owner | Source of truth | Allowed variants | Verification |
|---|---|---|---|---|
| Table Selection | n/a — no data grids (history is a ledger, no selection model) | — | — | — |
| Select/Listbox | Authored: `frontend/src/components/Dropdown.svelte` | DESIGN + this contract | none (native `<select>` not used where popup geometry is contractual) | keyboard + popup tests (`compiled-lock`, dialog/dropdown suites) |
| Date | n/a — no date inputs | — | — | — |
| Form | Explicit-commit dialogs: visible labels, inline errors, first-invalid focus, value preservation, no per-keystroke autosave (`InterviewSetup`, `GlossaryHubDialog`, `ConfirmDialog`) | This contract | create / edit | `interview.test.mjs` (validation), `interview-ui.test.mjs` (compiled) |
| Scrollbar | Global application stylesheet (`theme.css` 6px baseline, thumb/track/hover) | DESIGN.md | geometry exceptions only (internal pane scrollers) | computed style / visual |
| Toast | Shared provider: `bridge.showToast` + `feedback.js` announce + durable `messages` log (dedupe by key+params) | This contract | success / warning / info / error | live-region behavior in Q&A/interview suites |
| CRUD | n/a — no CRUD entities (meetings are append/delete via themed confirms) | — | — | — |

## Component behavior

Preparation is one saved profile with separate editable drafts per dialog.
A clean draft follows the latest saved settings on reopen/hydration or a save
from another dialog; a dirty/rejected draft keeps the user's input. The card
exists only in the Interview mode; Interview → Call → Interview brings it back
with the same workflow, including the saved language.

Interview/Ghost Stop releases the streaming engine for the next manual Start.
Whole source-audio saving belongs to an independent frozen recording: pending
saves do not disable Start; failures stay visible with per-recording Retry and
protect exit/deletion. The shared `RecordingSaveStatus` renders this condition
in both presentations. Actual stopping and a separately running transcription
disable Start with its reason. Saved suggestions keep their original meeting.

| Component | Default | Hover | Focus | Active | Disabled | Busy | Error |
|---|---|---|---|---|---|---|---|
| Button (`.btn-primary`) | lit lamp | lamp hover | halo | lamp active | 0.45, no handler | same geometry, spinner/label held | n/a |
| Button (`.btn-ghost`) | framed quiet | accent hairline | halo | accent wash | 0.45 | same geometry | n/a |
| Icon button | quiet | strong fill | halo | pressed fill | 0.45 | n/a | n/a |
| Input/textarea | `bg-elev-2` hairline | n/a (border constant) | halo | n/a | dimmed | n/a | danger border + inline `hint danger` + `aria-invalid`/`aria-describedby` |
| Secret input | masked + show/hide | — | halo | — | — | — | — |
| Search | clear X + 300ms debounce, IME-safe | — | halo | — | — | cancels pending | no-results state |
| Textarea | `resize: none`, sufficient rows | — | halo | — | — | — | preserved value |
| History ledger | grouped rows, actions always visible (quiet at rest, full on hover/focus) | quiet fill | halo | pressed | — | — | malformed files omitted |

## Dataset navigation

Ghost uses a compact 600×220 initial surface with a 520×180 native minimum
(both scaled for DPI). Answer content alone can grow/shrink its height up to
90% of monitor work height; longer content scrolls. Both answers are visible
by default, with both/quick/full presentation controls that never generate a
request. The overlay exposes opacity and a labelled Hotkeys disclosure; tier
provider/model/reserve editing belongs to preparation through GhostSettings.
The header grip moves the window; keyboard activation opens the native move
loop. Background alpha belongs to the Ghost surface and never fades text. The root
document canvas stays transparent from first paint; ordinary opaque paint belongs
to `.app` so Ghost can clear it without losing native alpha.

- Admin tables: none.
- Exploratory lists: history ledger (text/date/calendar/period AND-filters,
  recency groups, week default widening to All rather than dead-ending);
  interview history (`<details>` per suggestion, keyed by entry id).
- URL state: none (desktop app; transient tab/view state stays in stores).
  Override reason: non-shareable local-first state, no routing.
- Page size: n/a.
- Empty/no-results/error/loading treatment: EmptyState for welcome,
  inline `notice` cards with recovery for failures, indeterminate shimmer
  where no percent exists, never fake 0%.
- Back/scroll restoration: drawer auto-follow pauses on manual scroll-up and
  resumes at bottom; streaming drafts never steal scroll or selection.
- Selection scope: n/a.

## Flow ledger

| Operation | Trigger | Pending | Success destination | Success feedback | Failure recovery | Focus outcome | Source ref |
|---|---|---|---|---|---|---|---|
| Choose Interview mode | Sidebar Mode tile | mode switch / setup consent | preparation card on the idle recorder | `warn.interviewEngineSwitched` when the engine changes | toast or consent, cancel leaves the mode unchanged | preparation dialog (auto) | INT-008 |
| Save preparation | Dialog Save | Save disabled | dialog closes | `interview.saved` toast | inline `notice danger`, values kept, dialog stays | first-invalid field | INT-001 |
| Discard preparation | Dialog Discard | — | dialog closes | none (explicit) | n/a | returns to Prepare | INT-001 |
| Get answer | Get answer / Ctrl+Enter (IME-safe), no question input; a visible gray interviewer tail is requestable | shared admission, Cancel slot | frozen request includes the marked live draft; archive waits for normal commit | `interview.ready` announce | inline error card + Retry (frozen) and Get (fresh) | stays in field | INT-002..004 |
| Clarify question | Optional blank closed details (never auto-filled) | — | stays blank/closed | none | over-limit blocks with an error visible even when closed; Use conversation shows only with a manual edit and resets to null | stays in editor | INT-002 |
| Cancel suggestion | Cancel | immediate | idle, history kept | `interview.cancelled` announce | late answer ignored by job-id match | stays in panel | INT-005 |
| Retry suggestion | Retry | shared admission | draft streams | `interview.ready` | same error card, question preserved | stays in panel | INT-005 |
| Retry interview save | Retry saving | `interviewPending` | `save_error` cleared | toast ok | card persists, session stays in memory | stays in panel | INT-006 |
| Open restored interview | History meeting with sidecar | — | workspace Interview tab | tab appears | corrupt sidecar warns, transcript still opens | stays in workspace | INT-006 |
| New recording | Accepted Start only | — | fresh session, mode+profile kept | transport | rejected Start never clears | transport | INT-003/005 |
| Meet auto-start | Browser joins a Meet call while the feature is on | ordinary Start admission, then token claim | recording with the meeting's title in empty fields | `status.meetRecording`; the floating strip (choice for a new meeting) over any view; window hidden/unfocused → Windows notification + `meet_start` sound | refused Start shows its usual message, nothing is claimed; busy app → `warn.meetSkippedBusy` | focus untouched (window may be hidden) | MEET-002/003 |
| Don't record | Strip button in the first 30 s, or "Never" | `busy` disables the strip | idle, no file of the recording | `status.meetDiscarded` | late click → `error.meetDiscardExpired`, recording continues | stays on the current view | MEET-004 |
| Meet auto-stop | Browser released the mic for 60 s | ordinary Stop | normal save flow | usual Stop feedback | as Stop | as Stop | MEET-002 |

## Navigation and responsive behavior

- Route document title policy: single-window app; TopBar names the app.
- Route error / 403 page behavior: n/a (local app, no auth routes).
- Breadcrumb/tab/route-state policy: `view` (recorder/history/workspace) +
  `meetingTab` (transcript/summary/questions/interview/participation);
  readiness is a small out-of-flow dot, never width-shifting pills.
- Sidebar/drawer/bottom-sheet transformation: live drawer fills the recorder
   below the compact transport; with interview on, transcript and
  `InterviewPanel` share a bounded responsive grid
  (`auto-fit, minmax(min(100%, 340px), 1fr)`) in the remaining height —
  wide panes adjacent; narrow panes stack (default 540px centre column
  stacks; 200% zoom stacks instead of clipping), and a Recorder
  `inline-size` container query at `width < 692px` gives the stacked
  answer pane 2/3 of the available height (`1fr/2fr`). Exactly one
  primary Get/Cancel action sits in `.interview-controls` (non-shrinking)
  outside the `.interview-body` scroller. Scroll ownership is
  per-pane (live list and interview body scroll independently, headers
  never shrink) — the row itself never scrolls, so every action stays
  reachable).
- Responsive table strategy: n/a.
- Truncation/full-value access: job label and history questions ellipsis with
  `title`; answers render bold key phrases and bullet lists as text
  (never HTML), selectable; Copy gives plain text without markers.
- Focus restoration and sticky-obstruction policy: Dialog stack restores
  opener focus; streaming never moves focus; toasts never contain the only
  copy of actionable errors.

## Overlays and feedback

- Dialog primitive: `Dialog.svelte` (focus trap, inert background, Escape,
  labelled, opener restore). Interview preparation uses `size="xxl"`.
- Destructive confirmation levels: themed `ConfirmHost` (rename/delete/clear);
  typed confirmation not used (no rare irreversible ops in scope).
- Toast placement/duration/deduplication: global layer above dialogs, 4s
  unpaused reading time, warn/error also logged to the messages dialog
  (signature dedupe), info/ok transient.
- Alert/banner scope and persistence: inline `notice` cards own field/panel
  errors until resolved; inline readiness hints (for example Interview's
  `requireLive`) persist while true with a settings jump action.
- Tooltip delay/dismissal: `title` on truncated labels/buttons only.
- Unsaved-changes behavior: preparation draft survives close/reopen until
  saved or explicitly discarded; navigation never silently drops it.
- Layer/z-index contract: dialog overlay (100+) > Dropdown popup (30) >
  drawer content (5) > toasts (top layer above dialogs).

## Async and resilience

- Mutation default: pessimistic with local draft preservation (profile save,
  interview save); single-flight admission for job starts (double press =
  one job).
- Idempotency and duplicate-submit policy: `jobRequest` shares one in-flight
  ask/retry; buttons disable on `interviewPending` + session state.
- Auto-save/draft recovery: no per-keystroke autosave for preparation;
  sidecar autosaves at ask/success/Stop/periodic (backend); `save_error`
  keeps the full session in memory with explicit retry.
- Offline/read-stale/write behavior: local-first; provider failures are
  inline errors with Retry, never silent; missing AI key blocks only asking,
  never local recording.
- Retry/backoff/timeout behavior: transport retries live in the backend
  (`core` helpers); UI retries are explicit user actions, unbounded but
  single-flight.
- Version conflict and multi-tab behavior: single-instance guard owns
  settings writes; one recording = one session, new Start invalidates old
  UI tasks by session/job id.
- Session expiry/re-authentication: n/a (API keys, no sessions).
- Long-running progress and return path: indeterminate drafting state with
  Cancel; result stays mounted; history entries accumulate read-only.
- Stale-request cancellation/invalidation and pending-state ownership:
  deltas/questions match `session_id` (+ `job_id` for drafts); mismatches
  are dropped; snapshots replace history wholesale (no append duplicates).
- Dialog/form preservation and retry after mutation failure: values survive
  failure, close, and reopen until saved or explicitly discarded.

## Action admission (APP-012)

One backend table (`gui/webapi/admission.py`) decides whether an action may
run while other work runs; the page reads the decisions (`admission` event,
`lib/admission.js`) and adds no lock of its own. Every refusal names the
resource it protects; a lock without one is a bug.

| Action | Waits for |
|---|---|
| View navigation, Settings dialog, theme, UI language, copy, export | never |
| Rename / delete a meeting | only work writing that meeting (its audio save, a pass, a summary, a question, a batch job) |
| Start recording | saving, an active session, a pass other than the previous meeting's post-Stop pass, a batch; that post-Stop pass and a deferred pass finish after the recording (REC-006) |
| Open a meeting | saving, capture, a pass other than the previous meeting's post-Stop pass, which finishes in the background (REC-007); History names the reason while opening waits |
| Mode, devices, live, audio format | capture, saving, a pass, a batch, local setup |
| Engine, model, language | capture, saving, a pass, a batch, local setup |
| After-Stop settings (post-Stop pass, auto-save, delete source, glossary auto-apply) | saving, a pass, a batch |
| AI provider, model, reasoning, Custom profiles | never |
| API keys | a pass, a batch, local setup |
| Global hotkeys | capture, saving |
| Global glossary | capture, saving, a pass, a batch, setup, summary, question (owner decision 2026-11-27) |
| Glossary templates | never |
| Improve, apply a template, speaker names | capture, saving, a pass, a batch, a summary or question |
| Create summary, ask a question | capture, a pass other than Improve, the same kind of job; during Improve they run on the previous text with a warning and reset when the improved text lands (TRN-007) |

## Validation

- Schema/validation layer: `validateProfile` (client lengths) +
  `normalize_profile` (backend, raises, never clips). The 4 000-char
  question bound applies to the explicit manual clarification only; a
  long automatic turn never blocks. Empty is refused only with no
  committed interviewer speech, no current gray `them` tail, and no manual
  text; empty/whitespace
  manual input falls back to conversation mode.
- Trigger timing: on explicit Save / Get answer; no per-keystroke backend
  writes; mere speech, edits, or toggles never send a provider request;
  IME composition never submits (`isComposing` guard).
- Error summary/inline policy: inline per-field messages + `role="alert"`
  cards; toasts acknowledge, inline cards endure.
- Server error mapping: locale-agnostic `{key, params}` rendered via `$msg`;
  `error.interview*` keys are part of the bridge contract (all 15 locales).
- Sensitive-value handling: CV/preparation sent to the selected AI provider
  only on Get answer; export omits CV/preparation; no secrets in toasts/logs.
- `noValidate`, first-invalid focus, duplicate-submit prevention, unsaved
  changes, and submit recovery: no native validation bubbles; first-invalid
  focus on save; single-flight submits; drafts preserved; recovery = Retry.

## Permission and clipboard

- Permission UI strategy: disable with reason (locked scenario controls show
  `configLocked`; readiness blockers name the fix + jump action). Never hide
  the control.
- Clipboard copy policy: Ghost answer prose is selectable. Each current,
  previous and historical answer offers Copy of its answer/details snapshot
  through the shared clipboard helper, with localized success/failure feedback.
  No question, model, control labels or other-tier answer is included.
  No secrets in toast text.
- Disabled-state explanation: hints adjacent to the disabled control.

## Migration status

- Migration ledger location: n/a (greenfield scenario, no legacy to retire).
- Canonical primitives and owners: Dialog, Dropdown, Expandable/`<details>`,
  Toasts/feedback, `.btn`/`.notice`/`.hint`/`.focus-halo` — all reused, none
  duplicated screen-locally.
- Current risk-prioritized slices: interview mode only.
- Legacy import/token enforcement: ordinary live Q&A hides only while the
  Interview mode is active; all other flows unchanged.
- Rollout/rollback and removal gates: Interview is opt-in through its mode
  (`interview_enabled` mirrors it and defaults false); leaving the mode returns
  every surface to its prior behavior.

## Verification

- Required static commands: `node --test --test-concurrency=1
  frontend/tests/interview*.test.mjs`, related live-qa/recorder/
  workspace-tabs/i18n suites, `npm run build`, premium audit (strict),
  `git diff --check`.
- Browser/device/locale/theme matrix (verified on isolated synthetic
  capture): 900×640 and 1600×900, 200% zoom; Russian studio dark and
  Japanese indigo light/dark spot-checked (IME-safe send);
  reduced-motion on/off.
- Accessibility checks: visible labels, focus-visible halos, `aria-invalid` /
  `aria-describedby`, `role="alert"` errors, `role="status"` drafting,
  no per-token live announcements, semantic buttons/details, keyboard
  Ctrl+Enter only outside composition.
- Native-language/domain review and target-user evidence: 15-locale feature
  block (`interview-feature.js`); Japanese copy uses standard business
  phrasing, no market-specific claims.
- Japan readiness matrix: locale-only (IME-safe input, no Japan-market data
  flows, Gregorian calendar) — market gate not triggered, recorded in
  DESIGN.md.
- Component-state/visual regression coverage: `interview-ui.test.mjs`
  (compiled composer/history/error states) + DEV demo strip
  (`__interview_demo`: empty/running/delta/error/ready/cancel/retry/savefail).
- Canonical sibling flow used for comparison: live Q&A drawer (LivePanel) and
  workspace Questions tab (QuestionsView).
- Project audit command/result: `audit_project.py --mode strict` → 155
  findings, strict NOT passed (149 pre-existing + 6 new false positives:
  `actionless-button` on real Svelte `on:click` handlers — Panel
  Cancel/demo, Setup settings jump — and `textarea-resize-missing`
  despite component CSS `resize:none` — question/CV/preferences; native
  CV `resize:none` verified). No source changes needed; full triage in
  the validation report.
- CRUD full-flow evidence: n/a (no CRUD).
- Failure-path evidence: error/retry/cancel/savefail states in both test
  suites and the DEV demo strip.
- Native validation evidence (actual production `dist`, actual UI, actual
  Python bridge, real localhost Custom HTTP SSE on isolated synthetic
  capture): short answer/details, full CV+speech+prior suggestions,
  follow-up with candidate answer, manual correction, immutable click
  snapshot while capture continues, cancel/late response ignored, frozen
  retry, pause/resume, Stop pending cancel + read-only, atomic write
  failure preserves RAM and refuses Start/Exit then SaveRetry, history
  restore and corrupt sidecar warning, ordinary recording clears old view,
  preparation preserved for the next recording over the archive profile.
  Full suites: Python 1438 passed (one pre-existing torchcodec/FFmpeg
  environment warning), Node 760 passed / 35 files, frontend build passed
  with pre-existing warnings, `req.py --check` 61/36/43. Report:
   `docs/testing/2026-10-08-interview-mode-validation.md`.
- One-click follow-up (α.288): full Python **1446 passed**, Node **771
  passed / 35 files**, `req.py --check` 61/36/43, mandatory build
  passed with preexisting warnings; targeted interview lib + compiled UI
  63 passed and compiled Interview + Recorder 57 passed after the final
  UI edits. Native production-`dist` proof with the actual Python bridge
  and captured localhost Custom HTTP/SSE requests: 95 committed
  interviewer segments → one click → 1 conversation-mode request and a
  visible short answer while recording continued; frozen retry
  byte-equal; manual override/reset, Cancel-at-bottom, Stop read-only,
  independent scroll, and exact fullscreen restore verified. The
  α.288 follow-up report is
  `docs/testing/2026-10-09-interview-one-click-validation.md`; the
  α.286 report above stays the historical evidence. Premium strict
  audit holds at 155 findings / 0 new vs the α.287 baseline (strict NOT
  passed; Svelte handler / resize-detector false positives known).
- Not verified, not claimed: real ASR/hardware, paid remote provider,
  NVDA, human physical drag, owner live interview acceptance.

## Workspace preservation and batch navigation (2026-10-18)

- Plain Space starts capture only on Recorder; reading History or meeting
  materials must preserve the open workspace. Returning to current meeting
  materials changes the view without a disk reload, retaining unsaved results.
- Capture/pause lock configuration while navigation remains available.
  Batch import also locks conflicting actions and keeps a visible queue
  position/return action in the titlebar across views; only the filename
  shrinks, with window controls retained at 900px. No invented percentage.
- Synthetic browser checks covered English/Japanese, light/dark, motion off
  and 900×640; component tests cover locks and error paths. These checks do
  not replace Windows/WebView2, physical audio or NVDA acceptance.
- Premium strict audit: 156 findings versus the isolated 161-finding
  baseline; strict is **not passed**. Six old detections disappeared and one
  new `affordance.actionless-button` detection targets TopBar's batch button.
  It is a verified false positive: its native `on:click` returns to Recorder,
  as exercised by the compiled component and synthetic browser checks.

## Ghost presentation contract (INT-008..013, implementation in progress)

The native mode switches presentation over the same recording and interview
session. Ghost has two independently scrolling content panes; streaming never
steals selection or focus. Existing Dialog/Dropdown/feedback primitives remain
the canonical owners. Status explicitly distinguishes configured capture
exclusion from native failure and unsupported background opacity. Ghost's
background alpha never applies opacity to text. Hidden state clears click-through,
and single-instance activation restores reachability. Global completion/preview
sounds are suppressed without rewriting stored preferences. Real HWND
capture/alpha/input/restoration passed the isolated Windows 10 22H2 check;
conferencing and NVDA acceptance remain pending. No broader accessibility claim
is made; see the Ghost verification report.

Ghost readability/shortcuts (alpha.340): background alpha never fades foreground
text. A theme-matched text halo (`theme.css:--ghost-text-halo`) protects glyph
edges; buttons and segmented/opacity controls retain local opaque surfaces,
including legible neutral disabled states. This does not certify arbitrary
backgrounds as WCAG-conforming: very busy content at 20% still competes with text.
Keep the help binding visible on its button (default Alt+9). The shortcut sheet
shows only nine short bindings, all at once; expand height temporarily if needed.
All status/explanation and answer metadata belongs under the small information
icon. Keep exceptional capture/hotkey errors visible outside that information
popover. The user's chosen panel opacity remains unchanged.
