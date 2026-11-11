import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();
const prep = await import('../src/lib/interview-prep.js');
const check = await import('../src/lib/interview-check.js');
const {
  validateProfile, emptyProfile, INTERVIEW_LIMITS, EXPERIENCE_GAPS,
} = await import('../src/lib/interview.js');

// Preparation sections, the experience rule and the trial answers.

test('the dialog has no answer-style section and ends with the check', () => {
  assert.deepEqual(prep.PREP_SECTIONS, ['cv', 'vacancy', 'knowledge', 'prompts', 'rules', 'language', 'providers', 'check']);
  assert.deepEqual(Object.keys(prep.SECTION_FIELDS), prep.PREP_SECTIONS);
});

test('section lamps flag errors and an empty resume or vacancy', () => {
  const profile = { ...emptyProfile(), cv_text: 'CV' };
  assert.equal(prep.sectionLamp('cv', profile), 'ok');
  assert.equal(prep.sectionLamp('vacancy', profile), 'warn');
  assert.equal(prep.sectionLamp('rules', profile), '');
  assert.equal(prep.sectionLamp('rules', { ...profile, instructions: 'No client names.' }), 'ok');
  assert.equal(prep.sectionLamp('check', profile), '');
  assert.equal(prep.sectionLamp('knowledge', profile), '', 'no folder: nothing to report');
  assert.equal(prep.sectionLamp('knowledge', profile, { knowledge: true }), 'ok');
  assert.equal(prep.sectionLamp('cv', profile, { errors: { cv_text: { key: 'x' } } }), 'danger');
  assert.equal(prep.sectionLamp('language', profile, { errors: { english_level: { key: 'x' } } }), 'danger');
  assert.equal(prep.sectionLamp('rules', profile, { errors: { experience_gap: { key: 'x' } } }), 'danger');
});

test('every validated field maps to the section that edits it', () => {
  const expected = {
    cv_text: 'cv', position: 'vacancy', instructions: 'rules', experience_gap: 'rules',
    language: 'language', english_level: 'language',
  };
  for (const [field, section] of Object.entries(expected)) {
    assert.equal(prep.sectionForField(field), section, field);
  }
});

test('compact counts read as nav metadata', () => {
  assert.equal(prep.compactCount(439), '439');
  assert.equal(prep.compactCount(22250), '22.3k');
});

test('profile validation covers the vacancy, rules, experience rule and English level', () => {
  assert.equal(INTERVIEW_LIMITS.position, 8000);
  assert.equal(INTERVIEW_LIMITS.instructions, 10000);
  assert.deepEqual(EXPERIENCE_GAPS, ['approach', 'own']);
  assert.equal(emptyProfile().experience_gap, 'approach');
  assert.deepEqual(validateProfile({
    ...emptyProfile(), position: 'x'.repeat(8000), instructions: 'r'.repeat(10000), experience_gap: 'own',
  }, []), []);
  const problems = validateProfile({
    ...emptyProfile(), position: 'x'.repeat(8001), instructions: 'r'.repeat(10001),
    english_level: 'c2', experience_gap: 'invent',
  }, []);
  assert.deepEqual(
    problems.map((item) => item.field).sort(),
    ['english_level', 'experience_gap', 'instructions', 'position'],
  );
  // A style left over from an older profile is not editable, so never an error here.
  assert.deepEqual(validateProfile({ ...emptyProfile(), style: 's'.repeat(9000) }, []), []);
});

test('a session snapshot keeps the frozen experience rule', async () => {
  const { normalizeInterviewSnapshot } = await import('../src/lib/interview.js');
  const snapshot = (profile) => normalizeInterviewSnapshot({ session_id: 's', profile }).profile;
  assert.equal(snapshot({ experience_gap: 'own' }).experience_gap, 'own');
  assert.equal(snapshot({}).experience_gap, 'approach', 'older sessions read as the default');
  assert.equal(snapshot({ experience_gap: 'invent' }).experience_gap, 'approach');
});

test('check questions are the non-empty lines, within the limit', () => {
  assert.deepEqual(check.checkQuestions('  One?  \n\n Two? \n'), ['One?', 'Two?']);
  assert.equal(check.checkProblem(['One?']), '');
  assert.deepEqual(check.checkProblem([]), { key: 'interview.check.empty', params: {} });
  assert.deepEqual(
    check.checkProblem(Array.from({ length: check.MAX_CHECK_QUESTIONS + 1 }, (_, index) => `Q${index}?`)),
    { key: 'interview.check.tooMany', params: { max: check.MAX_CHECK_QUESTIONS } },
  );
  assert.equal(check.checkProblem(['x'.repeat(4001)]).key, 'error.interviewQuestionTooLong');
  assert.ok(check.CHECK_SAMPLE_QUESTIONS.length <= check.MAX_CHECK_QUESTIONS);
  assert.equal(check.checkProblem(check.CHECK_SAMPLE_QUESTIONS), '');
});

test('an answer is measured in spoken words', () => {
  assert.equal(check.answerWordCount(''), 0);
  assert.equal(check.answerWordCount('I **run** the `smoke` suite first.'), 6);
  assert.equal(check.answerWordCount("- I don't skip it.\n- It's a 15-minute run."), 8);
  assert.equal(check.answerWordCount('Сначала проверяю **самое рискованное**.'), 4);
});

test('the next check keeps the finished answers by question', () => {
  const quick = { answer: 'q' };
  const full = { answer: 'f', continues: true };
  assert.deepEqual(check.previousAnswers([
    { question: 'One?', state: 'done', quick, full },
    { question: 'Two?', state: 'error', error: { key: 'x' } },
    { question: 'Three?', state: 'done', quick, full: undefined },
  ]), { 'One?': { quick, full }, 'Three?': { quick, full: null } });
  assert.deepEqual(check.previousAnswers([]), {});
  assert.deepEqual(check.previousAnswers(null), {});
});

test('trial answers are as wide as the answer text in the Ghost window', () => {
  // Default 600px window: 593 inside the gutter, 237 transcript, 46 answer chrome.
  assert.equal(check.ghostAnswerWidth(undefined), 310);
  assert.equal(check.ghostAnswerWidth(0), 310);
  assert.equal(check.ghostAnswerWidth('wide'), 310);
  // The saved width is in physical pixels.
  assert.equal(check.ghostAnswerWidth(750, 1.25), 310);
  // A wider window widens only the answers once the transcript reaches 260px.
  assert.equal(check.ghostAnswerWidth(1000), 687);
  // Never narrower than the smallest Ghost window (520px: 513 - 205 - 46).
  assert.equal(check.ghostAnswerWidth(300), 262);
  assert.equal(check.ghostAnswerWidth(600, 0), 310, 'a broken ratio reads as 1');
});

test('a textarea is fitted to its text only while it is laid out', async () => {
  const { fitHeight, nativeAutosize } = await import('../src/lib/autosize.js');
  assert.equal(nativeAutosize(), false, 'no CSS.supports in the test runtime');
  const node = { clientWidth: 0, scrollHeight: 140, offsetHeight: 62, clientHeight: 60, style: {}, parentElement: null };
  assert.equal(fitHeight(node), false, 'a hidden pane has nothing to measure');
  assert.deepEqual(node.style, {});
  node.clientWidth = 400;
  assert.equal(fitHeight(node), true);
  assert.equal(node.style.height, '142px', 'text height plus the borders');
});

test('the check sends the draft with the format texts on screen', () => {
  const draft = {
    ...emptyProfile(), cv_text: 'CV', experience_gap: 'own', answer_format: 'by-question',
    answer_formats: [{ id: 'mine' }],
    format_texts: { shared: 'S', quick: 'Q', quick_core: 'QC edited', full: 'F', full_continue: 'FC' },
  };
  const payload = check.checkProfile(draft);
  assert.equal(payload.cv_text, 'CV');
  assert.equal(payload.experience_gap, 'own');
  assert.equal(payload.format_texts.quick_core, 'QC edited');
  assert.equal('answer_formats' in payload, false, 'the library travels as its own argument');
});

test('a check asks one question at a time and reports each result', async () => {
  const asked = [];
  api.check_interview_preparation = async (profile, formats, question, routes) => {
    asked.push({ profile, formats, question, routes });
    return {
      ok: true, question, kb_files: ['team.md'],
      quick: { answer: `quick ${question}` }, full: { answer: '', continues: true },
    };
  };
  const updates = [];
  const routes = { quick: { provider: 'groq', model: 'm' }, full: { provider: 'openrouter', model: '' } };
  const outcome = await check.runCheck({
    profile: { cv_text: 'CV' }, formats: [], routes, questions: ['One?', 'Two?'],
    onUpdate: (index, patch) => updates.push([index, patch.state]), isStopped: () => false,
  });
  assert.equal(outcome, 'done');
  assert.deepEqual(asked.map((item) => item.question), ['One?', 'Two?']);
  assert.deepEqual(asked.map((item) => item.routes), [routes, routes], 'the providers on screen travel with every question');
  assert.deepEqual(updates, [[0, 'running'], [0, 'done'], [1, 'running'], [1, 'done']]);
});

test('a failed or stopped check does not ask the remaining questions', async () => {
  let calls = 0;
  api.check_interview_preparation = async () => {
    calls += 1;
    return { ok: false, error: { key: 'error.noOpenrouterKey', params: {} } };
  };
  const updates = [];
  let outcome = await check.runCheck({
    profile: {}, formats: [], questions: ['One?', 'Two?'],
    onUpdate: (index, patch) => updates.push([index, patch.state, patch.error?.key]), isStopped: () => false,
  });
  assert.equal(outcome, 'failed');
  assert.equal(calls, 1);
  assert.deepEqual(updates.at(-1), [0, 'error', 'error.noOpenrouterKey']);

  api.check_interview_preparation = async () => ({ ok: true, cancelled: true });
  outcome = await check.runCheck({
    profile: {}, formats: [], questions: ['One?', 'Two?'], onUpdate: () => {}, isStopped: () => false,
  });
  assert.equal(outcome, 'stopped');

  api.check_interview_preparation = async () => { throw new Error('bridge down'); };
  const failed = [];
  outcome = await check.runCheck({
    profile: {}, formats: [], questions: ['One?'],
    onUpdate: (index, patch) => failed.push(patch), isStopped: () => false,
  });
  assert.equal(outcome, 'failed');
  assert.equal(failed.at(-1).error.params.message, 'bridge down');
});
