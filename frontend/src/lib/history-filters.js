import { get, writable } from 'svelte/store';
import { call } from './bridge.js';
import { meetingDay } from './calendar.js';

// History filter state shared by the sidebar (which edits it while the
// History view is open) and HistoryView (which lists what passes). Session
// only by design: every entry into History starts from the whole archive.
export const historyQuery = writable('');
export const historyDate = writable(null);
export const historyFlags = writable({ summary: false, qa: false, drafts: false });
export const historyPerson = writable('');
// Full-text hits from the backend for the current query:
// { query, byStem: Map(stem -> {count, start, snippet, match_start, match_length}) }.
export const historyHits = writable({ query: '', byStem: new Map() });

export const SEARCH_MIN_CHARS = 2;
const SEARCH_DEBOUNCE_MS = 250;

export function resetHistoryFilters() {
  historyQuery.set('');
  historyDate.set(null);
  historyFlags.set({ summary: false, qa: false, drafts: false });
  historyPerson.set('');
  historyHits.set({ query: '', byStem: new Map() });
}

export function hasActiveHistoryFilters(state) {
  return Boolean(
    String(state.query || '').trim()
    || state.date
    || state.person
    || state.flags?.summary || state.flags?.qa || state.flags?.drafts,
  );
}

/**
 * Debounced backend full-text search driven by ``historyQuery``. A reply is
 * applied only while its query is still the current one, so a slow answer
 * for an older query never replaces a newer result. Returns the stop handle.
 */
export function startHistorySearch(debounceMs = SEARCH_DEBOUNCE_MS) {
  let timer;
  let latest = '';
  const unsubscribe = historyQuery.subscribe((raw) => {
    const query = String(raw || '').trim();
    latest = query;
    clearTimeout(timer);
    if (query.length < SEARCH_MIN_CHARS) {
      historyHits.set({ query: '', byStem: new Map() });
      return;
    }
    timer = setTimeout(async () => {
      try {
        const reply = await call('search_meetings', query);
        if (latest !== query || !reply?.ok) return;
        historyHits.set({
          query,
          byStem: new Map((reply.results || []).map((hit) => [hit.stem, hit])),
        });
      } catch { /* bridge not ready */ }
    }, debounceMs);
  });
  return () => {
    clearTimeout(timer);
    unsubscribe();
  };
}

/** Case- and space-insensitive identity of a person's name. */
export function personKey(name) {
  return String(name || '').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
}

/**
 * Distinct participants across the archive, most frequent first. Spellings
 * that differ only in case ("андрей" / "Андрей") are one person; the shown
 * name is the most common spelling, preferring one that starts with a
 * capital, and a lowercase-only name gets its first letter capitalized.
 * ``limit`` 0 returns everyone.
 */
export function historyPeople(meetings, limit = 0) {
  const people = new Map();
  for (const meeting of meetings || []) {
    const seen = new Set();
    for (const raw of meeting.participants || []) {
      const name = String(raw || '').trim().replace(/\s+/g, ' ');
      const key = personKey(name);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      const entry = people.get(key) || { key, count: 0, spellings: new Map() };
      entry.count += 1;
      entry.spellings.set(name, (entry.spellings.get(name) || 0) + 1);
      people.set(key, entry);
    }
  }
  const capitalized = (name) => name.charAt(0) !== name.charAt(0).toLocaleLowerCase();
  const list = [...people.values()].map((entry) => {
    const spellings = [...entry.spellings.entries()]
      .sort((a, b) => Number(capitalized(b[0])) - Number(capitalized(a[0])) || b[1] - a[1]);
    let name = spellings[0][0];
    if (!capitalized(name)) name = name.charAt(0).toLocaleUpperCase() + name.slice(1);
    return { key: entry.key, name, count: entry.count };
  }).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  return limit > 0 ? list.slice(0, limit) : list;
}

/** How many meetings carry a summary, Q&A, or are drafts. */
export function historyFlagCounts(meetings) {
  const counts = { summary: 0, qa: 0, drafts: 0 };
  for (const meeting of meetings || []) {
    if (meeting.has_analysis) counts.summary += 1;
    if (meeting.has_qa) counts.qa += 1;
    if (meeting.draft) counts.drafts += 1;
  }
  return counts;
}

/**
 * The meetings that pass every active filter (AND): calendar day, flags,
 * participant, and the text query — a local match on the row's own text
 * (title, date, excerpt, summary line, model, speakers) or a backend
 * full-text hit inside the transcript. ``haystack(meeting)`` returns the
 * locale-folded row text; ``fold(text)`` folds the query the same way.
 */
export function filterHistory(meetings, state, { haystack, fold, hits }) {
  const query = fold(String(state.query || '').trim());
  return (meetings || []).filter((meeting) => {
    if (state.date && meetingDay(meeting) !== state.date) return false;
    if (state.flags?.summary && !meeting.has_analysis) return false;
    if (state.flags?.qa && !meeting.has_qa) return false;
    if (state.flags?.drafts && !meeting.draft) return false;
    if (state.person && !(meeting.participants || []).some((name) => personKey(name) === personKey(state.person))) return false;
    if (!query) return true;
    return haystack(meeting).includes(query) || Boolean(hits?.has(meeting.stem));
  });
}

/** Meetings count and total duration (seconds) of a list. */
export function historyTotals(meetings) {
  return {
    count: (meetings || []).length,
    seconds: (meetings || []).reduce((sum, meeting) => sum + (Number(meeting.duration) || 0), 0),
  };
}

/** The current filter state as one plain object (for pure helpers). */
export function historyFilterState() {
  return {
    query: get(historyQuery),
    date: get(historyDate),
    flags: get(historyFlags),
    person: get(historyPerson),
  };
}
