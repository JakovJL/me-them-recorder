import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { GUIDE_STEPS, nextStep, canAdvance, guideLocalCardKind, guideNemotronQuant } from '../src/lib/guide.js';
import { guideState, micTestLevel } from '../src/lib/store.js';
import { applyEvent, applyFirstRunOffer } from '../src/lib/bridge.js';

test('steps flow mic -> path -> personalize -> null', () => {
  assert.deepEqual(GUIDE_STEPS, ['mic', 'path', 'personalize']);
  assert.equal(nextStep('mic'), 'path');
  assert.equal(nextStep('path'), 'personalize');
  assert.equal(nextStep('personalize'), null);
});

test('guideLocalCardKind follows detected hardware', () => {
  assert.equal(guideLocalCardKind(true), 'whisper');
  assert.equal(guideLocalCardKind(false), 'nemotron');
});

test('guideNemotronQuant keeps a downloaded quant and falls back to Q4', () => {
  const models = [
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', downloaded: true },
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q5_K_M', downloaded: false },
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', downloaded: true },
  ];
  // Current quant already downloaded: keep it (a guide re-run must not
  // yank a Q8 user back to the Q4 fresh-install default).
  assert.equal(
    guideNemotronQuant('nemotron-3.5-asr-streaming-0.6b-Q8_0', models),
    'nemotron-3.5-asr-streaming-0.6b-Q8_0',
  );
  // Current quant valid but not downloaded: fall back to Q4.
  assert.equal(
    guideNemotronQuant('nemotron-3.5-asr-streaming-0.6b-Q5_K_M', models),
    'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  );
  // Current value not in the catalog at all: Q4.
  assert.equal(
    guideNemotronQuant('nemo-broken', models),
    'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  );
  // Snapshot not loaded yet (store default is an empty list): Q4.
  assert.equal(
    guideNemotronQuant('nemotron-3.5-asr-streaming-0.6b-Q8_0', []),
    'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  );
});

test('canAdvance gates each step on its own fact', () => {
  assert.equal(canAdvance('mic', { micSeen: true }), true);
  assert.equal(canAdvance('mic', { micSeen: false }), false);
  assert.equal(canAdvance('path', { pathReady: true }), true);
  assert.equal(canAdvance('path', { pathReady: false }), false);
  // The personalize step carries only preselected optional choices: it is
  // always passable, «Дальше» is a complete answer.
  assert.equal(canAdvance('personalize', {}), true);
  assert.equal(canAdvance('unknown', {}), false);
});

// Reset to the exact initial shape so store assertions are order-independent.
function resetGuide() {
  guideState.set({
    open: false, variant: null, step: 'mic',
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
