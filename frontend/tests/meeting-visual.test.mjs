import { test } from 'node:test';
import assert from 'node:assert/strict';
import { meetingVisual, MEETING_HUES, MEETING_GLYPH_KINDS } from '../src/lib/meeting-visual.js';

test('same stem always maps to the same visual', () => {
  const stem = '2026-08-31_21-04_standup';
  assert.deepEqual(meetingVisual(stem), meetingVisual(stem));
});

test('indexes stay inside the palette ranges for a wide sample', () => {
  for (let i = 0; i < 5000; i++) {
    const v = meetingVisual(`meeting-${i}`);
    assert.ok(Number.isInteger(v.hue) && v.hue >= 0 && v.hue < MEETING_HUES, `hue ${v.hue}`);
    assert.ok(Number.isInteger(v.glyph) && v.glyph >= 0 && v.glyph < MEETING_GLYPH_KINDS, `glyph ${v.glyph}`);
  }
});

test('different stems spread across hues and glyphs', () => {
  const hues = new Set();
  const glyphs = new Set();
  for (let i = 0; i < 200; i++) {
    const v = meetingVisual(`2026-08_${i}_meeting`);
    hues.add(v.hue);
    glyphs.add(v.glyph);
  }
  assert.ok(hues.size >= 8, `hues spread: ${hues.size}`);
  assert.ok(glyphs.size >= 6, `glyphs spread: ${glyphs.size}`);
});

test('empty or missing stem does not crash', () => {
  assert.deepEqual(meetingVisual(''), meetingVisual(''));
  assert.equal(typeof meetingVisual(null).hue, 'number');
});
