import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { GUIDE_STEPS, nextStep, canAdvance } from '../src/lib/guide.js';
import { guideState, micTestLevel } from '../src/lib/store.js';
import { applyEvent, applyFirstRunOffer } from '../src/lib/bridge.js';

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

// Reset to the exact initial shape so store assertions are order-independent.
function resetGuide() {
  guideState.set({
    open: false, variant: null, step: 'scenario', mode: '',
    micSeen: false, pathKind: '', pathReady: false, handoffPending: false,
  });
}

test('applyFirstRunOffer opens the guide with the offered variant', () => {
  resetGuide();
  applyFirstRunOffer('fresh');
  assert.equal(get(guideState).variant, 'fresh');
  assert.equal(get(guideState).open, true);
  resetGuide();
  applyFirstRunOffer('stuck');
  assert.equal(get(guideState).variant, 'stuck');
  assert.equal(get(guideState).open, true);
});

test('applyFirstRunOffer without an offer leaves the guide closed', () => {
  resetGuide();
  applyFirstRunOffer(null);
  assert.equal(get(guideState).variant, null);
  assert.equal(get(guideState).open, false);
  applyFirstRunOffer(undefined);
  assert.equal(get(guideState).variant, null);
  assert.equal(get(guideState).open, false);
});

test('mic_test_level events feed the mic test meter store', () => {
  micTestLevel.set(0);
  applyEvent({ kind: 'mic_test_level', payload: 0.372 });
  assert.equal(get(micTestLevel), 0.372);
  applyEvent({ kind: 'mic_test_level', payload: null });
  assert.equal(get(micTestLevel), 0);
});
