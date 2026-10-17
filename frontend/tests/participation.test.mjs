import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildParticipation, participationColor, ROOM_HUES } from '../src/lib/talktime.js';

const call = [
  { start: 0, end: 10, speaker: 'me', text: 'hello there friend' },
  { start: 10, end: 30, speaker: 'them', text: 'hi! how are you?' },
  { start: 40, end: 60, speaker: 'me', text: 'great thanks' },
];

test('per-speaker seconds, phrases, and speech shares that sum to 100', () => {
  const stats = buildParticipation(call);
  const me = stats.speakers.find((s) => s.role === 'me');
  const them = stats.speakers.find((s) => s.role === 'them');
  assert.equal(me.seconds, 30); // 0-10 and 40-60
  assert.equal(them.seconds, 20);
  assert.equal(me.phrases, 2);
  assert.equal(them.phrases, 1);
  // Shares are of total speech (50 s), not of the meeting span, so they sum
  // to 100 and never show a speaker above 100 or the pair above 100.
  assert.equal(me.share, 60);
  assert.equal(them.share, 40);
  assert.equal(stats.speechSeconds, 50);
  assert.equal(stats.meetingSeconds, 60);
  assert.equal(stats.silenceSeconds, 10); // 50 s of speech inside 60 s
});

test('wpm and average phrase come from reliable speech time', () => {
  const stats = buildParticipation(call);
  const me = stats.speakers.find((s) => s.role === 'me');
  const them = stats.speakers.find((s) => s.role === 'them');
  assert.equal(me.wpm, 10); // 5 words / 30 s * 60
  assert.equal(them.wpm, 12); // 4 words / 20 s * 60
  assert.equal(me.avgPhrase, 15); // 30 s over 2 phrases
  assert.equal(them.avgPhrase, 20);
});

test('words per speaker are carried through to the table', () => {
  const stats = buildParticipation(call);
  const me = stats.speakers.find((s) => s.role === 'me');
  const them = stats.speakers.find((s) => s.role === 'them');
  assert.equal(me.words, 5); // 3 + 2
  assert.equal(them.words, 4);
});

test('records: longest monologue merges same-speaker spans within the gap tolerance', () => {
  const stats = buildParticipation([
    { start: 0, end: 10, speaker: 'me', text: 'a b' },
    { start: 11, end: 20, speaker: 'me', text: 'c d' }, // 1 s gap: same monologue
    { start: 14, end: 22, speaker: 'them', text: 'x y' }, // 8 s run
    { start: 50, end: 55, speaker: 'me', text: 'e f' }, // 28 s break: a new run
  ]);
  assert.equal(stats.records.longestMonologue.key, 'me');
  assert.equal(stats.records.longestMonologue.seconds, 20);
  assert.equal(stats.records.longestMonologue.start, 0);
  assert.equal(stats.records.longestMonologue.end, 20);
});

test('records: longest pause is the widest gap between reliable spans', () => {
  const stats = buildParticipation(call); // speech ends at 30, resumes at 40
  assert.equal(stats.records.longestPause.seconds, 10);
  assert.equal(stats.records.longestPause.at, 30);
});

test('records: overlap is per-speaker speech minus the wall-clock union', () => {
  const stats = buildParticipation([
    { start: 0, end: 10, speaker: 'me', text: 'a b' },
    { start: 5, end: 15, speaker: 'them', text: 'c d' },
  ]);
  assert.equal(stats.records.overlapSeconds, 5);
  // The union is contiguous, so there is no pause to report.
  assert.equal(stats.records.longestPause, null);
});

test('records are null when no reliable speech exists', () => {
  const stats = buildParticipation([{ start: 0, end: 400, speaker: 'them', text: 'four words here' }]);
  assert.equal(stats.records, null);
});

test('shares stay of speech when the meeting length is longer', () => {
  const stats = buildParticipation(call, { totalDuration: 120 });
  const me = stats.speakers.find((s) => s.role === 'me');
  const them = stats.speakers.find((s) => s.role === 'them');
  assert.equal(me.share, 60);
  assert.equal(them.share, 40);
  assert.equal(stats.meetingSeconds, 120);
  assert.equal(stats.silenceSeconds, 70);
});

test('overlapping speech counts once for silence but per speaker for shares', () => {
  const stats = buildParticipation([
    { start: 0, end: 10, speaker: 'me', text: 'a b' },
    { start: 5, end: 15, speaker: 'them', text: 'c d' },
  ]);
  // Two speakers, 10 s each, but only 15 s of wall-clock speech.
  assert.equal(stats.speechSeconds, 15);
  assert.equal(stats.meetingSeconds, 15);
  assert.equal(stats.silenceSeconds, 0);
  assert.equal(stats.speakers[0].share, 50);
  assert.equal(stats.speakers[1].share, 50);
});

test('long low-density fragments are excluded as unreliable', () => {
  const stats = buildParticipation([
    { start: 0, end: 400, speaker: 'me', text: 'one two three four' },
    { start: 400, end: 410, speaker: 'them', text: 'five six' },
  ]);
  assert.equal(stats.unreliableTotal, 1);
  assert.equal(stats.unreliable[0].start, 0);
  assert.equal(stats.unreliable[0].end, 400);
  assert.equal(stats.unreliable[0].key, 'me');
  assert.equal(stats.speakers.length, 1); // the junk speaker has no metrics
  assert.equal(stats.speakers[0].role, 'them');
  assert.equal(stats.speechSeconds, 10);
  // The unreliable span is audio, not silence: it must not inflate the
  // silence figure on top of being excluded from talk time.
  assert.equal(stats.silenceSeconds, 0);
  assert.equal(stats.hasSpeakers, true);
});

test('known speakers survive even when every fragment is unreliable', () => {
  const stats = buildParticipation([
    { start: 0, end: 400, speaker: 'them', text: 'four words here' },
  ]);
  assert.equal(stats.hasSpeakers, true);
  assert.equal(stats.speakers.length, 0);
  assert.equal(stats.unreliableTotal, 1);
  assert.equal(stats.speechSeconds, 0);
  assert.equal(stats.silenceSeconds, 0);
});

test('unreliable spans stay out of the metrics ribbon', () => {
  const stats = buildParticipation([
    { start: 0, end: 400, speaker: 'me', text: 'one two three four' },
    { start: 400, end: 410, speaker: 'them', text: 'five six' },
  ]);
  assert.deepEqual(stats.ribbon, [{ key: 'them', start: 400, end: 410 }]);
});

test('detected room speakers group by speaker_id', () => {
  const room = [
    { start: 0, end: 10, speaker: 'them', speaker_id: 'speaker_1', speaker_name: 'Аня', text: 'начнём' },
    { start: 10, end: 25, speaker: 'them', speaker_id: 'speaker_2', text: 'продолжаем?' },
    { start: 25, end: 30, speaker: 'them', speaker_id: 'speaker_1', speaker_name: 'Аня', text: 'да' },
  ];
  const stats = buildParticipation(room);
  assert.equal(stats.speakers.length, 2);
  const anya = stats.speakers.find((s) => s.speakerName === 'Аня');
  assert.equal(anya.seconds, 15);
  assert.equal(anya.phrases, 2);
  assert.equal(anya.share, 50);
  assert.equal(stats.speakers.every((s) => s.share === 50), true);
});

test('speakerless transcript yields honest empty state', () => {
  const stats = buildParticipation([{ start: 0, end: 5, speaker: 'unknown', text: 'zzz' }]);
  assert.equal(stats.hasSpeakers, false);
  assert.equal(stats.speakers.length, 1); // bucket exists but UI shows empty state
});

test('empty input is safe', () => {
  const stats = buildParticipation([]);
  assert.equal(stats.hasSpeakers, false);
  assert.equal(stats.speechSeconds, 0);
  assert.equal(stats.silenceSeconds, 0);
  assert.equal(stats.unreliableTotal, 0);
  assert.deepEqual(stats.ribbon, []);
  assert.equal(stats.records, null);
});

test('ribbon is time-sorted spans', () => {
  const stats = buildParticipation(call);
  assert.deepEqual(
    stats.ribbon.map((r) => r.start),
    [0, 10, 40],
  );
  assert.equal(stats.ribbon[2].end, 60);
});

test('meeting duration prefills the axis when provided', () => {
  const stats = buildParticipation([{ start: 0, end: 10, speaker: 'me', text: 'hi' }], { totalDuration: 120 });
  assert.equal(stats.meetingSeconds, 120);
});

test('nothing but numbers: reducer output has no text leakage', () => {
  const stats = buildParticipation(call);
  const json = JSON.stringify(stats);
  assert.ok(!json.includes('hello'));
  assert.ok(!json.includes('great'));
});

test('diarized speakers get distinct stable palette colors, not the shared them blue', () => {
  const room = [
    { start: 0, end: 10, speaker: 'me', text: 'hello' },
    { start: 10, end: 20, speaker: 'them', speaker_id: 'speaker_1', text: 'a' },
    { start: 20, end: 30, speaker: 'them', speaker_id: 'speaker_2', text: 'b' },
    { start: 30, end: 40, speaker: 'them', speaker_id: 'speaker_3', text: 'c' },
  ];
  const stats = buildParticipation(room);
  const byKey = Object.fromEntries(
    stats.speakers.map((s) => [s.key, participationColor(s)]),
  );
  // Role-only buckets (Call) keep the transcript color language...
  assert.equal(participationColor({ role: 'me', speakerId: null }), 'var(--talk-me)');
  assert.equal(participationColor({ role: 'them', speakerId: null }), 'var(--talk-them)');
  // ...while a diarized voice takes its palette hue even when its internal
  // role is "them" — the bug painted every non-me Room speaker the same blue.
  assert.equal(byKey.speaker_1, ROOM_HUES[1]);
  assert.equal(byKey.speaker_2, ROOM_HUES[2]);
  assert.equal(byKey.speaker_3, ROOM_HUES[3]);
  assert.notEqual(byKey.speaker_2, byKey.speaker_3);
  // Stable across meetings and cycling past the palette length.
  assert.equal(
    participationColor({ role: 'them', speakerId: 'speaker_2' }),
    participationColor({ role: 'me', speakerId: 'speaker_2' }),
  );
  assert.equal(participationColor({ speakerId: 'speaker_9' }), ROOM_HUES[1]);
  // Unknown/empty buckets fall back to the first hue (old behavior).
  assert.equal(participationColor({}), ROOM_HUES[0]);
});
