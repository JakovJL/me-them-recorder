# Glossary v2 — Phase F4: prompt budget management (α.206)

Status: planned (2026-09-13). Spec: `docs/superpowers/specs/2026-09-12-glossary-v2-design.md`,
"Phase F4 — deferred". This plan covers the two items the user scoped for Ф4:
**term priority** and **explicit management of the 1024-character prompt
budget**. ("Take terms from a saved meeting" stays deferred — it needs its own
privacy/UX pass.)

## Decisions (settled by the code, before any edit)

1. **Priority = position, not a new field.** The prompt is a flat comma list
   (`Familiar terms: a, b, c.`); the model never sees a numeric weight, so a
   `weight` key on entries would be dead data that only sorts a list.
   Position in the list is already a priority signal the model *does* see
   (earlier tokens in `initial_prompt` get more attention). The on-disk
   `{term, variants}` shape therefore stays byte-compatible — the spec's
   "Out of scope: changing the on-disk formats" line remains true. Priority
   UI = reordering entries.

2. **Explicit budget management, not silent truncation.** Today
   `build_glossary_prompt` stops appending at `MAX_PROMPT_CHARS` and the
   counter warns "some terms will not reach the model". Ф4 makes the cut
   line visible and movable: the editor shows exactly which terms are IN and
   which are OUT of the prompt, per glossary list (global / meeting /
   template), because each list gets its own combined prompt at its own call
   site.

3. **Budget math lives in one place per language, mirrored.** Backend:
   `transcribe/glossary.py` gains a pure `prompt_budget(entries,
   meeting_terms=(), max_chars=MAX_PROMPT_CHARS) -> BudgetResult` that
   returns the ordered IN list, the OUT remainder, and the final prompt
   string. `build_glossary_prompt` is refactored to be `prompt_budget(...)`
   + join — its output stays byte-identical, all existing call sites and
   tests hold. Frontend: `glossaryPromptStats` is replaced by
   `glossaryBudget(values, extra=[])` with the same simulation logic
   (mirror of the backend function, like F0 mirrored the constants).

4. **What the user can do about an overflow** (the actual "management"):
   - **Reorder** entries — move a must-have term to the front (IN guaranteed).
   - **Toggle a term out** — a per-entry "exclude from prompt" state so a
     rarely-misheard term stops consuming budget. Stored as the
     on-disk-compatible `{"term": ..., "variants": [...], "prompt": false}`
     key: absent/`true` = in prompt. `normalize_entries` keeps the key;
     `entries_to_terms`/`prompt_budget` skip `prompt: false` entries; the
     deterministic post-pass (`apply_entries`) **ignores the flag** — an
     excluded term still rewrites spelling variants in the transcript, it
     just doesn't spend prompt budget. This split (prompt inclusion vs.
     post-pass membership) is the core semantic of the feature.
   - **Trim variants** — variants share the budget; the editor already
     edits them, the counter now shows their cost.

5. **Excluded entries remain visible and honest.** The counter gains a
   third number: `inPrompt / total` plus `excluded` count; an excluded row
   renders dimmed with a "not in prompt" marker, never hidden.

## Task breakdown (each its own TDD cycle; release at the end)

### Task 1: Backend `prompt_budget` + `prompt: false` plumbing

**Files:** `transcribe/glossary.py` (new `prompt_budget`, refactor
`build_glossary_prompt` to delegate; `normalize_entries` carries the flag;
`entries_to_terms` skips excluded), `templates.py`
(`serialize_entries` keeps the key), tests `tests/test_glossary.py`,
`tests/test_templates.py`.

- [ ] Failing tests: byte-identical prompt for the existing shapes;
      excluded entries skipped in the prompt but still applied by
      `apply_entries`; `normalize_entries` preserves the flag and drops it
      when re-enabled; `prompt_budget` returns `{included, excluded, prompt}`
      with a per-term boundary list; template round-trip keeps the flag.
- [ ] Implement; run focused tests.

### Task 2: Bridge + settings surface

**Files:** `gui/web_api.py` (initial state + `settings` event unchanged —
the flag rides on existing glossary payloads; `set_glossary` /
`save_glossary_template` already normalize through the flag now), tests
`tests/test_web_api_glossary.py`.

- [ ] Failing tests: `set_glossary` with `{"term": "A", "prompt": false}`
      persists and round-trips; template save keeps the flag; no new bridge
      methods needed (verify and document that).
- [ ] Implement; run focused tests.

### Task 3: Frontend mirror + editor reorder/exclude UI

**Files:** `frontend/src/lib/glossary.js` (`glossaryBudget` replacing
`glossaryPromptStats`; `moveGlossaryEntry(entries, from, to)`;
`toggleGlossaryPrompt(entries, index)` — pure, mirroring the backend),
`GlossaryEditor.svelte` (up/down reorder buttons on each row; an
"exclude from prompt" toggle; excluded rows dimmed), `GlossaryCounter.svelte`
(`inPrompt/total`, excluded count), `GlossaryHubDialog.svelte` (wire the new
emissions; per-list counters already exist). Tests: `frontend/tests/glossary.test.mjs`
(helper unit tests), `frontend/tests/i18n.test.mjs` (new keys).

- [ ] Failing Node tests first (helpers + i18n keys).
- [ ] Implement; run glossary/i18n tests + `npm run build`.

### Task 4: i18n + docs + release α.206

**Files:** `frontend/src/lib/i18n/locales/glossary-feature.js` (15 locales:
`glossary.moveUp`, `glossary.moveDown`, `glossary.excludeFromPrompt`,
`glossary.excludedHint`, `glossary.budgetIn`, `glossary.budgetOut`,
counter strings), `BACKEND.md` (flag semantics + budget function),
`FRONTEND.md` (editor/counter component list), `README.md` + `AGENTS.md`
(prose + version), `PLANS.md` (mark Ф4 done, note the deferred
meeting-extraction item).

- [ ] Full pytest + Node suite + build; test-count sync.
- [ ] Review gate per commit (`tools/review.sh` / PowerShell snippet).
- [ ] Version: `0.1.0-alpha.205 -> 0.1.0-alpha.206` (prerelease counter; no
      format break, so no MAJOR).

## Risks / mitigations

- **Flag leaks into prompts as text**: only `serialize_entries` touches the
  on-disk shape; `build_glossary_prompt` flattens through the flag-aware
  path. Tests assert the prompt string never contains `"prompt"`.
- **AI draft produces excluded terms**: `normalize_entries` defaults the
  flag to included, so drafts land IN the prompt; no draft changes needed.
- **Editor churn**: reorder/exclude are pure list transforms like the
  existing add/remove/set helpers — no new store, no new bridge method.
- **Budget boundary differs backend/frontend**: both functions are
  character-for-character simulations of the same string join; F0's mirror
  test pattern is reused with shared fixture lists.

## Out of scope (unchanged from the spec)

- "Take terms from a saved meeting" as a draft source.
- Numeric weights, per-engine budgets, on-disk format version bump.
