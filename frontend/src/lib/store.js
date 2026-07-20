import { writable, derived } from 'svelte/store';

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
export const transcript = writable([]);
export const liveTranscript = writable([]);
export const devices = writable({ mic_values: [], loopback_values: [], mic: '', loopback: '', loopback_auto: true });
export const theme = writable('dark');
export const level = writable(0);
export const channelHealth = writable({ mode: 'call', me: null, them: null });
export const captureWarning = writable('');
export const recState = writable('idle');
export const hasWav = writable(false);
export const hasTranscript = writable(false);
export const transcriptSaveState = writable('idle');
export const transcriptionState = writable('idle');
export const transcriptionError = writable('');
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
export const toasts = writable([]);
export const view = writable('recorder');
export const settingsOpen = writable(false);

// True only while the live transcript drawer should be shown: live transcription
// enabled, actively recording, and a Call-mode capture (mic + system audio).
// Single source of truth shared by Recorder (compact controls) and LivePanel
// (expanded drawer) so they stay in sync.
export const liveActive = derived(
  [settings, recState],
  ([$settings, $recState]) => {
    const isCall = $settings.mode === 'call';
    return Boolean($settings.live_transcription) && $recState === 'recording' && isCall;
  }
);



