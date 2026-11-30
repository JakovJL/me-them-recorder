// REC-007: History opens meetings while the previous recording is being
// finalized; that pass continues in the background. Where opening still
// waits (capture, saving, Improve), History says why instead of silently
// greying the rows.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
let rows = [];
let loadReply = { ok: true };
const api = setupPywebviewMock({
  load_meeting: async (...args) => { calls.push(['load_meeting', ...args]); return loadReply; },
  list_meetings: async () => ({ ok: true, meetings: rows }),
});

const { deferredPasses, meetings, view } = await import('../src/lib/store.js');
const { admission, decide } = await import('../src/lib/admission.js');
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

const saved = (stem) => ({
  stem, title: stem, saved_at: new Date().toISOString(), duration: 60,
  segment_count: 3, excerpt: 'x', speakers: [], draft: false,
});

beforeEach(() => {
  calls.length = 0;
  rows = [saved('meeting_a'), saved('meeting_b')];
  loadReply = { ok: true };
  admission.set(null);
  deferredPasses.set([]);
  meetings.set(rows);
  view.set('history');
});

async function mountHistory() {
  const instance = mount(components.HistoryView, { target: document.body });
  await tick();
  await tick();
  return () => {
    unmount(instance);
    document.body.innerHTML = '';
  };
}

const openButtons = () => [...document.querySelectorAll('.meeting-open')];

describe('opening a meeting during the final pass', () => {
  test('the backend allows it and marks the pass as deferred', () => {
    assert.deepEqual(decide(fixture.post_stop, 'load_meeting'), { ok: true, defers: true });
  });

  test('History rows stay open and say nothing is locked', async () => {
    admission.set(fixture.post_stop);
    const cleanup = await mountHistory();
    try {
      assert.equal(openButtons().length, 2);
      assert.ok(openButtons().every((button) => !button.disabled));
      assert.equal(document.querySelector('.open-lock'), null);
      openButtons()[1].click();
      await tick();
      assert.deepEqual(calls, [['load_meeting', 'meeting_b']]);
    } finally {
      cleanup();
    }
  });

  test('the meeting its pass writes opens its workspace instead of reloading', async () => {
    admission.set(fixture.post_stop);
    loadReply = { ok: true, current: true };
    const cleanup = await mountHistory();
    try {
      openButtons()[0].click();
      await tick();
      await tick();
      assert.equal(get(view), 'transcript');
    } finally {
      cleanup();
    }
  });

  for (const [state, reason] of [
    ['improving', /Wait for transcription to finish/],
    ['recording', /Stop the recording first/],
    ['saving', /Wait for the previous recording to be saved/],
  ]) {
    test(`${state}: rows wait and History says why`, async () => {
      admission.set(fixture[state]);
      const cleanup = await mountHistory();
      try {
        assert.ok(openButtons().every((button) => button.disabled));
        const note = document.querySelector('.open-lock');
        assert.ok(note, 'the lock is explained');
        assert.match(note.textContent, /Meetings cannot be opened right now\./);
        assert.match(note.textContent, reason);
      } finally {
        cleanup();
      }
    });
  }
});

describe('a pass sent to the background by an open', () => {
  test('History marks it as finishing, with its own hint', async () => {
    deferredPasses.set([{ id: 7, stem: 'meeting_a', title: '', state: 'queued', progress: null, cause: 'open' }]);
    const cleanup = await mountHistory();
    try {
      const badge = document.querySelector('.bdg.draft');
      assert.match(badge.textContent, /Finishing/);
      assert.doesNotMatch(badge.textContent, /after recording/);
      assert.match(badge.getAttribute('title'), /Another meeting was opened/);
    } finally {
      cleanup();
    }
  });

  test('Background activity does not say it waits for a recording', async () => {
    deferredPasses.set([{ id: 8, stem: 'meeting_a', title: 'Design review', state: 'queued', progress: null, cause: 'open' }]);
    const instance = mount(components.ActivityCenter, { target: document.body });
    try {
      await tick();
      document.querySelector('.activity-pill').click();
      await tick();
      const row = document.querySelector('[data-activity="deferred-8"]');
      assert.match(row.textContent, /Continues in the background: “Design review”/);
    } finally {
      unmount(instance);
      document.body.innerHTML = '';
    }
  });
});

test('every locale carries the REC-007 strings', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/open-during-pass-feature.js');
  const keys = Object.keys(feature.en).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys, code);
    assert.match(table['activity.deferredQueuedOpen'], /\{\{name\}\}/, code);
  }
});
