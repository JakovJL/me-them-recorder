import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const store = await import('../src/lib/store.js');
const interview = await import('../src/lib/interview.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { messages } = await import('../src/lib/i18n/index.js');
const { announcements } = await import('../src/lib/feedback.js');

const {
  interviewSession, interviewEdit, interviewPending,
  recState, transcriptionState, batch, settings,
} = store;
const {
  INTERVIEW_LIMITS, validateProfile, normalizeInterviewSnapshot,
  matchInterviewDelta, matchInterviewQuestion, effectiveQuestion,
  latestThemBlock, latestLiveThemBlock, interviewReadiness,
  interviewVisible, emptySession,
} = interview;

function seedSession(overrides = {}) {
  interviewSession.set({ ...emptySession(), ...overrides });
  interviewEdit.set(null);
  interviewPending.set(false);
  announcements.set([]);
}

beforeEach(() => {
  seedSession();
  recState.set('idle');
  transcriptionState.set('idle');
  batch.set({
    state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
    current: null, current_name: '', jobs: [],
  });
});

test('pause and resume preserve the active interview and manually edited question', () => {
  seedSession({ enabled: true, session_id: 's', active: true, state: 'ready', history: [{ id: 'h', answer: 'Saved answer' }] });
  recState.set('recording');
  interviewEdit.set('My wording');
  applyEvent({ kind: 'state', payload: 'paused' });
  applyEvent({ kind: 'state', payload: 'recording' });
  assert.equal(get(interviewSession).session_id, 's');
  assert.equal(get(interviewSession).history.length, 1);
  assert.equal(get(interviewEdit), 'My wording');
});

describe('validateProfile', () => {
  test('an empty profile is sendable', () => {
    assert.deepEqual(validateProfile({ cv_text: '', position: '', instructions: '', language: 'auto' }, ['auto', 'en']), []);
  });

  test('over-limit fields are rejected per field, never clipped', () => {
    const problems = validateProfile({
      cv_text: 'x'.repeat(INTERVIEW_LIMITS.cv + 1),
      position: 'x'.repeat(INTERVIEW_LIMITS.position + 1),
      instructions: 'x'.repeat(INTERVIEW_LIMITS.instructions + 1),
      language: 'auto',
    }, ['auto', 'en']);
    assert.deepEqual(problems.map((p) => p.field).sort(), ['cv_text', 'instructions', 'position']);
    for (const problem of problems) {
      assert.match(problem.error.key, /^error\.interview/);
    }
  });

  test('language accepts auto and supported codes only', () => {
    assert.deepEqual(validateProfile({ language: 'en' }, ['auto', 'en', 'ru']), []);
    const [problem] = validateProfile({ language: 'xx' }, ['auto', 'en']);
    assert.equal(problem.field, 'language');
  });
});

describe('normalizeInterviewSnapshot', () => {
  test('accepts the direct public snapshot', () => {
    const next = normalizeInterviewSnapshot({
      enabled: true, session_id: 's1', active: true, state: 'running',
      question: 'Q?', job_id: 'j1', draft: { answer: 'a', details: 'd' },
      history: [{ id: 'h1' }],
    });
    assert.equal(next.enabled, true);
    assert.equal(next.session_id, 's1');
    assert.equal(next.state, 'running');
    assert.equal(next.draft.answer, 'a');
    assert.equal(next.history.length, 1);
  });

  test('accepts the {ok, session} wrapper shape', () => {
    const next = normalizeInterviewSnapshot({
      ok: true, session: { enabled: true, session_id: 's2', state: 'ready' },
    });
    assert.equal(next.session_id, 's2');
    assert.equal(next.state, 'ready');
  });

  test('unknown states fall back to idle and missing collections default', () => {
    const next = normalizeInterviewSnapshot({ state: 'flying' });
    assert.equal(next.state, 'idle');
    assert.deepEqual(next.history, []);
    assert.deepEqual(next.draft, { answer: '', details: '' });
  });

  test('garbage normalizes to the empty session instead of throwing', () => {
    assert.deepEqual(normalizeInterviewSnapshot(null), emptySession());
    assert.deepEqual(normalizeInterviewSnapshot('nope'), emptySession());
  });
});

describe('interview_session events replace history wholesale', () => {
  test('a retried snapshot cannot duplicate entries', () => {
    applyEvent({
      kind: 'interview_session',
      payload: {
        enabled: true, session_id: 's', active: true, state: 'ready',
        history: [{ id: 'h1', question: 'Q1', answer: 'A1' }],
      },
    });
    assert.equal(get(interviewSession).history.length, 1);

    applyEvent({
      kind: 'interview_session',
      payload: {
        enabled: true, session_id: 's', active: true, state: 'ready',
        history: [
          { id: 'h1', question: 'Q1', answer: 'A1' },
          { id: 'h2', question: 'Q2', answer: 'A2' },
        ],
      },
    });
    const history = get(interviewSession).history;
    assert.equal(history.length, 2);
    assert.equal(history[0].id, 'h1');
    assert.equal(history[1].id, 'h2');
  });

  test('a running job announces its start, a landed answer its completion', () => {
    applyEvent({ kind: 'interview_session', payload: { session_id: 's', state: 'running', job_id: 'j' } });
    assert.ok(get(announcements).some((a) => a.message?.key === 'interview.asking'));
    applyEvent({ kind: 'interview_session', payload: { session_id: 's', state: 'ready', history: [{ id: 'h' }] } });
    assert.ok(get(announcements).some((a) => a.message?.key === 'interview.ready'));
  });
});

describe('interview deltas match the current running job only', () => {
  const running = () => ({
    enabled: true, session_id: 's', active: true, state: 'running', job_id: 'j1',
  });

  test('matching session and job ids fill the draft', () => {
    const draft = matchInterviewDelta(running(), {
      session_id: 's', job_id: 'j1', draft: { answer: 'partial…', details: '' },
    });
    assert.deepEqual(draft, { answer: 'partial…', details: '' });
  });

  test('numeric Python job ids stream after snapshot normalization', () => {
    applyEvent({ kind: 'interview_session', payload: { session_id: 's', active: true, state: 'running', job_id: 12 } });
    applyEvent({ kind: 'interview_delta', payload: { session_id: 's', job_id: 12, draft: { answer: 'real stream', details: '' } } });
    assert.equal(get(interviewSession).draft.answer, 'real stream');
    applyEvent({ kind: 'interview_delta', payload: { session_id: 's', job_id: 11, draft: { answer: 'stale', details: '' } } });
    assert.equal(get(interviewSession).draft.answer, 'real stream');
  });

  test('a stale job, another session, or an idle state never match', () => {
    assert.equal(matchInterviewDelta(running(), { session_id: 's', job_id: 'old', draft: {} }), null);
    assert.equal(matchInterviewDelta(running(), { session_id: 'other', job_id: 'j1', draft: {} }), null);
    assert.equal(matchInterviewDelta({ ...running(), state: 'idle' }, { session_id: 's', job_id: 'j1', draft: {} }), null);
    assert.equal(matchInterviewDelta(running(), { session_id: 's', job_id: 'j1' }), null);
  });

  test('bridge applies matching deltas and drops stale ones', () => {
    seedSession(running());
    applyEvent({
      kind: 'interview_delta',
      payload: { session_id: 's', job_id: 'j1', draft: { answer: 'live…', details: '' } },
    });
    assert.equal(get(interviewSession).draft.answer, 'live…');

    applyEvent({
      kind: 'interview_delta',
      payload: { session_id: 's', job_id: 'cancelled-job', draft: { answer: 'late…', details: '' } },
    });
    assert.equal(get(interviewSession).draft.answer, 'live…');
  });

  test('a delta cannot revive a cancelled task', () => {
    seedSession({ ...running(), state: 'idle', job_id: '' });
    applyEvent({
      kind: 'interview_delta',
      payload: { session_id: 's', job_id: 'j1', draft: { answer: 'late…', details: '' } },
    });
    assert.equal(get(interviewSession).draft.answer, '');
    assert.equal(get(interviewSession).state, 'idle');
  });
});

describe('manual question edits survive snapshots and transcript noise', () => {
  test('matching question events update the automatic choice only', () => {
    seedSession({ enabled: true, session_id: 's', active: true, question: 'Old?' });
    interviewEdit.set('My corrected wording');
    applyEvent({ kind: 'interview_question', payload: { session_id: 's', question: 'New auto?' } });
    assert.equal(get(interviewSession).question, 'New auto?');
    assert.equal(get(interviewEdit), 'My corrected wording');
    assert.equal(effectiveQuestion(get(interviewSession), get(interviewEdit)), 'My corrected wording');
  });

  test('another session never overwrites the question', () => {
    seedSession({ enabled: true, session_id: 's', question: 'Mine?' });
    applyEvent({ kind: 'interview_question', payload: { session_id: 'other', question: 'Theirs?' } });
    assert.equal(get(interviewSession).question, 'Mine?');
  });

  test('effectiveQuestion follows the automatic choice until edited', () => {
    assert.equal(effectiveQuestion({ question: 'Auto?' }, null), 'Auto?');
    assert.equal(effectiveQuestion({ question: 'Auto?' }, 'Manual'), 'Manual');
  });
});

describe('latestThemBlock fallback', () => {
  const seg = (start, end, text, speaker) => ({ start, end, text, speaker });

  test('retains the last interviewer turn after the candidate answers', () => {
    assert.equal(latestThemBlock([seg(0, 1, 'Tell me about CI.', 'them'), seg(2, 3, 'I used CI.', 'me')]), 'Tell me about CI.');
  });

  test('joins the latest contiguous them block without requiring ?', () => {
    assert.equal(
      latestThemBlock([
        seg(0, 1, 'Old question?', 'them'),
        seg(2, 3, 'I used Postman.', 'me'),
        seg(4, 5, 'Tell me about testing', 'them'),
        seg(6, 7, 'and your role?', 'them'),
      ]),
      'Tell me about testing and your role?',
    );
  });

  test('accepts an imperative and splits on long pauses', () => {
    assert.equal(
      latestThemBlock([seg(0, 2, 'Расскажите про тестирование', 'them')]),
      'Расскажите про тестирование',
    );
    assert.equal(
      latestThemBlock([seg(0, 1, 'Part one', 'them'), seg(20, 21, 'Part two', 'them')]),
      'Part two',
    );
  });

  test('returns empty without a them block', () => {
    assert.equal(latestThemBlock([]), '');
    assert.equal(latestThemBlock([seg(0, 1, 'hi', 'me')]), '');
  });

  test('uses the current gray interviewer tail as the newest requestable block', () => {
    const committed = [
      seg(0, 1, 'Older question?', 'them'),
      seg(2, 3, 'Candidate answer.', 'me'),
    ];
    assert.equal(
      latestLiveThemBlock(committed, {
        them: { start: 2, text: 'Tell me about the current test' },
      }),
      'Tell me about the current test',
    );
    assert.equal(latestLiveThemBlock(committed, { them: null }), 'Older question?');
    assert.equal(
      latestLiveThemBlock(committed, { them: { text: '  ' } }),
      'Older question?',
    );
  });
});

describe('configuration locking and readiness', () => {
  test('scenario controls lock during capture and final passes (backend admission)', async () => {
    const { readFileSync } = await import('node:fs');
    const fixture = JSON.parse(readFileSync(new URL('./fixtures/admission.json', import.meta.url), 'utf8'));
    const ok = (state) => fixture[state].actions.interview_profile.ok;
    assert.equal(ok('idle'), true);
    for (const state of ['recording', 'saving', 'save_error', 'transcribing', 'batch']) {
      assert.equal(ok(state), false, state);
    }
    // Preparation does not wait for a summary or a question.
    assert.equal(ok('analyzing'), true);
  });

  test('readiness names the blocker without mutating anything', () => {
    assert.equal(interviewReadiness({ live: true, engine: 'nemotron' }), null);
    assert.equal(interviewReadiness({ live: false, engine: 'nemotron' }).reason, 'live');
    assert.equal(interviewReadiness({ live: true, engine: 'native' }).reason, 'engine');
  });
});

describe('interviewVisible', () => {
  test('an unsaved session remains reachable when the scenario is off', () => {
    assert.equal(interviewVisible({ ...emptySession(), enabled: false, session_id: 'old', save_error: { key: 'error.interviewSaveFailed' } }), true);
  });
  test('an enabled scenario stays hidden until it owns content', () => {
    assert.equal(interviewVisible(emptySession()), false);
    assert.equal(interviewVisible({ ...emptySession(), enabled: true }), false);
    assert.equal(interviewVisible({ ...emptySession(), enabled: true, active: true }), true);
  });

  test('jobs, drafts, history, and errors show the panel', () => {
    const base = { ...emptySession(), enabled: true };
    assert.equal(interviewVisible({ ...base, state: 'running' }), true);
    assert.equal(interviewVisible({ ...base, state: 'error', error: { key: 'x' } }), true);
    assert.equal(interviewVisible({ ...base, save_error: { key: 'x' } }), true);
    assert.equal(interviewVisible({ ...base, history: [{ id: 'h' }] }), true);
    assert.equal(interviewVisible({ ...base, draft: { answer: 'a', details: '' } }), true);
    assert.equal(interviewVisible({ ...base, submitted_question: 'Q?' }), true);
  });
});

describe('recordTabHidesInterview (BUG-027)', () => {
  const { recordTabHidesInterview } = interview;
  const finished = { ...emptySession(), session_id: 'meeting_1', history: [{ id: 'h' }] };

  test('only the dismissed, finished session leaves the Record tab', () => {
    assert.equal(recordTabHidesInterview(finished, null), false, 'nothing dismissed');
    assert.equal(recordTabHidesInterview(finished, 'meeting_1'), true);
    assert.equal(recordTabHidesInterview({ ...finished, session_id: 'meeting_2' }, 'meeting_1'), false,
      'the next recording shows as usual');
    assert.equal(recordTabHidesInterview({ ...finished, active: true }, 'meeting_1'), false,
      'a running session is never hidden');
    assert.equal(recordTabHidesInterview({ ...finished, session_id: '' }, ''), true,
      'a session without an id can be dismissed too');
    assert.equal(recordTabHidesInterview({ ...finished, history: [], state: 'running', submitted_question: 'Q?' }, 'meeting_1'), true,
      'an answer still unfinished at Stop leaves with its session');
  });

  test('a failed save of the answers stays in sight', () => {
    assert.equal(recordTabHidesInterview({ ...finished, save_error: { key: 'error.interviewSaveFailed' } }, 'meeting_1'), false);
  });
});

describe('job admission guard', () => {
  test('concurrent Get answer presses share one bridge request', async () => {
    let finish;
    let calls = 0;
    window.pywebview.api.ask_interview_answer = () => {
      calls += 1;
      return new Promise((resolve) => { finish = resolve; });
    };
    const { askInterviewAnswer, retryInterviewAnswer } = interview;

    const first = askInterviewAnswer('Q?');
    const second = askInterviewAnswer('Q?');
    const retry = retryInterviewAnswer();
    assert.equal(first, second, 'double press must await the same admission');
    assert.equal(first, retry, 'retry joins the same in-flight admission');
    assert.equal(calls, 1);

    finish({ ok: true, session: { enabled: true, session_id: 's', state: 'running', job_id: 'j' } });
    await first;
    assert.equal(get(interviewSession).state, 'running');
  });

  test('a synchronous refusal lands in the visible snapshot', async () => {
    window.pywebview.api.ask_interview_answer = async () => ({
      ok: false,
      error: { key: 'error.interviewNoQuestion', params: {} },
      session: { enabled: true, session_id: 's', state: 'error', error: { key: 'error.interviewNoQuestion', params: {} } },
    });
    const { askInterviewAnswer } = interview;
    const reply = await askInterviewAnswer('Q?');
    assert.equal(reply.ok, false);
    assert.equal(get(interviewSession).state, 'error');
  });

  test('calling without arguments sends an empty conversation request', async () => {
    const calls = [];
    window.pywebview.api.ask_interview_answer = async (question) => {
      calls.push(question);
      return { ok: true, session: { enabled: true, session_id: 's', state: 'running', job_id: 'j' } };
    };
    const { askInterviewAnswer } = interview;
    await askInterviewAnswer();
    assert.deepEqual(calls, [''], 'default must be the empty conversation fallback');
  });
});

describe('stale reply revision guard', () => {
  test('an explicit recorder reset cannot be undone by an older refresh reply', async () => {
    seedSession({ session_id: 'old', state: 'ready', history: [{ id: 'old-answer' }] });
    let finish;
    window.pywebview.api.get_interview_session = () => new Promise(resolve => { finish = resolve; });
    const pending = interview.refreshInterviewSession();
    assert.equal(store.resetRecordingUi(), true);
    finish({ ok: true, session: { session_id: 'old', state: 'ready', history: [{ id: 'old-answer' }] } });
    await pending;
    assert.equal(get(interviewSession).session_id, '');
    assert.deepEqual(get(interviewSession).history, []);
  });

  test('a delayed ask reply cannot overwrite a ready authoritative event', async () => {
    seedSession({ enabled: true, session_id: 's', active: true, state: 'idle', history: [] });
    let finish;
    window.pywebview.api.ask_interview_answer = () => new Promise((resolve) => { finish = resolve; });
    const { askInterviewAnswer } = interview;
    const pending = askInterviewAnswer('Q?');
    applyEvent({
      kind: 'interview_session',
      payload: {
        enabled: true, session_id: 's', active: true, state: 'ready',
        question: 'Q?', submitted_question: 'Q?',
        history: [{ id: 'h1', question: 'Q?', answer: 'A1' }],
      },
    });
    assert.equal(get(interviewSession).state, 'ready');
    assert.equal(get(interviewSession).history.length, 1);
    finish({
      ok: true,
      session: {
        enabled: true, session_id: 's', active: true, state: 'running',
        question: 'Q?', job_id: 'j-old', draft: { answer: '', details: '' }, history: [],
      },
    });
    const reply = await pending;
    assert.equal(reply.ok, true);
    assert.equal(get(interviewSession).state, 'ready', 'stale running must not strand a landed answer');
    assert.equal(get(interviewSession).history.length, 1);
    assert.equal(get(interviewSession).history[0].id, 'h1');
  });

  test('a delayed retry reply cannot overwrite a cancel', async () => {
    seedSession({
      enabled: true, session_id: 's', active: true,
      state: 'running', job_id: 'j1', question: 'Q?', submitted_question: 'Q?',
    });
    let finish;
    window.pywebview.api.retry_interview_answer = () => new Promise((resolve) => { finish = resolve; });
    const { retryInterviewAnswer } = interview;
    const pending = retryInterviewAnswer();
    applyEvent({
      kind: 'interview_session',
      payload: { enabled: true, session_id: 's', active: true, state: 'idle', question: 'Q?', history: [] },
    });
    assert.equal(get(interviewSession).state, 'idle');
    finish({
      ok: true,
      session: {
        enabled: true, session_id: 's', active: true, state: 'running',
        question: 'Q?', job_id: 'j-old', draft: { answer: '', details: '' }, history: [],
      },
    });
    await pending;
    assert.equal(get(interviewSession).state, 'idle', 'stale retry must not revive a cancelled job');
  });

  test('a delayed ask reply cannot overwrite a new-meeting clear', async () => {
    seedSession({ enabled: true, session_id: 'old', active: false, state: 'ready', history: [{ id: 'h-old' }] });
    let finish;
    window.pywebview.api.ask_interview_answer = () => new Promise((resolve) => { finish = resolve; });
    const { askInterviewAnswer } = interview;
    const pending = askInterviewAnswer('Q?');
    applyEvent({ kind: 'meeting_loaded', payload: { stem: 'plain' } });
    assert.equal(get(interviewSession).state, 'idle');
    assert.deepEqual(get(interviewSession).history, []);
    finish({
      ok: true,
      session: {
        enabled: true, session_id: 'old', active: true, state: 'running',
        question: 'Q?', job_id: 'j-old', draft: { answer: '', details: '' }, history: [],
      },
    });
    await pending;
    assert.equal(get(interviewSession).state, 'idle', 'wrong-meeting reply must not repopulate a cleared tab');
    assert.deepEqual(get(interviewSession).history, []);
  });

  test('a normal profile save applies its snapshot and mirrors settings', async () => {
    seedSession();
    const profile = { cv_text: 'CV', position: 'Dev', instructions: '', language: 'en' };
    window.pywebview.api.set_interview_profile = async (next, enabled) => ({
      ok: true,
      session: { enabled: true, session_id: 's2', profile: next, state: 'idle' },
    });
    const { setInterviewProfile } = interview;
    const reply = await setInterviewProfile(profile, true);
    assert.equal(reply.ok, true);
    assert.equal(get(interviewSession).session_id, 's2');
    assert.equal(get(settings).interview_enabled, true);
    assert.equal(get(settings).interview_profile.cv_text, 'CV');
    assert.equal(get(settings).interview_profile.position, 'Dev');
  });

  test('a successful profile save mirrors settings even when its snapshot is stale', async () => {
    seedSession({ enabled: false, session_id: 's', active: false, state: 'idle', history: [] });
    const profile = { cv_text: 'CV', position: 'Dev', instructions: '', language: 'en' };
    let finish;
    window.pywebview.api.set_interview_profile = () => new Promise((resolve) => { finish = resolve; });
    const { setInterviewProfile } = interview;
    const pending = setInterviewProfile(profile, true);
    applyEvent({
      kind: 'interview_session',
      payload: {
        enabled: true, session_id: 's', active: true, state: 'ready',
        history: [{ id: 'h1', question: 'Q?', answer: 'A1' }],
      },
    });
    assert.equal(get(interviewSession).history.length, 1);
    finish({ ok: true, session: { enabled: true, session_id: 's', state: 'running', history: [] } });
    const reply = await pending;
    assert.equal(reply.ok, true);
    assert.equal(get(interviewSession).state, 'ready', 'stale profile snapshot must not overwrite ready');
    assert.equal(get(settings).interview_enabled, true, 'persisted preparation mirror is not session state');
    assert.equal(get(settings).interview_profile.position, 'Dev');
  });
});

describe('recording lifecycle owns the session reset', () => {
  test('an accepted Start clears the session but keeps scenario and profile', () => {
    seedSession({
      enabled: true,
      profile: { cv_text: 'CV', position: 'Dev', instructions: '', language: 'en' },
      state: 'ready',
      history: [{ id: 'h' }],
    });
    applyEvent({ kind: 'state', payload: 'recording' });
    const next = get(interviewSession);
    assert.equal(next.enabled, true);
    assert.equal(next.profile.cv_text, 'CV');
    assert.deepEqual(next.history, []);
    assert.equal(next.state, 'idle');
    assert.equal(get(interviewEdit), null);
  });

  test('resetRecordingUi preserves an unsaved save_error session', async () => {
    const { resetRecordingUi } = store;
    seedSession({
      enabled: true, state: 'ready',
      history: [{ id: 'h' }],
      save_error: { key: 'error.interviewSaveFailed', params: {} },
    });
    assert.equal(resetRecordingUi(), true);
    assert.equal(get(interviewSession).history.length, 1);
    assert.ok(get(interviewSession).save_error);
  });

  test('resetRecordingUi clears a clean session and blocks a running job', async () => {
    const { resetRecordingUi } = store;
    seedSession({ enabled: true, history: [{ id: 'h' }] });
    assert.equal(resetRecordingUi(), true);
    assert.deepEqual(get(interviewSession).history, []);

    seedSession({ enabled: true, state: 'running' });
    assert.equal(resetRecordingUi(), false);
  });

  test('opening a plain meeting clears the stale tab, never a live session', () => {
    seedSession({ enabled: true, state: 'ready', history: [{ id: 'h' }] });
    applyEvent({ kind: 'meeting_loaded', payload: { stem: 'plain' } });
    assert.deepEqual(get(interviewSession).history, []);
    // The scenario state and saved preparation persist across meetings.
    assert.equal(get(interviewSession).enabled, true);

    seedSession({ enabled: true, active: true, state: 'running', history: [{ id: 'h' }] });
    applyEvent({ kind: 'meeting_loaded', payload: { stem: 'other' } });
    assert.equal(get(interviewSession).history.length, 1);
  });
});

describe('interview i18n contract', () => {
  const keys = [
    'interview.scenario', 'interview.prepare',
    'interview.preparationTitle', 'interview.preparationSubtitle',
    'interview.cvLabel', 'interview.cvHint', 'interview.positionLabel',
    'interview.instructionsLabel', 'interview.instructionsHint',
    'interview.languageLabel', 'interview.languageAuto',
    'interview.localNote', 'interview.sendNote',
    'interview.save', 'interview.discard', 'interview.saved',
    'interview.charCount', 'interview.frozenNote',
    'interview.requireLive',
    'interview.openTranscriptionSettings', 'interview.configLocked',
    'interview.questionPlaceholder',
    'interview.useLatest', 'interview.transcriptHint',
    'interview.manualQuestion', 'interview.manualHint',
    'interview.getAnswer', 'interview.asking',
    'interview.cancel', 'interview.retry', 'interview.retrySave',
    'interview.answerLabel', 'interview.detailsLabel', 'interview.historyTitle',
    'interview.submittedLabel', 'interview.waitTranscript',
    'interview.ready', 'interview.cancelled',
    'interview.errorTitle', 'interview.saveErrorTitle', 'interview.emptyHistory',
    'interview.historyModel', 'interview.tab', 'interview.readonlyHint',
    'interview.demoTitle',
    'error.interviewCvTooLong', 'error.interviewPositionTooLong',
    'error.interviewInstructionsTooLong', 'error.interviewLanguageUnsupported',
    'error.interviewNoQuestion', 'error.interviewQuestionTooLong',
    'error.interviewProviderError',
    'error.interviewSaveFailed',
    'error.interviewProfileInvalid',
  ];

  test('every new key resolves non-empty in all 15 locales', () => {
    const locales = Object.keys(messages);
    assert.equal(locales.length, 15);
    for (const locale of locales) {
      for (const key of keys) {
        const value = messages[locale][key];
        assert.ok(typeof value === 'string' && value.length > 0, `${locale}: ${key} must be defined`);
      }
    }
  });

  test('parameterized keys interpolate in en and ru', async () => {
    const { translate } = await import('../src/lib/i18n/index.js');
    assert.match(translate('en', 'interview.charCount', { used: 3, max: 10 }), /3/);
    assert.match(translate('en', 'interview.submittedLabel', { question: 'Q?' }), /Q\?/);
    assert.match(translate('ru', 'interview.submittedLabel', { question: 'В?' }), /В\?/);
  });
});
