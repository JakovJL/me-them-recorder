import {
  settings, status, transcript, theme, level, channelHealth, captureWarning,
  recState, hasWav, hasTranscript, transcriptSaveState, transcriptionState,
  transcriptionError, transcriptMode,
  recordingElapsed, storage, toasts, view, devices,
  meetings, currentMeeting,
  analysis, analysisState, analysisError, analysisProgress,
  questionState, questionError, questionProgress, questionHistory,
  meetingTab, transcriptFocus,
  liveTranscript,
} from './store.js';

import { t, msg, initLocale } from './i18n.svelte.js';

const POLL_MS = 120;

// Unwrap a backend message payload into a display string. The backend emits
// {key, params} objects; strings pass through (dev API / legacy), arrays of
// message payloads are translated individually and joined.
function tr(payload) {
  if (Array.isArray(payload)) {
    return payload.map((item) => msg(item)).filter(Boolean).join('\n');
  }
  return msg(payload);
}

function installDevApi() {
  const eventQueue = [];
  const state = {
    version: 'dev',
    mode: 'call',
    engine: 'local',
    model: 'medium',
    language: 'auto',
    delete_wav_after: false,
    theme: 'dark',
    openrouter_model: 'openrouter/free',
    openrouter_allow_data_collection: false,
    live_transcription: false,
    live_chunk_seconds: 30.0,
    mode_values: ['call', 'room'],
    engine_values: ['local', 'groq'],
    model_values: ['small', 'medium', 'large-v3'],
    language_values: ['auto', 'ru', 'en'],
    ui_language: 'en',
    mic_values: [{ name: 'Микрофон (по умолчанию)', automatic: false }],
    loopback_values: [{ name: 'Системный звук (по умолчанию)', automatic: true }],
    mic: 'Микрофон (по умолчанию)',
    loopback: 'Системный звук (по умолчанию)',
    loopback_auto: true,
    has_wav: false,
    has_transcript: false,
    transcription_state: 'idle',
    analysis_state: 'idle',
    analysis_error: '',
    analysis: null,
    question_state: 'idle',
    question_error: '',
    question_history: [],
    capture_warning: '',
    meeting_history: [
      {
        stem: 'meeting_2026-07-17_10-30-00',
        saved_at: '2026-07-17T07:30:00+00:00',
        segment_count: 24,
        duration: 1860,
        excerpt: 'Обсудили план следующего релиза и распределили задачи.',
        has_analysis: true,
      },
      {
        stem: 'meeting_2026-07-16_15-10-00',
        saved_at: '2026-07-16T12:10:00+00:00',
        segment_count: 18,
        duration: 1240,
        excerpt: 'Сверили сроки, риски и следующие шаги по проекту.',
        has_analysis: false,
      },
    ],
  };
  const ok = async () => ({ ok: true });
  window.pywebview = {
    api: {
      get_initial_state: async () => state,
      poll: async () => eventQueue.splice(0),
      set_mode: ok,
      set_engine: ok,
      set_model: ok,
      set_language: ok,
      set_theme: ok,
      set_delete_wav: ok,
      set_live_transcription: async (value) => ({ ok: true, value }),
      set_live_chunk_seconds: async (value) => ({ ok: true, value }),
      set_openrouter_model: async (model) => ({ ok: true, model }),
      list_openrouter_models: async () => ({
        ok: true,
        models: [
          {
            id: 'openrouter/free',
            name: t('openrouter.randomModel'),
            context_length: null,
            is_free: true,
            prompt_price: 0,
            completion_price: 0,
            supports_structured_output: true,
          },
          {
            id: 'deepseek/deepseek-chat-v3-0324:free',
            name: 'DeepSeek V3 0324',
            context_length: 163840,
            is_free: true,
            prompt_price: 0,
            completion_price: 0,
            supports_structured_output: true,
          },
        ],
      }),
      set_openrouter_data_collection: async (enabled) => ({ ok: true, enabled }),
      list_devices: async () => ({
        mic_values: state.mic_values,
        loopback_values: state.loopback_values,
        mic: state.mic,
        loopback: state.loopback,
        loopback_auto: state.loopback_auto,
      }),
      set_devices: ok,
      get_credentials: async () => ({
        GROQ_API_KEY: '', HF_TOKEN: '', OPENROUTER_API_KEY: '',
      }),
      save_credentials: async () => ({
        ok: true,
        groq: { ok: true, message: 'dev' },
        hf: { ok: true, message: 'dev' },
        openrouter: { ok: true, message: 'dev' },
      }),
      verify_credentials: async () => ({
        groq: { ok: true, message: 'dev' },
        hf: { ok: true, message: 'dev' },
        openrouter: { ok: true, message: 'dev' },
      }),
      delete_credential: ok,
      start_recording: ok,
      pause_recording: ok,
      stop_recording: ok,
      transcribe_last: ok,
      save_outputs: ok,
      analyze_transcript: ok,
      ask_transcript: ok,
      save_analysis: ok,
      get_analysis_estimate: async () => ({
        ok: true,
        estimate: {
          model: state.openrouter_model,
          parts: 2,
          requests: 3,
          transcript_chars: 32000,
          input_tokens: { low: 9800, high: 19400 },
          output_tokens: { low: 1050, high: 4500 },
          seconds: { low: 24, high: 135 },
          cost_usd: { known: true, free: true, low: 0, high: 0 },
        },
      }),
      list_meetings: async () => ({ ok: true, meetings: state.meeting_history }),
      load_meeting: async (stem) => {
        const meeting = state.meeting_history.find((item) => item.stem === stem);
        if (!meeting) return { ok: false, error: { key: 'error.meetingNotFound' } };
        eventQueue.push(
          {
            kind: 'done',
            payload: [stem, [
              { start: 0, speaker: 'me', text: 'Обсудили цели и текущий статус.' },
              { start: 45, speaker: 'them', text: 'Сверили сроки и следующие шаги.' },
            ], 'saved'],
          },
          { kind: 'analysis_done', payload: meeting.has_analysis ? {
            summary: 'Команда сверила план релиза.',
            decisions: [], tasks: [], questions: [], chapters: [],
            model: 'dev/model', parts: 1,
          } : null },
          { kind: 'analysis_state', payload: meeting.has_analysis ? 'ready' : 'idle' },
          { kind: 'meeting_loaded', payload: meeting },
        );
        return { ok: true, meeting };
      },
      clear_recordings: ok,
      copy_transcript: ok,
      remap_speakers: ok,
      open_folder: async () => {},
      open_openrouter_privacy: async () => {},
      minimize_window: async () => {},
      close_window: async () => {},
    },
  };
  console.warn('pywebview not found — using Vite dev API');
}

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
    case 'status': status.set(typeof ev.payload === 'string' ? ev.payload : tr(ev.payload)); break;
    case 'level': level.set(ev.payload); break;
    case 'channel_health': {
      const health = ev.payload;
      if (health && typeof health === 'object') {
        for (const ch of [health.me, health.them]) {
          if (ch && ch.message && typeof ch.message === 'object' && ch.message.key) {
            ch.message = msg(ch.message);
          }
        }
      }
      channelHealth.set(health);
      break;
    }
    case 'capture_warning': captureWarning.set(tr(ev.payload) || ''); break;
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
        currentMeeting.set(null);
        view.set('recorder');
        liveTranscript.set([]);
      }
      break;
    case 'timer': recordingElapsed.set(ev.payload); break;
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
    case 'analysis_error': {
      const text = ev.payload ? tr(ev.payload) : '';
      analysisError.set(text); if (text) showToast(text, 'error'); break;
    }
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
    case 'question_error': {
      const text = ev.payload ? tr(ev.payload) : '';
      questionError.set(text); if (text) showToast(text, 'error'); break;
    }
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
    case 'meeting_history': meetings.set(ev.payload || []); break;
    case 'meeting_loaded':
      currentMeeting.set(ev.payload || null);
      transcriptSaveState.set('saved');
      view.set('transcript');
      break;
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
      status.set(t('status.savedSegments', { count: ev.payload[1].length }));
      meetingTab.set('transcript'); transcriptFocus.set(null);
      currentMeeting.set({ stem: ev.payload[0] }); view.set('transcript');
      break;
    }
    case 'partial':
      // Live (in-recording) transcript for Call mode: (stem, [segments], "call").
      liveTranscript.set(ev.payload[1]);
      break;
    default: break;
  }
}

function ready() {
  return new Promise((resolve) => {
    if (window.pywebview && window.pywebview.api) return resolve();
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.removeEventListener('pywebviewready', finish);
      resolve();
    };
    window.addEventListener('pywebviewready', finish, { once: true });
    // Vite replaces DEV with false in the production bundle, so the desktop
    // build can never shadow pywebview with the browser-only fake API.
    if (import.meta.env.DEV) {
      setTimeout(() => {
        if (!api()) installDevApi();
        finish();
      }, 500);
    }
  });
}

export async function init() {
  await ready();
  const s = await api().get_initial_state();
  const initialTheme = s.theme === 'light' ? 'light' : 'dark';
  settings.set({ ...s, theme: initialTheme });
  initLocale(s.ui_language);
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
  meetings.set(s.meeting_history || []);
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

export function setUiLanguage(value) {
  return call('set_ui_language', value);
}
