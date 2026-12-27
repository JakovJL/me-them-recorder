import { writable, derived, get } from 'svelte/store';
import { emptyKnowledge } from './interview-knowledge.js';

export const settings = writable({
  version: '',
  mode: 'call',
  engine: 'local',
  model: 'medium',
  local_engine: 'local',
  language: 'auto',
  recording_audio_format: 'opus',
  delete_wav_after: false,
  auto_save_transcript: true,
  auto_save_analysis: true,
  theme: 'dark',
  theme_style: 'studio',
  animations: true,
  window_fullscreen: false,
  sound_notifications: true,
  sound_summary: true,
  sound_transcription: true,
  sound_qa: true,
  sound_volume: 0.6,
  sound_summary_variant: 1,
  sound_transcription_variant: 1,
  sound_qa_variant: 1,
  live_transcription: false,
  live_transcription_method: 'chunked',
  live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  live_chunk_seconds: 30.0,
  post_stop_transcription: 'auto',
  global_hotkey_start: 'alt+r',
  global_hotkey_stop: 'alt+s',
  automatic_update_checks: true,
  local_device: 'auto',
  mode_values: ['call', 'interview', 'room', 'online'],
  streaming_engine_values: ['nemotron'],
  engine_values: ['local', 'groq'],
  model_values: [],
  groq_model_values: [],
  language_values: ['auto', 'en', 'ru', 'es', 'de', 'fr', 'pt', 'ja', 'zh'],
  mic_values: [{ name: '—', automatic: false }],
  loopback_values: [{ name: '—', automatic: true }],
  mic: '—',
  loopback: '—',
  loopback_auto: true,
  openrouter_model: 'openrouter/free',
  openrouter_allow_data_collection: false,
  analysis_provider: 'openrouter',
  cerebras_model: 'qwen-3.8-27b',
  cerebras_reasoning_effort: 'medium',
  custom_api_base_url: '',
  custom_api_model: '',
  // Named Custom API endpoints. The backend list is authoritative: each entry
  // is {id, name, base_url, model, active, has_key} and the projection above
  // mirrors the active one. The key values live in credentials.customProfiles.
  custom_api_profiles: [],
  custom_api_active_id: '',
  // Interview scenario (INT-001): the persisted flag mirrors the Interview
  // mode, plus the preparation profile. Old settings without these keys load
  // with the flag false and the default empty profile.
  interview_enabled: false,
  interview_ghost_default: true,
  interview_full_autostart: true,
  interview_save_meeting: true,
  interview_ghost_opacity: 85,
  interview_ghost_window: {},
  interview_quick_provider: '',
  interview_quick_model: '',
  interview_quick_fallback_provider: '',
  interview_quick_fallback_model: '',
  interview_full_provider: '',
  interview_full_model: '',
  interview_full_fallback_provider: '',
  interview_full_fallback_model: '',
  interview_quick_reasoning: 'off',
  interview_full_reasoning: 'medium',
  interview_hotkey_quick_answer: 'alt+1',
  interview_hotkey_full_answer: 'alt+2',
  interview_hotkey_window: 'alt+3',
  interview_hotkey_click_through: 'alt+4',
  interview_hotkey_opacity_down: 'alt+5',
  interview_hotkey_opacity_up: 'alt+6',
  interview_hotkey_help: 'alt+9',
  interview_profile: {
    cv_text: '',
    position: '',
    style: '',
    style_template: '',
    instructions: '',
    language: 'auto',
    english_level: 'normal',
    experience_gap: 'approach',
  },
  interview_style_templates: [],
  interview_answer_formats: [],
  interview_answer_presets: [],
  ui_language: 'en',
  me_name: '',
  contact: {
    name: '',
    telegram: '',
    email: '',
  },
});
export const status = writable('');
export const transcript = writable([]);
export const liveTranscript = writable([]);
// Mutable recognizer tails are deliberately kept separate from committed
// transcript segments. A new streaming hypothesis replaces only its channel;
// it is never copied, saved, or announced as final text.
export const liveUnstable = writable({ me: null, them: null });
// Worker-level live-transcription phase for the LIVE drawer: 'streaming'
// while audio is collected between windows, 'processing' while a window's
// inference is in flight. ``at`` is the epoch-ms the phase was received, so
// the drawer can show a live elapsed counter on a slow CPU.
export const liveState = writable({ phase: 'streaming', at: 0 });
// Seconds of captured sound the live text has not reached yet (0 = caught up),
// driven by the ``live_lag`` event from the streaming worker. A quiet channel
// never reads as behind, and neither does loud sound without words.
export const liveLag = writable(0);
// Whether the streaming worker has reported a lag reading for this recording.
// Only that worker measures lag; the chunked one never sends the event, so
// without this flag the drawer could not tell "caught up" from "not measured"
// and would either show a permanent 0 or nothing at all.
export const liveLagKnown = writable(false);
// Live-draft Q&A: asking Ишка a question about the transcript while recording.
// Backend mirrors the workspace question contract but scoped to the drawer.
export const liveQuestionState = writable('idle');
export const liveQuestionError = writable('');
export const liveQuestionProgress = writable([0, 0]);
export const liveQuestionHistory = writable([]);
// The answer text the model has written so far for the running live question
// (``live_question_delta``); '' when nothing is streaming.
export const liveQuestionDraft = writable('');
// Interview scenario (INT-001..007): the full backend snapshot — enabled,
// session_id, active, profile, state (idle/running/ready/error), the
// automatic question choice, the frozen submitted_question job label, job_id,
// streaming draft, replaced-wholesale history, and the separate error /
// save_error payloads. Snapshots replace; deltas only fill the draft.
export const dismissedInterviewKnowledgeSession = writable('');
export const interviewKnowledgeRevision = writable(0);
export const interviewSession = writable({
  knowledge: emptyKnowledge(),
  enabled: false,
  session_id: '',
  active: false,
  profile: { cv_text: '', position: '', instructions: '', language: 'auto' },
  state: 'idle',
  question: '',
  submitted_question: '',
  job_id: '',
  draft: { answer: '', details: '' },
  history: [],
  error: '',
  save_error: '',
});
// The finished Interview session (by session_id; null for none) whose
// suggestions the Record tab stopped showing when Ghost was left after the
// recording ended (BUG-027). The meeting keeps them; see
// recordTabHidesInterview in lib/interview.js.
export const recordTabDismissedInterview = writable(null);
// Manual question correction: null follows the automatic choice, a string is
// the user's frozen text. Snapshots and transcript events never touch this —
// only an explicit edit or "Use latest turn" (reset to null) changes it, so a
// typed correction survives new lines, errors, and stale deltas.
export const interviewEdit = writable(null);
// Local admission guard mirror: true while a profile save or an answer job
// admission is in flight (see lib/interview.js). Buttons disable on this in
// addition to the backend session state.
export const interviewPending = writable(false);
// One revision for authoritative events, hydration and explicit local
// clears. A delayed bridge reply must never restore an older session view.
let interviewRevision = 0;
export function getInterviewRevision() {
  return interviewRevision;
}
export function bumpInterviewRevision() {
  interviewRevision += 1;
}
export const devices = writable({ mic_values: [], loopback_values: [], mic: '', loopback: '', loopback_auto: true });
export const level = writable(0);
export const channelHealth = writable({ mode: 'call', me: null, them: null });
// What the two channels listen to and which headset is connected (the
// backend's `audio_devices`, read through lib/headset.js); null until known.
export const audioDevices = writable(null);
// The line under the big disc while a headset comes or goes: `{ key, offer }`.
export const headsetLine = writable(null);
export const captureWarning = writable('');
export const recState = writable('idle');
export const hasWav = writable(false);
export const hasTranscript = writable(false);
export const transcriptDraft = writable(false);
// Provenance of the complete workspace transcript. A quick transcript is
// fully usable but can still be reprocessed from retained source audio.
export const transcriptQuality = writable('');
export const transcriptSaveState = writable('idle');
// Independent frozen recordings may still save while the next capture runs.
export const recordingSaves = writable([]);
export const transcriptionState = writable('idle');
// Interrupted final passes that finish after the next recording (REC-006):
// `[{id, stem, title, state: 'running'|'queued'|'stopping', progress}]`,
// running first. In memory only on the backend.
export const deferredPasses = writable([]);
// Improve is replacing the open meeting's text (TRN-007): the summary and
// answers on screen, and any made now, are about the previous text and reset
// once the improved text lands.
export const resultsOnOldText = writable(false);
// The running pass has sent nothing for minutes (`{stalled, seconds}` from
// the backend watchdog); Background activity offers Cancel.
export const transcriptionStalled = writable({ stalled: false, seconds: 0 });
export const transcriptionError = writable('');
export const transcriptionWarning = writable('');
export const transcriptionProgress = writable([0, 0]);
// Coarse pipeline stage ('transcribing' | 'diarizing') driven by the backend;
// the (done, total) pair cannot express speaker separation, which reports no
// granular progress of its own.
export const transcriptionStage = writable('transcribing');
export const analysis = writable(null);
// Whether the summary in `$analysis` is already on disk (backend
// `analysis_saved` events: autosave outcome, manual save, loaded meeting).
// False = the Save action has something to write, so fail-open.
export const analysisSaved = writable(false);
// A title-only request is in flight.
export const titleGenerating = writable(false);
// Whether a summary JOB is running anywhere, independent of the workspace's
// `analysis_state` (which follows the open meeting): keeps the sidebar chip
// alive for a background run while another meeting is on screen.
export const analysisJobRunning = writable(false);
// Same for a transcript Q&A job: its chip survives opening another meeting.
export const questionJobRunning = writable(false);
export const analysisState = writable('idle');
export const analysisError = writable('');
export const analysisProgress = writable([0, 0]);
// Live summary-generation phase, folded by lib/analysisPhases.js from the
// bridge's `analysis_phase` events: { parts, phase, part, tail, written } or
// null when no run is live. Cleared by the bridge on `idle`, on any
// `analysis_state` transition away from 'running', and on `analysis_done`.
export const analysisPhase = writable(null);
// Per-meeting summary customization sent with the next analysis request:
// which sections to include (summary is always produced), the detail level
// (concise/standard/detailed), and optional free-text instructions. Initialized
// from the persisted default (settings.analysis_focus) and reset on a new
// recording; "Save as default" writes the section/emphasis choice back.
export const analysisFocus = writable({
  sections: ['decisions', 'tasks', 'questions', 'chapters'],
  emphasis: 'standard',
  instructions: '',
});
// Sections a finished analysis actually contains; old saved analyses have no
// focus record, so they default to showing everything.
export const ALL_ANALYSIS_SECTIONS = ['decisions', 'tasks', 'questions', 'chapters'];
export const questionState = writable('idle');
export const questionError = writable('');
export const questionProgress = writable([0, 0]);
export const questionHistory = writable([]);
// The answer text the model has written so far for the running question
// (``question_delta``); '' when nothing is streaming. A preview only: the
// final ``question_done`` entry replaces it.
export const questionDraft = writable('');
// Ephemeral identity and timestamp of a real active-job completion. Restored
// history never creates this marker, and it is not saved in settings or output.
export const questionCompletion = writable(null);
// Whether the user has laid eyes on the latest answer: false while a question
// runs, true once the Questions tab is open at ready time. Drives the
// sidebar's "answer ready" plate.
export const questionAnswerSeen = writable(true);
export const meetingTab = writable('transcript');
// True while the meeting workspace is wide enough to keep the transcript on
// screen beside the analysis rail; the transcript is then always visible, so
// "open in transcript" only scrolls it instead of switching a tab.
export const workspaceSplit = writable(false);
export const transcriptFocus = writable(null);
export const transcriptMode = writable(null);
export const recordingElapsed = writable(0);
export const storage = writable({
  bytes: 0,
  limit_bytes: 5 * 1024 ** 3,
  ratio: 0,
  over_limit: false,
  count: 0,
  path: '',
});
export const meetings = writable([]);
export const currentMeeting = writable(null);
// Independent next-capture metadata. Unlike ``meetingTitle``/``themName``
// (the workspace's own stores, edited from the saved-meeting header and the
// legacy pending context), this draft belongs to the recorder and survives
// history navigation. Recorder fields bind its values directly; the backend
// owns the authoritative snapshot and fences writes by owner, generation and
// revision (see lib/recording-context.js).
export const recordingContext = writable({
  owner: '',
  generation: 0,
  revision: 0,
  phase: 'draft',
  meeting_title: '',
  them_name: '',
  initialized: false,
  sync: 0,
});
// True only across Start/import admission, so the form cannot change after
// the flush barrier but before the backend admits the capture.
export const recordingContextBusy = writable(false);
// Meet auto-record (MEET-001…005): the live watcher state pushed by the
// ``meet_state`` event, and the settings/remembered meetings loaded on demand
// by the Settings section (lib/meet-auto.js owns both).
export const meetState = writable({ enabled: false });
// The latest Share job ({id, stem, action, state, percent, files, folder,
// error} plus the page's own ``kinds`` and ``origin``), see lib/share.js.
export const shareJob = writable(null);
// Whether the Share window is on screen: a result shown there needs no toast.
export const sharePanelOpen = writable(false);
// Meeting folders ({path, auto, waiting, older, error}); null until Settings
// or the folder worker reports them.
export const meetingsFolder = writable(null);
export const meetAuto = writable(null);
export const meetingTitle = writable('');
// Whether workspace metadata belongs to a saved meeting. This does not own
// the Recorder form; recordingContext above is independent. Driven by the
// meeting_context event, which also carries the open meeting's capture mode.
export const meetingMetaLoaded = writable(false);
// Capture mode (call/room/online) of the open saved meeting; drives whether
// the "their name" field makes sense (Call only). Ignored while pending.
export const meetingMetaMode = writable('');
export const meetingGlossary = writable([]);
// Named glossary templates (templates.json): reusable term sets managed in
// Settings → Transcription. Seeded from initial state and kept in sync by the
// ``glossary_templates`` event emitted after every create/rename/delete.
export const glossaryTemplates = writable([]);
// Glossary auto-apply card state: the backend emits ``glossary_auto_applied``
// after a Quick/final/Improved commit actually rewrote variants; the payload
// carries { applied, stats, stem } and the card renders in the transcript
// workspace until the meeting changes or a new pass starts. One-level undo
// reuses the existing template-apply undo bridge call.
export const glossaryAutoApplied = writable(null);
// Per-meeting display name for the "them" speaker; always starts blank and is
// reset on New recording. Mirrored to the bridge via set_them_name.
export const themName = writable('');
// Last title / "them" name values the backend pushed through a
// ``meeting_context`` event. The sidebar compares field changes against them
// to suppress its echo: a backend-authored value is already the persisted
// truth, and sending it back would rewrite the open saved meeting — an empty
// push (cancel-restore boundary) would even erase the stored title.
export const meetingTitlePushed = writable('');
export const themNamePushed = writable('');
// The "them" name frozen at recording start, used for live-draft labels so a
// name typed mid-call does not rewrite already-displayed lines; the final
// transcript applies the current name instead.
export const liveThemName = writable('');
// Ephemeral inline-card state for the "transcribe a chosen audio file" flow:
// after the native picker returns, Recorder shows a compact card with the
// selected filename and (when available) a "split speakers" toggle, maximum-
// speaker selector, and Transcribe button. Cleared on cancel, start, and New.
export const importChoice = writable(null);
// Background batch transcription of multiple imported audio files. Runs in its
// own backend job that never touches the current workspace: every result is
// auto-saved to output/ and appears in meeting history. The payload mirrors
// the backend ``batch`` event: state idle|running|ready|error, per-file jobs
// with status pending|running|done|failed|cancelled, and aggregate counters.
export const batch = writable({
  state: 'idle',
  total: 0,
  done: 0,
  failed: 0,
  cancelled: 0,
  current: null,
  current_name: '',
  jobs: [],
});
// Ephemeral inline-card state for the multi-file import flow: after the native
// multi-picker returns with more than one file, Recorder shows a batch card
// with the file list and the shared split/max-speaker controls.
export const batchChoice = writable(null);
// Ephemeral Room/Online preflight hint. Null lets pyannote decide
// automatically; 2..10 caps its speaker clusters for the next diarized
// recording (including keyboard/global-hotkey starts while this selection is
// visible).
export const roomMaxSpeakers = writable(null);
export const toasts = writable([]);
// Durable log of user-facing problems (warnings and errors) for the session.
// A toast lives 4 seconds and is then gone; this list is append-only so a
// message the user looked away from is still recoverable, and it is reachable
// from every view. Newest first.
export const messages = writable([]);
// Unread count for the titlebar badge. Only counts messages that arrived while
// the log was closed, so reading the log resets it and a later arrival raises
// it again.
export const messagesUnread = writable(0);
export const messagesOpen = writable(false);
// Session-log-viewer window: polling runs only while it is open, so the
// frontend stays silent when the user never looks at the log.
export const logsOpen = writable(false);
// Cap the log so a long session with a flapping device cannot grow it without
// bound. Older entries fall off the end.
export const MESSAGE_LIMIT = 200;
export const view = writable('recorder');
// Live full-screen state of the frameless window (title-bar toggle / F11 /
// Escape), mirrored from the backend's ``window_fullscreen`` setting.
export const fullscreen = writable(false);
export const settingsOpen = writable(false);
// Section to navigate to when Settings opens (null = default 'models').
// Set through ``openSettingsAt`` by whatever needs a setting fixed, so the
// user lands on the section that fixes it.
export const desiredSettingsSection = writable(null);
export const updateDialogOpen = writable(false);
// Exit-confirm dialog: shown when the user tries to exit while a meeting
// analysis is still generating, so they can wait for it to be saved or leave.
export const exitConfirmOpen = writable(false);
export const updateStatus = writable({
  state: 'idle',
  current_version: '',
  available_version: '',
  notes: '',
  published_at: '',
  release_url: '',
  size: 0,
  downloaded_bytes: 0,
  total_bytes: 0,
  error: null,
  installing: false,
});
export const modelsState = writable({
  models: [],
  total_bytes: 0,
  cache_path: '',
  active_whisper: '',
  has_hf_token: false,
  runtime: {
    device: 'cpu',
    device_preference: 'auto',
    nvidia_gpu: false,
    active_device: null,
  },
  live_streaming: {
    models: [],
    total_bytes: 0,
    cache_path: '',
    active_model: '',
    runtime: { ready: false, version: '', error: 'missing' },
    download: null,
  },
  download: null,
});
export const modelDownload = writable(null);
export const localSetup = writable({
  supported: false,
  ready: true,
  engine: 'local',
  mode: 'call',
  components: [],
  download_bytes: 0,
  disk_bytes: 0,
  has_groq_key: false,
  has_hf_token: false,
  job: { state: 'idle', stage: '', component: '', done_bytes: 0, total_bytes: 0, error: null },
});
export const localSetupDialog = writable({
  open: false,
  context: 'selection',
  targetEngine: 'local',
  targetMode: 'call',
});

// The backend's record preflight (`get_record_readiness`): whether the next
// Start records and, when not, the one install or key that makes it work.
// null until the host reports it; the disc then behaves as it always did.
export const recordReadiness = writable(null);
// Which provider keys are saved (booleans only, never the keys themselves).
export const keyPresence = writable({ groq: false, openrouter: false, cerebras: false, hf: false });
// False while the host reports the window hidden (tray) or minimized, even if
// the page itself was not told; the recorder's sound check follows it.
export const windowVisible = writable(true);
// Bumped when a refused Start should draw the eye to the readiness row.
export const readinessAttention = writable(0);

/** Open Settings on one section ('models', 'ai', 'keys', 'interview', …). */
export function openSettingsAt(section) {
  if (section) desiredSettingsSection.set(section);
  settingsOpen.set(true);
}

export function showLocalSetup(plan, context = 'selection') {
  if (!plan) return;
  localSetup.set(plan);
  localSetupDialog.set({
    open: true,
    context,
    targetEngine: plan.engine || 'local',
    targetMode: plan.mode || 'call',
  });
}

// Collapse two payloads that would render identically, so a channel that keeps
// reporting the same problem does not fill the log with copies. Object payloads
// compare by key and params, arrays member-wise (the capture/transcription
// warnings arrive as a list), plain strings by value.
function messageSignature(message) {
  if (Array.isArray(message)) {
    return `[${message.map(messageSignature).join(';')}]`;
  }
  if (message && typeof message === 'object') {
    return `${message.key || ''}|${JSON.stringify(message.params || {})}`;
  }
  return String(message ?? '');
}

// Record one problem for the session log. Empty payloads are dropped (the
// backend uses "" as its absence sentinel for capture/transcription warnings),
// and a payload identical to the newest entry is deduplicated so a repeating
// condition does not stack. ``target`` is an optional {view, meetingTab} the
// dialog uses to jump back to where the problem lives.
export function pushMessage({ kind = 'warn', message, target = null } = {}) {
  const signature = messageSignature(message);
  if (!signature) return false;
  const current = get(messages);
  if (current.length && messageSignature(current[0].message) === signature) {
    return false;
  }
  const entry = { id: `${Date.now()}-${Math.random()}`, at: Date.now(), kind, message, target };
  messages.set([entry, ...current].slice(0, MESSAGE_LIMIT));
  if (!get(messagesOpen)) messagesUnread.update((n) => n + 1);
  return true;
}

export function markMessagesRead() {
  messagesUnread.set(0);
}

export function clearMessages() {
  messages.set([]);
  messagesUnread.set(0);
}

// Start a visually clean recording draft without touching persisted history
// or settings. The backend performs the matching authoritative reset only
// after a new capture stream starts successfully, so a failed Start attempt
// cannot discard the previous retryable source audio.
export function resetRecordingUi() {
  if (
    ['recording', 'paused', 'saving', 'save_error'].includes(get(recState))
    || get(transcriptionState) === 'running'
    || get(analysisState) === 'running'
    || get(questionState) === 'running'
    || get(interviewSession).state === 'running'
  ) {
    return false;
  }

  const mode = get(settings).mode === 'room' ? 'room' : 'call';
  status.set('');
  transcript.set([]);
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
  level.set(0);
  channelHealth.set({ mode, me: null, them: null });
  captureWarning.set('');
  hasWav.set(false);
  hasTranscript.set(false);
  transcriptDraft.set(false);
  transcriptQuality.set('');
  transcriptSaveState.set('idle');
  transcriptionState.set('idle');
  transcriptionError.set('');
  transcriptionWarning.set('');
  analysis.set(null);
  analysisSaved.set(false);
  analysisState.set('idle');
  analysisError.set('');
  analysisProgress.set([0, 0]);
  const focusDefault = get(settings).analysis_focus || {
    sections: ALL_ANALYSIS_SECTIONS,
    emphasis: 'standard',
  };
  analysisFocus.set({ ...focusDefault, instructions: '' });
  questionState.set('idle');
  questionError.set('');
  questionProgress.set([0, 0]);
  questionHistory.set([]);
  questionDraft.set('');
  questionCompletion.set(null);
  meetingTab.set('transcript');
  transcriptFocus.set(null);
  transcriptMode.set(null);
  recordingElapsed.set(0);
  liveState.set({ phase: 'streaming', at: 0 });
  liveLag.set(0);
  liveLagKnown.set(false);
  liveQuestionState.set('idle');
  liveQuestionError.set('');
  liveQuestionProgress.set([0, 0]);
  liveQuestionHistory.set([]);
  liveQuestionDraft.set('');
  // An unsaved interview session (sidecar write failed) survives the explicit
  // reset: wiping it would discard the in-memory session the Retry action
  // still has to persist. The authoritative Start clear below (bridge
  // `state: recording`) owns the fresh-session reset after capture is
  // accepted.
  if (!get(interviewSession).save_error) {
    bumpInterviewRevision();
    interviewSession.set({
      knowledge: emptyKnowledge(),
      enabled: false,
      session_id: '',
      active: false,
      profile: { cv_text: '', position: '', instructions: '', language: 'auto' },
      state: 'idle',
      question: '',
      submitted_question: '',
      job_id: '',
      draft: { answer: '', details: '' },
      history: [],
      error: '',
      save_error: '',
    });
    interviewEdit.set(null);
  }
  interviewPending.set(false);
  meetingGlossary.set([]);
  glossaryAutoApplied.set(null);
  meetingTitle.set('');
  meetingTitlePushed.set('');
  themName.set('');
  themNamePushed.set('');
  meetingMetaLoaded.set(false);
  meetingMetaMode.set('');
  importChoice.set(null);
  currentMeeting.set(null);
  view.set('recorder');
  return true;
}

// True only while the live transcript drawer should be shown: live transcription
// enabled, actively recording, and a Call/Online/Interview capture (mic + system audio).
// Single source of truth shared by Recorder (compact controls) and LivePanel
// (expanded drawer) so they stay in sync.
export const liveActive = derived(
  [settings, recState],
  ([$settings, $recState]) => {
    const capturesTwoChannels = ['call', 'online', 'interview'].includes($settings.mode);
    return Boolean($settings.live_transcription)
      && $recState === 'recording'
      && capturesTwoChannels;
  }
);

// The single source of the duration the workspace presents: the open meeting's
// own duration once one exists, otherwise the backend capture timer (live while
// recording, frozen at its final value after Stop — the backend stops emitting
// ``timer`` events once capture closes). The recorder readout and the right
// sidebar both read this, so the two can never disagree about the meeting they
// describe — a loaded meeting and a just-finished recording both report their
// own duration instead of whatever the capture timer last held.
export const displayDuration = derived(
  [currentMeeting, recordingElapsed],
  ([$currentMeeting, $recordingElapsed]) =>
    $currentMeeting?.duration ?? $recordingElapsed ?? 0,
);
