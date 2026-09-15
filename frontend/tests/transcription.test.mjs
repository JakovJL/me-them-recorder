import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  decodeTranscriptionProgress,
  transcriptionLabelKey,
  effectivePostStopChoice,
  transcriptionModelLabel,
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
    // The percent is global across both phases: the bar reaches 100% only
    // when the system-audio phase finishes, never at the phase boundary.
    assert.deepEqual(decodeTranscriptionProgress(1, 2001), { phase: 0, phaseTotal: 2, percent: 0, known: true });
    assert.deepEqual(decodeTranscriptionProgress(500, 2000), { phase: 0, phaseTotal: 2, percent: 25, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1000, 2000), { phase: 0, phaseTotal: 2, percent: 50, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1001, 2002), { phase: 1, phaseTotal: 2, percent: 50, known: true });
    assert.deepEqual(decodeTranscriptionProgress(1500, 2000), { phase: 1, phaseTotal: 2, percent: 75, known: true });
    assert.deepEqual(decodeTranscriptionProgress(2000, 2000), { phase: 1, phaseTotal: 2, percent: 100, known: true });
  });

  test('large raw counts (legacy sample units) still decode to a sane percent', () => {
    // Historic native-engine units were samples; the percent must clamp
    // instead of overflowing, and the phase must stay 0 for a single track.
    const decoded = decodeTranscriptionProgress(1_440_000, 1_440_000);
    assert.equal(decoded.percent, 100);
    assert.ok(decoded.phaseTotal >= 1);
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
  test('the loading_model stage always wins over phase labels', () => {
    assert.equal(transcriptionLabelKey('loading_model', 0, 1), 'loadingModel');
    assert.equal(transcriptionLabelKey('loading_model', 1, 2), 'loadingModel');
  });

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
    const keys = ['transcribing', 'transcribingMic', 'transcribingSystem', 'diarizing', 'loadingModel'];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, 'rightbar.' + key);
        assert.notEqual(out, '', `${locale}: rightbar.${key} must not be empty`);
        if (locale !== 'en') {
          assert.ok(!/Recognizing|Separating|Loading/.test(out), `${locale}: rightbar.${key} must be translated, got '${out}'`);
        }
      }
    }
  });
});

describe('analysis/search titlebar status keys', () => {
  // The titlebar line shows an overall percent for background analysis/Q&A
  // (status.analyzingProgress / status.searchingAnswerProgress), so every
  // locale must carry the interpolated {{percent}} form of its base label.
  const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
  const bases = ['status.analyzing', 'status.searchingAnswer'];
  const progress = ['status.analyzingProgress', 'status.searchingAnswerProgress'];

  test('progress keys exist and interpolate {{percent}} in all 15 locales', () => {
    for (const locale of locales) {
      for (const key of progress) {
        const out = translate(locale, key, { percent: 42 });
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
        assert.ok(out.includes('42%'), `${locale}: ${key} must interpolate the percent, got '${out}'`);
      }
    }
  });

  test('progress keys stay in the locale language, not an English placeholder', () => {
    for (const locale of locales) {
      if (locale === 'en') continue;
      for (const key of progress) {
        const out = translate(locale, key, { percent: 42 });
        assert.ok(!/Analyzing|Searching|Answer/.test(out), `${locale}: ${key} must be translated, got '${out}'`);
      }
    }
  });

  test('a progress key composes from its base label plus the percent', () => {
    // The pattern this feature relies on: base label + ' {{percent}}%'.
    for (const locale of locales) {
      const base = translate(locale, bases[0]);
      const out = translate(locale, progress[0], { percent: 7 });
      assert.equal(out, `${base} 7%`, `${locale}: analyzingProgress should extend analyzing`);
    }
  });
});

describe('effectivePostStopChoice', () => {
  test('the auto sentinel resolves by live method on full-ASR engines', () => {
    assert.equal(effectivePostStopChoice('auto', 'streaming', 'local'), 'keep_quick');
    assert.equal(effectivePostStopChoice('auto', 'chunked', 'groq'), 'ask');
  });

  test('auto on the nemotron engine highlights nothing', () => {
    // Nemotron resolves auto to the offline final — a better draft that no
    // visible radio represents; highlighting keep_quick would mislabel it.
    assert.equal(effectivePostStopChoice('auto', 'streaming', 'nemotron'), '');
    assert.equal(effectivePostStopChoice('auto', 'chunked', 'nemotron'), '');
  });

  test('effectivePostStopChoice hides the radio on native', () => {
    assert.equal(effectivePostStopChoice('auto', 'chunked', 'native'), '');
  });

  test('explicit choices highlight themselves on every engine', () => {
    assert.equal(effectivePostStopChoice('keep_quick', 'chunked', 'nemotron'), 'keep_quick');
    assert.equal(effectivePostStopChoice('auto_improve', 'streaming', 'local'), 'auto_improve');
    assert.equal(effectivePostStopChoice('ask', 'streaming', 'groq'), 'ask');
    assert.equal(effectivePostStopChoice(undefined, 'streaming', 'local'), '');
  });
});

describe('transcriptionModelLabel', () => {
  test('names each engine and its model', () => {
    assert.equal(
      transcriptionModelLabel({
        engine: 'nemotron',
        model_id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
      }),
      'Nemotron 3.5 0.6B · Q4',
    );
    assert.equal(
      transcriptionModelLabel({ engine: 'local', model_id: 'large-v3-turbo' }),
      'WhisperX · large-v3-turbo',
    );
    assert.equal(
      transcriptionModelLabel({ engine: 'groq', model_id: 'whisper-large-v3' }),
      'Groq · whisper-large-v3',
    );
  });

  test('shortens every Nemotron quant like the sidebar picker does', () => {
    for (const [id, quant] of [
      ['nemotron-3.5-asr-streaming-0.6b-Q4_K_M', 'Q4'],
      ['nemotron-3.5-asr-streaming-0.6b-Q5_K_M', 'Q5'],
      ['nemotron-3.5-asr-streaming-0.6b-Q8_0', 'Q8'],
    ]) {
      assert.equal(
        transcriptionModelLabel({ engine: 'nemotron', model_id: id }),
        `Nemotron 3.5 0.6B · ${quant}`,
      );
    }
  });

  test('transcriptionModelLabel names native models', () => {
    assert.equal(
      transcriptionModelLabel({ engine: 'native', model_id: 'parakeet-tdt-0.6b-v3-Q5_K_M' }),
      'Parakeet TDT 0.6B v3 · Q5',
    );
    assert.equal(
      transcriptionModelLabel({ engine: 'native', model_id: 'gigaam-v3-e2e-rnnt-Q8_0' }),
      'GigaAM v3 e2e-RNNT · Q8',
    );
  });

  test('derives the engine for meetings saved before the engine field', () => {
    // The offline method only ever belongs to the Nemotron replay.
    assert.equal(
      transcriptionModelLabel({ method: 'offline', model_id: 'nemotron-3.5-x-Q4_K_M' }),
      'Nemotron 3.5 0.6B · Q4',
    );
    // Groq is the only engine whose ids carry the whisper- prefix.
    assert.equal(
      transcriptionModelLabel({ method: 'final', model_id: 'whisper-large-v3-turbo' }),
      'Groq · whisper-large-v3-turbo',
    );
    // A bare size is a local WhisperX model.
    assert.equal(
      transcriptionModelLabel({ method: 'final', model_id: 'large-v3-turbo' }),
      'WhisperX · large-v3-turbo',
    );
  });

  test('returns nothing to render when no provenance exists', () => {
    assert.equal(transcriptionModelLabel(undefined), '');
    assert.equal(transcriptionModelLabel(null), '');
    assert.equal(transcriptionModelLabel({}), '');
    assert.equal(transcriptionModelLabel({ engine: '', model_id: '' }), '');
  });

  test('an unknown engine still surfaces the saved model', () => {
    assert.equal(
      transcriptionModelLabel({ engine: 'mystery', model_id: 'some-model' }),
      'some-model',
    );
  });
});
