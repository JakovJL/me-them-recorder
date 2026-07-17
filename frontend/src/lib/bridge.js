import {
  settings, status, transcript, theme, level, channelHealth, captureWarning,
  recState, hasWav, hasTranscript, transcriptSaveState, transcriptionState,
  transcriptionError, transcriptMode,
  recordingElapsed, storage, toasts, view, devices,
  analysis, analysisState, analysisError, analysisProgress,
  questionState, questionError, questionProgress, questionHistory,
  meetingTab, transcriptFocus,
} from './store.js';

const POLL_MS = 120;

function api() {
  return window.pywebview && window.pywebview.api;
}

export function showToast(message, kind = 'info') {
  const id = Date.now() + Math.random();
  toasts.update((t) => [...t, { id, message, kind }]);
  setTimeout(() => {
    toasts.update((t) => t.filter((x) => x.id !== id));
  }, 4000);
}

function applyEvent(ev) {
  switch (ev.kind) {
    case 'status': status.set(ev.payload); break;
    case 'level': level.set(ev.payload); break;
    case 'channel_health': channelHealth.set(ev.payload); break;
    case 'capture_warning': captureWarning.set(ev.payload); break;
    case 'devices': devices.set(ev.payload); break;
    case 'state':
      recState.set(ev.payload);
      if (ev.payload === 'recording') {
        transcriptSaveState.set('idle');
        transcriptionError.set('');
        analysis.set(null);
        analysisState.set('idle');
        analysisError.set('');
        questionHistory.set([]);
        questionState.set('idle');
        questionError.set('');
        meetingTab.set('transcript');
        transcriptFocus.set(null);
        view.set('recorder');
      }
      break;
    case 'timer': recordingElapsed.set(ev.payload); break;
    case 'progress':
      status.set(`Статус: транскрипция… ${ev.payload[0]}/${ev.payload[1]}`);
      break;
    case 'warn': showToast(ev.payload, 'warn'); break;
    case 'error':
      transcriptionError.set(ev.payload);
      showToast(ev.payload, 'error');
      break;
    case 'has_wav': hasWav.set(ev.payload); break;
    case 'has_transcript':
      hasTranscript.set(ev.payload);
      if (!ev.payload) {
        transcriptSaveState.set('idle');
        transcript.set([]);
        transcriptMode.set(null);
      }
      break;
    case 'transcription_state':
      transcriptionState.set(ev.payload);
      if (ev.payload === 'running') {
        transcriptSaveState.set('idle');
        transcript.set([]);
        transcriptMode.set(null);
        transcriptionError.set('');
        analysis.set(null);
        analysisState.set('idle');
        analysisError.set('');
        questionHistory.set([]);
        questionState.set('idle');
        questionError.set('');
        meetingTab.set('transcript');
        transcriptFocus.set(null);
        view.set('recorder');
      }
      break;
    case 'analysis_state':
      analysisState.set(ev.payload);
      if (ev.payload === 'running') meetingTab.set('summary');
      break;
    case 'analysis_progress': analysisProgress.set(ev.payload); break;
    case 'analysis_error':
      analysisError.set(ev.payload || '');
      if (ev.payload) showToast(ev.payload, 'error');
      break;
    case 'analysis_done':
      analysis.set(ev.payload || null);
      if (ev.payload) {
        analysisError.set('');
        meetingTab.set('summary');
      }
      break;
    case 'question_state':
      questionState.set(ev.payload);
      if (ev.payload === 'running') meetingTab.set('questions');
      break;
    case 'question_progress': questionProgress.set(ev.payload); break;
    case 'question_error':
      questionError.set(ev.payload || '');
      if (ev.payload) showToast(ev.payload, 'error');
      break;
    case 'question_done':
      if (ev.payload) {
        questionHistory.update((items) => [...items, ev.payload].slice(-50));
        questionError.set('');
        meetingTab.set('questions');
      }
      break;
    case 'question_reset':
      questionHistory.set([]);
      questionState.set('idle');
      questionError.set('');
      break;
    case 'storage': storage.set(ev.payload); break;
    case 'theme':
      document.documentElement.setAttribute('data-theme', ev.payload);
      theme.set(ev.payload);
      break;
    case 'settings': settings.update((s) => ({ ...s, ...ev.payload })); break;
    case 'done': {
      transcriptSaveState.set('idle');
      transcript.set(ev.payload[1]);
      transcriptMode.set(ev.payload[2]);
      transcriptionError.set('');
      hasTranscript.set(ev.payload[1].length > 0);
      transcriptionState.set('ready');
      status.set(`Статус: готово, сегментов: ${ev.payload[1].length}`);
      meetingTab.set('transcript');
      transcriptFocus.set(null);
      view.set('transcript');
      break;
    }
    default: break;
  }
}

function ready() {
  return new Promise((resolve) => {
    if (window.pywebview && window.pywebview.api) return resolve();
    window.addEventListener('pywebviewready', () => resolve(), { once: true });
    // Dev shim (no real pywebview): resolve after a short grace period.
    setTimeout(() => resolve(), 500);
  });
}

export async function init() {
  await ready();
  const s = await api().get_initial_state();
  const initialTheme = s.theme === 'light' ? 'light' : 'dark';
  settings.set({ ...s, theme: initialTheme });
  devices.set({
    mic_values: s.mic_values,
    loopback_values: s.loopback_values,
    mic: s.mic,
    loopback: s.loopback,
    loopback_auto: s.loopback_auto,
  });
  captureWarning.set(s.capture_warning || '');
  hasWav.set(Boolean(s.has_wav));
  hasTranscript.set(Boolean(s.has_transcript));
  transcriptionState.set(s.transcription_state || 'idle');
  analysis.set(s.analysis || null);
  analysisState.set(s.analysis_state || 'idle');
  analysisError.set(s.analysis_error || '');
  questionHistory.set(s.question_history || []);
  questionState.set(s.question_state || 'idle');
  questionError.set(s.question_error || '');
  storage.set(s.storage || {
    bytes: 0, limit_bytes: 5 * 1024 ** 3, ratio: 0,
    over_limit: false, count: 0, path: '',
  });
  document.documentElement.setAttribute('data-theme', initialTheme);
  theme.set(initialTheme);
  pollLoop();
}

async function pollLoop() {
  try {
    const events = await api().poll();
    for (const ev of events) applyEvent(ev);
  } catch (e) {
    // window not ready yet
  }
  setTimeout(pollLoop, POLL_MS);
}

export const call = (method, ...args) => api()[method](...args);
