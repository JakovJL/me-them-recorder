import { test } from 'node:test';
import assert from 'node:assert/strict';
import { speakerLabel } from '../src/lib/speaker.js';
import { buildTranscriptText } from '../src/lib/clipboard.js';

test('frozen speaker_name wins', () => {
  assert.equal(speakerLabel({ speaker: 'me', speaker_name: 'Alice' }, 'Zed', 'Bob'), 'Alice');
});

test('live me falls back to settings then role', () => {
  assert.equal(speakerLabel({ speaker: 'me' }, 'Alice', 'Bob'), 'Alice');
  assert.equal(speakerLabel({ speaker: 'me' }, '', 'Bob'), 'me');
});

test('live them falls back to session then role', () => {
  assert.equal(speakerLabel({ speaker: 'them' }, 'Alice', 'Bob'), 'Bob');
  assert.equal(speakerLabel({ speaker: 'them' }, 'Alice', ''), 'them');
});

test('unknown stays unknown', () => {
  assert.equal(speakerLabel({ speaker: 'unknown' }, 'Alice', 'Bob'), 'unknown');
  assert.equal(speakerLabel({}, 'Alice', 'Bob'), 'unknown');
  assert.equal(speakerLabel({ speaker: 'Speaker 3' }, 'Alice', 'Bob'), 'Speaker 3');
});

test('detected speaker id gets a stable numbered fallback', () => {
  assert.equal(speakerLabel({ speaker: 'them', speaker_id: 'speaker_3' }), 'Speaker 3');
  assert.equal(
    speakerLabel({ speaker: 'them', speaker_id: 'speaker_3' }, '', '', 'Спикер 3'),
    'Спикер 3',
  );
});

test('buildTranscriptText uses names when provided', () => {
  const segs = [
    { start: 0, speaker: 'me', text: 'hi' },
    { start: 1, speaker: 'them', text: 'hey' },
  ];
  assert.equal(
    buildTranscriptText(segs, { meName: 'Alice', themName: 'Bob' }),
    'Alice: hi\nBob: hey',
  );
});

test('buildTranscriptText falls back to role without names', () => {
  const segs = [{ start: 0, speaker: 'me', text: 'hi' }];
  assert.equal(buildTranscriptText(segs, {}), 'me: hi');
  assert.equal(
    buildTranscriptText([{ start: 0, speaker: 'me', speaker_name: 'Alice', text: 'hi' }], {}),
    'Alice: hi',
  );
});
