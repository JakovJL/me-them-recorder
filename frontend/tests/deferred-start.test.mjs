// REC-006: a Start during the previous meeting's final pass records at once;
// that pass finishes after the recording (the deferred queue).
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
let rows = [];
const api = setupPywebviewMock({
  start_recording: async (...args) => { calls.push(['start_recording', ...args]); return { ok: true }; },
  cancel_deferred_pass: async (...args) => { calls.push(['cancel_deferred_pass', ...args]); return { ok: true, cancelled: true }; },
  list_meetings: async () => ({ ok: true, meetings: rows }),
});

const { recState, transcriptionState, windowVisible, deferredPasses, meetings, view } = await import('../src/lib/store.js');
const { start } = await import('../src/lib/recorder.js');
const { admission, decide, defers } = await import('../src/lib/admission.js');
const { confirmRequest } = await import('../src/lib/confirm.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };

const fixture = JSON.parse(readFileSync(new URL('./fixtures/admission.json', import.meta.url), 'utf8'));

let components;
before(async () => {
  components = await loadComponents([
    'components/ActivityCenter.svelte',
    'components/BackgroundJobs.svelte',
    'components/MeetingDisc.svelte',
    'components/HistoryView.svelte',
    'components/MeetingsCalendar.svelte',
    'components/EmptyState.svelte',
    'components/Expandable.svelte',
    'components/ConfirmDialog.svelte',
    'components/Dialog.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  rows = [];
  recState.set('idle');
  windowVisible.set(true);
  admission.set(null);
  transcriptionState.set('idle');
  deferredPasses.set([]);
  meetings.set([]);
  view.set('recorder');
});

function mountComponent(component) {
  const instance = mount(component, { target: document.body });
  return {
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

describe('Start during the final pass', () => {
  test('the backend marks it as deferring the pass', () => {
    admission.set(fixture.post_stop);
    assert.deepEqual(decide(get(admission), 'start_recording'), { ok: true, defers: true });
    assert.equal(get(defers)('start_recording'), true);
  });

  for (const origin of ['mouse', 'hotkey', 'meet']) {
    test(`${origin}: records at once, without a question`, async () => {
      admission.set(fixture.post_stop);
      transcriptionState.set('running');
      windowVisible.set(false);
      assert.equal(await start(origin), true);
      assert.equal(get(confirmRequest), null);
      assert.deepEqual(calls.map((c) => c[0]), ['start_recording']);
    });
  }

  test('Improve and other passes still hold the Start', async () => {
    admission.set(fixture.transcribing);
    transcriptionState.set('running');
    assert.equal(await start('mouse'), false);
    assert.deepEqual(calls, []);
  });

  test('a running deferred pass never holds the Start', () => {
    admission.set(fixture.deferring);
    assert.equal(get(defers)('start_recording'), true);
    assert.equal(decide(get(admission), 'improve_transcript').reason, 'error.deferredPassRunning');
    assert.equal(decide(get(admission), 'delete_meeting', 'meeting_old').reason, 'error.meetingFinishing');
    assert.equal(decide(get(admission), 'delete_meeting', 'meeting_other').ok, true);
  });
});

describe('the deferred queue on screen', () => {
  test('Background activity lists it and Cancel drops one', async () => {
    deferredPasses.set([
      { id: 1, stem: 'meeting_a', title: 'Design review', state: 'running', progress: 40 },
      { id: 2, stem: 'meeting_b', title: '', state: 'queued', progress: null },
    ]);
    const { cleanup } = mountComponent(components.ActivityCenter);
    try {
      await tick();
      document.querySelector('.activity-pill').click();
      await tick();
      const running = document.querySelector('[data-activity="deferred-1"]');
      const queued = document.querySelector('[data-activity="deferred-2"]');
      assert.match(running.textContent, /Design review/);
      assert.match(running.textContent, /40%/);
      assert.match(queued.textContent, /meeting_b/);
      queued.querySelector('.item-cancel').click();
      await tick();
      assert.deepEqual(calls, [['cancel_deferred_pass', 'meeting_b']]);
    } finally {
      cleanup();
    }
  });

  test('a meeting that is stopping offers no second Cancel', async () => {
    deferredPasses.set([{ id: 3, stem: 'meeting_c', title: '', state: 'stopping', progress: null }]);
    const { cleanup } = mountComponent(components.ActivityCenter);
    try {
      await tick();
      document.querySelector('.activity-pill').click();
      await tick();
      assert.equal(document.querySelector('[data-activity="deferred-3"] .item-cancel'), null);
    } finally {
      cleanup();
    }
  });

  test('History marks a deferred meeting instead of the draft badge', async () => {
    const saved = (stem) => ({
      stem, title: stem, saved_at: new Date().toISOString(), duration: 60,
      segment_count: 3, excerpt: 'x', speakers: [], draft: true,
    });
    rows = [saved('meeting_a'), saved('meeting_b')];
    meetings.set(rows);
    view.set('history');
    deferredPasses.set([{ id: 4, stem: 'meeting_a', title: '', state: 'queued', progress: null }]);
    const { cleanup } = mountComponent(components.HistoryView);
    try {
      await tick();
      await tick();
      const text = document.body.textContent;
      assert.match(text, /Finishes after recording/);
      assert.equal(document.querySelectorAll('.bdg.draft').length, 2, 'one deferred mark, one draft');
    } finally {
      cleanup();
    }
  });
});

test('every locale carries the REC-006 strings', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/interrupt-feature.js');
  const keys = Object.keys(feature.en).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys, code);
    for (const key of ['warn.deferredPassFailed', 'activity.deferredRunning', 'activity.deferredQueued']) {
      assert.match(table[key], /\{\{name\}\}/, `${code} ${key}`);
    }
  }
});
