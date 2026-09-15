# Cards and Panels Unification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every in-scope container in the app composes one surface recipe —
`.panel` (Card level), `.panel-well` (nested wells), `.notice` + tones — so
light themes render cards flat and dark themes keep their relief, with no
hand-rolled container surfaces left.

**Architecture:** `--card-bg` becomes the single Card level (transparent in
both light blocks, unchanged relief in dark). Two new global recipes plus a
notice family live in `theme.css`; 14 components drop their local
background/border/radius/shadow declarations and keep layout only. The legacy
global `.card` rule is retired. In-flow containers lose shadows; floating
surfaces keep `--shadow`.

**Tech Stack:** Svelte 5 component CSS, plain CSS recipes in
`frontend/src/styles/theme.css`, `node --test` contract/contrast tests,
`npm run build`.

**Spec:** `docs/superpowers/specs/2026-09-11-cards-and-panels-design.md`

## Global Constraints

- Version bump happens only in Task 8: `config.APP_VERSION`
  `0.1.0-alpha.194` → `0.1.0-alpha.195`; sync `README.md` "Current release"
  and the `AGENTS.md` release note in the same commit.
- One commit for the whole point (user-approved rollout): no per-task
  commits. Tasks 1–7 end with tests + build; Task 8 commits.
- User visual checkpoints after the content-card batch (Task 5), the settings
  batch (Task 6), and the notices batch (Task 7). Batch 1 (Task 1) has no
  visible change and needs no check. Do not start the next batch until the
  user says "ок".
- TDD: add the failing assertions first, run them to see RED, then migrate.
- Frontend build after every task (from `frontend/`): `npm run build`.
- Full frontend suite after every task (from `frontend/`):
  `node --test --test-concurrency=1 tests/calendar.test.mjs tests/compiled-lock.test.mjs tests/contrast.test.mjs tests/dedupe.test.mjs tests/exit-dialog.test.mjs tests/glossary.test.mjs tests/guide.test.mjs tests/i18n.test.mjs tests/live-qa.test.mjs tests/live-sidebar.test.mjs tests/messages.test.mjs tests/models.test.mjs tests/participation.test.mjs tests/primitives.test.mjs tests/progress.test.mjs tests/recorder.test.mjs tests/speaker.test.mjs tests/transcription.test.mjs`
- Components keep layout (padding, gap, display, grid, size, position) and
  deliberate state rules (hover/active/selected). They never keep static
  surface declarations (`background`, `border`, `border-radius`,
  `box-shadow`) except the shape/shadow exceptions listed per task.
- Shape exceptions that keep local geometry: `.answer-card`, `.qa-answer`
  (bubble radii), `.coming-soon` (`border-style: dashed`), `.more-menu`
  (floating, keeps `box-shadow: var(--shadow)`).
- `--shadow-soft` stays: `Dialog.svelte` and `Sidebar.svelte` chrome keep it.
- No new dependencies, no i18n strings, no markup structure changes beyond
  adding recipe classes.
- Commit message (Task 8) conventional, English, no AI/tool attribution;
  write it to a UTF-8 file without BOM and use `git commit -F`.

---

### Task 1: Foundation — Card level, recipes, contract and contrast tests

**Files:**
- Modify: `frontend/src/styles/theme.css`
- Modify: `frontend/tests/primitives.test.mjs`
- Modify: `frontend/tests/contrast.test.mjs`

**Interfaces:**
- Consumes: existing tokens `--card-bg`, `--bg-elev-2`, `--surface-subtle`,
  `--accent`, `--success-text`, `--warning-text`, `--danger-text`,
  `--border`, `--radius-sm`, `--radius-md`, `--text`, `--text-dim`.
- Produces: global `.panel`, `.panel-well`, `.notice` (plus
  `.notice.accent/.success/.warn/.danger` with `--tone` / `--tone-ink`).
  Later tasks compose these classes and never redeclare their surfaces.

- [ ] **Step 1: Write the failing contract tests**

In `frontend/tests/primitives.test.mjs`, append after the
`shared icon buttons` describe block:

```js
// --- theme.css container surfaces ----------------------------------------------

describe('theme.css container surfaces', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('defines one panel recipe and one well variant', () => {
    assert.match(css, /\.panel \{\s*border: 1px solid var\(--border\);\s*border-radius: var\(--radius-md\);\s*background: var\(--card-bg\);\s*\}/);
    assert.match(css, /\.panel-well \{\s*border-radius: var\(--radius-sm\);\s*background: var\(--bg-elev-2\);\s*\}/);
  });

  test('defines one notice recipe with four tones', () => {
    assert.match(css, /\.notice \{\s*border: 1px solid var\(--border\);\s*border-radius: var\(--radius-sm\);\s*background: var\(--surface-subtle\);\s*color: var\(--text-dim\);\s*\}/);
    for (const tone of ['accent', 'success', 'warn', 'danger']) {
      assert.match(css, new RegExp(`\\.notice\\.${tone} \\{`), `notice tone ${tone}`);
    }
    assert.match(css, /\.notice\.accent, \.notice\.success, \.notice\.warn, \.notice\.danger \{[\s\S]{0,240}?background: color-mix\(in srgb, var\(--tone\) 9%, var\(--card-bg\)\)/);
  });

  test('light themes make the card level frame-only', () => {
    assert.match(css, /:root\[data-theme="light"\] \{[\s\S]*?--card-bg: transparent;/);
    assert.match(css, /:root\[data-style="indigo"\]\[data-theme="light"\] \{[\s\S]*?--card-bg: transparent;/);
  });

  test('dark themes keep the card relief', () => {
    assert.match(css, /:root\[data-theme="dark"\] \{[\s\S]*?--card-bg: rgba\(32, 28, 22, 0\.72\);/);
    assert.match(css, /:root\[data-style="indigo"\]\[data-theme="dark"\] \{[\s\S]*?--card-bg: rgba\(26, 29, 36, 0\.72\);/);
  });
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`):
`node --test --test-name-pattern="container surfaces" tests/primitives.test.mjs`

Expected: FAIL — `.panel` recipe not found, light `--card-bg` is not
`transparent`.

- [ ] **Step 3: Implement the token change and recipes**

In `frontend/src/styles/theme.css`:

1. In `:root[data-theme="light"]`, replace `  --card-bg: var(--bg);` with
   `  --card-bg: transparent;`.
2. In `:root[data-style="indigo"][data-theme="light"]`, replace
   `  --card-bg: rgba(255, 255, 255, 0.92);` with
   `  --card-bg: transparent;`.
3. Insert after the `.hint.danger` rule and before the
   `/* --- Base controls: ...` comment:

```css
/* --- Container surfaces: one level model -----------------------------------
   `.panel` is the Card level: a translucent film in dark themes, frame only
   in light ones (--card-bg is transparent there). `.panel-well` is the
   nested recessed level for boxes inside a card. Components keep layout. */
.panel {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card-bg);
}
.panel-well {
  border-radius: var(--radius-sm);
  background: var(--bg-elev-2);
}

/* --- Notices: one tone formula ---------------------------------------------
   A tone class sets --tone (frame and fill) and --tone-ink (text); the mix
   percentages live here, so retuning happens once. Without a tone class the
   notice keeps the neutral settings look. */
.notice {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-subtle);
  color: var(--text-dim);
}
.notice strong { color: var(--text); }
.notice.accent { --tone: var(--accent); --tone-ink: var(--text); }
.notice.success { --tone: var(--success-text); --tone-ink: var(--text); }
.notice.warn { --tone: var(--warning-text); --tone-ink: var(--warning-text); }
.notice.danger { --tone: var(--danger-text); --tone-ink: var(--danger-text); }
.notice.accent,
.notice.success,
.notice.warn,
.notice.danger {
  border-color: color-mix(in srgb, var(--tone) 45%, var(--border));
  background: color-mix(in srgb, var(--tone) 9%, var(--card-bg));
  color: var(--tone-ink);
}
.notice.accent strong,
.notice.success strong,
.notice.warn strong,
.notice.danger strong { color: var(--tone-ink); }
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `node --test --test-name-pattern="container surfaces" tests/primitives.test.mjs`

Expected: PASS (4 tests).

- [ ] **Step 5: Extend the contrast suite to the notice tones**

In `frontend/tests/contrast.test.mjs`, append after the existing test loop:

```js
// Notice text sits on a 9% tint of its own tone. The base is approximated
// with --bg in light themes (cards are transparent) and --bg-elev in dark
// themes (the card film over a panel); both are the worst realistic case.
function mix(fg, bg, pct) {
  return fg.map((c, i) => Math.round(c * pct + bg[i] * (1 - pct)));
}

for (const style of Object.keys(styles)) {
  for (const theme of Object.keys(checks)) {
    for (const tone of ['--success-text', '--warning-text', '--danger-text']) {
      const f = resolve(style, theme, tone);
      const b = resolve(style, theme, theme === 'light' ? '--bg' : '--bg-elev');
      if (!f || !b) continue;
      test(`${style} ${theme}: ${tone} on its 9% notice fill >= 4.5:1`, () => {
        const ratio = contrast(f, mix(f, b, 0.09));
        assert.ok(ratio >= 4.5, `${ratio.toFixed(2)}:1`);
      });
    }
  }
}
```

Run: `node --test tests/contrast.test.mjs`

Expected: PASS. If any tone fails, lower the `9%` fill percentage in
`theme.css` (and this test) until all four combinations pass ≥ 4.5:1 — never
change the semantic tone tokens.

- [ ] **Step 6: Run the full suite and build**

Run the full frontend suite command from Global Constraints, then
`npm run build`. Expected: all tests pass, build clean.

---

### Task 2: Retire the legacy global `.card` recipe

**Files:**
- Modify: `frontend/src/styles/theme.css`
- Modify: `frontend/src/components/MeetingWorkspace.svelte`
- Modify: `frontend/src/components/HistoryView.svelte`
- Modify: `frontend/src/components/EmptyState.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: `.panel` from Task 1.
- Produces: the surface hygiene harness (`SURFACES`, `ruleBody`) and the
  legacy-retirement test that later tasks extend.

- [ ] **Step 1: Write the failing tests**

Append to `frontend/tests/primitives.test.mjs`:

```js
// --- shared container surfaces ------------------------------------------------

describe('shared container surfaces', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  // Grows per migration task. `panel` / `well` list the migrated classes whose
  // local rules must drop their static surface; `shape` classes may keep
  // border/radius geometry, `shadow` classes may keep a floating shadow.
  const SURFACES = {
    'MeetingWorkspace.svelte': { panel: ['panel'] },
    'HistoryView.svelte': { panel: ['meeting'] },
    'EmptyState.svelte': { panel: ['empty-state.panel'] },
  };

  function ruleBody(src, cls) {
    const name = cls.replace(/\./g, '\\.');
    const m = src.match(new RegExp('\\.' + name + '\\s*[,{][^{}]*\\{([^}]*)\\}'));
    return m ? m[1] : '';
  }

  test('the legacy .card recipe is retired', () => {
    assert.doesNotMatch(css, /^\.card\s*\{/m);
    for (const name of ['MeetingWorkspace.svelte', 'HistoryView.svelte', 'EmptyState.svelte']) {
      assert.doesNotMatch(component(name), /class="[^"]*(?<![\w-])card\b/, `${name} drops the .card class`);
    }
  });

  test('in-scope containers drop their local surfaces', () => {
    for (const [file, spec] of Object.entries(SURFACES)) {
      const src = component(file);
      for (const [recipe, classes] of [['panel', spec.panel || []], ['panel-well', spec.well || []]]) {
        for (const cls of classes) {
          const body = ruleBody(src, cls);
          assert.ok(body, `${file}: rule for .${cls} found`);
          assert.doesNotMatch(body, /background:/, `${file}: .${cls} keeps a local background`);
          if (!(spec.shape || []).includes(cls)) {
            assert.doesNotMatch(body, /border(-radius)?:/, `${file}: .${cls} keeps a local frame`);
          }
          if (!(spec.shadow || []).includes(cls)) {
            assert.doesNotMatch(body, /box-shadow:/, `${file}: .${cls} keeps a local shadow`);
          }
        }
      }
      if ((spec.panel || []).length + (spec.well || []).length > 0) {
        assert.match(src, /class="[^"]*(?<![\w-])(panel|panel-well)\b|class:(panel|panel-well)=/, `${file} composes a surface recipe`);
      }
    }
  });
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `node --test --test-name-pattern="shared container surfaces" tests/primitives.test.mjs`

Expected: FAIL — `.card` rule still exists; `HistoryView.svelte` still has
`class="meeting card"`.

- [ ] **Step 3: Migrate the three consumers and delete the rule**

In `MeetingWorkspace.svelte`: replace `<div class="panel card">` with
`<div class="panel">`.

In `HistoryView.svelte`:
- Replace `class="meeting card"` with `class="meeting panel"`.
- Replace the `.meeting` rule with:

```css
  .meeting { width: 100%; padding: 14px; display: flex; align-items: center; gap: 13px; color: var(--text); text-align: left; }
```

In `EmptyState.svelte`:
- Replace `class:card={variant === 'card'}` with
  `class:panel={variant === 'card'}`.
- Replace the `.empty-state.card` rule with:

```css
  .empty-state.panel {
    width: min(480px, 92%);
    padding: 30px;
  }
```

In `theme.css`, delete:

```css
.card {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `node --test --test-name-pattern="shared container surfaces" tests/primitives.test.mjs`

Expected: PASS.

- [ ] **Step 5: Run the full suite and build**

Full suite command from Global Constraints, then `npm run build`.

---

### Task 3: Content cards A — Recorder, RightSidebar, MeetingsCalendar

**Files:**
- Modify: `frontend/src/components/Recorder.svelte`
- Modify: `frontend/src/components/RightSidebar.svelte`
- Modify: `frontend/src/components/MeetingsCalendar.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: `.panel`, `.panel-well`.
- Produces: migrated classes that later tasks leave alone.

- [ ] **Step 1: Extend the failing hygiene map**

Add to `SURFACES` in `primitives.test.mjs` (keep entries and order):

```js
    'Recorder.svelte': { panel: ['import-card'], well: ['import-file', 'import-nosplit'] },
    'RightSidebar.svelte': { panel: ['stage-card', 'meeting-meta'] },
    'MeetingsCalendar.svelte': { panel: ['calendar-panel'] },
```

Run: `node --test --test-name-pattern="shared container surfaces" tests/primitives.test.mjs`
Expected: FAIL on `Recorder.svelte: .import-card keeps a local background`.

- [ ] **Step 2: Migrate Recorder.svelte**

- Replace all `class="import-card"` with `class="import-card panel"`.
- Replace `<p class="import-file">` with `<p class="import-file panel-well">`.
- Replace both occurrences of `class="hint import-nosplit"` with
  `class="hint import-nosplit panel-well"`.
- In `.import-card`, replace the two surface lines:

```
    padding: 14px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); box-shadow: var(--shadow-soft);
```

with:

```
    padding: 14px;
```

- In `.import-file` and `.import-nosplit`, replace
  `margin: 0; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-elev-2);`
  with `margin: 0; padding: 8px 10px;` (in both rules).

- [ ] **Step 3: Migrate RightSidebar.svelte**

- Replace `<section class="meeting-meta">` with
  `<section class="meeting-meta panel">`.
- Replace `<section class="stage-card" aria-live="polite">` with
  `<section class="stage-card panel" aria-live="polite">`.
- In the first `.stage-card` rule, replace the surface lines with
  `padding: 12px;` — the rule becomes:

```css
  .stage-card {
    padding: 12px;
  }
```

- In `.meeting-meta`, delete `border: 1px solid var(--border);`,
  `border-radius: var(--radius-md);`, `background: var(--card-bg);` and
  `box-shadow: var(--shadow-soft);` — keep the display/flex/gap and padding.

- [ ] **Step 4: Migrate MeetingsCalendar.svelte**

- Replace `<div id="meetings-calendar-panel" class="calendar-panel">` with
  `<div id="meetings-calendar-panel" class="calendar-panel panel">`.
- Inside `.calendar-panel`, delete the surface declarations and their
  comment:

```
    /* The same engraved module face as the sidebar racks: card fill, hairline
    top highlight, soft shadow — the calendar reads as a desk plate rather
    than a floating web picker. */
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-soft), inset 0 1px 0 rgba(var(--track-rgb), 0.05);
```

Keep the heat variables, `width`, `margin` and `padding`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `node --test --test-name-pattern="shared container surfaces" tests/primitives.test.mjs`
Expected: PASS.

- [ ] **Step 6: Run the full suite and build**

Full suite command from Global Constraints, then `npm run build`.

---

### Task 4: Content cards B — transcript, questions, live panel, summary

**Files:**
- Modify: `frontend/src/components/TranscriptView.svelte`
- Modify: `frontend/src/components/QuestionsView.svelte`
- Modify: `frontend/src/components/LivePanel.svelte`
- Modify: `frontend/src/components/SummaryView.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: `.panel`.
- Produces: migrated classes; `.more-menu` keeps its single `--shadow`.

- [ ] **Step 1: Extend the failing hygiene map**

Add to `SURFACES`:

```js
    'TranscriptView.svelte': { panel: ['speaker-names', 'more-menu'], shape: ['more-menu'], shadow: ['more-menu'] },
    'QuestionsView.svelte': { panel: ['answer-card'], shape: ['answer-card'] },
    'LivePanel.svelte': { panel: ['qa-answer'], shape: ['qa-answer'] },
    'SummaryView.svelte': { panel: ['estimate-card', 'focus-panel-inner'] },
```

Run the targeted test; expected FAIL on `TranscriptView.svelte: .speaker-names
keeps a local background`.

- [ ] **Step 2: Migrate TranscriptView.svelte**

- Replace `<div class="more-menu" role="menu"` with
  `<div class="more-menu panel" role="menu"`.
- Replace `<div class="speaker-names" role="group"` with
  `<div class="speaker-names panel" role="group"`.
- Replace the `.speaker-names` rule body with:

```
    margin-top: 12px; padding: 12px; display: flex; flex-direction: column; gap: 10px;
```

- Replace the `.more-menu` rule body with:

```
    position: absolute; top: calc(100% + 6px); right: 0; z-index: 61;
    min-width: 230px; padding: 5px; display: flex; flex-direction: column; gap: 2px;
    box-shadow: var(--shadow);
```

- [ ] **Step 3: Migrate QuestionsView.svelte**

- Replace all `class="answer-card"` with `class="answer-card panel"` (two
  occurrences; the `class:not-found` directive stays).
- Replace the `.answer-card` rule body with:

```
    min-width: 0; flex: 1; padding: 12px; border-radius: var(--radius-sm) 12px 12px 12px;
```

- [ ] **Step 4: Migrate LivePanel.svelte**

- Replace all `class="qa-answer"` with `class="qa-answer panel"` (two
  occurrences; the `class:not-found` directive stays).
- Replace the `.qa-answer` rule body with:

```
    max-width: 92%; padding: 10px; border-radius: var(--radius-sm) 12px 12px 12px;
```

- [ ] **Step 5: Migrate SummaryView.svelte**

- Replace `<div class="focus-panel-inner">` with
  `<div class="focus-panel-inner panel">`.
- Replace `<div class="estimate-card" aria-busy={estimating}>` with
  `<div class="estimate-card panel" aria-busy={estimating}>`.
- Replace the `.estimate-card` rule body with:

```
    width: 100%; min-height: 88px; margin-top: 18px; padding: 12px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; text-align: left;
```

- Replace the `.focus-panel-inner` rule body with:

```
    margin: 0 0 14px; padding: 12px; display: flex; flex-direction: column; gap: 10px;
```

- [ ] **Step 6: Run the tests to verify they pass, then the full suite and build**

Targeted test → PASS; full suite command → PASS; `npm run build` → clean.

---

### Task 5: Content cards C — history, messages, setup, dialogs

**Files:**
- Modify: `frontend/src/components/HistoryView.svelte`
- Modify: `frontend/src/components/MessagesDialog.svelte`
- Modify: `frontend/src/components/LocalSetupDialog.svelte`
- Modify: `frontend/src/components/UpdateDialog.svelte`
- Modify: `frontend/src/components/TemplateManagerDialog.svelte`
- Modify: `frontend/src/components/ImproveTranscriptDialog.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

- [ ] **Step 1: Extend the failing hygiene map**

Add to `SURFACES`:

```js
    'HistoryView.svelte': { panel: ['toolbar'] },
    'MessagesDialog.svelte': { panel: ['row'] },
    'LocalSetupDialog.svelte': { panel: ['component'] },
    'UpdateDialog.svelte': { panel: ['notes'] },
    'TemplateManagerDialog.svelte': { panel: ['template-card'] },
    'ImproveTranscriptDialog.svelte': { panel: ['engine-card'] },
```

Run the targeted test; expected FAIL on `HistoryView.svelte: .toolbar keeps a
local background`.

- [ ] **Step 2: Migrate the six components**

`HistoryView.svelte`:
- `<div class="toolbar">` → `<div class="toolbar panel">`.
- `.toolbar` rule body becomes:

```
    height: 42px; margin: 18px 0 12px; padding: 0 12px; display: flex; align-items: center; gap: 9px; color: var(--text-dim);
```

`MessagesDialog.svelte`:
- `class="row"` → `class="row panel"`; `class="row static"` →
  `class="row static panel"`.
- `.row` rule body becomes:

```
    width: 100%; display: flex; align-items: flex-start; gap: 9px;
    padding: 9px 10px; text-align: left; color: var(--text);
```

`LocalSetupDialog.svelte`:
- `<div class="component">` → `<div class="component panel">`.
- `.component` rule body becomes:

```
    display: flex; align-items: center; gap: 10px; padding: 11px 12px;
```

`UpdateDialog.svelte`:
- `<div class="notes">` → `<div class="notes panel">`.
- `.notes` rule body becomes: `padding: 14px;`.

`TemplateManagerDialog.svelte`:
- `<div class="template-card">` → `<div class="template-card panel">`.
- `.template-card` rule body becomes:

```
    display: flex; flex-direction: column; gap: 8px;
    padding: 10px 12px;
```

`ImproveTranscriptDialog.svelte`:
- `<div class="engine-card">` → `<div class="engine-card panel">`.
- The `.engine-card, .cloud-note` rule body becomes:

```
    padding: 11px 12px; display: flex; flex-direction: column; gap: 3px;
```

(`.cloud-note` keeps this layout rule for Task 7; only the surface moves.)

- [ ] **Step 3: Run the tests to verify they pass, then the full suite and build**

Targeted test → PASS; full suite → PASS; build → clean.

- [ ] **Step 4: USER CHECKPOINT — content-card batch**

Tell the user the content-card batch is done and ask them to look at: the
import card and its file/speaker strips, the right sidebar stage card and
meeting block, the calendar plate, Q&A answers, the summary estimate, the
history toolbar and rows, the messages log, the local-setup rows, update
notes, template cards, and the improve dialog — in dark and light, studio and
indigo. Wait for "ок" / "дальше" before Task 6.

---

### Task 6: Settings cards

**Files:**
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/components/FirstRunGuide.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

- [ ] **Step 1: Extend the failing hygiene map**

Add to `SURFACES`:

```js
    'SettingsDialog.svelte': {
      panel: ['privacy-card', 'key-card', 'preference-card', 'device-card', 'model-card', 'style-card', 'choice-card', 'coming-soon'],
    },
    'FirstRunGuide.svelte': { panel: ['choice-card'] },
```

Run the targeted test; expected FAIL on `SettingsDialog.svelte: .privacy-card
keeps a local background`.

- [ ] **Step 2: Migrate SettingsDialog.svelte markup**

- Replace all `class="privacy-card"` with `class="privacy-card panel"`.
- Replace all `class="key-card"` with `class="key-card panel"`.
- Replace all `class="preference-card` with `class="preference-card panel`
  (covers the plain, `horizontal`, `update-card`, `contact-card`, and
  `horizontal run-setup-card` variants).
- Replace all `class="device-card"` with `class="device-card panel"`.
- Replace all `class="model-card"` with `class="model-card panel"`.
- Replace all `class="style-card"` with `class="style-card panel"`.
- Replace all `class="choice-card"` with `class="choice-card panel"`.
- Replace `<section class="coming-soon">` with
  `<section class="coming-soon panel">`.

- [ ] **Step 3: Migrate SettingsDialog.svelte CSS**

- `.privacy-card, .key-card, .preference-card` rule body becomes:
  `padding: 12px;`
- `.device-card` rule body becomes:
  `display: flex; flex-direction: column; gap: 8px; padding: 11px 13px;`
- `.model-card` rule body becomes:

```
    display: flex; flex-direction: column; gap: 6px;
    padding: 11px 13px;
    transition: border-color 0.15s ease, transform 0.15s ease;
```

- `.style-card` rule body becomes:

```
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    padding: 10px 12px;
    color: var(--text);
    text-align: left;
    transition: border-color .18s ease, background .18s ease, transform .12s ease, box-shadow .2s ease;
```

- `.choice-card` rule body becomes:
  `padding: 12px; display: flex; flex-direction: column; gap: 9px;`
- `.coming-soon` rule body becomes:

```
    padding: 14px 16px; border-style: dashed; color: var(--text-dim);
    font-size: var(--font-size-body); line-height: 1.5;
```

State rules stay untouched: `.model-card:hover`, `.model-card.active`,
`.style-card:hover`, `.style-card:active`, `.style-card.active`.

- [ ] **Step 4: Migrate FirstRunGuide.svelte**

- Replace all `class="choice-card"` with `class="choice-card panel"`.
- `.choice-card` rule body becomes:

```
    width: 100%;
    min-height: 48px;
    padding: 10px 12px;
    display: flex;
    align-items: center;
    gap: 10px;
    text-align: left;
    color: var(--text);
    cursor: pointer;
```

- `.choice-card.selected` becomes:

```css
  .choice-card.selected {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 8%, var(--card-bg));
  }
```

- [ ] **Step 5: Run the tests, full suite, and build**

Targeted test → PASS; full suite → PASS; build → clean.

- [ ] **Step 6: USER CHECKPOINT — settings batch**

Ask the user to open Settings and the first-run guide and check the key
cards, preference cards, devices, models, style cards, choice cards,
"coming soon" plate, and the guide choice cards in dark and light, studio and
indigo. Wait for "ок" before Task 7.

---

### Task 7: Notices and shadow cleanup

**Files:**
- Modify: `frontend/src/components/TranscriptView.svelte`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/components/ExitConfirmDialog.svelte`
- Modify: `frontend/src/components/FirstRunGuide.svelte`
- Modify: `frontend/src/components/ImproveTranscriptDialog.svelte`
- Modify: `frontend/tests/primitives.test.mjs`

- [ ] **Step 1: Write the failing notice tests**

Append to `primitives.test.mjs` inside `describe('shared container surfaces')`:

```js
  // Migrated notice classes: local rules keep layout only.
  const NOTICES = {
    'TranscriptView.svelte': ['draft-notice', 'quick-notice'],
    'SettingsDialog.svelte': ['notice'],
    'ExitConfirmDialog.svelte': ['notice'],
    'FirstRunGuide.svelte': ['card-error'],
    'ImproveTranscriptDialog.svelte': ['cloud-note'],
  };

  test('in-scope notices compose the shared recipe', () => {
    const transcripts = component('TranscriptView.svelte');
    assert.match(transcripts, /class="draft-notice notice"/);
    assert.match(transcripts, /class:accent=\{/);
    assert.match(transcripts, /class:danger=\{/);
    assert.match(transcripts, /class="quick-notice notice accent"/);
    assert.match(transcripts, /class="quick-notice final-notice notice success"/);
    assert.match(component('ExitConfirmDialog.svelte'), /class="notice warn"/);
    assert.match(component('FirstRunGuide.svelte'), /class="card-error notice danger"/);
    assert.match(component('ImproveTranscriptDialog.svelte'), /class="cloud-note notice warn"/);
    const settings = component('SettingsDialog.svelte');
    assert.match(settings, /class="notice warn/);
    assert.doesNotMatch(settings, /class="notice warning/);
    for (const [file, classes] of Object.entries(NOTICES)) {
      const src = component(file);
      for (const cls of classes) {
        const body = ruleBody(src, cls);
        assert.ok(body, `${file}: rule for .${cls} found`);
        assert.doesNotMatch(body, /background:|border(-radius|-color)?:|(?<![\w-])color:/, `${file}: .${cls} keeps a local surface`);
      }
    }
  });
```

Run the targeted test; expected FAIL on the transcript markup and the
Settings `notice warning` class.

- [ ] **Step 2: Migrate TranscriptView.svelte**

- Replace
  `<div class="draft-notice" class:error={$transcriptionState === 'error'} role="status">`
  with
  `<div class="draft-notice notice" class:accent={$transcriptionState !== 'error'} class:danger={$transcriptionState === 'error'} role="status">`.
- `class="quick-notice"` → `class="quick-notice notice accent"`.
- `class="quick-notice improving"` → `class="quick-notice notice accent"`
  (`improving` has no CSS rule; drop it).
- `class="quick-notice final-notice"` →
  `class="quick-notice final-notice notice success"`.
- `.draft-notice` rule body becomes:

```
    margin-top: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; font-size: var(--font-size-control);
```

- Delete the `.draft-notice.error` and `.draft-notice.error strong` rules.
- `.quick-notice` rule body becomes:

```
    margin-top: 12px; padding: 10px 12px; display: flex; align-items: center; justify-content: space-between; gap: 12px;
```

- Delete the `.final-notice` rule together with its leading comment.

- [ ] **Step 3: Migrate SettingsDialog.svelte notices**

- Replace all `class="notice warning live-quality-warning"` with
  `class="notice warn live-quality-warning"`.
- Replace all `class="notice warning"` with `class="notice warn"`.
- `.notice` rule body becomes:

```
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
```

- Delete the `.notice strong`, `.notice.warning`, and
  `.notice.warning strong` rules.

- [ ] **Step 4: Migrate ExitConfirmDialog.svelte**

- `<div class="notice">` → `<div class="notice warn">`.
- `.notice` rule body becomes: `margin-top: 16px; padding: 12px 14px;`.

- [ ] **Step 5: Migrate FirstRunGuide.svelte and ImproveTranscriptDialog.svelte**

- Replace all `class="card-error"` with `class="card-error notice danger"`.
- `.card-error` rule body becomes:

```
    margin: 0;
    padding: 8px 10px;
    font-size: var(--font-size-caption);
    line-height: 1.45;
```

- `<div class="cloud-note" role="note">` →
  `<div class="cloud-note notice warn" role="note">`.
- Delete the `.cloud-note` override rule
  (`border-color: color-mix(...); background: color-mix(...);`).

- [ ] **Step 6: Run the tests, full suite, and build**

Targeted test → PASS; full suite → PASS; `npm run build` → clean.

- [ ] **Step 7: USER CHECKPOINT — notices batch**

Ask the user to trigger the transcript notices (draft/quick/final), a
settings warning notice, the exit dialog, a guide error if reachable, and the
improve cloud note — in dark and light. Wait for "ок" before Task 8.

---

### Task 8: Documentation, version bump, final verification, commit

**Files:**
- Modify: `FRONTEND.md`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `config.py`

- [ ] **Step 1: Update FRONTEND.md**

Add a new bullet to the design-system list (after the "Daylight surfaces are
deliberately flat" bullet):

```markdown
- Cards and panels come from one level model: `--card-bg` is the Card level
  (a translucent film in dark themes, transparent in light ones), `.panel`
  carries it with the hairline frame, `.panel-well` is the nested recessed
  level used only by the import strips, and `.notice` renders semantic
  notices from `--tone` / `--tone-ink` with accent/success/warn/danger tones.
  In-flow containers carry no shadow (floating surfaces keep `--shadow`); the
  legacy global `.card` rule is retired.
```

- [ ] **Step 2: Bump the version and sync the counts**

- `config.py`: `APP_VERSION = "0.1.0-alpha.195"`.
- `README.md`: "Current release: **v0.1.0-alpha.195**"; `# 919 tests` →
  `# 921 tests`.
- `AGENTS.md`: the release note `**v0.1.0-alpha.194**` → `**v0.1.0-alpha.195**`;
  `# 919 tests` → `# 921 tests`; `pytest suite (919 tests)` →
  `pytest suite (921 tests)` (the two counts drifted when the
  `get_initial_state` tests landed).

- [ ] **Step 3: Final verification**

- Full frontend suite command → all pass.
- `npm run build` → clean.
- Python suite: `.venv\Scripts\python.exe -m pytest tests/ -q` → all pass.
- Consumer guard: `rg -n -- '--card-bg' frontend/src` → the token appears in
  `theme.css` (light/dark definitions and the two recipes) and in the
  `.choice-card.selected` state mix in `FirstRunGuide.svelte`; no component
  keeps a raw static surface use.
- `git status --porcelain` → only the intended files (plus the untracked
  `docs/superpowers/plans/2026-09-05-mcp-meetings-server.md`, which is not
  part of this work — leave it).

- [ ] **Step 4: Commit**

Stage every changed file except the untracked MCP plan, then:

```bash
git commit -F "C:\Users\Yakau\AppData\Local\Temp\opencode\commit-msg.txt"
```

with the message file written as UTF-8 without BOM:

```
feat: unify cards and panels on one surface model

Point 6 of the interface unification. --card-bg becomes the single Card
level (transparent in both light styles, relief kept in dark), .panel and
its .panel-well variant replace the hand-rolled container surfaces,
semantic notices collapse to one .notice recipe with accent/success/warn/
danger tones, and the legacy global .card recipe is retired. In-flow
containers no longer carry shadows; floating surfaces keep --shadow.

Bump 0.1.0-alpha.194 -> 0.1.0-alpha.195.
```
