import { writable, derived, get } from 'svelte/store';

export const settings = writable({
  version: '',
  mode: 'call',
  engine: 'local',
  model: 'medium',
  language: 'auto',
  recording_audio_format: 'opus',
  delete_wav_after: false,
  auto_save_transcript: true,
  theme: 'dark',
  live_transcription: false,
  live_chunk_seconds: 30.0,
  global_hotkey_start: 'alt+r',
  global_hotkey_stop: 'alt+s',
  automatic_update_checks: true,
  local_device: 'auto',
  mode_values: ['call', 'room', 'online'],
  engine_values: ['local', 'groq'],
  model_values: [],
  language_values: ['auto', 'ru', 'en'],
  mic_values: [{ name: '—', automatic: false }],
  loopback_values: [{ name: '—', automatic: true }],
  mic: '—',
  loopback: '—',
  loopback_auto: true,
  openrouter_model: 'openrouter/free',
  openrouter_allow_data_collection: false,
  analysis_provider: 'openrouter',
  custom_api_base_url: '',
  custom_api_model: '',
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
export const devices = writable({ mic_values: [], loopback_values: [], mic: '', loopback: '', loopback_auto: true });
export const level = writable(0);
export const channelHealth = writable({ mode: 'call', me: null, them: null });
export const captureWarning = writable('');
export const recState = writable('idle');
export const hasWav = writable(false);
export const hasTranscript = writable(false);
export const transcriptDraft = writable(false);
export const transcriptSaveState = writable('idle');
export const transcriptionState = writable('idle');
export const transcriptionError = writable('');
export const transcriptionWarning = writable('');
export const transcriptionProgress = writable([0, 0]);
// Coarse pipeline stage ('transcribing' | 'diarizing') driven by the backend;
// the (done, total) pair cannot express speaker separation, which reports no
// granular progress of its own.
export const transcriptionStage = writable('transcribing');
export const analysis = writable(null);
export const analysisState = writable('idle');
export const analysisError = writable('');
export const analysisProgress = writable([0, 0]);
export const questionState = writable('idle');
export const questionError = writable('');
export const questionProgress = writable([0, 0]);
export const questionHistory = writable([]);
export const meetingTab = writable('transcript');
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
export const meetingTitle = writable('');
export const meetingGlossary = writable([]);
// Per-meeting display name for the "them" speaker; always starts blank and is
// reset on New recording. Mirrored to the bridge via set_them_name.
export const themName = writable('');
// Ephemeral inline-card state for the "transcribe a chosen audio file" flow:
// after the native picker returns, Recorder shows a compact card with the
// selected filename and (when available) a "split speakers" toggle, maximum-
// speaker selector, and Transcribe button. Cleared on cancel, start, and New.
export const importChoice = writable(null);
// Ephemeral Room/Online preflight hint. Null lets pyannote decide
// automatically; 2..10 caps its speaker clusters for the next diarized
// recording (including keyboard/global-hotkey starts while this selection is
// visible).
export const roomMaxSpeakers = writable(null);
export const toasts = writable([]);
export const view = writable('recorder');
export const settingsOpen = writable(false);
// Section to navigate to when Settings opens (null = default 'models').
// Set by Recorder's start_recording handler when the local model isn't
// downloaded, so the user lands directly on Local models → Download.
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
  download: null,
});
export const modelDownload = writable(null);
export const localSetup = writable({
  supported: false,
  ready: true,
  prompt_on_start: false,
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
  context: 'initial',
  targetEngine: 'local',
  targetMode: 'call',
});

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

// Start a visually clean recording draft without touching persisted history
// or settings. The backend performs the matching authoritative reset only
// after a new capture stream starts successfully, so a failed Start attempt
// cannot discard the previous retryable source audio.
export function resetRecordingUi() {
  if (
    ['recording', 'paused', 'saving'].includes(get(recState))
    || get(transcriptionState) === 'running'
    || get(analysisState) === 'running'
    || get(questionState) === 'running'
  ) {
    return false;
  }

  const mode = get(settings).mode === 'room' ? 'room' : 'call';
  status.set('');
  transcript.set([]);
  liveTranscript.set([]);
  level.set(0);
  channelHealth.set({ mode, me: null, them: null });
  captureWarning.set('');
  hasWav.set(false);
  hasTranscript.set(false);
  transcriptDraft.set(false);
  transcriptSaveState.set('idle');
  transcriptionState.set('idle');
  transcriptionError.set('');
  transcriptionWarning.set('');
  analysis.set(null);
  analysisState.set('idle');
  analysisError.set('');
  analysisProgress.set([0, 0]);
  questionState.set('idle');
  questionError.set('');
  questionProgress.set([0, 0]);
  questionHistory.set([]);
  meetingTab.set('transcript');
  transcriptFocus.set(null);
  transcriptMode.set(null);
  recordingElapsed.set(0);
  meetingGlossary.set([]);
  themName.set('');
  importChoice.set(null);
  currentMeeting.set(null);
  view.set('recorder');
  return true;
}

// True only while the live transcript drawer should be shown: live transcription
// enabled, actively recording, and a Call/Online capture (mic + system audio).
// Single source of truth shared by Recorder (compact controls) and LivePanel
// (expanded drawer) so they stay in sync.
export const liveActive = derived(
  [settings, recState],
  ([$settings, $recState]) => {
    const capturesTwoChannels = ['call', 'online'].includes($settings.mode);
    return Boolean($settings.live_transcription)
      && $recState === 'recording'
      && capturesTwoChannels;
  }
);
