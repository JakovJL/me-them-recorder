import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { transcriptionProgress } = await import('../src/lib/store.js');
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
