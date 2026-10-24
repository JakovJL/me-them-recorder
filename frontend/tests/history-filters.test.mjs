import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();

const {
  historyQuery, historyDate, historyFlags, historyPerson, historyHits,
  filterHistory, historyPeople, historyFlagCounts, historyTotals,
  hasActiveHistoryFilters, resetHistoryFilters, startHistorySearch,
  SEARCH_MIN_CHARS,
} = await import('../src/lib/history-filters.js');

const EMPTY_STATE = {
  query: '',
  date: null,
  flags: { summary: false, qa: false, drafts: false },
  person: '',
};

const fold = (text) => String(text || '').toLowerCase();
const haystack = (meeting) => fold(meeting.text);
const options = { haystack, fold, hits: new Map() };

let stopSearch = null;

function meeting(overrides = {}) {
  return {
    stem: 'm',
    day: '2026-10-01',
    saved_at: '2026-10-01T09:00:00',
    has_analysis: false,
    has_qa: false,
    draft: false,
    participants: [],
    duration: 0,
    text: '',
    ...overrides,
  };
}

function stemsOf(meetings, state, extra = {}) {
  return filterHistory(meetings, { ...EMPTY_STATE, ...state }, { ...options, ...extra })
    .map((entry) => entry.stem);
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

beforeEach(() => {
  resetHistoryFilters();
});

afterEach(() => {
  if (stopSearch) {
    stopSearch();
    stopSearch = null;
  }
  resetHistoryFilters();
});

describe('filterHistory', () => {
  const meetings = [
    meeting({
      stem: 'a', day: '2026-10-01', has_analysis: true, has_qa: true,
      participants: ['Ana'], text: 'Quarterly planning',
    }),
    meeting({
      stem: 'b', day: undefined, saved_at: '2026-10-02T18:00:00', draft: true,
      participants: ['Bob'], text: 'Design review',
    }),
    meeting({
      stem: 'c', day: undefined, saved_at: '2026-10-03T08:00:00',
      participants: ['Ana', 'Bob'], text: 'Budget',
    }),
  ];

  test('keeps only the selected calendar day, falling back to saved_at', () => {
    assert.deepEqual(stemsOf(meetings, { date: '2026-10-02' }), ['b']);
    assert.deepEqual(stemsOf(meetings, { date: '2026-10-03' }), ['c']);
    assert.deepEqual(stemsOf(meetings, { date: '2026-10-09' }), []);
  });

  test('filters meetings that carry a summary', () => {
    assert.deepEqual(stemsOf(meetings, { flags: { ...EMPTY_STATE.flags, summary: true } }), ['a']);
  });

  test('filters meetings that carry saved questions', () => {
    assert.deepEqual(stemsOf(meetings, { flags: { ...EMPTY_STATE.flags, qa: true } }), ['a']);
  });

  test('filters draft meetings', () => {
    assert.deepEqual(stemsOf(meetings, { flags: { ...EMPTY_STATE.flags, drafts: true } }), ['b']);
  });

  test('filters by participant name', () => {
    assert.deepEqual(stemsOf(meetings, { person: 'Bob' }), ['b', 'c']);
    assert.deepEqual(stemsOf(meetings, { person: 'Ana' }), ['a', 'c']);
    assert.deepEqual(stemsOf(meetings, { person: 'Nobody' }), []);
  });

  test('matches the query against the folded row text', () => {
    // The query is folded the same way as the row haystack, so case differs
    // only in the input the user typed.
    assert.deepEqual(stemsOf(meetings, { query: 'PLANNING' }), ['a']);
    assert.deepEqual(stemsOf(meetings, { query: '  design  ' }), ['b']);
  });

  test('matches a backend transcript hit by stem', () => {
    const hits = new Map([['c', { count: 2, start: 12 }]]);
    assert.deepEqual(stemsOf(meetings, { query: 'roadmap' }, { hits }), ['c']);
    assert.deepEqual(stemsOf(meetings, { query: 'roadmap' }, { hits: new Map() }), []);
  });

  test('ANDs several active filters together', () => {
    const state = {
      query: 'plan',
      date: '2026-10-01',
      flags: { ...EMPTY_STATE.flags, summary: true },
      person: 'Ana',
    };
    assert.deepEqual(stemsOf(meetings, state), ['a']);
    assert.deepEqual(stemsOf(meetings, { ...state, person: 'Bob' }), []);
    assert.deepEqual(stemsOf(meetings, { date: '2026-10-02', flags: { ...EMPTY_STATE.flags, summary: true } }), []);
  });

  test('an empty or whitespace query passes every meeting', () => {
    assert.deepEqual(stemsOf(meetings, { query: '' }), ['a', 'b', 'c']);
    assert.deepEqual(stemsOf(meetings, { query: '   ' }), ['a', 'b', 'c']);
    assert.deepEqual(filterHistory(meetings, EMPTY_STATE, options).map((entry) => entry.stem), ['a', 'b', 'c']);
  });

  test('no meetings and no state are handled defensively', () => {
    assert.deepEqual(filterHistory([], EMPTY_STATE, options), []);
    assert.deepEqual(filterHistory(undefined, EMPTY_STATE, options), []);
  });
});

describe('historyPeople', () => {
  test('counts each meeting once even when a name repeats', () => {
    const meetings = [
      meeting({ participants: ['Ana', 'Bob', 'Ana'] }),
      meeting({ participants: ['Ana'] }),
    ];
    assert.deepEqual(historyPeople(meetings), [
      { key: 'ana', name: 'Ana', count: 2 },
      { key: 'bob', name: 'Bob', count: 1 },
    ]);
  });

  test('sorts by count first and by name for ties', () => {
    const meetings = [
      meeting({ participants: ['Zoe'] }),
      meeting({ participants: ['Ana', 'Bob'] }),
      meeting({ participants: ['Mia'] }),
    ];
    assert.deepEqual(historyPeople(meetings), [
      { key: 'ana', name: 'Ana', count: 1 },
      { key: 'bob', name: 'Bob', count: 1 },
      { key: 'mia', name: 'Mia', count: 1 },
      { key: 'zoe', name: 'Zoe', count: 1 },
    ]);
  });

  test('honours the limit and tolerates missing participants', () => {
    const meetings = [
      meeting({ participants: ['Ana'] }),
      meeting({ participants: ['Bob'] }),
      meeting({ participants: ['Mia'] }),
      meeting(),
    ];
    assert.deepEqual(historyPeople(meetings, 2), [
      { key: 'ana', name: 'Ana', count: 1 },
      { key: 'bob', name: 'Bob', count: 1 },
    ]);
    assert.deepEqual(historyPeople(undefined), []);
  });

  test('one person across spellings that differ only in case or spacing', () => {
    const meetings = [
      meeting({ participants: ['андрей'] }),
      meeting({ participants: ['Андрей'] }),
      meeting({ participants: ['  алексей '] }),
    ];
    assert.deepEqual(historyPeople(meetings), [
      { key: 'андрей', name: 'Андрей', count: 2 },
      { key: 'алексей', name: 'Алексей', count: 1 },
    ]);
  });

  test('the person filter matches every spelling of the chosen name', () => {
    const meetings = [
      meeting({ stem: 'a', participants: ['андрей'] }),
      meeting({ stem: 'b', participants: ['Андрей'] }),
      meeting({ stem: 'c', participants: ['Bob'] }),
    ];
    const state = { ...EMPTY_STATE, person: 'Андрей' };
    assert.deepEqual(filterHistory(meetings, state, options).map((m) => m.stem), ['a', 'b']);
  });
});

describe('archive counters', () => {
  test('historyFlagCounts counts summary, questions, and drafts', () => {
    const meetings = [
      meeting({ has_analysis: true }),
      meeting({ has_analysis: true, has_qa: true }),
      meeting({ draft: true }),
      meeting(),
    ];
    assert.deepEqual(historyFlagCounts(meetings), { summary: 2, qa: 1, drafts: 1 });
    assert.deepEqual(historyFlagCounts(undefined), { summary: 0, qa: 0, drafts: 0 });
  });

  test('historyTotals sums duration and treats missing values as zero', () => {
    const meetings = [
      meeting({ duration: 60 }),
      meeting({ duration: 30.5 }),
      meeting({ duration: null }),
      meeting(),
    ];
    assert.deepEqual(historyTotals(meetings), { count: 4, seconds: 90.5 });
    assert.deepEqual(historyTotals(undefined), { count: 0, seconds: 0 });
  });
});

describe('filter state', () => {
  test('hasActiveHistoryFilters reports every active dimension', () => {
    assert.equal(hasActiveHistoryFilters(EMPTY_STATE), false);
    assert.equal(hasActiveHistoryFilters({ ...EMPTY_STATE, query: '   ' }), false);
    assert.equal(hasActiveHistoryFilters({ ...EMPTY_STATE, query: 'anna' }), true);
    assert.equal(hasActiveHistoryFilters({ ...EMPTY_STATE, date: '2026-10-01' }), true);
    assert.equal(hasActiveHistoryFilters({ ...EMPTY_STATE, person: 'Ana' }), true);
    for (const flag of ['summary', 'qa', 'drafts']) {
      const state = { ...EMPTY_STATE, flags: { ...EMPTY_STATE.flags, [flag]: true } };
      assert.equal(hasActiveHistoryFilters(state), true, `${flag} must count as active`);
    }
  });

  test('resetHistoryFilters restores every store to its default', () => {
    historyQuery.set('anna');
    historyDate.set('2026-10-01');
    historyFlags.set({ summary: true, qa: true, drafts: true });
    historyPerson.set('Bob');
    historyHits.set({ query: 'anna', byStem: new Map([['m1', { count: 1 }]]) });

    resetHistoryFilters();

    assert.equal(get(historyQuery), '');
    assert.equal(get(historyDate), null);
    assert.deepEqual(get(historyFlags), { summary: false, qa: false, drafts: false });
    assert.equal(get(historyPerson), '');
    const hits = get(historyHits);
    assert.equal(hits.query, '');
    assert.ok(hits.byStem instanceof Map);
    assert.equal(hits.byStem.size, 0);
  });
});

describe('startHistorySearch', () => {
  test(`a query shorter than ${SEARCH_MIN_CHARS} characters clears hits without calling the bridge`, async () => {
    const calls = [];
    api.search_meetings = async (query) => {
      calls.push(query);
      return { ok: true, results: [] };
    };

    stopSearch = startHistorySearch(0);
    historyHits.set({ query: 'old', byStem: new Map([['m1', { count: 1 }]]) });
    historyQuery.set('a');
    await sleep(10);

    assert.deepEqual(calls, []);
    assert.equal(get(historyHits).query, '');
    assert.equal(get(historyHits).byStem.size, 0);
  });

  test('a query of at least two characters calls the bridge once and indexes hits by stem', async () => {
    const calls = [];
    api.search_meetings = async (query) => {
      calls.push(query);
      return {
        ok: true,
        results: [{ stem: 'm1', count: 2, start: 4 }, { stem: 'm2', count: 1 }],
      };
    };

    stopSearch = startHistorySearch(0);
    historyQuery.set('anna');
    await sleep(10);

    assert.deepEqual(calls, ['anna']);
    const hits = get(historyHits);
    assert.equal(hits.query, 'anna');
    assert.deepEqual([...hits.byStem.keys()], ['m1', 'm2']);
    assert.equal(hits.byStem.get('m1').count, 2);
  });

  test('a reply for an outdated query is ignored', async () => {
    const calls = [];
    let resolveStale;
    api.search_meetings = (query) => {
      calls.push(query);
      if (query === 'alpha') {
        return new Promise((resolve) => {
          resolveStale = resolve;
        });
      }
      // The newer query stays pending: only the stale reply is resolved.
      return new Promise(() => {});
    };

    stopSearch = startHistorySearch(0);
    historyQuery.set('alpha');
    await sleep(10);
    assert.deepEqual(calls, ['alpha']);

    historyQuery.set('alphabet');
    await sleep(10);
    assert.deepEqual(calls, ['alpha', 'alphabet']);

    resolveStale({ ok: true, results: [{ stem: 'stale', count: 7 }] });
    await sleep(10);

    assert.equal(get(historyHits).query, '');
    assert.equal(get(historyHits).byStem.has('stale'), false);
  });
});
