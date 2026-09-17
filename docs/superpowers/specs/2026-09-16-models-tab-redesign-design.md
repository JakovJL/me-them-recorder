# Settings → Models tab: honest inventory, compact families, visible hardware

**Date:** 2026-09-16
**Status:** Approved design (brainstorming complete, user green light 2026-09-16)
**Target version:** `0.1.0-alpha.228` (prerelease counter bump)

## Problem

The Settings → Models tab is the place a user must understand to make the app
work, and today it fails that job in five concrete ways.

1. **The inventory of local models is gated by a runtime toggle.** The whole
   `models-live` block — Live Runtime, the three Nemotron quants, and the eight
   offline Parakeet/GigaAM entries — is wrapped in
   `{#if $settings.live_transcription || nativeEngine}` (`SettingsDialog.svelte:1077`).
   With Whisper selected and live off, the groups are not rendered at all and
   the tab shows the placeholder sentence `settings.liveDisabledInModels`
   instead (~1195). The data is always present (`modelsState.live_streaming.models`),
   and the sidebar's Model dropdown lists all three families regardless — so the
   tab hides models the sidebar happily offers.
2. **The four-button status strip is disguised navigation.** `.status-strip`
   (1039–1066) renders four "status" tiles whose click handlers call
   `scrollToGroup('models-recognition' | 'models-live' | 'models-speakers')` or
   `activeSection = 'ai'`. It duplicates the Settings left nav and the Models/AI
   tab split, and it reads as chrome rather than as information.
3. **The compute device is buried and says almost nothing.** `.device-card`
   (1604) sits in the middle of the "Local models" group, after two paragraphs of
   copy and a raw cache path, and reports only `Detected: CUDA|CPU`
   (`runtime_manager.runtime_snapshot()` exposes just the `nvidia_gpu` boolean,
   `runtime_manager.py:396`). Nothing states what the machine *can* run: that CPU
   means Call only, or how much VRAM is available for the bigger sizes.
4. **Cards are too tall and quants are exploded into separate cards.** 17 cards
   (`1 runtime + 3 Nemotron + 8 native + 4 Whisper + 1 pyannote`), each 4–6 rows
   with a description paragraph, a two-meter dot row, and a full-width button.
   The three Nemotron quants and the Parakeet Q4/Q5/Q8 variants are the *same*
   model at different quantization — three near-identical cards each time.
5. **Technical and duplicated text.** Two different cache paths are printed
   (1075 and 1605), `settings.liveModelsHint` appears on two group headers (1113
   and 1155), plus `liveResourcesDesc`, `localModelsDesc`, `localModelsWhisperHint`,
   `localModelsAutoNote`, `localDeviceDesc`, the CPU warning, and the HF-gate
   notice. The Live Runtime card also renders the internal `protocol 1` string.

The tab is *management-only* by design (`FRONTEND.md:1105`): selection happens in
the sidebar. Users nonetheless arrive here to choose a model, and finding no way
to do so reads as a missing feature rather than a separation of concerns.

## Decisions (approved in brainstorming)

1. **The sidebar Type/Model flow is untouched.** The toggle the user likes stays
   exactly as it is (`Sidebar.svelte`); only the Settings tab changes. Its
   capability set grows, it does not lose the sidebar as the quick path.
2. **Inventory over toggle.** Every engine's models are always listed, in a fixed
   order, with the Local/Cloud and live on/off state never deciding what is
   displayed. The runtime toggle is a property of the selected model, not a
   visibility switch.
3. **All + engine filter.** Five filter chips — `All · WhisperX · Nemotron ·
   Parakeet/GigaAM · pyannote` — let the user focus without hiding the catalog.
   `All` is the default.
4. **The tab can select.** A row is usable: clicking it (or its `Use` action)
   runs the existing `selectTranscriptionModel(option)` path — atomic
   `set_engine(engine, model)`, download confirmation with name and size,
   full rollback on failure, `needs_local_setup` routed to the Local Setup
   dialog. The sidebar stays in sync through the shared `settings` store, so the
   two surfaces never disagree. The active model keeps an accent row plus a
   badge.
5. **Quant families collapse to one row.** One row per model family with a
   quant segmented control: `Nemotron 3.5 0.6B` (Q4/Q5/Q8), `Parakeet TDT 0.6B v3`
   (Q4/Q5/Q8), `Parakeet TDT 0.6B v2` (Q5/Q8), `Parakeet 110M` (Q8),
   `GigaAM v3 e2e-RNNT` (Q8). "Choosing a quant means using it": clicking an
   undownloaded quant asks for the download confirmation and, on success, selects
   it; choosing an already-downloaded quant selects it immediately.
6. **Compute block first.** The tab opens with the hardware and its consequences:
   adapter name, VRAM, the Auto/NVIDIA GPU/CPU control, and an explicit
   availability matrix (Call always; Room/Online require the CUDA runtime; the
   live engine requires the Live Runtime). Per-model "fits / slow / too big"
   grading is deliberately deferred (see Out of scope) — this batch tells the
   truth at the capability level.
7. **Status lives in the group headers.** Each group header carries a state dot
   plus at most one short reason line, and one compact "needs attention" card is
   shown above the groups *only* when something is missing. The four-tile strip
   and its anchor navigation are deleted.
8. **Compact rows.** One line per model: name, family/capability badges, size,
   speed/accuracy meters, and an icon action (download / delete). The description
   moves to a per-row disclosure (`Expandable`) or `title`, not into every row.
9. **Advanced disclosure.** Raw paths, per-family disk usage, the exact runtime
   version, and Clear-all move into one collapsed "Advanced" section at the
   bottom of the tab. Nothing technical renders by default.
10. **One name/quant implementation.** The four copies of id→label and
    quant→`Q4` decoding (`SettingsDialog.svelte:1120` hardcoded,
    `local-models.js:nemotronModelOptions`/`nativeModelLabel`,
    `transcription.js:nemotronQuant`/`nativeModelLabel`) collapse into one pure
    module. Labels stay English catalog names where they already are
    (`Whisper medium`, `Parakeet TDT 0.6B v3`) with the localized quant badge.

## Design (settled against the code)

### Target layout

```
┌ Models ─────────────────────────────────────────────────────────────┐
│ ▸ Compute                                     [ NVIDIA RTX 3050 4 GB ] │
│   Runtime: NVIDIA GPU (CUDA) · Room and Online room available         │
│   Device  [ Auto ▾ ]                                                  │
│                                                                       │
│ ▸ Needed now (only when something is missing)                         │
│   ! Parakeet TDT 0.6B v3 — model not downloaded        [ Show ]       │
│                                                                       │
│ Filters  [ All ] [ WhisperX ] [ Nemotron ] [ Parakeet/GigaAM ] [ pyannote ] │
│                                                                       │
│ ▸ WhisperX (offline)                      ● ready                     │
│   Whisper large-v3-turbo  [recommended]  1.6 GB  ●●○ ●●●   [✓ use][🗑]│
│   Whisper medium                         1.5 GB  ●●○ ●●○   [ use ][🗑]│
│   Whisper small                          480 MB  ●●● ●○○   [ use ][🗑]│
│   Whisper large-v3                       3.1 GB  ●○○ ●●●   [ use ][🗑]│
│                                                                       │
│ ▸ Nemotron (live streaming)               ● ready                     │
│   Nemotron 3.5 0.6B   [Q4][Q5][Q8]  · live only           [ use ][🗑] │
│                                                                       │
│ ▸ Parakeet / GigaAM (offline final)       ! missing                   │
│   Parakeet TDT 0.6B v3   [Q4][Q5][Q8] · 25 languages  EN…            │
│   Parakeet TDT 0.6B v2   [Q5][Q8] · English only                     │
│   Parakeet 110M          [Q8] · English only, lightest               │
│   GigaAM v3 e2e-RNNT     [Q8] · Russian only                         │
│                                                                       │
│ ▸ Speakers                                ! missing                   │
│   pyannote 3.1 · Room and Online room                     [⬇][🗑]    │
│                                                                       │
│ ▸ Advanced                                                            │
└───────────────────────────────────────────────────────────────────────┘
```

Row anatomy (single line, ~44 px):

```
Whisper large-v3-turbo  [recommended]  1.6 GB   ●●○ speed ●●● accuracy   [Use][🗑]
└ name + badges        └ size          └ meters (inline, small)          └ icon actions
```

### Visibility rules

| Situation | Tab shows |
|---|---|
| Engine = Whisper, live off | All groups: WhisperX, Nemotron, Parakeet/GigaAM, pyannote |
| Engine = Nemotron | Same list; the Nemotron family row is marked active |
| Engine = Groq | Same list; the Compute block notes that access is provided by Groq (readiness only) |
| Nothing downloaded | Same list, every row offers download; the "needs attention" card lists what a first run needs |
| Download in flight | That row's quant chip or action becomes progress + cancel; other rows stay usable |

### Compute block

- Data: `modelsState.runtime` (from `runtime_manager.runtime_snapshot()`) gains
  `gpu_name: str` and `gpu_vram_bytes: int | None`; `device`,
  `device_preference`, `nvidia_gpu`, `installed`, `capabilities` already exist.
- Rendered as: adapter line (`NVIDIA GeForce RTX 3050 · 4 GB`, or
  `Processor only — no NVIDIA GPU detected`), the runtime/availability line, and
  the existing `local_device` dropdown (Auto / NVIDIA GPU / CPU) with its change
  wired through `set_local_device`.
- Capability matrix (localized, derived from `device` + `installed`):
  - CUDA: Call ✓, Room ✓, Online ✓, live ✓
  - CPU: Call ✓, Room ✗ (`error.roomNeedsGpu` semantics), Online ✗, live ✓
    (Nemotron quants run on CPU), Whisper large sizes "slower on processor"
  - Missing runtime: one line + the existing download action.
- The probe must never raise and is cached for the session
  (`has_nvidia_gpu()` already is; add `reset_gpu_info_cache()` for tests).

### Data and purity

New pure module `frontend/src/lib/models-view.js` (Node-testable, no store
imports) owning every model-name and grouping decision:

- `quantShort(quant)` → `'Q4' | 'Q5' | 'Q8' | ''`.
- `modelFamilies(models, { streaming })` → ordered
  `[{ key, label, quants: [{ id, quant, short, downloaded, downloading, percent, downloadBytes, languages }] }]`;
  native families group by `display_name`, streaming by `family`.
- `activeQuantFamily(families, activeId)` → the family owning the active model.
- `computeView(runtime, settings)` → `{ device, adapterLabel, vramBytes, modes:
  { call, room, online }, liveAvailable, runtimeReady }`.
- `missingRequirements(...)` → the rows for the "needs attention" card, each
  with an i18n reason key and a target group.
- `filterFamilies(families, filter)` for the chip row.

`transcription.js` imports `quantShort`/`nativeModelLabel` from this module so
the history chips and the tab decode ids identically. `local-models.js` keeps the
selection flow (`selectTranscriptionModel`, `modelDownloadRelevant`,
`modelCapabilityReadiness`) and drops its duplicate label builders.

### Components

`SettingsDialog.svelte` is 2591 lines and renders the Models and AI bodies from
one shared branch (`{#if activeSection === 'models' || activeSection === 'ai'}`,
with `hidden={activeSection === 'ai'}` on the models groups at 1039/1069/1599).
The tab cannot be simplified inside that structure, so this batch performs the
extraction it needs:

| Component | Responsibility |
|---|---|
| `SettingsModelsSection.svelte` | The whole Models tab body: compute, attention, filters, groups, advanced. Receives credentials readiness (`groq`, `openrouter`, `cerebras` saved?) and emits `goKeys` (the API-keys jump) and `goAi`. |
| `SettingsAiSection.svelte` | The AI-models body moved verbatim (no behavior change) so the shared branch disappears. |
| `ComputeCard.svelte` | Adapter, VRAM, device dropdown, availability matrix. |
| `ModelGroup.svelte` | Group header (label, dot, reason line) + its rows. |
| `ModelFamilyRow.svelte` | One row: name, badges, size, meters, quant chips, actions, download progress. |

Selection goes through the existing helper — no new bridge method is added.

### i18n

New keys ship as one shared block
`frontend/src/lib/i18n/locales/models-feature.js` (one object per locale,
imported and spread by each of the 15 dictionaries, exactly like
`nemotron-feature.js`). Removed strings (`settings.liveDisabledInModels`,
`settings.liveResourcesDesc`, `settings.liveModelsHint`,
`settings.localModelsWhisperHint`, `settings.localModelsAutoNote`,
`settings.localDeviceDesc`, `settings.statusRecognition/Live/Speakers/AI`,
`settings.liveResources`, `settings.localModels`, `settings.localModelsDesc`)
are deleted from `en.js` and from every locale that carries them, and replaced by
the surviving, single-use ones. Per-model descriptions
(`settings.localModelsDescWhisper*`, `...Pyannote`) stay for the row disclosure.

## Testing

- **pytest** (`tests/test_runtime_manager.py`): `gpu_info()` returns the parsed
  adapter and VRAM from a stubbed `nvidia-smi`, falls back to the display-class
  registry keys, and degrades to `{"name": "", "vram_bytes": None}` when both are
  unavailable; `runtime_snapshot()` carries `gpu_name` / `gpu_vram_bytes`;
  `has_nvidia_gpu()` behaviour is unchanged.
- **Node** (`frontend/tests/models.test.mjs`): `quantShort`, `modelFamilies`
  (native grouped by display name, streaming by family, catalog order preserved),
  `activeQuantFamily`, `computeView` for CUDA/CPU/missing runtime,
  `missingRequirements`, `filterFamilies`, plus a regression test that
  `transcriptionModelLabel` still names nemotron/native/groq/local correctly
  through the shared helpers.
- **Node** (`frontend/tests/primitives.test.mjs`): `SURFACES` and `NOTICES` maps
  gain the extracted components (`model-card` → `ModelFamilyRow.svelte`,
  `device-card`/`status-item` → the new homes), so the "compose `.panel`, keep no
  local surface" rule keeps covering them.
- **Manual**: with nothing installed, with only a Whisper size, with Nemotron
  selected, and with CPU forced — the list is identical in all four, the Compute
  block tells the truth, and selecting from the tab updates the sidebar.
- `cd frontend && npm run build` with zero errors.

## Out of scope (this batch)

- **Catalog additions.** Adding cloud entries (e.g. `distil-whisper-large-v3-en`
  in `config.GROQ_MODELS`) or further Whisper sizes is a separate, catalogue-level
  change; the user confirmed the complaint was visibility, not absence. Deciding
  what to add is easier once the inventory is honest.
- **Per-model hardware grading** ("fits / slow / too big" per row) and filtering
  by it.
- **A unified model chooser dialog** (Compute + engines + downloads in one modal,
  with the sidebar reduced to the current selection). This is the natural end
  state and the best follow-up, but it should be decided after this tab is
  honest and compact — not layered on top of the current one.
- Any change to the sidebar, the recording pipeline, or the Improve picker.

## Documentation and versioning (execution reminders)

- User-facing change → `0.1.0-alpha.227` → `0.1.0-alpha.228`; sync
  `config.APP_VERSION`, the README "Current release" line, and the AGENTS.md
  release note in the same commit.
- `FRONTEND.md` (the Models-tab paragraph, ~1054–1110) is updated in the same
  commit as the markup change; `README.md`'s feature summary and any test-count
  changes land with the final commit.
- New npm/pytest test counts, if changed, must be mirrored in `README.md` and
  `AGENTS.md`.

## Revision 2026-09-17 (review fixes, same uncommitted batch)

- **Decision 9 implemented properly.** The first pass rendered the Advanced
  block always-visible; it is now a collapsed disclosure (`Expandable` +
  `settings.modelsAdvanced`), and the Live Runtime version renders only there
  (it was duplicated into the compute card before).
- **Decision 8 via the `title` option.** Row descriptions
  (`localModelsDescWhisper*`, `localModelsDescPyannote`) are the row name's
  tooltip, not an `Expandable` per row — rows stay single-line.
- **Compute card tells two runtimes apart.** `computeView` now grades the real
  `runtime.installed` (Torch/CUDA Local Runtime) again; the native Live
  Runtime readiness travels as a separate `liveRuntimeReady` prop. The first
  pass overwrote `installed` with the Live Runtime flag and told every
  Whisper-only user that local inference was missing.
- **The device dropdown is frozen while locked again** (`disabled={locked ||
  runtimeBusy}`), matching the old card; the backend rejection toast was the
  only guard before.
- **§i18n retirement completed** — `liveDisabledInModels`, the four
  `status*` keys, `localModels`, `localModelsDesc`, `localModelsTotal`,
  `localModelsAutoNote`, `localDeviceDesc`, `localModelsActivate`, and
  `liveResources`/`liveResourcesDesc` (live-feature block) are deleted from
  all 15 dictionaries. **Deliberate deviation:** `settings.liveModelsHint`,
  `localModelsWhisperHint`, and `localModelsPyannoteHint` stay — the two
  quant groups genuinely need their "choose one" copy, so they were
  repurposed as group hints.
- `settings.modelsRowsAria` is used as each row's `role="group"` aria-label;
  the five keys that had been hand-copied into every dictionary
  (`modelsModeCall/Room/Online`, `modelsShow`, `modelsQuantFitsVram`) moved
  into the shared `models-feature.js` block.
- The tab gates its whole body on the first real `runtime_snapshot()` (the
  store default carries `device:'cpu'`, which flashed a false "Processor
  only" and a false attention card on first paint).
- Live quant downloads surface their failure in-row again (the error branch
  keyed off `downloading` and was unreachable) and keep the speed readout.
- Delete protection for the backend-active Whisper size follows
  `active_whisper` (a `protectedQuantId` prop), not the current engine —
  under Groq/Nemotron/native no row carries the Active badge, and before the
  fix the row's delete guard disappeared with it.
