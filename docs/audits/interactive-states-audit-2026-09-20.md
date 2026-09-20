# Interactive states audit — hover, borders, buttons (2026-09-20)

Scope: every `:hover` / `:focus` / `:active` rule, border treatment, and button
recipe in `frontend/src` (theme.css + 25 components). Purpose: fixate the
current interactive-state vocabulary and list where it diverges, as the basis
for a unification pass. Audit only — no code changed.

## 1. What is already unified (the shared vocabulary in `theme.css`)

| Recipe | Tokens | Hover | Focus | Pressed |
|---|---|---|---|---|
| `.btn` + `.btn-primary` / `.btn-ghost` / `.btn-danger` / `.btn-link` (+`.btn-icon`/`.btn-sm`/`.btn-block`) | accent set, `--border`, `--surface-subtle` | fill `--surface-subtle`; primary→`--accent-hover`; ghost→border accent; danger→deeper mix; link→text accent | global `:focus-visible` ring 2px @70% | **none** |
| `.input` + `.focus-halo` | accent | — | accent border + 3px halo @22% | — |
| `.seg-control`, `.choice-chip` | accent set | chip lifts `translateY(-1px)` + shadow, border accent; seg = text only | global ring | chip resets the lift (the only `:active` in the app) |
| `.check-row`, native checkbox/radio | accent | border accent | global ring | — |
| Rows/panels: `.panel`, `.panel-well`, `.notice`, `.status-pill`, `.lamp`, `.progress` | border / surface tokens | — | — | — |
| Scrollbar thumb | border → text-dim on hover | | | |

Global focus policy is sound: one `:focus-visible` ring (`theme.css:277`),
one accent halo recipe for field containers (`.focus-halo`, `theme.css:580`).

216 `<button>` elements exist; 142 carry the shared `.btn` class, 74 style
themselves (action rows, tabs, nav, chips, transport, calendar).

## 2. Hover inventory — what lights up today

Seven de-facto hover families across components:

**A. Quiet fill** — `var(--surface-subtle)`:
`.btn` base; TranscriptView `.line`, `.more-item`; MeetingsCalendar `.day`;
ParticipationView `tr`; RightSidebar/ActionRow `.action-row.secondary/.wav-ready`.

**B. Chip fill** — `var(--surface-chip)`:
SettingsDialog `.settings-nav button`; Dropdown list items (`.list li.active`).

**C. Opaque panel fill** — `var(--bg-elev-2)` or `var(--bg-elev)`:
TopBar `.tb`; LivePanel `.live-copy`; SettingsDialog/SettingsAiSection
`.btn-icon.reveal/.refresh`; SettingsDialog `.manual-toggle`;
Sidebar `.settings-toggle` (uses `--bg-elev`, a fifth fill).
In dark themes this reads as a raise; in light themes `--bg-elev-2`
(`#e2ded4`) is *darker* than the desk, so the same hover reads as a recess —
the exact "grey smudge" the light-theme flat-surface rule (`theme.css:225`)
was written to avoid.

**D. Border → accent** (framed cards and controls, no fill):
HistoryView `.meeting` @ `rgba(accent,0.55)` + lift; ModelFamilyRow
`.model-card` (full accent) + lift; Dropdown `.trigger`; SettingsAiSection
`.provider-btn`; TemplatePickerDialog `.template-option`; FirstRunGuide
`.choice-card`; MeetingsCalendar `.calendar-toggle`; Recorder
`.record.idle` @0.55, `.import-btn`, `.transport-pause`; SummaryView
`.focus-toggle`, `.chip`; SettingsModelsSection `.filter-chip`; TopBar `.log`;
SettingsDialog `.contact-link`; RightSidebar `.action-row.primary`, `.folder`;
MessagesDialog `button.row`; LivePanel `.qa-source` and QuestionsView
`.source` @ **0.35** + accent fill 0.08.
Three undocumented alpha strengths: **1.0 / 0.55 / 0.35**.

**E. Accent tint fill** (alpha-tinted plates, no border change):
MeetingWorkspace `.tabs button` @0.07; HistoryView `.copy-btn/.rename-btn`
@0.10; TopBar `.update` @0.20; qa/source chips @0.08.

**F. Text/color only** (quiet rows and inline toggles):
HistoryView `.date-filter-clear`; MeetingsCalendar `.nav` (→text) and
`.today` (→accent-ink); GlossaryHubDialog `.hub-item`; MeetingWorkspace
`.export-btn`/`.folder-btn` (→accent-ink); QuestionsView `.suggestions`;
SummaryView `.focus-actions .btn`; SettingsModelsSection `.advanced-toggle`;
timestamps: SummaryView underline, TranscriptView `.seekable` →accent-ink;
Recorder `.import-cancel` →text + border text-dim (a one-off border shift).

**G. Danger hover** — two competing vocabularies:
token-based: `.btn-danger` (mix 24%), HistoryView `.delete-btn` (danger 14%
plate); transport-based: ExitConfirmDialog `.danger` and TopBar `.tb.close`
→ `--record-deep` (+`#fff`); SettingsDialog/SettingsAiSection
`.btn-icon.danger` → `color: var(--record-deep)` + `bg-elev-2` plate;
Recorder `.save-recovery` → `rgba(record,0.10)`.

**H. Lift** (`translateY(-1px)`): `.choice-chip` (+shadow),
`.meeting`, `.model-card`, `.style-card` (+chip fill). Shadow appears only
on the chip; the three cards lift bare.

**I. Off-vocabulary**: FirstRunGuide `.hw-toggle:hover { filter:
brightness(1.1) }` — the only filter-based hover.

## 3. Defects found

1. **`--danger-color` does not exist.** Recorder uses
   `var(--danger-color, #f87171)` 8× (`Recorder.svelte:1363-1594`); the token
   is defined nowhere, so the cold Tailwind-red fallback always wins — off the
   warm danger palette (`--danger-*` `#b94949`, `--record-color` `#e5533d`)
   and not light-theme adapted.
2. **`--bg-elev-1` does not exist** (`Recorder.svelte:1463`): the
   `color-mix` base silently resolves to transparent, so that plate loses its
   background. Only occurrence.
3. **`ActionRow.svelte` is dead code.** Zero imports; RightSidebar keeps a
   byte-identical copy of its markup+styles inline
   (`RightSidebar.svelte:273-296, 384-389`). Its own comment ("used by the
   right sidebar") is stale.
4. **`--accent-active` is a dead token** — declared in all four theme blocks
   (`theme.css:15,108,148,198`), used by nothing, because the app has no
   pressed states at all (see 5).
5. **No pressed feedback anywhere.** Of 216 buttons, `:active` exists only on
   `.choice-chip` (lift reset), `.style-card`, and a drag cursor. Whether to
   add pressed states is a product decision (new motion), but today hover
   feedback has no "down" counterpart.
6. **Four neutral hover fills without a rule** (A–C above) — which surface
   gets which strength is accidental per component.
7. **Transition zoo**: durations 0.1 / 0.12 / 0.15 / 0.18 / 0.2 / 0.24 /
   0.25 / 0.28 / 0.3 / 0.35 / 0.5 s with mixed easings and three bespoke
   cubic-beziers; no motion tokens. Interactive feedback is mostly 0.15 s but
   a third of components drift.

## 4. Reference discipline (Inspo MCP, anchor: linear-app)

- Linear keeps a **dedicated `--color-accent-hover`** token; our
  `--accent-hover` exists but is consumed only by `.btn-primary` and the
  selected chip.
- Their radius scale is a tight 2/4/6/8/12; ours (sm 6 / md 8 / lg 12 / full)
  is at parity — the hardcoded 2–4 px values are meter segments and hairline
  bars (Recorder mini-meter, Sidebar storage segs, SummaryView quote bar),
  which are readouts, not controls: acceptable, worth a one-line comment.
- Hover = a background-plane change on one consistent fill; not four fills.

Per the standing rule: steal the discipline, not the personality — the
console language (amber lamp, hairline borders, silk labels) stays.

## 5. Unification proposal (not yet approved, not implemented)

- **R1 — two hover fills.** `--hover-quiet` (= surface-subtle) for rows,
  list lines, quiet buttons; `--hover-strong` (= surface-chip) for chrome
  controls (top bar, tabs, nav, icon buttons). Retire opaque `--bg-elev-2` /
  `--bg-elev` as hover fills (fixes the light-theme recess problem).
- **R2 — name the three border-hover strengths** (soft 0.35 = passive
  source chips, mid 0.55 = large cards, full = controls) as documented
  recipes/tokens in theme.css instead of scattered literals.
- **R3 — one danger vocabulary.** Point Recorder at `--danger-text` /
  `--danger-border`; fix `--bg-elev-1`; give `.btn-icon.danger` a single
  shared recipe; decide whether `--record-deep` stays transport-only.
- **R4 — pressed states (user decision).** `.btn-primary:active` →
  `--accent-active` (the dead token becomes alive); quiet fills deepen one
  step. Minimal, communicates state, no decoration.
- **R5 — motion tokens.** `--dur-fast: 0.15s` (hover/focus feedback) and
  `--dur-med: 0.28s` (layout/drawer); migrate hover transitions to them.
- **R6 — delete dead `ActionRow.svelte`** (or adopt it in RightSidebar —
  but one owner, not two).

## 6. Suggested work packages

| # | Package | Size | Risk |
|---|---|---|---|
| 1 | Defect fixes: `--danger-color`, `--bg-elev-1`, dead `ActionRow` (R3 core + R6) | small | low — pure bug fixes |
| 2 | Hover vocabulary (R1 + R2): re-point ~60 hover rules onto 2 fills + 3 named border strengths | medium | low-medium — visual QA in both themes |
| 3 | Pressed states + motion tokens (R4 + R5) | medium | medium — new visible behavior; needs user taste approval |
| 4 | Button audit: migrate the 74 non-`.btn` buttons where sensible | large | medium — cuttable per-component |

Each package is an independent commit with manual user acceptance in between
(standing workflow). Visual verification via screenshots in dark **and**
light themes; light theme is where divergence C actually shows.
