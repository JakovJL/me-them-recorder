// Trial answers of the preparation dialog: sample questions go through the
// real Quick and Full requests with the draft on screen, one at a time
// (check_interview_preparation blocks until both answers of a question are
// ready), so each result appears as soon as it arrives. Nothing is saved.
import { call } from './bridge.js';
import { INTERVIEW_LIMITS } from './interview.js';
import { formatTexts } from './interview-prompts.js';
import { answerPlainText } from './answer-markup.js';

// Model input, not interface text: one question of each kind the answer
// format treats differently (a story, a how, a one-fact reply).
export const CHECK_SAMPLE_QUESTIONS = [
  'Tell me about yourself.',
  'What was the hardest problem on your current project, and how did you solve it?',
  'How do you decide what to do first when there is too little time?',
  'How big is your team?',
];
export const MAX_CHECK_QUESTIONS = 6;

export function checkQuestions(text) {
  return String(text ?? '').split('\n').map((line) => line.trim()).filter(Boolean);
}

// '' when the list can be sent, else a locale-agnostic error payload.
export function checkProblem(questions) {
  if (!questions.length) return { key: 'interview.check.empty', params: {} };
  if (questions.length > MAX_CHECK_QUESTIONS) {
    return { key: 'interview.check.tooMany', params: { max: MAX_CHECK_QUESTIONS } };
  }
  if (questions.some((question) => question.length > INTERVIEW_LIMITS.question)) {
    return { key: 'error.interviewQuestionTooLong', params: {} };
  }
  return '';
}

// The draft as the request builder takes it: the format texts on screen
// travel with it, so an unsaved edit is what gets checked.
export function checkProfile(draft) {
  const value = draft || {};
  return {
    cv_text: value.cv_text ?? '',
    position: value.position ?? '',
    style: value.style ?? '',
    style_template: value.style_template ?? '',
    instructions: value.instructions ?? '',
    language: value.language ?? 'auto',
    english_level: value.english_level ?? 'normal',
    answer_format: value.answer_format,
    full_mode: value.full_mode,
    experience_gap: value.experience_gap ?? 'approach',
    format_texts: formatTexts(value.format_texts),
  };
}

// Words the candidate would say: markers, bullets and punctuation do not count.
const WORD = /[\p{L}\p{N}]+(?:['’-][\p{L}\p{N}]+)*/gu;

export function answerWordCount(text) {
  return (answerPlainText(text).match(WORD) || []).length;
}

// The run that is leaving the screen, by question, so each new answer can be
// read next to the one the previous texts gave. Only finished answers count.
export function previousAnswers(results) {
  const previous = {};
  for (const item of Array.isArray(results) ? results : []) {
    if (item?.state === 'done' && item.question) {
      previous[item.question] = { quick: item.quick || null, full: item.full || null };
    }
  }
  return previous;
}

// Width of the answer text in the Ghost window (CSS px), so a trial answer
// wraps the way it will during the interview. Mirrors GhostPanel: a 7px
// handle gutter, the transcript column clamp(180px, 40%, 260px), and the
// answer's own padding plus its copy button. ``savedWidth`` is the saved
// window width in physical pixels (``interview_ghost_window.w``).
export const GHOST_DEFAULT_WIDTH = 600;
export const GHOST_MIN_WIDTH = 520;
const GHOST_GUTTER = 7;
const GHOST_ANSWER_CHROME = 46;

export function ghostAnswerWidth(savedWidth, ratio = 1) {
  const scale = Number.isFinite(ratio) && ratio > 0 ? ratio : 1;
  const saved = Number(savedWidth);
  const width = Math.max(GHOST_MIN_WIDTH, Number.isFinite(saved) && saved > 0 ? saved / scale : GHOST_DEFAULT_WIDTH);
  const inner = width - GHOST_GUTTER;
  const transcript = Math.min(260, Math.max(180, inner * 0.4));
  return Math.round(inner - transcript - GHOST_ANSWER_CHROME);
}

// ``routes`` are the providers on screen ({ quick, full }); null uses the
// saved ones.
export const checkInterviewPreparation = (profile, formats, question, routes = null) => (
  call('check_interview_preparation', profile, formats, question, routes)
);
export const cancelInterviewCheck = () => call('cancel_interview_check');

// Runs the questions in order. ``onUpdate(index, patch)`` reports each state
// change; ``isStopped()`` is polled between questions. A failed call (no key,
// recording in progress) ends the run: the same failure awaits every question.
export async function runCheck({ profile, formats, routes = null, questions, onUpdate, isStopped }) {
  for (let index = 0; index < questions.length; index += 1) {
    if (isStopped()) return 'stopped';
    onUpdate(index, { state: 'running' });
    let reply;
    try {
      reply = await checkInterviewPreparation(profile, formats, questions[index], routes);
    } catch (error) {
      reply = { ok: false, error: { key: 'error.unexpected', params: { message: error?.message || String(error) } } };
    }
    if (reply?.cancelled || isStopped()) return 'stopped';
    if (!reply?.ok) {
      onUpdate(index, { state: 'error', error: reply?.error || { key: 'error.unexpected', params: { message: '' } } });
      return 'failed';
    }
    onUpdate(index, {
      state: 'done', quick: reply.quick || null, full: reply.full || null,
      kb_files: Array.isArray(reply.kb_files) ? reply.kb_files : [],
    });
  }
  return 'done';
}
