# Interview answer formats

Requirements: INT-001, INT-004, INT-009. Closes BUG-087. Replaces the unreleased
prompt editor of α.381 and the simple controls of α.382.

## Owner decisions (2026-11-08)

- One list of formats. A format is a coherent Quick + Full pair; Quick and Full
  can no longer be chosen separately.
- The text on screen is the exact text in effect: no extra button, no simplified
  stand-in. Editing one word changes only that word.
- Editing a built-in format and saving asks for a name and creates the owner's
  own format. Built-in formats never change.
- One Full choice, sticky across formats: continues Quick by itself, continues
  Quick on a press, or separate answer.
- Full pressed without a usable Quick runs Quick first and then continues it.
  Full always adds to the Quick on screen. A new question needs a new Quick.
- All settings stay in preparation. Ghost gains no controls.
- No model, provider or reasoning changes. No provider calls for this work.

## Design

- `analysis/interview_prompts.py` holds the six built-in formats. Each has five
  texts: `shared`, `quick`, `quick_core`, `full`, `full_continue`. The older two
  carry the speech rules of their own versions (alpha.379 `ffb8add`, alpha.374
  `2adab7e`).
- The Full choice picks the two tier texts: continuation uses `quick_core` and
  `full_continue`, a separate answer uses `quick` and `full`. The screen shows
  exactly those two plus `shared`.
- The request is the same path for every format: fixed fact rules, `shared`
  rules, English level, tier text, preparation, language, closing paragraph, final
  fact check. The last paragraph of `shared` after a blank line is the closing
  paragraph, so editing its words never moves it. The single-answer panel (no
  tier) is outside Quick and Full and keeps the `current` format's rules.
  A technical line naming the JSON field is added only if the format's own text
  does not name it.
- `spoken-points` is the default format (owner, after live comparison on
  2026-11-08). The unedited `current` format is byte-identical to alpha.380. A hash test pins
  its text and existing fixtures pin its messages.
- `interview_profile` stores `answer_format` and `full_mode`. The library is
  `settings.interview_answer_formats`. Start freezes the five texts into the
  session as `format_texts`.
- `set_interview_profile(profile, enabled, formats=None)` writes the profile and
  library together, or neither. Nothing is written before the dialog's Save.
- The 15-second wait and its fallback to a separate answer are gone. A Full
  queued behind Quick starts from Quick's completion.

## Migration

`settings.load` maps a missing or `legacy` `full_mode` from the older
`interview_full_autostart` key, keeps that key in the file, drops the unreleased
`quick_prompt*` / `full_prompt*` profile fields, and falls back to the default
format when the selected own format no longer exists.

## Verification

Mocked Python and Node tests, the frontend build and the requirement-link check.
The screen was checked in the Vite preview at 1100x760. No provider requests,
recording or live interview were part of this work; real answer quality stays
with the owner's next live check.
