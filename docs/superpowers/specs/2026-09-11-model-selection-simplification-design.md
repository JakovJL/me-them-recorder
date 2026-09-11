# Model selection simplification (Type → Model, one responsibility per engine)

**Date:** 2026-09-11
**Status:** Approved design (brainstorming complete, user green light 2026-09-11)
**Target version:** `0.1.0-alpha.196` (prerelease counter bump)

## Idea

Replace the sidebar's separate Engine + Model pair with one clear flow:
choose a **type** (Local / Cloud), then choose a **model**. The chosen model
determines the engine — Whisper size → `local`, Nemotron quant → `nemotron`,
Groq model → `groq` — and each engine has exactly one responsibility for live
transcription:

| Model | Live transcription | Method |
|---|---|---|
| Whisper (`local`) | Off / Periodic chunks | `chunked` only |
| Groq (`groq`) | Off / Periodic chunks | `chunked` only |
| Nemotron (`nemotron`) | Always on | `streaming` only, no control |

The model dropdown shows capability icons per option: a download arrow for a
model that is not on disk (it disappears once downloaded; a spinner with
percent replaces it while a download runs) and a language badge for a model
that supports exactly one language. Improve transcript can use any downloaded
model — including Nemotron quants, which re-run the existing offline replay —
or Groq. Settings stops duplicating the sidebar's live controls.

## Decisions (approved in brainstorming)

1. **Type → one model list.** `Локально` lists WhisperX sizes (group
   `WhisperX`) and Nemotron quants (group `Nemotron · стриминг`); `Облако`
   lists Groq models. No separate Engine dropdown, no separate live streaming
   model picker. The atomic bridge method `set_engine(engine, model)` already
   exists (used by the first-run guide) and becomes the single selection call
   — no new public API is added.
2. **`local_engine` memory key.** Switching to Cloud overwrites `engine` with
   `groq`, so a tiny persisted key `local_engine` (`local` | `nemotron`,
   default `local`) remembers which local engine the Type toggle restores.
3. **Icons are data-driven.** The dropdown option gains `icon` (download
   state) and `badge` (single-language code). Language metadata: Nemotron
   quants already expose `languages`; `ModelInfo` gains the same field for
   Whisper; Groq entries stay multilingual (`None` = all languages). The badge
   appears only when a model declares exactly one language — the mechanism is
   ready for future English-only models, no current model shows it.
4. **One responsibility per engine, enforced in the backend.**
   `settings.json` load/merge normalizes: `engine ∈ {local, groq}` +
   `method == "streaming"` → `chunked` (live stays on); `engine == "nemotron"`
   → `live_transcription = true`, `method = "streaming"`; `local_engine` stays
   in sync with the active local engine. The bridge setters enforce the same
   rules (details below).
5. **Silent migration.** The user is the only user; no dialog. A stored
   `local + streaming` combination simply loads as `local + chunked`.
6. **Improve includes Nemotron quants.** The Improve picker offers downloaded
   Whisper sizes + downloaded Nemotron quants + Groq (when a key exists).
   Nemotron runs the existing offline replay (`transcribe/offline.py`), never
   a second ASR implementation. The default choice is the current effective
   model.
7. **Honest Nemotron Improve limits, shown in the dialog.** The offline path
   has no glossary: glossary radios are disabled when a Nemotron choice is
   selected, with a note to pick Whisper/Groq for terminology. It cannot
   diarize: for Call/Online the split survives because tracks are separate
   (mic = `me`, loopback = `them`); for Room the single mixed track would lose
   speaker identities, so the separation checkbox is disabled with an explicit
   warning and the backend refuses a forced split with the existing
   `error.nemotronNoDiarization`.
8. **Post-Stop setting is kept.** `ask` / `auto_improve` / `keep_quick` keep
   their semantics; with the new constraints `auto` resolves as before
   (`nemotron_final` for Nemotron, `ask` otherwise — streaming no longer
   exists outside Nemotron).
9. **Settings is management, sidebar is choice.** Settings → Models keeps
   download/delete/status and loses every “Activate” button. Settings →
   Transcription keeps speakers, glossary/templates, chunk interval, and the
   post-Stop policy; the live master toggle, method radios, and streaming
   model dropdown are removed (they duplicated the sidebar).

## Design (settled against the code)

### 1. Backend settings and rules (`settings.py`, `config.py`, `gui/web_api.py`)

- `settings.py`: new `local_engine: str = "local"` field, validated against
  `("local", "nemotron")` (invalid/missing → `local`). Merge/validate
  normalizes the live-method coupling and keeps `local_engine` equal to the
  active engine whenever `engine ∈ {local, nemotron}`.
- `gui/web_api.set_engine(value, model)`:
  - persist `local_engine = key` when `key ∈ {local, nemotron}`;
  - `key == "nemotron"` → force `live_transcription = true` **and**
    `live_transcription_method = "streaming"` (today it only flips the method
    when live is already on);
  - `key ∈ {local, groq}` → coerce `streaming` → `chunked`, keep live on;
  - extend the returned payload / `settings` events with `local_engine`,
    `live_transcription`, `live_transcription_method` so the Type segment and
    the Live control sync without guessing.
- `set_live_transcription(value)` on `engine == "nemotron"`: no-op returning
  the current effective values (defense in depth; the UI no longer offers the
  control). On other engines: `true` keeps/coerces `chunked`, `false` turns
  live off.
- `set_live_transcription_method(value)`: `streaming` requested on
  `local`/`groq` returns `{ok: false, error: _msg("error.streamingNotSupported")}`
  (new i18n key, all 15 locales); on `nemotron` it returns the effective
  `streaming` value.
- `get_initial_state()` adds `groq_model_values` (for the Cloud model list)
  and `local_engine`, and keeps `model` / `model_values` semantics unchanged
  for compatibility.
- `resolve_post_stop_action`: unchanged (the new constraints only shrink its
  input space).
- `improve_transcript(glossary_mode, template_name, with_diarization,
  engine=None, model=None)`: `engine="nemotron"` is accepted; it routes to
  the existing `transcribe/offline.py:decode_recording` worker with the
  selected quant, writing `quality="improved"`, `method="offline"`.
  `with_diarization=True` on this engine returns
  `error.nemotronNoDiarization`. Glossary parameters are ignored on this path
  (the UI disables them). Other overrides behave as today.

### 2. Model metadata (`model_manager.py`, `live_model_manager.py`)

- `ModelInfo` gains `languages: tuple[str, ...] | None = None` (`None` = all
  languages); the Whisper catalog entries stay `None`. `scan_models`'s
  per-model state serializes it (list or `None`).
- `live_model_manager.snapshot()` already exposes `languages` per quant — no
  change.
- Groq models have no per-model metadata yet; the frontend treats a missing
  `languages` value as multilingual. No data path is invented for a
  single-language cloud model until one exists.

### 3. Frontend

- **`Dropdown.svelte`**: options accept `icon` (`'download'` | `'spinner'`),
  `badge` (short string), and `percent` (optional). Rendered in the list rows
  and in the trigger's selected label. Existing string/`{value,label}`
  options and option groups keep working unchanged.
- **`lib/local-models.js`** (pure helpers, Node-testable):
  - new `transcriptionModelOptions(type, whisperModels, liveModels,
    groqModelValues, downloadState)` → grouped options with
    `{value, label, downloaded, downloading, percent, languageBadge, engine}`
    where `engine` is derived from the family (`whisper-*` → `local`,
    live catalog id → `nemotron`, Groq id → `groq`);
  - `modelDownloadRelevant` gains the quant rule: a live-catalog download or
    prewarm matters only when `engine === 'nemotron'`;
  - `selectWhisperModel` generalizes to `selectTranscriptionModel(option)`:
    missing Whisper → existing confirm + `download_model`; missing quant →
    confirm (name/size) + `download_live_model`; a missing Live Runtime keeps
    routing through the existing `needs_local_setup` / LocalSetupDialog plan;
    cancel/failure restores the previous selection and shows the localized
    error. The Model change handler calls `set_engine(option.engine, value)`
    atomically and then applies the coerced `settings` events;
  - `improveOptions(models, liveModels, hasGroqKey)` adds downloaded quants
    (`engine: 'nemotron'`, `model: quant id`); `defaultImproveChoice` returns
    the current quant for `engine === 'nemotron'`.
- **`Sidebar.svelte`**:
  - `Тип` segmented control replaces the Engine dropdown; value derived from
    `engine` (`groq` → Cloud, else Local); switching calls
    `set_engine(local_engine)` / `set_engine('groq')` with the existing
    `needs_local_setup`/error handling;
  - the Model dropdown is the grouped unified list with icons/badges;
  - the Live module: Whisper/Groq show `Выкл | Чанки`; Nemotron shows a static
    “streaming always on” note and no control; the Live Runtime inline install
    row stays (the GGUF is downloaded from the model selector).
- **`ImproveTranscriptDialog.svelte`**: accepts quant choices; when the
  selected choice is Nemotron, glossary radios are disabled (note) and
  separation is unchecked/disabled with the Room warning.
- **i18n**: one new backend key (`error.streamingNotSupported`) plus the
  sidebar/settings label keys, each added to all 15 locales (the shared
  feature block pattern keeps cross-locale contracts reviewable).

### 4. Settings (`SettingsDialog.svelte`)

- Models section: remove the Activate buttons for live quants and Whisper
  sizes; download/delete/runtime cards unchanged.
- Transcription section: remove the live master toggle, method radios, and
  streaming-model dropdown; keep the explanatory line, chunk interval
  (with a “does not apply to Nemotron” hint), and the post-Stop policy.
- First-run guide and setup dialogs are unchanged: `set_engine(engine, model)`
  already fits the new rules.

### 5. Error handling and edge cases

- Missing local model on selection → name/size-aware confirmation, explicit
  download, previous selection preserved on cancel/failure.
- Nemotron with missing Live Runtime → existing combined setup plan dialog.
- Model selector locks while a download/prewarm is relevant to the selected
  flow (updated `modelDownloadRelevant`).
- Room + Nemotron: live controls unavailable (existing behavior), fallback
  banner on record, `error.nemotronNoDiarization` for a forced Improve split.
- Offline replay failure during Improve → existing contract: quick transcript
  stays usable, source audio retained, localized error.
- `settings` events carry the normalized live values so the UI never shows a
  combination the backend refuses.

## Testing

- **pytest**: settings normalization (`local + streaming → chunked`,
  `nemotron → live on + streaming`, `local_engine` default/invalid);
  `set_engine` coupling, `local_engine` persistence and event payload;
  `set_live_transcription_method("streaming")` refusal on local/groq and
  no-op on nemotron; `improve_transcript` with `engine="nemotron"` (mocked
  `offline.decode_recording`) and its `with_diarization` refusal;
  `languages` in the Whisper `models_state`; `groq_model_values` +
  `local_engine` in initial state.
- **Node**: unified option builder (groups, engine derivation, download/
  language icon fields), `modelDownloadRelevant` quant rule,
  `improveOptions` including quants, `defaultImproveChoice` for Nemotron,
  i18n parity across the 15 locales (existing test catches missing keys).
- **Build**: `cd frontend && npm run build` with zero errors after any
  `frontend/` change.

## Out of scope (this batch)

- Publishing new runtime/model assets; no runtime protocol change.
- A single-language model catalog (only the metadata mechanism and badge).
- Cloud providers beyond Groq for transcription/Improve.
- Changes to the recording pipeline, diarization, or analysis providers.

## Documentation and versioning (execution reminders)

- User-facing change → `0.1.0-alpha.195` → `0.1.0-alpha.196`; sync
  `config.APP_VERSION`, README “Current release”, and the AGENTS.md note in
  the same commit.
- Same-commit doc updates: ARCHITECTURE (model-selector rules, live-modes
  table, Improve), FRONTEND (Sidebar/Dropdown/Settings/Improve, initial-state
  additions), BACKEND (settings normalization, improve override, `languages`),
  README (feature description, test counts if changed), AGENTS (feature
  paragraph, test counts if changed).
