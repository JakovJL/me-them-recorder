// Settings → General source-recordings card: the cleanup action is available
// only when there is something to delete and no capture, final pass, batch,
// summary or draft owns the audio; the danger warning follows over_limit and
// the gauge exposes the real byte count to assistive technology.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
dom.window.pywebview = { api: {} };

const {
  storage, transcriptDraft, recState, transcriptionState, batch, analysisState,
  questionState,
} = await import('../src/lib/store.js');
// Locks come from the backend admission table; mirror it from the work state.
await (await import('./helpers.mjs')).mirrorAdmission();

const IDLE_BATCH = {
  state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
  current: null, current_name: '', jobs: [],
};
const IDLE_STORAGE = {
  bytes: 0, limit_bytes: 5 * 1024 ** 3, ratio: 0, over_limit: false, count: 0,
  path: 'C:/recordings',
};

let components;
before(async () => {
  components = await loadComponents([
    'components/SourceRecordingsCard.svelte',
    'components/Dropdown.svelte',
  ]);
});

beforeEach(() => {
  recState.set('idle');
  transcriptionState.set('idle');
  analysisState.set('idle');
  questionState.set('idle');
  transcriptDraft.set(false);
  batch.set(IDLE_BATCH);
  storage.set(IDLE_STORAGE);
});

function render() {
  const instance = mount(components.SourceRecordingsCard, { target: document.body });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

const cleanupButton = () => document.querySelector('.cleanup');

function resetStores() {
  recState.set('idle');
  transcriptionState.set('idle');
  analysisState.set('idle');
  questionState.set('idle');
  transcriptDraft.set(false);
  batch.set(IDLE_BATCH);
  storage.set(IDLE_STORAGE);
}

describe('cleanup availability', () => {
  test('disabled with no recordings and enabled when idle with recordings', async () => {
    const { cleanup } = render();
    try {
      assert.equal(cleanupButton().disabled, true, 'nothing to delete');
      storage.set({ ...IDLE_STORAGE, count: 2, bytes: 2048, ratio: 0.1 });
      await tick();
      assert.equal(cleanupButton().disabled, false, 'idle with recordings');
    } finally {
      cleanup();
      resetStores();
    }
  });

  const locks = [
    ['a recording owns capture', () => recState.set('recording'), () => recState.set('idle')],
    ['the final pass runs', () => transcriptionState.set('running'), () => transcriptionState.set('idle')],
    ['a batch runs', () => batch.set({ ...IDLE_BATCH, state: 'running' }), () => batch.set(IDLE_BATCH)],
    ['a summary runs', () => analysisState.set('running'), () => analysisState.set('idle')],
    ['a draft keeps its source', () => transcriptDraft.set(true), () => transcriptDraft.set(false)],
  ];

  for (const [name, lock, unlock] of locks) {
    test(`disabled while ${name}`, async () => {
      storage.set({ ...IDLE_STORAGE, count: 2, bytes: 2048, ratio: 0.1 });
      lock();
      const { cleanup } = render();
      try {
        await tick();
        assert.equal(cleanupButton().disabled, true);
      } finally {
        unlock();
        cleanup();
        resetStores();
      }
    });
  }
});

describe('storage warning and gauge', () => {
  test('the danger warning renders only past the limit', async () => {
    storage.set({ ...IDLE_STORAGE, count: 1, bytes: 1024, ratio: 0.01 });
    const { cleanup } = render();
    try {
      assert.equal(document.querySelector('.storage-warning'), null);
      storage.set({
        ...IDLE_STORAGE, count: 6, bytes: 6 * 1024 ** 3, ratio: 1.2,
        over_limit: true, path: 'C:/recordings',
      });
      await tick();
      const warning = document.querySelector('.storage-warning');
      assert.ok(warning, 'the over-limit warning appears');
      assert.equal(warning.getAttribute('role'), 'alert');
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('the progressbar exposes aria-valuenow equal to the stored byte count', async () => {
    const bytes = 12345678;
    storage.set({ ...IDLE_STORAGE, count: 3, bytes, ratio: 0.4 });
    const { cleanup } = render();
    try {
      await tick();
      const track = document.querySelector('.storage-track');
      assert.ok(track, 'the gauge renders');
      assert.equal(track.getAttribute('role'), 'progressbar');
      assert.equal(track.getAttribute('aria-valuenow'), String(bytes));
    } finally {
      cleanup();
      resetStores();
    }
  });
});
