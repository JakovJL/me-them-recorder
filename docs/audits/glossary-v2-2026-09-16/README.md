# Glossary v2 audit (F0/F1) — 2026-09-16

Read-only audit of the Glossary v2 workstream (`feat/glossary-v2`, 94 commits on
top of `main`, HEAD `f2780a3`) against the approved design
`docs/superpowers/specs/2026-09-12-glossary-v2-design.md` and its F0/F1 plan
`docs/superpowers/plans/2026-09-12-glossary-v2-f0-f1.md`.

No source files were modified by the audit. The findings are candidates for
local verification, not accepted bugs. Scope: F0 (term limit 80 → 250 plus the
prompt-budget counter, v0.1.0-alpha.201) and F1 (one hub plus one shared
editor, v0.1.0-alpha.202). F2 (opt-in auto-apply) and F3 (AI template draft)
are not started — by design.

## Verdict

F0/F1 match the approved design. Verified against the code:

- **One model everywhere.** `{term, variants}` on disk and in the UI; plain
  strings remain the legacy form. `frontend/src/lib/glossary.js` mirrors
  `transcribe/glossary.normalize_entries` (trim, whitespace collapse, casefold
  dedup, `MAX_TERM_CHARS`, `MAX_VARIANTS`, variant-free entries collapse to
  strings), so stored shapes agree across the bridge.
- **`MAX_TERMS = 250` is the single knob.** `normalize_terms`,
  `normalize_entries`, and `entries_to_terms` all inherit it. Over-limit lists
  are never rejected: the prompt truncates honestly and `apply_entries`
  rewrites every saved entry (it has no prompt budget), matching the spec's
  error-handling contract.
- **The counter simulates the prompt exactly.** `glossaryPromptStats`
  reproduces `build_glossary_prompt` (prefix `Familiar terms: `, cap at 250,
  1024-character budget), reports an uncapped term count, and sets
  `truncated` when the cap or the budget drops terms. The Recorder row counts
  global + meeting merged — the list the next transcription actually uses.
- **The hub is presentation-only.** Every mutation goes through the existing
  bridge methods (`set_glossary`, `set_meeting_glossary`,
  `save/rename/delete_glossary_template`); shared/local template ownership
  (`templates.local.json`) is untouched in the backend; the work guard
  (recording / transcription / analysis / Q&A) locks hub mutations exactly
  like the old manager did.
- **A rejected save resyncs the editor** (remount via `editorRevision`,
  f2780a3) instead of keeping the rejected draft on screen; optimistic
  global-glossary updates roll back on failure.
- **i18n parity.** All `glossary.*` keys (counter, hub, editor, actions) exist
  in all 15 locales via the shared `glossary-feature.js` block; the i18n test
  pins the key coverage.
- **Cleanup is complete.** `ChipInput`, `VariantChipInput`, and
  `TemplateManagerDialog` are deleted with no dangling references in
  `frontend/src` or `frontend/tests` (`primitives.test.mjs` was updated in the
  same series).
- **Unchanged surfaces stayed unchanged.** Transcript Apply/Undo,
  `TemplatePickerDialog`, the Improve glossary radio, and
  `re_transcribe_with_template` behave as before, as the design requires.

## Findings

### P2 — dead helpers in `frontend/src/lib/glossary.js`

`normalizeGlossary`, `templateCanonicalTerms`, `flattenTemplateEntries`, and
`mergeTemplateTerms` lost their last production consumers when F1 deleted the
chip inputs and the template manager. A project-wide grep shows references
only inside `glossary.js` itself, its unit tests, and the `FRONTEND.md`
description. They duplicate normalization logic already covered by
`normalizeTemplateEntries` (which accepts plain strings) and pin behavior
nothing exercises.

Cleanup recipe (no behavior change, 3 files):

1. `frontend/src/lib/glossary.js` — delete the four helpers; keep the
   constants, `entryTerm`/`entryVariants`, `normalizeTemplateEntries`,
   `flattenAllTerms`, `glossaryPromptStats`, and the editor operations.
2. `frontend/tests/glossary.test.mjs` — drop their imports/describes; keep the
   live coverage (the 250 cap on `normalizeTemplateEntries`, the stats, the
   editor operations, the store test).
3. `FRONTEND.md` — update the `src/lib/glossary.js` bullet accordingly.

Run the Node suite and `npm run build` after. Deliberately not applied by this
audit (kept as a candidate commit for `feat/glossary-v2`).

### P3 — historical design doc drift

`docs/design/GLOSSARY_TEMPLATES.md` §9 still lists `flattenTemplateEntries`
as the frontend API. The doc is a period record; leave it, or mark the section
as historical when touching the file next.

### P3 — hub cosmetics

- The hub list search reuses `templates.namePlaceholder` /
  `templates.nameLabel` instead of a dedicated search string
  (`glossary.search` exists in the feature block but is only used inside the
  editor).
- `maxlength="80"` / `maxlength="64"` are hardcoded in
  `GlossaryEditor.svelte` / `GlossaryHubDialog.svelte` markup instead of
  importing `MAX_TERM_CHARS` / the 64-char name bound, so the markup can drift
  from the mirrored constants.

## First triage queue

- Confirm the P2 helpers still have no consumers at merge time (shared
  checkout; F3's AI draft per the spec never needs them), then apply the
  3-file cleanup as one `refactor:` commit.
- Decide whether the hub search gets its own i18n string (a one-line fix plus
  the 15-locale fill via `glossary-feature.js`).

## Follow-up policy

Do not apply every audit suggestion blindly. Confirm each finding against the
current code and add or adjust a focused test before changing production
behavior. Keep new audit outputs in this directory.
