# FRONTEND.md — Web UI layer

Scope: `frontend/` (Vite + Svelte 5) and `gui/` (pywebview host + bridge).
The old CustomTkinter `app.py` GUI was replaced; `app.py` is now a thin entry
that calls `gui.host.run()`.

> ⚠️ **UI strings are Russian.** Keep user-facing labels, status messages, and
> dialogs in Russian when editing. Code identifiers and comments are English.

## Architecture

```
Python (gui/)                         Web (frontend/)
─────────────                         ────────────────
WebApi (js_api)  ── poll() events ──▶  bridge.js → Svelte stores
   │                                      │
   └── method calls ◀── api.<method>() ──┘  TopBar / Sidebar / Recorder / ...
```

- **`gui/web_api.py`** — a `pywebview` `js_api` object. It ports the former
  `App` GUI logic (device pickers, recording, transcription worker, generation
  token, credentials, remap, settings persistence). No tkinter. State/events
  are pushed onto `self._events` (a `queue.Queue`).
- **`gui/host.py`** — builds the `pywebview` window (frameless, custom title
  bar), loads `frontend/dist/` (or the Vite dev server when `ME_THEM_DEV=1`),
  registers `WebApi`, and wires `window.events.closed → api.prepare_close`.

### Layout

```
TopBar                                          (title + window controls: drag/min/close)
┌──────────┬────────────────────────┬──────────┐
│ Sidebar  │  content               │ Right    │
│          │   ├─ Recorder (view)   │ Sidebar  │
│          │   └─ Transcript (view) │          │
└──────────┴────────────────────────┴──────────┘
SettingsDialog (modal overlay, opened from Sidebar)
```

`App.svelte` mounts `TopBar` + a flex `layout` (`Sidebar` + `content` +
`RightSidebar`) + `SettingsDialog`. The `view` store toggles `content` between
`Recorder` and `Transcript`.

### Bridge contract

Two directions, both thread-safe:

- **JS → Python (user actions):** Svelte calls `await api.<method>(...)`.
  Methods: `get_initial_state`, `poll`, `set_mode`, `set_engine`, `set_model`,
  `set_language`, `set_theme`, `set_delete_wav`, `list_devices`, `set_devices`,
  `save_credentials`, `verify_credentials`, `get_credentials`,
  `delete_credential`, `start_recording`, `pause_recording`, `stop_recording`,
  `transcribe_last`, `save_outputs`, `open_folder`, `copy_transcript`,
  `remap_speakers`, `minimize_window`, `close_window`.
- **Python → JS (state/events):** `bridge.js` polls `api.poll()` on a ~120 ms
  timer, which drains the queue and returns a list of
  `{"kind": ..., "payload": ...}`. Events: `status`, `timer`, `level`, `state`,
  `progress`, `warn`, `error`, `has_last`, `last_label`, `theme`, `settings`,
  `done`. The frontend applies them to Svelte stores (`frontend/src/lib/store.js`).
  No `evaluate_js` from background threads → no threading hazards.

The `level` event carries mic RMS (0–1), computed in `WebApi._run_clock` from
`session.mic.stream.chunks[-1]`; it drives the record-button level ring.

## `frontend/` structure

- `src/App.svelte` — layout: `TopBar` + `Sidebar` + `content` (`Recorder` /
  `Transcript`, toggled by the `view` store) + `RightSidebar` + `SettingsDialog`.
- `src/lib/bridge.js` — wraps `window.pywebview.api`, poll loop, toast helper.
- `src/lib/store.js` — writable Svelte stores (`settings`, `status`,
  `transcript`, `level`, `recState`, `view`, `settingsOpen`, …).
- `src/lib/recorder.js` — recording-control wrappers (`start` / `stop` /
  `pause` / `transcribe` / `save`) + the wall-clock `timer` store and ticker.
- `src/lib/format.js` — small formatting helpers.
- `src/components/TopBar.svelte` — frameless title bar: app title/version,
  native window drag, minimize & close buttons.
- `src/components/Sidebar.svelte` — app logo + buttons to open Settings.
- `src/components/Recorder.svelte` — concentric record button (level ring +
  pulse rings), timer, busy indicator, "Новая запись".
- `src/components/RightSidebar.svelte` — mode/engine/model/language pickers,
  device selectors, transcribe/save/open actions.
- `src/components/Transcript.svelte` — me/them transcript view, copy to
  clipboard.
- `src/components/SettingsDialog.svelte` — modal: API-key CRUD with per-key
  verification status (Groq + HF), theme toggle, delete-WAV option.
- `src/components/RemapDialog.svelte` — speaker me/them mapping (Room mode).
- `src/components/Toasts.svelte` — transient notifications.
- `src/styles/theme.css` — CSS variables for light/dark themes, indigo accent.
- `src/assets/logo.svg` — app logo (provided).

## Theming

- Default theme is **dark**; toggle in the sidebar switches `data-theme` on
  `<html>` and calls `api.set_theme`. All colors are CSS variables in
  `theme.css`. Accent is indigo `#6366f1`.

## Build & run

```bash
cd frontend && npm install && npm run build   # → dist/
ME_THEM_DEV=1 python app.py                    # dev: loads Vite dev server
python app.py                                  # prod: loads dist/index.html
```

## Notes / constraints

- The wall-clock timer is a local frontend ticker (`recorder.js`); the `level`
  event drives the SVG level ring around the record button, and the `recording`
  state triggers the expanding pulse rings.
- Settings opens with **empty** key fields by design — the stored key is kept
  (shown as a masked hint) and only revealed into the field on eye-click. Both
  "Save" and "Verify" resolve an empty field to the stored token.
- Destructive actions (delete WAV, delete key, quit-while-recording) act
  immediately; other notices are toasts.
- No network at runtime (except the Groq/HF verify calls from Settings); the
  logo SVG is bundled by Vite.
