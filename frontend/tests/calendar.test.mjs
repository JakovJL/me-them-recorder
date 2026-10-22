import { test, describe, before } from 'node:test';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import assert from 'node:assert/strict';
import {
  dateLabel, dayHeat, dayKey, intlLocale, meetingDay, meetingInPeriod,
  meetingRecencyBucket, meetingRecencyGroups, meetingsByDay,
  monthGrid, monthLabel, monthWeeks, periodStartKey, shiftMonth, weekdayLabels,
  watchTodayKey,
} from '../src/lib/calendar.js';
import { formatDateTime, localeLower } from '../src/lib/format.js';
import { translatePlural } from '../src/lib/i18n/index.js';

const keyOf = (year, month, day) =>
  `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;

describe('dayKey', () => {
  test('formats a naive datetime string into a local YYYY-MM-DD day', () => {
    assert.equal(dayKey('2026-08-08T23:59:59'), '2026-08-08');
    assert.equal(dayKey('2026-01-02T00:00:00'), '2026-01-02');
    assert.equal(dayKey('2026-12-31T10:00:00'), '2026-12-31');
  });
  test('pads single-digit months and days', () => {
    assert.equal(dayKey('2026-03-05T10:00:00'), '2026-03-05');
  });
  test('accepts Date objects (local time)', () => {
    assert.equal(dayKey(new Date(2026, 7, 8, 12, 0)), '2026-08-08');
    assert.equal(dayKey(new Date(2026, 0, 2, 23, 59)), '2026-01-02');
  });
  test('returns null for missing or invalid input', () => {
    assert.equal(dayKey(null), null);
    assert.equal(dayKey(undefined), null);
    assert.equal(dayKey(''), null);
    assert.equal(dayKey('not-a-date'), null);
  });
});

describe('meetingDay', () => {
  test('prefers the backend-provided day field', () => {
    // saved_at parses to a different local day in negative-offset timezones;
    // the server-side day field wins and stays stable everywhere.
    assert.equal(meetingDay({ day: '2026-07-17', saved_at: '2026-07-17T00:30:00+00:00' }), '2026-07-17');
  });
  test('falls back to parsing saved_at when day is missing', () => {
    assert.equal(meetingDay({ saved_at: '2026-08-08T09:00:00' }), '2026-08-08');
  });
  test('returns null for records without usable date info', () => {
    assert.equal(meetingDay(null), null);
    assert.equal(meetingDay({}), null);
    assert.equal(meetingDay({ day: '', saved_at: 'garbage' }), null);
  });
});

describe('meetingsByDay', () => {
  test('counts meetings per local day', () => {
    const meetings = [
      { saved_at: '2026-08-08T09:00:00' },
      { saved_at: '2026-08-08T15:30:00' },
      { saved_at: '2026-08-09T09:00:00' },
      { saved_at: 'garbage' },
      null,
    ];
    assert.deepEqual(meetingsByDay(meetings), { '2026-08-08': 2, '2026-08-09': 1 });
  });
  test('uses the day field when present, regardless of saved_at timezone', () => {
    const meetings = [
      { day: '2026-07-17', saved_at: '2026-07-17T00:30:00+00:00' },
      { day: '2026-07-17', saved_at: '2026-07-17T23:30:00+00:00' },
      { day: '2026-07-16', saved_at: '2026-07-16T12:10:00+00:00' },
    ];
    assert.deepEqual(meetingsByDay(meetings), { '2026-07-16': 1, '2026-07-17': 2 });
  });
  test('ignores entries without a usable saved_at', () => {
    assert.deepEqual(meetingsByDay([{}, { saved_at: '' }, null]), {});
  });
  test('returns an empty map for empty input', () => {
    assert.deepEqual(meetingsByDay([]), {});
    assert.deepEqual(meetingsByDay(undefined), {});
  });
});

describe('history period filter', () => {
  const now = new Date(2026, 7, 8, 12, 0); // local noon, Aug 8 2026

  test('periodStartKey returns rolling inclusive windows', () => {
    assert.equal(periodStartKey('all', now), null);
    assert.equal(periodStartKey('week', now), '2026-08-02');    // last 7 days incl. today
    assert.equal(periodStartKey('month', now), '2026-07-10');   // last 30 days
    assert.equal(periodStartKey('quarter', now), '2026-05-11'); // last 90 days
  });

  test('periodStartKey treats unknown periods as unbounded', () => {
    assert.equal(periodStartKey('', now), null);
    assert.equal(periodStartKey('bogus', now), null);
  });

  test('meetingInPeriod includes the boundary day and excludes the day before', () => {
    assert.equal(meetingInPeriod({ day: '2026-08-02' }, 'week', now), true);
    assert.equal(meetingInPeriod({ day: '2026-08-01' }, 'week', now), false);
    assert.equal(meetingInPeriod({ day: '2026-08-08' }, 'week', now), true);
  });

  test('meetingInPeriod lets "all" pass meetings without a usable date', () => {
    assert.equal(meetingInPeriod({}, 'all', now), true);
    assert.equal(meetingInPeriod({ saved_at: 'garbage' }, 'all', now), true);
  });

  test('meetingInPeriod excludes undated meetings from an active period', () => {
    assert.equal(meetingInPeriod({}, 'week', now), false);
    assert.equal(meetingInPeriod({ saved_at: 'garbage' }, 'week', now), false);
    assert.equal(meetingInPeriod(null, 'month', now), false);
  });

  test('meetingInPeriod prefers the backend day field over saved_at', () => {
    assert.equal(
      meetingInPeriod({ day: '2026-08-08', saved_at: '2025-01-01T00:00:00' }, 'week', now),
      true,
    );
    assert.equal(
      meetingInPeriod({ day: '2025-01-01', saved_at: '2026-08-08T00:00:00' }, 'week', now),
      false,
    );
  });

  test('month and quarter windows are wider than week', () => {
    assert.equal(meetingInPeriod({ day: '2026-07-20' }, 'week', now), false);
    assert.equal(meetingInPeriod({ day: '2026-07-20' }, 'month', now), true);
    assert.equal(meetingInPeriod({ day: '2026-06-01' }, 'month', now), false);
    assert.equal(meetingInPeriod({ day: '2026-06-01' }, 'quarter', now), true);
    assert.equal(meetingInPeriod({ day: '2026-05-10' }, 'quarter', now), false);
  });
});

describe('meeting recency groups', () => {
  // 2026-09-19 is a Saturday, so the Monday-start week begins on the 14th.
  const now = new Date(2026, 8, 19, 12, 0, 0);
  const meetingOn = (day) => ({ day, saved_at: `${day}T12:00:00` });

  test('buckets days into today, yesterday, week, month, earlier', () => {
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-19'), now), 'today');
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-18'), now), 'yesterday');
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-15'), now), 'week');
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-13'), now), 'month');
    assert.equal(meetingRecencyBucket(meetingOn('2026-08-31'), now), 'earlier');
  });

  test('on a Monday, yesterday still claims Sunday and last-week Fridays fall to the month', () => {
    const monday = new Date(2026, 8, 21, 12, 0, 0);
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-20'), monday), 'yesterday');
    assert.equal(meetingRecencyBucket(meetingOn('2026-09-18'), monday), 'month');
  });

  test('groups the list newest-first and skips empty buckets', () => {
    const meetings = [meetingOn('2026-08-20'), meetingOn('2026-09-19'), meetingOn('2026-09-16')];
    const groups = meetingRecencyGroups(meetings, now);
    assert.deepEqual(groups.map((g) => g.key), ['today', 'week', 'earlier']);
    assert.deepEqual(groups.map((g) => g.labelKey), [
      'history.groupToday', 'history.groupThisWeek', 'history.groupEarlier',
    ]);
    assert.equal(groups[0].items.length, 1);
  });

  test('undated records land in the earlier group', () => {
    const groups = meetingRecencyGroups([{}], now);
    assert.deepEqual(groups.map((g) => g.key), ['earlier']);
  });
});

describe('monthGrid', () => {
  test('August 2026 starts on Saturday (Monday-start weeks)', () => {
    const grid = monthGrid(2026, 7);
    // 2026-08-01 is a Saturday; Monday-start ⇒ 5 leading blank cells.
    assert.equal(grid.length % 7, 0);
    const firstDay = grid.find((cell) => cell.inMonth);
    assert.equal(firstDay.day, 1);
    assert.equal(grid.indexOf(firstDay), 5);
    assert.equal(grid.filter((cell) => cell.inMonth).length, 31);
  });
  test('cells carry correct day keys and blank cells have null keys', () => {
    const grid = monthGrid(2026, 7);
    for (const cell of grid) {
      if (cell.inMonth) {
        assert.equal(cell.key, keyOf(2026, 7, cell.day));
      } else {
        assert.equal(cell.day, null);
        assert.equal(cell.key, null);
      }
    }
  });
  test('a month starting on Monday has no leading blanks', () => {
    // 2026-06-01 is a Monday.
    const grid = monthGrid(2026, 5);
    assert.equal(grid[0].day, 1);
    assert.equal(grid[0].inMonth, true);
  });
  test('always yields whole weeks', () => {
    for (const [year, month] of [[2026, 0], [2026, 1], [2024, 1], [2025, 10]]) {
      assert.equal(monthGrid(year, month).length % 7, 0);
    }
  });
});

describe('shiftMonth', () => {
  test('moves forward and backward within a year', () => {
    assert.deepEqual(shiftMonth(2026, 7, 1), { year: 2026, month: 8 });
    assert.deepEqual(shiftMonth(2026, 7, -1), { year: 2026, month: 6 });
  });
  test('crosses year boundaries', () => {
    assert.deepEqual(shiftMonth(2026, 0, -1), { year: 2025, month: 11 });
    assert.deepEqual(shiftMonth(2026, 11, 1), { year: 2027, month: 0 });
    assert.deepEqual(shiftMonth(2026, 0, 14), { year: 2027, month: 2 });
  });
});

describe('dayHeat', () => {
  test('uses fixed, month-independent buckets', () => {
    assert.equal(dayHeat(0), 0);
    assert.equal(dayHeat(-3), 0);
    assert.equal(dayHeat(1), 1);
    assert.equal(dayHeat(2), 2);
    assert.equal(dayHeat(3), 2);
    assert.equal(dayHeat(4), 3);
    assert.equal(dayHeat(5), 3);
    assert.equal(dayHeat(6), 4);
    assert.equal(dayHeat(99), 4);
  });
});

describe('labels', () => {
  test('intlLocale maps every UI language to its Intl locale', () => {
    assert.equal(intlLocale('en'), 'en-US');
    assert.equal(intlLocale('ru'), 'ru-RU');
    assert.equal(intlLocale('uk'), 'uk-UA');
    assert.equal(intlLocale('pl'), 'pl-PL');
    assert.equal(intlLocale('xx'), 'en-US');
  });
  test('dateLabel renders a readable date for en and ru', () => {
    assert.match(dateLabel('2026-08-08', 'en'), /August 8/);
    assert.match(dateLabel('2026-08-08', 'ru'), /8 августа/);
  });
  test('dateLabel is localized beyond en/ru (uk shows a Ukrainian month)', () => {
    assert.match(dateLabel('2026-08-08', 'uk'), /серпня/);
  });
  test('dateLabel renders CJK dates in the interface script (zh/ja)', () => {
    assert.equal(dateLabel('2026-08-08', 'zh'), '2026年8月8日星期六');
    assert.equal(dateLabel('2026-08-08', 'ja'), '2026年8月8日土曜日');
  });
  test('formatDateTime uses the interface language, not an English fallback', () => {
    assert.match(formatDateTime('2026-08-08T10:30:00', 'en'), /August 8/);
    assert.match(formatDateTime('2026-08-08T10:30:00', 'uk'), /серпня/);
    assert.match(formatDateTime('2026-08-08T10:30:00', 'de'), /August/);
  });
  test('dateLabel returns empty for a bad key', () => {
    assert.equal(dateLabel('', 'en'), '');
    assert.equal(dateLabel('2026-13-40', 'en'), '');
  });
  test('monthLabel renders month and year', () => {
    assert.match(monthLabel(2026, 7, 'en'), /August 2026/);
  });
  test('monthLabel is localized for CJK and non-English locales', () => {
    assert.equal(monthLabel(2026, 7, 'zh'), '2026年8月');
    assert.equal(monthLabel(2026, 7, 'ja'), '2026年8月');
    assert.match(monthLabel(2026, 7, 'ru'), /август 2026/);
  });
  test('weekdayLabels returns 7 short labels when narrow initials collide (en)', () => {
    const labels = weekdayLabels('en');
    assert.equal(labels.length, 7);
    // en narrow initials duplicate T and S, so the header falls back to short.
    assert.deepEqual(labels, ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']);
  });
  test('weekdayLabels stays Monday-first and localized for CJK locales', () => {
    assert.deepEqual(weekdayLabels('zh'), ['一', '二', '三', '四', '五', '六', '日']);
    assert.deepEqual(weekdayLabels('ja'), ['月', '火', '水', '木', '金', '土', '日']);
  });
  test('weekdayLabels falls back to short forms where narrow initials collide', () => {
    // ru narrow (п в с ч п с в) repeats three letters; short forms disambiguate.
    assert.deepEqual(weekdayLabels('ru'), ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']);
    assert.deepEqual(weekdayLabels('pl'), ['pon.', 'wt.', 'śr.', 'czw.', 'pt.', 'sob.', 'niedz.']);
  });
});

describe('date/time formatter cache', () => {
  const locales = {
    en: 'en-US', ru: 'ru-RU', de: 'de-DE', es: 'es-ES', fr: 'fr-FR',
    pt: 'pt-BR', zh: 'zh-CN', ja: 'ja-JP', ko: 'ko-KR', tr: 'tr-TR',
    it: 'it-IT', pl: 'pl-PL', uk: 'uk-UA', id: 'id-ID', vi: 'vi-VN',
  };
  const options = {
    day: 'numeric', month: 'long', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  };

  test('matches uncached Intl output exactly for all 15 locales and fallback', () => {
    for (const [language, resolved] of [...Object.entries(locales), ['unknown', 'en-US'], [undefined, 'en-US']]) {
      for (const value of ['2026-08-08T10:30:00', '2026-01-02T23:59:00Z', new Date(2024, 1, 29, 0, 5), 1]) {
        assert.equal(formatDateTime(value, language), new Intl.DateTimeFormat(resolved, options).format(new Date(value)));
      }
    }
  });

  test('returns empty for missing and invalid dates without constructing a formatter', async (context) => {
    const fresh = await import('../src/lib/format.js?invalid-date-cache');
    const Original = Intl.DateTimeFormat;
    let constructions = 0;
    context.mock.method(Intl, 'DateTimeFormat', function (...args) {
      constructions += 1;
      return new Original(...args);
    });
    for (const value of [null, undefined, '', false, 0, NaN, Infinity, 'not-a-date', new Date(NaN)]) {
      assert.equal(fresh.formatDateTime(value, 'en'), '');
    }
    assert.equal(constructions, 0);
  });

  test('constructs once per resolved supported locale and shares English fallback', async (context) => {
    const fresh = await import('../src/lib/format.js?construction-reuse');
    const Original = Intl.DateTimeFormat;
    const constructions = [];
    context.mock.method(Intl, 'DateTimeFormat', function (...args) {
      constructions.push(args[0]);
      return new Original(...args);
    });
    for (let pass = 0; pass < 3; pass += 1) {
      for (const language of [...Object.keys(locales), 'unknown', 'another-unknown', undefined, null, '']) {
        fresh.formatDateTime('2026-08-08T10:30:00', language);
      }
    }
    assert.deepEqual(constructions, Object.values(locales));
  });
});

describe('mounted history search', () => {
  let HistoryView;
  let meetings;
  let locale;
  let rows;

  before(async () => {
    const dom = setupJsdom();
    dom.window.pywebview = { api: { list_meetings: async () => ({ ok: true, meetings: rows }) } };
    ({ meetings } = await import('../src/lib/store.js'));
    ({ locale } = await import('../src/lib/i18n.svelte.js'));
    ({ HistoryView } = await loadComponents([
      'components/HistoryView.svelte', 'components/MeetingsCalendar.svelte', 'components/BackgroundJobs.svelte',
      'components/Expandable.svelte', 'components/EmptyState.svelte',
      'components/ConfirmDialog.svelte', 'components/Dialog.svelte',
    ]));
  });

  async function openHistory(data, language = 'en') {
    rows = data;
    meetings.set(data);
    locale.set(language);
    const instance = mount(HistoryView, { target: document.body });
    await tick();
    await tick();
    return instance;
  }

  async function searchFor(value) {
    const input = document.querySelector('.toolbar input');
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    // Two ticks: a missed search widens the period from inside the reactive
    // flush, and that second invalidation lands on the next tick.
    await tick();
    await tick();
  }

  const titles = () => [...document.querySelectorAll('.meeting-copy strong')].map((node) => node.textContent);

  test('keeps every searchable field, joined substring matching, default lowercase and empty queries', async () => {
    const instance = await openHistory([
      {
        stem: 'unique-stem', title: 'İSTANBUL Planning', excerpt: 'Résumé BRIDGE',
        saved_at: '2026-08-08T10:30:00', speakers: ['Alice', 'БОРИС'],
        transcription: { engine: 'nemotron', model_id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M' },
      },
      { stem: 'legacy', title: 'Legacy', saved_at: 'invalid' },
    ], 'tr');
    try {
      // The week is the mount default; search mechanics are asserted over
      // the full list, so restore the unbounded window first.
      document.querySelectorAll('.period-seg button')[0].click();
      await tick();
      // Queries fold through the same localeLower the view uses (tr): the
      // dotted-İ title matches a plain "istanbul", and mixed-case queries
      // fold per tr rules (no ASCII I in these terms — tr folds I→ı).
      for (const query of ['Unique-Stem', 'Planning', 'RÉSUMÉ', '2026-08-08T10:30', 'Ağustos', 'Nemotron', 'Q4', 'alice', 'борис', 'alice борис', 'unique-stem İSTANBUL', 'istanbul', 'İSTANBUL']) {
        await searchFor(`  ${query}  `);
        assert.deepEqual(titles(), ['İSTANBUL Planning'], query);
      }
      await searchFor('invalid');
      assert.deepEqual(titles(), ['Legacy']);
      await searchFor('missing');
      assert.deepEqual(titles(), []);
      await searchFor('  ');
      assert.deepEqual(titles(), ['İSTANBUL Planning', 'Legacy']);
    } finally {
      await unmount(instance);
    }
  });

  test('rebuilds search data for locale switches, replacement, same-array updates and removal', async () => {
    const data = [{ stem: 'first', title: 'Original', saved_at: '2026-08-08T10:30:00', speakers: ['Alice'] }];
    const instance = await openHistory(data);
    try {
      document.querySelectorAll('.period-seg button')[0].click();
      await tick();
      await searchFor('août');
      assert.deepEqual(titles(), []);
      locale.set('fr');
      await tick();
      assert.deepEqual(titles(), ['Original']);
      locale.set('en');
      await tick();
      assert.deepEqual(titles(), []);
      await searchFor('renamed');
      meetings.update((list) => {
        list[0].title = 'Renamed';
        return list;
      });
      await tick();
      assert.deepEqual(titles(), ['Renamed']);
      await searchFor('Alice');
      // The backend pushes a rebuilt history on every save/delete/import
      // (the `meeting_history` event lands as a plain store replacement);
      // the old refresh button is gone, so drive the same store path.
      meetings.set([{ stem: 'first', title: 'Replacement', speakers: ['Bob'], saved_at: 'invalid' }]);
      await tick();
      await tick();
      assert.deepEqual(titles(), []);
      await searchFor('Bob');
      assert.deepEqual(titles(), ['Replacement']);
      meetings.set([]);
      await tick();
      assert.deepEqual(titles(), []);
    } finally {
      await unmount(instance);
    }
  });

  test('precomputes haystacks on meetings and locale changes, never on query or period changes', async () => {
    let speakerReads = 0;
    const data = [{
      stem: 'cached', title: 'Cached', saved_at: '2026-08-08T10:30:00',
      get speakers() { speakerReads += 1; return ['Alice']; },
    }];
    const instance = await openHistory(data);
    try {
      assert.ok(speakerReads > 0, 'haystack must be ready before the first query');
      const initialReads = speakerReads;
      for (const query of ['Alice', 'missing', 'Cached', '']) await searchFor(query);
      document.querySelectorAll('.period-seg button')[1].click();
      await tick();
      document.querySelectorAll('.period-seg button')[0].click();
      await tick();
      assert.equal(speakerReads, initialReads, 'typing and period changes reuse haystacks');
      locale.set('fr');
      await tick();
      assert.equal(speakerReads, initialReads + 1);
      meetings.set(data);
      await tick();
      assert.equal(speakerReads, initialReads + 2);
    } finally {
      await unmount(instance);
    }
  });

  test('composes search, rolling period and selected calendar day as AND', async () => {
    const now = new Date();
    const today = keyOf(now.getFullYear(), now.getMonth(), now.getDate());
    const other = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
    const yesterday = keyOf(other.getFullYear(), other.getMonth(), other.getDate());
    const instance = await openHistory([
      { stem: 'today', title: 'Today match', day: today },
      { stem: 'other', title: 'Other match', day: yesterday },
      { stem: 'excluded', title: 'Unrelated', day: today },
      { stem: 'old', title: 'Old match', day: '2000-01-01' },
      { stem: 'undated', title: 'Undated match' },
    ]);
    try {
      // The view opens on the rolling week by default: today's and
      // yesterday's meetings are listed before any search or period click.
      assert.deepEqual(titles(), ['Today match', 'Unrelated', 'Other match']);
      await searchFor('match');
      // «Old match» sits outside the week; a search that would truncate
      // widens the window to «Всё» first, so results stay complete.
      assert.deepEqual(titles(), ['Today match', 'Other match', 'Old match', 'Undated match']);
      document.querySelectorAll('.period-seg button')[1].click();
      await tick();
      assert.deepEqual(titles(), ['Today match', 'Other match']);
      document.querySelector('.calendar-toggle').click();
      await tick();
      document.querySelector('.day.today').click();
      await tick();
      assert.deepEqual(titles(), ['Today match']);
      await searchFor('Unrelated');
      assert.deepEqual(titles(), ['Unrelated']);
      await searchFor('Other match');
      assert.deepEqual(titles(), []);
      document.querySelector('.day.today').click();
      await tick();
      assert.deepEqual(titles(), ['Other match']);
    } finally {
      await unmount(instance);
    }
  });

  test('tr search: a typed "ilk" matches the dotted "İlk" (stage 5)', async () => {
    const instance = await openHistory([
      { stem: 'ilk-meeting', title: 'İlk Toplantı', saved_at: '2026-08-08T10:30:00' },
    ], 'tr');
    try {
      document.querySelectorAll('.period-seg button')[0].click();
      await tick();
      await searchFor('ilk');
      assert.deepEqual(titles(), ['İlk Toplantı']);
      await searchFor('İLK');
      assert.deepEqual(titles(), ['İlk Toplantı']);
      // tr folds I→ı: the caps query matches "Toplantı", while a dotted-i
      // spelling ("toplanti") is a different word in Turkish and must not.
      await searchFor('TOPLANTI');
      assert.deepEqual(titles(), ['İlk Toplantı']);
    } finally {
      await unmount(instance);
    }
  });

  test('the week window widens itself instead of dead-ending', async () => {
    const now = new Date();
    const dayNumber = Math.min(now.getDate(), 15);
    const prev = new Date(now.getFullYear(), now.getMonth() - 1, dayNumber);
    const oldDay = keyOf(prev.getFullYear(), prev.getMonth(), prev.getDate());
    const instance = await openHistory([
      { stem: 'recent', title: 'Recent match', day: keyOf(now.getFullYear(), now.getMonth(), now.getDate()) },
      { stem: 'old', title: 'Old match', day: oldDay },
    ]);
    try {
      // A search that would truncate widens the week to «Всё» at once.
      await searchFor('match');
      assert.deepEqual(titles(), ['Recent match', 'Old match']);
      await searchFor('Old');
      assert.deepEqual(titles(), ['Old match']);
      // A picked calendar day outside the window widens it the same way.
      await searchFor('  ');
      document.querySelectorAll('.period-seg button')[1].click();
      await tick();
      assert.deepEqual(titles(), ['Recent match']);
      document.querySelector('.calendar-toggle').click();
      await tick();
      document.querySelectorAll('.cal-head .nav')[0].click();
      await tick();
      await tick();
      const dayCell = [...document.querySelectorAll('.cal-grid .day')]
        .find((cell) => cell.textContent === String(dayNumber));
      dayCell.click();
      await tick();
      assert.deepEqual(titles(), ['Old match']);
    } finally {
      await unmount(instance);
    }
  });

  test('meeting rows expose one native open button and sibling actions (stage 2)', async () => {
    const instance = await openHistory([
      { stem: 'row-a', title: 'Row A', saved_at: '2026-08-08T10:30:00', duration: 61, segment_count: 3 },
    ]);
    try {
      document.querySelectorAll('.period-seg button')[0].click();
      await tick();
      const row = document.querySelector('.meeting');
      assert.ok(row, 'a meeting row renders');
      assert.notEqual(row.getAttribute('role'), 'button', 'the container is not interactive');
      const open = row.querySelector('.meeting-open');
      assert.equal(open.tagName, 'BUTTON', 'opening is a native button');
      for (const action of row.querySelectorAll('.copy-btn, .rename-btn, .delete-btn')) {
        assert.equal(action.tagName, 'BUTTON');
        assert.ok(!open.contains(action), 'actions are siblings, never nested in the open button');
      }
      const labelled = open.getAttribute('aria-labelledby');
      assert.ok(labelled && document.getElementById(labelled), 'aria-labelledby resolves to the title');
      const described = open.getAttribute('aria-describedby');
      assert.ok(described && document.getElementById(described), 'aria-describedby resolves to the metadata');
    } finally {
      await unmount(instance);
    }
  });

  test('the day grid roves with arrow keys and crosses the month edge (stage 2)', async () => {
    const instance = await openHistory([]);
    const settle = async () => {
      await tick();
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 0));
    };
    try {
      document.querySelector('.calendar-toggle').click();
      await settle();
      const grid = document.querySelector('.cal-grid');
      assert.ok(grid, 'the grid renders once the panel opens');
      assert.equal(grid.getAttribute('role'), 'grid');
      assert.ok(grid.querySelector('[role="row"]'), 'weeks render as rows');
      // Exactly one roving tab stop (today, in the current month).
      const roving = [...grid.querySelectorAll('.day[data-day][tabindex="0"]')];
      assert.equal(roving.length, 1);
      // ArrowRight steps one calendar day, month edge included.
      const now = new Date();
      const plusDay = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      const expected = keyOf(plusDay.getFullYear(), plusDay.getMonth(), plusDay.getDate());
      roving[0].focus();
      roving[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
      await settle();
      assert.equal(document.activeElement?.dataset.day, expected);
      // ArrowRight from the last day of the month switches the month and
      // lands focus on the 1st (the remounted grid must not eat the focus).
      const monthBefore = document.querySelector('.cal-head strong').textContent;
      const days = [...document.querySelectorAll('.cal-grid .day[data-day]')];
      const last = days[days.length - 1];
      const [y, m, d] = last.dataset.day.split('-').map(Number);
      const nextFirst = new Date(y, m - 1, d + 1);
      const nextKey = keyOf(nextFirst.getFullYear(), nextFirst.getMonth(), nextFirst.getDate());
      last.focus();
      last.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
      await settle();
      const monthAfter = document.querySelector('.cal-head strong').textContent;
      assert.notEqual(monthAfter, monthBefore, 'the visible month shifted at the edge');
      assert.equal(document.activeElement?.dataset.day, nextKey);
      assert.equal(document.activeElement?.tagName, 'BUTTON');
    } finally {
      await unmount(instance);
    }
  });
});

describe('plural calendar day labels (translatePlural)', () => {
  // The calendar renders its day aria-label/title as
  //   nt('history.calendarDayMeetings', count, { date, count })
  // which resolves to translatePlural(locale, key, count, params) and picks the
  // one/few/many/other form via the locale's plural rule.
  const label = (locale, count, date = 'August 8, 2026') =>
    translatePlural(locale, 'history.calendarDayMeetings', count, { date, count });

  test('en picks one/other', () => {
    assert.equal(label('en', 1), '1 meeting — August 8, 2026');
    assert.equal(label('en', 2), '2 meetings — August 8, 2026');
  });

  test('de picks one/other', () => {
    assert.equal(label('de', 1), '1 Besprechung — August 8, 2026');
    assert.equal(label('de', 2), '2 Besprechungen — August 8, 2026');
  });

  test('ru picks one/few/many with the correct noun forms', () => {
    assert.equal(label('ru', 1), '1 встреча — August 8, 2026');
    assert.equal(label('ru', 2), '2 встречи — August 8, 2026');
    assert.equal(label('ru', 5), '5 встреч — August 8, 2026');
    // The Slavic rule keys off the last two digits: 11 is many, 21 is one,
    // 22 is few.
    assert.equal(label('ru', 11), '11 встреч — August 8, 2026');
    assert.equal(label('ru', 21), '21 встреча — August 8, 2026');
    assert.equal(label('ru', 22), '22 встречи — August 8, 2026');
  });

  test('uk picks one/few/many', () => {
    assert.equal(label('uk', 1), '1 зустріч — August 8, 2026');
    assert.equal(label('uk', 2), '2 зустрічі — August 8, 2026');
    assert.equal(label('uk', 5), '5 зустрічей — August 8, 2026');
  });

  test('pl picks one/few/many', () => {
    assert.equal(label('pl', 1), '1 spotkanie — August 8, 2026');
    assert.equal(label('pl', 2), '2 spotkania — August 8, 2026');
    assert.equal(label('pl', 5), '5 spotkań — August 8, 2026');
  });

  test('zh renders a single form for every count (no plural category)', () => {
    assert.equal(label('zh', 1), '1 次会议 — August 8, 2026');
    assert.equal(label('zh', 5), '5 次会议 — August 8, 2026');
  });

  test('ja renders a single form for every count (no plural category)', () => {
    assert.equal(label('ja', 1), '1 件の会議 — August 8, 2026');
    assert.equal(label('ja', 5), '5 件の会議 — August 8, 2026');
  });

  test('component-style labels combine localized plurals with localized dates', () => {
    const composed = (locale, count) => translatePlural(
      locale,
      'history.calendarDayMeetings',
      count,
      { date: dateLabel('2026-08-08', locale), count },
    );
    assert.match(composed('ru', 2), /^2 встречи — суббота, 8 августа 2026 г\.$/);
    assert.match(composed('ru', 5), /^5 встреч — суббота, 8 августа 2026 г\.$/);
    assert.match(composed('uk', 2), /^2 зустрічі — субота, 8 серпня 2026 р\.$/);
    assert.match(composed('de', 1), /^1 Besprechung — Samstag, 8\. August 2026$/);
    assert.equal(composed('zh', 1), '1 次会议 — 2026年8月8日星期六');
    assert.equal(composed('ja', 1), '1 件の会議 — 2026年8月8日土曜日');
  });
});

describe('monthWeeks (stage 2 grid rows)', () => {
  test('chunks the month grid into whole 7-cell weeks with the same cells', () => {
    const weeks = monthWeeks(2026, 9); // October 2026 starts on a Thursday
    const flat = monthGrid(2026, 9);
    assert.equal(weeks.length, flat.length / 7);
    assert.deepEqual(weeks.flat(), flat);
    for (const week of weeks) assert.equal(week.length, 7);
  });

  test('December and January chunk without leftovers across the year edge', () => {
    assert.equal(monthWeeks(2026, 11).flat().length % 7, 0);
    assert.equal(monthWeeks(2027, 0).flat().length % 7, 0);
    assert.equal(monthWeeks(2026, 11).length, 5); // Dec 2026: Mon start, 31 days
    assert.equal(monthWeeks(2027, 0).length, 5);  // Jan 2027: Friday start
  });
});

describe('watchTodayKey (stage 2 live today)', () => {
  test('pushes the current key and recomputes at each local midnight', () => {
    let now = new Date(2026, 9, 14, 23, 59, 0);
    const seen = [];
    const timers = [];
    const stop = watchTodayKey(
      (key) => seen.push(key),
      () => now,
      (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
      () => {},
    );
    try {
      assert.deepEqual(seen, ['2026-10-14']);
      // Scheduled just past the next midnight (the 2 s guard past 00:00).
      assert.equal(timers.length, 1);
      assert.equal(timers[0].ms, 62_000);
      // 23:59:00 fires → 00:00:02 of the next day, then schedules a full day.
      now = new Date(2026, 9, 15, 0, 0, 2);
      timers[0].fn();
      assert.deepEqual(seen, ['2026-10-14', '2026-10-15']);
      assert.equal(timers.length, 2);
      assert.equal(timers[1].ms, 86_400_000);
    } finally {
      stop();
    }
  });

  test('stop() clears the pending midnight timer', () => {
    const cleared = [];
    const stop = watchTodayKey(
      () => {},
      () => new Date(2026, 0, 1, 12),
      (fn, ms) => ({ fn, ms }),
      (t) => cleared.push(t),
    );
    stop();
    assert.equal(cleared.length, 1);
  });
});
