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
  flattenAllTerms,
  glossaryPromptStats,
  filterGlossaryEntries,
  addGlossaryEntry,
  setGlossaryEntry,
  removeGlossaryEntry,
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
    const out = normalizeGlossary([long, ...Array.from({ length: 300 }, (_, i) => `t${i}`)]);
    assert.equal(out[0].length, 80);
    assert.equal(out.length, 250);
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

describe('glossaryPromptStats', () => {
  test('reports the uncapped term count, prompt length, and no truncation', () => {
    assert.deepEqual(glossaryPromptStats(['Alpha']), {
      terms: 1,
      promptChars: 'Familiar terms: Alpha.'.length,
      truncated: false,
    });
  });

  test('flattens variants and dedupes casefold', () => {
    const stats = glossaryPromptStats([
      { term: 'митап', variants: ['митинг'] },
      'Митинг',
    ]);
    assert.equal(stats.terms, 2);
    assert.equal(stats.truncated, false);
  });

  test('reports an over-limit list uncapped and truncated', () => {
    const entries = Array.from({ length: 300 }, (_, i) => `t${i}`);
    const stats = glossaryPromptStats(entries);
    assert.equal(stats.terms, 300);
    assert.equal(stats.truncated, true);
    assert.ok(stats.promptChars <= 1024);
  });

  test('reports a character-budget truncation below the 250 cap', () => {
    const entries = Array.from(
      { length: 40 },
      (_, i) => `t${String(i).padStart(2, '0')}${'x'.repeat(77)}`,
    );
    const stats = glossaryPromptStats(entries);
    assert.equal(stats.terms, 40);
    assert.equal(stats.truncated, true);
    assert.ok(stats.promptChars <= 1024);
  });

  test('empty input is zero and not truncated', () => {
    assert.deepEqual(glossaryPromptStats([]), { terms: 0, promptChars: 0, truncated: false });
  });

  test('prompt length matches the backend formula for a small list', () => {
    const stats = glossaryPromptStats(['Acme Corp', { term: 'митап', variants: ['митинг'] }]);
    assert.equal(stats.promptChars, 'Familiar terms: Acme Corp, митап, митинг.'.length);
  });
});

describe('flattenAllTerms', () => {
  test('keeps an over-limit list uncapped', () => {
    const entries = Array.from({ length: 300 }, (_, i) => `t${i}`);
    assert.equal(flattenAllTerms(entries).length, 300);
  });

  test('caps variants per entry at MAX_VARIANTS (term + 8)', () => {
    const raw = { term: 'term', variants: Array.from({ length: 12 }, (_, i) => `v${i}`) };
    assert.equal(flattenAllTerms([raw]).length, 9);
  });

  test('trims, collapses whitespace, and drops empties and duplicates', () => {
    assert.deepEqual(flattenAllTerms(['  Acme   Corp ', 'acme corp', '', null, 5]), ['Acme Corp']);
  });
});

describe('editor helpers', () => {
  const entries = ['Acme Corp', { term: 'митап', variants: ['митинг', 'mitap'] }];

  test('filterGlossaryEntries matches term and variants case-insensitively', () => {
    assert.deepEqual(filterGlossaryEntries(entries, 'acme'), ['Acme Corp']);
    assert.deepEqual(filterGlossaryEntries(entries, 'МИТИНГ'), [
      { term: 'митап', variants: ['митинг', 'mitap'] },
    ]);
    assert.deepEqual(filterGlossaryEntries(entries, ''), normalizeTemplateEntries(entries));
  });

  test('addGlossaryEntry appends and normalizes', () => {
    assert.deepEqual(addGlossaryEntry(entries, '  Новый '), [
      'Acme Corp',
      { term: 'митап', variants: ['митинг', 'mitap'] },
      'Новый',
    ]);
    assert.deepEqual(addGlossaryEntry(entries, 'acme corp'), normalizeTemplateEntries(entries));
  });

  test('setGlossaryEntry replaces the term and its variants', () => {
    assert.deepEqual(setGlossaryEntry(entries, 1, { term: 'семинар' }), [
      'Acme Corp',
      { term: 'семинар', variants: ['митинг', 'mitap'] },
    ]);
    assert.deepEqual(setGlossaryEntry(entries, 1, { variants: ['митинг'] }), [
      'Acme Corp',
      { term: 'митап', variants: ['митинг'] },
    ]);
  });

  test('an emptied term removes the entry', () => {
    assert.deepEqual(setGlossaryEntry(entries, 0, { term: '   ' }), [
      { term: 'митап', variants: ['митинг', 'mitap'] },
    ]);
  });

  test('removeGlossaryEntry drops the entry at the index', () => {
    assert.deepEqual(removeGlossaryEntry(entries, 0), [
      { term: 'митап', variants: ['митинг', 'mitap'] },
    ]);
    assert.deepEqual(removeGlossaryEntry(entries, 9), normalizeTemplateEntries(entries));
  });
});

describe('glossary auto-apply card', () => {
  test('visibility: card shows for a matching stem, hides otherwise', async () => {
    const { glossaryAutoApplyVisible } = await import('../src/lib/glossary.js');
    const card = { stem: 'meeting_1', applied: 2 };
    assert.equal(glossaryAutoApplyVisible(card, { stem: 'meeting_1', running: false }), true);
    assert.equal(glossaryAutoApplyVisible(card, { stem: 'meeting_2', running: false }), false);
    assert.equal(glossaryAutoApplyVisible(card, { stem: 'meeting_1', running: true }), false);
    assert.equal(glossaryAutoApplyVisible(null, { stem: 'meeting_1', running: false }), false);
    assert.equal(glossaryAutoApplyVisible({ stem: 'meeting_1', applied: 0 }, { stem: 'meeting_1', running: false }), false);
  });

  test('the auto_applied store resets on a new capture', async () => {
    const { glossaryAutoApplied, resetRecordingUi } = await import('../src/lib/store.js');
    glossaryAutoApplied.set({ stem: 'x', applied: 3, stats: [{ term: 'A', count: 3 }] });
    assert.equal(resetRecordingUi(), true);
    assert.equal(get(glossaryAutoApplied), null);
  });

  test('the event handler converts backend stats dict and keeps the payload stem', async () => {
    const { glossaryAutoApplied } = await import('../src/lib/store.js');
    const mod = await import('../src/lib/bridge.js');
    mod.applyEvent({ kind: 'glossary_auto_applied', payload: {
      stem: 'meeting_9', applied: 2, stats: { 'Acme Corp': 2 },
    } });
    const card = get(glossaryAutoApplied);
    assert.equal(card.stem, 'meeting_9');
    assert.equal(card.applied, 2);
    assert.deepEqual(card.stats, [{ term: 'Acme Corp', count: 2 }]);
  });
});

describe('glossary draft flow helper', () => {
  test('draftStage gates generate/save/discard decisions', async () => {
    const { draftStage, draftIsDirty } = await import('../src/lib/glossary.js');
    // No draft yet: generation is the only meaningful action.
    assert.equal(draftStage(null), 'empty');
    // A never-saved draft with content is dirty; an empty one is clean.
    assert.equal(draftStage({ entries: ['A'], saved: null }), 'dirty');
    assert.equal(draftStage({ entries: [], saved: null }), 'clean');
    // A saved-then-reverted draft is clean.
    assert.equal(draftStage({ entries: [], saved: [] }), 'clean');
    // draftIsDirty stays the underlying predicate.
    assert.equal(draftIsDirty(null), false);
  });

  test('draftStage is a pure classifier: the dialog owns the actions', async () => {
    // Draft state stays in the dialog component; the helper only classifies.
    const { draftStage } = await import('../src/lib/glossary.js');
    assert.equal(draftStage({ entries: ['X'], saved: ['X'] }), 'clean');
  });

  test('draftIsDirty compares draft entries against the last saved snapshot', async () => {
    const { draftIsDirty } = await import('../src/lib/glossary.js');
    const entries = [{ term: 'митап', variants: ['митинг'] }];
    assert.equal(draftIsDirty({ entries, saved: null }), true);
    assert.equal(draftIsDirty({ entries, saved: entries }), false);
    assert.equal(draftIsDirty({ entries, saved: [{ term: 'митап', variants: ['митинг'] }] }), false);
    // A saved bare string and a variant-free object are the same entry;
    // the draft's extra variant genuinely differs and reads as dirty.
    assert.equal(draftIsDirty({ entries: ['митап'], saved: [{ term: 'митап', variants: [] }] }), false);
    assert.equal(draftIsDirty({ entries, saved: ['митап'] }), true);
    assert.equal(draftIsDirty({ entries: ['A'], saved: ['B'] }), true);
  });
});
