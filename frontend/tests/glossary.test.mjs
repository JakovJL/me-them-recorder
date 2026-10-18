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
  glossaryBudget,
  filterGlossaryEntries,
  addGlossaryEntry,
  appendGlossaryVariants,
  setGlossaryEntry,
  removeGlossaryEntry,
  moveGlossaryEntry,
  renameGlossaryEntry,
  toggleGlossaryPrompt,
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
  test('keeps prompt:false on excluded entries and drops the flag when included', () => {
    assert.deepEqual(
      normalizeTemplateEntries([
        { term: 'митап', variants: ['митинг'], prompt: false },
        { term: 'Bare', prompt: false },
        { term: 'In', prompt: true },
        { term: 'Junk', prompt: 'no' },
        'Plain',
      ]),
      [
        { term: 'митап', variants: ['митинг'], prompt: false },
        { term: 'Bare', prompt: false },
        'In',
        'Junk',
        'Plain',
      ],
    );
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

describe('glossaryBudget', () => {
  test('mirrors the backend greedy fill with included/excluded/boundaries', () => {
    assert.deepEqual(glossaryBudget(['Alpha']), {
      terms: 1,
      promptChars: 'Familiar terms: Alpha.'.length,
      truncated: false,
      included: ['Alpha'],
      excluded: [],
      prompt: 'Familiar terms: Alpha.',
      boundaries: [['Alpha', true]],
    });
  });

  test('flattens variants and dedupes casefold', () => {
    const budget = glossaryBudget([
      { term: 'митап', variants: ['митинг'] },
      'Митинг',
    ]);
    assert.equal(budget.terms, 2);
    assert.equal(budget.truncated, false);
  });

  test('marks the overflow boundary at maxChars', () => {
    const budget = glossaryBudget(['aaaaaaaaaa', 'bbbbbbbbbb', 'cc'], [], 40);
    assert.deepEqual(budget.included, ['aaaaaaaaaa', 'bbbbbbbbbb']);
    assert.deepEqual(budget.excluded, ['cc']);
    assert.equal(budget.prompt, 'Familiar terms: aaaaaaaaaa, bbbbbbbbbb.');
    assert.deepEqual(budget.boundaries, [
      ['aaaaaaaaaa', true],
      ['bbbbbbbbbb', true],
      ['cc', false],
    ]);
  });

  test('merges extra terms after the main list', () => {
    const budget = glossaryBudget(['Alpha'], ['Beta']);
    assert.deepEqual(budget.included, ['Alpha', 'Beta']);
    assert.deepEqual(budget.boundaries, [['Alpha', true], ['Beta', true]]);
  });

  test('skips prompt-excluded entries entirely', () => {
    const budget = glossaryBudget([
      { term: 'In', variants: ['inn'] },
      { term: 'Out', variants: ['outt'], prompt: false },
      'Alpha',
    ]);
    assert.deepEqual(budget.included, ['In', 'inn', 'Alpha']);
    assert.deepEqual(budget.excluded, []);
    assert.equal(budget.terms, 3);
    assert.ok(budget.boundaries.every(([, inPrompt]) => inPrompt));
  });

  test('reports an over-limit list uncapped and truncated', () => {
    const entries = Array.from({ length: 300 }, (_, i) => `t${i}`);
    const budget = glossaryBudget(entries);
    assert.equal(budget.terms, 300);
    assert.equal(budget.truncated, true);
    assert.ok(budget.promptChars <= 1024);
    assert.equal(budget.included.length + budget.excluded.length, 300);
    assert.equal(budget.boundaries.length, 300);
  });

  test('reports a character-budget truncation below the 250 cap', () => {
    const entries = Array.from(
      { length: 40 },
      (_, i) => `t${String(i).padStart(2, '0')}${'x'.repeat(77)}`,
    );
    const budget = glossaryBudget(entries);
    assert.equal(budget.terms, 40);
    assert.equal(budget.truncated, true);
    assert.ok(budget.promptChars <= 1024);
  });

  test('empty input is zero and not truncated', () => {
    assert.deepEqual(glossaryBudget([]), {
      terms: 0,
      promptChars: 0,
      truncated: false,
      included: [],
      excluded: [],
      prompt: '',
      boundaries: [],
    });
  });

  test('prompt length matches the backend formula for a small list', () => {
    const budget = glossaryBudget(['Acme Corp', { term: 'митап', variants: ['митинг'] }]);
    assert.equal(budget.promptChars, 'Familiar terms: Acme Corp, митап, митинг.'.length);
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

  test('skips prompt-excluded entries', () => {
    assert.deepEqual(
      flattenAllTerms([
        { term: 'In', variants: ['inn'] },
        { term: 'Out', variants: ['outt'], prompt: false },
        'Alpha',
      ]),
      ['In', 'inn', 'Alpha'],
    );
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

  test('setGlossaryEntry keeps the prompt flag on an excluded entry', () => {
    const excluded = [{ term: 'B', variants: ['bee'], prompt: false }];
    assert.deepEqual(setGlossaryEntry(excluded, 0, { term: 'C' }), [
      { term: 'C', variants: ['bee'], prompt: false },
    ]);
  });
});

describe('renameGlossaryEntry', () => {
  test('a non-colliding rename keeps the row and its variants', () => {
    const result = renameGlossaryEntry([{ term: 'митап', variants: ['митинг'] }, 'Other'], 0, 'Семинар');
    assert.deepEqual(result, {
      ok: true,
      term: 'Семинар',
      entries: [{ term: 'Семинар', variants: ['митинг'] }, 'Other'],
    });
  });

  test('a colliding rename merges the entries, keeping both variant lists and the old spelling', () => {
    const entries = [
      { term: 'митап', variants: ['митинг'] },
      { term: 'Семинар', variants: ['workshop'] },
    ];
    const result = renameGlossaryEntry(entries, 0, 'семинар');
    assert.equal(result.ok, true);
    assert.equal(result.term, 'семинар');
    assert.deepEqual(result.entries, [
      { term: 'семинар', variants: ['митинг', 'митап', 'workshop'] },
    ]);
  });

  test('a merge retains the prompt exclusion from either side', () => {
    const editedExcluded = [
      { term: 'A', variants: ['a1'], prompt: false },
      { term: 'B', variants: ['b1'] },
    ];
    assert.deepEqual(renameGlossaryEntry(editedExcluded, 0, 'B').entries, [
      { term: 'B', variants: ['a1', 'A', 'b1'], prompt: false },
    ]);
    const otherExcluded = [
      { term: 'A', variants: ['a1'] },
      { term: 'B', variants: ['b1'], prompt: false },
    ];
    assert.deepEqual(renameGlossaryEntry(otherExcluded, 0, 'B').entries, [
      { term: 'B', variants: ['a1', 'A', 'b1'], prompt: false },
    ]);
  });

  test('a merge at exactly MAX_VARIANTS is accepted', () => {
    const entries = [
      { term: 'A', variants: ['v1', 'v2', 'v3', 'v4'] },
      { term: 'B', variants: ['w1', 'w2', 'w3'] },
    ];
    const result = renameGlossaryEntry(entries, 0, 'B');
    assert.equal(result.ok, true);
    assert.deepEqual(result.entries, [
      { term: 'B', variants: ['v1', 'v2', 'v3', 'v4', 'A', 'w1', 'w2', 'w3'] },
    ]);
  });

  test('a merge that would exceed MAX_VARIANTS is refused whole and mutates nothing', () => {
    const entries = [
      { term: 'A', variants: ['v1', 'v2', 'v3', 'v4'] },
      { term: 'B', variants: ['w1', 'w2', 'w3', 'w4', 'w5'] },
    ];
    const snapshot = structuredClone(entries);
    assert.deepEqual(renameGlossaryEntry(entries, 0, 'B'), {
      ok: false,
      error: 'variant-overflow',
    });
    assert.deepEqual(entries, snapshot);
  });

  test('clearing the term deletes the row and reports the empty term', () => {
    const result = renameGlossaryEntry(['Acme', 'Beta'], 0, '   ');
    assert.deepEqual(result, { ok: true, term: '', entries: ['Beta'] });
  });

  test('an out-of-range index is refused', () => {
    assert.deepEqual(renameGlossaryEntry(['Acme'], 4, 'Beta'), {
      ok: false,
      error: 'invalid-index',
    });
  });
});

describe('appendGlossaryVariants', () => {
  test('an overflow is refused whole with the remaining slot count and mutates nothing', () => {
    const entries = [{ term: 'A', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7'] }];
    const snapshot = structuredClone(entries);
    assert.deepEqual(appendGlossaryVariants(entries, 0, ['x', 'y']), {
      ok: false,
      error: 'variant-overflow',
      remaining: 1,
    });
    assert.deepEqual(entries, snapshot);
  });

  test('duplicates (existing variants, casefold copies, the term) never count as new', () => {
    const entries = [{ term: 'A', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7'] }];
    const result = appendGlossaryVariants(entries, 0, ['v1', 'x', 'X', 'A']);
    assert.equal(result.ok, true);
    assert.equal(result.added, 1);
    assert.deepEqual(result.entries, [
      { term: 'A', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7', 'x'] },
    ]);
  });

  test('an all-duplicate paste adds nothing and leaves the list unchanged', () => {
    const entries = [{ term: 'A', variants: ['v1'] }];
    const result = appendGlossaryVariants(entries, 0, ['v1', ' a ', '', 7]);
    assert.equal(result.ok, true);
    assert.equal(result.added, 0);
    assert.deepEqual(result.entries, entries);
  });

  test('an out-of-range index is refused', () => {
    assert.deepEqual(appendGlossaryVariants(['A'], 5, ['x']), {
      ok: false,
      error: 'invalid-index',
    });
  });
});

describe('prompt budget helpers', () => {
  const entries = ['A', { term: 'B', variants: ['bee'] }, 'C'];

  test('moveGlossaryEntry reorders entries and keeps the shape', () => {
    assert.deepEqual(moveGlossaryEntry(entries, 2, 0), [
      'C',
      'A',
      { term: 'B', variants: ['bee'] },
    ]);
  });

  test('moveGlossaryEntry carries the excluded flag with the entry', () => {
    const flagged = ['A', { term: 'B', prompt: false }];
    assert.deepEqual(moveGlossaryEntry(flagged, 0, 1), [
      { term: 'B', prompt: false },
      'A',
    ]);
  });

  test('moveGlossaryEntry ignores out-of-range and no-op moves', () => {
    assert.deepEqual(moveGlossaryEntry(entries, 0, 9), entries);
    assert.deepEqual(moveGlossaryEntry(entries, -1, 0), entries);
    assert.deepEqual(moveGlossaryEntry(entries, 1, 1), entries);
    assert.deepEqual(moveGlossaryEntry(entries, 0.5, 1), entries);
  });

  test('toggleGlossaryPrompt excludes an entry', () => {
    assert.deepEqual(toggleGlossaryPrompt(entries, 0), [
      { term: 'A', prompt: false },
      { term: 'B', variants: ['bee'] },
      'C',
    ]);
    assert.deepEqual(toggleGlossaryPrompt(entries, 1), [
      'A',
      { term: 'B', variants: ['bee'], prompt: false },
      'C',
    ]);
  });

  test('toggleGlossaryPrompt re-enables and collapses back to the compact shape', () => {
    const excluded = toggleGlossaryPrompt(entries, 0);
    assert.deepEqual(toggleGlossaryPrompt(excluded, 0), entries);
    const excludedVariant = toggleGlossaryPrompt(entries, 1);
    assert.deepEqual(toggleGlossaryPrompt(excludedVariant, 1), entries);
  });

  test('toggleGlossaryPrompt ignores out-of-range indexes', () => {
    assert.deepEqual(toggleGlossaryPrompt(entries, 9), entries);
    assert.deepEqual(toggleGlossaryPrompt(entries, -1), entries);
  });

  test('entryOutOfBudget marks entries whose terms all miss the budget', async () => {
    const { entryOutOfBudget } = await import('../src/lib/glossary.js');
    const included = new Set(['in', 'inn', 'alpha']);
    assert.equal(entryOutOfBudget({ term: 'In', variants: ['inn'] }, included), false);
    assert.equal(entryOutOfBudget('Alpha', included), false);
    assert.equal(entryOutOfBudget({ term: 'Out', variants: ['outt'] }, included), true);
    // A partially included entry (term in, one variant out) is not out.
    assert.equal(entryOutOfBudget({ term: 'In', variants: ['inn', 'missing'] }, included), false);
    // Without budget info nothing is marked out.
    assert.equal(entryOutOfBudget({ term: 'Out' }, null), false);
    assert.equal(entryOutOfBudget({ term: 'Out' }, new Set()), false);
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

  test('draftIsDirty sees a prompt-flag toggle across the string/object forms', async () => {
    const { draftIsDirty } = await import('../src/lib/glossary.js');
    // A variant-less entry toggled to excluded becomes an object; against a
    // saved plain string the flag change alone must read as dirty.
    assert.equal(draftIsDirty({ entries: [{ term: 'A', prompt: false }], saved: ['A'] }), true);
    assert.equal(draftIsDirty({ entries: ['A'], saved: [{ term: 'A', prompt: false }] }), true);
    assert.equal(draftIsDirty({ entries: ['A'], saved: ['A'] }), false);
  });
});
