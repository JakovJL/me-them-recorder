// Admission stage 6: a transcription that has sent nothing for minutes shows
// in Background activity with Cancel, on every screen.
import { test, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
const api = setupPywebviewMock({
  cancel_transcription: async () => { calls.push('cancel_transcription'); return { ok: true, cancelled: true }; },
});

const { transcriptionState, transcriptionStalled, recState, view } = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };

let components;
before(async () => {
  components = await loadComponents([
    'components/ActivityCenter.svelte',
    'components/BackgroundJobs.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  transcriptionStalled.set({ stalled: false, seconds: 0 });
  transcriptionState.set('running');
  recState.set('idle');
  view.set('recorder');
});

async function open() {
  const instance = mount(components.ActivityCenter, { target: document.body });
  await tick();
  document.querySelector('.activity-pill')?.click();
  await tick();
  return () => { unmount(instance); document.body.innerHTML = ''; };
}

test('a stalled pass is listed with Cancel, even on the recorder screen', async () => {
  transcriptionStalled.set({ stalled: true, seconds: 360 });
  const close = await open();
  try {
    const item = document.querySelector('[data-activity="transcription-stalled"]');
    assert.ok(item, 'the stalled entry is shown');
    assert.match(item.textContent, /not moved for 6 min/);
    assert.match(item.textContent, /keeps the text it had before/);
    item.querySelector('.item-cancel').click();
    await tick();
    assert.deepEqual(calls, ['cancel_transcription']);
  } finally {
    close();
  }
});

test('nothing is listed while the pass moves or once it ended', async () => {
  let close = await open();
  assert.equal(document.querySelector('[data-activity="transcription-stalled"]'), null);
  close();
  transcriptionStalled.set({ stalled: true, seconds: 400 });
  transcriptionState.set('ready');
  close = await open();
  assert.equal(document.querySelector('[data-activity="transcription-stalled"]'), null);
  close();
});

test('the bridge mirrors the watchdog and every locale has the strings', async () => {
  const source = readFileSync(new URL('../src/lib/bridge.js', import.meta.url), 'utf8');
  assert.match(source, /case 'transcription_stalled':\s*transcriptionStalled\.set\(stallPayload\(ev\.payload\)\)/);
  assert.match(source, /transcriptionStalled\.set\(stallPayload\(s\.transcription_stalled\)\)/);
  const { default: feature } = await import('../src/lib/i18n/locales/stalled-feature.js');
  const keys = Object.keys(feature.en).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys, code);
    assert.match(table['activity.transcriptionStalled'], /\{\{minutes\}\}/, code);
  }
});
