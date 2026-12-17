import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import {
  analysisMarks, buildTranscriptFlow, chapterMarks, segmentAt, segmentEnd, speakerIdentity,
} from '../src/lib/transcript-turns.js';
import {
  analysisPins, chapterAt, chapterBands, meetingParts, meetingSpan, speakerLanes, speechByPart,
} from '../src/lib/meeting-map.js';

const here = dirname(fileURLToPath(import.meta.url));
const component = (name) => readFileSync(join(here, '..', 'src', 'components', name), 'utf8');

const call = [
  { start: 0, end: 12, speaker: 'them', text: 'Hello, thanks for joining.' },
  { start: 12, end: 25, speaker: 'them', text: 'Let us start with the release.' },
  { start: 26, end: 40, speaker: 'me', text: 'Sure, the build is green.' },
  { start: 41, end: 55, speaker: 'me', text: 'One blocker is left' },
  { start: 120, end: 130, speaker: 'me', text: 'Back after the break.' },
];

describe('transcript flow folds segments into turns', () => {
  test('consecutive segments of one voice share a turn', () => {
    const flow = buildTranscriptFlow(call);
    const turns = flow.filter((item) => item.kind === 'turn');
    assert.equal(turns.length, 3, 'them, me, and me again after a 65 s silence');
    assert.equal(turns[0].who, 'them');
    assert.deepEqual(turns[0].paragraphs[0].items.map((item) => item.index), [0, 1]);
    assert.equal(turns[1].start, 26);
    assert.equal(turns[1].end, 55);
    assert.equal(turns[2].start, 120);
  });

  test('a chapter opens a divider and splits the turn it lands in', () => {
    const flow = buildTranscriptFlow(call, {
      chapters: [{ timestamp: '00:00:00', title: 'Intro' }, { timestamp: '00:00:41', title: 'Blockers' }],
    });
    assert.deepEqual(flow.map((item) => item.kind), ['chapter', 'turn', 'turn', 'chapter', 'turn', 'turn']);
    assert.equal(flow[3].title, 'Blockers');
    assert.equal(flow[3].number, 2);
    assert.equal(flow[4].who, 'me', 'the same voice resumes as a fresh turn after the divider');
  });

  test('a long monologue breaks into paragraphs at sentence ends', () => {
    const monologue = Array.from({ length: 12 }, (_, index) => ({
      start: index * 12, end: index * 12 + 11.5, speaker: 'them',
      text: index % 2 ? 'and this continues.' : 'This sentence runs on',
    }));
    const [turn] = buildTranscriptFlow(monologue);
    assert.ok(turn.paragraphs.length >= 2, 'more than one paragraph');
    for (const paragraph of turn.paragraphs.slice(0, -1)) {
      const last = paragraph.items.at(-1).segment.text;
      assert.match(last, /\.$/, 'paragraphs close after a full sentence');
    }
  });

  test('raw text without punctuation still breaks on the hard limit', () => {
    const raw = Array.from({ length: 20 }, (_, index) => ({
      start: index * 10, end: index * 10 + 9.8, speaker: 'me', text: 'no punctuation here',
    }));
    const [turn] = buildTranscriptFlow(raw);
    assert.ok(turn.paragraphs.length >= 2);
  });

  test('speaker identity prefers the diarized id, then the name, then the role', () => {
    assert.equal(speakerIdentity({ speaker: 'them', speaker_id: 'speaker_2' }), 'speaker_2');
    assert.equal(speakerIdentity({ speaker: 'them', speaker_name: 'Anna' }), 'Anna');
    assert.equal(speakerIdentity({ speaker: 'me' }), 'me');
    assert.equal(speakerIdentity(null), 'unknown');
  });

  test('chapter marks accept HH:MM:SS, bracketed and numeric stamps', () => {
    const marks = chapterMarks([
      { timestamp: '[00:02:00]', title: 'B' }, { start: 30, title: 'A' }, { timestamp: 'bad', title: 'X' },
      { timestamp: '00:05:00', title: '' },
    ]);
    assert.deepEqual(marks.map((mark) => [mark.title, mark.seconds]), [['A', 30], ['B', 120]]);
  });
});

describe('the playback clock picks the segment being heard', () => {
  test('inside a segment and its short tail', () => {
    assert.equal(segmentAt(call, 5), 0);
    assert.equal(segmentAt(call, 25.5), 1, 'a breath after the end keeps the highlight');
    assert.equal(segmentAt(call, 26), 2);
    assert.equal(segmentAt(call, 80), -1, 'silence highlights nothing');
    assert.equal(segmentAt(call, null), -1);
    assert.equal(segmentAt([], 3), -1);
  });

  test('a segment without an end runs to the next start', () => {
    assert.equal(segmentEnd({ start: 4 }, { start: 9 }), 9);
    assert.equal(segmentEnd({ start: 4 }, null), 9);
    assert.equal(segmentEnd({ start: 4, end: 6 }, { start: 9 }), 6);
  });
});

describe('the follow-along survives real recordings', () => {
  // Shapes taken from saved meetings: two channels overlap, a long 15 s chunk
  // holds short replies of the other side, streaming engines leave
  // zero-length and empty pieces, and a merged Call can be out of order.
  const real = [
    { start: 100, end: 116, speaker: 'them', text: 'A long answer that runs on for a while' },
    { start: 103, end: 104, speaker: 'me', text: 'Mhm.' },
    { start: 105, end: 105, speaker: 'me', text: 'Yes.' },
    { start: 106, end: 106, speaker: 'me', text: '' },
    { start: 108, end: 109, speaker: 'me', text: 'Right.' },
    { start: 117, end: 125, speaker: 'me', text: 'My turn now.' },
  ];

  test('an older long segment keeps the highlight after a short reply inside it ends', () => {
    assert.equal(segmentAt(real, 103.5), 1, 'the newest sounding segment wins');
    assert.equal(segmentAt(real, 104.5), 0, 'the reply ended; the long answer still sounds');
    assert.equal(segmentAt(real, 107), 0, 'zero-length pieces never steal the highlight');
    assert.equal(segmentAt(real, 112), 0);
    assert.equal(segmentAt(real, 116.5), 0, 'a breath after the end keeps it lit');
  });

  test('more replies than any fixed look-back still find the long segment', () => {
    const many = [{ start: 0, end: 60, speaker: 'them', text: 'long' }];
    for (let t = 1; t < 55; t += 2) many.push({ start: t, end: t + 0.5, speaker: 'me', text: 'ok' });
    assert.equal(segmentAt(many, 54.8), 0);
  });

  test('an out-of-order transcript is searched by start time', () => {
    const shuffled = [real[5], real[0], real[4], real[1]];
    assert.equal(shuffled[segmentAt(shuffled, 110)], real[0]);
    assert.equal(shuffled[segmentAt(shuffled, 120)], real[5]);
  });

  test('a saved end equal to the start is a point, and empty pieces are not shown', () => {
    assert.equal(segmentEnd({ start: 4, end: 4 }, { start: 9 }), 4);
    const flow = buildTranscriptFlow(real);
    const shown = flow.flatMap((turn) => turn.paragraphs.flatMap((p) => p.items.map((e) => e.segment.text)));
    assert.ok(!shown.includes(''), 'no bare name for an empty piece');
    assert.equal(flow.length, 2, 'them, then me: the empty piece does not split a turn');
  });

  test('analysis stamps land on visible words, exact or within 15 s', () => {
    const marks = analysisMarks(real, {
      decisions: [{ timestamp: '00:01:57', text: 'turn' }],
      tasks: [{ timestamp: '00:01:46', text: 'empty second' }, { timestamp: '00:05:00', text: 'far' }],
    });
    assert.equal(marks.get(real[5]), 'decision', '117 s exactly');
    assert.equal(marks.get(real[3]), undefined, 'the empty piece at 106 s is skipped');
    assert.equal(marks.get(real[2]), 'task', 'the nearest visible words take it');
    assert.equal([...marks.values()].length, 2, 'a stamp four minutes away marks nothing');
  });
});

describe('meeting map geometry', () => {
  test('span covers the known duration and the last speech', () => {
    assert.equal(meetingSpan(call, 100), 130);
    assert.equal(meetingSpan(call, 300), 300);
  });

  test('lanes put the user on top and merge close runs', () => {
    const lanes = speakerLanes(call, 130);
    assert.deepEqual(lanes.map((lane) => lane.who), ['me', 'them']);
    assert.equal(lanes[1].runs.length, 1, 'them 0-25 is one run');
    assert.equal(lanes[0].runs.length, 2, 'me 26-55 and 120-130');
    assert.ok(Math.abs(lanes[0].runs[0].left - 26 / 130) < 1e-9);
  });

  test('more voices than lanes fold into the last lane', () => {
    const room = Array.from({ length: 6 }, (_, index) => ({
      start: index * 10, end: index * 10 + 8, speaker: 'them', speaker_id: `speaker_${index + 1}`, text: 'hi',
    }));
    const lanes = speakerLanes(room, 60, { maxLanes: 4 });
    assert.equal(lanes.length, 4);
    assert.equal(lanes[3].key, 'more');
    assert.equal(lanes[3].runs.length, 3);
  });

  test('chapter bands run to the next chapter and the pins follow the analysis', () => {
    const bands = chapterBands([{ timestamp: '00:00:00', title: 'A' }, { timestamp: '00:01:00', title: 'B' }], 130);
    assert.deepEqual(bands.map((band) => [band.title, band.start, band.end]), [['A', 0, 60], ['B', 60, 130]]);
    assert.equal(chapterAt(bands, 75).title, 'B');
    const pins = analysisPins({
      decisions: [{ timestamp: '00:00:41', text: 'Ship' }],
      tasks: [{ timestamp: '00:00:12', text: 'Fix' }, { text: 'no time' }],
    }, 130);
    assert.deepEqual(pins.map((pin) => [pin.kind, pin.start]), [['task', 12], ['decision', 41]]);
  });
});

describe('per-part speech for the Participation rail', () => {
  test('chapters are the parts; without them long meetings get equal slices', () => {
    const chapters = [{ timestamp: '00:00:00', title: 'A' }, { timestamp: '00:05:00', title: 'B' }];
    assert.equal(meetingParts(chapters, 600).kind, 'chapters');
    assert.equal(meetingParts(chapters, 600).parts.length, 2);
    const slices = meetingParts([], 600);
    assert.equal(slices.kind, 'slices');
    assert.equal(slices.parts.length, 5);
    assert.equal(meetingParts([], 3600).parts.length, 6, 'never more than six slices');
    assert.equal(meetingParts([], 200).parts.length, 0, 'under four minutes is no breakdown');
    assert.equal(meetingParts([{ timestamp: '00:00:00', title: 'Only' }], 600).kind, 'slices',
      'one chapter is not a breakdown');
  });

  test('speech is measured inside each part and overlap never overflows the track', () => {
    const parts = [{ number: 1, start: 0, end: 10 }, { number: 2, start: 10, end: 20 }];
    const rows = speechByPart([
      { key: 'me', start: 0, end: 8 },
      { key: 'them', start: 5, end: 14 },
    ], parts);
    assert.equal(rows[0].speech, 13);
    assert.equal(rows[0].lead.key, 'me');
    assert.ok(Math.abs(rows[0].voices.reduce((sum, v) => sum + v.fraction, 0) - 1) < 1e-9,
      '13 s of voices in a 10 s part scale down to fill it exactly');
    assert.equal(rows[1].voices.length, 1);
    assert.equal(rows[1].lead.share, 1);
    assert.ok(Math.abs(rows[1].voices[0].fraction - 0.4) < 1e-9, 'the empty rest is silence');
  });
});

describe('the meeting canvas keeps the transcript beside the analysis', () => {
  test('a wide workspace shows the transcript and a side rail at once', () => {
    const src = component('MeetingWorkspace.svelte');
    assert.match(src, /workspaceSplit/);
    assert.match(src, /class:split/);
    assert.match(src, /railTab/);
  });

  test('the transcript renders turns and follows the playback clock', () => {
    const src = component('TranscriptView.svelte');
    assert.match(src, /buildTranscriptFlow/);
    assert.match(src, /segmentAt/);
    assert.match(src, /data-transcript-timestamp/);
    // Decisions and tasks use the map's pin shapes in the margin, not a chip
    // inside the sentence; screen readers still hear the kind.
    assert.match(src, /class="pin \{paragraphMark\(paragraph\)\}"/);
    assert.doesNotMatch(src, /class="flag"/);
    assert.doesNotMatch(src, /class="avatar"/);
    // Hover recolors the time only: an overlay shown on hover and hidden
    // again stayed painted in the transparent Qt window.
    assert.doesNotMatch(src, /play-glyph/);
  });

  test('the transcript sizes its narrow layouts without CSS container queries', () => {
    // BUG-097: in the desktop Qt WebEngine an inline-size container on the
    // transcript view was left without layout and the whole card rendered
    // empty. The view measures itself instead.
    const src = component('TranscriptView.svelte');
    assert.doesNotMatch(src, /@container|container:|container-type/);
    assert.match(src, /bind:clientWidth=\{viewWidth\}/);
    assert.match(src, /class="transcript-view" class:compact/);
    assert.match(src, /\$: stacked = narrow \|\| longNames;/);
    assert.match(src, /<div class="flow" class:stacked>/);
    assert.match(src, /\.flow\.stacked \{ grid-template-columns: var\(--gutter\) minmax\(0, 1fr\); \}/);
  });

  test('the name column fits the longest name instead of a fixed width', () => {
    // A fixed 124 px column left a wide empty band after "me" / "them".
    const src = component('TranscriptView.svelte');
    assert.match(src, /grid-template-columns: var\(--gutter\) fit-content\(var\(--who-max\)\) minmax\(0, 1fr\);/);
    assert.match(src, /\.turn \{[^}]*grid-template-columns: subgrid;/);
    assert.match(src, /\.para \{[^}]*grid-template-columns: subgrid;/);
    assert.doesNotMatch(src, /--who: \d+px/);
  });

  test('the player draws the meeting map', () => {
    const src = component('AudioPlayer.svelte');
    assert.match(src, /speakerLanes/);
    assert.match(src, /chapterBands/);
    assert.match(src, /role="slider"/);
  });
});
