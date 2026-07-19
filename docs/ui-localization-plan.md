# UI Localization (English + Russian) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the app bilingual (English default for new installs, Russian kept for existing installs) with an Interface-language selector in Settings, by moving all user-visible strings into one frontend-owned dictionary and having the backend emit locale-agnostic message keys.

**Architecture:** The frontend `lib/i18n.js` owns the single `en`/`ru` dictionary plus a `t()`/`nt()` translator and a reactive `locale` store. The Python bridge (`gui/web_api.py`) stops emitting Russian text: user-facing events (`warn`/`error`/`status`/`capture_warning`/`analysis_error`/`question_error`) and all method-return `error` fields become `{"key": str, "params": dict}`; `mode`/`engine` become keys; device lists become `{name, automatic}` objects. The frontend translates through `t()` everywhere.

**Tech Stack:** Svelte 5 + Vite (frontend), Python 3.12 (pywebview bridge), pytest (backend tests). No new runtime dependencies.

## Global Constraints

- New setting key `ui_language` with values `en` | `ru`; default `en` for fresh installs, `ru` for existing `settings.json` (per user decision).
- Single source of truth for strings = `frontend/src/lib/i18n.js`. The backend never translates; it only emits keys.
- Transcription `language` (`auto`/`ru`/`en` codes), OS device names, and OpenRouter model IDs/names stay untranslated.
- `config.APP_VERSION` must be bumped one alpha prerelease step (e.g. `0.1.0-alpha.48` → `0.1.0-alpha.49`) in the same commit as the code.
- `FRONTEND.md` bridge-contract section must be updated in the same commit as the bridge changes (review gate).
- Keep `settings.py` `Settings` field names stable; add `ui_language` only.

---

## File Structure

- Create: `frontend/src/lib/i18n.js` — dictionary + `t`, `nt`, `locale`, `applyLocale`, `UI_LANGUAGES`, `msg`.
- Modify: `config.py` — add `UI_LANGUAGES`.
- Modify: `settings.py` — `ui_language` field, validation, `load()` existing-user default.
- Modify: `gui/web_api.py` — `get_initial_state` keys, `set_mode`/`set_engine` accept keys, device lists as objects, all user-facing messages → keys, new `set_ui_language`.
- Modify: `frontend/src/lib/bridge.js` — translate events/method errors via `t`/`msg`; dev API uses keys.
- Modify: `frontend/src/lib/store.js` — `locale` import, key-based defaults.
- Modify: `frontend/src/components/SettingsDialog.svelte` — language selector + translate.
- Modify: `frontend/src/components/{Recorder,Sidebar,TopBar,TranscriptView,SummaryView,QuestionsView,RightSidebar,HistoryView,LivePanel,MeetingWorkspace,RemapDialog}.svelte` — translate literals.
- Modify: `frontend/src/lib/{recorder,format,meeting}.js` — translate literals (units, plurals, toasts).
- Modify: `tests/` — add settings default + message-key tests.
- Modify: `FRONTEND.md`, `README.md`, `AGENTS.md`, `config.APP_VERSION`.

---

## Central dictionary (Task 3 defines the full object; tasks below only reference keys)

The complete two-language table lives in `frontend/src/lib/i18n.js`. Keys are dotted `area.subkey`. Every Russian literal currently in the source maps to exactly one key below.

### Status keys (backend `status` events + frontend-composed)
- `status.idle`, `status.recording`, `status.paused`, `status.savingWav`, `status.savedRecording`, `status.saveError`, `status.transcribing`, `status.transcribingProgress` (params `done`,`total`), `status.transcriptionStarted`, `status.transcriptionError`, `status.savedSegments` (param `count`), `status.analyzing`, `status.analysisReady`, `status.analysisError`, `status.questionReady`, `status.questionError`, `status.searchingAnswer`, `status.remapDone`, `status.openedMeeting` (param `stem`), `status.savedFile` (param `name`).

### Warning keys (`warn` events)
- `warn.settingsLocked`, `warn.settingsSaveFailed`, `warn.cloudEngine`, `warn.liveEngineFailed`, `warn.liveError`, `warn.liveIntervalInvalid`, `warn.micNotRecorded`, `warn.themNotRecorded`, `warn.clearUnavailable`, `warn.devOnly`.

### Error keys (both `error` events and method-return `error` fields)
- `error.transcriptionRunning`, `error.keysFailed` (param `message`), `error.stopRecordingFirst`, `error.waitTranscription`, `error.noDataToSave`, `error.noTranscript`, `error.noOpenrouterKey`, `error.waitCurrentOp`, `error.noAnalysis`, `error.noTranscriptForQuestion`, `error.emptyQuestion`, `error.questionTooLong`, `error.recordingInProgress`, `error.waitSavePrevious`, `error.waitTranscriptionStart`, `error.waitAnalysis`, `error.waitQuestion`, `error.selectMic`, `error.needLoopback`, `error.noChannelsCall`, `error.meetingNotFound`, `error.folderReadFailed` (param `message`), `error.deleteFailed` (param `names`), `error.noSegmentsRemap`, `error.saveFailed` (param `message`), `error.unexpected` (param `message`), `error.copyFailed` (param `message`).

### Domain labels
- `mode.call`, `mode.room`, `engine.local`, `engine.groq`, `device.auto` (prefix, e.g. "Auto —"), `openrouter.randomModel`.

### Settings dialog chrome
- `settings.title`, `settings.subtitle`, `settings.models`, `settings.keys`, `settings.app`, `settings.aiModels`, `settings.apiKeys`, `settings.application`, `settings.addOpenrouterFirst`, `settings.modelForSummary`, `settings.modelReceivesTranscript`, `settings.refreshModels`, `settings.selectModel`, `settings.customModelId`, `settings.freeModels`, `settings.paidModels`, `settings.outsideFilter`, `settings.underFilter`, `settings.paidModel`, `settings.paidModelNotice` (param `price`), `settings.compatMode`, `settings.privacyTitle`, `settings.privacyAllowed`, `settings.privacyDenied`, `settings.allowStorageTraining`, `settings.privacyLink`, `settings.providerSoon`, `settings.apiKeysIntro`, `settings.openrouter`, `settings.openrouterDesc`, `settings.groq`, `settings.groqDesc`, `settings.huggingface`, `settings.huggingfaceDesc`, `settings.saved`, `settings.notAdded`, `settings.saveAndVerify`, `settings.verifyOnly`, `settings.keyDeleted`, `settings.reveal`, `settings.hide`, `settings.theme`, `settings.themeDesc`, `settings.dark`, `settings.light`, `settings.deleteWav`, `settings.deleteWavDesc`, `settings.liveTranscription`, `settings.liveTranscriptionDesc`, `settings.liveOnlyCall`, `settings.liveInterval`, `settings.liveIntervalDesc`, `settings.interfaceLanguage`, `settings.interfaceLanguageDesc`, `settings.close`, `settings.searchPlaceholder`, `settings.sortLabel`, `settings.sortName`, `settings.sortReliability`, `settings.sortContext`, `settings.sortPrice`, `settings.all`, `settings.free`, `settings.paid`, `settings.catalogError`, `settings.verifying`, `settings.keysSaved`, `settings.keysSavedIssues`, `settings.verifyDone`, `settings.saveError` (param `error`), `settings.checking`, `settings.autoFree`, `settings.currentModel`, `settings.modelTypeFree`, `settings.modelTypePaid`, `settings.modelId`, `settings.paidModelWarning`, `settings.pricePer1MIn`, `settings.pricePer1MOut`, `settings.checkActualPrice`, `settings.strictJsonNote`, `settings.confirmPaidTitle`, `settings.confirmPaidBody` (params `priceIn`,`priceOut`), `settings.confirmDataTraining`, `settings.privacyModeOn`, `settings.privacyModeOff`.

### Recorder
- `recorder.mic`, `recorder.systemSound`, `recorder.noData`, `recorder.weakSignal`, `recorder.recording` (hint), `recorder.paused`, `recorder.saving`, `recorder.processing`, `recorder.pressToRecord`, `recorder.transcriptionFailed`, `recorder.unknownError`, `recorder.retry`, `recorder.newRecording`, `recorder.minimize`, `recorder.ariaRecord`.

### Sidebar
- `sidebar.nav`, `sidebar.settings`, `sidebar.lockedHint`, `sidebar.recording`, `sidebar.history`, `sidebar.mode`, `sidebar.engine`, `sidebar.model`, `sidebar.language`, `sidebar.devices`, `sidebar.refresh`, `sidebar.mic`, `sidebar.systemSound`, `sidebar.sourceRecordings`, `sidebar.storageMeta` (params `count`,`limit`), `sidebar.storageWarning` (param `path`), `sidebar.cleanupWav`, `sidebar.apiKeysHint`, `sidebar.confirmClear` (params `count`,`bytes`,`path`), `sidebar.clearedWav` (params `deleted`,`freed`), `sidebar.clearFailed`.

### TopBar
- `topbar.minimize`, `topbar.close`.

### Transcript view
- `transcript.newRecording`, `transcript.copy`, `transcript.whoIsWho`, `transcript.onlyRoom`, `transcript.searchPlaceholder`, `transcript.ofCount` (params `found`,`total`), `transcript.emptySearch`, `transcript.empty`, `transcript.copied`, `transcript.copyFailed` (param `error`), `transcript.copyError` (param `error`), `transcript.searchAria`.

### Summary view
- `summary.refresh`, `summary.save`, `summary.creating`, `summary.creatingDesc`, `summary.createSummary`, `summary.failed`, `summary.retry`, `summary.settings`, `summary.emptyTitle`, `summary.emptyDesc`, `summary.estimating`, `summary.volume`, `summary.usual`, `summary.cost`, `summary.tokensApprox` (param `tokens`), `summary.estimateUnavailable`, `summary.sentToCloud`, `summary.summary`, `summary.summaryMissing`, `summary.decisions`, `summary.none`, `summary.tasks`, `summary.questions`, `summary.chapters`, `summary.model` (params `model`,`parts`), `summary.assignee` (param `name`), `summary.deadline` (param `date`), `summary.free`, `summary.costUnknown`, `summary.partOne`/`partFew`/`partMany` (param `value`), `summary.requestOne`/`requestFew`/`requestMany` (param `value`), `summary.sec`/`min` (param `value`).

### Questions view
- `questions.welcome`, `questions.welcomeDesc`, `questions.suggestions` (array: `questions.sugDecisions`, `questions.sugTasks`, `questions.sugDeadlines`), `questions.answerLabel`, `questions.searching`, `questions.processed` (params `done`,`total`), `questions.failed`, `questions.retry`, `questions.placeholder`, `questions.send`, `questions.hint`, `questions.evidenceTitle`, `questions.notFound`, `questions.model` (params `model`,`parts`).

### Right sidebar
- `rightbar.recording`, `rightbar.recordingOn`, `rightbar.recordingPaused`, `rightbar.saving`, `rightbar.startRecording`, `rightbar.useButtons`, `rightbar.creatingWav`, `rightbar.processing`, `rightbar.pause`, `rightbar.resume`, `rightbar.stop`, `rightbar.processingTitle`, `rightbar.transcribing`, `rightbar.transcribeAgain`, `rightbar.transcribe`, `rightbar.useLastWav`, `rightbar.results`, `rightbar.savingTranscript`, `rightbar.transcriptSaved`, `rightbar.saveTranscript`, `rightbar.resaveHint`, `rightbar.openFolder`, `rightbar.analysisInSummary`, `rightbar.answerInQuestions`.

### History view
- `history.title`, `history.subtitle`, `history.refresh`, `history.searchPlaceholder`, `history.savedCount` (param `count`), `history.emptyTitle`, `history.emptyDesc`, `history.noResultsTitle`, `history.noResultsDesc`, `history.unknownDate`, `history.openAria` (param `date`), `history.segments` (param `count`), `history.hasSummary`, `history.noExcerpt`, `history.refreshFailed` (param `error`), `history.openFailed` (param `error`).

### Live panel
- `live.title`, `live.copy`, `live.empty`.

### Meeting workspace
- `workspace.title`, `workspace.subtitle` (params `date`,`count`), `workspace.transcript`, `workspace.summary`, `workspace.summaryCreating`, `workspace.summaryReady`, `workspace.questions`, `workspace.searchingAnswer`.

### Remap dialog
- `remap.title`, `remap.apply`, `remap.close`.

### Misc / units
- `unit.gib`, `unit.mib`, `unit.kib`, `number.thousand` (param `value`), `common.yes`, `common.no`.

---

## Task 1: `config.UI_LANGUAGES`

**Files:** Modify `config.py` (near `SUPPORTED_LANGUAGES`).

**Interfaces:** Produces `UI_LANGUAGES: tuple[str, ...]` consumed by `settings.py` validation and `SettingsDialog` selector.

- [ ] **Step 1: Add the constant**
```python
# Interface (UI) languages offered in Settings. Distinct from the
# transcription `language` codes in SUPPORTED_LANGUAGES.
UI_LANGUAGES = ("en", "ru")
```
- [ ] **Step 2: Verify import**
```bash
python -c "import config; print(config.UI_LANGUAGES)"
```
Expected: `('en', 'ru')`
- [ ] **Step 3: Commit**
```bash
git add config.py
git commit -m "feat: add UI_LANGUAGES constant for interface language"
```

## Task 2: `settings.py` — `ui_language` field + existing-user default

**Files:** Modify `settings.py`.

**Interfaces:** Adds `Settings.ui_language`; `load()` returns `ru` when the file existed without the key, else `en`.

- [ ] **Step 1: Add field + validation**
```python
    # Interface (UI) language: "en" | "ru" (see config.UI_LANGUAGES).
    ui_language: str = "en"
```
In `validate()`, after the theme check add:
```python
        if self.ui_language not in {"en", "ru"}:
            problems.append("Неизвестный язык интерфейса: %r" % (self.ui_language,))
```
(Validation message stays Russian — it is developer-facing logging, never shown in the UI.)

- [ ] **Step 2: Track file existence in `load()` and default existing users to `ru`**
In `load()`, before the merge loop, capture `file_existed = path.exists()`. After building `merged` and the existing post-processing, add:
```python
    if file_existed and "ui_language" not in raw:
        # Existing install (implicitly Russian today): keep Russian.
        merged["ui_language"] = "ru"
    elif not file_existed:
        merged.setdefault("ui_language", "en")
```
- [ ] **Step 3: Run the existing settings tests**
```bash
pytest tests -k settings -v
```
Expected: PASS (no regression).
- [ ] **Step 4: Commit**
```bash
git add settings.py
git commit -m "feat: add ui_language setting (en default, ru for existing users)"
```

## Task 3: Frontend i18n core (`lib/i18n.js`)

**Files:** Create `frontend/src/lib/i18n.js`.

**Interfaces:** Exports `messages`, `UI_LANGUAGES`, `locale` (writable), `t(key, params)`, `nt(key, count, params)`, `msg(payload)`, `applyLocale(lang)`, and `initLocale(value)`.

- [ ] **Step 1: Write the module** (full `en`/`ru` dictionary — every key above). Structure:
```js
import { writable } from 'svelte/store';

export const UI_LANGUAGES = [
  { key: 'en', label: 'English' },
  { key: 'ru', label: 'Русский' },
];

const en = {
  'status.idle': 'Ready',
  'status.recording': 'Recording…',
  'status.paused': 'Paused',
  'status.savingWav': 'Saving WAV…',
  'status.savedRecording': 'Recording saved',
  'status.saveError': 'Recording save error',
  'status.transcribing': 'Transcribing…',
  'status.transcribingProgress': 'Transcribing… {{done}}/{{total}}',
  'status.transcriptionStarted': 'Transcription started…',
  'status.transcriptionError': 'Transcription error',
  'status.savedSegments': 'Done, segments: {{count}}',
  'status.analyzing': 'Analyzing meeting…',
  'status.analysisReady': 'Meeting summary ready',
  'status.analysisError': 'Analysis error',
  'status.questionReady': 'Answer ready',
  'status.questionError': 'Answer error',
  'status.searchingAnswer': 'Searching answer in transcript…',
  'status.remapDone': 'Speakers remapped',
  'status.openedMeeting': 'Opened meeting {{stem}}',
  'status.savedFile': 'Saved {{name}}',
  'warn.settingsLocked': 'Settings are locked during recording, saving, transcription, analysis, or answering.',
  'warn.settingsSaveFailed': 'Could not save settings. Change applies only until the app closes.',
  'warn.cloudEngine': 'Cloud engine: audio is sent to the Groq server.',
  'warn.liveEngineFailed': 'Could not prepare the live-transcription engine.',
  'warn.liveError': 'Live transcription error; the recording will be processed after stopping.',
  'warn.liveIntervalInvalid': 'Invalid live transcription interval.',
  'warn.micNotRecorded': 'Microphone not recording; the transcript will be incomplete.',
  'warn.themNotRecorded': 'System audio not recorded; the transcript contains only the microphone.',
  'warn.clearUnavailable': 'Clearing is unavailable during the current operation.',
  'warn.devOnly': 'Only Open Router is available now; open it to configure the model.',
  'error.transcriptionRunning': 'Transcription is already running.',
  'error.keysFailed': 'Could not prepare keys: {{message}}',
  'error.stopRecordingFirst': 'Stop the recording first.',
  'error.waitTranscription': 'Wait for transcription to finish.',
  'error.noDataToSave': 'No data to save.',
  'error.noTranscript': 'No transcript to analyze.',
  'error.noOpenrouterKey': 'Add an OpenRouter key in Settings.',
  'error.waitCurrentOp': 'Wait for the current operation to finish.',
  'error.noAnalysis': 'No summary to save.',
  'error.noTranscriptForQuestion': 'No transcript for a question.',
  'error.emptyQuestion': 'Enter a question.',
  'error.questionTooLong': 'Question is too long (max 2000 characters).',
  'error.recordingInProgress': 'A recording is already in progress.',
  'error.waitSavePrevious': 'Wait for the previous recording to be saved.',
  'error.waitTranscriptionStart': 'Wait for transcription to finish.',
  'error.waitAnalysis': 'Wait for the current processing to finish.',
  'error.waitQuestion': 'Wait for the current processing to finish.',
  'error.selectMic': 'Select a microphone.',
  'error.needLoopback': 'Call mode needs a system-audio source.',
  'error.noChannelsCall': 'Missing one of the channels for Call mode.',
  'error.meetingNotFound': 'Meeting not found',
  'error.folderReadFailed': 'Could not read the recordings folder: {{message}}',
  'error.deleteFailed': 'Could not delete: {{names}}',
  'error.noSegmentsRemap': 'No segments to remap.',
  'error.saveFailed': 'Failed to save WAV: {{message}}',
  'error.unexpected': '{{message}}',
  'error.copyFailed': 'Copy failed: {{message}}',
  'mode.call': 'Call (mic + system audio)',
  'mode.room': 'Room (diarization)',
  'engine.local': 'Local (WhisperX)',
  'engine.groq': 'Groq API',
  'device.auto': 'Auto —',
  'openrouter.randomModel': 'Automatically — random free model',
  'settings.title': 'Settings',
  'settings.subtitle': 'Models, access, and app behavior',
  'settings.models': 'AI models',
  'settings.keys': 'API keys',
  'settings.app': 'Application',
  'settings.aiModels': 'AI models',
  'settings.apiKeys': 'API keys',
  'settings.application': 'Application',
  'settings.addOpenrouterFirst': 'Add an OpenRouter key first',
  'settings.modelForSummary': 'Model for summary and questions',
  'settings.modelReceivesTranscript': 'OpenRouter receives the transcript only after your action.',
  'settings.refreshModels': 'Refresh models',
  'settings.selectModel': 'Select model',
  'settings.customModelId': 'Specify ID manually…',
  'settings.freeModels': 'Free models',
  'settings.paidModels': 'Paid — in/out per 1M tokens',
  'settings.outsideFilter': 'Current model — outside filter',
  'settings.underFilter': 'Under filter: {{count}}',
  'settings.paidModel': 'Paid model',
  'settings.paidModelNotice': 'Current rate: ${{priceIn}} per 1M input and ${{priceOut}} per 1M output tokens.',
  'settings.compatMode': 'Compatibility mode',
  'settings.strictJsonNote': 'Strict JSON not declared. The response is verified automatically, but sometimes the request must be repeated.',
  'settings.privacyTitle': 'OpenRouter privacy',
  'settings.privacyAllowed': 'The provider is allowed to store data and use it for training.',
  'settings.privacyDenied': 'Storage and training by the provider are prohibited.',
  'settings.allowStorageTraining': 'Allow storage and training',
  'settings.privacyLink': 'OpenRouter privacy settings',
  'settings.providerSoon': 'This provider will appear in future versions. Only Open Router is available now — open it to configure the summary and question model.',
  'settings.apiKeysIntro': 'Keys are stored locally on this computer and are not included in transcripts.',
  'settings.openrouter': 'OpenRouter',
  'settings.openrouterDesc': 'Summary and questions from the transcript',
  'settings.groq': 'Groq',
  'settings.groqDesc': 'Fast cloud transcription',
  'settings.huggingface': 'Hugging Face',
  'settings.huggingfaceDesc': 'Speaker split in Room mode',
  'settings.saved': 'Saved',
  'settings.notAdded': 'Not added',
  'settings.saveAndVerify': 'Save and verify',
  'settings.verifyOnly': 'Verify only',
  'settings.keyDeleted': 'Key deleted',
  'settings.reveal': 'Show key',
  'settings.hide': 'Hide key',
  'settings.theme': 'Theme',
  'settings.themeDesc': 'Choose a comfortable interface appearance.',
  'settings.dark': 'Dark',
  'settings.light': 'Light',
  'settings.deleteWav': 'Delete source WAV',
  'settings.deleteWavDesc': 'Free disk space after a transcript is saved successfully.',
  'settings.liveTranscription': 'Live transcription',
  'settings.liveTranscriptionDesc': 'Show a draft transcript during a call (Call mode only).',
  'settings.liveOnlyCall': 'Live transcription is available only in Call mode.',
  'settings.liveInterval': 'Live transcription chunk interval',
  'settings.liveIntervalDesc': 'Seconds of audio to accumulate before each partial transcript (1–600).',
  'settings.interfaceLanguage': 'Interface language',
  'settings.interfaceLanguageDesc': 'Language of the app interface.',
  'settings.close': 'Close',
  'settings.searchPlaceholder': 'Find model by name or ID…',
  'settings.sortLabel': 'Sort',
  'settings.sortName': 'By name',
  'settings.sortReliability': 'Most reliable first',
  'settings.sortContext': 'By context',
  'settings.sortPrice': 'By price',
  'settings.all': 'All',
  'settings.free': 'Free',
  'settings.paid': 'Paid',
  'settings.catalogError': 'Could not load the model list',
  'settings.verifying': 'Verifying…',
  'settings.keysSaved': 'Keys saved and verified ✓',
  'settings.keysSavedIssues': 'Saved, but there are key issues',
  'settings.verifyDone': 'Verification complete',
  'settings.saveError': 'Save error: {{error}}',
  'settings.checking': 'Verifying…',
  'settings.autoFree': 'Automatically — random free',
  'settings.currentModel': 'Used now',
  'settings.modelTypeFree': 'Free',
  'settings.modelTypePaid': 'Paid',
  'settings.modelId': 'Model ID',
  'settings.paidModelWarning': 'Paid model',
  'settings.pricePer1MIn': 'Current rate: ${{price}} in per 1M tokens.',
  'settings.pricePer1MOut': '${{price}} out per 1M tokens.',
  'settings.checkActualPrice': 'Check the actual price of the selected ID on OpenRouter.',
  'settings.strictJson': 'Strict JSON not declared.',
  'settings.confirmPaidTitle': 'Paid model selected',
  'settings.confirmPaidBody': 'You selected a paid OpenRouter model. {{priceIn}} per 1M input and {{priceOut}} per 1M output tokens.\n\nSummary and answers will consume balance. Continue?',
  'settings.confirmDataTraining': 'The model provider will be able to store the sent transcript and use it to train models. Allow?',
  'settings.privacyModeOn': 'Provider data processing allowed',
  'settings.privacyModeOff': 'Private OpenRouter mode enabled',
  'recorder.mic': 'Microphone',
  'recorder.systemSound': 'System sound',
  'recorder.noData': 'No data',
  'recorder.weakSignal': 'Weak signal',
  'recorder.recording': 'Recording…',
  'recorder.paused': 'Paused',
  'recorder.saving': 'Saving WAV…',
  'recorder.processing': 'Processing recording…',
  'recorder.pressToRecord': 'Press to record',
  'recorder.transcriptionFailed': 'Transcription not completed',
  'recorder.unknownError': 'An unknown error occurred.',
  'recorder.retry': 'Retry',
  'recorder.newRecording': '● New recording',
  'recorder.minimize': 'Minimize',
  'recorder.ariaRecord': 'Record',
  'sidebar.nav': 'Main sections',
  'sidebar.settings': 'Settings',
  'sidebar.lockedHint': 'Unavailable during recording or processing',
  'sidebar.recording': 'Record',
  'sidebar.history': 'Meeting history',
  'sidebar.mode': 'Mode',
  'sidebar.engine': 'Engine',
  'sidebar.model': 'Model',
  'sidebar.language': 'Language',
  'sidebar.devices': 'Devices',
  'sidebar.refresh': 'Refresh',
  'sidebar.mic': 'Microphone',
  'sidebar.systemSound': 'System sound',
  'sidebar.sourceRecordings': 'Source recordings',
  'sidebar.storageMeta': '{{count}} WAV · warning limit {{limit}}',
  'sidebar.storageWarning': 'The recordings folder exceeds 5 GiB. Clean it up: {{path}}',
  'sidebar.cleanupWav': 'Clean up WAV',
  'sidebar.apiKeysHint': 'Manage keys in the Settings window (button top-left of the menu).',
  'sidebar.confirmClear': 'Delete {{count}} WAV file(s) ({{bytes}}) from the folder?\n\n{{path}}\n\nCompleted TXT and JSON will not be deleted.',
  'sidebar.clearedWav': 'WAV deleted: {{deleted}}, freed {{freed}}',
  'sidebar.clearFailed': 'Could not clean up the recordings folder.',
  'topbar.minimize': 'Minimize',
  'topbar.close': 'Close',
  'transcript.newRecording': 'New recording',
  'transcript.copy': 'Copy',
  'transcript.whoIsWho': 'Who is who',
  'transcript.onlyRoom': 'Available only in Room mode',
  'transcript.searchPlaceholder': 'Search transcript',
  'transcript.searchAria': 'Search transcript',
  'transcript.ofCount': '{{found}} of {{total}}',
  'transcript.emptySearch': 'Nothing found for your request.',
  'transcript.empty': 'No text recognized.',
  'transcript.copied': 'Transcript copied to clipboard',
  'transcript.copyFailed': 'Could not copy: {{error}}',
  'transcript.copyError': 'Copy error: {{error}}',
  'summary.refresh': 'Refresh',
  'summary.save': 'Save',
  'summary.creating': 'Creating summary',
  'summary.creatingDesc': 'Analyzing only the current transcript content',
  'summary.createSummary': 'Create summary',
  'summary.failed': 'Could not create summary',
  'summary.retry': 'Retry',
  'summary.settings': 'Settings',
  'summary.emptyTitle': 'Gather the meeting takeaways',
  'summary.emptyDesc': 'OpenRouter will extract a brief summary, decisions, tasks, key questions, and chapters with timestamps.',
  'summary.estimating': 'Counting volume and cost…',
  'summary.volume': 'Volume',
  'summary.usual': 'Usually',
  'summary.cost': 'Cost',
  'summary.tokensApprox': '≈ {{tokens}} tokens. The model queue and repeated requests may increase time and price.',
  'summary.estimateUnavailable': 'Estimate temporarily unavailable',
  'summary.sentToCloud': 'The transcript will be sent to the selected cloud model',
  'summary.summary': 'Summary',
  'summary.summaryMissing': 'Summary not formed.',
  'summary.decisions': 'Decisions',
  'summary.none': 'Not recorded.',
  'summary.tasks': 'Tasks and owners',
  'summary.questions': 'Key questions',
  'summary.chapters': 'Meeting chapters',
  'summary.model': 'Model: {{model}}{{#if parts > 1}} · parts: {{parts}}{{/if}}',
  'summary.assignee': 'Owner: {{name}}',
  'summary.deadline': 'Deadline: {{date}}',
  'summary.free': 'Free',
  'summary.costUnknown': 'Price unknown',
  'summary.partOne': '{{value}} part',
  'summary.partFew': '{{value}} parts',
  'summary.partMany': '{{value}} parts',
  'summary.requestOne': '{{value}} request',
  'summary.requestFew': '{{value}} requests',
  'summary.requestMany': '{{value}} requests',
  'summary.sec': '{{value}} sec',
  'summary.min': '{{value}} min',
  'questions.welcome': 'What would you like to clarify?',
  'questions.welcomeDesc': 'Ask about decisions, deadlines, tasks, or any discussed topic.',
  'questions.sugDecisions': 'What decisions were made?',
  'questions.sugTasks': 'What tasks and to whom are assigned?',
  'questions.sugDeadlines': 'What deadlines were discussed?',
  'questions.answerLabel': 'Answer from transcript',
  'questions.searching': 'Searching answer in transcript',
  'questions.processed': 'Processed: {{done}}/{{total}}',
  'questions.failed': 'Could not get an answer',
  'questions.retry': 'Retry',
  'questions.placeholder': 'Ask something about this meeting…',
  'questions.send': 'Send question',
  'questions.hint': 'Enter — send · Shift+Enter — new line',
  'questions.evidenceTitle': 'Sources in transcript',
  'questions.notFound': 'OpenRouter',
  'questions.model': '{{model}}{{#if parts > 1}} · parts: {{parts}}{{/if}}',
  'rightbar.recording': 'Recording',
  'rightbar.recordingOn': 'Recording in progress',
  'rightbar.recordingPaused': 'Recording paused',
  'rightbar.saving': 'Saving recording…',
  'rightbar.startRecording': 'Start recording',
  'rightbar.useButtons': 'Use the buttons below',
  'rightbar.creatingWav': 'Creating WAV and preparing transcription',
  'rightbar.processing': 'Wait for processing to finish',
  'rightbar.pause': 'Pause',
  'rightbar.resume': 'Resume',
  'rightbar.stop': 'Stop',
  'rightbar.processingTitle': 'Processing',
  'rightbar.transcribing': 'Recognizing recording…',
  'rightbar.transcribeAgain': 'Transcribe again',
  'rightbar.transcribe': 'Transcribe recording',
  'rightbar.useLastWav': 'Use the last saved WAV',
  'rightbar.results': 'Results',
  'rightbar.savingTranscript': 'Saving transcript…',
  'rightbar.transcriptSaved': 'Transcript saved',
  'rightbar.saveTranscript': 'Save transcript',
  'rightbar.resaveHint': 'You can save again after changes',
  'rightbar.openFolder': 'Open results folder',
  'rightbar.analysisInSummary': 'Summary is created in the Summary tab',
  'rightbar.answerInQuestions': 'The answer appears in the Questions tab',
  'history.title': 'Meeting history',
  'history.subtitle': 'Saved transcripts and summaries from the results folder',
  'history.refresh': 'Refresh',
  'history.searchPlaceholder': 'Search by name or text',
  'history.savedCount': '{{count}} saved',
  'history.emptyTitle': 'History is empty',
  'history.emptyDesc': 'After saving a transcript, the meeting appears here automatically.',
  'history.noResultsTitle': 'Nothing found',
  'history.noResultsDesc': 'Try changing the search query.',
  'history.unknownDate': 'Unknown date',
  'history.openAria': 'Open meeting from {{date}}',
  'history.segments': '{{count}} seg.',
  'history.hasSummary': 'Summary',
  'history.noExcerpt': 'Transcript without a text fragment',
  'history.refreshFailed': 'Could not refresh history: {{error}}',
  'history.openFailed': 'Could not open meeting: {{error}}',
  'live.title': 'Live transcription',
  'live.copy': 'Copy text',
  'live.empty': 'Waiting for the first speech fragments…',
  'workspace.title': 'Meeting materials',
  'workspace.subtitle': '{{date}} · {{count}} segment(s) in transcript',
  'workspace.transcript': 'Transcript',
  'workspace.summary': 'Summary',
  'workspace.summaryCreating': 'Summary is being created',
  'workspace.summaryReady': 'Summary ready',
  'workspace.questions': 'Questions',
  'workspace.searchingAnswer': 'Searching for an answer',
  'remap.title': 'Who is who',
  'remap.apply': 'Apply',
  'remap.close': 'Close',
  'unit.gib': 'GiB',
  'unit.mib': 'MiB',
  'unit.kib': 'KiB',
  'number.thousand': '{{value}}k',
  'common.yes': 'Yes',
  'common.no': 'No',
};

const ru = {
  'status.idle': 'Готов',
  'status.recording': 'Статус: запись…',
  'status.paused': 'Статус: пауза',
  'status.savingWav': 'Статус: сохраняем WAV…',
  'status.savedRecording': 'Статус: запись сохранена',
  'status.saveError': 'Статус: ошибка сохранения записи',
  'status.transcribing': 'Статус: транскрипция…',
  'status.transcribingProgress': 'Статус: транскрипция… {{done}}/{{total}}',
  'status.transcriptionStarted': 'Транскрипция запущена…',
  'status.transcriptionError': 'Статус: ошибка транскрипции',
  'status.savedSegments': 'Статус: готово, сегментов: {{count}}',
  'status.analyzing': 'Статус: анализ встречи…',
  'status.analysisReady': 'Статус: резюме встречи готово',
  'status.analysisError': 'Статус: ошибка анализа',
  'status.questionReady': 'Статус: ответ готов',
  'status.questionError': 'Статус: ошибка ответа',
  'status.searchingAnswer': 'Статус: ищем ответ в транскрипте…',
  'status.remapDone': 'Статус: спикеры переназначены',
  'status.openedMeeting': 'Статус: открыта встреча {{stem}}',
  'status.savedFile': 'Статус: сохранено {{name}}',
  'warn.settingsLocked': 'Настройки заблокированы во время записи, сохранения, транскрибации, анализа или ответа на вопрос.',
  'warn.settingsSaveFailed': 'Не удалось сохранить настройки. Изменение действует только до закрытия приложения.',
  'warn.cloudEngine': 'Облачный движок: аудио отправляется на сервер Groq.',
  'warn.liveEngineFailed': 'Не удалось подготовить движок для живой транскрипции.',
  'warn.liveError': 'Ошибка живой транскрипции; запись будет обработана после остановки.',
  'warn.liveIntervalInvalid': 'Некорректное значение интервала живой транскрипции.',
  'warn.micNotRecorded': 'Микрофон не записывается; транскрипт будет неполным.',
  'warn.themNotRecorded': 'Системный звук не записан; транскрипт содержит только микрофон.',
  'warn.clearUnavailable': 'Очистка недоступна во время текущей операции.',
  'warn.devOnly': 'Только Open Router доступен сейчас; откройте его, чтобы настроить модель.',
  'error.transcriptionRunning': 'Транскрипция уже выполняется.',
  'error.keysFailed': 'Не удалось подготовить ключи: {{message}}',
  'error.stopRecordingFirst': 'Сначала остановите запись.',
  'error.waitTranscription': 'Дождитесь завершения транскрипции.',
  'error.noDataToSave': 'Нет данных для сохранения.',
  'error.noTranscript': 'Нет транскрипта для анализа.',
  'error.noOpenrouterKey': 'Добавьте ключ OpenRouter в настройках.',
  'error.waitCurrentOp': 'Дождитесь завершения текущей операции.',
  'error.noAnalysis': 'Нет резюме для сохранения.',
  'error.noTranscriptForQuestion': 'Нет транскрипта для вопроса.',
  'error.emptyQuestion': 'Введите вопрос.',
  'error.questionTooLong': 'Вопрос слишком длинный (максимум 2000 символов).',
  'error.recordingInProgress': 'Запись уже идёт.',
  'error.waitSavePrevious': 'Дождитесь сохранения предыдущей записи.',
  'error.waitTranscriptionStart': 'Дождитесь завершения транскрипции.',
  'error.waitAnalysis': 'Дождитесь завершения текущей обработки.',
  'error.waitQuestion': 'Дождитесь завершения текущей обработки.',
  'error.selectMic': 'Выберите микрофон.',
  'error.needLoopback': 'В режиме «Звонок» нужен источник системного звука.',
  'error.noChannelsCall': 'Нет одного из каналов для режима «Звонок».',
  'error.meetingNotFound': 'Встреча не найдена',
  'error.folderReadFailed': 'Не удалось прочитать папку записей: {{message}}',
  'error.deleteFailed': 'Не удалось удалить: {{names}}',
  'error.noSegmentsRemap': 'Нет сегментов для переназначения.',
  'error.saveFailed': 'Не удалось сохранить WAV: {{message}}',
  'error.unexpected': '{{message}}',
  'error.copyFailed': 'Ошибка копирования: {{message}}',
  'mode.call': 'Звонок (микрофон + системный звук)',
  'mode.room': 'Комната (диаризация)',
  'engine.local': 'Локально (WhisperX)',
  'engine.groq': 'Groq API',
  'device.auto': 'Авто —',
  'openrouter.randomModel': 'Автоматически — случайная бесплатная модель',
  'settings.title': 'Настройки',
  'settings.subtitle': 'Модели, доступы и поведение приложения',
  'settings.models': 'ИИ-модели',
  'settings.keys': 'API-ключи',
  'settings.app': 'Приложение',
  'settings.aiModels': 'ИИ-модели',
  'settings.apiKeys': 'API-ключи',
  'settings.application': 'Приложение',
  'settings.addOpenrouterFirst': 'Сначала добавьте ключ OpenRouter',
  'settings.modelForSummary': 'Модель для резюме и вопросов',
  'settings.modelReceivesTranscript': 'OpenRouter получает транскрипт только после вашего действия.',
  'settings.refreshModels': 'Обновить список моделей',
  'settings.selectModel': 'Выбрать модель',
  'settings.customModelId': 'Указать ID вручную…',
  'settings.freeModels': 'Бесплатные модели',
  'settings.paidModels': 'Платные — вход / выход за 1M токенов',
  'settings.outsideFilter': 'Текущая модель — вне фильтра',
  'settings.underFilter': 'Под фильтр: {{count}}',
  'settings.paidModel': 'Платная',
  'settings.paidModelNotice': 'Текущий тариф: ${{priceIn}} за 1M входных и ${{priceOut}} за 1M выходных токенов.',
  'settings.compatMode': 'Совместимый режим',
  'settings.strictJsonNote': 'Строгий JSON не заявлен. Ответ проверяется автоматически, но иногда запрос потребуется повторить.',
  'settings.privacyTitle': 'Приватность OpenRouter',
  'settings.privacyAllowed': 'Провайдеру разрешено хранить данные и использовать их для обучения.',
  'settings.privacyDenied': 'Хранение и обучение у провайдера запрещены.',
  'settings.allowStorageTraining': 'Разрешить хранение и обучение',
  'settings.privacyLink': 'Настройки приватности OpenRouter',
  'settings.providerSoon': 'Этот провайдер появится в будущих версиях. Сейчас доступен только Open Router — откройте его, чтобы настроить модель для резюме и вопросов.',
  'settings.apiKeysIntro': 'Ключи хранятся локально на этом компьютере и не попадают в транскрипты.',
  'settings.openrouter': 'OpenRouter',
  'settings.openrouterDesc': 'Резюме и вопросы по транскрипту',
  'settings.groq': 'Groq',
  'settings.groqDesc': 'Быстрая облачная транскрибация',
  'settings.huggingface': 'Hugging Face',
  'settings.huggingfaceDesc': 'Разделение говорящих в режиме «Комната»',
  'settings.saved': 'Сохранён',
  'settings.notAdded': 'Не добавлен',
  'settings.saveAndVerify': 'Сохранить и проверить',
  'settings.verifyOnly': 'Только проверить',
  'settings.keyDeleted': 'Ключ удалён',
  'settings.reveal': 'Показать ключ',
  'settings.hide': 'Скрыть ключ',
  'settings.theme': 'Тема',
  'settings.themeDesc': 'Выберите комфортное оформление интерфейса.',
  'settings.dark': 'Тёмная',
  'settings.light': 'Светлая',
  'settings.deleteWav': 'Удалять исходные WAV',
  'settings.deleteWavDesc': 'После успешного сохранения транскрипта освобождать место на диске.',
  'settings.liveTranscription': 'Живая транскрипция',
  'settings.liveTranscriptionDesc': 'Показывать черновик расшифровки во время звонка (только режим «Звонок»).',
  'settings.liveOnlyCall': 'Живая транскрипция доступна только в режиме «Звонок».',
  'settings.liveInterval': 'Интервал частей живой транскрипции',
  'settings.liveIntervalDesc': 'Сколько секунд аудио накапливать перед следующей частичной расшифровкой (1–600).',
  'settings.interfaceLanguage': 'Язык интерфейса',
  'settings.interfaceLanguageDesc': 'Язык интерфейса приложения.',
  'settings.close': 'Закрыть',
  'settings.searchPlaceholder': 'Найти модель по названию или ID…',
  'settings.sortLabel': 'Сортировка',
  'settings.sortName': 'По названию',
  'settings.sortReliability': 'Сначала надёжные',
  'settings.sortContext': 'По контексту',
  'settings.sortPrice': 'По цене',
  'settings.all': 'Все',
  'settings.free': 'Бесплатные',
  'settings.paid': 'Платные',
  'settings.catalogError': 'Не удалось загрузить список моделей',
  'settings.verifying': 'Проверяем…',
  'settings.keysSaved': 'Ключи сохранены и проверены ✓',
  'settings.keysSavedIssues': 'Сохранено, но есть проблемы с ключами',
  'settings.verifyDone': 'Проверка завершена',
  'settings.saveError': 'Ошибка сохранения: {{error}}',
  'settings.checking': 'Проверяем…',
  'settings.autoFree': 'Автоматически — случайная бесплатная',
  'settings.currentModel': 'Используется сейчас',
  'settings.modelTypeFree': 'Бесплатная',
  'settings.modelTypePaid': 'Платная',
  'settings.modelId': 'Идентификатор модели',
  'settings.paidModelWarning': 'Платная модель',
  'settings.pricePer1MIn': 'Текущий тариф: ${{price}} вход за 1M токенов.',
  'settings.pricePer1MOut': '${{price}} выход за 1M токенов.',
  'settings.checkActualPrice': 'Проверьте актуальную цену выбранного ID на OpenRouter.',
  'settings.strictJson': 'Строгий JSON не заявлен.',
  'settings.confirmPaidTitle': 'Платная модель',
  'settings.confirmPaidBody': 'Вы выбрали платную модель OpenRouter. ${{priceIn}} за 1M входных и ${{priceOut}} за 1M выходных токенов.\n\nРезюме и ответы на вопросы будут расходовать баланс. Продолжить?',
  'settings.confirmDataTraining': 'Провайдер модели сможет хранить отправленный транскрипт и использовать его для обучения моделей. Разрешить?',
  'settings.privacyModeOn': 'Обработка данных провайдерами разрешена',
  'settings.privacyModeOff': 'Включён приватный режим OpenRouter',
  'recorder.mic': 'Микрофон',
  'recorder.systemSound': 'Системный звук',
  'recorder.noData': 'Нет данных',
  'recorder.weakSignal': 'Слабый сигнал',
  'recorder.recording': 'Идёт запись…',
  'recorder.paused': 'Пауза',
  'recorder.saving': 'Сохраняем WAV…',
  'recorder.processing': 'Обрабатываем запись…',
  'recorder.pressToRecord': 'Нажмите, чтобы записать',
  'recorder.transcriptionFailed': 'Транскрипция не завершена',
  'recorder.unknownError': 'Произошла неизвестная ошибка.',
  'recorder.retry': 'Повторить',
  'recorder.newRecording': '● Новая запись',
  'recorder.minimize': 'Свернуть',
  'recorder.ariaRecord': 'Запись',
  'sidebar.nav': 'Основные разделы',
  'sidebar.settings': 'Настройки',
  'sidebar.lockedHint': 'Недоступно во время записи или обработки',
  'sidebar.recording': 'Запись',
  'sidebar.history': 'История встреч',
  'sidebar.mode': 'Режим',
  'sidebar.engine': 'Движок',
  'sidebar.model': 'Модель',
  'sidebar.language': 'Язык',
  'sidebar.devices': 'Устройства',
  'sidebar.refresh': 'Обновить',
  'sidebar.mic': 'Микрофон',
  'sidebar.systemSound': 'Системный звук',
  'sidebar.sourceRecordings': 'Исходные записи',
  'sidebar.storageMeta': '{{count}} WAV · лимит предупреждения {{limit}}',
  'sidebar.storageWarning': 'Папка записей превышает 5 ГиБ. Очистите: {{path}}',
  'sidebar.cleanupWav': 'Очистить WAV',
  'sidebar.apiKeysHint': 'Управление ключами — в окне «Настройки» (кнопка слева в верхнем меню).',
  'sidebar.confirmClear': 'Удалить {{count}} WAV-файл(а/ов) ({{bytes}}) из папки?\n\n{{path}}\n\nГотовые TXT и JSON не будут удалены.',
  'sidebar.clearedWav': 'Удалено WAV: {{deleted}}, освобождено {{freed}}',
  'sidebar.clearFailed': 'Не удалось очистить папку записей.',
  'topbar.minimize': 'Свернуть',
  'topbar.close': 'Закрыть',
  'transcript.newRecording': 'Новая запись',
  'transcript.copy': 'Копировать',
  'transcript.whoIsWho': 'Кто есть кто',
  'transcript.onlyRoom': 'Доступно только в режиме «Комната»',
  'transcript.searchPlaceholder': 'Поиск по транскрипту',
  'transcript.searchAria': 'Поиск по транскрипту',
  'transcript.ofCount': '{{found}} из {{total}}',
  'transcript.emptySearch': 'По вашему запросу ничего не найдено.',
  'transcript.empty': 'Текст не распознан.',
  'transcript.copied': 'Транскрипт скопирован в буфер',
  'transcript.copyFailed': 'Не удалось скопировать: {{error}}',
  'transcript.copyError': 'Ошибка копирования: {{error}}',
  'summary.refresh': 'Обновить',
  'summary.save': 'Сохранить',
  'summary.creating': 'Создаём резюме',
  'summary.creatingDesc': 'Анализируем только содержание текущего транскрипта',
  'summary.createSummary': 'Создать резюме',
  'summary.failed': 'Не удалось создать резюме',
  'summary.retry': 'Повторить',
  'summary.settings': 'Настройки',
  'summary.emptyTitle': 'Соберите итоги встречи',
  'summary.emptyDesc': 'OpenRouter выделит краткое содержание, решения, задачи, ключевые вопросы и главы с таймкодами.',
  'summary.estimating': 'Считаем объём и стоимость…',
  'summary.volume': 'Объём',
  'summary.usual': 'Обычно',
  'summary.cost': 'Стоимость',
  'summary.tokensApprox': '≈ {{tokens}} токенов. Очередь модели и повторные запросы могут увеличить время и цену.',
  'summary.estimateUnavailable': 'Оценка временно недоступна',
  'summary.sentToCloud': 'Транскрипт будет отправлен выбранной облачной модели',
  'summary.summary': 'Краткое содержание',
  'summary.summaryMissing': 'Краткое содержание не сформировано.',
  'summary.decisions': 'Решения',
  'summary.none': 'Не зафиксированы.',
  'summary.tasks': 'Задачи и ответственные',
  'summary.questions': 'Ключевые вопросы',
  'summary.chapters': 'Главы встречи',
  'summary.model': 'Модель: {{model}}{{#if parts > 1}} · частей: {{parts}}{{/if}}',
  'summary.assignee': 'Ответственный: {{name}}',
  'summary.deadline': 'Срок: {{date}}',
  'summary.free': 'Бесплатно',
  'summary.costUnknown': 'Цена неизвестна',
  'summary.partOne': '{{value}} часть',
  'summary.partFew': '{{value}} части',
  'summary.partMany': '{{value}} частей',
  'summary.requestOne': '{{value}} запрос',
  'summary.requestFew': '{{value}} запроса',
  'summary.requestMany': '{{value}} запросов',
  'summary.sec': '{{value}} сек',
  'summary.min': '{{value}} мин',
  'questions.welcome': 'Что хотите уточнить?',
  'questions.welcomeDesc': 'Спросите о решениях, сроках, задачах или любом обсуждавшемся вопросе.',
  'questions.sugDecisions': 'Какие решения были приняты?',
  'questions.sugTasks': 'Какие задачи и кому назначены?',
  'questions.sugDeadlines': 'Какие сроки обсуждались?',
  'questions.answerLabel': 'Ответ по транскрипту',
  'questions.searching': 'Ищем ответ в транскрипте',
  'questions.processed': 'Обработано: {{done}}/{{total}}',
  'questions.failed': 'Не удалось получить ответ',
  'questions.retry': 'Повторить',
  'questions.placeholder': 'Спросите что-нибудь об этой встрече…',
  'questions.send': 'Отправить вопрос',
  'questions.hint': 'Enter — отправить · Shift+Enter — новая строка',
  'questions.evidenceTitle': 'Источники в транскрипте',
  'questions.notFound': 'OpenRouter',
  'questions.model': '{{model}}{{#if parts > 1}} · частей: {{parts}}{{/if}}',
  'rightbar.recording': 'Запись',
  'rightbar.recordingOn': 'Запись идёт',
  'rightbar.recordingPaused': 'Запись на паузе',
  'rightbar.saving': 'Сохраняем запись…',
  'rightbar.startRecording': 'Начать запись',
  'rightbar.useButtons': 'Используйте кнопки ниже',
  'rightbar.creatingWav': 'Создаём WAV и готовим транскрипцию',
  'rightbar.processing': 'Дождитесь завершения обработки',
  'rightbar.pause': 'Пауза',
  'rightbar.resume': 'Продолжить',
  'rightbar.stop': 'Стоп',
  'rightbar.processingTitle': 'Обработка',
  'rightbar.transcribing': 'Распознаём запись…',
  'rightbar.transcribeAgain': 'Транскрибировать заново',
  'rightbar.transcribe': 'Транскрибировать запись',
  'rightbar.useLastWav': 'Использовать последний сохранённый WAV',
  'rightbar.results': 'Результаты',
  'rightbar.savingTranscript': 'Сохраняем транскрипт…',
  'rightbar.transcriptSaved': 'Транскрипт сохранён',
  'rightbar.saveTranscript': 'Сохранить транскрипт',
  'rightbar.resaveHint': 'Можно сохранить повторно после изменений',
  'rightbar.openFolder': 'Открыть папку результатов',
  'rightbar.analysisInSummary': 'Резюме создаётся во вкладке «Резюме»',
  'rightbar.answerInQuestions': 'Ответ появится во вкладке «Вопросы»',
  'history.title': 'История встреч',
  'history.subtitle': 'Сохранённые транскрипты и резюме из папки результатов',
  'history.refresh': 'Обновить',
  'history.searchPlaceholder': 'Поиск по названию или тексту',
  'history.savedCount': '{{count}} сохранено',
  'history.emptyTitle': 'История пока пуста',
  'history.emptyDesc': 'После сохранения транскрипта встреча появится здесь автоматически.',
  'history.noResultsTitle': 'Ничего не найдено',
  'history.noResultsDesc': 'Попробуйте изменить поисковый запрос.',
  'history.unknownDate': 'Дата неизвестна',
  'history.openAria': 'Открыть встречу от {{date}}',
  'history.segments': '{{count}} сегм.',
  'history.hasSummary': 'Резюме',
  'history.noExcerpt': 'Транскрипт без текстового фрагмента',
  'history.refreshFailed': 'Не удалось обновить историю: {{error}}',
  'history.openFailed': 'Не удалось открыть встречу: {{error}}',
  'live.title': 'Живая транскрипция',
  'live.copy': 'Копировать текст',
  'live.empty': 'Ожидаем первые фрагменты речи…',
  'workspace.title': 'Материалы встречи',
  'workspace.subtitle': '{{date}} · {{count}} сегмент(ов) в транскрипте',
  'workspace.transcript': 'Транскрипт',
  'workspace.summary': 'Резюме',
  'workspace.summaryCreating': 'Резюме создаётся',
  'workspace.summaryReady': 'Резюме готово',
  'workspace.questions': 'Вопросы',
  'workspace.searchingAnswer': 'Ищем ответ',
  'remap.title': 'Кто есть кто',
  'remap.apply': 'Применить',
  'remap.close': 'Закрыть',
  'unit.gib': 'ГиБ',
  'unit.mib': 'МиБ',
  'unit.kib': 'КиБ',
  'number.thousand': '{{value}} тыс.',
  'common.yes': 'Да',
  'common.no': 'Нет',
};

export const messages = { en, ru };

export const locale = writable('en');

function interpolate(template, params) {
  if (!params) return template;
  return template.replace(/\{\{(\w+)\}\}/g, (_, name) =>
    params[name] === undefined ? '' : String(params[name])
  );
}

export function t(key, params) {
  const lang = locale.get ? undefined : undefined; // placeholder; real lang from store below
  return translateKey(key, params);
}

// Internal: resolve against current locale store value.
import { get } from 'svelte/store';
function currentLang() {
  return messages[localeValue()] ? localeValue() : 'en';
}
function localeValue() {
  try { return get(locale); } catch { return 'en'; }
}
function translateKey(key, params) {
  const lang = currentLang();
  const table = messages[lang] || messages.en;
  const value = table[key];
  if (value === undefined) {
    // Fall back to English, then to the key itself so missing keys stay visible.
    if (lang !== 'en' && messages.en[key] !== undefined) return interpolate(messages.en[key], params);
    return key;
  }
  return interpolate(value, params);
}

// Plural-aware translation. For count==1 uses `.one`, else `.other` for en;
// for ru uses the standard 1 / 2-4 / 5+ rule selecting `.one`/`.few`/`.many`.
export function nt(key, count, params) {
  const p = { ...(params || {}), value: count };
  let suffix;
  if (localeValue() === 'ru') {
    const n = Math.abs(Number(count) || 0);
    const lastTwo = n % 100, last = n % 10;
    if (last === 1 && lastTwo !== 11) suffix = '.one';
    else if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) suffix = '.few';
    else suffix = '.many';
  } else {
    suffix = Number(count) === 1 ? '.one' : '.other';
  }
  return translateKey(key + suffix, p);
}

// Unwrap a backend message payload {key, params} into a display string.
export function msg(payload) {
  if (payload && typeof payload === 'object' && payload.key) {
    return translateKey(payload.key, payload.params || {});
  }
  return typeof payload === 'string' ? payload : '';
}

export function applyLocale(lang) {
  if (!messages[lang]) lang = 'en';
  locale.set(lang);
  if (typeof document !== 'undefined') document.documentElement.lang = lang;
}

export function initLocale(value) {
  applyLocale(value || 'en');
}
```
Note: the `t` export above is a thin alias to `translateKey` bound to the live store; replace its body with `return translateKey(key, params);` (the placeholder lines are removed).

- [ ] **Step 2: Sanity import (after build)**
```bash
cd frontend && npx vite build 2>&1 | tail -5
```
Expected: build succeeds.
- [ ] **Step 3: Commit**
```bash
git add frontend/src/lib/i18n.js
git commit -m "feat: add frontend i18n core with en/ru dictionary"
```

## Task 4: Backend — keys instead of Russian text

**Files:** Modify `gui/web_api.py`.

**Interfaces:** `get_initial_state()` now returns `ui_language` and `mode`/`engine` as keys; `mode_values`/`engine_values` as key lists; `mic_values`/`loopback_values` as `[{name, automatic}]`. `set_mode`/`set_engine` accept keys. New `set_ui_language`. All `_put("warn"|"error"|"status"|"capture_warning")` calls use `{"key": ..., "params": ...}`. Many method-return `error=` strings become `{"key":..., "params":...}`.

- [ ] **Step 1: `get_initial_state`**
Replace the `mode`/`engine`/`mode_values`/`engine_values` lines:
```python
            "mode": self.settings.mode,
            "engine": self.settings.engine,
            "model": (...),
            "language": self.settings.language,
            ...
            "mode_values": [m.key for m in MODES],
            "engine_values": [e.key for e in ENGINES],
            ...
            "ui_language": self.settings.ui_language,
```
- [ ] **Step 2: device lists as objects**
In `_device_state`:
```python
            "mic_values": [{"name": c.label, "automatic": False} for c in self._input_choices],
            "loopback_values": [{"name": c.label, "automatic": c.automatic} for c in self._loopback_choices],
            "mic": self._current_device_label("mic"),
            "loopback": self._current_device_label("loopback"),
```
Keep `_current_device_label` returning the OS label string (used for matching). In `_populate_devices`, change the "Авто — " prefix builders: keep `label=f"Авто — {current.label}"` (the OS name is inside; the frontend renders `t('device.auto') + name`, so store only the OS name in `DeviceChoice.label` and set `automatic=True`). Adjust `DeviceChoice` creation so the automatic entry label is the plain OS name:
```python
        if loopbacks:
            current = loopbacks[0]
            self._loopback_choices = [
                DeviceChoice(label=current.label, info=current, automatic=True),
                *[DeviceChoice(label=d.label, info=d) for d in loopbacks],
            ]
        else:
            self._loopback_choices = [DeviceChoice("— (нет loopback)", None)]
```
- [ ] **Step 3: `set_mode` / `set_engine` accept keys**
```python
    def set_mode(self, value: str) -> None:
        if self._reject_locked_configuration():
            return
        if value not in {m.key for m in MODES}:
            self._put("error", {"key": "error.unexpected", "params": {"message": f"Неизвестный режим: {value!r}"}})
            return
        self.settings.mode = value
        self._persist_settings()
```
Similarly `set_engine` validates against `ENGINES` keys, and `_model_values` stays keyed by engine; `set_model` unchanged.
- [ ] **Step 4: new `set_ui_language`**
```python
    def set_ui_language(self, value: str) -> None:
        if value not in {"en", "ru"}:
            return
        self.settings.ui_language = value
        self._persist_settings()
```
- [ ] **Step 5: Convert user-facing messages to keys**
Replace every `_put("status", "Статус: ...")` with `self._put("status", {"key": "status.***"})` (and `params` where interpolated, e.g. `{"key": "status.openedMeeting", "params": {"stem": self._last_stem}}`). Convert all `warn`/`error` `_put` calls and all `return {"ok": False, "error": "..."}` dicts to `{"ok": False, "error": {"key": "...", "params": {...}}}`. Convert `_stream_health` messages:
```python
        if count == 0 and elapsed >= MISSING_CALLBACK_GRACE_SECONDS:
            state, message = "missing", {"key": "recorder.noData"}
        elif elapsed >= QUIET_SIGNAL_GRACE_SECONDS and _dbfs(recent_peak) < QUIET_SIGNAL_DBFS:
            state, message = "silent", {"key": "recorder.weakSignal"}
        else:
            state, message = "ok", {"key": "recorder.ok", "params": {}} if count else (..., {"key": "recorder.waiting"})
```
and `_warning_from_health` returns `{"key": "warn.micNotRecorded"}` / `{"key": "warn.themNotRecorded"}`. `_set_capture_warning` already forwards the payload, so it now forwards the key dict.
- [ ] **Step 6: Run backend tests**
```bash
pytest tests -v
```
Expected: existing tests that asserted exact Russian strings need updating (Task 20). At minimum, import/collection must pass.
- [ ] **Step 7: Commit**
```bash
git add gui/web_api.py
git commit -m "feat: backend emits message keys instead of Russian text"
```

## Task 5: `bridge.js` — translate events + method errors

**Files:** Modify `frontend/src/lib/bridge.js`.

**Interfaces:** Uses `t`/`msg` from `i18n.js`. `applyEvent` translates `status`/`warn`/`error`/`capture_warning`/`analysis_error`/`question_error`/`progress`/`done`. Dev API uses keys.

- [ ] **Step 1: Add imports + helpers**
At top: `import { t, msg, initLocale } from './i18n.js';`
Add helper:
```js
function tr(payload) { return msg(payload); }
```
- [ ] **Step 2: Translate event kinds in `applyEvent`**
```js
    case 'status': status.set(typeof ev.payload === 'string' ? ev.payload : tr(ev.payload)); break;
    case 'capture_warning': captureWarning.set(tr(ev.payload) || ''); break;
    case 'progress':
      status.set(t('status.transcribingProgress', { done: ev.payload[0], total: ev.payload[1] }));
      break;
    case 'warn': showToast(tr(ev.payload), 'warn'); break;
    case 'error': {
      const text = tr(ev.payload);
      transcriptionError.set(ev.payload && typeof ev.payload === 'object' ? text : '');
      showToast(text, 'error');
      break;
    }
    case 'analysis_error': {
      const text = ev.payload ? tr(ev.payload) : '';
      analysisError.set(text); if (text) showToast(text, 'error'); break;
    }
    case 'question_error': {
      const text = ev.payload ? tr(ev.payload) : '';
      questionError.set(text); if (text) showToast(text, 'error'); break;
    }
    case 'done': {
      transcriptSaveState.set('idle');
      transcript.set(ev.payload[1]);
      transcriptMode.set(ev.payload[2]);
      transcriptionError.set('');
      hasTranscript.set(ev.payload[1].length > 0);
      transcriptionState.set('ready');
      status.set(t('status.savedSegments', { count: ev.payload[1].length }));
      meetingTab.set('transcript'); transcriptFocus.set(null);
      currentMeeting.set({ stem: ev.payload[0] }); view.set('transcript');
      break;
    }
```
- [ ] **Step 3: Dev API uses keys**
In `installDevApi`, replace the Russian literals:
```js
    mode: 'call', engine: 'local',
    mode_values: ['call', 'room'],
    engine_values: ['local', 'groq'],
    mic_values: [{ name: 'Микрофон (по умолчанию)', automatic: false }],
    loopback_values: [{ name: 'Системный звук (по умолчанию)', automatic: true }],
    mic: 'Микрофон (по умолчанию)',
    loopback: 'Системный звук (по умолчанию)',
```
and `list_devices` returns the same object shape. The random-model `name` becomes `t('openrouter.randomModel')` — but dev API runs before init; use the raw English `'Automatically — random free model'` or import `t` and call `t('openrouter.randomModel')`. Use `t('openrouter.randomModel')` (i18n is imported). `load_meeting` error → `error: { key: 'error.meetingNotFound' }`. The sample `excerpt`/`text`/`summary` strings stay as data (transcript content, not UI).
- [ ] **Step 4: init locale**
In `init()`, after `settings.set(...)`, call `initLocale(s.ui_language)`.
- [ ] **Step 5: Commit**
```bash
git add frontend/src/lib/bridge.js
git commit -m "feat: translate bridge events and method errors via i18n"
```

## Task 6: `store.js` key-based defaults

**Files:** Modify `frontend/src/lib/store.js`.

- [ ] **Step 1: Default `mode`/`engine` to keys; status to key-free default**
```js
export const settings = writable({
  version: '0.1.0-alpha.49',
  mode: 'call',
  engine: 'local',
  model: 'medium',
  language: 'auto',
  delete_wav_after: false,
  theme: 'dark',
  live_transcription: false,
  live_chunk_seconds: 30.0,
  mode_values: ['call', 'room'],
  engine_values: ['local', 'groq'],
  model_values: [],
  language_values: ['auto', 'ru', 'en'],
  mic_values: [{ name: 'Микрофон (по умолчанию)', automatic: false }],
  loopback_values: [{ name: 'Системный звук (по умолчанию)', automatic: true }],
  mic: 'Микрофон (по умолчанию)',
  loopback: 'Системный звук (по умолчанию)',
  loopback_auto: true,
  openrouter_model: 'openrouter/free',
  openrouter_allow_data_collection: false,
  ui_language: 'en',
});
export const status = writable('');
export const devices = writable({ mic_values: [], loopback_values: [], mic: '', loopback: '', loopback_auto: true });
```
- [ ] **Step 2: `liveActive` uses key, not label**
```js
export const liveActive = derived(
  [settings, recState],
  ([$settings, $recState]) => {
    const isCall = $settings.mode === 'call';
    return Boolean($settings.live_transcription) && $recState === 'recording' && isCall;
  }
);
```
- [ ] **Step 3: Commit**
```bash
git add frontend/src/lib/store.js
git commit -m "feat: store defaults use UI-language keys"
```

## Task 7: `SettingsDialog.svelte` — language selector + translate

**Files:** Modify `frontend/src/components/SettingsDialog.svelte`.

**Interfaces:** Consumes `t` from `i18n.js`; binds `ui_language`; calls new `set_ui_language`.

- [ ] **Step 1: import `t`, `UI_LANGUAGES`, `applyLocale`**
```js
import { t, UI_LANGUAGES, applyLocale } from '../lib/i18n.js';
```
- [ ] **Step 2: Add a `setUiLanguage` handler**
```js
  function setUiLanguage(value) {
    settings.update((s) => ({ ...s, ui_language: value }));
    applyLocale(value);
    call('set_ui_language', value);
  }
```
- [ ] **Step 3: Add the language selector in the App (`app`) section** (before the Theme card):
```svelte
              <div class="preference-card">
                <div>
                  <strong>{t('settings.interfaceLanguage')}</strong>
                  <span>{t('settings.interfaceLanguageDesc')}</span>
                </div>
                <div class="seg" aria-label={t('settings.interfaceLanguage')}>
                  {#each UI_LANGUAGES as lang}
                    <button class:active={$settings.ui_language === lang.key} on:click={() => setUiLanguage(lang.key)}>{lang.label}</button>
                  {/each}
                </div>
              </div>
```
- [ ] **Step 4: Replace every Russian literal with `t('...')`** using the key list in the central dictionary. Representative examples:
  - `Настройки` → `{t('settings.title')}`; subtitle → `{t('settings.subtitle')}`; nav buttons `ИИ-модели`→`{t('settings.aiModels')}` etc.; `Приложение`→`{t('settings.application')}`.
  - `close` aria/button → `{t('settings.close')}`; `search placeholder` → `{t('settings.searchPlaceholder')}`; sort labels → `t('settings.sortName')` etc.
  - Model section: `Модель для резюме и вопросов`→`{t('settings.modelForSummary')}`, `OpenRouter получает…`→`{t('settings.modelReceivesTranscript')}`, `Бесплатные модели`→`{t('settings.freeModels')}`, `Платные — …`→`{t('settings.paidModels')}`, `Текущая модель — вне фильтра`→`{t('settings.outsideFilter')}`, `Под фильтр: …`→`t('settings.underFilter', {count: freeModels.length + paidModels.length})`, `Автоматически — случайная бесплатная` (option) → `t('openrouter.randomModel')`, `Указать ID вручную…`→`{t('settings.customModelId')}`.
  - `paidModelMessage`/`confirmPaidModel` → use `t('settings.confirmPaidBody', {priceIn, priceOut})` and `t('settings.confirmPaidTitle')`; privacy confirm → `t('settings.confirmDataTraining')`; data-collection toasts → `t('settings.privacyModeOn')`/`t('settings.privacyModeOff')`.
  - Keys section labels → `t('settings.apiKeysIntro')`, `t('settings.openrouter')`, `t('settings.groq')`, `t('settings.huggingface')`, `t('settings.saved')`/`t('settings.notAdded')`, `t('settings.saveAndVerify')`, `t('settings.verifyOnly')`, `t('settings.keyDeleted')`, toasts `Ошибка сохранения: …`→`t('settings.saveError', {error: r.error})`, `Ключи сохранены и проверены ✓`→`t('settings.keysSaved')`, etc.
  - App section: `Тема`→`t('settings.theme')`, `Тёмная`/`Светлая`→`t('settings.dark')`/`t('settings.light')`, `Удалять исходные WAV`→`t('settings.deleteWav')`, `Живая транскрипция`→`t('settings.liveTranscription')`, `Живая транскрипция доступна только в режиме «Звонок».`→`t('settings.liveOnlyCall')`, `Интервал частей живой транскрипции`→`t('settings.liveInterval')`.
  - The random-model default name: replace `'Автоматически — случайная бесплатная модель'` (line ~55) with `t('openrouter.randomModel')`; replace `paidModelMessage`/`modelLabel` Russian fragments (`бесплатно`, `Тариф этой модели…`, `Вы выбрали платную модель…`) with `t('settings.free')` / `t('settings.paidModelNotice', {priceIn, priceOut})` / `t('settings.confirmPaidBody', {priceIn, priceOut})`.
- [ ] **Step 5: Build + lint**
```bash
cd frontend && npx vite build 2>&1 | tail -5
```
- [ ] **Step 6: Commit**
```bash
git add frontend/src/components/SettingsDialog.svelte
git commit -m "feat: Settings - interface language selector + i18n"
```

## Task 8: `Recorder.svelte`

**Files:** Modify `frontend/src/components/Recorder.svelte`.

- [ ] **Step 1: import `t`** and translate:
  - `stateLabel`: `return 'Нет данных'`→`return t('recorder.noData')`; `'Слабый сигнал'`→`t('recorder.weakSignal')`; `return channel.message` (now a key dict) → `return t(channel.message.key, channel.message.params)`.
  - `aria-label="Запись"`→`{t('recorder.ariaRecord')}`.
  - channel heads `Микрофон`→`{t('recorder.mic')}`, `Системный звук`→`{t('recorder.systemSound')}`.
  - hint: replace the inline ternary string with `t(recording ? 'recorder.recording' : paused ? 'recorder.paused' : saving ? 'recorder.saving' : transcribing ? 'recorder.processing' : 'recorder.pressToRecord')`.
  - `Транскрипция не завершена`→`{t('recorder.transcriptionFailed')}`; `Произошла неизвестная ошибка.`→`{t('recorder.unknownError')}`; `Повторить`→`{t('recorder.retry')}`; `● Новая запись`→`{t('recorder.newRecording')}`.
- [ ] **Step 2: Build** `npx vite build`; **Step 3: Commit** `git commit -m "feat: Recorder i18n"`.

## Task 9: `Sidebar.svelte`

**Files:** Modify `frontend/src/components/Sidebar.svelte`.

- [ ] **Step 1: import `t`**; translate labels: `Основные разделы`→`t('sidebar.nav')`, `Настройки`→`t('sidebar.settings')`, `Запись`→`t('sidebar.recording')`, `История встреч`→`t('sidebar.history')`, `Режим`→`t('sidebar.mode')`, `Движок`→`t('sidebar.engine')`, `Модель`→`t('sidebar.model')`, `Язык`→`t('sidebar.language')`, `Устройства`→`t('sidebar.devices')`, `Обновить`→`t('sidebar.refresh')`, `Микрофон`→`t('sidebar.mic')`, `Системный звук`→`t('sidebar.systemSound')`, `Исходные записи`→`t('sidebar.sourceRecordings')`, `Очистить WAV`→`t('sidebar.cleanupWav')`, `API-ключи`→`t('sidebar.apiKeysHint')` (the hint card), locked title → `t('sidebar.lockedHint')`.
- [ ] **Step 2: mode/engine selects** now bind to keys; `{#each m.mode_values as v}<option value={v}>{t('mode.' + v)}</option>{/each}` and similarly `engine_values`→`t('engine.' + v)`. The `language` select stays codes.
- [ ] **Step 3: device selects** use object lists: `{#each $devices.mic_values as d}<option value={d.name}>{d.automatic ? t('device.auto') + ' ' + d.name : d.name}</option>{/each}`. `selectLoopback` must set `loopback_auto = value.automatic` (value is now the object) — update handlers:
```js
  function selectMic(value) {
    const loopback = $devices.loopback;
    devices.update((d) => ({ ...d, mic: value.name }));
    call('set_devices', value.name, loopback);
  }
  function selectLoopback(value) {
    const mic = $devices.mic;
    devices.update((d) => ({ ...d, loopback: value.name, loopback_auto: value.automatic }));
    call('set_devices', mic, value.name);
  }
```
- [ ] **Step 4: formatBytes units** use `t('unit.gib'|'unit.mib'|'unit.kib')`. Storage meta → `t('sidebar.storageMeta', {count: $storage.count, limit: formatBytes($storage.limit_bytes)})`. Storage warning → `t('sidebar.storageWarning', {path: $storage.path})`. `clearWavs` confirm → `window.confirm(t('sidebar.confirmClear', {count, bytes: formatBytes(current.bytes), path: current.path}))`; toast → `t('sidebar.clearedWav', {deleted: result.deleted, freed: formatBytes(result.freed_bytes)})` / `t('sidebar.clearFailed')`.
- [ ] **Step 5: Build + commit** `git commit -m "feat: Sidebar i18n"`.

## Task 10: `TopBar.svelte`

**Files:** Modify `frontend/src/components/TopBar.svelte`.

- [ ] **Step 1:** `title="Свернуть"`→`title={t('topbar.minimize')}`, `aria-label="Свернуть"`→`aria-label={t('topbar.minimize')}`; same for `Закрыть`→`t('topbar.close')`. Import `t`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: TopBar i18n"`.

## Task 11: `TranscriptView.svelte`

**Files:** Modify `frontend/src/components/TranscriptView.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `Новая запись`→`t('transcript.newRecording')`, `Копировать`→`t('transcript.copy')`, `Кто есть кто`→`t('transcript.whoIsWho')`, `title={$transcriptMode === 'room' ? '' : 'Доступно только в режиме «Комната»'}`→`title={$transcriptMode === 'room' ? '' : t('transcript.onlyRoom')}`, search placeholder/aria → `t('transcript.searchPlaceholder')`/`t('transcript.searchAria')`, `{query ? 'По вашему запросу ничего не найдено.' : 'Текст не распознан.'}`→`query ? t('transcript.emptySearch') : t('transcript.empty')`, `{filtered.length} из {$transcript.length}`→`t('transcript.ofCount', {found: filtered.length, total: $transcript.length})`.
- [ ] **Step 2:** `copyTranscript` toasts → `t('transcript.copied')` / `t('transcript.copyFailed', {error: result?.error || 'неизвестно'})` / `t('transcript.copyError', {error})`.
- [ ] **Step 3: Build + commit** `git commit -m "feat: TranscriptView i18n"`.

## Task 12: `SummaryView.svelte`

**Files:** Modify `frontend/src/components/SummaryView.svelte`.

- [ ] **Step 1:** Import `t`, `nt`. Translate all chrome strings using the `summary.*` keys (refresh/save/create/empty/sections/errors). Examples: `Обновить`→`t('summary.refresh')`, `Сохранить`→`t('summary.save')`, `Создаём резюме`→`t('summary.creating')`, `Анализируем только…`→`t('summary.creatingDesc')`, `Соберите итоги встречи`→`t('summary.emptyTitle')`, `OpenRouter выделит…`→`t('summary.emptyDesc')`, `Считаем объём и стоимость…`→`t('summary.estimating')`, `Объём`→`t('summary.volume')`, `Обычно`→`t('summary.usual')`, `Стоимость`→`t('summary.cost')`, `≈ … токенов. …`→`t('summary.tokensApprox', {tokens: tokenRange()})`, `Оценка временно недоступна`→`t('summary.estimateUnavailable')`, `Транскрипт будет отправлен…`→`t('summary.sentToCloud')`, `Краткое содержание`→`t('summary.summary')`, `Решения`→`t('summary.decisions')`, `Задачи и ответственные`→`t('summary.tasks')`, `Ключевые вопросы`→`t('summary.questions')`, `Главы встречи`→`t('summary.chapters')`, `Не зафиксированы.`→`t('summary.none')`, `Краткое содержание не сформировано.`→`t('summary.summaryMissing')`, `Модель: …`→`t('summary.model', {model: $analysis.model_name || $analysis.model || t('common.no'), parts: $analysis.parts})`, `Ответственный: …`→`t('summary.assignee', {name: item.assignee})`, `Срок: …`→`t('summary.deadline', {date: item.deadline})`.
- [ ] **Step 2:** `compactNumber` `тыс.`→`t('number.thousand', {value})`; `timeValue` `сек`/`мин`→`t('summary.sec',{value})`/`t('summary.min',{value})`; `partLabel`/`requestLabel` → `nt('summary.part', value)` / `nt('summary.request', value)` (drop the inline Russian plural logic). `costRange` `Бесплатно`→`t('summary.free')`, `Цена неизвестна`→`t('summary.costUnknown')`.
- [ ] **Step 3:** `showSettings` keyword check still works on the (now key-translated) `analysisError`? The backend sends `analysis_error` as a key dict; the `showSettings` heuristic looked for 'openrouter'/'privacy'/'настрой' substrings. Replace with: `showSettings = ($analysisError && (($analysisError.key||'') === 'error.noOpenrouterKey' || ($analysisError.key||'') === 'error.unexpected' && /privacy|настрой/i.test($analysisError.params?.message||'')))`. Keep the Settings button.
- [ ] **Step 4: Build + commit** `git commit -m "feat: SummaryView i18n"`.

## Task 13: `QuestionsView.svelte`

**Files:** Modify `frontend/src/components/QuestionsView.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `suggestions` array → `[t('questions.sugDecisions'), t('questions.sugTasks'), t('questions.sugDeadlines')]`; `Что хотите уточнить?`→`t('questions.welcome')`, `Спросите о решениях…`→`t('questions.welcomeDesc')`; `Ответ по транскрипту`→`t('questions.answerLabel')`; `Ищем ответ в транскрипте`→`t('questions.searching')`; `Обработано: …`→`t('questions.processed', {done, total})`; `Не удалось получить ответ`→`t('questions.failed')`; `Повторить`→`t('questions.retry')`; placeholder `Спросите что-нибудь…`→`t('questions.placeholder')`; `aria-label="Отправить вопрос"`→`t('questions.send')`; hint `Enter — отправить …`→`t('questions.hint')`; `Источники в транскрипте`→`t('questions.evidenceTitle')`; `OpenRouter` (model fallback)→`t('questions.notFound')`; model line → `t('questions.model', {model: item.answer.model_name || item.answer.model || t('questions.notFound'), parts: item.answer.parts})`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: QuestionsView i18n"`.

## Task 14: `RightSidebar.svelte`

**Files:** Modify `frontend/src/components/RightSidebar.svelte`.

- [ ] **Step 1:** Import `t`. Translate: section titles `Запись`→`t('rightbar.recording')`, `Обработка`→`t('rightbar.processingTitle')`, `Результаты`→`t('rightbar.results')`; the three `strong`/`small` blocks → `t('rightbar.recordingOn'|'recordingPaused'|'saving'|'startRecording'|'useButtons'|'creatingWav'|'processing'|'transcribing'|'transcribeAgain'|'transcribe'|'useLastWav'|'savingTranscript'|'transcriptSaved'|'saveTranscript'|'resaveHint')`; `Продолжить`/`Пауза`→`t('rightbar.resume')`/`t('rightbar.pause')`; `Стоп`→`t('rightbar.stop')`; `Открыть папку результатов`→`t('rightbar.openFolder')`; `Резюме создаётся во вкладке «Резюме»`→`t('rightbar.analysisInSummary')`; `Ответ появится во вкладке «Вопросы»`→`t('rightbar.answerInQuestions')`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: RightSidebar i18n"`.

## Task 15: `HistoryView.svelte`

**Files:** Modify `frontend/src/components/HistoryView.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `Дата неизвестна`→`t('history.unknownDate')`; toasts `Не удалось обновить историю.`/`Не удалось открыть встречу.` and error variants → `t('history.refreshFailed', {error})` / `t('history.openFailed', {error})`; `История встреч`→`t('history.title')`, `Сохранённые транскрипты…`→`t('history.subtitle')`, `Обновить`→`t('history.refresh')`, search placeholder/aria → `t('history.searchPlaceholder')`; `{{$meetings.length}} сохранено`→`t('history.savedCount', {count: $meetings.length})`; `История пока пуста`→`t('history.emptyTitle')`, desc → `t('history.emptyDesc')`; `Ничего не найдено`→`t('history.noResultsTitle')`, desc → `t('history.noResultsDesc')`; `Открыть встречу от …`→`t('history.openAria', {date: formatDate(meeting.saved_at)})`; `{{meeting.segment_count}} сегм.`→`t('history.segments', {count: meeting.segment_count})`; `Резюме`→`t('history.hasSummary')`; `Транскрипт без текстового фрагмента`→`t('history.noExcerpt')`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: HistoryView i18n"`.

## Task 16: `LivePanel.svelte`

**Files:** Modify `frontend/src/components/LivePanel.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `Живая транскрипция`→`t('live.title')`; `title="Копировать текст"`/`aria-label="Копировать текст"`→`t('live.copy')`; `Ожидаем первые фрагменты речи…`→`t('live.empty')`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: LivePanel i18n"`.

## Task 17: `MeetingWorkspace.svelte`

**Files:** Modify `frontend/src/components/MeetingWorkspace.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `Материалы встречи`→`t('workspace.title')`; subtitle `{{transcriptCount}} сегмент(ов)…`→`t('workspace.subtitle', {date: ..., count: transcriptCount})`; tabs `Транскрипт`→`t('workspace.transcript')`, `Резюме`→`t('workspace.summary')`, `Вопросы`→`t('workspace.questions')`; activity titles `Резюме создаётся`→`t('workspace.summaryCreating')`, `Резюме готово`→`t('workspace.summaryReady')`, `Ищем ответ`→`t('workspace.searchingAnswer')`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: MeetingWorkspace i18n"`.

## Task 18: `RemapDialog.svelte`

**Files:** Modify `frontend/src/components/RemapDialog.svelte`.

- [ ] **Step 1:** Import `t`. Translate: `Кто есть кто`→`t('remap.title')`; `Применить`→`t('remap.apply')`; close button aria/label → `t('remap.close')`.
- [ ] **Step 2: Build + commit** `git commit -m "feat: RemapDialog i18n"`.

## Task 19: `lib/recorder.js` + `lib/format.js` + `lib/meeting.js`

**Files:** Modify `frontend/src/lib/recorder.js`, `format.js`, `meeting.js`.

- [ ] **Step 1:** `recorder.js` — import `t`; translate toasts: `'Сохранено'/'Сохранена предыдущая версия транскрипта'`→`t('status.savedFile', {name: ...})` (or a dedicated `recorder.saved`/`recorder.savedPrevious`); `Ошибка: …`→`t('error.unexpected', {message: r.error})`; `Резюме сохранено`→`t('status.savedFile', {name: paths.summary.name})`.
- [ ] **Step 2:** `format.js` units → `t('unit.gib'|'unit.mib'|'unit.kib')` (import `t`).
- [ ] **Step 3:** `meeting.js` — any Russian literals (e.g. aria titles) → `t(...)`. (Most are data; only translate UI strings.)
- [ ] **Step 4: Build + commit** `git commit -m "feat: lib i18n (recorder/format/meeting)"`.

## Task 20: Tests

**Files:** Create `tests/test_i18n_settings.py`; modify existing tests that asserted Russian strings.

- [ ] **Step 1: settings default tests**
```python
from settings import load, Settings
from pathlib import Path
import tempfile, os

def test_new_install_defaults_en(tmp_path):
    s = load(tmp_path / "settings.json")
    assert s.ui_language == "en"

def test_existing_file_without_key_defaults_ru(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text('{"mode": "call"}', encoding="utf-8")
    s = load(p)
    assert s.ui_language == "ru"

def test_explicit_key_honored(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text('{"ui_language": "en"}', encoding="utf-8")
    assert load(p).ui_language == "en"
```
- [ ] **Step 2: message-key tests** — assert `WebApi.get_initial_state()` (or `_put` captures) returns `mode` as a key and `ui_language` present; assert a `warn` event carries `{"key": ...}`. (Use the existing test fixtures for `WebApi`; mirror their style.)
- [ ] **Step 3: Update existing backend tests** that checked exact Russian `error`/`warn` strings to expect `{"key": ...}` shapes (grep tests for Cyrillic).
- [ ] **Step 4: Run**
```bash
pytest tests -v
```
Expected: PASS.
- [ ] **Step 5: Commit**
```bash
git add tests/
git commit -m "test: cover ui_language default logic and message keys"
```

## Task 21: Docs, version bump, review gate

**Files:** Modify `config.py` (`APP_VERSION`), `FRONTEND.md`, `README.md`, `AGENTS.md`.

- [ ] **Step 1: Bump `config.APP_VERSION`** `0.1.0-alpha.48` → `0.1.0-alpha.49` (and sync `store.js` default `version` if it still hardcodes — set to `'0.1.0-alpha.49'`).
- [ ] **Step 2: `FRONTEND.md` bridge contract** — update `get_initial_state` fields (`mode`/`engine` are keys; `mode_values`/`engine_values` key lists; device lists are `[{name, automatic}]`; `ui_language` added), `set_mode`/`set_engine` take keys, new `set_ui_language`, and the event/method-error `{"key","params"}` shape.
- [ ] **Step 3: `README.md`** — note bilingual UI + Interface-language setting.
- [ ] **Step 4: `AGENTS.md`** — update "Current release" version string and the versioning note.
- [ ] **Step 5: Run review gate**
```bash
bash tools/review.sh
```
Fix any code-without-doc flags.
- [ ] **Step 6: Commit**
```bash
git add config.py FRONTEND.md README.md AGENTS.md frontend/src/lib/store.js
git commit -m "docs: document i18n bridge contract; bump to 0.1.0-alpha.49"
```

---

## Self-review notes

- Spec coverage: every spec section (settings model, i18n core, bridge contract, backend keys, SettingsDialog selector, component translation, tests, docs/version) has a matching task.
- Placeholder scan: no TBD/TODO; each task shows concrete code or an exact key mapping from the central dictionary.
- Type consistency: `msg()`/`t()`/`nt()` signatures are fixed in Task 3 and reused in Tasks 4–19; `set_mode`/`set_engine`/`set_ui_language` signatures match between backend (Task 4) and frontend callers (Tasks 6–9); device lists are `[{name, automatic}]` consistently in backend (Task 4), `bridge.js` (Task 5), `store.js` (Task 6), and `Sidebar.svelte` (Task 9).
- Risk: the `'error'` event now also sets `transcriptionError` to the translated text only when payload is a key dict; string payloads (should not occur post-Task 4) leave it empty — acceptable.
