import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  decodeTranscriptionProgress,
  transcriptionLabelKey,
} from '../src/lib/transcription.js';
import { translate } from '../src/lib/i18n/index.js';

describe('decodeTranscriptionProgress', () => {
  test('single-phase transcripts report a plain overall percent', () => {
    // Room/online mode: one 1000-unit phase (done 0..1000, total 1000).
    assert.deepEqual(decodeTranscriptionProgress(0, 1000), { phase: 0, phaseTotal: 1, percent: 0, known: true });
    assert.deepEqual(decodeTranscriptionProgress(500, 1000), { phase: 0, phaseTotal: 1, percent: 50, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1000, 1000), { phase: 0, phaseTotal: 1, percent: 100, known: true });
  });

  test('call mode phase-encodes done/total as mic then system audio', () => {
    // Two 1000-unit phases; phase 0 is the mic, phase 1 is system audio.
    assert.deepEqual(decodeTranscriptionProgress(1, 2001), { phase: 0, phaseTotal: 2, percent: 0, known: true });
    assert.deepEqual(decodeTranscriptionProgress(500, 2000), { phase: 0, phaseTotal: 2, percent: 25, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1000, 2000), { phase: 0, phaseTotal: 2, percent: 50, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1001, 2002), { phase: 1, phaseTotal: 2, percent: 50, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1500, 2000), { phase: 1, phaseTotal: 2, percent: 75, known: true });
  });

  test('percent never exceeds 100 and clamps negative input', () => {
    assert.equal(decodeTranscriptionProgress(2500, 2000).percent, 100);
    assert.equal(decodeTranscriptionProgress(-50, 1000).percent, 0);
  });

  test('unknown or zero totals report unknown progress, not a stuck 0%', () => {
    // The backend has not reported a total yet (right after start).
    assert.deepEqual(decodeTranscriptionProgress(0, 0), { phase: 0, phaseTotal: 1, percent: 0, known: false });
    assert.deepEqual(decodeTranscriptionProgress(undefined, undefined), { phase: 0, phaseTotal: 1, percent: 0, known: false });
    assert.deepEqual(decodeTranscriptionProgress(NaN, NaN), { phase: 0, phaseTotal: 1, percent: 0, known: false });
  });
});

describe('transcriptionLabelKey', () => {
  test('the diarizing stage always wins over phase labels', () => {
    assert.equal(transcriptionLabelKey('diarizing', 0, 1), 'diarizing');
    assert.equal(transcriptionLabelKey('diarizing', 1, 2), 'diarizing');
  });

  test('two-phase transcripts label the mic and system audio phases', () => {
    assert.equal(transcriptionLabelKey('transcribing', 0, 2), 'transcribingMic');
    assert.equal(transcriptionLabelKey('transcribing', 1, 2), 'transcribingSystem');
  });

  test('single-phase transcripts fall back to the plain label', () => {
    assert.equal(transcriptionLabelKey('transcribing', 0, 1), 'transcribing');
  });

  test('every label key resolves to a translated string in all 15 locales', () => {
    // No locale may still carry the English placeholder for these new keys —
    // a user in a ru/zh/ja/etc. interface must see their own language.
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = ['transcribing', 'transcribingMic', 'transcribingSystem', 'diarizing'];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, 'rightbar.' + key);
        assert.notEqual(out, '', `${locale}: rightbar.${key} must not be empty`);
        if (locale !== 'en') {
          assert.ok(!/Recognizing|Separating/.test(out), `${locale}: rightbar.${key} must be translated, got '${out}'`);
        }
      }
    }
  });
});
