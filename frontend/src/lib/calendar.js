// Pure calendar helpers for the meeting-history calendar (History view).
// Kept free of Svelte/store imports so they are unit-testable in isolation.
import { intlLocale } from './format.js';

export { intlLocale };

const PAD = (n) => String(n).padStart(2, '0');

/** Local calendar day (YYYY-MM-DD) for a saved_at value, or null. */
export function dayKey(value) {
  if (!value) return null;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return `${date.getFullYear()}-${PAD(date.getMonth() + 1)}-${PAD(date.getDate())}`;
}

/**
 * The local calendar day for a meeting record. Prefers the backend-provided
 * ``day`` field (YYYY-MM-DD, derived from the stem timestamp server-side) and
 * only falls back to parsing ``saved_at`` for records that predate the field.
 */
export function meetingDay(meeting) {
  if (meeting && typeof meeting.day === 'string' && meeting.day) return meeting.day;
  return dayKey(meeting && meeting.saved_at);
}

/** Count meetings per local day: { 'YYYY-MM-DD': count, ... }. */
export function meetingsByDay(meetings) {
  const counts = {};
  for (const meeting of meetings || []) {
    const key = meetingDay(meeting);
    if (key) counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

/**
 * Rolling window lengths (in local days, today included) for the History
 * recency filter. A period missing from the map means "no bound" (all).
 */
export const HISTORY_PERIOD_DAYS = { week: 7, month: 30, quarter: 90 };

/**
 * Earliest local day a history period shows, as a YYYY-MM-DD key, or null for
 * an unbounded period. Windows roll from today and include it: "week" is the
 * last 7 local days, so the 7th day back is still shown.
 */
export function periodStartKey(period, now = new Date()) {
  const days = HISTORY_PERIOD_DAYS[period];
  if (!days) return null;
  return dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - (days - 1)));
}

/**
 * Whether a meeting record falls inside the rolling history period. Silent
 * "all" passes records without a usable date; an active period excludes them
 * (an undated record cannot be proven recent).
 */
export function meetingInPeriod(meeting, period, now = new Date()) {
  const start = periodStartKey(period, now);
  if (!start) return true;
  const day = meetingDay(meeting);
  return Boolean(day) && day >= start;
}

/**
 * The recency bucket a meeting lands in for the grouped History list, or null
 * when the record has no usable date. The first matching bucket wins, so on a
 * Monday "yesterday" still claims Sunday, and a last-week Friday falls through
 * to the month bucket.
 */
export function meetingRecencyBucket(meeting, now = new Date()) {
  const day = meetingDay(meeting);
  if (!day) return null;
  const today = dayKey(now);
  if (day >= today) return 'today';
  if (day === dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) return 'yesterday';
  const weekStart = dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - ((now.getDay() + 6) % 7)));
  if (day >= weekStart) return 'week';
  if (day >= `${now.getFullYear()}-${PAD(now.getMonth() + 1)}-01`) return 'month';
  return 'earlier';
}

const RECENCY_BUCKETS = [
  ['today', 'history.groupToday'],
  ['yesterday', 'history.groupYesterday'],
  ['week', 'history.groupThisWeek'],
  ['month', 'history.groupThisMonth'],
  ['earlier', 'history.groupEarlier'],
];

/**
 * Partition the filtered history list into recency groups for the grouped
 * list: [{ key, labelKey, items }] — non-empty groups only, newest first,
 * with the input's order preserved inside each group.
 */
export function meetingRecencyGroups(meetings, now = new Date()) {
  const groups = RECENCY_BUCKETS.map(([key, labelKey]) => ({ key, labelKey, items: [] }));
  const byKey = new Map(groups.map((group) => [group.key, group]));
  for (const meeting of meetings || []) {
    byKey.get(meetingRecencyBucket(meeting, now) || 'earlier').items.push(meeting);
  }
  return groups.filter((group) => group.items.length);
}

/**
 * Build the visible month grid as 7-column cells. Each cell is
 * { day, key, inMonth }; leading/trailing padding cells have day/key null.
 * Weeks start on Monday (the convention for ru/uk and most supported locales).
 */
export function monthGrid(year, month, weekStart = 1) {
  const leading = (new Date(year, month, 1).getDay() - weekStart + 7) % 7;
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const cells = [];
  for (let i = 0; i < leading; i++) cells.push({ day: null, key: null, inMonth: false });
  for (let d = 1; d <= daysInMonth; d++) {
    const key = `${year}-${PAD(month + 1)}-${PAD(d)}`;
    cells.push({ day: d, key, inMonth: true });
  }
  while (cells.length % 7 !== 0) cells.push({ day: null, key: null, inMonth: false });
  return cells;
}

/** Shift a (year, month) by a signed number of months. */
export function shiftMonth(year, month, delta) {
  const date = new Date(year, month + delta, 1);
  return { year: date.getFullYear(), month: date.getMonth() };
}

/**
 * The month grid chunked into calendar weeks (arrays of monthGrid cells), so
 * the component can render one role="row" per week without duplicating the
 * grid math. Same cells as monthGrid, same Monday start.
 */
export function monthWeeks(year, month, weekStart = 1) {
  const cells = monthGrid(year, month, weekStart);
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/**
 * Live "today" key for calendar views: pushed immediately, again at every
 * local midnight, and on each return to visibility (a sleeping machine skips
 * timers). Returns a stop() that clears the timer and the listener.
 * schedule/clear are injectable for the fake-clock test.
 */
export function watchTodayKey(onChange, now = () => new Date(), schedule = setTimeout, clear = clearTimeout) {
  let timer = null;
  const tick = () => {
    const current = now();
    onChange(dayKey(current));
    const nextMidnight = new Date(current.getFullYear(), current.getMonth(), current.getDate() + 1, 0, 0, 2);
    if (timer) clear(timer);
    timer = schedule(tick, Math.max(0, nextMidnight - current));
  };
  tick();
  const onVisibility = () => {
    if (typeof document === 'undefined' || document.visibilityState === 'visible') tick();
  };
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibility);
  }
  return () => {
    if (timer) clear(timer);
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibility);
    }
  };
}

/**
 * Fixed, month-independent heat buckets: a given day count always renders the
 * same intensity no matter which month is visible (1 → 4, 0 = no meetings).
 */
export function dayHeat(count) {
  const n = Number(count) || 0;
  if (n <= 0) return 0;
  if (n === 1) return 1;
  if (n <= 3) return 2;
  if (n <= 5) return 3;
  return 4;
}

// Monday..Sunday day indexes for the weekday header row (monthGrid is Monday-start).
const WEEKDAY_INDEXES = [1, 2, 3, 4, 5, 6, 0];

/**
 * Weekday labels for the header row. Narrow glyphs (M, п, 月) are the compact
 * voice, but in several languages they collide — ru п/в/с each appear twice,
 * en has duplicate T and S. When the seven narrow labels are not all distinct,
 * fall back to the unambiguous short forms (пн, Mon); CJK narrow sets like
 * 月火水木金土日 are distinct and stay.
 */
export function weekdayLabels(locale) {
  const fmt = (style) => new Intl.DateTimeFormat(intlLocale(locale), { weekday: style });
  // 2026-01-04 is a Sunday; adding the index yields Mon..Sun.
  const narrow = WEEKDAY_INDEXES.map((index) => fmt('narrow').format(new Date(2026, 0, 4 + index)));
  const distinct = new Set(narrow).size === WEEKDAY_INDEXES.length;
  return distinct
    ? narrow
    : WEEKDAY_INDEXES.map((index) => fmt('short').format(new Date(2026, 0, 4 + index)));
}

/** Localized month + year heading, e.g. "August 2026". */
export function monthLabel(year, month, locale) {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    month: 'long', year: 'numeric',
  }).format(new Date(year, month, 1));
}

/** Localized full date for a YYYY-MM-DD key, e.g. "Saturday, August 8, 2026". */
export function dateLabel(key, locale) {
  if (!key) return '';
  const parts = key.split('-');
  if (parts.length !== 3) return '';
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  const day = Number(parts[2]);
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) return '';
  const date = new Date(year, month - 1, day);
  // Reject out-of-range values that Date would silently roll over (e.g. month 13).
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return '';
  return new Intl.DateTimeFormat(intlLocale(locale), {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  }).format(date);
}
