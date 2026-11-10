// Trial answers of the preparation dialog: sample questions go through the
// real Quick and Full requests with the draft on screen, one at a time
// (check_interview_preparation blocks until both answers of a question are
// ready), so each result appears as soon as it arrives. Nothing is saved.
import { call } from './bridge.js';
import { INTERVIEW_LIMITS } from './interview.js';
import { formatTexts } from './interview-prompts.js';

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

export const checkInterviewPreparation = (profile, formats, question) => (
  call('check_interview_preparation', profile, formats, question)
);
export const cancelInterviewCheck = () => call('cancel_interview_check');

// Runs the questions in order. ``onUpdate(index, patch)`` reports each state
// change; ``isStopped()`` is polled between questions. A failed call (no key,
// recording in progress) ends the run: the same failure awaits every question.
export async function runCheck({ profile, formats, questions, onUpdate, isStopped }) {
  for (let index = 0; index < questions.length; index += 1) {
    if (isStopped()) return 'stopped';
    onUpdate(index, { state: 'running' });
    let reply;
    try {
      reply = await checkInterviewPreparation(profile, formats, questions[index]);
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
