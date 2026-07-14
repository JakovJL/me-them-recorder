# FRONTEND.md — GUI layer

Scope: `app.py`, `settings.py`, `credentials.py`, and the GUI-facing parts of
`config.py`.

> ⚠️ **UI strings are Russian.** Keep user-facing labels, status messages, and
> dialogs in Russian when editing. Code identifiers and comments are English.

## `app.py`

A single `App` class (CustomTkinter). Constructed in `main()` with a `Settings`
object, then `.run()` starts `root.mainloop()`.

### Responsibilities
- Device pickers (mic + loopback) and mode / engine / model option menus.
- Live timer (`_tick_timer`, `POLL_MS=200`), status label, transcript box.
- Buttons: Start / Stop / Pause, "Transcribe last recording", "Save transcript",
  "Open folder".
- Credentials entry + "Save keys" (writes the git-ignored `.env`).
- Speaker remap dialog for Room mode.

### Background worker + event queue (the tricky part)
- `_start_transcription(wavs, stem, mode_key)` kicks off a daemon thread.
- The worker posts events onto `self._events` (`queue.Queue`); `_drain_events`
  consumes them on the main thread via `root.after`.
- **Generation token** (`self._gen`): bumped inside `_gen_lock` before clearing
  the queue and starting the worker. The worker's `put()` checks it, so a new
  run supersedes an old one cleanly (the old worker becomes a zombie whose
  posts are dropped).
- Tk variables are snapshotted on the main thread before the worker starts.
- The worker probes cloud readiness (`transcribe/fallback.probe_cloud`) *inside*
  the thread so a slow TCP connect can't freeze the UI.

### Settings persistence
- `settings.py` loads/saves `settings.json` (`Settings` dataclass: mode, engine,
  models, language, autotranscribe, delete_wav, last devices).
- On close (`_on_close`), GUI state is synced back into `Settings` and saved.
- `credentials.py` manages API tokens (`GROQ_API_KEY`, `HF_TOKEN`) in `.env`
  via `load_tokens` / `save_tokens` / `activate_tokens`. `.env` is git-ignored.

### Speaker remap dialog (`_show_remap_dialog`)
- Operates on a **RAW copy** of segments (`_last_segments_raw`), never on the
  already-assigned me/them values.
- Applies `diarize/assign.apply_mapping` so re-editing stays idempotent.
- Offered only in Room mode with ≥2 distinct speakers.

## `config.py` (GUI-facing)
- `ENGINES`, `MODES` metadata drive the option menus.
- `SUPPORTED_LANGUAGES = ("auto", "ru", "en")`, model lists, sample rates, Groq
  chunking constants. No runtime logic — values only.
