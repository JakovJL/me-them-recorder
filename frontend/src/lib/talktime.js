// Participation (the "Участие" workspace tab) reducer: turn transcript
// segments into per-speaker talk-time statistics, a silence figure, a
// compact timeline ribbon, and derived "moment" records. Pure,
// dependency-free, computed in the frontend only — nothing is persisted and
// nothing reaches analysis prompts/exports.

import { speakerNumber } from './speaker.js';

// A fragment longer than a minute that carries almost no words is a torn
// alignment (a six-minute span holding ten words), not speech. Counting it
// would let one corrupt segment claim most of the meeting, so it is excluded
// from every metric and only hatched on the ribbon.
const UNRELIABLE_MIN_SECONDS = 60;
const UNRELIABLE_MAX_WPM = 30;

// Adjacent reliable spans of the same speaker closer than this gap form one
// monologue run; a wider break starts a new one. Two seconds covers the usual
// breath between ASR segments without gluing separate turns together.
const MONOLOGUE_MERGE_SECONDS = 2;

// Diarized Room/import voices cycle this deterministic hue list keyed by the
// stable speaker number, so several detected speakers never share the single
// "them" blue and the same voice keeps its color across meetings. Me/them
// role buckets (Call channels) keep the transcript's color language via the
// component's CSS variables.
export const ROOM_HUES = ['#57c98d', '#c084fc', '#f472b6', '#60a5fa', '#fbbf24', '#34d399', '#f87171', '#a78bfa'];

export function participationColor(bucket, { me = 'var(--talk-me)', them = 'var(--talk-them)' } = {}) {
  // A diarized voice keeps its palette hue even when its internal role is
  // "them": without the speakerId check first, every non-me Room/Online
  // speaker renders the same blue and the table cannot tell them apart.
  if (bucket && bucket.speakerId) {
    const number = speakerNumber(bucket.speakerId) || 0;
    return ROOM_HUES[number % ROOM_HUES.length];
  }
  if (bucket && bucket.role === 'me') return me;
  if (bucket && bucket.role === 'them') return them;
  return ROOM_HUES[0];
}

function clampShare(value) {
  if (!Number.isFinite(value) || value <= 0) return 0;
  // Shares are fractions of total speech, presented as percentages rounded
  // to one decimal: 0.6 renders as "60%", never "0.6%".
  return Math.min(100, Math.round(value * 1000) / 10);
}

function round1(value) {
  return Math.round(value * 10) / 10;
}

function countWords(text) {
  const trimmed = String(text || '').trim();
  return trimmed ? trimmed.split(/\s+/).length : 0;
}

function speakerKey(segment) {
  // Stable grouping identity: the detected speaker id when present, else the
  // role. Unknown-role segments without an id all land in one bucket so a
  // speakerless transcript produces the honest "no speakers" state.
  return segment.speaker_id || segment.speaker || 'unknown';
}

function isReliable(duration, words) {
  if (duration < UNRELIABLE_MIN_SECONDS) return true;
  const wpm = duration > 0 ? (words / duration) * 60 : 0;
  return wpm >= UNRELIABLE_MAX_WPM;
}

function unionLength(spans) {
  const sorted = [...spans].sort((a, b) => a.start - b.start);
  let total = 0;
  let currentEnd = -Infinity;
  for (const span of sorted) {
    if (span.start >= currentEnd) {
      total += span.end - span.start;
      currentEnd = span.end;
    } else if (span.end > currentEnd) {
      total += span.end - currentEnd;
      currentEnd = span.end;
    }
  }
  return total;
}

// Honest "moments" derived from the reliable spans alone: the longest one
// monologue, the widest silent gap between speech, and how much speech
// overlapped (per-speaker sum minus the wall-clock union). Returns null when
// there is no reliable speech to derive anything from.
function buildRecords(spans, perSpeakerSeconds, unionSeconds) {
  if (!spans.length) return null;
  const sorted = [...spans].sort((a, b) => a.start - b.start);

  const runs = [];
  for (const span of sorted) {
    const last = runs[runs.length - 1];
    if (last && last.key === span.key && span.start - last.end <= MONOLOGUE_MERGE_SECONDS) {
      last.end = Math.max(last.end, span.end);
    } else {
      runs.push({ key: span.key, start: span.start, end: span.end });
    }
  }
  let longestMonologue = null;
  for (const run of runs) {
    if (!longestMonologue || run.end - run.start > longestMonologue.seconds) {
      longestMonologue = {
        key: run.key,
        seconds: round1(run.end - run.start),
        start: run.start,
        end: run.end,
      };
    }
  }

  let longestPause = null;
  let coverEnd = -Infinity;
  for (const span of sorted) {
    if (Number.isFinite(coverEnd) && span.start > coverEnd) {
      const gap = span.start - coverEnd;
      if (!longestPause || gap > longestPause.seconds) {
        longestPause = { seconds: round1(gap), at: round1(coverEnd) };
      }
    }
    coverEnd = Math.max(coverEnd, span.end);
  }

  const overlapSeconds = Math.max(0, round1(perSpeakerSeconds - unionSeconds));
  return { longestMonologue, longestPause, overlapSeconds };
}

export function buildParticipation(segments, { totalDuration = 0 } = {}) {
  const list = Array.isArray(segments) ? segments : [];
  const groups = new Map();
  const spans = [];
  const unreliable = [];
  let talkSeconds = 0;
  let meetingEnd = 0;
  let hasKnownSpeaker = false;

  for (const segment of list) {
    if (!segment || typeof segment.start !== 'number' || typeof segment.end !== 'number') continue;
    const duration = Math.max(0, segment.end - segment.start);
    const key = speakerKey(segment);
    const words = countWords(segment.text);
    meetingEnd = Math.max(meetingEnd, segment.end);
    if ((segment.speaker && segment.speaker !== 'unknown') || segment.speaker_id) {
      hasKnownSpeaker = true;
    }
    if (!isReliable(duration, words)) {
      unreliable.push({ key, start: segment.start, end: segment.end });
      continue;
    }
    let bucket = groups.get(key);
    if (!bucket) {
      bucket = {
        key,
        role: segment.speaker || 'unknown',
        speakerId: segment.speaker_id || null,
        speakerName: segment.speaker_name || null,
        seconds: 0,
        words: 0,
        phrases: 0,
      };
      groups.set(key, bucket);
    }
    bucket.seconds += duration;
    bucket.words += words;
    bucket.phrases += 1;
    talkSeconds += duration;
    if (segment.end > segment.start) spans.push({ key, start: segment.start, end: segment.end });
  }

  // Shares use the summed per-speaker talk time as the base, so they always
  // sum to 100 even when speakers overlap. The headline instead reports the
  // union of the spans (real wall-clock speech), which overlapping speakers
  // must not inflate past the meeting length.
  const unionSeconds = unionLength(spans);
  // Silenced time is measured against every spoken span, reliable or not: a
  // torn fragment is still audio, so it must not be relabeled as silence.
  const heardSeconds = unionLength([...spans, ...unreliable]);
  const speakers = [...groups.values()]
    .map((bucket) => ({
      key: bucket.key,
      role: bucket.role,
      speakerId: bucket.speakerId,
      speakerName: bucket.speakerName,
      seconds: round1(bucket.seconds),
      share: clampShare(talkSeconds > 0 ? bucket.seconds / talkSeconds : 0),
      phrases: bucket.phrases,
      words: bucket.words,
      avgPhrase: bucket.phrases > 0 ? round1(bucket.seconds / bucket.phrases) : 0,
      wpm: bucket.seconds > 0 ? Math.round((bucket.words / bucket.seconds) * 60) : 0,
    }))
    .sort((a, b) => b.seconds - a.seconds);

  const meetingSeconds = totalDuration > 0 ? totalDuration : meetingEnd;
  const silenceSeconds = Math.max(0, round1(meetingSeconds - heardSeconds));

  return {
    speakers,
    hasSpeakers: hasKnownSpeaker,
    speechSeconds: round1(unionSeconds),
    meetingSeconds: round1(meetingSeconds),
    silenceSeconds,
    // Ribbon spans are reliable speech only; unreliable ones are hatched from
    // their own array so a corrupt fragment never reads as talk time.
    ribbon: [...spans].sort((a, b) => a.start - b.start),
    unreliable,
    unreliableTotal: unreliable.length,
    // Derived readouts for the "moments" row; null when no reliable speech.
    records: buildRecords(spans, talkSeconds, unionSeconds),
  };
}
