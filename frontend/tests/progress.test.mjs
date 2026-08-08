import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  transcriptionProgress, analysisProgress, questionProgress, status,
} = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

describe('transcriptionProgress', () => {
  test('progress event sets the [done, total] bar values', () => {
    applyEvent({ kind: 'progress', payload: [3, 10] });
    assert.deepEqual(
      get(transcriptionProgress), [3, 10],
      'progress event must set transcriptionProgress to [done, total]',
    );
  });

  test('transcription_state running resets the bar', () => {
    applyEvent({ kind: 'progress', payload: [3, 10] });
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.deepEqual(
      get(transcriptionProgress), [0, 0],
      'transcription_state running must reset the bar',
    );
  });

  test('transcription_state idle resets the bar', () => {
    applyEvent({ kind: 'progress', payload: [10, 10] });
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
    assert.deepEqual(
      get(transcriptionProgress), [0, 0],
      'transcription_state idle must reset the bar',
    );
  });
});

describe('analysis/question background progress', () => {
  test('analysis_progress stores the pair and sets a percent titlebar status', () => {
    applyEvent({ kind: 'analysis_progress', payload: [3, 10] });
    assert.deepEqual(get(analysisProgress), [3, 10]);
    assert.deepEqual(get(status), {
      key: 'status.analyzingProgress',
      params: { percent: 30 },
    });
  });

  test('question_progress stores the pair and sets a percent titlebar status', () => {
    applyEvent({ kind: 'question_progress', payload: [7, 20] });
    assert.deepEqual(get(questionProgress), [7, 20]);
    assert.deepEqual(get(status), {
      key: 'status.searchingAnswerProgress',
      params: { percent: 35 },
    });
  });

  test('background progress never fights the recording status', () => {
    applyEvent({ kind: 'state', payload: 'recording' });
    status.set('Recording…');
    applyEvent({ kind: 'analysis_progress', payload: [3, 10] });
    assert.equal(get(status), 'Recording…', 'recording status must survive analysis progress');
    applyEvent({ kind: 'state', payload: 'idle' });
  });

  test('background progress never fights an active transcription', () => {
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    status.set('Transcribing…');
    applyEvent({ kind: 'question_progress', payload: [1, 4] });
    assert.equal(get(status), 'Transcribing…', 'transcription status must survive question progress');
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
  });

  test('a single-request analysis shows no percent, not a stuck 0%', () => {
    // Short transcripts are one request (total 1); a percent would sit at 0%
    // for the whole model call, then jump to 100.
    applyEvent({ kind: 'analysis_progress', payload: [0, 1] });
    assert.deepEqual(get(status), { key: 'status.analyzing', params: {} });
    applyEvent({ kind: 'question_progress', payload: [0, 1] });
    assert.deepEqual(get(status), { key: 'status.searchingAnswer', params: {} });
  });

  test('an unknown total yields the plain label, not a crash', () => {
    applyEvent({ kind: 'analysis_progress', payload: [0, 0] });
    assert.deepEqual(get(status), { key: 'status.analyzing', params: {} });
  });

  test('a multi-request analysis shows a real percent', () => {
    applyEvent({ kind: 'analysis_progress', payload: [1, 4] });
    assert.deepEqual(get(status), {
      key: 'status.analyzingProgress',
      params: { percent: 25 },
    });
  });
});
