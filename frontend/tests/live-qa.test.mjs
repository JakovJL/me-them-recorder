import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  liveQuestionState, liveQuestionError, liveQuestionProgress, liveQuestionHistory,
} = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

describe('live question events', () => {
  test('live_question_state sets the drawer state', () => {
    applyEvent({ kind: 'live_question_state', payload: 'running' });
    assert.equal(get(liveQuestionState), 'running');
  });

  test('live_question_done appends an entry and marks ready', () => {
    applyEvent({
      kind: 'live_question_done',
      payload: { question: 'Сроки?', answer: { answer: 'Пятница' }, draft: true },
    });
    assert.equal(get(liveQuestionState), 'ready');
    assert.equal(get(liveQuestionHistory).length, 1);
    assert.equal(get(liveQuestionHistory)[0].question, 'Сроки?');
    assert.equal(get(liveQuestionHistory)[0].draft, true);
  });

  test('live_question_reset clears the thread', () => {
    applyEvent({ kind: 'live_question_reset', payload: null });
    assert.deepEqual(get(liveQuestionHistory), []);
    assert.equal(get(liveQuestionState), 'idle');
    assert.equal(get(liveQuestionError), '');
  });

  test('live_question_progress stores the [done, total] pair', () => {
    applyEvent({ kind: 'live_question_progress', payload: [1, 3] });
    assert.deepEqual(get(liveQuestionProgress), [1, 3]);
  });

  test('a new recording clears the previous live thread', () => {
    applyEvent({
      kind: 'live_question_done',
      payload: { question: 'Старая запись?', answer: { answer: 'Да' }, draft: true },
    });
    applyEvent({ kind: 'live_question_state', payload: 'error' });
    applyEvent({ kind: 'live_question_error', payload: { key: 'error.x' } });
    assert.equal(get(liveQuestionHistory).length, 1);

    applyEvent({ kind: 'state', payload: 'recording' });

    assert.deepEqual(get(liveQuestionHistory), []);
    assert.equal(get(liveQuestionState), 'idle');
    assert.equal(get(liveQuestionError), '');
    assert.deepEqual(get(liveQuestionProgress), [0, 0]);
  });
});
