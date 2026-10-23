// BUG-007 UI regressions: a running batch must be visible and must not be
// silently collidable from the screens it does not own. The History ledger
// disables opening/delete/rename (and re-checks the lock when the batch
// starts while a confirm dialog is already open) while search, copy, the
// calendar and browsing stay usable; the meeting header and the recovery
// banner disable save and re-transcribe; the titlebar keeps a persistent progress action on
// every view — including History — that returns to the recorder without
// touching the queue or the backend.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
function recorder(name, result = { ok: true }) {
  return async (...args) => {
    calls.push({ name, args });
    return typeof result === 'function' ? { ...result(...args) } : { ...result };
  };
}

let rows = [];
const api = setupPywebviewMock({
  list_meetings: async () => ({ ok: true, meetings: rows }),
  load_meeting: recorder('load_meeting'),
  delete_meeting: recorder('delete_meeting', { ok: true, deleted: [1] }),
  rename_meeting: recorder('rename_meeting', (stem, title) => ({ ok: true, title: String(title || '').trim() })),
  copy_saved_meeting: recorder('copy_saved_meeting'),
  get_meeting_audio: recorder('get_meeting_audio', { ok: true, tracks: [] }),
  save_outputs: recorder('save_outputs'),
  transcribe_last: recorder('transcribe_last'),
  set_meeting_title: recorder('set_meeting_title'),
  set_them_name: recorder('set_them_name'),
  minimize_window: recorder('minimize_window'),
  close_window: recorder('close_window'),
});

const {
  meetings, batch, view, recState, transcriptionState, hasTranscript, hasWav,
  transcriptDraft, transcriptSaveState, transcript, transcriptMode,
} = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

// Like recent-questions.test.mjs: the mock is created against a bare window,
// then the real jsdom window is installed and the mock re-attached, so
// components that use window listeners (calendar, dropdown, dialog) work.
setupJsdom();
window.pywebview = { api };

const IDLE_BATCH = {
  state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
  current: null, current_name: '', jobs: [],
};

function runningBatch(overrides = {}) {
  return {
    state: 'running', total: 2, done: 1, failed: 0, cancelled: 0,
    current: 1, current_name: 'second.wav',
    jobs: [
      { name: 'first.wav', status: 'done', error: null, progress: null },
      { name: 'second.wav', status: 'running', error: null, progress: [3, 10] },
    ],
    ...overrides,
  };
}

function meeting(stem, title) {
  return {
    stem,
    title,
    saved_at: new Date().toISOString(),
    duration: 125,
    segment_count: 12,
    excerpt: `${title} excerpt`,
    speakers: ['Alice'],
  };
}

let components;
before(async () => {
  components = await loadComponents([
    'components/HistoryView.svelte',
    'components/MeetingsCalendar.svelte',
    'components/EmptyState.svelte',
    'components/Expandable.svelte',
    'components/ConfirmDialog.svelte',
    'components/Dialog.svelte',
    'components/MeetingHeader.svelte',
    'components/RecoveryBanner.svelte',
    'components/ActivityCenter.svelte',
    'components/BackgroundJobs.svelte',
    'components/TopBar.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  rows = [];
  meetings.set([]);
  batch.set(IDLE_BATCH);
  view.set('recorder');
  recState.set('idle');
  transcriptionState.set('idle');
});

function mountComponent(component) {
  const instance = mount(component, { target: document.body });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

function callNames() {
  return calls.map((entry) => entry.name);
}

describe('history ledger during a running batch', () => {
  test('open/rename/delete disable while search, copy and the calendar stay usable', async () => {
    rows = [meeting('m1', 'Alpha'), meeting('m2', 'Beta')];
    meetings.set(rows);
    batch.set(runningBatch());
    const { cleanup } = mountComponent(components.HistoryView);
    try {
      await tick();
      await tick();
      const open = document.querySelector('.meeting-open');
      assert.ok(open, 'the ledger rows render');
      assert.equal(open.disabled, true, 'opening a meeting is disabled during the batch');
      assert.equal(document.querySelector('.rename-btn').disabled, true);
      assert.equal(document.querySelector('.delete-btn').disabled, true);
      assert.equal(document.querySelector('.copy-btn').disabled, false, 'copy stays usable');

      open.click();
      await tick();
      assert.equal(callNames().includes('load_meeting'), false,
        'the disabled row never reaches load_meeting');

      // Search filters the list with the batch running.
      const input = document.querySelector('.toolbar input');
      input.value = 'Beta';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();
      await tick();
      assert.deepEqual(
        [...document.querySelectorAll('.meeting-copy strong')].map((node) => node.textContent),
        ['Beta'],
        'search stays usable during the batch',
      );

      // The calendar opens and its day buttons stay active.
      document.querySelector('.calendar-toggle').click();
      await tick();
      assert.equal(document.querySelector('.calendar-toggle').disabled, false);
      const days = [...document.querySelectorAll('.cal-grid button.day')];
      assert.ok(days.length > 0, 'the month grid renders');
      assert.ok(days.every((day) => !day.disabled), 'calendar days stay usable');

      // Browsing via the period filter stays usable too.
      const period = document.querySelectorAll('.period-seg button');
      assert.ok([...period].every((button) => !button.disabled));
      period[0].click();
      await tick();
      assert.deepEqual(
        [...document.querySelectorAll('.meeting-copy strong')].map((node) => node.textContent),
        ['Beta'],
      );
    } finally {
      cleanup();
    }
  });

  test('a batch admitted while the delete dialog is open blocks the confirmation', async () => {
    rows = [meeting('m1', 'Alpha')];
    meetings.set(rows);
    const { cleanup } = mountComponent(components.HistoryView);
    try {
      await tick();
      await tick();
      document.querySelector('.delete-btn').click();
      await tick();
      const confirm = document.querySelector('.foot .btn-danger');
      assert.ok(confirm, 'the themed delete dialog is open');

      batch.set(runningBatch());
      await tick();
      confirm.click();
      await tick();
      assert.equal(callNames().includes('delete_meeting'), false,
        'the confirmation is refused while the batch runs');
      assert.equal(get(meetings).length, 1, 'the meeting is still there');

      // Once the queue ends the same open dialog works again.
      batch.set({ ...IDLE_BATCH, state: 'ready' });
      await tick();
      confirm.click();
      await tick();
      assert.deepEqual(callNames().filter((name) => name === 'delete_meeting'), ['delete_meeting']);
      assert.equal(get(meetings).length, 0, 'the delete landed after the batch');
    } finally {
      cleanup();
    }
  });

  test('a batch admitted while the rename prompt is open blocks the confirmation', async () => {
    rows = [meeting('m1', 'Alpha')];
    meetings.set(rows);
    const { cleanup } = mountComponent(components.HistoryView);
    try {
      await tick();
      await tick();
      document.querySelector('.rename-btn').click();
      await tick();
      const input = document.querySelector('.dialog-input');
      assert.ok(input, 'the themed rename prompt is open');
      input.value = 'Renamed';
      input.dispatchEvent(new Event('input', { bubbles: true }));

      batch.set(runningBatch());
      await tick();
      document.querySelector('.foot .btn-primary').click();
      await tick();
      assert.equal(callNames().includes('rename_meeting'), false,
        'the rename is refused while the batch runs');
      assert.equal(get(meetings)[0].title, 'Alpha', 'the title is unchanged');

      batch.set({ ...IDLE_BATCH, state: 'ready' });
      await tick();
      document.querySelector('.foot .btn-primary').click();
      await tick();
      assert.deepEqual(callNames().filter((name) => name === 'rename_meeting'), ['rename_meeting']);
      assert.equal(get(meetings)[0].title, 'Renamed', 'the rename landed after the batch');
    } finally {
      cleanup();
    }
  });
});

describe('titlebar batch progress action', () => {
  test('persists on History, shows the running file index, and returns to the recorder', async () => {
    view.set('history');
    batch.set(runningBatch({
      total: 4, done: 1, failed: 1, cancelled: 0, current: 2,
      current_name: 'very-long-recording-name-2026-10-18.wav',
    }));
    const snapshot = { ...get(batch) };
    const { cleanup } = mountComponent(components.TopBar);
    try {
      await tick();
      const chip = document.querySelector('.batch');
      assert.ok(chip, 'the batch action renders outside the recorder view');
      assert.match(chip.textContent, /Batch transcription/);
      assert.match(chip.textContent, /File 3 of 4/, 'current file index + 1');
      assert.doesNotMatch(chip.textContent, /%/, 'never an invented percent');
      assert.match(chip.getAttribute('aria-label'), /Batch transcription/);
      assert.match(chip.getAttribute('aria-label'), /File 3 of 4/);
      assert.match(chip.getAttribute('title'), /very-long-recording-name-2026-10-18\.wav/);

      calls.length = 0;
      chip.click();
      await tick();
      assert.equal(get(view), 'recorder', 'the action returns to the recorder');
      assert.deepEqual(get(batch), snapshot, 'clicking never mutates the queue');
      assert.deepEqual(calls, [], 'clicking never reaches the backend');

      batch.update((queue) => ({ ...queue, state: 'ready', current: null }));
      await tick();
      assert.equal(document.querySelector('.batch'), null,
        'the action disappears once the queue ends');
    } finally {
      cleanup();
      view.set('recorder');
    }
  });

  test('falls back to the finished-file count when no current index exists', async () => {
    view.set('history');
    batch.set(runningBatch({ total: 4, done: 1, failed: 1, cancelled: 0, current: null, current_name: '' }));
    const { cleanup } = mountComponent(components.TopBar);
    try {
      await tick();
      const chip = document.querySelector('.batch');
      assert.ok(chip);
      assert.match(chip.textContent, /File 2 of 4/, 'done + failed + cancelled, bounded by total');
      assert.doesNotMatch(chip.textContent, /%/);
    } finally {
      cleanup();
      view.set('recorder');
    }
  });
});

describe('result actions during a running batch', () => {
  function setReadyWorkspace() {
    recState.set('idle');
    transcriptionState.set('idle');
    hasTranscript.set(true);
    hasWav.set(true);
    transcriptDraft.set(false);
    transcriptSaveState.set('idle');
    transcript.set([{ start: 0, end: 1, text: 'saved words' }]);
    transcriptMode.set('call');
  }

  async function openMenu() {
    if (!document.querySelector('.menu')) document.querySelector('.menu-btn').click();
    await tick();
    return [...document.querySelectorAll('.menu-item')];
  }

  test('save and re-transcribe lock while the batch runs and recover after it', async () => {
    setReadyWorkspace();
    batch.set(runningBatch());
    const { cleanup } = mountComponent(components.MeetingHeader);
    try {
      await tick();
      const save = document.querySelector('.workspace-actions .btn-primary');
      assert.ok(save, 'an unsaved result offers Save in the header');
      assert.equal(save.disabled, true, 'Save transcript is disabled during the batch');
      const [again, resave] = await openMenu();
      assert.ok(again && resave, 'the overflow menu lists re-transcribe and save');
      assert.equal(again.disabled, true, 'Transcribe again is disabled during the batch');
      assert.equal(resave.disabled, true);

      again.click();
      resave.click();
      save.click();
      await tick();
      assert.equal(callNames().includes('save_outputs'), false,
        'the disabled save never reaches the backend');
      assert.equal(callNames().includes('transcribe_last'), false,
        'the disabled re-transcribe never reaches the backend');

      batch.set({ ...IDLE_BATCH, state: 'ready' });
      await tick();
      assert.equal(save.disabled, false, 'Save transcript recovers');
      const [againAfter] = await openMenu();
      assert.equal(againAfter.disabled, false, 'Transcribe again recovers');
    } finally {
      cleanup();
      hasTranscript.set(false);
      hasWav.set(false);
      transcript.set([]);
      transcriptMode.set(null);
    }
  });

  test('the source-ready and error-retry transcribe entries follow the same lock', async () => {
    recState.set('idle');
    transcriptionState.set('idle');
    hasTranscript.set(false);
    hasWav.set(true);
    view.set('transcript');
    batch.set(runningBatch());
    const header = mountComponent(components.MeetingHeader);
    try {
      await tick();
      const wavGo = document.querySelector('.workspace-actions .btn-primary');
      assert.ok(wavGo, 'the source-ready transcribe action renders');
      assert.equal(wavGo.disabled, true);
      wavGo.click();
      await tick();
      assert.equal(callNames().includes('transcribe_last'), false);
    } finally {
      header.cleanup();
    }

    const banner = mountComponent(components.RecoveryBanner);
    try {
      transcriptionState.set('error');
      await tick();
      const retry = document.querySelector('.recovery .btn-danger');
      assert.ok(retry, 'the transcription-error retry renders');
      assert.equal(retry.disabled, true, 'the error retry follows the batch lock');
      retry.click();
      await tick();
      assert.equal(callNames().includes('transcribe_last'), false);

      batch.set({ ...IDLE_BATCH, state: 'ready' });
      await tick();
      assert.equal(retry.disabled, false, 'the error retry recovers after the batch');
    } finally {
      banner.cleanup();
      transcriptionState.set('idle');
      hasWav.set(false);
      view.set('recorder');
    }
  });
});
