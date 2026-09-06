// Participation reducer (the "Участие" workspace tab): turn transcript
// segments into per-speaker talk-time statistics plus a compact timeline
// ribbon. Pure, dependency-free, computed in the frontend only — nothing is
// persisted and nothing reaches the analysis prompts or exported files.

// Palette for detected Room speakers. Roles "me"/"them" render with the
// theme's --me-color/--them-color in the component; every extra speaker gets
// a deterministic hue from this fixed list (indexed by speaker number - 2, so
// speaker_3 always keeps the same color within and across meetings).
const ROOM_HUES = ['#57c98d', '#c084fc', '#f472b6', '#60a5fa', '#fbbf24', '#34d399', '#f87171', '#a78bfa'];

function clampShare(value) {
  if (!Number.isFinite(value) || value <= 0) return 0;
  // Shares are fractions of a whole, so present them as percentages rounded
  // to one decimal: 0.6 of the hero split renders as "60%", not "0.6%".
  return Math.min(100, Math.round(value * 1000) / 10);
}

function countWords(text) {
  const trimmed = String(text || '').trim();
  return trimmed ? trimmed.split(/\s+/).length : 0;
}

function isQuestion(text) {
  return /\?|？/.test(String(text || ''));
}

function speakerKey(segment) {
  // Stable grouping identity: the detected speaker id when present, else the
  // role. Unknown-role segments without an id all land in one bucket so a
  // speakerless transcript produces the honest "no speakers" state.
  return segment.speaker_id || segment.speaker || 'unknown';
}

export function buildParticipation(segments, { totalDuration = 0 } = {}) {
  const list = Array.isArray(segments) ? segments : [];
  const groups = new Map();
  let speechSeconds = 0;
  let words = 0;
  let questions = 0;
  let turns = 0;
  let meetingEnd = 0;

  for (const segment of list) {
    if (!segment || typeof segment.start !== 'number' || typeof segment.end !== 'number') continue;
    const duration = Math.max(0, segment.end - segment.start);
    const key = speakerKey(segment);
    let bucket = groups.get(key);
    if (!bucket) {
      bucket = {
        key,
        role: segment.speaker || 'unknown',
        speakerId: segment.speaker_id || null,
        speakerName: segment.speaker_name || null,
        seconds: 0,
        words: 0,
        questions: 0,
        turns: 0,
      };
      groups.set(key, bucket);
    }
    // NOTE: segments are treated as independent spans; overlapping windows
    // (rare, from diarization overlap) do sum up. Shares are clamped to 100%,
    // so the worst case is a slightly pessimistic speaker share, never a
    // broken layout.
    bucket.seconds += duration;
    bucket.words += countWords(segment.text);
    if (isQuestion(segment.text)) bucket.questions += 1;
    bucket.turns += 1;
    speechSeconds += duration;
    words += countWords(segment.text);
    if (isQuestion(segment.text)) questions += 1;
    turns += 1;
    meetingEnd = Math.max(meetingEnd, segment.end);
  }

  // Card shares use the same time base as the ribbon axis and headline:
  // totalDuration when the caller knows the true meeting length, else the
  // last segment's end. This keeps cards, hero and axis mutually consistent.
  const span = totalDuration > 0 ? totalDuration : meetingEnd;
  const speakers = [...groups.values()]
    .map((bucket) => ({
      ...bucket,
      share: clampShare(span > 0 ? bucket.seconds / span : 0),
      wpm: bucket.seconds > 0 ? Math.round((bucket.words / bucket.seconds) * 60) : 0,
      color: bucket.role === 'me' ? 'me' : bucket.role === 'them' ? 'them' : `h${bucket.speakerId || bucket.key}`,
    }))
    .sort((a, b) => b.seconds - a.seconds);

  const me = speakers.find((s) => s.role === 'me') || null;
  const them = speakers.find((s) => s.role === 'them') || null;
  const hasRoles = Boolean(me || them);
  const roleSpan = me && them ? Math.max(0.0001, me.seconds + them.seconds) : 0;

  // Timeline ribbon: per-speaker spans over the meeting's time axis.
  const ribbon = list
    .filter((s) => typeof s.start === 'number' && typeof s.end === 'number' && s.end > s.start)
    .map((s) => ({
      key: speakerKey(s),
      start: s.start,
      end: s.end,
    }))
    .sort((a, b) => a.start - b.start);

  return {
    speakers,
    hasSpeakers: speakers.length > 0 && speakers.some((s) => s.role !== 'unknown' || s.speakerId),
    hasRoles,
    meShare: me && them ? clampShare(me.seconds / roleSpan) : null,
    themShare: me && them ? clampShare(them.seconds / roleSpan) : null,
    speechSeconds,
    meetingSeconds: totalDuration > 0 ? totalDuration : span,
    ribbon,
    totals: { words, questions, turns },
  };
}
