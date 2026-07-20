// Lightweight unit test for the frontend i18n core (pure, node-runnable).
// Run from the frontend/ directory:
//   node tests/i18n.test.mjs
import assert from 'node:assert/strict';
import { translate, translatePlural, translateMsg, messages, UI_LANGUAGES } from '../src/lib/i18n.js';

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

console.log(`\nAll ${passed} checks passed.`);
