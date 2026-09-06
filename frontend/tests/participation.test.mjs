import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildParticipation } from '../src/lib/talktime.js';

const call = [
  { start: 0, end: 10, speaker: 'me', text: 'hello there friend' },
  { start: 10, end: 30, speaker: 'them', text: 'hi! how are you?' },
  { start: 40, end: 60, speaker: 'me', text: 'great thanks' },
];

test('per-speaker seconds, share, words, wpm, questions, turns', () => {
  const stats = buildParticipation(call);
  const me = stats.speakers.find((s) => s.role === 'me');
  const them = stats.speakers.find((s) => s.role === 'them');
  assert.equal(me.seconds, 30); // 0-10 and 40-60
  assert.equal(them.seconds, 20);
  assert.equal(me.words, 5);
  assert.equal(them.words, 4); // "hi! how are you?" = 4 whitespace words
  assert.equal(them.questions, 1);
  assert.equal(me.turns, 2);
  assert.equal(me.wpm, 10); // 5 words / 30 s * 60
  // shares are over the meeting span (60 s), as percentages
  assert.equal(me.share, 50);
  assert.equal(them.share, 33.3);
});

test('me/them hero split is over combined role time', () => {
  const stats = buildParticipation(call);
  assert.equal(stats.hasRoles, true);
  assert.equal(stats.meShare, 60); // 30 s of 50 s role speech
  assert.equal(stats.themShare, 40);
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
  assert.equal(anya.turns, 2);
  // Both speakers carry the "them" channel role; the hero split needs both
  // sides, so it stays off (null), while the cards keep per-voice rows.
  assert.equal(stats.themShare, null);
  assert.equal(stats.meShare, null);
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
  assert.deepEqual(stats.ribbon, []);
  assert.equal(stats.meShare, null);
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
