import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import {
  settings,
  interviewSession,
  interviewEdit,
  interviewPending,
  getInterviewRevision,
} from './store.js';
import { tNow as t } from './i18n.svelte.js';
import { emptyKnowledge, normalizeKnowledge } from './interview-knowledge.js';

// Interview scenario (INT-001..007): preparation profile, manual question,
// answer jobs, and history. Pure snapshot/event rules live here next to the
// thin API wrappers so Node tests drive the whole contract without a window.
//
// Backend contract (provider-neutral, implemented by gui/webapi/interview.py):
//   set_interview_profile(profile: dict, enabled: bool)
//   get_interview_session()
//   ask_interview_answer(question: str = "")
//   retry_interview_answer()
//   cancel_interview_answer()
//   save_interview_session()
// Every reply is {ok, error?, session?}. get_interview_session answers either
// a direct public snapshot or a {ok: true, session} wrapper — both are
// accepted. Error payloads are locale-agnostic {key, params} message payloads
// rendered through $msg, never translated client-side.

// DEV-only demo strip flag for InterviewPanel (the `__interview_demo`
// synthetic states). Evaluated at runtime: the Vite dev server defines
// import.meta.env.DEV, production builds define it as false, and plain Node
// has no env object at all — so this is false outside `vite dev` without
// relying on any build-time replacement. Lives here (not in the component)
// so the static undeclared-reference guard keeps passing on plain syntax.
const META_ENV = ((import.meta || {}).env || {});
export const INTERVIEW_DEMO_STRIP = META_ENV.DEV === true;
// A synthetic meeting on the recorder's conversation disc for design work:
// `?disc=demo` in the Vite dev server only. Spelled `import.meta.env` so
// Vite injects the object in dev; plain Node has none and reads false.
const VITE_DEV = Boolean(import.meta.env && import.meta.env.DEV);
export const DISC_DEMO = VITE_DEV && typeof location !== 'undefined'
  && new URLSearchParams(location.search).get('disc') === 'demo';

// Preparation and question bounds mirrored from analysis/interview.py and
// settings validation: over-limit input is rejected with an honest message,
// never silently clipped.
export const INTERVIEW_LIMITS = {
  cv: 40000,
  // Since alpha.351 ``position`` holds the whole vacancy (role, company, JD).
  position: 8000,
  // Personal rules also hold what the former answer-style field carried.
  instructions: 10000,
  question: 4000,
  prompt: 8000,
};

export const ENGLISH_LEVELS = ['normal', 'b2', 'b1'];
export const FULL_MODES = ['auto_continue', 'manual_continue', 'standalone'];
// What an answer does when the preparation is silent about the asked experience.
export const EXPERIENCE_GAPS = ['approach', 'own'];

export function fullMode(profile) {
  return FULL_MODES.includes(profile?.full_mode) ? profile.full_mode : FULL_MODES[0];
}

export const INTERVIEW_STATES = ['idle', 'running', 'ready', 'error'];

export function emptyProfile() {
  return {
    cv_text: '', position: '', style: '', style_template: '', instructions: '',
    language: 'auto', english_level: 'normal',
    answer_format: 'spoken-points', full_mode: FULL_MODES[0], experience_gap: EXPERIENCE_GAPS[0],
  };
}

export function emptySession() {
  return {
    enabled: false,
    session_id: '',
    active: false,
    profile: emptyProfile(),
    state: 'idle',
    question: '',
    submitted_question: '',
    job_id: '',
    draft: { answer: '', details: '' },
    history: [],
    error: '',
    save_error: '',
    tiers: {},
    knowledge: emptyKnowledge(),
  };
}

// Client-side preparation validation. Returns a list of {field, error} with
// locale-agnostic error payloads; an empty list means the profile is sendable.
// Lengths mirror INTERVIEW_LIMITS; language must be "auto" or a supported
// transcription language code (settings.language_values).
export function validateProfile(profile, languageValues = []) {
  const problems = [];
  const value = profile && typeof profile === 'object' ? profile : {};
  const cv = String(value.cv_text ?? '');
  const position = String(value.position ?? '');
  const instructions = String(value.instructions ?? '');
  const language = String(value.language ?? 'auto');
  const englishLevel = String(value.english_level ?? 'normal');
  if (cv.length > INTERVIEW_LIMITS.cv) {
    problems.push({ field: 'cv_text', error: { key: 'error.interviewCvTooLong', params: { max: INTERVIEW_LIMITS.cv } } });
  }
  if (position.length > INTERVIEW_LIMITS.position) {
    problems.push({ field: 'position', error: { key: 'error.interviewPositionTooLong', params: { max: INTERVIEW_LIMITS.position } } });
  }
  if (instructions.length > INTERVIEW_LIMITS.instructions) {
    problems.push({ field: 'instructions', error: { key: 'error.interviewInstructionsTooLong', params: { max: INTERVIEW_LIMITS.instructions } } });
  }
  for (const [field, text] of Object.entries(value.format_texts || {})) {
    if (String(text ?? '').length > INTERVIEW_LIMITS.prompt) {
      problems.push({ field: `format_${field}`, error: { key: 'error.interviewFormatTooLong', params: { max: INTERVIEW_LIMITS.prompt } } });
    }
  }
  const supported = Array.isArray(languageValues) ? languageValues : [];
  if (language !== 'auto' && !supported.includes(language)) {
    problems.push({ field: 'language', error: { key: 'error.interviewLanguageUnsupported', params: {} } });
  }
  if (!ENGLISH_LEVELS.includes(englishLevel)) {
    problems.push({ field: 'english_level', error: { key: 'error.interviewProfileInvalid', params: {} } });
  }
  if (value.full_mode != null && !FULL_MODES.includes(value.full_mode)) {
    problems.push({ field: 'full_mode', error: { key: 'error.interviewProfileInvalid', params: {} } });
  }
  if (value.experience_gap != null && !EXPERIENCE_GAPS.includes(value.experience_gap)) {
    problems.push({ field: 'experience_gap', error: { key: 'error.interviewProfileInvalid', params: {} } });
  }
  return problems;
}

// Normalize any backend snapshot shape into the full public snapshot:
// a direct snapshot OR a {ok, session} wrapper. Unknown states fall back to
// idle; missing collections default to empty. The history list is REPLACED
// wholesale by the caller — never appended to — so a retried snapshot cannot
// duplicate entries.
export function normalizeInterviewSnapshot(raw) {
  const base = emptySession();
  if (!raw || typeof raw !== 'object') return base;
  const snapshot = raw.session && typeof raw.session === 'object' ? raw.session : raw;
  if (!snapshot || typeof snapshot !== 'object') return base;
  const profile = snapshot.profile && typeof snapshot.profile === 'object' ? snapshot.profile : {};
  const draft = snapshot.draft && typeof snapshot.draft === 'object' ? snapshot.draft : {};
  const history = Array.isArray(snapshot.history) ? snapshot.history : [];
  return {
    ...base,
    enabled: snapshot.enabled === true,
    session_id: String(snapshot.session_id ?? ''),
    active: snapshot.active === true,
    profile: {
      cv_text: String(profile.cv_text ?? ''),
      position: String(profile.position ?? ''),
      instructions: String(profile.instructions ?? ''),
      style: String(profile.style ?? ''),
      style_template: String(profile.style_template ?? ''),
      english_level: String(profile.english_level ?? 'normal'),
      answer_format: String(profile.answer_format ?? 'spoken-points'),
      full_mode: fullMode(profile),
      experience_gap: EXPERIENCE_GAPS.includes(profile.experience_gap) ? profile.experience_gap : EXPERIENCE_GAPS[0],
      language: String(profile.language ?? 'auto'),
    },
    state: INTERVIEW_STATES.includes(snapshot.state) ? snapshot.state : 'idle',
    question: String(snapshot.question ?? ''),
    submitted_question: String(snapshot.submitted_question ?? ''),
    job_id: String(snapshot.job_id ?? ''),
    draft: {
      answer: String(draft.answer ?? ''),
      details: String(draft.details ?? ''),
    },
    // Full snapshot replaces history once: keep the backend order verbatim.
    history: history.filter((entry) => entry && typeof entry === 'object'),
    error: snapshot.error || '',
    save_error: snapshot.save_error || '',
    tiers: snapshot.tiers && typeof snapshot.tiers === 'object' ? snapshot.tiers : {},
    knowledge: normalizeKnowledge(snapshot.knowledge),
  };
}

// Streaming deltas carry {session_id, job_id, draft}. Accept one only when it
// belongs to the CURRENT running job: matching session AND job ids while the
// session is still running. Anything else is stale (a late answer of a
// cancelled task, or a previous meeting) and must be ignored — a delta can
// never revive a cancelled task or start a new one on its own.
export function matchInterviewDelta(session, delta) {
  if (!session || !delta || typeof delta !== 'object') return null;
  if (session.state !== 'running') return null;
  if (!session.session_id || !session.job_id) return null;
  if (delta.session_id !== session.session_id) return null;
  if (String(delta.job_id ?? '') !== String(session.job_id)) return null;
  const draft = delta.draft && typeof delta.draft === 'object' ? delta.draft : null;
  if (!draft) return null;
  return {
    answer: String(draft.answer ?? ''),
    details: String(draft.details ?? ''),
  };
}

// The backend publishes the automatic question choice as
// {session_id, question}. Accept it only for the current session; a raw
// string payload (dev mock / legacy) passes through. This never touches the
// manual edit store — a typed correction survives new transcript lines,
// errors, and stale snapshots until "Use latest turn" resets it.
export function matchInterviewQuestion(session, payload) {
  if (typeof payload === 'string') return payload;
  if (!payload || typeof payload !== 'object') return null;
  if (!session || !session.session_id) return null;
  if (payload.session_id !== session.session_id) return null;
  return String(payload.question ?? '');
}

// Legacy preview helper: an explicit manual correction wins; otherwise show
// the last interviewer block. The one-click request sends an empty override.
export function effectiveQuestion(session, manualEdit) {
  if (typeof manualEdit === 'string') return manualEdit;
  return String(session?.question ?? '');
}

// Demo/empty-state fallback: derive the latest interviewer turn from
// committed transcript segments when the backend has not published a question
// yet (e.g. the DEV browser mock). Same rule as select_question: the latest
// contiguous "them" block after the last other-speaker speech; neighbours
// join with single spaces; a new block starts after another speaker or a gap
// over 15 s; "?" is not required; empty lines are skipped. Unstable
// recognizer tails are never passed in — only committed segments.
export function latestThemBlock(segments) {
  if (!Array.isArray(segments) || !segments.length) return '';
  const ordered = segments
    .filter((seg) => seg && typeof seg.text === 'string' && seg.text.trim())
    .sort((left, right) => (left.start || 0) - (right.start || 0));
  let block = [];
  let latest = [];
  let previousEnd = null;
  for (const seg of ordered) {
    const speaker = String(seg.speaker || '');
    if (speaker !== 'them') {
      block = [];
      previousEnd = null;
      continue;
    }
    const start = Number(seg.start) || 0;
    if (block.length && previousEnd !== null && start - previousEnd > 15) {
      block = [];
    }
    block.push(seg.text.trim());
    latest = [...block];
    previousEnd = Number(seg.end ?? start) || 0;
  }
  return latest.join(' ');
}

// Readiness may also follow the visible gray interviewer tail. It remains a
// UI/request snapshot only; the backend keeps the persistent archive committed-only.
export function latestLiveThemBlock(segments, unstable) {
  const text = String(unstable?.them?.text || '').trim();
  if (!text) return latestThemBlock(segments);
  const latestEnd = (Array.isArray(segments) ? segments : []).reduce((latest, segment) => {
    const end = Number(segment?.end);
    return Number.isFinite(end) ? Math.max(latest, end) : latest;
  }, 0);
  const rawStart = Number(unstable?.them?.start);
  const start = Math.max(latestEnd, Number.isFinite(rawStart) ? rawStart : latestEnd);
  return latestThemBlock([
    ...(Array.isArray(segments) ? segments : []),
    { start, end: start, speaker: 'them', text },
  ]);
}

// Whether the answer panel has anything to show: a live session, an
// in-flight or failed job, a frozen question, a draft, history, or a
// save error. A merely toggled-on scenario with none of those stays hidden
// until the recording starts producing them.
export function interviewVisible(session) {
  if (!session) return false;
  if (session.active) return true;
  if (session.state !== 'idle') return true;
  if (session.submitted_question) return true;
  if (session.draft?.answer || session.draft?.details) return true;
  if (Array.isArray(session.history) && session.history.length > 0) return true;
  if (session.error || session.save_error) return true;
  return false;
}

// The Record tab after Ghost (BUG-027): once Ghost is left after the
// recording ended, that session's suggestions belong to the meeting (its
// Interview tab, `.interview.json`, the export), not to the screen of the
// next recording. A failed save stays in sight, and every other session —
// the next recording — shows as usual.
export function recordTabHidesInterview(session, dismissedSessionId) {
  if (dismissedSessionId === null || dismissedSessionId === undefined || !session) return false;
  if (session.active || session.save_error) return false;
  return String(session.session_id || '') === dismissedSessionId;
}


// Pre-Start readiness inside the Interview mode. The mode already selects the
// Nemotron streaming engine; every other engine returns "engine" and the card
// hides entirely (a stale/hand-edited pair never shows a dead control). Live
// transcription is then the only remaining notice. Returns null when ready,
// otherwise {reason} with reason one of "engine" | "live".
export function interviewReadiness({ live, engine }) {
  if (engine !== 'nemotron') return { reason: 'engine' };
  if (!live) return { reason: 'live' };
  return null;
}

// Fold a method reply into the stores: an attached session snapshot (even on
// a synchronous refusal) becomes the visible state; settings mirror the
// persisted profile/enabled flag. A captured `revision` guards the async race:
// when an authoritative interview_session event, an accepted-Start clear, a
// meeting_loaded clear, or init hydration landed while the request was in
// flight, the reply snapshot is stale and must not overwrite it. The settings
// mirror still applies for successful profile saves (persisted preparation,
// not session state). Returns the raw reply.
function applyReply(reply, { profile, enabled, revision, formats, checkQuestions } = {}) {
  const stale = revision !== undefined && revision !== getInterviewRevision();
  if (!stale) {
    if (reply && typeof reply === 'object' && reply.session && typeof reply.session === 'object') {
      interviewSession.set(normalizeInterviewSnapshot(reply));
    } else if (reply && typeof reply === 'object' && reply.ok && (reply.enabled !== undefined || reply.question !== undefined)) {
      interviewSession.set(normalizeInterviewSnapshot(reply));
    }
  }
  if (reply?.ok && profile !== undefined) {
    settings.update((current) => ({
      ...current,
      interview_enabled: enabled === true,
      interview_profile: { ...emptyProfile(), ...profile },
      ...(formats === undefined ? {} : { interview_answer_formats: reply.formats ?? formats }),
      ...(checkQuestions === undefined ? {} : { interview_check_questions: reply.check_questions ?? checkQuestions }),
    }));
  }
  return reply;
}

async function unexpected(error) {
  showToast(t('error.unexpected', { message: error?.message || String(error || '') }), 'error');
  return { ok: false, error: { key: 'error.unexpected', params: {} } };
}

// One shared in-flight job admission: a double press of Get answer / Retry
// creates exactly one backend job (INT-002). Cancel always passes through,
// even while a job admission is in flight.
let jobRequest = null;

// ``formats``, when given, replaces the saved answer-format library in one
// write; ``checkQuestions`` ('' = the samples) replaces the Check questions of
// the active preparation profile in the same write.
export function setInterviewProfile(profile, enabled, formats, checkQuestions) {
  if (get(interviewPending)) return Promise.resolve({ ok: false, error: { key: 'error.waitCurrentOp', params: {} } });
  interviewPending.set(true);
  return (async () => {
    try {
      const revision = getInterviewRevision();
      const args = [profile, enabled === true];
      if (formats !== undefined || checkQuestions !== undefined) args.push(formats === undefined ? null : formats);
      if (checkQuestions !== undefined) args.push(checkQuestions);
      const reply = await call('set_interview_profile', ...args);
      const applied = { profile, enabled, revision, formats, checkQuestions };
      if (getInterviewRevision() !== revision) return applyReply(reply, applied);
      if (!reply?.ok) showToast(reply?.error || t('error.unexpected', { message: '' }), 'error');
      return applyReply(reply, applied);
    } catch (error) {
      return unexpected(error);
    } finally {
      interviewPending.set(false);
    }
  })();
}

export async function refreshInterviewSession() {
  try {
    const revision = getInterviewRevision();
    const reply = await call('get_interview_session');
    return applyReply(reply, { revision });
  } catch (error) {
    return unexpected(error);
  }
}

export function askInterviewAnswer(question = '') {
  if (jobRequest) return jobRequest;
  const clean = String(question ?? '');
  jobRequest = (async () => {
    interviewPending.set(true);
    try {
      const revision = getInterviewRevision();
      const reply = await call('ask_interview_answer', clean);
      if (getInterviewRevision() !== revision) return applyReply(reply, { revision });
      if (!reply?.ok) showToast(reply?.error || t('error.unexpected', { message: '' }), 'error');
      return applyReply(reply, { revision });
    } catch (error) {
      return unexpected(error);
    } finally {
      interviewPending.set(false);
      jobRequest = null;
    }
  })();
  return jobRequest;
}

export function retryInterviewAnswer() {
  if (jobRequest) return jobRequest;
  jobRequest = (async () => {
    interviewPending.set(true);
    try {
      const revision = getInterviewRevision();
      const reply = await call('retry_interview_answer');
      if (getInterviewRevision() !== revision) return applyReply(reply, { revision });
      if (!reply?.ok) showToast(reply?.error || t('error.unexpected', { message: '' }), 'error');
      return applyReply(reply, { revision });
    } catch (error) {
      return unexpected(error);
    } finally {
      interviewPending.set(false);
      jobRequest = null;
    }
  })();
  return jobRequest;
}

export function cancelInterviewAnswer() {
  return (async () => {
    try {
      const revision = getInterviewRevision();
      const reply = await call('cancel_interview_answer');
      return applyReply(reply, { revision });
    } catch (error) {
      return unexpected(error);
    }
  })();
}

// A sidecar write failure is distinct from a provider error: it keeps the
// whole session in memory and this same method retries the save.
export function saveInterviewSession() {
  if (get(interviewPending)) return Promise.resolve({ ok: false, error: { key: 'error.waitCurrentOp', params: {} } });
  interviewPending.set(true);
  return (async () => {
    try {
      const revision = getInterviewRevision();
      const reply = await call('save_interview_session');
      if (getInterviewRevision() !== revision) return applyReply(reply, { revision });
      if (!reply?.ok) showToast(reply?.error || t('error.unexpected', { message: '' }), 'error');
      return applyReply(reply, { revision });
    } catch (error) {
      return unexpected(error);
    } finally {
      interviewPending.set(false);
    }
  })();
}

// "Use conversation": drop the optional clarification. The editor stays blank;
// the next request lets the model find the current question in the conversation.
export function resetManualEdit() {
  interviewEdit.set(null);
}
