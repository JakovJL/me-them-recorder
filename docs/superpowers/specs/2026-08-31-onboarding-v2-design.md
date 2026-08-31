# Onboarding v2: OS-language start, mic-first guide, jargon-free mode labels

**Date:** 2026-08-31
**Status:** Approved design, pending implementation
**Target version:** 0.1.0-alpha.157 (from 0.1.0-alpha.156)

## Problem

Two walls stop a first-time (non-technical) user before the app records a
single word:

1. **Forced English.** `settings.py` defaults `ui_language` to `"en"` and its
   migration forces `"en"` whenever the key is absent — the Windows display
   language is ignored. A Russian user opens the app and cannot read the
   setup that was built for them.
2. **The scenario step.** The first-run guide opens with a mandatory choice,
   "Where will you record?" — "Online calls" vs "In-room meetings — mic
   only". Room is a secondary, GPU-gated feature, yet it holds the only gate
   of the wizard's first screen. Picking it on a machine without an NVIDIA
   GPU shows an error *inside onboarding*: the guide punishes exploration.
   Confused users abandon setup.

Downstream audit of the whole pipeline (launch → guide → handoff → first
recording → post-stop) found the remaining steps clean. One jargon leak
survives outside the guide: the sidebar mode labels ("Room (diarization)",
"Online room (…, speaker split)") use NLP terms a normal person does not
know — exactly where the user lands after the guide.

## Decisions (approved by the user)

1. **Autodetect + guide selector.** Fresh installs follow the Windows UI
   language when we support it; a small native-language dropdown lives in
   the guide so a wrong guess is one click from the screen the user is on.
2. **Mic-first.** The scenario step is removed. The guide is
   mic check → transcription path. Recording mode stays `call` (the core
   product); Room remains a sidebar choice with its existing, adult
   component-handling. The GPU trap dies physically: the guide no longer
   calls `set_mode`.
3. **Mode labels lose the jargon** in the same batch, so the post-guide
   sidebar speaks human.

## Design

### 1. UI language autodetect (backend, `settings.py`)

In `load()`, where the `ui_language` migration currently forces `"en"` for
an absent key:

- **True fresh install** (`not file_existed` — `load()` already computes it
  at `settings.py:289`): detect the OS UI language and use it when we
  support it; otherwise `"en"`.
- **Existing file without the key** (upgraded user): keep the current
  forced-`"en"` rule unchanged — an upgrade must never switch the language
  under someone who has used the app for months.

Detection helper `detect_os_ui_language()`:

- Windows: `ctypes.windll.kernel32.GetUserDefaultUILanguage()` → LCID →
  `locale.windows_locale` (e.g. `0x0419` → `"ru_RU"`) → take the prefix
  before `"_"` → keep it if it is in `UI_LANGUAGES`, else `"en"`.
- Any failure (non-Windows, unexpected exception) → `"en"`. The helper is
  monkeypatchable; pytest never touches real Win32.

Stickiness: the detected value lives in `Settings.ui_language`, so the
first `_persist_settings()` writes it to disk like any explicit choice;
`set_ui_language` persists immediately. Autodetect runs only when the file
did not exist, so it can never override either.

### 2. Language selector in the guide (frontend, `FirstRunGuide.svelte`)

- A small dropdown in the top-right corner of the guide dialog, visible on
  every step (including the stuck card). Options come from the existing
  `UI_LANGUAGES` (native labels: "Русский", "English", …) — native names
  need no translations and add no i18n keys.
- The selected value is the live `$locale`.
- Changing it mirrors the existing Settings handler exactly:
  optimistic `settings.update`, `applyLocale(v)`, `call('set_ui_language',
  v)`. No new bridge methods, no duplicated logic.
- Tray strings stay in the language configured at launch (the tray is
  configured once in `init()`); the tray refreshes on the next launch —
  identical to today's Settings behavior. Not a regression, not in scope.

### 3. Mic-first guide

- `frontend/src/lib/guide.js`: `GUIDE_STEPS = ['mic', 'path']`; the
  `scenario` branch (and the `mode` argument) leave `canAdvance`.
  `micSeen`/`pathReady` semantics unchanged; a failed probe still lets the
  user pass the mic step (component-level skip via `micError`).
- `frontend/src/lib/store.js`: `guideState.step` defaults to `'mic'`; the
  `mode` field is removed from `guideState`.
- `FirstRunGuide.svelte`: the scenario branch, `pickScenario`, `roomError`,
  the `guide.roomBlocked` error UI, and the now-unused `PhoneCall`/`Users`
  icons are removed. The stuck-card gate moves from `step === 'scenario'`
  to `step === 'mic'`. The local-path plan call becomes
  `get_local_setup_plan('local', <current saved mode>)` — reading the
  mode from the settings store (fresh installs: `call`), so a Settings
  re-run by a room-mode user still sees the honest component list.
- `SettingsDialog.svelte` `runSetupAgain()` resets to `step: 'mic'` and no
  longer seeds `mode`.
- i18n: `guide.scenarioLead`, `guide.scenarioCall`, `guide.scenarioRoom`,
  `guide.roomBlocked` are removed from **all 15 locale tables**; the i18n
  parity test enforces the sweep.
- Backend: no changes. `first_run_offer` is variant-only; the sidebar keeps
  its existing room flow (needs_local_setup → Settings → Models) as the
  single room entry point.

### 4. Mode labels without jargon

Rewrite the English source strings; all 15 locales follow (normal
localization pass). Render sites (`Sidebar.svelte:253`,
`RightSidebar.svelte:150,295`) key off `$t('mode.<v>')` and update
automatically.

- `mode.call` — keep "Call (mic + system audio)"; already plain.
- `mode.room` — "In-person meeting — one mic records everyone, voices
  labeled" (no "diarization").
- `mode.online` — "Group call — mic + system audio, each speaker labeled"
  (no "speaker split").

Implementation checks the sidebar dropdown renders the longer strings
without overflow.

## Error handling

- Detection failure → `"en"` (try/except around the Win32 call).
- `set_ui_language` with an unsupported value is rejected by the existing
  backend validation; the frontend only offers `UI_LANGUAGES` keys.
- Guide flow errors are unchanged (mic probe failure is skippable; local
  path keeps its disclosure/progress/error UI).

## Testing

- pytest: `load()` autodetect — fresh file + patched detector (`ru`,
  unsupported, exception) → expected language; existing file without the
  key → `"en"` (upgrade path intact); explicit `set_ui_language` sticks.
- Node (`guide.test.mjs`): new two-step machine — defaults to `mic`,
  mic gate, path gate, step order, no scenario branch.
- i18n parity test covers the removed/rewritten keys across all locales.
- `cd frontend && npm run build` must pass (mandatory per AGENTS.md).

## Documentation (same commit)

`FRONTEND.md` (guide machine + selector), `BACKEND.md` (`ui_language`
autodetect rule), `README.md` (first-run description), AGENTS.md mention
sync where it describes the guide; version bump note. Test counts in
`README.md`/`AGENTS.md` updated if the suites change size.

## Out of scope

Runtime tray-language refresh; deeper `mode.online` rework; any change to
the post-guide pipeline (handoff, first record, post-stop) — audited and
clean.
