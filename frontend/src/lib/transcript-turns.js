// Reading model for the meeting transcript. Consecutive segments of one voice
// fold into a turn (one name, one start time, flowing paragraphs), the
// analysis chapters interleave as dividers, and the shared playback clock
// picks the segment being heard. Pure: no stores, no DOM.

import { timestampSeconds } from './format.js';

// A silence this long starts a new turn even when the same voice continues.
export const TURN_BREAK_SECONDS = 45;
// A paragraph closes at a sentence end once it has run this long, so a
// four-minute monologue reads as paragraphs instead of one wall of text.
export const PARAGRAPH_SECONDS = 50;
// Without sentence punctuation (raw ASR) a paragraph still closes here.
export const PARAGRAPH_HARD_SECONDS = 110;
// A pause inside one voice's turn that starts a fresh paragraph.
export const PARAGRAPH_GAP_SECONDS = 4;

const SENTENCE_END = /[.!?…。！？]["»”')\]]*\s*$/;

/** The identity two segments must share to belong to one turn. */
export function speakerIdentity(segment) {
  if (!segment) return 'unknown';
  return segment.speaker_id || segment.speaker_name || segment.speaker || 'unknown';
}

function hasText(segment) {
  return String(segment?.text ?? '').trim().length > 0;
}

function finite(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/**
 * A segment's end: its own, else the next start, else a short default. A
 * saved end equal to the start (streaming engines emit such zero-length
 * pieces) is a point, not a missing end: stretching it would let a stray
 * "Yes." claim the next seconds of someone else's speech.
 */
export function segmentEnd(segment, next) {
  const start = finite(segment?.start) ?? 0;
  const own = finite(segment?.end);
  if (own !== null) return Math.max(own, start);
  const following = finite(next?.start);
  if (following !== null && following > start) return following;
  return start + 5;
}

/** Analysis chapters as sorted {seconds, title, summary, index} marks. */
export function chapterMarks(chapters) {
  if (!Array.isArray(chapters)) return [];
  return chapters
    .map((chapter, index) => ({
      index,
      seconds: timestampSeconds(chapter?.timestamp ?? chapter?.start ?? null),
      title: String(chapter?.title || '').trim(),
      summary: String(chapter?.summary || '').trim(),
    }))
    .filter((mark) => mark.seconds !== null && mark.title)
    .sort((a, b) => a.seconds - b.seconds);
}

/**
 * Turn the flat segment list into reading flow items:
 *   {kind: 'chapter', key, number, seconds, title, summary}
 *   {kind: 'turn', key, who, segment, start, end, paragraphs: [{key, start, items: [{index, segment}]}]}
 * `index` is the segment's position in the input list, so callers can map
 * the playback clock and search hits back to the rendered spans.
 */
export function buildTranscriptFlow(segments, {
  chapters = [],
  turnBreak = TURN_BREAK_SECONDS,
  paragraphSeconds = PARAGRAPH_SECONDS,
  paragraphHardSeconds = PARAGRAPH_HARD_SECONDS,
  paragraphGap = PARAGRAPH_GAP_SECONDS,
} = {}) {
  const list = Array.isArray(segments) ? segments : [];
  const marks = chapterMarks(chapters);
  const flow = [];
  let turn = null;
  let paragraph = null;
  let markIndex = 0;
  let lastEnd = null;
  let lastText = '';

  list.forEach((segment, index) => {
    // An empty piece carries no words; showing it would print a bare name
    // and split the other voice's turn in two.
    if (!segment || !hasText(segment)) return;
    const start = finite(segment.start) ?? 0;
    const end = segmentEnd(segment, list[index + 1]);
    let chapterOpened = false;
    // Half a second of slack: a chapter stamped 12:40 still opens before the
    // segment that starts at 12:40.4.
    while (markIndex < marks.length && marks[markIndex].seconds <= start + 0.5) {
      const mark = marks[markIndex];
      flow.push({ kind: 'chapter', key: `chapter-${mark.index}`, number: markIndex + 1, ...mark });
      markIndex += 1;
      chapterOpened = true;
    }
    const who = speakerIdentity(segment);
    const gap = lastEnd === null ? 0 : start - lastEnd;
    if (!turn || chapterOpened || turn.who !== who || gap >= turnBreak) {
      turn = { kind: 'turn', key: `turn-${index}`, who, segment, start, end, paragraphs: [] };
      flow.push(turn);
      paragraph = null;
    }
    const age = paragraph ? start - paragraph.start : 0;
    const closes = paragraph && (
      gap >= paragraphGap
      || age >= paragraphHardSeconds
      || (age >= paragraphSeconds && SENTENCE_END.test(lastText))
    );
    if (!paragraph || closes) {
      paragraph = { key: `para-${index}`, start, items: [] };
      turn.paragraphs.push(paragraph);
    }
    paragraph.items.push({ index, segment });
    turn.end = Math.max(turn.end, end);
    lastEnd = Math.max(lastEnd ?? end, end);
    lastText = String(segment.text || '');
  });
  return flow;
}

// Saved transcripts are not always sorted by start (a merged two-channel
// Call can carry a few out-of-order lines), so lookups go through a start
// order built once per transcript array.
const START_ORDER = new WeakMap();

function startOrder(list) {
  let order = START_ORDER.get(list);
  if (!order) {
    order = list
      .map((segment, index) => (segment ? index : -1))
      .filter((index) => index >= 0)
      .sort((a, b) => (finite(list[a].start) ?? 0) - (finite(list[b].start) ?? 0));
    // reach[p]: the latest end among the first p+1 segments by start. Walking
    // back stops as soon as nothing earlier can still be sounding.
    let reach = -Infinity;
    order.reach = order.map((index) => {
      reach = Math.max(reach, segmentEnd(list[index], list[index + 1]));
      return reach;
    });
    START_ORDER.set(list, order);
  }
  return order;
}

function lastStartedAt(list, order, clock) {
  let low = 0;
  let high = order.length - 1;
  let found = -1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    if ((finite(list[order[middle]].start) ?? 0) <= clock) {
      found = middle;
      low = middle + 1;
    } else {
      high = middle - 1;
    }
  }
  return found;
}

/**
 * Index of the segment being heard at `seconds`, or -1. Real recordings
 * overlap: the other channel answers inside a long 15-second chunk, so the
 * newest segment still sounding wins, and an older long one keeps the
 * highlight after a short reply inside it has ended. Between phrases the last
 * one stays lit for a short tail, so a breath does not blink the highlight.
 */
export function segmentAt(segments, seconds, tail = 1.5) {
  const list = Array.isArray(segments) ? segments : [];
  const clock = finite(seconds);
  if (clock === null || !list.length) return -1;
  const order = startOrder(list);
  const found = lastStartedAt(list, order, clock);
  if (found < 0) return -1;
  for (let position = found; position >= 0 && order.reach[position] > clock; position -= 1) {
    const index = order[position];
    if (clock < segmentEnd(list[index], list[index + 1])) return index;
  }
  // Nothing sounds: the segment that finished last stays lit for a breath.
  const reach = order.reach[found];
  if (!(clock < reach + tail)) return -1;
  for (let position = found; position >= 0; position -= 1) {
    const index = order[position];
    if (segmentEnd(list[index], list[index + 1]) === reach) return hasText(list[index]) ? index : -1;
  }
  return -1;
}

/**
 * Decision and task marks for transcript segments: Map(segment → 'decision' |
 * 'task'). An analysis stamp names the segment that starts in the same second;
 * when the model rounded or drifted, the nearest start within `tolerance`
 * seconds takes it. A decision outranks a task on the same segment.
 */
export function analysisMarks(segments, analysis, tolerance = 15) {
  const marks = new Map();
  const list = Array.isArray(segments) ? segments : [];
  if (!analysis || !list.length) return marks;
  const order = startOrder(list);
  const place = (item, kind) => {
    const seconds = timestampSeconds(item?.timestamp ?? item?.start ?? null);
    if (seconds === null) return;
    const found = lastStartedAt(list, order, seconds + 0.999);
    let best = -1;
    let distance = Infinity;
    // Neighbours on both sides: empty pieces in the same second are skipped,
    // so a mark always lands on words the reader can see.
    for (let position = found - 3; position <= found + 3; position += 1) {
      if (position < 0 || position >= order.length) continue;
      const index = order[position];
      if (!hasText(list[index])) continue;
      const start = finite(list[index].start) ?? 0;
      const delta = Math.floor(start) === Math.floor(seconds) ? 0 : Math.abs(start - seconds);
      if (delta < distance) { best = index; distance = delta; }
    }
    if (best < 0 || distance > tolerance) return;
    const segment = list[best];
    if (marks.get(segment) !== 'decision') marks.set(segment, kind);
  };
  for (const item of Array.isArray(analysis.tasks) ? analysis.tasks : []) place(item, 'task');
  for (const item of Array.isArray(analysis.decisions) ? analysis.decisions : []) place(item, 'decision');
  return marks;
}
