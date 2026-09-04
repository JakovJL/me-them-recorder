# Spec: Auto-saved summaries + guide «Оформление и сохранение» step

Date: 2026-09-05. Status: draft, scope approved by the user in chat
(«первые два пункта»; OpenRouter/Custom-API onboarding explicitly deferred).

## Problem

1. A generated summary must be saved by hand every time; the on-disk write
   happens by itself only when the user happens to browse away from the
   meeting while the job runs (`_autosave_stale_analysis`). Staying and
   reading the result means clicking Save.
2. The first-run guide stops at transcription path choice: theme, saving
   preferences, and the user's display name are only discoverable later in
   Settings. Onboarding personalizes neither look nor data handling.

## Scope

**In:**
1. `auto_save_analysis` — a completed summary is written to the meeting's
   sidecars automatically, right when the user is looking at it.
2. A third guide step «Оформление и сохранение» — theme, summary auto-save,
   source-audio retention, "me" display name; every control has a default so
   the step passes in seconds.

**Out (deliberately):** OpenRouter/Custom API in onboarding; the contextual
"first click on Create summary" setup; theme_style (studio/indigo) — stays a
Settings decision; live-method and post-Stop questions — meaningless before
components are installed.

## Feature 1 — `auto_save_analysis`

- `settings.auto_save_analysis: bool = True` (new key; existing settings
  files merge over defaults and receive `True` — the intended behavior for
  current users). Validated as bool in `Settings.validate`.
- Hook: the analysis worker's live-publish branch (the
  `publish` path in `_run_analysis_job`, right where it currently does
  `self._last_analysis = result; _put("analysis_done", …); _finish_analysis("ready")`).
  When the setting is on, the result is written through the same
  `write_analysis` under `_output_lock` — but only when the transcript pair
  exists on disk (`OUTPUT_DIR / f"{stem}.json"`, the exact rule
  `_autosave_stale_analysis` already uses). A failure to write must never
  fail the job: log + keep the ready state, the manual Save stays.
- Status: a new localized message (`status.analysisSaved`, "Резюме
  сохранено: {{name}}") plus `_emit_meeting_history()` so the summary badge
  updates. The manual Save button remains (idempotent overwrite).
- **Guard rails kept as-is:**
  `_autosave_stale_analysis` (leave/shutdown persist) stays UNCONDITIONAL —
  it is loss prevention, not convenience; the setting never causes a
  completed result to be dropped. Q&A persistence is untouched. A cancelled
  job still persists nothing (the cancel check precedes the hook).
- Frontend: a toggle in Settings → General next to the transcript auto-save;
  bridge setter `set_auto_save_analysis(value)` mirroring
  `set_auto_save_transcript` (persist + `settings` event).

## Feature 2 — guide step «Оформление и сохранение»

- `GUIDE_STEPS` becomes `['mic', 'path', 'personalize']`; the step sits
  after path, before finish. `canAdvance('personalize', …)` is always true —
  defaults are preselected, «Дальше» is the consent-free path. `advance()`
  fires `finish()` when leaving this step (the path-step early-finish moves
  to the new step).
- Controls (all apply immediately through the existing setters, like the
  footer language select):
  - **Theme** — dark / light swatches (`set_theme`), applied live so the
    user sees the switch.
  - **Auto-save summary** — toggle bound to `auto_save_analysis`
    (`set_auto_save_analysis`).
  - **Source audio** — keep / delete after save (`set_delete_wav`); the
    labels are honest: keeping audio is what makes «Улучшить» possible.
  - **«Я» display name** — one input (`set_me_name`, empty = default "me").
- Same step in fresh, stuck, and Settings-replay variants; the compact stuck
  layout stacks the four rows. No new facts gate it; `complete_first_run_guide`
  is unchanged.
- i18n: every new string ships in all 15 locales as one `guide.*` /
  `settings.*` / `status.*` block (no hardcoded copy). Wording is reviewed
  by the user before ship.

## Tests

- pytest: `auto_save_analysis` default/validation/migration; worker
  auto-saves on the publish path when the transcript is on disk; skipped
  when the setting is off or the transcript was never saved; failure to
  write keeps `ready`; stale path unchanged. (New tests — count synced in
  README/AGENTS at implementation.)
- node: `guide.test.mjs` — new step order, `canAdvance('personalize')`,
  store defaults; i18n parity covers the new keys in 15 locales.

## Docs (same commit as code)

FRONTEND.md (guide steps, bridge list, Settings General, SummaryView note),
BACKEND.md (settings key, analysis publish/autosave paragraph),
ARCHITECTURE.md (analysis section sentence), README.md (feature line),
AGENTS.md (version line, test counts). Version: `feat:` bump
alpha.165 → alpha.166 at implementation.
