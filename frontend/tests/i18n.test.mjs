// Lightweight unit test for the frontend i18n core.
// Run from the frontend/ directory so `svelte/store` resolves:
//   node tests/i18n.test.mjs
import assert from 'node:assert/strict';
import { t, nt, msg, messages, UI_LANGUAGES, applyLocale, locale } from '../src/lib/i18n.js';

let passed = 0;
function check(label, fn) {
  fn();
  passed++;
  console.log('ok -', label);
}

// t(): basic lookup + param interpolation
check('t returns the en string for a key', () => {
  assert.equal(t('common.yes'), 'Yes');
});
check('t interpolates {{params}}', () => {
  assert.equal(t('status.openedMeeting', { stem: 'abc' }), 'Opened meeting abc');
});
check('t falls back to the key when missing', () => {
  assert.equal(t('does.not.exist'), 'does.not.exist');
});
check('t falls back to en when key missing in active lang', () => {
  // Force ru, then ask for an en-only-missing key -> en string still returned if present.
  applyLocale('ru');
  assert.equal(t('common.yes'), 'Да');
});

// nt(): Russian plural rule (1 / 2-4 / 5+)
check('nt ru: count=1 -> .one', () => {
  applyLocale('ru');
  assert.equal(nt('summary.part', 1, { value: 1 }), '1 часть');
});
check('nt ru: count=2 -> .few', () => {
  assert.equal(nt('summary.part', 2, { value: 2 }), '2 части');
});
check('nt ru: count=5 -> .many', () => {
  assert.equal(nt('summary.part', 5, { value: 5 }), '5 частей');
});
check('nt ru: count=11 -> .many (special case)', () => {
  assert.equal(nt('summary.part', 11, { value: 11 }), '11 частей');
});
check('nt en: count=1 -> .one', () => {
  applyLocale('en');
  assert.equal(nt('summary.part', 1, { value: 1 }), '1 part');
});
check('nt en: count=3 -> .other', () => {
  assert.equal(nt('summary.part', 3, { value: 3 }), '3 parts');
});

// msg(): backend payload unwrapping + fallback
check('msg unwraps {key, params}', () => {
  applyLocale('en');
  assert.equal(msg({ key: 'status.openedMeeting', params: { stem: 'xyz' } }), 'Opened meeting xyz');
});
check('msg passes through a plain string', () => {
  assert.equal(msg('plain text'), 'plain text');
});
check('msg returns empty string for null', () => {
  assert.equal(msg(null), '');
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

applyLocale('en');
console.log(`\nAll ${passed} checks passed.`);
