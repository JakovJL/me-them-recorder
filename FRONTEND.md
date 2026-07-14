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
   └── method calls ◀── api.<method>() ──┘  Sidebar / Recorder / etc.
```

- **`gui/web_api.py`** — a `pywebview` `js_api` object. It ports the former
  `App` GUI logic (device pickers, recording, transcription worker, generation
  token, credentials, remap, settings persistence). No tkinter. State/events
  are pushed onto `self._events` (a `queue.Queue`).
- **`gui/host.py`** — builds the `pywebview` window, loads `frontend/dist/`
  (or the Vite dev server when `ME_THEM_DEV=1`), registers `WebApi`, and wires
  `window.events.closed → api.prepare_close`.

### Bridge contract

Two directions, both thread-safe:

- **JS → Python (user actions):** Svelte calls `await api.<method>(...)`.
  Methods: `get_initial_state`, `poll`, `set_mode`, `set_engine`, `set_model`,
  `set_language`, `set_theme`, `list_devices`, `set_devices`, `save_credentials`,
  `start_recording`, `pause_recording`, `stop_recording`, `transcribe_last`,
  `save_outputs`, `open_folder`, `remap_speakers`.
- **Python → JS (state/events):** `bridge.js` runs `setInterval(~120ms)` calling
  `api.poll()`, which drains the queue and returns a list of
  `{"kind": ..., "payload": ...}`. Events: `status`, `timer`, `level`, `state`,
  `progress`, `warn`, `error`, `has_last`, `last_label`, `theme`, `done`. The
  frontend applies them to Svelte stores (`frontend/src/lib/store.js`). No
  `evaluate_js` from background threads → no threading hazards.

The `level` event carries mic RMS (0–1), computed in `WebApi._run_clock` from
`session.mic.stream.chunks[-1]`; it drives the record-button pulse.

## `frontend/` structure

- `src/App.svelte` — layout: `Sidebar` + content (`Recorder`, `Transcript`) + `Toasts`.
- `src/lib/bridge.js` — wraps `window.pywebview.api`, poll loop, toasts.
- `src/lib/store.js` — writable Svelte stores.
- `src/components/Sidebar.svelte` — mode/engine/model/language, devices, API keys,
  theme toggle, app logo.
- `src/components/Recorder.svelte` — record button (volume pulse), timer, controls,
  transcribe/save/open actions.
- `src/components/Transcript.svelte` — me/them transcript view.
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

- The record-button pulse uses a local frontend ticker for the wall-clock timer;
  the `level` event drives the pulse scale.
- Destructive actions (delete WAV, quit-while-recording) keep a confirm modal;
  other notices are toasts.
- No network at runtime; the logo SVG is bundled by Vite.
