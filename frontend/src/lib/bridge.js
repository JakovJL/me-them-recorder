import { get } from 'svelte/store';
import {
  settings, status, transcript, level, channelHealth, audioDevices, headsetLine, captureWarning, liveActive,
  recState, hasWav, hasTranscript, transcriptDraft, transcriptQuality, transcriptSaveState, transcriptionState,
  fullscreen,
  transcriptionError, transcriptionWarning, transcriptionProgress, transcriptionStage, transcriptMode,
  recordingElapsed, storage, toasts, view, devices,
  meetings, currentMeeting, meetingGlossary, glossaryTemplates, glossaryAutoApplied, themName, liveThemName, meetingTitle,
  meetingTitlePushed, themNamePushed,
  meetingMetaLoaded, meetingMetaMode,
  importChoice, batchChoice, batch,
  analysis, analysisState, analysisSaved, analysisJobRunning, questionJobRunning, analysisError, analysisProgress, analysisFocus, analysisPhase,
  questionState, questionError, questionProgress, questionHistory, questionCompletion, questionAnswerSeen,
  questionDraft,
  liveQuestionState, liveQuestionError, liveQuestionProgress, liveQuestionHistory, liveQuestionDraft,
  meetingTab, transcriptFocus,
  liveTranscript, liveUnstable, liveState, liveLag, liveLagKnown,
  interviewSession, interviewEdit, interviewPending, bumpInterviewRevision,
  interviewKnowledgeRevision,
  updateStatus, recordingSaves, recordingContext, meetState, meetingsFolder,
  modelsState, modelDownload,
  localSetup, localSetupDialog, recordReadiness, keyPresence, windowVisible,
  exitConfirmOpen, pushMessage, deferredPasses, resultsOnOldText, transcriptionStalled,
} from './store.js';

import { tNow, initLocale } from './i18n.svelte.js';
import { applyPhaseEvent } from './analysisPhases.js';
import { applyAdmission } from './admission.js';
import { announce, clearAnnouncement } from './feedback.js';
import { FOUND_TOAST_MS, NOTE_MS, OFFER_MS, headsetNews } from './headset.js';
import {
  normalizeInterviewSnapshot,
  matchInterviewDelta,
  matchInterviewQuestion,
  emptySession as emptyInterviewSession,
} from './interview.js';
import { applyRecordingContext } from './recording-context.js';
import { decodeTranscriptionProgress, transcriptionLabelKey } from './transcription.js';
import { motionReduced } from './motion.js';
import { noteSoundCheckLevel, soundCheck } from './sound-check.js';
import { refreshReadiness } from './setup-path.js';
import { applyShareJob } from './share.js';
import { attachShareDevApi } from './share-demo.js';
import { createSoundPlayer, soundEventForBridgeEvent } from './sound.js';
import { attachGhostDemoApi } from './ghost-demo.js';
import { DEMO_MEETING_TITLE, demoMeetingPayload, silentTrackUrl } from './dev-meeting-demo.js';
import {
  ghostState, applyGhostAction, applyGhostState, applyGhostTierDelta, ackGhostDraft, setGhostMode,
} from './ghost.js';

const POLL_MS = 120;
const METER_POLL_MS = 48;
// localStorage cache of the last theme so index.html can set data-theme before
// the first paint. The backend settings remain authoritative; this is only a
// first-paint cache kept in sync by applyTheme().
const THEME_STORAGE_KEY = 'me-them-theme';
// First-paint cache for the visual style ("studio" | "indigo"); absence of
// the data-style attribute means studio. Kept in sync by applyThemeStyle().
const THEME_STYLE_STORAGE_KEY = 'me-them-theme-style';
// First-paint cache for the "Animations" preference; absence means animated.
// Kept in sync by applyMotion().
const MOTION_STORAGE_KEY = 'me-them-motion';

// Overall percent for the titlebar status line from a (done, total) pair.
function pctOf([done, total]) {
  return total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
}

function announceDownload(previous, next, channel) {
  if (next?.error && JSON.stringify(next.error) !== JSON.stringify(previous?.error)) {
    announce(next.error, { urgent: true, channel });
  } else if (next?.state === 'running' && previous?.state !== 'running') {
    announce({ key: 'rightbar.downloadingGeneric' }, { channel });
  }
}

function transcriptionAnnouncement(stage, progress) {
  const { phase, phaseTotal } = decodeTranscriptionProgress(...progress);
  return `rightbar.${transcriptionLabelKey(stage, phase, phaseTotal)}`;
}

// Apply the theme attribute and remember it for the next launch.
export function applyTheme(theme) {
  const value = theme === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', value);
  try {
    localStorage.setItem(THEME_STORAGE_KEY, value);
  } catch {
    /* storage may be unavailable in some embedded contexts; the attribute is what matters */
  }
}

// Apply the visual style attribute and remember it for the next launch.
// The absence of data-style means the studio look, so switching back
// removes the attribute entirely.
export function applyThemeStyle(style) {
  const value = style === 'indigo' ? 'indigo' : 'studio';
  if (value === 'studio') {
    document.documentElement.removeAttribute('data-style');
  } else {
    document.documentElement.setAttribute('data-style', value);
  }
  try {
    localStorage.setItem(THEME_STYLE_STORAGE_KEY, value);
  } catch {
    /* storage may be unavailable in some embedded contexts; the attribute is what matters */
  }
}

// Apply the app-level reduced-motion class and remember it for the next
// launch (first-paint cache, kept in sync like the theme). The OS
// prefers-reduced-motion media query keeps working independently.
export function applyMotion(enabled) {
  const off = motionReduced(enabled, false);
  document.documentElement.classList.toggle('motion-off', off);
  try {
    localStorage.setItem(MOTION_STORAGE_KEY, off ? 'off' : 'on');
  } catch {
    /* storage may be unavailable in some embedded contexts; the class is what matters */
  }
}

let unsubMeetingGlossary = null;
let unsubMotion = null;
let liveGeneration = null;
// Completion signals (Settings → General). The player owns every gate —
// master/per-event switches, focus, volume, and the multi-job cooldown — so
// the event pump below only asks for the sound kind.
const soundPlayer = createSoundPlayer();
function maybePlayCompletionSound(ev) {
  const ghost = get(ghostState);
  if (ghost.enabled || ghost.transitioning || ghost.restoration_pending) return;
  const kind = soundEventForBridgeEvent(ev);
  if (kind) soundPlayer.play(kind, get(settings));
}
// Meet auto-record start signal: same player (focus gate, volume, cooldown),
// governed by the Meet section's switch carried in the start event.
export function playMeetStartSound(notify) {
  const ghost = get(ghostState);
  if (ghost.enabled || ghost.transitioning || ghost.restoration_pending) return false;
  return soundPlayer.play('meet_start', { ...get(settings), meet_notify: notify !== false });
}
// Settings preview (the ▶ buttons): plays even when the window is focused or
// the feature is off, so the signals can be auditioned before enabling them.
export function previewCompletionSound(kind, variant) {
  const ghost = get(ghostState);
  if (!ghost.enabled && !ghost.transitioning && !ghost.restoration_pending) soundPlayer.preview(kind, variant, get(settings));
}
// Whether this recording already reported that live text is falling behind.
// One warning per recording: the condition is a property of the machine and
// the call, not a new event each second it persists.
let liveLagWarned = false;
// A lag this large means the drawer is no longer usable as a live view. Below
// it the number still moves and the text is merely a little behind.
const LIVE_LAG_WARN_SECONDS = 10;

// Session events and lifecycle clears share the store's revision with the
// explicit recorder reset. Lightweight question/draft events follow a full
// admission and do not change the authoritative revision.

function installDevApi() {
  const eventQueue = [];
  const state = {
    version: 'dev',
    mode: 'call',
    engine: 'local',
    model: 'medium',
    local_engine: 'local',
    language: 'auto',
    recording_context: {
      owner: 'dev-draft',
      generation: 0,
      revision: 0,
      phase: 'draft',
      meeting_title: '',
      them_name: '',
    },
    meeting_title: '',
    them_name: '',
    recording_audio_format: 'opus',
    delete_wav_after: false,
    auto_save_transcript: true,
    auto_save_analysis: true,
    glossary_auto_apply: false,
    analysis_reasoning: true,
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
    openrouter_model: 'openrouter/free',
    openrouter_allow_data_collection: false,
    analysis_provider: 'openrouter',
    cerebras_model: 'qwen-3.8-27b',
    cerebras_reasoning_effort: 'medium',
    custom_api_base_url: 'http://127.0.0.1:11434/v1',
    custom_api_model: 'qwen2.5:7b',
    custom_api_profiles: [
      {
        id: 'LOCAL', name: 'Local (Ollama)', base_url: 'http://127.0.0.1:11434/v1',
        model: 'qwen2.5:7b', active: true, has_key: false,
      },
    ],
    custom_api_active_id: 'LOCAL',
    live_transcription: false,
    live_transcription_method: 'chunked',
    live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
    live_chunk_seconds: 30.0,
    post_stop_transcription: 'auto',
    global_hotkey_start: 'alt+r',
    global_hotkey_stop: 'alt+s',
    automatic_update_checks: true,
    local_device: 'auto',
    mode_values: ['call', 'room', 'online'],
    engine_values: ['local', 'groq'],
    model_values: ['small', 'medium', 'large-v3'],
    groq_model_values: ['whisper-large-v3-turbo', 'whisper-large-v3'],
    language_values: ['auto', 'en', 'ru', 'es', 'de', 'fr', 'pt', 'ja', 'zh'],
    ui_language: 'en',
    me_name: '',
    glossary_templates: [],
    mic_values: [{ name: 'Default microphone', automatic: false }],
    loopback_values: [{ name: 'Default system audio', automatic: true }],
    mic: 'Default microphone',
    loopback: 'Default system audio',
    loopback_auto: true,
    has_wav: false,
    has_transcript: false,
    transcript_is_draft: false,
    transcript_quality: '',
    transcription_state: 'idle',
    transcription_warning: '',
    batch: {
      state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
      current: null, current_name: '', jobs: [],
    },
    analysis_state: 'idle',
    analysis_error: '',
    analysis: null,
    analysis_saved: false,
    analysis_job_running: false,
    question_job_running: false,
    question_state: 'idle',
    question_error: '',
    question_history: [],
    // Interview scenario (INT-001..007). The DEV browser mock only: real
    // snapshots come from gui/webapi/interview.py in the desktop host.
    interview_enabled: false,
    interview_profile: {
      cv_text: '', position: '', style: '', style_template: '', instructions: '',
      language: 'auto', english_level: 'normal', answer_format: 'spoken-points', full_mode: 'auto_continue',
      experience_gap: 'approach',
    },
    interview_style_templates: [],
    interview_answer_formats: [],
    interview_answer_presets: ['current', 'spoken-points', 'by-question', 'compact-points', 'plain', 'pauses', 'cues'].map(devAnswerFormat),
    interview_knowledge_dir: '',
    interview_check_questions: '',
    interview_profiles: [{ id: 'main', name: '' }],
    interview_active_profile: 'main',
    interview_session: {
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
    },
    capture_warning: '',
    meeting_history: devMeetingHistory(),
    update: {
      state: 'unsupported', current_version: 'dev', available_version: '',
      notes: '', published_at: '', release_url: '', size: 0,
      downloaded_bytes: 0, total_bytes: 0, error: null, installing: false,
    },
    models_state: {
      models: [], total_bytes: 0, cache_path: '', active_whisper: 'medium',
      has_hf_token: false,
      runtime: {
        device: 'cpu', device_preference: 'auto', nvidia_gpu: false, active_device: null,
        // real runtime_snapshot() always carries these; the Models tab gates
        // its body on gpu_name, so the dev fallback must too.
        gpu_name: '', gpu_vram_bytes: null,
      },
      live_streaming: {
        models: [], total_bytes: 0, cache_path: '', active_model: '',
        runtime: { ready: false, version: '', error: 'missing' }, download: null,
      },
      download: null,
    },
    local_setup: {
      supported: false, ready: true, engine: 'local', mode: 'call',
      components: [], download_bytes: 0, disk_bytes: 0, has_groq_key: false,
      has_hf_token: false,
      job: { state: 'idle', stage: '', component: '', done_bytes: 0, total_bytes: 0, error: null },
    },
    contact: { name: 'Naliahach Yakau', telegram: '@Jkstons', email: 'mr.nalegach@gmail.com' },
  };
  const ok = async () => ({ ok: true });
  // DEV archive for the History screen: dates relative to today so every
  // recency group (today, yesterday, this week, earlier) has rows, and a few
  // transcript lines per meeting for the full-text search mock.
  function devMeetingHistory() {
    const now = new Date();
    const at = (daysAgo, hour, minute) => {
      const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo, hour, minute);
      const pad = (value) => String(value).padStart(2, '0');
      return {
        stem: `meeting_${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}_${pad(hour)}-${pad(minute)}-00`,
        saved_at: date.toISOString(),
        day: `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
      };
    };
    const rows = [
      [0, 10, 30, { title: 'Планирование релиза', mode: 'call', duration: 1860, participants: ['Анна'], has_analysis: true, has_qa: true, analysis_icon: 'work',
        summary_excerpt: 'Релиз в четверг при зелёном стейдже; фикс авторизации в ревью.',
        lines: [[11, 'Давай пройдёмся по срокам релиза.'], [724, 'А что с мобильным клиентом? Там же была проблема с авторизацией.'], [738, 'Проблему нашли — истекал токен при фоновом обновлении.']] }],
      [0, 9, 45, { title: 'Стендап команды', mode: 'room', duration: 2112, participants: ['Сергей', 'Ольга', 'Марк'], has_analysis: true, analysis_icon: 'people',
        summary_excerpt: 'Блокер по миграции снят, Сергей берёт метрики, демо переносится на пятницу.',
        lines: [[30, 'Блокер по миграции сняли вчера вечером.'], [95, 'Я возьму дашборд с метриками.']] }],
      [1, 16, 0, { title: 'Интервью · Acme, Senior Backend', mode: 'call', duration: 2900, participants: ['HR Acme'], has_analysis: true, has_interview: true, analysis_icon: 'work',
        summary_excerpt: 'Обсудили миграции без простоя и дизайн очередей; следующий этап — техническое.',
        lines: [[60, 'Расскажите о самом сложном проекте.'], [410, 'Как вы проектировали очереди?']] }],
      [3, 14, 10, { title: '', mode: 'call', duration: 760, participants: ['Сергей'], draft: true,
        excerpt: 'Привет, слушай, по поводу дашборда — я посмотрел вчерашние цифры и…',
        lines: [[0, 'Привет, слушай, по поводу дашборда — я посмотрел вчерашние цифры и…']] }],
      [4, 11, 0, { title: 'Ретро спринта 42', mode: 'online', duration: 3483, participants: ['Анна', 'Сергей', 'Ольга', 'Марк'], has_analysis: true, has_qa: true, analysis_icon: 'notebook',
        summary_excerpt: 'Хорошо: релизный чек-лист. Плохо: долгие ревью. Решили ограничить PR 400 строками.',
        lines: [[300, 'Ревью слишком долгие, по два дня.'], [900, 'Давайте ограничим PR четырьмястами строк.']] }],
      [21, 22, 15, { title: 'Мобильный клиент: баги', mode: 'call', duration: 1291, participants: ['Анна'], has_analysis: false,
        excerpt: 'После обновления падает авторизация через Google.',
        lines: [[291, 'После обновления падает авторизация через Google, воспроизводится на Android 14.']] }],
    ];
    // A synthetic picture per meeting: alternating turns seeded by the row,
    // one ring only for the one-microphone room mode.
    const devPrint = (seed, twoRings) => {
      let state = (seed * 2654435761) >>> 0;
      const next = () => ((state = (Math.imul(state, 1664525) + 1013904223) >>> 0) / 4294967296);
      const outer = [];
      const inner = [];
      let who = 0;
      let left = 0;
      for (let i = 0; i < 48; i += 1) {
        if (left <= 0) { who = next() < 0.22 ? 2 : who === 0 ? 1 : 0; left = 1 + Math.floor(next() * 6); }
        left -= 1;
        const digit = String(3 + Math.floor(next() * 7));
        const mine = who === 0 || (!twoRings && who === 1);
        outer.push(mine ? digit : '0');
        inner.push(twoRings && who === 1 ? digit : '0');
      }
      return { outer: outer.join(''), inner: twoRings ? inner.join('') : '' };
    };
    return rows.map(([daysAgo, hour, minute, data], index) => ({
      ...at(daysAgo, hour, minute),
      print: devPrint(index + 7, data.mode !== 'room'),
      segment_count: data.lines.length * 6,
      excerpt: data.excerpt || data.lines[0][1],
      summary_excerpt: '',
      has_analysis: false,
      has_qa: false,
      has_interview: false,
      draft: false,
      speakers: ['me', ...data.participants],
      ...data,
      __lines: data.lines,
    }));
  }
  function devSearchMeetings(history, query) {
    const needle = String(query || '').trim().toLocaleLowerCase();
    if (needle.length < 2) return [];
    const results = [];
    for (const meeting of history) {
      let first = null;
      let count = 0;
      for (const [start, text] of meeting.__lines || []) {
        const folded = text.toLocaleLowerCase();
        const index = folded.indexOf(needle);
        if (index < 0) continue;
        count += folded.split(needle).length - 1;
        if (!first) {
          const from = Math.max(0, index - 60);
          const to = Math.min(text.length, index + needle.length + 60);
          first = {
            start, snippet: text.slice(from, to), match_start: index - from, match_length: needle.length,
            clipped_start: from > 0, clipped_end: to < text.length,
          };
        }
      }
      if (first) results.push({ stem: meeting.stem, count, ...first });
    }
    return results;
  }
  // --- Recording-context DEV mock helpers (browser only) ------------------
  // Mirrors the backend's owner/generation/revision fencing so the browser
  // demo exercises the same stale-reply rules as the desktop bridge.
  const recordingContextSnapshot = () => ({ ...state.recording_context });
  // DEV capture: the clock, both channel levels and the per-second level
  // history a real recording publishes, from a synthetic conversation.
  function startDevCapture() {
    stopDevCapture();
    const started = Date.now();
    const two = state.mode !== 'room';
    const capture = { me: [], them: two ? [] : null, timer: null };
    const channel = (level) => ({
      level, state: 'ok', message: { key: 'recorder.recording', params: {} },
    });
    capture.timer = setInterval(() => {
      const time = (Date.now() - started) / 1000;
      const syllable = Math.abs(Math.sin(time * 9) * Math.sin(time * 3.1));
      const turn = Math.sin(time * 0.45) + 0.35 * Math.sin(time * 1.3);
      const voice = Number((0.15 + 0.7 * syllable).toFixed(3));
      const me = turn > 0.25 || !two ? voice : 0.02;
      const them = two && turn < -0.25 ? voice : 0.01;
      const second = Math.floor(time);
      for (const [track, level] of [[capture.me, me], [capture.them, them]]) {
        if (!track) continue;
        while (track.length <= second) track.push(0);
        track[second] = Math.max(track[second], Math.round(level * 100));
      }
      eventQueue.push({ kind: 'timer', payload: Number(time.toFixed(2)) });
      eventQueue.push({
        kind: 'channel_health',
        payload: { mode: two ? 'call' : 'room', me: channel(me), them: two ? channel(them) : null },
      });
      eventQueue.push({ kind: 'level', payload: me });
    }, 100);
    state.dev_capture = capture;
  }
  function stopDevCapture() {
    if (state.dev_capture) clearInterval(state.dev_capture.timer);
    state.dev_capture = null;
  }
  function finishDevRecordingContext() {
    stopDevCapture();
    const active = state.recording_context;
    if (active.phase !== 'recording') return;
    state.recording_context = {
      owner: `dev-${Date.now()}`,
      generation: active.generation + 1,
      revision: 0,
      phase: 'draft',
      meeting_title: '',
      them_name: '',
    };
    eventQueue.push({ kind: 'recording_context', payload: recordingContextSnapshot() });
  }
  // --- Interview DEV mock helpers (browser only, synthetic data) ---------
  function devAnswerFormat(id) {
    const sample = (part) => `Dev preview text for the ${part} of the ${id} format. `.repeat(8).trim();
    return {
      id, source: 'dev', shared: ['plain', 'pauses', 'cues'].includes(id) ? '' : sample('common rules'),
      quick: sample('short Quick'), quick_core: sample('Quick opening'),
      full: sample('separate Full'), full_continue: sample('Full continuation'),
    };
  }

  const interviewSnapshot = () => JSON.parse(JSON.stringify(state.interview_session));
  // Preparation profiles: full entries stay here, the settings mirror only
  // carries {id, name} like the real snapshot.
  const devProfileStore = [];
  const devProfileState = () => ({
    ok: true,
    interview_profiles: devProfileStore.map(({ id, name }) => ({ id, name })),
    interview_active_profile: state.interview_active_profile,
    interview_profile: structuredClone(state.interview_profile),
    interview_knowledge_dir: state.interview_knowledge_dir || '',
    interview_check_questions: state.interview_check_questions || '',
  });
  const devSyncProfiles = () => {
    if (!devProfileStore.length) devProfileStore.push({ id: 'main', name: '' });
    const active = devProfileStore.find((entry) => entry.id === state.interview_active_profile) || devProfileStore[0];
    state.interview_active_profile = active.id;
    Object.assign(active, {
      profile: structuredClone(state.interview_profile),
      knowledge_dir: state.interview_knowledge_dir || '',
      check_questions: state.interview_check_questions || '',
    });
  };
  const devOpenProfile = (id) => {
    const entry = devProfileStore.find((item) => item.id === id);
    state.interview_active_profile = entry.id;
    state.interview_profile = structuredClone(entry.profile);
    state.interview_knowledge_dir = entry.knowledge_dir;
    state.interview_check_questions = entry.check_questions;
    const reply = devProfileState();
    const { ok: _ok, ...payload } = reply;
    Object.assign(state, payload);
    eventQueue.push({ kind: 'settings', payload });
    return reply;
  };
  const devProfileName = (name, exceptId = '') => {
    const value = typeof name === 'string' ? name.trim() : '';
    if (!value) return { error: { key: 'error.interviewProfileNameEmpty', params: {} } };
    if (devProfileStore.some((entry) => entry.id !== exceptId && entry.name.toLowerCase() === value.toLowerCase())) {
      return { error: { key: 'error.interviewProfileNameTaken', params: {} } };
    }
    return { value };
  };
  const pushInterviewSession = () => {
    eventQueue.push({ kind: 'interview_session', payload: interviewSnapshot() });
  };
  const DEMO_ANSWER = 'I built contract tests for the API, then moved the stable checks into C# so CI runs them on every commit.';
  const DEMO_DETAILS = 'Example: I started with Postman collections for the new endpoints, then ported the stable checks to xUnit once the contract settled.';
  // Browser development has no native filesystem or folder picker. Its empty
  // mock filesystem reports typed folders as unavailable, never as checked.
  function demoKnowledgeReport() {
    const dir = state.interview_knowledge_dir || '';
    return { ok: true, dir, report: {
      dir, status: dir ? 'missing_dir' : 'disabled', index_exists: false,
      index_sha256: '', index_chars: 0, entries: [],
      summary: { ok: 0, problems: dir ? 1 : 0 },
      problems: dir ? [{ path: dir, status: 'missing_dir' }] : [],
    } };
  }
  function completeDemoInterviewJob(jobId, question) {
    const live = state.interview_session;
    if (live.job_id !== jobId || live.state !== 'running') return;
    live.state = 'ready';
    live.draft = { answer: DEMO_ANSWER, details: DEMO_DETAILS };
    live.history = [...live.history, {
      id: `h${Date.now()}`,
      question,
      answer: DEMO_ANSWER,
      details: DEMO_DETAILS,
      model: 'dev/model',
      model_name: 'Dev Model',
      provider: 'dev',
      usage: null,
      created_at: new Date().toISOString(),
      segments_count: 4,
      snapshot_end: 96.5,
    }];
    pushInterviewSession();
  }
  async function runDemoInterviewJob(clean) {
    const session = state.interview_session;
    // Deterministic provider-error trigger for the browser demo: ask about
    // anything containing "fail" and watch the inline error + Retry card.
    if (!clean.trim()) {
      session.state = 'error';
      session.error = { key: 'error.interviewNoQuestion', params: {} };
      pushInterviewSession();
      return { ok: false, error: session.error, session: interviewSnapshot() };
    }
    if (/fail/i.test(clean)) {
      session.state = 'error';
      session.error = { key: 'error.interviewProviderError', params: {} };
      pushInterviewSession();
      return { ok: false, error: session.error, session: interviewSnapshot() };
    }
    if (!session.session_id) session.session_id = `demo_${Date.now()}`;
    session.enabled = true;
    session.active = true;
    session.state = 'running';
    session.error = '';
    session.question = clean;
    session.submitted_question = clean;
    session.job_id = `job_${Date.now()}`;
    session.draft = { answer: '', details: '' };
    eventQueue.push({
      kind: 'interview_question',
      payload: { session_id: session.session_id, question: clean },
    });
    pushInterviewSession();
    const jobId = session.job_id;
    const sid = session.session_id;
    setTimeout(() => {
      if (state.interview_session.job_id !== jobId) return;
      eventQueue.push({
        kind: 'interview_delta',
        payload: {
          session_id: sid,
          job_id: jobId,
          draft: { answer: 'I built contract tests…', details: '' },
        },
      });
    }, 250);
    setTimeout(() => completeDemoInterviewJob(jobId, clean), 600);
    return { ok: true, session: interviewSnapshot() };
  }
  // One synthetic event per demo strip button: empty / running / delta /
  // error / ready / cancel / retry / savefail.
  function pushDemoInterviewEvent(kind) {
    const session = state.interview_session;
    if (!session.session_id) session.session_id = `demo_${Date.now()}`;
    const sid = session.session_id;
    const idleHistory = session.history;
    switch (kind) {
      case 'empty':
        state.interview_session = {
          enabled: false, session_id: '', active: false,
          profile: { cv_text: '', position: '', instructions: '', language: 'auto' },
          state: 'idle', question: '', submitted_question: '', job_id: '',
          draft: { answer: '', details: '' }, history: [], error: '', save_error: '',
        };
        break;
      case 'running':
        session.enabled = true;
        session.active = true;
        session.state = 'running';
        session.error = '';
        session.question = 'How did you test the API?';
        session.submitted_question = 'How did you test the API?';
        session.job_id = 'job_demo';
        session.draft = { answer: '', details: '' };
        eventQueue.push({
          kind: 'interview_question',
          payload: { session_id: sid, question: session.question },
        });
        break;
      case 'delta':
        eventQueue.push({
          kind: 'interview_delta',
          payload: {
            session_id: sid,
            job_id: session.job_id || 'job_demo',
            draft: { answer: 'I built contract tests…', details: '' },
          },
        });
        return;
      case 'error':
        session.enabled = true;
        session.active = true;
        session.state = 'error';
        session.question = 'How did you test the API?';
        session.submitted_question = 'How did you test the API?';
        session.error = { key: 'error.interviewProviderError', params: {} };
        break;
      case 'ready':
        session.enabled = true;
        session.state = 'ready';
        session.question = 'How did you test the API?';
        session.submitted_question = 'How did you test the API?';
        session.job_id = '';
        session.error = '';
        session.draft = { answer: DEMO_ANSWER, details: DEMO_DETAILS };
        session.history = [...idleHistory, {
          id: `h${Date.now()}`,
          question: 'How did you test the API?',
          answer: DEMO_ANSWER,
          details: DEMO_DETAILS,
          model: 'dev/model',
          model_name: 'Dev Model',
          provider: 'dev',
          usage: null,
          created_at: new Date().toISOString(),
          segments_count: 4,
          snapshot_end: 96.5,
        }];
        break;
      case 'cancel':
        session.state = 'idle';
        session.job_id = '';
        session.draft = { answer: '', details: '' };
        session.error = '';
        break;
      case 'retry':
        session.enabled = true;
        session.active = true;
        session.state = 'error';
        session.submitted_question = 'How did you test the API?';
        session.error = { key: 'error.interviewProviderError', params: {} };
        break;
      case 'savefail':
        session.save_error = { key: 'error.interviewSaveFailed', params: {} };
        break;
      default:
        return;
    }
    pushInterviewSession();
  }
  // The per-entry flags the real backend computes on every list/save.
  const customProfileViews = () => state.custom_api_profiles.map((profile) => ({
    ...profile,
    active: profile.id === state.custom_api_active_id,
    has_key: Boolean(profile.has_key),
  }));
  window.pywebview = {
    api: {
      get_initial_state: async () => state,
      poll: async () => eventQueue.splice(0),
      set_mode: async (value) => {
        state.mode = value;
        state.interview_enabled = value === 'interview';
        eventQueue.push({
          kind: 'settings',
          payload: { mode: value, interview_enabled: state.interview_enabled },
        });
        return { ok: true, mode: value };
      },
      set_engine: async (engine, model) => {
        state.engine = engine;
        if (engine === 'local' || engine === 'nemotron') state.local_engine = engine;
        state.live_transcription = engine === 'nemotron';
        state.live_transcription_method = engine === 'nemotron' ? 'streaming' : 'chunked';
        if (model) state.model = model;
        return {
          ok: true,
          engine,
          model: state.model,
          local_engine: state.local_engine,
          live_transcription: state.live_transcription,
          live_transcription_method: state.live_transcription_method,
        };
      },
      set_model: ok,
      set_local_device: async (value) => {
        state.local_device = value;
        return { ok: true, local_device: value, resolved_device: value === 'cuda' ? 'cuda' : 'cpu', mode: state.mode };
      },
      set_language: ok,
      set_ui_language: async (value) => {
        state.ui_language = value;
        return { ok: true, value };
      },
      set_theme: ok,
      set_theme_style: ok,
      set_animations: async (value) => {
        state.animations = Boolean(value);
        return { ok: true, value: state.animations };
      },
      set_sound_notifications: async (value) => {
        state.sound_notifications = Boolean(value);
        return { ok: true, value: state.sound_notifications };
      },
      set_sound_event: async (event, value) => {
        const fields = {
          summary: 'sound_summary',
          transcription: 'sound_transcription',
          qa: 'sound_qa',
        };
        const field = fields[String(event || '').toLowerCase()];
        if (!field) return { ok: false, error: { key: 'error.invalidSoundEvent', params: {} } };
        state[field] = Boolean(value);
        return { ok: true, event, enabled: state[field] };
      },
      set_sound_volume: async (value) => {
        const volume = Math.min(1, Math.max(0, Number(value)));
        if (!Number.isFinite(volume)) return { ok: false, error: { key: 'error.invalidSoundVolume', params: {} } };
        state.sound_volume = volume;
        return { ok: true, value: volume };
      },
      set_sound_variant: async (event, variant) => {
        const fields = {
          summary: 'sound_summary_variant',
          transcription: 'sound_transcription_variant',
          qa: 'sound_qa_variant',
        };
        const field = fields[String(event || '').toLowerCase()];
        if (!field) return { ok: false, error: { key: 'error.invalidSoundEvent', params: {} } };
        if (![1, 2, 3].includes(variant)) return { ok: false, error: { key: 'error.invalidSoundVariant', params: {} } };
        state[field] = variant;
        return { ok: true, event, variant };
      },
      set_recording_audio_format: async (value) => {
        state.recording_audio_format = value;
        return { ok: true, value };
      },
      set_delete_wav: ok,
      set_auto_save_transcript: async (value) => {
        state.auto_save_transcript = Boolean(value);
        return { ok: true, value: state.auto_save_transcript };
      },
      set_auto_save_analysis: async (value) => {
        state.auto_save_analysis = Boolean(value);
        return { ok: true, value: state.auto_save_analysis };
      },
      set_glossary_auto_apply: async (value) => {
        state.glossary_auto_apply = Boolean(value);
        return { ok: true, value: state.glossary_auto_apply };
      },
      set_analysis_reasoning: async (value) => {
        state.analysis_reasoning = Boolean(value);
        return { ok: true, value: state.analysis_reasoning };
      },
      set_cerebras_analysis_model: async (model) => {
        state.cerebras_model = model;
        return { ok: true, model };
      },
      list_cerebras_analysis_models: async () => ({
        ok: true,
        models: [
          {
            id: 'qwen-3.8-27b', name: 'Qwen 3.8 27B', context_length: 131072,
            strict_tpm: false, max_chunk_chars: 24000, reasoning_off: true,
          },
          {
            id: 'gpt-oss-120b', name: 'GPT-OSS 120B', context_length: 131072,
            strict_tpm: true, max_chunk_chars: 12000, reasoning_off: false,
          },
        ],
      }),
      set_cerebras_reasoning_effort: async (value) => {
        state.cerebras_reasoning_effort = value;
        return { ok: true, reasoning_effort: value };
      },
      get_glossary_draft_state: async () => ({
        ok: true,
        ready: true,
        provider: state.analysis_provider || 'openrouter',
      }),
      get_glossary_draft_prompt: async (description, _target) => ({
        ok: true,
        prompt: `Role or meeting topic: ${String(description || '').trim()}\n\nReturn one JSON object matching this schema exactly: {"entries": [{"term": "…", "variants": ["…"]}]}`,
      }),
      import_glossary_draft: async (text) => {
        const raw = String(text || '');
        try {
          const value = JSON.parse(raw.slice(raw.indexOf('{'), raw.lastIndexOf('}') + 1));
          if (!value || !Array.isArray(value.entries)) throw new Error('entries array missing');
          return { ok: true, entries: value.entries };
        } catch (error) {
          return {
            ok: false,
            error: { key: 'error.draftImportFailed', params: {} },
            detail: String(error?.message || error),
          };
        }
      },
      generate_glossary_draft: async (description, _target, _existing) => {
        const topic = String(description || '').trim();
        if (!topic) {
          return { ok: false, error: { key: 'error.draftDescriptionRequired', params: {} } };
        }
        return {
          ok: true,
          entries: [
            { term: 'Acme Corp', variants: ['Acme', 'Akme Corp'] },
            { term: 'митап', variants: ['митинг'] },
          ],
        };
      },
      set_live_transcription: async (value) => ({ ok: true, value }),
      set_live_transcription_method: async (value) => ({ ok: true, value }),
      set_live_streaming_model: async (value) => ({ ok: true, value }),
      set_live_chunk_seconds: async (value) => ({ ok: true, value }),
      set_post_stop_transcription: async (value) => ({ ok: true, value }),
      set_global_hotkey_start: async (value) => {
        state.global_hotkey_start = String(value || '').trim().toLowerCase();
        return { ok: true, value: state.global_hotkey_start };
      },
      set_global_hotkey_stop: async (value) => {
        state.global_hotkey_stop = String(value || '').trim().toLowerCase();
        return { ok: true, value: state.global_hotkey_stop };
      },
      set_automatic_update_checks: async (enabled) => ({ ok: true, enabled }),
      check_for_updates: async () => ({ ok: false, error: { key: 'error.updateUnsupported' } }),
      download_update: ok,
      cancel_update_download: ok,
      install_update: ok,
      download_model: async (id) => {
        eventQueue.push({
          kind: 'model_download',
          payload: {
            model_id: id, done_bytes: 0, total_bytes: 1, speed_bps: 0,
            eta_seconds: 0, state: 'running', error: null,
          },
        });
        return { ok: true };
      },
      cancel_model_download: ok,
      download_live_runtime: ok,
      download_live_model: ok,
      cancel_live_download: ok,
      delete_live_model: async () => ({ ok: true, freed_bytes: 0 }),
      get_local_setup_plan: async () => state.local_setup,
      download_local_setup: ok,
      cancel_local_setup: ok,
      delete_model: async () => ({ ok: true, freed_bytes: 0 }),
      clear_all_models: async () => ({ ok: true, freed_bytes: 0 }),
      set_openrouter_model: async (model) => ({ ok: true, model }),
      list_openrouter_models: async () => ({
        ok: true,
        models: [
          {
            id: 'openrouter/free',
            name: tNow('openrouter.randomModel'),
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
      set_analysis_provider: async (provider) => {
        state.analysis_provider = provider;
        return { ok: true, provider };
      },
      list_custom_models: async (baseUrl) => ({
        ok: Boolean(baseUrl),
        base_url: (baseUrl || '').replace(/\/$/, ''),
        models: baseUrl ? [
          { id: 'llama-3.2', name: 'Llama 3.2' },
          { id: 'qwen2.5:7b', name: 'Qwen 2.5 7B' },
        ] : [],
        error: baseUrl ? undefined : { key: 'error.customApiInvalidUrl', params: {} },
      }),
      save_custom_profile: async (id, name, baseUrl, model, apiKey) => {
        const cleanUrl = (baseUrl || '').trim().replace(/\/$/, '');
        const profileId = String(id || name || '')
          .toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '')
          .slice(0, 32) || 'CUSTOM';
        let profile = state.custom_api_profiles.find((item) => item.id === profileId);
        if (!profile) {
          profile = { id: profileId, name: name || profileId, base_url: '', model: '', has_key: false };
          state.custom_api_profiles.push(profile);
        }
        profile.name = name;
        profile.base_url = cleanUrl;
        profile.model = model;
        if (apiKey) profile.has_key = true;
        state.custom_api_active_id = profileId;
        state.custom_api_base_url = cleanUrl;
        state.custom_api_model = model;
        const activated = Boolean(cleanUrl && model);
        if (activated) state.analysis_provider = 'custom';
        return {
          ok: true,
          profiles: customProfileViews(),
          active_id: profileId,
          activated,
          profile: customProfileViews().find((item) => item.id === profileId) || null,
        };
      },
      select_custom_profile: async (id) => {
        const profile = state.custom_api_profiles.find((item) => item.id === id);
        if (!profile) return { ok: false, error: { key: 'error.customProfileMissing', params: {} } };
        state.custom_api_active_id = id;
        state.custom_api_base_url = profile.base_url;
        state.custom_api_model = profile.model;
        return {
          ok: true,
          profiles: customProfileViews(),
          active_id: id,
          active: customProfileViews().find((item) => item.active) || null,
        };
      },
      delete_custom_profile: async (id) => {
        state.custom_api_profiles = state.custom_api_profiles.filter((item) => item.id !== id);
        if (state.custom_api_active_id === id) {
          state.custom_api_active_id = state.custom_api_profiles[0]?.id || '';
        }
        const active = customProfileViews().find((item) => item.active) || null;
        state.custom_api_base_url = active?.base_url || '';
        state.custom_api_model = active?.model || '';
        return { ok: true, profiles: customProfileViews(), active_id: state.custom_api_active_id, active, deleted: id };
      },
      delete_custom_profile_key: async (id) => {
        const profile = state.custom_api_profiles.find((item) => item.id === id);
        if (profile) profile.has_key = false;
        return {
          ok: true,
          profiles: customProfileViews(),
          active_id: state.custom_api_active_id,
          active: customProfileViews().find((item) => item.active) || null,
        };
      },
      list_devices: async () => ({
        mic_values: state.mic_values,
        loopback_values: state.loopback_values,
        mic: state.mic,
        loopback: state.loopback,
        loopback_auto: state.loopback_auto,
      }),
      set_devices: ok,
      get_credentials: async () => ({
        GROQ_API_KEY: '', HF_TOKEN: '', OPENROUTER_API_KEY: '', CUSTOM_API_KEY: '',
        CEREBRAS_API_KEY: '', custom_profiles: {},
      }),
      save_credentials: async () => ({
        ok: true,
        groq: { ok: true, message: 'dev' },
        hf: { ok: true, message: 'dev' },
        openrouter: { ok: true, message: 'dev' },
        cerebras: { ok: true, message: 'dev' },
      }),
      verify_credentials: async () => ({
        groq: { ok: true, message: 'dev' },
        hf: { ok: true, message: 'dev' },
        openrouter: { ok: true, message: 'dev' },
        cerebras: { ok: true, message: 'dev' },
      }),
      delete_credential: ok,
      // Synthetic sound check: two voices taking turns, plus the envelope of
      // a capture the browser mock never has.
      sound_check_start: async () => {
        clearInterval(state.sound_check_timer);
        const started = Date.now();
        const two = state.mode !== 'room';
        state.sound_check_timer = setInterval(() => {
          const time = (Date.now() - started) / 1000;
          const syllable = Math.abs(Math.sin(time * 9) * Math.sin(time * 3.1));
          const mine = Math.sin(time * 0.8) > 0;
          const level = Number((0.12 + 0.75 * syllable).toFixed(3));
          eventQueue.push({ kind: 'sound_check_level', payload: { channel: 'me', level: mine ? level : 0.02 } });
          if (two && !mine) eventQueue.push({ kind: 'sound_check_level', payload: { channel: 'them', level } });
        }, 60);
        return { ok: true, channels: two ? ['me', 'them'] : ['me'] };
      },
      sound_check_stop: async () => {
        clearInterval(state.sound_check_timer);
        state.sound_check_timer = null;
        return { ok: true };
      },
      use_windows_devices: async () => {
        window.meThemHeadset?.('on');
        return { ok: true };
      },
      get_capture_envelope: async () => {
        const capture = state.dev_capture;
        if (!capture) return { ok: true, active: false, step: 1, me: [], them: null };
        return {
          ok: true, active: true, step: 1,
          me: capture.me.slice(), them: capture.them ? capture.them.slice() : null,
        };
      },
      start_recording: async (maxSpeakers) => {
        const draft = state.recording_context;
        state.recording_context = {
          owner: `dev-${Date.now()}`,
          generation: draft.generation + 1,
          revision: 0,
          phase: 'recording',
          meeting_title: draft.phase === 'draft' ? draft.meeting_title : '',
          them_name: draft.phase === 'draft' ? draft.them_name : '',
        };
        state.meeting_title = state.recording_context.meeting_title;
        state.them_name = state.recording_context.them_name;
        eventQueue.push({ kind: 'recording_context', payload: recordingContextSnapshot() });
        return { ok: true, max_speakers: maxSpeakers };
      },
      pause_recording: ok,
      stop_recording: async () => {
        finishDevRecordingContext();
        return { ok: true };
      },
      stop_recording_with_context: async (request) => {
        const current = state.recording_context;
        const title = String(request?.meeting_title || '').trim();
        const name = String(request?.them_name || '').trim();
        const stale = !request
          || request.owner !== current.owner
          || request.revision < current.revision
          || (request.revision === current.revision
            && (title !== current.meeting_title || name !== current.them_name));
        if (stale) {
          return { ok: false, stale: true, recording_context: recordingContextSnapshot() };
        }
        current.meeting_title = title;
        current.them_name = name;
        current.revision = request.revision;
        finishDevRecordingContext();
        return { ok: true };
      },
      get_recording_context: async () => recordingContextSnapshot(),
      set_recording_context: async (request) => {
        const current = state.recording_context;
        const title = String(request?.meeting_title || '').trim();
        const name = String(request?.them_name || '').trim();
        const stale = !request
          || request.owner !== current.owner
          || request.revision < current.revision
          || (request.revision === current.revision
            && (title !== current.meeting_title || name !== current.them_name));
        if (stale) {
          return { ok: false, stale: true, recording_context: recordingContextSnapshot() };
        }
        current.meeting_title = title;
        current.them_name = name;
        current.revision = request.revision;
        if (current.phase === 'recording') {
          state.meeting_title = title;
          state.them_name = name;
        }
        return { ok: true, recording_context: recordingContextSnapshot() };
      },
      set_workspace_context: async (stem, field, value) => {
        if (!stem || (field !== 'meeting_title' && field !== 'them_name')) {
          return { ok: false, error: { key: 'error.noDataToSave', params: {} } };
        }
        const clean = String(value || '').trim();
        state[field] = clean;
        return { ok: true, [field]: clean };
      },
      transcribe_last: ok,
      cancel_deferred_pass: async () => ({ ok: true, cancelled: true }),
      cancel_transcription: async () => ({ ok: true, cancelled: true }),
      ask_live_question: async () => ({ ok: true }),
      cancel_live_question: async () => ({ ok: true }),
      // --- Interview scenario: DEV browser mock only ---------------------
      // Synthetic session on synthetic data: exercises empty / running /
      // error / ready / cancel / retry / save-fail without a backend or any
      // real cloud call. Never a production fallback.
      set_interview_style_templates: async (templates) => {
        state.interview_style_templates = Array.isArray(templates)
          ? templates.map((item) => ({ ...item, name: String(item?.name || '').trim() }))
          : [];
        eventQueue.push({ kind: 'settings', payload: { interview_style_templates: state.interview_style_templates } });
        return { ok: true, templates: state.interview_style_templates };
      },
      choose_interview_knowledge_dir: async () => ({ ok: true, cancelled: true, dir: state.interview_knowledge_dir || '', report: null }),
      set_interview_knowledge_dir: async (path) => {
        if (typeof path !== 'string') return { ok: false, error: { key: 'knowledge.failed', params: {} } };
        state.interview_knowledge_dir = path;
        eventQueue.push({ kind: 'settings', payload: { interview_knowledge_dir: path } });
        return demoKnowledgeReport();
      },
      check_interview_knowledge: async () => demoKnowledgeReport(),
      // Synthetic trial answers: no provider is called in the browser mock.
      check_interview_preparation: async (_profile, _formats, question) => {
        await new Promise((resolve) => setTimeout(resolve, 600));
        const part = (answer) => ({
          answer, details: '', resolved_question: String(question), seconds: 1.4,
          provider: 'demo', model: 'Demo model', fallback_used: false,
        });
        return {
          ok: true, question: String(question), kb_files: [],
          quick: part('I start with the **direct answer**, so you hear the point first.\n\n- I keep each point a full sentence I can say aloud.\n- I mark the **key words**, so my eye finds the next thing to say.'),
          full: { ...part('One case from my current project shows it. We had a release with very little time, so I **checked the riskiest path first** and left the rest for the nightly run.'), continues: true },
        };
      },
      cancel_interview_check: ok,
      select_interview_profile: async (id) => {
        devSyncProfiles();
        if (!devProfileStore.some((entry) => entry.id === id)) return { ok: false, error: { key: 'error.interviewProfileMissing', params: {} } };
        return devOpenProfile(id);
      },
      create_interview_profile: async (name, copy) => {
        devSyncProfiles();
        const checked = devProfileName(name);
        if (checked.error) return { ok: false, error: checked.error };
        const source = devProfileStore.find((entry) => entry.id === state.interview_active_profile);
        const id = `dev${Date.now().toString(36)}`;
        devProfileStore.push(copy === true
          ? { ...structuredClone(source), id, name: checked.value }
          : { id, name: checked.value, profile: { ...state.interview_profile, cv_text: '', position: '', instructions: '' }, knowledge_dir: '', check_questions: '' });
        return devOpenProfile(id);
      },
      rename_interview_profile: async (id, name) => {
        devSyncProfiles();
        const checked = devProfileName(name, id);
        if (checked.error) return { ok: false, error: checked.error };
        devProfileStore.find((entry) => entry.id === id).name = checked.value;
        return devOpenProfile(state.interview_active_profile);
      },
      delete_interview_profile: async (id) => {
        devSyncProfiles();
        const index = devProfileStore.findIndex((entry) => entry.id === id);
        if (devProfileStore.length < 2) return { ok: false, error: { key: 'error.interviewProfileLast', params: {} } };
        devProfileStore.splice(index, 1);
        const next = id === state.interview_active_profile ? devProfileStore[Math.max(0, index - 1)].id : state.interview_active_profile;
        return devOpenProfile(next);
      },
      set_interview_profile: async (profile, enabled, formats, checkQuestions) => {
        state.interview_enabled = enabled === true;
        if (Array.isArray(formats)) state.interview_answer_formats = structuredClone(formats);
        if (typeof checkQuestions === 'string') state.interview_check_questions = checkQuestions;
        state.interview_profile = {
          cv_text: '', position: '', style: '', style_template: '', instructions: '',
          language: 'auto', english_level: 'normal',
          ...((profile && typeof profile === 'object') ? profile : {}),
        };
        const session = state.interview_session;
        session.enabled = state.interview_enabled;
        session.profile = { ...state.interview_profile };
        session.error = '';
        if (session.enabled && !session.session_id) {
          session.session_id = `demo_${Date.now()}`;
        }
        eventQueue.push({ kind: 'interview_session', payload: interviewSnapshot() });
        return { ok: true, session: interviewSnapshot() };
      },
      get_interview_session: async () => interviewSnapshot(),
      ask_interview_answer: async (question) => runDemoInterviewJob(String(question || '')),
      retry_interview_answer: async () => {
        const submitted = String(state.interview_session.submitted_question || '');
        if (!submitted) {
          return { ok: false, error: { key: 'error.interviewNoQuestion', params: {} } };
        }
        return runDemoInterviewJob(submitted);
      },
      cancel_interview_answer: async () => {
        const session = state.interview_session;
        session.state = 'idle';
        session.job_id = '';
        session.draft = { answer: '', details: '' };
        session.error = '';
        eventQueue.push({ kind: 'interview_session', payload: interviewSnapshot() });
        return { ok: true, session: interviewSnapshot() };
      },
      save_interview_session: async () => {
        const session = state.interview_session;
        // Deterministic save-failure trigger for the browser demo: put
        // "fail" in the position field, save, watch the retry card.
        if (/fail/i.test(String(session.profile?.position || ''))) {
          session.save_error = { key: 'error.interviewSaveFailed', params: {} };
          eventQueue.push({ kind: 'interview_session', payload: interviewSnapshot() });
          return { ok: false, error: session.save_error, session: interviewSnapshot() };
        }
        session.save_error = '';
        eventQueue.push({ kind: 'interview_session', payload: interviewSnapshot() });
        return { ok: true, session: interviewSnapshot() };
      },
      // Direct synthetic event injector for the DEV demo strip
      // (InterviewPanel, rendered only behind import.meta.env.DEV).
      __interview_demo: async (kind) => {
        pushDemoInterviewEvent(kind);
        return { ok: true };
      },
      save_outputs: ok,
      analyze_transcript: ok,
      generate_meeting_title: async () => {
        await new Promise((resolve) => setTimeout(resolve, 900));
        const title = 'Релиз 2.4: блокеры и план выкатки';
        eventQueue.push({
          kind: 'meeting_context',
          payload: { them_name: '', meeting_title: title, loaded: true, mode: 'call', meeting_glossary: [] },
        });
        return { ok: true, applied: true, meeting_title: title };
      },
      ask_transcript: ok,
      cancel_analysis: ok,
      cancel_question: ok,
      save_analysis: ok,
      list_meetings: async () => ({ ok: true, meetings: state.meeting_history }),
      search_meetings: async (query) => ({ ok: true, query, results: devSearchMeetings(state.meeting_history, query) }),
      export_meeting: async (stem) => ({ ok: true, path: `${stem}.export.md` }),
      load_meeting: async (stem) => {
        const meeting = state.meeting_history.find((item) => item.stem === stem);
        if (!meeting) return { ok: false, error: { key: 'error.meetingNotFound' } };
        // The release-planning row opens a full demo meeting (chapters,
        // decisions, tasks, silent source audio) for judging the canvas.
        const demo = meeting.title === DEMO_MEETING_TITLE ? demoMeetingPayload() : null;
        state.demo_audio_seconds = demo ? meeting.duration : 0;
        eventQueue.push(
          { kind: 'has_wav', payload: Boolean(demo) },
          {
            kind: 'done',
            payload: [stem, demo ? demo.segments : [
              { start: 0, speaker: 'me', text: 'Обсудили цели и текущий статус.' },
              { start: 45, speaker: 'them', text: 'Сверили сроки и следующие шаги.' },
            ], 'call'],
          },
          { kind: 'analysis_done', payload: demo ? demo.analysis : meeting.has_analysis ? {
            summary: 'Команда сверила план релиза.',
            decisions: [], tasks: [], questions: [], chapters: [],
            model: 'dev/model', parts: 1,
          } : null },
          { kind: 'analysis_saved', payload: meeting.has_analysis },
          { kind: 'analysis_job', payload: false },
          { kind: 'analysis_state', payload: meeting.has_analysis ? 'ready' : 'idle' },
          { kind: 'meeting_loaded', payload: meeting },
          ...(demo ? [{
            kind: 'meeting_context',
            payload: { them_name: 'Анна', meeting_title: meeting.title, loaded: true, meeting_glossary: [] },
          }] : []),
        );
        return { ok: true, meeting };
      },
      get_meeting_audio: async () => (state.demo_audio_seconds
        ? { ok: true, tracks: [{ url: silentTrackUrl(state.demo_audio_seconds) }] }
        : { ok: true, tracks: [] }),
      clear_recordings: async (maxAgeDays) =>
        maxAgeDays == null ? ok() : { ok: true, deleted: 0, skipped: 0, freed_bytes: 0 },
      copy_transcript: ok,
      copy_saved_meeting: ok,
      open_folder: async () => {},
      open_openrouter_privacy: async () => {},
      copy_telegram_contact: ok,
      copy_email_contact: ok,
      set_glossary: async (values) => ({ ok: true, glossary: Array.isArray(values) ? values : [] }),
      set_meeting_glossary: async (values) => ({ ok: true, meeting_glossary: Array.isArray(values) ? values : [] }),
      save_glossary_template: async (name, terms) => {
        const templates = Array.isArray(state.glossary_templates) ? state.glossary_templates.slice() : [];
        const cleanName = String(name || '').replace(/\s+/g, ' ').trim();
        if (!cleanName) return { ok: false, error: { key: 'error.templateNameEmpty', params: {} } };
        const template = { name: cleanName, terms: Array.isArray(terms) ? terms : [] };
        const key = cleanName.toLowerCase();
        const index = templates.findIndex((t) => String(t.name || '').toLowerCase() === key);
        if (index >= 0) templates[index] = template;
        else templates.push(template);
        state.glossary_templates = templates;
        eventQueue.push({ kind: 'glossary_templates', payload: { templates } });
        return { ok: true, template };
      },
      rename_glossary_template: async (oldName, newName) => {
        const templates = Array.isArray(state.glossary_templates) ? state.glossary_templates.slice() : [];
        const cleanNew = String(newName || '').replace(/\s+/g, ' ').trim();
        if (!cleanNew) return { ok: false, error: { key: 'error.templateNameEmpty', params: {} } };
        const key = String(oldName || '').toLowerCase();
        const index = templates.findIndex((t) => String(t.name || '').toLowerCase() === key);
        if (index < 0) return { ok: false, error: { key: 'error.templateNotFound', params: {} } };
        if (templates.some((t, i) => i !== index && String(t.name || '').toLowerCase() === cleanNew.toLowerCase())) {
          return { ok: false, error: { key: 'error.templateNameExists', params: {} } };
        }
        const renamed = { ...templates[index], name: cleanNew };
        templates[index] = renamed;
        state.glossary_templates = templates;
        eventQueue.push({ kind: 'glossary_templates', payload: { templates } });
        return { ok: true, template: renamed };
      },
      delete_glossary_template: async (name) => {
        const templates = Array.isArray(state.glossary_templates) ? state.glossary_templates.slice() : [];
        const key = String(name || '').toLowerCase();
        const index = templates.findIndex((t) => String(t.name || '').toLowerCase() === key);
        if (index < 0) return { ok: true, deleted: false };
        templates.splice(index, 1);
        state.glossary_templates = templates;
        eventQueue.push({ kind: 'glossary_templates', payload: { templates } });
        return { ok: true, deleted: true };
      },
      apply_glossary_template: async (name) => {
        const templates = Array.isArray(state.glossary_templates) ? state.glossary_templates : [];
        const template = templates.find(
          (t) => String(t.name || '').toLowerCase() === String(name || '').toLowerCase(),
        );
        if (!template) return { ok: false, error: { key: 'error.templateNotFound', params: {} } };
        // Mirrors the backend: the meeting glossary keeps the structured
        // entries (canonical + variants), flattened only at the prompt side.
        return {
          ok: true,
          meeting_glossary: template.terms,
          template: { name: template.name, entries: template.terms },
        };
      },
      apply_template_to_transcript: async (name, previewOnly) => ({
        ok: true,
        applied: 0,
        changes: [],
        preview: Boolean(previewOnly),
      }),
      undo_template_apply: async () => ({ ok: true, undone: false }),
      improve_transcript: async () => ({ ok: true }),
      set_them_name: async (name) => ({ ok: true, them_name: String(name || '') }),
      set_speaker_names: async (names) => ({
        ok: true,
        names: names && typeof names === 'object' ? names : {},
      }),
      set_me_name: async (name) => ({ ok: true, me_name: String(name || '') }),
      set_meeting_title: async (title) => ({ ok: true, meeting_title: String(title || '') }),
      pick_audio_files: async () => ({ ok: true, cancelled: true, files: [] }),
      transcribe_imported_batch: async () => ({ ok: true }),
      cancel_batch: async () => ({ ok: true }),
      minimize_window: async () => {},
      set_fullscreen: async (enabled) => {
        state.window_fullscreen = Boolean(enabled);
        return { ok: true, fullscreen: state.window_fullscreen };
      },
      close_window: async () => {},
      exit_wait_and_save: async () => {},
      exit_now: async () => {},
      cancel_exit_confirm: async () => {},
      configure_tray: ok,
      configure_tray_meet: ok,
      configure_tray_hint: ok,
      get_meet_auto_state: async () => ({
        ok: true,
        settings: { enabled: false, new_meeting: 'ask', stop: 'leave', engine: 'nemotron' },
        rules: [],
        state: { enabled: false },
        available: null,
      }),
    },
  };
  attachGhostDemoApi(window.pywebview.api, state, eventQueue);
  attachShareDevApi(window.pywebview.api, state, eventQueue);
  // The capture simulation follows whichever start/stop the demo layers
  // installed, so the recorder gets a clock, levels and a level history.
  const devApi = window.pywebview.api;
  const devStart = devApi.start_recording;
  devApi.start_recording = async (...args) => {
    const reply = await devStart(...args);
    if (reply?.ok) startDevCapture();
    return reply;
  };
  for (const name of ['stop_recording', 'stop_recording_with_context']) {
    const devStop = devApi[name];
    devApi[name] = async (...args) => {
      stopDevCapture();
      return devStop(...args);
    };
  }
  installDevSetupScenario(devApi, state, eventQueue);
  installDevHeadset(eventQueue);
  console.warn('pywebview not found — using Vite dev API');
}

// DEV only: `?headset=on` starts with a headset, `meThemHeadset(state)` in the
// console plugs one in or out: off, seen, on, phones, other, room. `marks` are
// the seconds of a recording at which it changed.
function installDevHeadset(eventQueue) {
  const mic = (kind) => ({ kind, name: `Dev ${kind} microphone`, on: kind === 'headset', moving: false });
  const out = (kind) => ({ kind, name: `Dev ${kind}`, on: kind === 'headphones', moving: false });
  const auto = { me: true, them: true };
  const pictures = {
    off: { worn: false, boom: false, me: mic('built_in'), them: out('speakers'), auto },
    seen: { worn: true, boom: true, me: { ...mic('built_in'), moving: true }, them: { ...out('speakers'), moving: true }, auto },
    on: { worn: true, boom: true, me: mic('headset'), them: out('headphones'), auto },
    phones: { worn: true, boom: false, me: mic('built_in'), them: out('headphones'), auto },
    other: { worn: true, boom: true, me: mic('external'), them: out('headphones'), auto: { me: false, them: true } },
    room: { worn: true, boom: true, me: mic('headset'), them: null, auto },
  };
  window.meThemHeadset = (state = 'on', marks = []) => {
    if (!pictures[state]) return Object.keys(pictures);
    eventQueue.push({ kind: 'audio_devices', payload: { ...pictures[state], marks } });
    return state;
  };
  window.meThemHeadset(new URLSearchParams(window.location.search).get('headset') || 'off');
}

// DEV only: a fresh install for the readiness row and the not-ready disc.
// `?setup=fresh|downloading|groq` picks the starting point, `?lang=` the
// interface language (as Windows would seed it), `?gpu=1` an NVIDIA machine.
// Sizes are the real catalogue ones, so the screen shows what users will see.
function installDevSetupScenario(devApi, state, eventQueue) {
  const params = new URLSearchParams(window.location.search);
  const scenario = params.get('setup');
  const lang = params.get('lang');
  if (lang) state.ui_language = lang;
  // A plain dev run reports ready, so the old screens stay as they were.
  state.record_readiness = { ready: true, engine: state.engine, mode: state.mode, reason: null, target: null };
  state.key_presence = { groq: false, openrouter: false, cerebras: false, hf: false };
  devApi.get_record_readiness = async () => state.record_readiness;
  if (!scenario) return;

  const gpu = params.get('gpu') === '1';
  const quant = 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M';
  state.engine = 'local';
  state.local_engine = 'local';
  state.models_state.runtime.nvidia_gpu = gpu;
  state.models_state.runtime.device = gpu ? 'cuda' : 'cpu';
  state.models_state.live_streaming.models = [{
    id: quant, name: 'Nemotron 3.5 0.6B Q4_K_M', quant: 'Q4_K_M', downloaded: false,
    download_bytes: 495_831_520, languages: ['auto', 'en', 'es', 'de', 'fr', 'pt', 'ru', 'ja', 'zh'],
  }];
  const nemotronLanguages = ['en', 'es', 'de', 'fr', 'pt', 'ru', 'ja', 'zh'];
  const nemotron = nemotronLanguages.includes(String(state.ui_language).split('-')[0]);
  const components = nemotron
    ? [
      { id: 'live-runtime', name_key: 'localSetup.componentLiveRuntime', download_bytes: 81_000_000, disk_bytes: 81_000_000 },
      { id: quant, name_key: 'localSetup.componentNemotron', name: 'Nemotron 3.5 0.6B Q4_K_M', download_bytes: 495_831_520, disk_bytes: 495_831_520 },
    ]
    : [
      gpu
        ? { id: 'runtime', name_key: 'localSetup.componentRuntime', download_bytes: 2_100_000_000, disk_bytes: 4_400_000_000 }
        : { id: 'runtime', name_key: 'localSetup.componentRuntimeCpu', download_bytes: 350_000_000, disk_bytes: 950_000_000 },
      { id: 'whisper-small', name_key: 'localSetup.componentWhisper', name: 'Whisper small', download_bytes: 483_000_000, disk_bytes: 483_000_000 },
    ];
  const sum = (key) => components.reduce((total, item) => total + item[key], 0);
  const target = {
    engine: nemotron ? 'nemotron' : 'local',
    mode: 'call',
    model: nemotron ? quant : 'small',
    components,
    download_bytes: sum('download_bytes'),
    disk_bytes: sum('disk_bytes'),
    install: 'setup',
    needs_hf_token: false,
  };
  // A fresh install starts on the recommended engine, so the sidebar and the
  // readiness row name the same thing.
  state.engine = target.engine;
  state.local_engine = target.engine;
  if (nemotron) {
    state.live_streaming_model = quant;
    state.models_state.live_streaming.active_model = quant;
    state.live_transcription = true;
    state.live_transcription_method = 'streaming';
  } else {
    state.model = 'small';
  }
  const notReady = (reason) => ({
    ready: false, engine: state.engine, mode: 'call', reason, error: null, blank_slate: true, target,
  });
  state.record_readiness = scenario === 'groq' ? notReady('key') : notReady('setup');
  if (scenario === 'groq') {
    state.engine = 'groq';
    state.record_readiness.engine = 'groq';
  }
  const idleJob = { state: 'idle', stage: '', component: '', done_bytes: 0, total_bytes: 0, error: null };
  state.local_setup = {
    ...state.local_setup, supported: true, ready: false, engine: target.engine, mode: 'call',
    components, download_bytes: target.download_bytes, disk_bytes: target.disk_bytes, job: idleJob,
  };

  let timer = null;
  const emitSetup = (job) => {
    state.local_setup = { ...state.local_setup, job };
    eventQueue.push({ kind: 'local_setup', payload: state.local_setup });
  };
  const becomeReady = (engine) => {
    state.engine = engine;
    if (engine !== 'groq') state.local_engine = engine;
    if (engine === 'nemotron') {
      const live = state.models_state.live_streaming;
      state.models_state = {
        ...state.models_state,
        live_streaming: {
          ...live,
          active_model: quant,
          runtime: { ready: true, version: 'dev', error: null },
          models: live.models.map((model) => ({ ...model, downloaded: true })),
        },
      };
      eventQueue.push({ kind: 'models_state', payload: state.models_state });
    }
    state.record_readiness = { ready: true, engine, mode: 'call', reason: null, target: null };
    eventQueue.push({ kind: 'settings', payload: { engine } });
    eventQueue.push({ kind: 'record_readiness', payload: state.record_readiness });
  };
  const runDownload = (startShare = 0) => {
    clearInterval(timer);
    const total = target.download_bytes;
    let done = Math.round(total * startShare);
    const tickJob = () => {
      let before = 0;
      const current = components.find((item) => {
        if (done < before + item.download_bytes) return true;
        before += item.download_bytes;
        return false;
      }) || components[components.length - 1];
      return {
        state: 'running', stage: current.id === 'live-runtime' || current.id === 'runtime' ? 'runtime' : 'model',
        component: current.id, done_bytes: Math.min(current.download_bytes, done - before),
        total_bytes: current.download_bytes, error: null,
      };
    };
    emitSetup(tickJob());
    timer = setInterval(() => {
      done += Math.round(total / 90);
      if (done >= total) {
        clearInterval(timer);
        timer = null;
        emitSetup({ ...idleJob, state: 'complete', stage: 'complete' });
        becomeReady(target.engine);
        return;
      }
      emitSetup(tickJob());
    }, 200);
  };
  devApi.download_local_setup = async () => {
    runDownload(0);
    return { ok: true };
  };
  devApi.cancel_local_setup = async () => {
    clearInterval(timer);
    timer = null;
    emitSetup({ ...idleJob, state: 'cancelled' });
    return { ok: true };
  };
  devApi.save_credentials = async (groq) => {
    const saved = Boolean(String(groq || '').trim());
    if (saved) state.key_presence = { ...state.key_presence, groq: true };
    return {
      ok: true,
      groq: saved ? { ok: true, message: 'dev' } : { ok: false, message: { key: 'error.groqKeyMissing' } },
    };
  };
  const devSetEngine = devApi.set_engine;
  devApi.set_engine = async (engine, model) => {
    const reply = await devSetEngine(engine, model);
    if (engine === 'groq' && state.key_presence.groq) becomeReady('groq');
    return reply;
  };
  if (scenario === 'downloading') setTimeout(() => runDownload(0.42), 600);
}

function api() {
  return window.pywebview && window.pywebview.api;
}

// Transient banner + durable log entry in one call. Warnings and errors also go
// to the session message log (store.js ``pushMessage``) so a problem the user
// looked away from is still there after the toast expires; info/ok toasts stay
// transient. ``target`` optionally points the log back at the view/tab the
// problem belongs to.
function stallPayload(value) {
  const stalled = Boolean(value && value.stalled === true);
  const seconds = stalled && Number.isFinite(value.seconds) ? Math.max(0, value.seconds) : 0;
  return { stalled, seconds };
}

export function showToast(message, kind = 'info', target = null) {
  const id = Date.now() + Math.random();
  toasts.update((t) => [...t, { id, message, kind }]);
  announce(message, { urgent: kind === 'error' });
  if (kind === 'error' || kind === 'warn') {
    pushMessage({ kind, message, target });
  }
}

// A headset came or went (REC-008). The big disc says it below its legend;
// beside live text the disc is small, and on other screens there is none, so
// there it is a toast. A hidden window finds the headphones already on.
let headsetTimer = null;
function tellHeadset(news) {
  clearTimeout(headsetTimer);
  headsetLine.set(null);
  if (!get(windowVisible)) return;
  if (get(view) !== 'recorder' || get(liveActive)) {
    const toast = () => showToast(tNow(news.key), /on$/i.test(news.key) ? 'ok' : 'info');
    if (/seen$/i.test(news.key)) headsetTimer = setTimeout(toast, FOUND_TOAST_MS);
    else toast();
    return;
  }
  headsetLine.set(news);
  headsetTimer = setTimeout(() => headsetLine.set(null), news.offer ? OFFER_MS : NOTE_MS);
  announce({ key: news.key }, { channel: 'recording' });
}

// Call meetings freeze the bare role token as the display name when no name
// was set (diarize/assign.py). In the sidebar field that token must not read
// as if the interlocutor is literally named "Them" — treat it as "no name".
// Transcripts keep the role token as their label by design (the app's brand).
// Exported because the set_them_name response echo in meeting-context.js
// applies it too: a backend-side "them" (restored draft) must not re-enter
// the field.
export function sanitizeRoleName(value) {
  const name = String(value || '').trim();
  return ['them', 'me'].includes(name.toLowerCase()) ? '' : name;
}


export function applyEvent(ev) {
  maybePlayCompletionSound(ev);
  switch (ev.kind) {
    case 'status': {
      // The screens and the activity pill own transcription progress;
      // backend status strings that narrate a running transcription (and the
      // now backend-only diarizing note) must not reach the titlebar and
      // freeze there for the whole pass.
      const key = ev.payload && typeof ev.payload === 'object' ? ev.payload.key : '';
      if (key === 'status.transcribing') break;
      const channel = {
        'status.analysisReady': 'summary', 'status.analysisAutosaved': 'summary', 'status.analysisSaved': 'summary',
        'status.analysisCancelled': 'summary', 'status.questionReady': 'question',
        'status.questionCancelled': 'question',
        'status.transcriptionCancelled': 'transcription',
        'status.savedRecording': 'recording',
      }[key];
      // These statuses originate at terminal job paths, unlike *_done events
      // which are also replayed when opening saved meetings.
      if (channel && JSON.stringify(ev.payload) !== JSON.stringify(get(status))) announce(ev.payload, { channel });
      status.set(ev.payload || '');
      break;
    }
    case 'level': level.set(ev.payload); break;
    case 'sound_check_level': noteSoundCheckLevel(ev.payload); break;
    case 'channel_health': channelHealth.set(ev.payload); break;
    case 'capture_warning': {
      const warning = Array.isArray(ev.payload) && ev.payload.length === 0
        ? ''
        : (ev.payload || '');
      captureWarning.set(warning);
      // The banner itself lives in the transcript view; the log entry points
      // back there so the user can find the state it describes.
      if (warning) {
        pushMessage({ kind: 'warn', message: warning, target: { view: 'transcript' } });
      }
      break;
    }
    case 'devices': devices.set(ev.payload); break;
    case 'audio_devices': {
      const news = headsetNews(get(audioDevices), ev.payload);
      audioDevices.set(ev.payload || null);
      if (news) tellHeadset(news);
      break;
    }
    case 'recording_saves':
      recordingSaves.set(Array.isArray(ev.payload) ? ev.payload : []);
      break;
    case 'state':
      const interviewWasPaused = get(recState) === 'paused';
      if (ev.payload !== get(recState)) {
        const key = { recording: 'status.recording', paused: 'status.paused', saving: 'status.savingWav' }[ev.payload];
        if (key) announce({ key }, { channel: 'recording' });
      }
      recState.set(ev.payload);
      if (ev.payload === 'recording' && !interviewWasPaused) {
        // Freeze the interlocutor name for live-draft labels: a name typed
        // mid-call applies to the final transcript, not to already-shown lines.
        const activeContext = get(recordingContext);
        liveThemName.set(activeContext.initialized && activeContext.phase === 'recording'
          ? activeContext.them_name : get(themName));
        transcriptSaveState.set('idle');
        transcriptionError.set('');
        analysis.set(null);
        analysisState.set('idle');
        analysisError.set('');
        questionHistory.set([]);
        questionCompletion.set(null);
        questionState.set('idle');
        questionError.set('');
        meetingTab.set('transcript');
        transcriptFocus.set(null);
        currentMeeting.set(null);
        view.set('recorder');
        liveTranscript.set([]);
        liveUnstable.set({ me: null, them: null });
        liveGeneration = null;
        liveLagWarned = false;
        liveLag.set(0);
        liveLagKnown.set(false);
        liveState.set({ phase: 'streaming', at: Date.now() });
        // A fresh recording starts with an empty live-draft thread: questions
        // asked during the previous recording live in its Questions tab, not
        // in the new drawer.
        liveQuestionHistory.set([]);
        liveQuestionState.set('idle');
        liveQuestionError.set('');
        liveQuestionProgress.set([0, 0]);
        liveQuestionDraft.set('');
        // Authoritative Start clear for the interview scenario: a new capture
        // owns a new session. The mode/scenario state and the saved preparation
        // survive (they shape the NEXT recording too); the manual question
        // correction, the pending guard, and any stale error do not. A
        // rejected Start never reaches this branch, so a failed attempt
        // cannot discard the previous retryable session.
        bumpInterviewRevision();
        interviewSession.update((previous) => ({
          ...emptyInterviewSession(),
          enabled: previous.enabled,
          profile: { ...previous.profile },
        }));
        interviewEdit.set(null);
        interviewPending.set(false);
        analysisFocus.set({
          ...(get(settings).analysis_focus || { sections: ['decisions', 'tasks', 'questions', 'chapters'], emphasis: 'standard' }),
          instructions: '',
        });
        transcriptDraft.set(false);
        transcriptQuality.set('');
        // A fresh recording replaces the previous meeting entirely: the
        // auto-apply card belonged to the old transcript and must not leak
        // into the new one.
        glossaryAutoApplied.set(null);
      }
      break;
    case 'timer': recordingElapsed.set(ev.payload); break;
    case 'transcription_stage':
      if (ev.payload !== get(transcriptionStage)) {
        announce({ key: transcriptionAnnouncement(ev.payload, [0, 0]) }, { channel: 'transcription' });
      }
      transcriptionStage.set(ev.payload || 'transcribing');
      // A stage transition marks the beginning of work whose completion
      // cannot be measured yet (model load, diarization, or a long cloud
      // chunk). Clear the previous numeric value so it cannot look frozen.
      // The titlebar line deliberately stays out of transcription: the
      // screen (or the activity pill when the screen does not show it) owns
      // this progress (single-progress rule), and a repeating percent in the
      // status line only duplicated it.
      transcriptionProgress.set([0, 0]);
      break;
    case 'progress':
      if (transcriptionAnnouncement(get(transcriptionStage), ev.payload) !== transcriptionAnnouncement(get(transcriptionStage), get(transcriptionProgress))) {
        announce({ key: transcriptionAnnouncement(get(transcriptionStage), ev.payload) }, { channel: 'transcription' });
      }
      transcriptionProgress.set(ev.payload);
      break;
    case 'warn': showToast(ev.payload, 'warn'); break;
    case 'error': {
      clearAnnouncement('transcription');
      clearAnnouncement('recording');
      transcriptionError.set(ev.payload || '');
      // The recovery banner and the recorder carry the retry for a failed
      // save or transcription, so the log entry points back at the recorder.
      showToast(ev.payload, 'error', { view: 'recorder' });
      break;
    }
    case 'transcription_warning':
      transcriptionWarning.set(ev.payload || '');
      // Like the capture warning, the banner renders in the transcript view.
      if (ev.payload) {
        pushMessage({
          kind: 'warn',
          message: ev.payload,
          target: { view: 'transcript' },
        });
      }
      break;
    case 'has_wav': hasWav.set(ev.payload); break;
    case 'has_transcript':
      hasTranscript.set(ev.payload);
      if (!ev.payload) {
        transcriptSaveState.set('idle');
        transcript.set([]);
        transcriptMode.set(null);
        transcriptDraft.set(false);
        currentMeeting.set(null);
      }
      break;
    case 'transcription_state':
      if (ev.payload === 'running' && get(transcriptionState) !== 'running') {
        announce({ key: 'rightbar.transcribing' }, { channel: 'transcription' });
      }
      transcriptionState.set(ev.payload);
      if (ev.payload === 'running') {
        // The capture timer is deliberately left alone here. It freezes at its
        // final value after Stop and only a new Start resets it (the backend's
        // ``timer`` 0.0); the readout and the sidebar both report the displayed
        // meeting's own duration (``displayDuration``), so neither a
        // re-transcription nor a post-Stop final pass can surface a stale
        // capture time. The titlebar line deliberately stays out of
        // transcription — the sidebar stage card owns it end to end — and any
        // stale line (an error or cancel from the previous attempt) is
        // cleared here so it cannot stay pinned over the whole new run.
        status.set('');
        transcriptionProgress.set([0, 0]);
        transcriptionStage.set('transcribing');
        transcriptSaveState.set('idle');
        // Improve keeps the complete quick/improved transcript usable while
        // the replacement ASR runs. A truly fresh transcription has no
        // quality provenance and still clears the workspace as before.
        if (!get(transcriptDraft) && !get(transcriptQuality)) {
          transcript.set([]);
          transcriptMode.set(null);
          view.set('recorder');
        }
        transcriptionError.set('');
        transcriptionWarning.set('');
        analysis.set(null);
        analysisState.set('idle');
        analysisError.set('');
        questionHistory.set([]);
        questionCompletion.set(null);
        questionState.set('idle');
        questionError.set('');
        meetingTab.set('transcript');
        transcriptFocus.set(null);
        // A new pass replaces the transcript the card described: hide it for
        // the duration and never resurrect it afterwards (a no-op pass
        // re-emits nothing, so the card would otherwise survive forever).
        glossaryAutoApplied.set(null);
      }
      if (ev.payload === 'idle') transcriptionProgress.set([0, 0]);
      break;
    case 'batch':
      batch.set(ev.payload || {
        state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
        current: null, current_name: '', jobs: [],
      });
      break;
    case 'batch_progress': {
      const [index, done, total] = ev.payload || [];
      if (typeof index !== 'number') break;
      batch.update((b) => {
        const jobs = b.jobs.map((job, i) => (
          i === index ? { ...job, progress: [done, total] } : job
        ));
        return { ...b, jobs };
      });
      break;
    }
    case 'analysis_state':
      if (ev.payload === 'running' && get(analysisState) !== 'running') {
        announce({ key: 'status.analyzing' }, { channel: 'summary' });
      }
      analysisState.set(ev.payload);
      if (ev.payload === 'running') meetingTab.set('summary');
      // Leaving the running state (success, error, cancel) ends the live
      // phase stream — the card must not survive its run.
      else analysisPhase.set(null);
      break;
    case 'analysis_progress': {
      analysisProgress.set(ev.payload);
      // Surface the analysis percent in the titlebar line, but never fight
      // the recording/transcription status — those matter more mid-flow and
      // analysis runs in the background (it may overlap a fresh recording).
      // A single-request analysis (total <= 1) has no meaningful percent:
      // it would sit at 0% for the whole model call, then jump. Mark the
      // label indeterminate instead so the titlebar pulses rather than
      // looking stuck.
      if (get(recState) === 'idle' && get(transcriptionState) !== 'running') {
        const total = Number(ev.payload[1]) || 0;
        status.set(total > 1
          ? { key: 'status.analyzingProgress', params: { percent: pctOf(ev.payload) } }
          : { key: 'status.analyzing', params: {}, indeterminate: true });
      }
      break;
    }
    case 'analysis_phase': {
      // Live summary-generation phase stream. The reducer enforces the
      // consumer rules: `reset` discards the accumulated tail and written
      // counter, unknown event types are ignored, and `reasoning` replaces
      // (never appends to) the tail — the bridge sends the full window each
      // time. `idle` clears the state outright.
      const previous = get(analysisPhase);
      const next = applyPhaseEvent(previous, ev.payload);
      analysisPhase.set(next);
      if (next && (next.phase !== previous?.phase || next.part !== previous?.part || next.parts !== previous?.parts)) {
        const keys = { reason: 'summary.phaseReasonTitle', write: 'summary.phaseWriteTitle', merge: 'summary.phaseMergeTitle', finalize: 'summary.phaseFinalizeTitle' };
        const message = next.phase === 'send'
          ? { key: next.parts > 1 ? 'summary.phaseSendTitle' : 'summary.phaseSendSingleTitle', params: { part: next.part, parts: next.parts } }
          : { key: keys[next.phase] };
        announce(message, { channel: 'summary' });
      }
      break;
    }
    case 'analysis_error': {
      const changed = JSON.stringify(get(analysisError)) !== JSON.stringify(ev.payload || '');
      analysisError.set(ev.payload || '');
      if (ev.payload && changed) {
        clearAnnouncement('summary');
        showToast(ev.payload, 'error', { view: 'transcript', meetingTab: 'summary' });
      }
      break;
    }
    case 'analysis_done':
      analysis.set(ev.payload || null);
      // This event is also a workspace snapshot: load_meeting may re-emit
      // the previous saved summary while its replacement is still running.
      // The phase stream continues until a terminal state. Every terminal path
      // (success/error/cancel) also sends `phase: idle` or leaves `running`,
      // which clears the phase via analysis_phase / analysis_state.
      if (ev.payload) {
        analysisError.set('');
        meetingTab.set('summary');
      }
      break;
    case 'analysis_saved':
      analysisSaved.set(ev.payload === true);
      break;
    case 'analysis_job':
      analysisJobRunning.set(ev.payload === true);
      break;
    case 'admission':
      applyAdmission(ev.payload);
      break;
    case 'deferred_passes':
      deferredPasses.set(Array.isArray(ev.payload) ? ev.payload : []);
      break;
    case 'results_on_old_text':
      resultsOnOldText.set(ev.payload === true);
      break;
    case 'transcription_stalled':
      transcriptionStalled.set(stallPayload(ev.payload));
      break;
    // A short informational message, e.g. "summary and answers were reset".
    case 'notice':
      showToast(ev.payload, 'info');
      break;
    case 'question_job':
      questionJobRunning.set(ev.payload === true);
      break;
    case 'question_state':
      if (ev.payload === 'running' && get(questionState) !== 'running') {
        questionCompletion.set(null);
        announce({ key: 'questions.searching' }, { channel: 'question' });
      }
      if (ev.payload !== 'running' && ev.payload !== 'ready') questionCompletion.set(null);
      if (ev.payload !== 'running') questionDraft.set('');
      questionState.set(ev.payload);
      if (ev.payload === 'running') {
        meetingTab.set('questions');
        questionAnswerSeen.set(false);
      }
      break;
    case 'question_progress': {
      questionProgress.set(ev.payload);
      if (get(recState) === 'idle' && get(transcriptionState) !== 'running') {
        const total = Number(ev.payload[1]) || 0;
        status.set(total > 1
          ? { key: 'status.searchingAnswerProgress', params: { percent: pctOf(ev.payload) } }
          : { key: 'status.searchingAnswer', params: {}, indeterminate: true });
      }
      break;
    }
    case 'question_delta': {
      // Streamed preview of the running answer. Silent on purpose: no
      // announcement per delta; the final answer is announced once.
      const text = typeof ev.payload?.text === 'string' ? ev.payload.text : '';
      if (!text || get(questionState) === 'running') questionDraft.set(text);
      break;
    }
    case 'question_error': {
      const changed = JSON.stringify(get(questionError)) !== JSON.stringify(ev.payload || '');
      questionError.set(ev.payload || '');
      if (ev.payload && changed) {
        questionCompletion.set(null);
        clearAnnouncement('question');
        showToast(ev.payload, 'error', { view: 'transcript', meetingTab: 'questions' });
      }
      break;
    }
    case 'question_done':
      if (ev.payload) {
        if (get(questionState) === 'running') {
          questionCompletion.set({
            entry: ev.payload, stem: get(currentMeeting)?.stem, at: Date.now(),
            // The text was already on screen: the final card settles in place
            // instead of unfolding as if it had just arrived.
            streamed: get(questionDraft) !== '',
          });
        }
        questionHistory.update((items) => [...items, ev.payload].slice(-50));
        questionError.set('');
        meetingTab.set('questions');
      }
      break;
    case 'question_reset':
      questionCompletion.set(null);
      questionDraft.set('');
      questionHistory.set([]);
      questionState.set('idle');
      questionError.set('');
      break;
    case 'question_restore':
      questionCompletion.set(null);
      questionHistory.set(Array.isArray(ev.payload) ? ev.payload : []);
      break;
    case 'live_question_state':
      if (ev.payload !== get(liveQuestionState)) {
        if (ev.payload === 'running') announce({ key: 'questions.searching' }, { channel: 'live-question' });
        else if (ev.payload === 'idle' && get(liveQuestionState) === 'running') announce({ key: 'status.questionCancelled' }, { channel: 'live-question' });
      }
      if (ev.payload !== 'running') liveQuestionDraft.set('');
      liveQuestionState.set(ev.payload);
      break;
    case 'live_question_delta': {
      const text = typeof ev.payload?.text === 'string' ? ev.payload.text : '';
      if (!text || get(liveQuestionState) === 'running') liveQuestionDraft.set(text);
      break;
    }
    case 'live_question_error':
      if (ev.payload && JSON.stringify(ev.payload) !== JSON.stringify(get(liveQuestionError))) {
        announce(ev.payload, { urgent: true, channel: 'live-question' });
      }
      liveQuestionError.set(ev.payload);
      break;
    case 'live_question_progress':
      liveQuestionProgress.set(ev.payload || [0, 0]);
      break;
    case 'live_question_done':
      if (ev.payload && get(liveQuestionState) === 'running') announce({ key: 'status.questionReady' }, { channel: 'live-question' });
      liveQuestionHistory.update((items) => [...items, ev.payload].slice(-50));
      liveQuestionDraft.set('');
      liveQuestionState.set('ready');
      liveQuestionError.set('');
      break;
    case 'live_question_reset':
      liveQuestionHistory.set([]);
      liveQuestionDraft.set('');
      liveQuestionState.set('idle');
      liveQuestionError.set('');
      break;
    case 'interview_session': {
      // Full snapshot replaces history once — never appended to — so a
      // retried snapshot cannot duplicate entries. Accepts the direct public
      // snapshot or the {ok, session} wrapper (see normalizeInterviewSnapshot).
      // Bumps the authoritative revision first so any in-flight method reply
      // captured before this event reads as stale and cannot overwrite it.
      bumpInterviewRevision();
      const next = normalizeInterviewSnapshot(ev.payload);
      const previous = get(interviewSession);
      interviewSession.set(next);
      // Coarse job transitions only: per-token streaming stays silent (no
      // per-delta announcements, no scroll stealing in the panel).
      if (next.state === 'running' && previous.state !== 'running') {
        announce({ key: 'interview.asking' }, { channel: 'interview' });
      } else if (next.state === 'ready' && previous.state === 'running') {
        announce({ key: 'interview.ready' }, { channel: 'interview' });
      } else if (next.state === 'idle' && previous.state === 'running') {
        // Error completions land on state 'error'; a silent return to idle
        // with no new history entry is a cancellation (Stop, Exit, or the
        // user). A grown history means the answer landed just before the
        // cancel raced it — announce the suggestion, not the cancel.
        if (next.history.length === previous.history.length) {
          announce({ key: 'interview.cancelled' }, { channel: 'interview' });
        } else {
          announce({ key: 'interview.ready' }, { channel: 'interview' });
        }
      }
      if (next.state === 'error' && next.error
        && JSON.stringify(next.error) !== JSON.stringify(previous.error)) {
        clearAnnouncement('interview');
        announce(next.error, { urgent: true, channel: 'interview' });
        // The question that failed stays on screen with Retry; the toast is
        // the transient signal, the inline card is the durable one.
        showToast(next.error, 'error', { view: 'recorder' });
      }
      if (next.save_error
        && JSON.stringify(next.save_error) !== JSON.stringify(previous.save_error)) {
        // A sidecar write failure is distinct from a provider error: the
        // whole session stays in memory and the panel offers "Retry saving".
        showToast(next.save_error, 'warn', { view: 'recorder' });
      }
      break;
    }
    case 'interview_delta': {
      if (ev.payload?.tier) {
        const next = applyGhostTierDelta(get(interviewSession), ev.payload);
        if (next) {
          interviewSession.set(next);
          // Trace (INT-014): acknowledge the attempt's own text once applied.
          if (String(ev.payload.draft_owner?.attempt_id ?? '') === String(ev.payload.attempt_id ?? '')) {
            ackGhostDraft(ev.payload);
          }
        }
        break;
      }
      // Streaming draft for the CURRENT running job only. Stale generations
      // (a late answer of a cancelled task, another meeting) are dropped, so
      // a delta can never revive a cancelled task or start new state.
      const draft = matchInterviewDelta(get(interviewSession), ev.payload);
      if (draft) interviewSession.update((session) => ({ ...session, draft }));
      break;
    }
    case 'interview_question': {
      // The backend's automatic question choice for the current session.
      // Manual edits live in a separate store and are never overwritten here.
      const question = matchInterviewQuestion(get(interviewSession), ev.payload);
      if (question !== null) {
        interviewSession.update((session) => ({ ...session, question }));
      }
      break;
    }
    case 'ghost_state':
      applyGhostState(ev.payload);
      break;
    case 'ghost_action':
      applyGhostAction(ev.payload);
      break;
    case 'storage': storage.set(ev.payload); break;
    case 'meeting_history': meetings.set(ev.payload || []); break;
    case 'meeting_loaded': {
      // ``refresh``: a background pass rewrote the open meeting. The text
      // changes in place; the reader stays on their screen and tab.
      const { refresh, ...meeting } = ev.payload || {};
      currentMeeting.set(ev.payload ? meeting : null);
      transcriptSaveState.set('saved');
      if (!refresh) view.set('transcript');
      // A plain meeting restore removes the stale interview tab: the previous
      // meeting's suggestions must never read as this meeting's. A live
      // recording session is never touched here (history stays reachable
      // while capture runs); its own interview_session snapshot owns it. The
      // scenario state and saved preparation persist — only the session does
      // not. A restored interview meeting follows up with its own
      // interview_session event, which re-populates the tab.
      const live = get(interviewSession);
      if (!live.active && live.state !== 'running') {
        bumpInterviewRevision();
        interviewSession.update((previous) => ({
          ...emptyInterviewSession(),
          enabled: previous.enabled,
          profile: { ...previous.profile },
        }));
        interviewEdit.set(null);
      }
      break;
    }
    case 'transcript_draft': transcriptDraft.set(Boolean(ev.payload)); break;
    case 'draft_saved': transcriptDraft.set(true); break;
    case 'transcript_quality': transcriptQuality.set(ev.payload || ''); break;
    case 'recording_context':
      applyRecordingContext(ev.payload);
      break;
    case 'share_job':
      applyShareJob(ev.payload);
      break;
    case 'meetings_folder':
      meetingsFolder.set(ev.payload || null);
      break;
    case 'meet_state':
      meetState.set(ev.payload && typeof ev.payload === 'object' ? ev.payload : { enabled: false });
      break;
    case 'meeting_context':
      meetingGlossary.set(ev.payload?.meeting_glossary || []);
      // Record the backend-authored values before mirroring them into the
      // editable fields: the sidebar suppresses its echo for a value it just
      // received (BUG-001a) — echoing a pushed empty title back would erase
      // the stored title of the open saved meeting.
      themNamePushed.set(sanitizeRoleName(ev.payload?.them_name));
      meetingTitlePushed.set(ev.payload?.meeting_title || '');
      themName.set(sanitizeRoleName(ev.payload?.them_name));
      meetingTitle.set(ev.payload?.meeting_title || '');
      // ``loaded`` marks a saved meeting open in the workspace: the sidebar
      // fields then edit that meeting (persisted) instead of pending context.
      meetingMetaLoaded.set(ev.payload?.loaded === true);
      meetingMetaMode.set(ev.payload?.mode || '');
      break;
    case 'exit_confirm':
      exitConfirmOpen.set(true);
      break;
    case 'theme':
      applyTheme(ev.payload);
      break;
    case 'theme_style':
      applyThemeStyle(ev.payload);
      break;
    case 'settings':
      if (ev.payload && 'interview_knowledge_dir' in ev.payload) {
        interviewKnowledgeRevision.update((revision) => revision + 1);
      }
      settings.update((s) => ({ ...s, ...ev.payload }));
      if (ev.payload && ('engine' in ev.payload || 'mode' in ev.payload || 'model' in ev.payload
        || 'live_streaming_model' in ev.payload || 'language' in ev.payload)) {
        refreshReadiness();
      }
      if (ev.payload && 'window_fullscreen' in ev.payload) {
        fullscreen.set(ev.payload.window_fullscreen === true);
      }
      break;
    case 'glossary_templates':
      glossaryTemplates.set(
        Array.isArray(ev.payload?.templates) ? ev.payload.templates : [],
      );
      break;
    case 'glossary_auto_applied':
      // A successful deterministic post pass (backend applies BEFORE the
      // disk write, so workspace, saved files, and this card always agree).
      // A no-op never emits, so no card appears. The backend ``stats`` is a
      // {term: count} dict; the card renders it as "term" ×count pairs.
      glossaryAutoApplied.set({
        stem: ev.payload?.stem || '',
        applied: Number(ev.payload?.applied) || 0,
        stats: Object.entries(ev.payload?.stats || {}).map(([term, count]) => ({
          term,
          count: Number(count) || 0,
        })),
      });
      break;
    case 'update': {
      const previous = get(updateStatus);
      updateStatus.set(ev.payload);
      const next = ev.payload;
      if (next?.error && JSON.stringify(next.error) !== JSON.stringify(previous?.error)) {
        announce(next.error, { urgent: true, channel: 'update' });
      } else if (next?.installing && !previous?.installing) {
        announce({ key: 'update.verifying' }, { channel: 'update' });
      } else if (next?.state !== previous?.state) {
        const key = { downloading: 'update.downloading', cancelled: 'error.updateCancelled', ...(previous?.state === 'downloading' ? { ready: 'feedback.updateReady' } : {}) }[next?.state];
        if (key) announce({ key }, { channel: 'update' });
      }
      if (
        ['available', 'ready'].includes(ev.payload?.state) && previous?.state !== 'downloading'
        && !['available', 'ready'].includes(previous?.state)
      ) {
        showToast(tNow('update.availableToast', { version: ev.payload.available_version }), 'info');
      }
      break;
    }
    case 'done': {
      const meta = ev.payload[3] || {};
      const draft = Boolean(meta.draft);
      // ``finalizing`` is set for both the legacy live-draft re-publish
      // (draft true) and the improve flow, where the committed quick/improved
      // transcript is re-published while the replacement ASR runs (draft
      // false). Either way the workspace is mid-transcription and must stay
      // in the running state so the quick-card keeps its Cancel action.
      const finalizing = Boolean(meta.finalizing);
      const quality = draft ? '' : (meta.quality || 'unknown');
      if (!finalizing && ev.payload[2] !== 'saved' && get(transcriptionState) === 'running') {
        announce({ key: 'status.savedSegments', params: { count: ev.payload[1].length } }, { channel: 'transcription' });
      }
      transcriptSaveState.set('idle');
      transcript.set(ev.payload[1]);
      transcriptMode.set(ev.payload[2]);
      transcriptDraft.set(draft);
      transcriptQuality.set(quality);
      transcriptionError.set('');
      hasTranscript.set(ev.payload[1].length > 0);
      transcriptionState.set(finalizing ? 'running' : 'ready');
      if (!finalizing) {
        status.set({ key: 'status.savedSegments', params: { count: ev.payload[1].length } });
      }
      if (!meta.refresh) { meetingTab.set('transcript'); transcriptFocus.set(null); }
      const previousMeeting = get(currentMeeting);
      const nextMeeting = {
        ...(previousMeeting || {}),
        stem: ev.payload[0],
      };
      if (Number.isFinite(meta.duration)) nextMeeting.duration = meta.duration;
      currentMeeting.set(nextMeeting);
      if (!meta.refresh) view.set('transcript');
      break;
    }
    case 'partial':
      // Live (in-recording) deltas for Call/Online room: (stem, [segments],
      // "call"). Each payload carries only the newly transcribed window; the
      // store appends and keeps the merged list sorted by start.
      liveTranscript.update((segments) => [...segments, ...(ev.payload[1] || [])]
        .sort((left, right) => (left.start || 0) - (right.start || 0)));
      liveUnstable.set({ me: null, them: null });
      break;
    case 'live_delta': {
      const payload = ev.payload || {};
      const generation = Number(payload.generation);
      if (!Number.isFinite(generation)) break;
      if (liveGeneration === null) {
        liveGeneration = generation;
      } else if (generation > liveGeneration) {
        // Backend generations are monotonically increasing. A newer one
        // means the adopted generation was stale — an old-recording event
        // that was still queued when the start reset ran (a fast
        // Stop -> Start within one poll cycle). Everything accumulated so
        // far belongs to that previous recording; rebuild from this one.
        liveGeneration = generation;
        liveTranscript.set([]);
        liveUnstable.set({ me: null, them: null });
      }
      if (generation !== liveGeneration || !['recording', 'paused'].includes(get(recState))) break;
      const committed = Array.isArray(payload.committed) ? payload.committed : [];
      if (committed.length) {
        liveTranscript.update((segments) => [...segments, ...committed]
          .sort((left, right) => (left.start || 0) - (right.start || 0)));
      }
      if (payload.stream === 'me' || payload.stream === 'them') {
        liveUnstable.update((tails) => ({
          ...tails,
          [payload.stream]: payload.unstable || null,
        }));
      }
      break;
    }
    case 'live_state':
      // Worker-level live phase ('streaming' | 'processing'); the drawer
      // timestamps the transition to show how long a chunk has been running.
      liveState.set({ phase: ev.payload || 'streaming', at: Date.now() });
      break;
    case 'live_lag': {
      // Seconds of captured sound the live text has not reached yet. The first
      // one also marks that this recording is measured at all.
      const lag = Math.max(0, Number(ev.payload) || 0);
      liveLag.set(lag);
      liveLagKnown.set(true);
      if (lag >= LIVE_LAG_WARN_SECONDS && !liveLagWarned) {
        liveLagWarned = true;
        showToast(
          { key: 'live.behindHint', params: { seconds: Math.round(lag) } },
          'warn',
          { view: 'recorder' },
        );
      }
      break;
    }
    case 'models_state': {
      const previousDownload = get(modelDownload);
      announceDownload(previousDownload, ev.payload?.download, 'model-download');
      announceDownload(get(modelsState)?.live_streaming?.download, ev.payload?.live_streaming?.download, 'live-download');
      modelsState.set(ev.payload);
      modelDownload.set(ev.payload?.download ?? null);
      refreshReadiness();
      if (previousDownload?.state === 'running' && !ev.payload?.download) {
        const done = (ev.payload?.models || []).find(
          (m) => m.id === previousDownload.model_id && m.downloaded,
        );
        if (done) showToast(tNow('settings.localModelsDownloaded', { name: done.name }), 'ok');
      }
      break;
    }
    case 'model_download':
      announceDownload(get(modelDownload), ev.payload, 'model-download');
      modelDownload.set(ev.payload);
      break;
    case 'live_download':
      announceDownload(get(modelsState)?.live_streaming?.download, ev.payload, 'live-download');
      modelsState.update((state) => ({
        ...state,
        live_streaming: {
          ...(state.live_streaming || {}),
          download: ev.payload || null,
        },
      }));
      break;
    case 'record_readiness':
      recordReadiness.set(ev.payload || null);
      break;
    case 'window_visibility':
      windowVisible.set(ev.payload?.visible !== false);
      break;
    case 'key_presence':
      keyPresence.set({ groq: false, openrouter: false, cerebras: false, hf: false, ...(ev.payload || {}) });
      refreshReadiness();
      break;
    case 'local_setup': {
      const previous = get(localSetup)?.job;
      const job = ev.payload?.job;
      localSetup.set(ev.payload);
      if (job?.error && JSON.stringify(job.error) !== JSON.stringify(previous?.error)) {
        announce(job.error, { urgent: true, channel: 'setup' });
      } else if (job?.state === 'running' && (previous?.state !== 'running' || job.stage !== previous?.stage)) {
        announce({ key: `localSetup.stage.${job.stage || 'starting'}` }, { channel: 'setup' });
      } else if (job?.state === 'cancelled' && previous?.state !== 'cancelled') {
        announce({ key: 'error.localRuntimeCancelled' }, { channel: 'setup' });
      }
      // A setup that ended (either way) changes what Start can do.
      if (job?.state !== 'running' && previous?.state === 'running') refreshReadiness(0);
      if (job?.state === 'complete' && previous?.state !== 'complete') {
        clearAnnouncement('setup');
        localSetupDialog.update((dialog) => ({ ...dialog, open: false }));
        showToast(tNow('localSetup.complete'), 'ok');
      }
      break;
    }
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
  const initialStyle = s.theme_style === 'indigo' ? 'indigo' : 'studio';
  settings.set({ ...s, theme: initialTheme, theme_style: initialStyle });
  recordingSaves.set(Array.isArray(s.recording_saves) ? s.recording_saves : []);
  if (s.recording_context) applyRecordingContext(s.recording_context);
  fullscreen.set(s.window_fullscreen === true);
  // Reflect the persisted "Animations" preference (Settings → Appearance) onto
  // <html>. The subscription covers the initial seed, SettingsDialog optimistic
  // updates, and backend ``settings`` events alike (it fires immediately).
  unsubMotion = settings.subscribe((s) => applyMotion(s.animations));
  initLocale(s.ui_language);
  try {
    await api().configure_tray(tNow('tray.open'), tNow('tray.exit'));
  } catch { /* tray is optional outside the Windows desktop host */ }
  await configureTrayMeet();
  await configureShareLabels();
  try {
    if (typeof api()?.get_meet_auto_state === 'function') {
      const meet = await api().get_meet_auto_state();
      if (meet?.ok && meet.state) meetState.set(meet.state);
    }
  } catch { /* older hosts have no Meet auto-record */ }
  devices.set({
    mic_values: s.mic_values,
    loopback_values: s.loopback_values,
    mic: s.mic,
    loopback: s.loopback,
    loopback_auto: s.loopback_auto,
  });
  captureWarning.set(
    Array.isArray(s.capture_warning) && s.capture_warning.length === 0
      ? ''
      : (s.capture_warning || ''),
  );
  hasWav.set(Boolean(s.has_wav));
  hasTranscript.set(Boolean(s.has_transcript));
  transcriptDraft.set(Boolean(s.transcript_is_draft));
  transcriptQuality.set(s.transcript_quality || '');
  transcriptionState.set(s.transcription_state || 'idle');
  transcriptionWarning.set(s.transcription_warning || '');
  batch.set(s.batch || {
    state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
    current: null, current_name: '', jobs: [],
  });
  analysis.set(s.analysis || null);
  analysisSaved.set(s.analysis_saved === true);
  analysisJobRunning.set(s.analysis_job_running === true);
  applyAdmission(s.admission);
  deferredPasses.set(Array.isArray(s.deferred_passes) ? s.deferred_passes : []);
  resultsOnOldText.set(s.results_on_old_text === true);
  transcriptionStalled.set(stallPayload(s.transcription_stalled));
  questionJobRunning.set(s.question_job_running === true);
  analysisState.set(s.analysis_state || 'idle');
  // A fresh connect can never resume a live phase stream (the backend starts
  // idle); clear any stale state so a leftover card cannot survive a reload.
  if ((s.analysis_state || 'idle') !== 'running') analysisPhase.set(null);
  analysisError.set(s.analysis_error || '');
  if (s.analysis_focus) {
    analysisFocus.set({
      sections: Array.isArray(s.analysis_focus.sections)
        ? s.analysis_focus.sections
        : ['decisions', 'tasks', 'questions', 'chapters'],
      emphasis: s.analysis_focus.emphasis || 'standard',
      instructions: '',
    });
  }
  questionHistory.set(s.question_history || []);
  questionCompletion.set(null);
  questionState.set(s.question_state || 'idle');
  questionError.set(s.question_error || '');
  // Interview snapshot: the direct public snapshot or the {ok, session}
  // wrapper (normalizeInterviewSnapshot accepts both). Settings carry the
  // persisted interview_enabled/profile through the generic settings merge.
  // Counts as authoritative hydration: any reply captured before init must
  // read as stale so a wrong-meeting snapshot cannot win after reload.
  if (s.interview_session && typeof s.interview_session === 'object') {
    bumpInterviewRevision();
    interviewSession.set(normalizeInterviewSnapshot(s.interview_session));
  }
  applyGhostState(s.interview_ghost_state || {});
  if (s.mode === 'interview' && s.interview_ghost_default !== false
      && (s.streaming_engine_values || ['nemotron']).includes(s.engine)
      && !get(ghostState).enabled) {
    await setGhostMode(true);
  }
  storage.set(s.storage || {
    bytes: 0, limit_bytes: 5 * 1024 ** 3, ratio: 0,
    over_limit: false, count: 0, path: '',
  });
  meetings.set(s.meeting_history || []);
  meetingGlossary.set(s.meeting_glossary || []);
  glossaryTemplates.set(
    Array.isArray(s.glossary_templates) ? s.glossary_templates : [],
  );
  if (unsubMeetingGlossary) unsubMeetingGlossary();
  let skipMeetingGlossaryEcho = true;
  unsubMeetingGlossary = meetingGlossary.subscribe((values) => {
    if (skipMeetingGlossaryEcho) {
      skipMeetingGlossaryEcho = false;
      return;
    }
    call('set_meeting_glossary', values).catch(() => {});
  });
  updateStatus.set(s.update || {
    state: 'idle', current_version: s.version, available_version: '',
    notes: '', published_at: '', release_url: '', size: 0,
    downloaded_bytes: 0, total_bytes: 0, error: null, installing: false,
  });
  if (s.models_state) {
    modelsState.set(s.models_state);
    modelDownload.set(s.models_state.download ?? null);
  }
  recordReadiness.set(s.record_readiness ?? null);
  if (s.key_presence) keyPresence.set(s.key_presence);
  if (s.local_setup) localSetup.set(s.local_setup);
  applyTheme(initialTheme);
  applyThemeStyle(initialStyle);
  pollLoop();
}

// A probe can publish every 50 ms. Draining two updates in one Svelte
// turn loses the first contour, including a short attack between paints.
export function bridgePollDelay() {
  const { me, them, meSpectrum, themSpectrum } = get(soundCheck);
  const active = (me > 0.2 && meSpectrum?.length) || (them > 0.2 && themSpectrum?.length);
  if (!active || !get(windowVisible) || globalThis.document?.hidden) return POLL_MS;
  const reduced = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  return motionReduced(get(settings).animations, reduced) ? POLL_MS : METER_POLL_MS;
}

async function pollLoop() {
  try {
    const events = await api().poll();
    for (const ev of events) applyEvent(ev);
  } catch (e) {
    // window not ready yet
  }
  setTimeout(pollLoop, bridgePollDelay());
}

export const call = (method, ...args) => api()[method](...args);

// Optimistic full-screen toggle: the window is updated right away (it is a
// window control, not configuration), and the store falls back to the state
// the bridge reports — or to the previous state when the call fails.
export async function setFullscreen(enabled) {
  const target = Boolean(enabled);
  const previous = get(fullscreen);
  if (target === previous) return previous;
  fullscreen.set(target);
  try {
    const result = await api().set_fullscreen(target);
    if (result?.ok === false) fullscreen.set(previous);
    else if (typeof result?.fullscreen === 'boolean') fullscreen.set(result.fullscreen);
  } catch {
    fullscreen.set(previous);
  }
  return get(fullscreen);
}

export async function setUiLanguage(value) {
  const result = await call('set_ui_language', value);
  if (result?.ok) {
    try {
      await call('configure_tray', tNow('tray.open'), tNow('tray.exit'));
    } catch { /* tray may be unavailable in browser development */ }
    await configureTrayMeet();
    await configureShareLabels();
  }
  return result;
}

// Localized label of the tray's Meet auto-record pause switch (shown by the
// backend only while the feature is on), and the one-time notice shown the
// first time x hides the window. Older hosts lack the methods.
async function configureTrayMeet() {
  try {
    if (typeof api()?.configure_tray_meet === 'function') {
      await api().configure_tray_meet(tNow('meet.tray'));
    }
    if (typeof api()?.configure_tray_hint === 'function') {
      await api().configure_tray_hint(tNow('tray.hideHintTitle'), tNow('tray.hideHintBody'));
    }
  } catch { /* tray is optional outside the Windows desktop host */ }
}

// Words for the names and headings of shared files. The backend never
// translates, and its folder worker starts only once it has them.
async function configureShareLabels() {
  const file = (key, params) => tNow(`share.file.${key}`, params);
  try {
    if (typeof api()?.configure_share_labels !== 'function') return;
    await api().configure_share_labels({
      folder: file('folder'),
      recording: file('recording'),
      transcript: file('transcript'),
      summary: file('summary'),
      questions: file('questions'),
      meet_link: tNow('share.meetLink'),
      call_link: tNow('share.callLink'),
      call: tNow('mode.call'),
      online: tNow('mode.online'),
      room: tNow('mode.room'),
      meeting: file('meeting'),
      me: file('me'),
      them: file('them'),
      unknown: file('unknown'),
      speaker: tNow('transcript.defaultSpeaker', { number: '{number}' }),
      participants: file('participants'),
      draft: file('draft'),
      decisions: tNow('summary.decisions'),
      tasks: tNow('summary.tasks'),
      key_questions: tNow('summary.questions'),
      chapters: tNow('summary.chapters'),
      assignee: tNow('summary.assignee', { name: '{name}' }),
      deadline: tNow('summary.deadline', { date: '{date}' }),
      minutes: file('minutes', { minutes: '{minutes}' }),
      hours: file('hours', { hours: '{hours}', minutes: '{minutes}' }),
    });
  } catch { /* older hosts cannot share */ }
}

// Session log viewer: thin wrappers over the logs bridge methods. The cursor
// is the backend's monotonic seq — it survives buffer trims.
export const getSessionLog = (since = 0) => call('get_session_log', since);
export const copySessionLog = () => call('copy_session_log');
export const saveSessionLog = () => call('save_session_log');

// Interview preparation: the native report is independent of the live session.
export const chooseInterviewKnowledgeDir = () => call('choose_interview_knowledge_dir');
export const setInterviewKnowledgeDir = (path) => call('set_interview_knowledge_dir', path);
export const checkInterviewKnowledge = () => call('check_interview_knowledge');
