# Guide Path Step Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the first-run guide's transcription-path step as a symmetric skeleton — equal-height cards, one 12px macro rhythm, and a full-width 44px key+Verify row aligned into the footer button's column.

**Architecture:** Markup and scoped styles in `FirstRunGuide.svelte` only. The Local card's subtitle moves out of the button into its below-zone (reusing `guide.pathLocalQuality`); the key row loses its side padding so it spans exactly the card width; field and Verify button become 44px tall. No logic, bridge, or i18n changes.

**Tech Stack:** Svelte 5 (scoped styles), Vite build, `node --test`.

**Spec:** `docs/superpowers/specs/2026-08-31-guide-path-step-alignment-design.md`

## Global Constraints

- No new i18n keys; `guide.pathLocalQuality` is repositioned, its 15 locale entries stay untouched.
- No changes outside `frontend/src/components/FirstRunGuide.svelte` (layout/styles only) plus the version-sync files in Step 5.
- Macro gap between the two path blocks = 12px; micro gap inside a block stays 6px; key-row gap between field and button = 9px; field and button height = 44px; cards stay `min-height: 48px`.
- Version: bump `config.APP_VERSION` from `0.1.0-alpha.157` to `0.1.0-alpha.158`, synced into `README.md` "Current release" and the AGENTS.md header, in the same commit.
- The working tree carries unrelated dirty files (`docs/README.md`, untracked Confluence doc, `screenshots/`, `.playwright-mcp/`, `.smoke-data/`): stage ONLY the files listed in the commit step; never `git add -A`.
- `cd frontend && npm run build` must be zero errors. pytest is not run (zero Python changes in this batch).

---

### Task 1: Symmetric path step

**Files:**
- Modify: `frontend/src/components/FirstRunGuide.svelte` (path-step markup lines 295-358; styles lines 399-454)
- Modify: `config.py:19`, `README.md` ("Current release" line), `AGENTS.md` (header line + Tests count line if it names 778)

**Interfaces:**
- Produces: no code interfaces — visual/layout only. The component's script block, handlers, stores, and all other steps are untouched.

- [ ] **Step 1: Markup — move the Local subtitle out of the card**

In the path step, replace the Local card button (lines 297-307):

```svelte
          <button
            class="choice-card"
            class:selected={$guideState.pathKind === 'local'}
            on:click={pickLocal}
          >
            <span class="choice-icon"><ShieldCheck size={18} /></span>
            <span class="choice-copy">
              <strong>{$t('guide.pathLocal')}</strong>
              <small>{$t('guide.pathLocalQuality')}</small>
            </span>
          </button>
```

with:

```svelte
          <button
            class="choice-card"
            class:selected={$guideState.pathKind === 'local'}
            on:click={pickLocal}
          >
            <span class="choice-icon"><ShieldCheck size={18} /></span>
            <span class="choice-copy"><strong>{$t('guide.pathLocal')}</strong></span>
          </button>
          <p class="choice-note">{$t('guide.pathLocalQuality')}</p>
```

The Cloud card button (line 335) already has the identical one-line shape — leave it as is.

- [ ] **Step 2: Styles — rhythm, note, key row**

1. `.choices` gap 9px → 12px (line 399):

```css
  .choices { display: grid; gap: 12px; }
```

2. Add the note style directly under the `.choice` rule (line 400), matching the plan rows' alignment:

```css
  .choice-note { margin: 0; padding: 0 12px; color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
```

3. Delete the now-dead rule (line 435):

```css
  .choice-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
```

4. Replace `.cloud-key` (lines 446-454) — drop the side padding, make field and button 44px:

```css
  .cloud-key { display: flex; gap: 9px; }
  .cloud-key input {
    flex: 1; min-width: 0;
    height: 44px; padding: 0 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg-elev-2);
    color: var(--text);
  }
  .cloud-key button { height: 44px; padding: 0 14px; flex: 0 0 auto; }
```

`.plan` and `.download` keep their `padding: 0 12px` — the note now matches their inset, so every below-zone item aligns on one line.

- [ ] **Step 3: Build and suites**

Run: `cd frontend && npm run build` — zero errors.
Run: `node --test --test-concurrency=1 frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/models.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs` — all pass.

- [ ] **Step 4: Version bump**

1. `config.py:19` → `APP_VERSION = "0.1.0-alpha.158"`.
2. Sync the same string into `README.md` "Current release" and the AGENTS.md header ("Current release: **v0.1.0-alpha.158**"). Grep for `alpha.157` to catch every spot.

- [ ] **Step 5: Commit**

```bash
git status --short   # confirm the unrelated dirt is untouched
git add frontend/src/components/FirstRunGuide.svelte config.py README.md AGENTS.md
git commit -m "feat: guide path step - symmetric cards, one rhythm, aligned verify row

Local and Cloud cards share one skeleton so their heights match, the
key+Verify row spans the card width at 44px with its right edge flush
into the Done button's column, and all macro gaps are 12px.
Bump 0.1.0-alpha.157 -> 0.1.0-alpha.158."
```

- [ ] **Step 6: Report**

Write the full report to `.superpowers/sdd/2026-08-31-guide-path-step/task-1-report.md` (create the directory): what changed, commands + output tails, commit hash. Return the short contract: STATUS, commits, one-line test summary, concerns.

Controller-side after the task (not the implementer): visual smoke — reset `.smoke-data` (`rm -rf .smoke-data && mkdir .smoke-data`), launch with `ME_THEM_DATA_DIR`, the user passes the mic step by voice, capture the path step; compare against `screenshots/smoke-07-fresh-setup.png`'s layout era. If the visual needs tweaks, they enter the fix loop as findings.

---

## Self-review notes (controller)

- Spec coverage: rhythm (Step 2.1), note relocation (Step 1), key row 44px + flush (Step 2.4), button column alignment (Step 2.4 — right edge flush; footer already flush), no new keys (markup-only move), version bump (Step 4), docs skipped with spec justification.
- Placeholder scan: none — every edit is verbatim.
- One commit (single task + bump) matches the repo's squash convention; review gate runs once on the staged diff before committing (add `&& tools/review.sh` before the commit if the controller is not running it separately — controller runs it in the SDD loop).
