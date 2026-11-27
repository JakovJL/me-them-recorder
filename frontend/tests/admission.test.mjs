// The page's locks come from the backend admission table only.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
dom.window.pywebview = { api: {} };

const { admission, applyAdmission, can, refusal, decide } = await import('../src/lib/admission.js');
const { storage, transcriptDraft } = await import('../src/lib/store.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/admission.json', import.meta.url), 'utf8'));

describe('admission store', () => {
  beforeEach(() => admission.set(null));

  test('everything is allowed before the first payload (bridge stays the judge)', () => {
    assert.equal(get(can)('capture_config'), true);
    assert.equal(get(refusal)('start_recording'), null);
  });

  test('decisions come from the payload', () => {
    applyAdmission(structuredClone(fixture.transcribing));
    assert.equal(get(can)('start_recording'), false);
    assert.deepEqual(get(refusal)('start_recording'), {
      ok: false, reason: 'error.waitTranscription', resource: 'engine',
    });
    assert.equal(get(can)('rename_meeting'), true);
  });

  test('rename and delete wait only for work on the same meeting', () => {
    const state = {
      ...structuredClone(fixture.analyzing), pending_save_stems: ['a'], busy_stems: ['a', 'b'],
    };
    for (const action of ['rename_meeting', 'delete_meeting']) {
      assert.equal(decide(state, action, 'a').reason, 'error.waitSavePrevious');
      assert.equal(decide(state, action, 'b').reason, 'error.waitCurrentOp');
      assert.equal(decide(state, action, 'b').resource, 'stem');
      assert.equal(decide(state, action, 'c').ok, true);
    }
  });

  test('an older revision never replaces a newer one', () => {
    applyAdmission({ ...structuredClone(fixture.batch), rev: 5 });
    applyAdmission({ ...structuredClone(fixture.idle), rev: 4 });
    assert.equal(get(can)('import_audio'), false);
    applyAdmission({ ...structuredClone(fixture.idle), rev: 6 });
    assert.equal(get(can)('import_audio'), true);
  });

  test('the fixture covers every named state with the same action set', () => {
    const names = Object.keys(fixture.idle.actions).sort();
    for (const state of Object.values(fixture)) {
      assert.deepEqual(Object.keys(state.actions).sort(), names);
    }
  });
});

describe('a component follows the backend, not its local stores', () => {
  let components;
  before(async () => {
    components = await loadComponents([
      'components/SourceRecordingsCard.svelte',
      'components/Dropdown.svelte',
    ]);
  });

  test('cleanup locks when the backend refuses it although the page looks idle', async () => {
    transcriptDraft.set(false);
    storage.set({
      bytes: 10, limit_bytes: 5 * 1024 ** 3, ratio: 0, over_limit: false, count: 1,
      path: 'C:/recordings',
    });
    // Local setup runs: nothing in recState/batch/transcription says so.
    admission.set(structuredClone(fixture.setup));
    const instance = mount(components.SourceRecordingsCard, { target: document.body });
    try {
      await tick();
      assert.equal(document.querySelector('.cleanup').disabled, true);
      admission.set(structuredClone(fixture.idle));
      await tick();
      assert.equal(document.querySelector('.cleanup').disabled, false);
    } finally {
      unmount(instance);
      document.body.innerHTML = '';
      admission.set(null);
    }
  });
});

// Components must not build their own lock rules from the work-state stores;
// they ask `$can(...)`. The one exception names its reason below.
const VIEW_ONLY_EXCEPTIONS = new Set([
  // Editing the open meeting's title and counterpart waits while its save or
  // final pass commits them (BUG-001 family); no bridge action guards it yet.
  'MeetingHeader.svelte:metaLocked',
]);

test('no component derives a lock from the raw work-state stores', () => {
  const dir = new URL('../src/components/', import.meta.url);
  const raw = /\$(recState|transcriptionState|batch\.state|analysisState|questionState)\b/;
  const found = [];
  for (const file of readdirSync(dir).filter((name) => name.endsWith('.svelte'))) {
    const source = readFileSync(new URL(file, dir), 'utf8');
    for (const statement of source.match(/\$:\s*(\w+)\s*=[\s\S]*?;/g) || []) {
      const name = statement.match(/\$:\s*(\w+)/)[1];
      if (/(locked|blocked|busy)/i.test(name) && raw.test(statement)) found.push(`${file}:${name}`);
    }
    for (const match of source.matchAll(/disabled=\{([^}]*)\}/g)) {
      if (raw.test(match[1])) found.push(`${file}:disabled=${match[1].trim()}`);
    }
  }
  const unexpected = found.filter((entry) => !VIEW_ONLY_EXCEPTIONS.has(entry));
  assert.deepEqual(unexpected, [], 'use $can(...) from lib/admission.js instead');
});
