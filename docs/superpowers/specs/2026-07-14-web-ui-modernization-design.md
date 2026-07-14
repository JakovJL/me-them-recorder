# Design: Modern Web UI for Me/Them Recorder

**Date:** 2026-07-14
**Status:** Approved (design review)
**Scope:** Replace the CustomTkinter GUI (`app.py`) with a modern web frontend
hosted in a `pywebview` window. Backend logic (capture, transcription,
diarization, output, settings, credentials) is preserved unchanged and exposed
to the frontend through a thin bridge.

## Goal

Make the app look and feel like a modern desktop product instead of a utility:
sidebar + content layout, light/dark themes (default dark), indigo accent,
bundled SVG icons, a volume-reactive record button, toast notifications, and a
clean transcript view — without altering any recording/transcription behavior.

## Decisions (from brainstorming)

| Topic | Choice |
|---|---|
| Technology | PyWebView + Vite + Svelte 5 (static build, no server) |
| Layout | Sidebar (settings/devices/keys) + content (recorder + transcript) |
| Themes | Both, default **dark** |
| Accent | Indigo `#6366f1` |
| Live feedback | Record button pulses with mic volume (RMS) |
| Icons | Bundled open-source SVG (Lucide); app logo supplied by user |
| Framework choice | Full SPA build (Approach 3) |

## Tech stack & build

- **Frontend:** Vite + Svelte 5, plain CSS with custom properties.
- **Shell:** `pywebview` window loads the built `dist/index.html`. In dev, the
  window points at the Vite dev server (`http://localhost:5173`) for HMR.
- **Icons:** Lucide SVG imported as Svelte components. App logo (`logo.svg`)
  provided by the user, placed in `frontend/src/assets/`.
- **New dependencies:**
  - Python: `pywebview` (uses built-in Edge WebView2 on Windows 11 — no extra
    runtime).
  - Node: `vite`, `svelte`, `@sveltejs/vite-plugin-svelte`.

## Project structure (new)

```
frontend/
  index.html
  package.json
  vite.config.js
  src/
    main.js
    App.svelte
    lib/
      bridge.js        # wraps pywebview.api + poll loop
      store.js         # Svelte stores: settings, status, transcript, devices, theme
    components/
      Sidebar.svelte        # logo, Mode/Engine/Model/Language, Devices, ApiKeys, ThemeToggle
      Recorder.svelte       # big record button + volume pulse + timer + state label
      Transcript.svelte     # me/them transcript view
      RemapDialog.svelte    # speaker me/them mapping
      Toasts.svelte         # transient notifications
    styles/
      theme.css             # CSS vars (light/dark), indigo accent
    assets/
      logo.svg              # supplied by user
```
`app.py` becomes a thin host: constructs the `pywebview.WebView`, registers a
Python `Api` class as `js_api`, runs the existing backend, and feeds events
through the poll bridge.

## Python ↔ JS bridge

Two directions, both thread-safe (recommended pywebview pattern):

- **JS → Python (user actions):** Svelte calls `await api.<method>(...)`:
  `getInitialState`, `setMode`, `setEngine`, `setModel`, `setLanguage`,
  `listDevices`, `setDevices`, `saveCredentials`, `startRecording`, `pause`,
  `stop`, `transcribeLast`, `saveOutputs`, `openFolder`, `remapSpeakers`,
  `setTheme`, `applyRemap`.
- **Python → JS (state/events):** JS runs `setInterval(~100ms)` calling
  `api.poll()`. Python drains its existing `queue.Queue` and returns a JSON
  list of events. Svelte applies them to stores. No `evaluate_js` from
  background threads → no threading hazards.
- Event types mirror today's queue: `status`, `timer`, `progress`, `level`,
  `done`, `error`, `devices`, `state`.
- `level` carries mic RMS (0–1) each tick, computed from
  `session.mic.stream.chunks[-1]` inside the existing poll tick — drives the
  button pulse. No new capture hooks required.

## Layout

- **Sidebar (~300px, left):**
  - App logo + name.
  - Mode (Звонок / Комната), Engine (Локально / Groq), Model, Language.
  - Collapsible **Devices**: microphone + system sound pickers.
  - Collapsible **API keys**: Groq / HF entries, show/hide, save.
  - Theme toggle (dark/light).
- **Content (right):**
  - Centered large **Record button** with volume pulse + `HH:MM:SS` timer +
    state label (ready / recording / paused).
  - Transcript card below: me/them colored lines, monospaced timestamps.
  - Action row: *Transcribe last*, *Save*, *Open folder*.
- Responsive: sidebar collapses to a top hamburger on narrow widths.

## Visual system

- CSS variables for both themes; default **dark**, accent **indigo `#6366f1`**
  with hover/active shades.
- Rounded cards (12px), soft shadows, system font stack, comfortable spacing.
- Toast notifications replace most `messagebox` info popups. **Destructive**
  actions (delete WAV, quit-while-recording) keep a confirm modal.
- All emoji replaced with real SVG icons.

## Flow mapping (backend unchanged)

Start/Stop/Pause, device restore, loopback compatibility warnings, credential
save/activate, transcription worker + generation token, Groq/HF readiness
probe, speaker remap, settings persistence on close — all stay in Python,
exposed via the `Api` class. The UI only renders their results.

## Dev & packaging

- `frontend/`: `npm install`, `npm run dev` (HMR) or `npm run build` → `dist/`.
- `app.py` loads `dist/index.html` (or the dev URL). A `build_frontend`
  step/script documented in README.
- PyInstaller: bundle `dist/` as data files; no network at runtime.

## Testing

- Keep the existing 54-test Python suite (backend untouched).
- Frontend: `npm run build` must succeed. Optional Playwright smoke test for
  the SPA.
- Bridge: unit-test `Api` methods against a mock `pywebview.api`.

## Assets needed from user

- **App logo:** square SVG, transparent background, legible on both dark and
  light themes. Drop into `frontend/src/assets/logo.svg` (or hand over the
  file and it will be inserted and compressed).
- Optional: favicon derived from the same logo.

## Risks

- pywebview relies on Edge WebView2; preinstalled on Windows 11, but the build
  machine must have it.
- Svelte 5 + pywebview poll cadence (~100ms) is sufficient for timer/level.
- This is a sizable rewrite of `app.py`'s GUI layer; the backend stays intact.

## Out of scope (YAGNI)

- Frameless/custom window chrome (OS title bar retained for now).
- Account sync, cloud storage, multiple recordings management UI.
- Localization beyond the existing Russian UI strings.
