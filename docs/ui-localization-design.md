# UI Localization — English + Russian (design)

**Date:** 2026-07-19
**Status:** Approved (design)
**Affected:** frontend (Svelte), `gui/web_api.py`, `settings.py`, `config.py`, docs

## Goal

Make the app bilingual: **English** (default for new installs) and **Russian**
(kept for existing installs). Add an **Interface language** selector in Settings.
All user-visible strings move out of hardcoded literals into one translation
table owned by the frontend; the backend stops emitting Russian text and instead
emits locale-agnostic **message keys** + optional params.

## Decisions (from clarification)

- **Default language:** `en` for new installs; `ru` for users who already have a
  `settings.json` (detected in `settings.load()`).
- **Single source of truth:** the frontend `lib/i18n.js` dictionary. The backend
  never translates; it sends keys.
- **Interface language is separate** from the existing transcription `language`
  setting (`auto`/`ru`/`en` codes), which is untouched.

## 1. Settings model (`settings.py`)

- Add field `ui_language: str = "en"` to the `Settings` dataclass. Validation:
  must be in `{"en", "ru"}` (reuse a new `UI_LANGUAGES` constant in `config.py`).
- `load()`: after merging stored values, if the **file existed** but had no
  `ui_language` key → set `ui_language = "ru"` (existing user). If the file did
  not exist → keep default `"en"`. Track `file_existed` in `load()`.
- `set_ui_language` bridge method persists the value and is allowed even while
  configuration is "locked" (language change must not be blocked mid-recording).

## 2. Frontend i18n core (`frontend/src/lib/i18n.js`)

- `export const UI_LANGUAGES = [{ key: "en", label: "English" }, { key: "ru", label: "Русский" }]`.
- `messages = { en: {...}, ru: {...} }` — flat dotted keys.
- `export const locale = writable("en")`; initialized from `get_initial_state().ui_language`.
- `export function t(key, params)` — looks up `messages[locale][key]`, recursively
  falls back to `en` then to the key itself (so missing keys surface visibly, not blank).
  Interpolation: `{{name}}` replaced by `params.name`.
- `export function applyLocale(lang)` — sets `document.documentElement.lang = lang`.
- Pluralization: only Russian model-count strings currently need it; keep those
  few strings English-only-friendly or pass full phrases via params from backend
  (no full plural engine needed for v1).

### Key naming convention
`area.subkey` — e.g. `settings.title`, `settings.app`, `recorder.start`,
`recorder.pause`, `topbar.history`, `status.recording`, `status.saved`,
`warn.settingsLocked`, `error.noMic`, `error.wavSaveFailed`, `mode.call`,
`mode.room`, `engine.local`, `engine.groq`, `device.auto`.

## 3. Bridge contract changes (`gui/web_api.py`, documented in FRONTEND.md)

- `get_initial_state()`:
  - add `"ui_language": self.settings.ui_language`.
  - `mode`/`engine` become **keys** (`"call"`/`"room"`, `"local"`/`"groq"`)
    instead of Russian labels.
  - `mode_values`/`engine_values` become **key lists** (`["call","room"]`,
    `["local","groq"]`). Frontend maps key→label via `t("mode."+key)`.
  - device lists: change `mic_values`/`loopback_values` from `string[]` to
    `Array<{name: string, automatic: boolean}>`. Frontend composes display:
    automatic → `t("device.auto") + " " + name`, else `name`.
- `set_mode(value)` / `set_engine(value)` now accept the **key** directly
  (validate against `MODES`/`ENGINES` keys). `set_devices` matches devices by
  `name` (and `automatic` flag) instead of the composed label.
- **User-facing events** (`warn`, `error`, `status`, and any
  `transcription_error`/`analysis_error`/`question_error` text) change payload
  shape from a Russian `string` to `{"key": str, "params": dict}`.
  Frontend's `bridge.js` event handler translates these through `t()` before
  writing to the corresponding store. Dynamic exception text uses a generic key
  (e.g. `error.unexpected` with `params: { message: str(exc) }`).

### Untranslated by design
- Transcription `language` codes (`auto`/`ru`/`en`) — technical.
- OS device names and OpenRouter model names/IDs — come from the OS / API.

## 4. Backend message keys (`gui/web_api.py`)

Convert every user-facing `_put("warn"|"error"|"status", ...)` and the
`_stream_health`/`_warning_from_health` messages and device "Авто —" labels to
keys (+ params). Keep a module-level set of key constants or just inline
`{"key": "..."}` dicts. No Russian string literals remain in user-facing paths.
(`settings.validate()` messages: keep as-is — they are developer-facing logs,
not shown in the UI; optionally convert later.)

## 5. Settings dialog (`SettingsDialog.svelte`)

- Add an **Interface language** segmented control (English / Русский) in the
  "Приложение" (App) section, bound to `ui_language`; on change calls
  `set_ui_language` and updates store + `applyLocale`.
- Translate every existing Russian string literal via `t(...)`.

## 6. Frontend component translation

Replace all hardcoded Russian literals with `t(...)` (and computed strings via
the `t` import) across: `App.svelte`, `Recorder.svelte`, `Sidebar.svelte`,
`TopBar.svelte`, `TranscriptView.svelte`, `SummaryView.svelte`,
`QuestionsView.svelte`, `HistoryView.svelte`, `LivePanel.svelte`,
`RightSidebar.svelte`, `Toasts.svelte`, `RemapDialog.svelte`,
`MeetingWorkspace.svelte`, and `lib/store.js` defaults, `lib/recorder.js`,
`lib/meeting.js`, `lib/format.js` as needed.
- `store.js`: `liveActive`/`isRoom` logic switches from label `.includes("Комната")`
  to key comparison (`=== "room"`).
- Default store literals (status, mode labels) become keys/keys; the bridge
  fills real values from `get_initial_state`.

## 7. Tests

- `settings.load()`: new-install → `ui_language == "en"`; pre-existing file
  without key → `ui_language == "ru"`; explicit key honored.
- `set_ui_language` persists and is allowed while locked.
- `get_initial_state` returns keys for `mode`/`engine` and `ui_language`.
- User-facing events carry `{"key", "params"}` (no raw Russian).
- Frontend `t()` fallback behavior (missing key → key, locale fallback → en).

## 8. Docs & version

- **FRONTEND.md:** update "Bridge contract" (`get_initial_state` fields,
  `set_mode`/`set_engine`/`set_ui_language`, event payload shapes, device lists).
- **README.md:** note bilingual UI + Interface language setting.
- **AGENTS.md:** version note + test count if changed.
- **config.APP_VERSION:** bump one alpha prerelease step (e.g.
  `0.1.0-alpha.48` → `0.1.0-alpha.49`) per AGENTS.md versioning (user-facing
  change → prerelease increment).

## Risks / notes

- Large mechanical change (string substitution) across ~15 frontend files plus
  the bridge key refactor. Keep the bridge change minimal and well-isolated so
  frontend and backend land together atomically in one commit.
- `review.sh` flags code-without-doc changes; update FRONTEND.md in the same commit.
