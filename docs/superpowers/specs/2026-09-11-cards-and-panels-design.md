# Spec: Cards and panels unification

Date: 2026-09-11. Status: approved by the user in chat, section by section
(level model; recipe and variants; migration map; testing and rollout).
Version target: `0.1.0-alpha.195` in the implementation commit.

## Problem

The app carries 41 hand-rolled container definitions (`*card`, `*panel`,
`*notice`, framed rows) across 14 components. One role — "a card" — sits on
five different fills with no rule: content cards use `--card-bg`, settings
cards `--surface-subtle`, Q&A answers and import fields `--bg-elev-2`, history
rows `--bg-elev`, and notices compute three different bases. The same
component reads differently per style: light studio flattens `--card-bg` to
the desk tone (frame only) while light indigo makes it white. Shadows are ad
hoc (none / `--shadow-soft` / both stacked on the transcript overflow menu).
A third, global proto-recipe `.card` (in `theme.css`) already exists and is
worn by the workspace pane, the history rows, and the empty-state card; this
pass retires it. Drift is structural: the next new card invents its own
surface.

## Scope

**In:** every container surface in the app — content cards, settings cards,
notices, framed list rows, wrapper panels — plus the surface level model
behind them.

**Out (deliberately):** app chrome (sidebars, titlebar, dialogs, dropdown
popovers) already tokenized via `--panel-bg` / `--bar-bg` / `--bg-elev`;
form controls and other `--bg-elev-2` wells; inline tinted action buttons and
hover/selection states (`.qa-source`, transcript line hover, participation
row hover, chips); semantic meters (VU, storage, progress), the record
button, workspace tabs, calendar cells, the participation table, and the
left-border provider group.

## Decisions (user-approved)

1. **Light themes are flat and strict:** cards and panels are told apart by
   the hairline frame only. Applies to both light styles (studio and indigo).
2. **Dark themes keep the relief:** one semantic level set, two renderings —
   dark shows a level by fill, light by frame. Controls keep their recessed
   well in both.
3. **Full coverage of in-scope containers**, Settings included.
4. **Implementation approach:** semantic levels plus one shared recipe. No
   global token rename (touching chrome for terminology), no per-case
   patching (which would re-drift).

## Surface model

| Level | Role | Token | Dark | Light |
|---|---|---|---|---|
| Desk | window background | `--bg` | darkest | mid |
| Raised | chrome panels/bars (out of scope) | `--bg-elev` | lighter than desk | equals desk |
| Card | every in-scope container | `--card-bg` | translucent film over the panel | transparent (frame only) |
| Well | form controls; nested wells | `--bg-elev-2` | recessed | recessed |
| Tint | hover, chips, inline accents | `--surface-subtle`, `--surface-chip` | translucent | translucent |

The only token change: `--card-bg` becomes `transparent` in both light
blocks (`:root[data-theme="light"]`, currently `var(--bg)`, and
`:root[data-style="indigo"][data-theme="light"]`, currently
`rgba(255, 255, 255, 0.92)`). Dark values stay unchanged.

**Nesting rule:** a card is always Card level. A box inside a card is either a
Well (`.panel-well`) or a Tint — never a second card frame. Double frames do
not exist.

## Recipe

All in `frontend/src/styles/theme.css`:

- `.panel` — `border: 1px solid var(--border); border-radius:
  var(--radius-md); background: var(--card-bg);`. Components keep only layout
  (padding, gap, grid, size, position) and drop local background, border and
  radius declarations for the migrated classes.
- `.panel-well` — `background: var(--bg-elev-2); border-radius:
  var(--radius-sm);`, no frame. Used by the two nested import strips only.
- `.notice` with tones `.accent` / `.success` / `.warn` / `.danger`. A tone
  class sets `--tone` (frame and fill: `--accent`, `--success-text`,
  `--warning-text`, `--danger-text`) and `--tone-ink` (text): accent and
  success keep `--text` (the transcript notices carry plain text today), warn
  and danger use the tone itself. The recipe reads border `color-mix(in srgb,
  var(--tone) 45%, var(--border))`, background `color-mix(in srgb, var(--tone)
  5%, var(--card-bg))`, text `var(--tone-ink, var(--text-dim))`. Without a
  tone class the notice keeps the current neutral Settings look verbatim:
  `border: var(--border); background: var(--surface-subtle); color:
  var(--text-dim)`. The existing Settings `warning` modifier becomes the
  `warn` tone. The recipe sketch above used 9%; the fill was retuned to 5%
  during the contrast pass so every tone holds AA (the shipped `theme.css`
  and `contrast.test.mjs` value).

**Shape exceptions** keep local geometry while taking the surface from the
recipe: Q&A answer bubble radii (`QuestionsView .answer-card`,
`LivePanel .qa-answer`), the dashed `.coming-soon` frame, and the transcript
overflow menu (`.panel` surface plus a single `--shadow`).

**Shadow rule:** floating surfaces only (dialogs, dropdown popovers, the
transcript overflow menu) carry `--shadow`; in-flow containers carry none.
`.import-card`, `.stage-card`, `.meeting-meta` drop `--shadow-soft`; the
transcript overflow menu drops the stacked `--shadow, --shadow-soft` pair.
`--shadow-soft` stays: the Dialog and Sidebar chrome legitimately keep it.

## Migration map

**Content cards → `.panel`**

- `Recorder.svelte`: `.import-card` (shadow dropped).
- `RightSidebar.svelte`: `.stage-card`, `.meeting-meta` (shadows dropped).
- `MeetingsCalendar.svelte`: `.calendar-panel`.
- `TranscriptView.svelte`: `.speaker-names`; `.more-menu` (surface from
  `.panel`, one `--shadow` kept).
- `QuestionsView.svelte`: `.answer-card` (Well → Card; bubble radius kept).
- `LivePanel.svelte`: `.qa-answer` (Well → Card; bubble radius kept).
- `SummaryView.svelte`: `.estimate-card`, `.focus-panel-inner`.
- `ImproveTranscriptDialog.svelte`: `.engine-card`, `.diarization-option`.
- `TemplateManagerDialog.svelte`: `.template-card`.
- `UpdateDialog.svelte`: `.notes`.
- `HistoryView.svelte`: `.toolbar`, `.date-filter`, `.meeting` rows.
- `MessagesDialog.svelte`: `.row` message rows.
- `LocalSetupDialog.svelte`: `.component` rows.
- `FirstRunGuide.svelte`: `.choice-card` (Well → Card).
- `SettingsDialog.svelte`: `.privacy-card`, `.key-card`,
  `.preference-card` (and its layout modifiers `.contact-card`,
  `.run-setup-card`, `.update-card`), `.device-card`, `.model-card`,
  `.style-card`, `.choice-card`, `.coming-soon` (dashed frame kept local).

**Nested wells → `.panel-well`**

- `Recorder.svelte`: `.import-file`, `.import-nosplit` (boxes inside the
  import card).

**Notices → `.notice` + tone**

- `TranscriptView.svelte`: `.draft-notice` (accent), `.quick-notice`
  (accent), `.final-notice` (success), `.capture-warning` (danger),
  `.transcription-warning` (warn).
- `QuestionsView.svelte`: `.question-error` (danger).
- `SettingsDialog.svelte`: `.notice` (neutral), `.notice.warning` (warn).
- `ExitConfirmDialog.svelte`: `.notice` (warn; gains the tone border).
- `FirstRunGuide.svelte`: `.card-error` (danger; gains the tone fill).
- `ImproveTranscriptDialog.svelte`: `.cloud-note` (warn; stops borrowing the
  engine-card surface).
- `UpdateDialog.svelte`: `.security` (success), `.warning` (warn).
- `LocalSetupDialog.svelte`: `.privacy` (success), `.cloud` (neutral),
  `.warning` (warn).

**Legacy global recipe (retired)** — the `theme.css` `.card` rule and its
three consumers move to `.panel`: the `MeetingWorkspace.svelte` pane
(`class="panel card"` → `class="panel"`), `HistoryView.svelte` `.meeting`,
and the `EmptyState.svelte` card variant (`class:card` → `class:panel`, local
surface dropped). The `.card` rule is then deleted.

**Untouched:** `.provider-panel` (left-border group), `.manual-json-panel`
(layout wrapper), `.qa-source` and hover/selection tints (inline actions, not
containers), all chrome and controls.

## Visual deltas

- Light indigo: content cards lose the white fill; both light styles now
  render cards identically (flat, frame only).
- `.answer-card`, `.qa-answer`, FirstRunGuide `.choice-card`: Well → Card
  (dark: the card film reads slightly deeper than the old well; light:
  flat, frame only).
- Three soft shadows removed; the transcript menu keeps one.
- The workspace pane and the history toolbar move from the raised fill to the
  card level (dark themes: slightly darker translucent fill); the empty-state
  card loses its soft shadow.
- Notices share one formula; tone colors unchanged, intensity normalizes.
- Everything else is parity.

## Testing

- RED-first contract tests in `frontend/tests/primitives.test.mjs`: `.panel`
  and `.panel-well` recipes exist; `.notice` defines four tone classes; both
  light blocks set `--card-bg: transparent`; dark card fills unchanged.
- Targeted hygiene assertions per migrated component (same pattern as the
  scrollbar and icon-button sweeps): the markup composes `panel`,
  `panel-well`, or `notice`, and the component source no longer declares a
  local background/border/radius for that class.
- Contrast: extend the token contrast suite to the notice tones (tone text
  over the mixed fill) in all four theme combinations; tune the fill
  percentage, never the semantic tone, until AA holds.
- Full `node --test` suite (18 files) and `npm run build` after every batch.

## Rollout

1. **Foundation:** light `--card-bg` change, `.panel` / `.panel-well` /
   `.notice` recipes, contract tests. No visual change (recipes unused yet).
2. **Content cards** in the workspace.
3. **Settings cards.**
4. **Notices** and shadow cleanup.

After each batch: build, tests, and a user visual check in both themes and
both styles; the next batch starts only after the user's "ок". One commit at
the end: version `0.1.0-alpha.194` → `0.1.0-alpha.195`, FRONTEND.md updated
in the same commit, README.md and the AGENTS.md release note synced.

## Success criteria

- No in-scope component declares its own container surface.
- All four theme combinations render every card from the same model: light
  flat by frame, dark relief by fill.
- Notice tones meet AA; frontend suite green; build clean.
