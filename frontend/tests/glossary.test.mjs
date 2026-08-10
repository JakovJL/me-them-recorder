import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { meetingGlossary, resetRecordingUi } = await import('../src/lib/store.js');
const {
  normalizeGlossary,
  normalizeTemplateEntries,
  templateCanonicalTerms,
  flattenTemplateEntries,
  mergeTemplateTerms,
  entryTerm,
  entryVariants,
} = await import('../src/lib/glossary.js');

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

describe('normalizeTemplateEntries', () => {
  test('accepts strings and objects, collapsing variant-free entries to strings', () => {
    assert.deepEqual(
      normalizeTemplateEntries([
        'Acme Corp',
        { term: 'митап', variants: ['митинг', 'mitap'] },
        { term: 'митап', variants: ['митинг'] },
      ]),
      ['Acme Corp', { term: 'митап', variants: ['митинг', 'mitap'] }],
    );
  });

  test('drops variant equal to its own term, dedupes variants casefold', () => {
    assert.deepEqual(
      normalizeTemplateEntries([{ term: 'митап', variants: ['митап', 'Митинг', 'митинг'] }]),
      [{ term: 'митап', variants: ['Митинг'] }],
    );
  });

  test('rejects non-list and unknown shapes', () => {
    assert.deepEqual(normalizeTemplateEntries('oops'), []);
    assert.deepEqual(normalizeTemplateEntries([5, null, { no_term: true }, { term: '' }]), []);
  });
});

describe('template helpers', () => {
  const entries = ['Acme Corp', { term: 'митап', variants: ['митинг', 'mitap'] }];

  test('templateCanonicalTerms returns one term per entry', () => {
    assert.deepEqual(templateCanonicalTerms(entries), ['Acme Corp', 'митап']);
    assert.deepEqual(templateCanonicalTerms('nope'), []);
  });

  test('flattenTemplateEntries flattens canonical + variants and dedupes', () => {
    assert.deepEqual(
      flattenTemplateEntries([...entries, 'митинг']),
      ['Acme Corp', 'митап', 'митинг', 'mitap'],
    );
  });

  test('mergeTemplateTerms keeps variants of untouched entries', () => {
    const merged = mergeTemplateTerms(entries, ['Acme Corp', 'митап', 'Новый термин']);
    assert.deepEqual(merged, [
      'Acme Corp',
      { term: 'митап', variants: ['митинг', 'mitap'] },
      'Новый термин',
    ]);
  });

  test('mergeTemplateTerms drops removed terms with their variants', () => {
    const merged = mergeTemplateTerms(entries, ['Acme Corp']);
    assert.deepEqual(merged, ['Acme Corp']);
  });

  test('entryTerm and entryVariants extract the structured entry shape', () => {
    assert.equal(entryTerm('Acme Corp'), 'Acme Corp');
    assert.equal(entryTerm({ term: 'митап', variants: ['митинг'] }), 'митап');
    assert.equal(entryTerm(null), '');
    assert.deepEqual(entryVariants({ term: 'митап', variants: ['митинг', 'mitap'] }), ['митинг', 'mitap']);
    assert.deepEqual(entryVariants('Acme Corp'), []);
    assert.deepEqual(entryVariants({ term: 'митап' }), []);
  });

  test('normalizeTemplateEntries round-trips the structured glossary shape', () => {
    assert.deepEqual(
      normalizeTemplateEntries([
        'Acme Corp',
        { term: 'тест-кейс', variants: ['тест кейс', 'тесткейс'] },
        { term: 'тест-кейс', variants: [] },
      ]),
      ['Acme Corp', { term: 'тест-кейс', variants: ['тест кейс', 'тесткейс'] }],
    );
  });
});
