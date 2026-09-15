# Glossary templates — design

Status: implemented in `v0.1.0-alpha.126`.
Scope: implementation rationale and detailed behavior; the runtime contracts are
also summarized in `BACKEND.md`, `FRONTEND.md`, and `ARCHITECTURE.md`.

## 1. Overview

Previously a glossary term was a plain string that only reached the
transcription engine as a prompt hint (`initial_prompt` built by
`_glossary_prompt()` → `transcribe/glossary.build_glossary_prompt`).

This feature adds **named glossary templates**:

1. **Create, view, edit, and delete** templates (a template is a named,
   ordered list of terms).
2. **Apply before transcription** — seed the per-meeting glossary from a
   template so the next recording / import / batch uses those terms.
3. **Apply after transcription** — deterministically rewrite an existing
   transcript so every occurrence of a term's variants is spelled with its
   canonical form, without re-running the engine.
4. **Re-transcribe** a saved meeting with a template when the source
   audio still exists in `recordings/`.

### Goals

- Reusable, named term sets that survive restarts and can be shared by
  copy/paste (single JSON file).
- A term carries **canonical spelling + variants**: variants feed the engine
  prompt *and* drive a deterministic post pass. One data model serves both
  "help the engine hear it" and "fix what it wrote".
- Full backward compatibility: plain-string terms keep working; existing
  `settings.json` glossaries are untouched; the on-disk format collapses to
  plain strings whenever a term has no variants.
- Zero changes to the transcription pipeline itself for the "apply before"
  case: a template is materialized into the already-existing per-meeting
  glossary list, so recording, single import, batch import, live
  transcription, and retry (`transcribe_last`) all pick it up for free.

### Non-goals (v1)

- Templates as full transcription presets (engine + model + language +
  diarization + glossary). Natural follow-up, explicitly out of scope here.
- Fuzzy / approximate matching in the post pass (only exact whole-word,
  case-insensitive matches are rewritten).
- Applying a template **during** a live recording (the per-meeting chips are
  frozen at Stop; editing mid-call already applies to the final pass via the
  existing `meeting_context` flow, so a mid-call template switch would need
  new semantics — deferred).
- Server-side template sharing or cloud sync.

## 2. Data model

### 2.1 Template

```
Template = {
    "name":  str,        # unique key (casefold), trimmed, 1..64 chars
    "terms": [Entry],    # ordered, ≤ MAX_TERMS (250)
}
```

- Names are unique by `casefold`. Saving under an existing name replaces that
  template (same semantics as settings keys).
- Insertion order is preserved and is the display order in the UI and the
  order terms appear in the prompt.

### 2.2 Entry — canonical term + variants

An entry is **either** a plain string (legacy form) **or** an object with a
canonical term and optional variants:

```
Entry = str                          # legacy: { "term": <str>, "variants": [] }
Entry = { "term": str, "variants": [str, ...] }
```

| Field      | Rule |
|---|---|
| `term`     | Required. Trimmed, inner whitespace collapsed, `≤ MAX_TERM_CHARS` (80). This is the spelling the user wants in the transcript. |
| `variants` | Optional list. Each entry normalized like `term`. Deduplicated by `casefold`. A variant equal (casefold) to `term` is dropped. Capped at `MAX_VARIANTS` (8) per entry. |

In Python, entries normalize to a small frozen dataclass in
`transcribe/glossary.py`:

```python
@dataclass(frozen=True)
class TemplateEntry:
    term: str
    variants: tuple[str, ...] = ()
```

### 2.3 Serialization rule

- Entry with no variants → stored as a plain string (`"митап"`).
- Entry with variants → stored as an object (`{"term": "митап", "variants": ["митинг"]}`).

A template that never uses variants therefore round-trips byte-for-byte as the
exact flat list the current glossary uses — the file stays readable and any
consumer that understands the old format keeps working.

### 2.4 Limits

| Constant | Value | Notes |
|---|---|---|
| `MAX_TERMS` | 250 | Per template (reuse existing `transcribe/glossary.MAX_TERMS`); the flattened union with global + meeting lists is capped at the same bound when `entries_to_terms` builds the prompt. |
| `MAX_TERM_CHARS` | 80 | Per term and per variant (existing constant). |
| `MAX_VARIANTS` | 8 | New, per entry; keeps templates predictable and the prompt bounded. |
| `MAX_PROMPT_CHARS` | 1024 | Unchanged; `build_glossary_prompt` truncates as it does today. |
| Template name | 1..64 chars | Trimmed; unique by casefold. |
| Template count | unbounded | The manager list scrolls; can be capped later if needed. |

## 3. Storage — `templates.json`

A **separate store file**, not a new `settings.json` field.

- Path: `DATA_DIR / "templates.json"` (same writable directory as
  `SETTINGS_FILE`; see `storage.writable_paths()`).
- Frozen builds also embed `RESOURCE_DIR / "templates.json"` as a starter
  fallback. It is used only while the writable store is absent; an existing
  writable file, including an empty one, is authoritative.
- `DATA_DIR / "templates.local.json"` is a separate optional private overlay.
  Same-named local entries win in the effective list, while CRUD writes back to
  the owning shared/local store so private data cannot leak into the shared file.
- New module `templates.py` (top-level, mirroring `settings.py`):
  - `load_templates(path=TEMPLATES_FILE) -> dict` — missing or corrupt file
    yields an empty store, never raises (same contract as `settings.load`).
  - `load_templates_with_fallback(path, fallback_path) -> dict` — uses the
    bundled starter only when the writable path is absent.
  - `save_templates(store, path) -> None` — atomic tmp+replace like
    `settings.save`; raises on failure so the API boundary can surface it.
  - `validate_store(store) -> list[str]` — problems list, like
    `Settings.validate` (duplicate names, non-list terms, oversized values).
  - `normalize_store(raw)` / `empty_store()` — sanitize any loaded value into
    the canonical store shape (first occurrence wins for duplicate names).
  - `serialize_entries(entries)` — collapse rule from §2.3 (plain string when
    no variants, object otherwise).
  - `find_template` / `upsert_template` / `delete_template` — pure store
    mutations the API layer builds on; names match casefold, upsert replaces
    in place (keeping position) and raises `ValueError` on an empty name.
- `config.py` defines `TEMPLATES_FILE`, `BUNDLED_TEMPLATES_FILE`, and
  `LOCAL_TEMPLATES_FILE` for those three roles.

```json
{
  "version": 1,
  "templates": [
    {
      "name": "Acme kickoff",
      "terms": [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг", "mitap"]},
        "Anketa"
      ]
    }
  ]
}
```

### Why not a `settings.json` field

- `settings.json` is rewritten on every preference change
  (`_persist_settings`) and re-validated wholesale; templates are a separate,
  potentially large, independently changing artifact (many templates × 250
  terms). Mixing them couples unrelated writes.
- A standalone file is trivially shareable/backupable (the user asked for
  copy/paste-able templates) and can gain import/export without a settings
  migration.
- Load-time merge in `settings.load` stays simple; no new migration keys.

Tradeoff: two files to back up. `DATA_DIR` is already the single writable
location, so backup tooling sees both.

## 4. Compatibility with flat lists

The glossaries themselves (`settings.glossary`, `_meeting_glossary`) now use
the **same structured entry shape as templates** — plain strings or
`{term, variants}` objects, collapsed to plain strings when an entry has no
variants (the `serialize_entries` rule). Applying a template seeds the
meeting glossary with the structured entries instead of the flattened list,
so variants survive apply → panel edits → transcription and stay visible and
editable in the UI (`GlossaryEditor`). Flattening happens only at the
prompt boundary: `build_glossary_prompt` runs `entries_to_terms` over both
lists, so `_glossary_prompt()` and the pipeline are unchanged. Old
plain-string glossaries load unchanged (a string is a valid entry), and
`settings.validate` accepts both shapes, dropping malformed entries on load
(mirroring `templates.validate_store`).

New pure helpers in `transcribe/glossary.py`:

| Function | Purpose |
|---|---|
| `normalize_entries(entries) -> list[TemplateEntry]` | Normalize a mixed list of strings/objects (trim, collapse, dedup casefold, bounds). |
| `entries_to_terms(entries) -> list[str]` | Flatten canonical + variants into the plain term list used by prompts and chips. |
| `apply_entries(segments, entries) -> (list[Segment], dict[str, int])` | Post pass (see §6). |

Backward-compatibility matrix:

| Input | Behavior |
|---|---|
| Plain string `"Acme Corp"` | Canonical term, `variants=()`; stored as a string. |
| `{"term": "митап", "variants": ["митинг"]}` | Canonical + one variant; stored as an object. |
| Existing `settings.json` global glossary | Plain strings load unchanged; new structured entries are accepted. |
| Missing writable `templates.json` | Load the bundled starter store. |
| Corrupt writable `templates.json` | Empty store, no fallback and no raise; the explicit user file remains authoritative. |
| Term duplicated across template / global / meeting lists | Deduped at prompt build by `normalize_terms`; no special handling. |
| Duplicate template names on load | First occurrence wins, warning logged (defensive; the API prevents it). |

## 5. Apply before transcription (prompt side)

The pipeline needs **no changes**. "Apply a template" materializes it into the
per-meeting glossary, which every transcription entry point already reads via
`_glossary_prompt()`:

- Recording / retry: `_start_transcription` (web_api.py:3812)
- Single import: `transcribe_imported_file` (web_api.py:3230)
- Batch import: `_transcribe_imported_audio` (web_api.py:3663)
- Live: `_run_live` → `default_params(..., self._glossary_prompt())`

Semantics:

- `apply_glossary_template(name)` normalizes and serializes the template entries
  and replaces `_meeting_glossary` with that structured list, so the chips on the Recorder screen show
  exactly what will be sent to the engine — visible, editable, no hidden
  "active template" state.
- The same call records the applied template ephemerally as
  `_meeting_template = {"name": ..., "entries": [...]}`. This is the
  context used by the current workspace. It is cleared together with
  `_meeting_glossary` on meeting
  transition (`meeting_context`), exactly like the other ephemeral fields.
- Deleting a template never breaks a meeting: applied terms live in the
  per-meeting list as copies.

## 6. Apply after transcription (post pass)

### 6.1 Matching rules — `apply_entries`

Pure, deterministic, offline, engine-free. For each entry, for each candidate
(canonical term + variants), replace every match in segment text:

- **Case-insensitive** matching (`casefold`).
- **Whole-word, Unicode-safe boundaries** (`\b` on `str` handles Cyrillic and
  Latin): `митап` matches `митап` but not `митапы` / `митапом`. To catch
  inflected forms the user adds them as variants.
- **Multi-word terms** are supported (`"Acme Corp"`).
- Replacement uses the **canonical term**; the matched text's **first-letter
  case is preserved** (smart casing): `Митап` → `Митап`, `митап` → `митап`,
  `acme corp` → `Acme Corp`. All-caps `ACME CORP` → `Acme Corp` (first word
  smart-cased, rest canonical). Rule is documented and unit-tested.
- Empty template / no matches → no-op.

Returns `(segments, stats)` where `stats = {term: count}`, counting only
occurrences that actually change the text — a term already spelled canonically
is a no-op, so "applied" always means real edits — letting the UI show
"12 replacements: митинг → митап" and confirm before committing.

### 6.2 Workspace integration

- Works on the current in-memory segments (`_last_segments`), including a
  loaded saved meeting.
- Post-apply is **not auto-saved**: it marks the transcript dirty
  (`transcriptSaveState → idle`, mirroring how a fresh transcription
  invalidates saved state) so the user explicitly saves; `auto_save_transcript`
  does not fire for post-apply.
- **Undo (one level)**: the backend snapshots the pre-apply segments
  (`_template_apply_undo`) before rewriting, and `undo_template_apply()`
  restores them and emits the same `done` event — so the workspace *and* the
  save flow (which writes `_last_segments`) reflect the original text again.
  The snapshot is cleared on any fresh transcription or loaded meeting, so a
  stale undo is a harmless no-op (`{undone: false}`), never a corruption. One
  level is enough because the pass is deterministic and re-applicable.
- Template provenance is intentionally ephemeral and is not added to the saved
  meeting schema. Apply-after and re-transcribe always take an explicit template
  name, so reopening a meeting remains compatible with existing `.meta.json`.
- A committed rewrite bumps `_content_gen`, clears analysis and Q&A, and marks
  the transcript text dirty. Undo restores the pre-apply analysis snapshot; once
  rewritten text is saved, stale analysis/summary/export sidecars are removed.

## 7. API surface

All methods are public methods on `WebApi` (pywebview exposes them
automatically) plus stubs in the Vite dev fallback in `frontend/src/lib/bridge.js`.
Every method returns `{"ok": bool, ...}` and uses locale-agnostic error keys
via `_msg`, matching existing conventions.

| Method | Returns | Notes |
|---|---|---|
| `list_glossary_templates()` | `{ok, templates: [{name, terms}]}` | Full snapshot; also exposed in `get_initial_state` as `glossary_templates`. |
| `save_glossary_template(name, terms)` | `{ok, template: {name, terms}}` | Create or replace by casefold-unique name. Terms run through `normalize_entries`; an existing name keeps its position. Emits a `glossary_templates` event. Errors: `error.templateNameEmpty`, `error.templateNameTooLong`, `error.templateSaveFailed`. On persist failure the in-memory store keeps the change (mirrors `set_glossary`) and the error is surfaced. |
| `rename_glossary_template(old_name, new_name)` | `{ok, template}` | Rejects collision with an existing name; renaming to a case-variant of itself is allowed and replaces the name in place. Errors also include `error.templateNotFound`. |
| `delete_glossary_template(name)` | `{ok: true, deleted: bool}` | Idempotent (`deleted: false` when absent, no event emitted); applied copies are unaffected. Emits `glossary_templates` only when something was removed. |
| `apply_glossary_template(name)` | `{ok, meeting_glossary: [...], template: {name, entries}}` | Pre-transcription apply (§5): sets `_meeting_glossary` + `_meeting_template`; the frontend updates its chips from the return value (same contract as `set_meeting_glossary`, no separate event). Unknown name → `error.templateNotFound`. Accepted while recording. |
| `apply_template_to_transcript(name, preview_only=False)` | `{ok, applied: int, stats?: {term: count}, changes: [{index, old, new, count}], preview: bool}` | Post pass (§6) on a deep copy of current workspace segments. `preview_only=True` returns per-segment changes without mutating (and emits nothing). Commit snapshots for Undo, swaps both display/raw segments under the transcription-state lock, bumps content generation, clears analysis/Q&A, and emits `done`; the user re-saves explicitly. Guards also refuse while analysis or Q&A runs. |
| `undo_template_apply()` | `{ok, undone: bool}` | One-level revert of the most recent post-apply: restores the pre-apply segment snapshot and emits `done`. `undone: false` (no event) when there is no snapshot — e.g. after a fresh transcription or a loaded meeting, or when the last apply changed nothing. |
| `re_transcribe_with_template(name)` | `{ok, started}` | Gated on source audio existing; delegates to the normal background transcription path. |

Locking: CRUD methods respect `_reject_locked_configuration()` (like
`set_glossary`). Post-apply, Undo, and re-transcription refuse while recording,
transcribing, batch work, saving, analysis, or Q&A is active. The actual segment
swap and content-generation update use `_transcribe_state_lock`.

## 8. Re-transcription of a saved meeting

Implemented as `re_transcribe_with_template(name)`:

- `load_meeting` locates the source audio via `audio.io.find_recording_audio`
  and restores `_last_wavs`, `_last_mode`, `_last_with_diarization`, and
  `_last_max_speakers`; re-transcription runs on those restored values through
  the existing `_start_transcription` machinery (the same path
  `transcribe_last` uses), so a saved Call, Room, or Online meeting comes back
  the way it was. The engine/model come from the current settings.
- The template's terms seed `_meeting_glossary` and ephemeral
  `_meeting_template` context before the pass starts, so the prompt carries them.
- If the source wavs are gone (`delete_wav_after` or cleanup) the API returns
  `error.retranscribeNoAudio` and the UI disables the button (only the post
  pass §6 is offered). A confirm dialog precedes the engine-costing run.
- "Apply after" remains the cheap default; re-transcription is the explicit,
  engine-costing alternative.

## 9. Frontend changes

- `frontend/src/lib/glossary.js`: add `normalizeTemplateEntries(values)` and
  `flattenTemplateEntries(entries)` — pure mirrors of the Python helpers
  (same bounds, same casefold dedup), unit-tested in
  `frontend/tests/glossary.test.mjs`.
- `frontend/src/lib/store.js`: new writable `glossaryTemplates`, seeded from
  `get_initial_state().glossary_templates`; bridge mirrors mutations (same
  pattern as `meetingGlossary`, bridge.js:728).
- `frontend/src/lib/bridge.js`: dev-API stubs + subscribe wiring for the new
  methods.
- `SettingsDialog.svelte` → Transcription tab: a compact glossary summary card
  (a `GlossaryCounter` budget readout plus a template count) whose
  `glossary.manage` button opens `GlossaryHubDialog` — a modal master-detail
  manager with the pinned global list first, then the searchable template
  list (create, rename, delete). Keeping the manager in a modal keeps the
  settings panel from sprawling into an open book of template cards.
- `GlossaryEditor.svelte` is the one structured editor behind every surface:
  term rows whose variants expand on demand plus a search field, emitting the
  full normalized entry list on every change.
- `Recorder.svelte` idle: a "Use template" picker above a compact
  meeting-glossary row (quick-add input, Edit, counter); selecting a template
  fills the per-meeting list through `apply_glossary_template`, and Edit opens
  `GlossaryHubDialog` in `mode="meeting"` for the current meeting's list.
- `MeetingWorkspace.svelte` / `TranscriptView.svelte`: "Apply template…"
  action with a change preview (count per term) and one-level Undo.
- i18n: new keys in all **15** locale files (`frontend/src/lib/i18n/locales/*.js`).

## 10. Testing

Python (`pytest`):
- `normalize_entries`: strings vs objects, trimming, dedup (casefold),
  variant==term drop, `MAX_VARIANTS`, `MAX_TERM_CHARS`, empty input.
- `entries_to_terms`: flatten + dedup + bounds.
- `apply_entries`: case-insensitivity, Unicode word boundaries (Cyrillic,
  inflected forms not matched), multi-word terms, smart first-letter casing,
  no-op on empty template, stats accuracy, segments untouched when no match.
- `templates.py`: load/save round-trip (string collapse rule), corrupt file →
  empty store, atomic write, duplicate-name handling.
- `WebApi`: CRUD + apply methods, lock rejection, event emission,
  `get_initial_state` payload, error keys.

Frontend (`node --test`): `normalizeTemplateEntries` mirror tests; bridge
stub coverage in the existing test files' style.

## 11. Decisions shipped in v1

1. Matching preserves first-letter case and otherwise uses the canonical
   spelling; all-caps input does not force all-caps output.
2. Invalid structured entries are dropped during normalization instead of
   rejecting the complete template.
3. The Recorder picker replaces the meeting glossary; the copied chips remain
   editable afterwards.
4. Template count is unbounded in v1; the manager list scrolls.
5. The Recorder picker is visible only while idle. The backend remains able to
   accept a direct apply during capture so the frozen final pass can use updated
   meeting context, matching the existing meeting-glossary contract.
