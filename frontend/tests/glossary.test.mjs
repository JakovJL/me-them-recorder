import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { meetingGlossary, resetRecordingUi } = await import('../src/lib/store.js');
const { normalizeGlossary } = await import('../src/lib/glossary.js');

describe('meeting glossary store', () => {
  test('resetRecordingUi clears the per-meeting glossary', () => {
    meetingGlossary.set(['Alpha', 'Beta']);
    assert.equal(resetRecordingUi(), true);
    assert.deepEqual(get(meetingGlossary), []);
  });
});

describe('normalizeGlossary', () => {
  test('trims, dedupes case-insensitively, drops empties', () => {
    assert.deepEqual(
      normalizeGlossary(['  Naliahach ', 'naliahach', '', 7]),
      ['Naliahach'],
    );
  });

  test('caps term length and count', () => {
    const long = 'x'.repeat(80);
    const out = normalizeGlossary([long, ...Array.from({ length: 100 }, (_, i) => `t${i}`)]);
    assert.equal(out[0].length, 80);
    assert.equal(out.length, 80);
  });
});
