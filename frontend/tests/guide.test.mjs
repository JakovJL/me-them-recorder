import { test } from 'node:test';
import assert from 'node:assert/strict';
import { GUIDE_STEPS, nextStep, canAdvance } from '../src/lib/guide.js';

test('steps flow scenario -> mic -> path -> null', () => {
  assert.deepEqual(GUIDE_STEPS, ['scenario', 'mic', 'path']);
  assert.equal(nextStep('scenario'), 'mic');
  assert.equal(nextStep('mic'), 'path');
  assert.equal(nextStep('path'), null);
});

test('canAdvance gates each step on its own fact', () => {
  assert.equal(canAdvance('scenario', { mode: 'call' }), true);
  assert.equal(canAdvance('scenario', { mode: 'room' }), true);
  assert.equal(canAdvance('scenario', { mode: '' }), false);
  assert.equal(canAdvance('mic', { micSeen: true }), true);
  assert.equal(canAdvance('mic', { micSeen: false }), false);
  assert.equal(canAdvance('path', { pathReady: true }), true);
  assert.equal(canAdvance('path', { pathReady: false }), false);
});
