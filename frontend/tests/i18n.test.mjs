// Lightweight unit test for the frontend i18n core (pure, node-runnable).
// Run from the frontend/ directory:
//   node tests/i18n.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { translate, translatePlural, translateMsg, messages, UI_LANGUAGES } from '../src/lib/i18n.js';
import {
  t as reactiveT,
  msg as reactiveMsg,
  getLanguage,
  setLanguage,
} from '../src/lib/i18n.svelte.js';
import {
  resetRecordingUi,
  settings,
  status,
  transcript,
  liveTranscript,
  level,
  channelHealth,
  captureWarning,
  recState,
  hasWav,
  hasTranscript,
  transcriptSaveState,
  transcriptionState,
  transcriptionError,
  analysis,
  analysisState,
  analysisError,
  questionState,
  questionError,
  questionHistory,
  recordingElapsed,
  currentMeeting,
  view,
} from '../src/lib/store.js';

let passed = 0;
function check(label, fn) {
  fn();
  passed++;
  console.log('ok -', label);
}

// translate(): basic lookup + param interpolation (explicit locale)
check('translate("en") returns the en string for a key', () => {
  assert.equal(translate('en', 'common.yes'), 'Yes');
});
check('translate("ru") returns the ru string for a key', () => {
  assert.equal(translate('ru', 'common.yes'), 'Да');
});
check('translate en interpolates {{params}}', () => {
  assert.equal(translate('en', 'status.openedMeeting', { stem: 'abc' }), 'Opened meeting abc');
});
check('translate ru interpolates {{params}}', () => {
  assert.equal(translate('ru', 'status.openedMeeting', { stem: 'abc' }), 'Статус: открыта встреча abc');
});
check('translate falls back to the key when missing', () => {
  assert.equal(translate('en', 'does.not.exist'), 'does.not.exist');
});
check('translate falls back to en when key missing in active lang', () => {
  assert.equal(translate('ru', 'common.yes'), 'Да');
});

// translatePlural(): Russian plural rule (1 / 2-4 / 5+)
check('translatePlural ru: count=1 -> .one', () => {
  assert.equal(translatePlural('ru', 'summary.part', 1, { value: 1 }), '1 часть');
});
check('translatePlural ru: count=2 -> .few', () => {
  assert.equal(translatePlural('ru', 'summary.part', 2, { value: 2 }), '2 части');
});
check('translatePlural ru: count=5 -> .many', () => {
  assert.equal(translatePlural('ru', 'summary.part', 5, { value: 5 }), '5 частей');
});
check('translatePlural ru: count=11 -> .many (special case)', () => {
  assert.equal(translatePlural('ru', 'summary.part', 11, { value: 11 }), '11 частей');
});
check('translatePlural en: count=1 -> .one', () => {
  assert.equal(translatePlural('en', 'summary.part', 1, { value: 1 }), '1 part');
});
check('translatePlural en: count=3 -> .other', () => {
  assert.equal(translatePlural('en', 'summary.part', 3, { value: 3 }), '3 parts');
});

// translateMsg(): backend payload unwrapping + fallback
check('translateMsg unwraps {key, params}', () => {
  assert.equal(translateMsg('en', { key: 'status.openedMeeting', params: { stem: 'xyz' } }), 'Opened meeting xyz');
});
check('translateMsg passes through a plain string', () => {
  assert.equal(translateMsg('en', 'plain text'), 'plain text');
});
check('translateMsg returns empty string for null', () => {
  assert.equal(translateMsg('en', null), '');
});
check('translateMsg uses fallbackKey on null', () => {
  assert.equal(translateMsg('en', null, 'common.yes'), 'Yes');
});
check('translateMsg renders a backend warning list', () => {
  assert.equal(
    translateMsg('en', [
      { key: 'warn.micNotRecorded' },
      { key: 'warn.themNotRecorded' },
    ]),
    'Microphone not recording; the transcript will be incomplete. · System audio not recorded; the transcript contains only the microphone.',
  );
});
check('translateMsg treats an empty warning list as absent', () => {
  assert.equal(translateMsg('en', []), '');
});

// dictionary completeness sanity
check('UI_LANGUAGES lists en and ru', () => {
  assert.deepEqual(UI_LANGUAGES.map((l) => l.key), ['en', 'ru']);
});
check('en and ru key sets are identical', () => {
  const enKeys = Object.keys(messages.en).sort();
  const ruKeys = Object.keys(messages.ru).sort();
  assert.deepEqual(enKeys, ruKeys);
});

// ui_language round-trip: the selected UI language must drive every lookup.
check('ui_language round-trip: en yields en strings', () => {
  const lang = 'en';
  assert.equal(translate(lang, 'settings.interfaceLanguage'), 'Interface language');
  assert.equal(translate(lang, 'common.yes'), 'Yes');
});
check('ui_language round-trip: ru yields ru strings', () => {
  const lang = 'ru';
  assert.equal(translate(lang, 'settings.interfaceLanguage'), 'Язык интерфейса');
  assert.equal(translate(lang, 'common.yes'), 'Да');
});
check('ui_language round-trip: a key resolves symmetrically in both locales', () => {
  const key = 'settings.interfaceLanguageDesc';
  // Both locales define the key and the strings differ (localized, not a fallback).
  assert.notEqual(translate('en', key), translate('ru', key));
  assert.equal(translate('en', key), 'Language of the app interface.');
  assert.equal(translate('ru', key), 'Язык интерфейса приложения.');
});

// key symmetry: every en key has a ru counterpart and vice versa (incl. aliases)
check('key symmetry: en⊆ru and ru⊆en', () => {
  const enKeys = new Set(Object.keys(messages.en));
  const ruKeys = new Set(Object.keys(messages.ru));
  for (const k of enKeys) assert.ok(ruKeys.has(k), `ru missing key: ${k}`);
  for (const k of ruKeys) assert.ok(enKeys.has(k), `en missing key: ${k}`);
});

check('backend literal message keys exist in both dictionaries', () => {
  for (const relativePath of ['../../gui/web_api.py', '../../credentials.py']) {
    const source = readFileSync(new URL(relativePath, import.meta.url), 'utf8');
    for (const match of source.matchAll(/_msg\(\s*['"]([^'"]+)['"]/g)) {
      assert.ok(messages.en[match[1]], `en missing backend key: ${match[1]}`);
      assert.ok(messages.ru[match[1]], `ru missing backend key: ${match[1]}`);
    }
  }
});

check('English bootstrap state has no Russian device placeholder flash', () => {
  const bootstrap = get(settings);
  assert.equal(bootstrap.ui_language, 'en');
  assert.ok(bootstrap.mic_values.every(({ name }) => !/[\u0410-\u042f\u0430-\u044fЁё]/.test(name)));
  assert.ok(bootstrap.loopback_values.every(({ name }) => !/[\u0410-\u042f\u0430-\u044fЁё]/.test(name)));
});

// Runtime reactivity: components consume $t/$msg, so replacing the locale must
// publish a new translator rather than relying on hidden function state.
check('reactive translator store switches from en to ru at runtime', () => {
  setLanguage('en');
  assert.equal(get(reactiveT)('sidebar.recording'), 'Record');
  setLanguage('ru');
  assert.equal(get(reactiveT)('sidebar.recording'), 'Запись');
  assert.equal(getLanguage(), 'ru');
});
check('reactive message store retranslates an existing payload', () => {
  const payload = { key: 'error.noActiveRecording' };
  setLanguage('en');
  assert.equal(get(reactiveMsg)(payload), 'No active recording.');
  setLanguage('ru');
  assert.equal(get(reactiveMsg)(payload), 'Нет активной записи.');
});

// nt() Russian plural rule for keyless counts: 1 / 2-4 / 5+ (incl. 11, 21, 22)
check('ru plural rule: 1 -> .one', () => {
  assert.equal(translatePlural('ru', 'summary.part', 1, { value: 1 }), '1 часть');
});
check('ru plural rule: 2-4 -> .few', () => {
  assert.equal(translatePlural('ru', 'summary.part', 2, { value: 2 }), '2 части');
  assert.equal(translatePlural('ru', 'summary.part', 3, { value: 3 }), '3 части');
  assert.equal(translatePlural('ru', 'summary.part', 4, { value: 4 }), '4 части');
});
check('ru plural rule: 5+ -> .many', () => {
  assert.equal(translatePlural('ru', 'summary.part', 5, { value: 5 }), '5 частей');
  assert.equal(translatePlural('ru', 'summary.part', 11, { value: 11 }), '11 частей');
  assert.equal(translatePlural('ru', 'summary.part', 21, { value: 21 }), '21 часть');
  assert.equal(translatePlural('ru', 'summary.part', 22, { value: 22 }), '22 части');
});

check('new recording clears stale UI artifacts', () => {
  settings.update((value) => ({ ...value, mode: 'call' }));
  recState.set('idle');
  transcriptionState.set('ready');
  analysisState.set('ready');
  questionState.set('ready');
  status.set({ key: 'status.savedSegments', params: { count: 1 } });
  transcript.set([{ start: 0, speaker: 'me', text: 'old' }]);
  liveTranscript.set([{ start: 0, speaker: 'me', text: 'old live' }]);
  level.set(0.8);
  channelHealth.set({ mode: 'call', me: { state: 'ok' }, them: { state: 'missing' } });
  captureWarning.set([{ key: 'warn.themNotRecorded' }]);
  hasWav.set(true);
  hasTranscript.set(true);
  transcriptSaveState.set('saved');
  transcriptionError.set({ key: 'error.unexpected' });
  analysis.set({ summary: 'old' });
  analysisError.set({ key: 'error.unexpected' });
  questionError.set({ key: 'error.unexpected' });
  questionHistory.set([{ question: 'old' }]);
  recordingElapsed.set(8);
  currentMeeting.set({ stem: 'old' });
  view.set('transcript');

  assert.equal(resetRecordingUi(), true);
  assert.equal(get(recordingElapsed), 0);
  assert.equal(get(captureWarning), '');
  assert.deepEqual(get(transcript), []);
  assert.deepEqual(get(channelHealth), { mode: 'call', me: null, them: null });
  assert.equal(get(hasWav), false);
  assert.equal(get(hasTranscript), false);
  assert.equal(get(analysis), null);
  assert.deepEqual(get(questionHistory), []);
  assert.equal(get(currentMeeting), null);
  assert.equal(get(view), 'recorder');
});

check('stage-panel keys exist in both locales and resultMeta interpolates', () => {
  for (const lang of ['en', 'ru']) {
    for (const key of [
      'rightbar.idleTitle', 'rightbar.idleHint', 'rightbar.wavReady',
      'rightbar.resultMeta', 'rightbar.transcribeProgress',
    ]) {
      assert.notEqual(translate(lang, key), key, `${key} must be defined for ${lang}`);
    }
  }
  assert.match(
    translate('en', 'rightbar.resultMeta', { count: 3, mode: 'Call', duration: '1:02' }),
    /3/,
    'resultMeta must interpolate count',
  );
});

check('rightbar keys retired by the stage panel are removed from both locales', () => {
  for (const lang of ['en', 'ru']) {
    for (const key of [
      'rightbar.startRecording', 'rightbar.useButtons', 'rightbar.creatingWav',
      'rightbar.processing', 'rightbar.micAndSystem', 'rightbar.processingTitle',
      'rightbar.results', 'rightbar.useLastWav', 'rightbar.saveFormatHint',
      'rightbar.transcribeHint',
    ]) {
      assert.equal(translate(lang, key), key, `${key} must be removed from ${lang}`);
    }
  }
});

console.log(`\nAll ${passed} checks passed.`);
