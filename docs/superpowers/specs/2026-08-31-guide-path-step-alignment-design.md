# Guide path step: alignment and symmetric skeleton

**Date:** 2026-08-31
**Status:** Approved design, pending implementation
**Target version:** 0.1.0-alpha.158 (from 0.1.0-alpha.157)

## Problem

The first-run guide's transcription-path step has an uneven layout, confirmed
against `FirstRunGuide.svelte`:

1. Vertical gaps are inconsistent: Local card → Cloud card = 9px
   (`.choices { gap: 9px }`), Cloud card → key row = 6px (`.choice { gap: 6px }`).
2. The key row carries `padding: 0 12px`, so its right edge stops 12px short of
   the card edge, while the footer's "Done" button sits flush — the two buttons
   ("Verify" and "Done") look like one column but are visibly offset.
3. The "Verify" button is smaller than the row it belongs to: the key row is
   input-height (~35px) while the option cards are `min-height: 48px`.
4. The two option cards have different heights: the Local card contains a
   subtitle ("Smaller model for a fast start…"), the Cloud card does not.

The user asked for equal card sizes, one vertical rhythm, and a "Verify +
key field" row that matches the cards in width.

## Decision (approved)

Approach A — symmetry without restructuring: identical card skeletons, one
macro rhythm, flush edges. No new i18n keys, no logic changes.

## Design

### Skeleton and rhythm

- The path step is two card buttons, each with its own "below zone".
- Macro rhythm: every gap between the two blocks is **12px**
  (`.choices { gap: 12px }`).
- Micro rhythm inside a block (hint ↔ plan ↔ progress) stays **6px**
  (`.choice { gap: 6px }`) — internal to the zone, not part of the macro flow.

### Cards

- Both option buttons have identical structure: `[icon] + one strong title
  line`, `min-height: 48px`, identical padding.
- The Local subtitle (`guide.pathLocalQuality`) moves out of the button into
  the Local below-zone, styled like the plan-component rows (small, dim).
  The i18n key is reused unchanged; no new keys.

### Below zones

- Local: hint → plan components → download progress (as today, plus the
  relocated hint).
- Cloud: the key row `[key field] [Verify]` — `padding: 0` so the row spans
  exactly the card width; field and button both **44px** tall; **9px** between
  them; the row's right edge flush with the card edge.

### Button column

"Verify" (right edge = card edge = dialog edge) and footer "Done" (flush
right) land on one vertical line; the offset disappears.

### Out of scope

Footer, mic step, scenario-free step order — unchanged. No backend, no
bridge, no logic changes: layout and styles only, in `FirstRunGuide.svelte`.

## Testing and verification

- `cd frontend && npm run build` — zero errors; node suites pass (no
  behavioral change expected or accepted).
- Visual smoke: sandbox relaunch (`ME_THEM_DATA_DIR` temp dir), the user
  passes the mic step by voice, screenshots of the path step before/after.
- Manual check in Russian and English locales (runtime switch) that the
  single-line card titles do not wrap ugly at `size="md"` dialog width.

## Documentation and version

- No doc updates: no bridge, settings, pipeline, or component-contract change
  (style/layout only). If the review gate warns about code-without-docs, the
  correct response is to note this spec in the commit body.
- User-visible change → bump `config.APP_VERSION` from `0.1.0-alpha.157` to
  `0.1.0-alpha.158`, synced into `README.md` "Current release" and the
  AGENTS.md header, in the implementation commit.
