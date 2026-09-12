# Glossary v2 — one model, one editor, one hub

**Date:** 2026-09-12
**Status:** Approved design (brainstorming complete, user green light 2026-09-12)
**Target versions:** F0 `0.1.0-alpha.201`, F1 `0.1.0-alpha.202`,
F2 `0.1.0-alpha.203`, F3 `0.1.0-alpha.204` (one release per phase)
**Branch:** stacked on `feat/parakeet-native-engine` (PR #6); the glossary PR
is retargeted to `main` once #6 merges.

## Idea

The glossary is one subsystem today but is edited through three different
surfaces with three different interaction models (global `VariantChipInput`,
per-meeting chips in the Recorder, a template manager with one inline editor
per template). This workstream makes it one product:

1. **One model** — `{term, variants}` everywhere (already true on disk; this
   workstream finishes the job in the UI).
2. **One reusable editor** — terms first, variants attached to a term.
3. **One hub screen** — the global glossary and all templates are managed in a
   single master-detail dialog; the Recorder opens the same editor for the
   current meeting.

Phases (each its own prerelease release):

| Phase | Scope | Version |
|---|---|---|
| F0 | Term limit 80 → 250 + terms/prompt-budget counter | α.201 |
| F1 | Reusable editor + hub screen; Recorder/Settings route into it | α.202 |
| F2 | Optional auto-apply of variants after a completed transcript | α.203 |
| F3 | AI draft of a new template from a role/topic description | α.204 |
| F4 | Term weights/priority, prompt-budget management, "take terms from a meeting" | later |

## Grounding (verified against code 2026-09-12)

- `transcribe/glossary.py` owns the canonical model: frozen `TemplateEntry`
  (`term`, `variants`), `MAX_TERMS=80`, `MAX_TERM_CHARS=80`, `MAX_VARIANTS=8`,
  `MAX_PROMPT_CHARS=1024`; `normalize_terms` / `normalize_entries` /
  `entries_to_terms` each apply `MAX_TERMS`; `apply_entries` is the
  deterministic post-pass (whole-word, casefold, longest-first, smart case,
  per-term stats); `build_glossary_prompt` builds the bounded
  `Familiar terms: …` `initial_prompt`; `combine_prompt` merges rolling live
  context under the same budget.
- `templates.py` + bundled `templates.json` + optional overlay
  `templates.local.json` (`merge_local_templates`): casefold-unique names,
  local wins, CRUD writes to the owning backing store. All bridge methods
  exist: `set_glossary`, `set_meeting_glossary`,
  `list/save/rename/delete_glossary_template`, `apply_glossary_template`,
  `apply_template_to_transcript`, `undo_template_apply`,
  `re_transcribe_with_template`.
- **Correction to the initial inventory:** the Settings global glossary
  already uses the structured `VariantChipInput` (canonical + variants), as
  does the Recorder's per-meeting field; the stored value is already
  `{term, variants}` via `set_glossary` → `normalize_entries`. The legacy
  flat `ChipInput.svelte` is referenced by no component. The per-meeting
  editor lives in `Recorder.svelte` (idle state), not the right sidebar.
- `frontend/src/lib/glossary.js` mirrors `MAX_TERMS` / `MAX_TERM_CHARS` /
  `MAX_VARIANTS` but not `MAX_PROMPT_CHARS`, and has no prompt-simulation
  helper.
- The glossary prompt reaches WhisperX and Groq only; the `nemotron` replay
  and the `native` offline models ignore it by design, and Improve disables
  the glossary choice on those passes. This workstream does not change that.

## Decisions (approved in brainstorming)

1. **Start with F0, then F1**, each as a separate prerelease release; work is
   stacked on `feat/parakeet-native-engine` and retargeted to `main` after PR
   #6 merges.
2. **F1 is a hub + one shared editor.** A new master-detail
   `GlossaryHubDialog` replaces `TemplateManagerDialog`; the global glossary is
   a pinned entry in the same list and is edited in the same editor.
   `TemplatePickerDialog` (apply), transcript Apply/Undo, and the Improve
   glossary radio are unchanged.
3. **F0 counter semantics:** the term counter counts the **flat, deduped**
   list (canonical terms + variants — what the prompt actually sees) against
   250, uncapped for display (`312/250` is a valid, warning state); the
   character counter shows the prompt length against 1024 using the same
   algorithm as `build_glossary_prompt`.
4. **Recorder keeps a compact glossary row** (counter + quick add + "Edit")
   that opens the shared editor in meeting mode; single-term entry is not
   lost.
5. **F2 is a global setting** (`glossary_auto_apply`, default off), applied to
   a completed transcript, with an after-the-fact card listing replacements
   and the ordinary one-level Undo.
6. **F3 button readiness:** the AI-draft action is enabled when the active
   analysis provider is ready to answer — OpenRouter with a saved key, Custom
   API with a selected model (its key stays optional, matching the existing
   activation contract).
7. **F4 (weights, budget management, meeting-extraction) is deferred**; no
   F0–F3 code depends on it.

## Phase F0 — limit and counter (α.201)

**Backend.** `transcribe/glossary.py`: `MAX_TERMS = 250`. The constant is the
single knob; `normalize_terms`, `normalize_entries`, and `entries_to_terms`
all inherit it. `MAX_TERM_CHARS`, `MAX_VARIANTS`, and `MAX_PROMPT_CHARS` stay
unchanged. `apply_entries` is untouched.

**Frontend pure helpers** (`frontend/src/lib/glossary.js`):
- `MAX_TERMS = 250`, new `MAX_PROMPT_CHARS = 1024` mirror.
- `glossaryPromptStats(entries)` → `{terms, promptChars, truncated}`:
  - `terms` — flattened, casefold-deduped canonical + variants, **uncapped**
    (so an over-limit list reports its real size);
  - `promptChars` — length of the prompt simulated exactly like
    `build_glossary_prompt` (flatten, cap at `MAX_TERMS`, add terms while the
    `Familiar terms: …, .` candidate stays within `MAX_PROMPT_CHARS`);
  - `truncated` — true when terms were dropped by the 250 cap or the 1024
    character budget.
- Callers may pass merged lists (`[...global, ...meeting]`), so the Recorder
  row reports the figure the next transcription will actually use.

**UI.** A small shared `GlossaryCounter.svelte` (counter line + muted warning
when `truncated`) is placed wherever a glossary is edited:
- Settings → Transcription global card — global list only;
- Recorder meeting row — **global + meeting merged** (the real prompt);
- template editor rows in the existing manager (carried into the F1 hub) —
  that template's list.
The warning is honest without blocking saves: entries beyond the budget are
kept, they simply do not reach the model prompt.

**i18n.** New shared `locales/glossary-feature.js` block (same pattern as
`native-feature.js` / `nemotron-feature.js`) spread into all 15 locale
dictionaries: counter labels, truncation warning. No hardcoded strings.

**Tests.** Update `tests/test_glossary.py` expectations for the new cap and
add a case proving 250 entries survive normalization; add Node tests for
`glossaryPromptStats` (dedup, uncapped count, 250 cap, 1024 truncation,
exact prompt string) in `frontend/tests/glossary.test.mjs`.

**Docs (same commit).** `BACKEND.md` (constant), `FRONTEND.md` (counter
helper/component), `README.md`, `AGENTS.md` (release note + version), `PLANS.md`
(workstream in progress, link to this spec).

## Phase F1 — hub and editor (α.202)

**Components.**
- `GlossaryEditor.svelte` — the one editor: a searchable list of term rows
  (term first, variants expand inline on demand), add-term field, variant
  add/remove per row. Normalization goes through `glossary.js`; emits the full
  normalized entry list. The Recorder's quick-add field uses the same
  `addGlossaryEntry` helper rather than rendering the editor inline; "Edit"
  opens this editor in a modal.
- `GlossaryHubDialog.svelte` — shared `Dialog` shell, master-detail:
  - left: search field, pinned **Global glossary**, template list, **New
    template** action (name prompt through `confirmDialog`, as today);
  - right: `GlossaryCounter` + `GlossaryEditor` for the selection; template
    rename inline, delete behind the themed `confirmDialog`;
  - modes: full hub (Settings entry), meeting (Recorder "Edit", no list),
    global (opens the hub with the global entry selected).
  - Mutations lock under the existing work guard (recording / transcription /
    analysis / Q&A) exactly like `TemplateManagerDialog` does now.
- `GlossaryCounter.svelte` reused from F0.

**Surfaces.**
- Recorder idle glossary block becomes the compact row: counter + quick-add
  input + "Edit" (meeting mode) + the existing template-apply button; the
  inline always-open variant editor is gone.
- Settings → Transcription global card becomes a summary (counter, template
  count) + "Manage glossary" opening the hub; the inline editor is gone.
- Transcript Apply/Undo, `TemplatePickerDialog`, Improve glossary radio,
  `re_transcribe_with_template`: unchanged (hub edits storage; it does not
  apply).

**Bridge:** no changes; the hub calls the existing template methods and
`set_glossary` / `set_meeting_glossary`. Local/shared ownership routing
(`templates.local.json`) stays in the backend and is preserved.

**Cleanup:** delete `TemplateManagerDialog.svelte`, `VariantChipInput.svelte`,
and the unused `ChipInput.svelte`; update `FRONTEND.md` accordingly. Their
entries must be removed from `frontend/tests/primitives.test.mjs` in the same
commit — it reads those files directly for the focus/typography/panel checks
(lines ~649/657/658/830/840/891) and would fail with ENOENT otherwise.

**i18n:** extend `glossary-feature.js` (hub title, search, empty states, list
labels, actions) in all 15 locales.

**Tests.** Node: `filterGlossaryEntries` / editor helpers (search across term
and variants, variant add/remove normalization, merge semantics) in
`glossary.test.mjs`; update `primitives.test.mjs` for the removed components;
i18n parity test keeps passing. `npm run build` required.

**Docs (same commit).** `FRONTEND.md` (component list, Settings/Recorder
descriptions), `README.md`, `AGENTS.md`, `PLANS.md` (mark request 4а done).

## Phase F2 — auto-apply variants (α.203)

- New setting `glossary_auto_apply` (bool, default `false`) in
  `settings.py`, surfaced in `get_initial_state()`, persisted through a new
  `set_glossary_auto_apply` bridge method, with a Settings → Transcription
  toggle (per repo i18n and docs rules: README + BACKEND).
- After a complete transcript is committed (Quick, offline final, or
  Improve result), the bridge runs `apply_entries` on the workspace segments
  when the setting is on and the pass's glossary was non-empty. The applied
  list is exactly the combined list that pass's prompt used (global plus the
  frozen meeting glossary, or global plus the template chosen in the Improve
  dialog); an Improve pass with an explicit "no glossary" choice skips
  auto-apply. Recovery drafts and loaded saved meetings are never rewritten.
- A committed rewrite behaves like the existing template Apply: content
  generation bumps, in-memory analysis/Q&A clear, stale analysis sidecars are
  removed on the next save, and the transcript is marked dirty. The pre-apply
  segments populate the existing one-level Undo snapshot, so
  `undo_template_apply` restores them.
- The UI publishes one card in the transcript view: "applied N replacements
  (term → count, …)" + Undo, replacing the template-apply preview card in the
  auto path. No blocking preview; the card is the review surface.
- All engines are eligible (the pass is deterministic text work); a no-op
  produces no card and no state change.
- Tests: pytest for the hook, undo, generation bump, and off-by-default;
  Node for the event/store card. Docs: BACKEND, FRONTEND, README, AGENTS.

## Phase F3 — AI draft of a template (α.204)

- New bridge method `generate_glossary_draft(description)`; it never saves
  anything and never touches settings or existing templates.
- Backend: a small draft module using the existing analysis transports
  (OpenRouter / Custom API) with a strict JSON schema
  `{entries: [{term, variants}]}`; the description is length-capped and
  normalized; the result passes through `normalize_entries`, so the same
  bounds apply as for any template.
- Readiness: enabled for a ready provider (OpenRouter key, or a Custom API
  model configured) with a localized hint otherwise; provider errors reuse
  the analysis error-key contract.
- Privacy: only the user's role/topic description (and the UI language) is
  sent — never a transcript, never a meeting; the dialog says so.
- UI: in the hub's **New template** flow, manual entry or "Generate" with a
  description field; the draft lands in the same editor, unsaved, and the user
  saves it as an ordinary template (no auto-save, no overwrite of a dirty
  editor without confirmation).
- Tests: pytest with mocked transports (schema, normalization, refusal,
  readiness); Node for the flow helper and error mapping.

## Phase F4 — deferred

- Term weights/priority and explicit management of the 1024-character prompt
  budget (which terms survive when the list is long).
- "Take terms from a saved meeting" as a second draft source for F3.
- Possible CTC-style boosting for the native engine (FluidVoice idea) — not
  planned here; the native path stays prompt-less in this workstream.

## Error handling

- Over-limit or over-budget lists are never rejected: saved up to 250
  entries, prompt-truncated, and the counter/`truncated` flag explains why a
  term may not affect recognition. `apply_entries` still rewrites every saved
  entry (it has no prompt budget).
- F0/F1 add no new failure modes; `save_glossary_template` /
  `set_glossary` errors keep their existing localized toasts.
- F2 failures are non-destructive: a failed auto-apply leaves the transcript
  as produced, logs, and shows no card (the deterministic pass is not
  retried automatically).
- F3 maps provider/auth/catalogue/invalid-output failures to localized keys
  and leaves the editor content untouched.

## Testing and release process (every phase)

- `pytest tests/ -v` (venv), the Node suite, and `cd frontend && npm run
  build` before the phase commit.
- Test counts in `README.md` and `AGENTS.md` updated in the same commit when
  the suite size changes.
- `config.APP_VERSION` bumped per phase (prerelease counter), synchronized
  into `README.md` and `AGENTS.md`.
- `tools/review.sh` on the staged diff before each commit (PowerShell snippet
  from `AGENTS.md` when bash is WSL).
- Docs updated in the same commit as the code they describe.

## Risks and mitigations

- **250 terms do not fit 1024 characters.** The counter and warning state
  this plainly; the limit raise stays useful because variants and long terms
  share the budget and the deterministic post-pass has no budget at all.
  Weighted budgeting is deliberately F4.
- **`entries_to_terms` caps the flattened list at 250 too**, so a 250-entry
  glossary with variants can drop late variants from the prompt. The
  counter's uncapped count plus the warning expose it; storage is unaffected.
- **Test churn from the limit bump.** Grep every fixture/assert on
  `MAX_TERMS` (backend and Node) and update in one pass before running the
  suites.
- **Auto-apply surprises.** Off by default, one-level Undo, card with
  counts, recovery drafts excluded.
- **AI draft sends user text to a provider.** Explicit button only, provider
  readiness shown, no transcript, disclosure text in the dialog.
- **Hub regression** (rename/delete, local-vs-shared ownership, work locks):
  all behavior stays behind the existing bridge methods; the hub changes
  presentation only, and the diff replaces the manager's capability set
  one-for-one.

## Out of scope

- Changing the on-disk template/settings formats (both already carry
  `{term, variants}`).
- Glossary prompts for the native/nemotron engines or Improve behavior
  changes.
- Per-engine glossary sets (the current global + meeting + template model
  stays).
- The separate "Participation speaker colors" request (different feature).
