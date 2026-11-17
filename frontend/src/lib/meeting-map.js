// Geometry for the meeting map — the strip under the meeting workspace that
// shows who spoke when, the analysis chapters and the decision/task pins on
// one shared timeline. Positions are fractions (0..1) of the meeting span.
// Pure: no stores, no DOM.

import { timestampSeconds } from './format.js';
import { chapterMarks, segmentEnd, speakerIdentity } from './transcript-turns.js';

// Same-voice segments closer than this join into one run on the map: a
// breath between two sentences must not cut the strip into a barcode.
export const RUN_MERGE_SECONDS = 6;
// Lanes beyond this fold into the last one, keeping the strip compact.
export const MAX_LANES = 4;

function clampFraction(value) {
  return Math.max(0, Math.min(1, value));
}

/** The meeting span in seconds: the longest of the known duration and speech. */
export function meetingSpan(segments, duration = 0) {
  const list = Array.isArray(segments) ? segments : [];
  let last = 0;
  list.forEach((segment, index) => {
    if (!segment) return;
    last = Math.max(last, segmentEnd(segment, list[index + 1]));
  });
  const known = Number(duration);
  return Math.max(Number.isFinite(known) ? known : 0, last);
}

/**
 * One lane per voice in order of first appearance (the user first in a
 * Call), each holding merged runs: {key, who, segment, runs: [{start, end, left, width}]}.
 */
export function speakerLanes(segments, span, { merge = RUN_MERGE_SECONDS, maxLanes = MAX_LANES } = {}) {
  const list = Array.isArray(segments) ? segments : [];
  if (!(span > 0)) return [];
  const lanes = new Map();
  list.forEach((segment, index) => {
    if (!segment || !String(segment.text || '').trim()) return;
    const who = speakerIdentity(segment);
    if (!lanes.has(who)) lanes.set(who, { key: who, who, segment, runs: [] });
    const lane = lanes.get(who);
    const start = Math.max(0, Number(segment.start) || 0);
    const end = Math.min(span, segmentEnd(segment, list[index + 1]));
    if (end <= start) return;
    const previous = lane.runs.at(-1);
    if (previous && start - previous.end <= merge) previous.end = Math.max(previous.end, end);
    else lane.runs.push({ start, end });
  });
  let ordered = [...lanes.values()];
  // The user's own voice leads in a Call, so "me" always sits on top.
  ordered.sort((a, b) => (a.segment.speaker === 'me' ? -1 : 0) - (b.segment.speaker === 'me' ? -1 : 0));
  if (ordered.length > maxLanes) {
    const kept = ordered.slice(0, maxLanes - 1);
    const rest = ordered.slice(maxLanes - 1);
    const folded = { key: 'more', who: 'more', segment: rest[0].segment, runs: rest.flatMap((lane) => lane.runs) };
    folded.runs.sort((a, b) => a.start - b.start);
    ordered = [...kept, folded];
  }
  return ordered.map((lane) => ({
    ...lane,
    runs: lane.runs.map((run) => ({
      ...run,
      left: clampFraction(run.start / span),
      width: clampFraction((run.end - run.start) / span),
    })),
  }));
}

/** Chapter bands: {number, title, start, end, left, width}. */
export function chapterBands(chapters, span) {
  if (!(span > 0)) return [];
  const marks = chapterMarks(chapters).filter((mark) => mark.seconds < span);
  return marks.map((mark, index) => {
    const start = Math.max(0, mark.seconds);
    const end = index + 1 < marks.length ? marks[index + 1].seconds : span;
    return {
      number: index + 1,
      title: mark.title,
      summary: mark.summary,
      start,
      end,
      left: clampFraction(start / span),
      width: clampFraction((end - start) / span),
    };
  });
}

/** Decision and task pins: {kind, text, start, left, item}. */
export function analysisPins(analysis, span) {
  if (!analysis || !(span > 0)) return [];
  const pins = [];
  for (const [kind, items] of [['decision', analysis.decisions], ['task', analysis.tasks]]) {
    for (const item of Array.isArray(items) ? items : []) {
      const start = timestampSeconds(item?.timestamp ?? item?.start ?? null);
      if (start === null || start > span) continue;
      pins.push({ kind, text: String(item.text || ''), start, left: clampFraction(start / span), item });
    }
  }
  return pins.sort((a, b) => a.start - b.start);
}

/** The chapter band under `seconds`, or null. */
export function chapterAt(bands, seconds) {
  if (!Array.isArray(bands)) return null;
  return bands.find((band) => seconds >= band.start && seconds < band.end) || null;
}

/**
 * Parts of the meeting for per-part breakdowns: the analysis chapters, or
 * equal slices of at least two minutes when there are none. Fewer than two
 * parts is no breakdown at all.
 */
export function meetingParts(chapters, span, maxSlices = 6) {
  const bands = chapterBands(chapters, span);
  if (bands.length >= 2) return { kind: 'chapters', parts: bands };
  const count = span > 0 ? Math.min(maxSlices, Math.floor(span / 120)) : 0;
  if (count < 2) return { kind: 'slices', parts: [] };
  const size = span / count;
  const parts = Array.from({ length: count }, (_, index) => ({
    number: index + 1,
    title: '',
    summary: '',
    start: index * size,
    end: (index + 1) * size,
    left: index / count,
    width: 1 / count,
  }));
  return { kind: 'slices', parts };
}

/**
 * Who spoke how much inside each part, from reliable speech spans
 * ({key, start, end}). `fraction` draws against the part's length (the empty
 * rest is silence); overlapping voices that sum past the length scale down
 * together. `share` is the voice's part of the speech in that part.
 */
export function speechByPart(spans, parts) {
  const list = Array.isArray(spans) ? spans : [];
  return (Array.isArray(parts) ? parts : []).map((part) => {
    const seconds = new Map();
    for (const span of list) {
      const overlap = Math.min(part.end, span.end) - Math.max(part.start, span.start);
      if (overlap > 0) seconds.set(span.key, (seconds.get(span.key) || 0) + overlap);
    }
    const length = Math.max(0, part.end - part.start);
    const speech = [...seconds.values()].reduce((sum, value) => sum + value, 0);
    const scale = speech > length && speech > 0 ? length / speech : 1;
    const voices = [...seconds.entries()]
      .map(([key, value]) => ({
        key,
        seconds: value,
        fraction: length > 0 ? clampFraction((value * scale) / length) : 0,
        share: speech > 0 ? value / speech : 0,
      }))
      .sort((a, b) => b.seconds - a.seconds);
    return { ...part, length, speech, voices, lead: voices[0] || null };
  });
}
