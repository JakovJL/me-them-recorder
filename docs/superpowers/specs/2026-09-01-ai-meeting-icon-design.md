# AI-chosen meeting icon (backlog, designed)

**Date:** 2026-09-01
**Status:** Approved design, parked until the current batch is pushed
**Target version:** next feature batch (alpha.162+)

## Idea

When the user generates a summary, the analysis model also picks the meeting's
history icon — semantic, not hash-based: a client call gets the mic, a retro
gets the people glyph, a coffee break the coffee cup. Until a summary exists
the meeting keeps the current stable stem-hash icon.

## Decisions (approved by the user)

1. **The model picks the glyph only** (first variant). The chip hue stays
   derived from the meeting stem, so colors never flicker across summary
   regenerations.
2. **Default fallback is mandatory:** if the summarizer fails to return a
   valid icon id (missing, unknown, schema fallback mode), the app silently
   falls back to the current stem-hash glyph. No error surface, no empty chip.
3. The variety toggle (`history_icon_variety`, Settings → Icons) stays the
   master switch: off → uniform accent notebook regardless of AI icons.

## Design (settled against the code)

- `analysis/core.py`: extend `_ANALYSIS_SCHEMA` with
  `"icon": {"type": "string", "enum": ICON_IDS}` (strict mode forces a valid
  choice); add one prompt line asking the model to pick the id that best
  matches the meeting's nature. `ICON_IDS = ('doc', 'notebook', 'mic',
  'people', 'work', 'coffee', 'audio', 'book')` mirrors the frontend glyph
  pool 1:1.
- Post-parse normalization: keep `result["icon"]` only if it is in
  `ICON_IDS`, else drop the key entirely (the mandatory default fallback).
  `_apply_focus` must not touch `icon`. Chunked transcripts: the first chunk
  with a valid icon wins through the merge.
- Saving needs no changes — the icon rides inside the existing analysis dict
  written to `{stem}.analysis.json`.
- `output.py list_saved_meetings`: add `"analysis_icon"` to the row payload
  (read from the already-loaded analysis dict; re-validate against
  `ICON_IDS` defensively).
- `HistoryView.svelte`: render priority — variety on + valid
  `meeting.analysis_icon` → mapped glyph chip (hue stays stem-hash);
  variety on + no icon → current stem-hash glyph; variety off → uniform
  accent notebook.
- No extra requests: the icon rides in the summary response.
- Tests: pytest for schema enum, normalization fallback, merge passthrough,
  and the list payload; node i18n parity untouched (no new keys — the icon
  is decorative).

## Out of scope

AI-picked hue (rejected: colors would flicker across regenerations); applying
AI icons to Q&A results; any icon for the EmptyState illustration.
