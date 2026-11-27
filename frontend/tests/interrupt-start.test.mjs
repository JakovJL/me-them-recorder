// REC-006: Start during the previous meeting's final pass asks, then interrupts.
import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
const api = setupPywebviewMock({
  start_recording: async (...args) => { calls.push(['start_recording', ...args]); return { ok: false, error: { key: 'error.waitTranscription', params: {} } }; },
  interrupt_pass_and_start: async (...args) => { calls.push(['interrupt_pass_and_start', ...args]); return { ok: true }; },
  show_window: async () => { calls.push(['show_window']); return { ok: true }; },
});

const { recState, transcriptionState, windowVisible } = await import('../src/lib/store.js');
const { start } = await import('../src/lib/recorder.js');
const { admission } = await import('../src/lib/admission.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/admission.json', import.meta.url), 'utf8'));

function passRunning({ interruptible }) {
  const state = structuredClone(fixture.transcribing);
  if (interruptible) state.actions.start_recording.interruptible = true;
  admission.set(state);
  transcriptionState.set('running');
}

async function answerConfirm(value) {
  for (let i = 0; i < 20 && !get(confirmRequest); i += 1) await new Promise((r) => setTimeout(r, 0));
  assert.ok(get(confirmRequest), 'the confirmation is shown');
  resolveConfirm(value);
}

describe('interrupt and start', () => {
  beforeEach(() => {
    calls.length = 0;
    recState.set('idle');
    windowVisible.set(true);
    admission.set(null);
    transcriptionState.set('idle');
  });

  test('confirmed: the pass is interrupted and the recording starts', async () => {
    passRunning({ interruptible: true });
    const started = start('mouse');
    await answerConfirm(true);
    assert.equal(await started, true);
    assert.deepEqual(calls.map((c) => c[0]), ['interrupt_pass_and_start']);
  });

  test('declined: nothing reaches the bridge', async () => {
    passRunning({ interruptible: true });
    const started = start('mouse');
    await answerConfirm(false);
    assert.equal(await started, false);
    assert.deepEqual(calls, []);
  });

  test('a pass that cannot be interrupted refuses without asking', async () => {
    passRunning({ interruptible: false });
    assert.equal(await start('mouse'), false);
    assert.equal(get(confirmRequest), null);
    assert.deepEqual(calls, []);
  });

  test('a hotkey start brings the hidden window forward before asking', async () => {
    passRunning({ interruptible: true });
    windowVisible.set(false);
    const started = start('hotkey');
    await answerConfirm(true);
    assert.equal(await started, true);
    assert.deepEqual(calls.map((c) => c[0]), ['show_window', 'interrupt_pass_and_start']);
  });

  test('Meet auto-record never interrupts a pass', async () => {
    passRunning({ interruptible: true });
    assert.equal(await start('meet'), false);
    assert.equal(get(confirmRequest), null);
    assert.deepEqual(calls, []);
  });
});

test('every locale carries the interrupt strings', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/interrupt-feature.js');
  const keys = Object.keys(feature.en).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys, code);
  }
  assert.ok(api, 'mock api installed');
});
