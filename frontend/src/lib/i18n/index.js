import { interpolate } from './interpolate.js';
import { pluralCategory } from './plural.js';
import en from './locales/en.js';
import ru from './locales/ru.js';
import de from './locales/de.js';

export const UI_LANGUAGES = [
  { key: 'en', label: 'English' },
  { key: 'ru', label: 'Русский' },
  { key: 'de', label: 'Deutsch' },
];

const PLURAL_ALIASES = [
  ['summary.part', 'summary.partOne', 'summary.partFew', 'summary.partMany'],
  ['summary.request', 'summary.requestOne', 'summary.requestFew', 'summary.requestMany'],
];

for (const table of [en, ru, de]) {
  for (const [base, one, few, many] of PLURAL_ALIASES) {
    table[`${base}.one`] = table[one];
    table[`${base}.few`] = table[few];
    table[`${base}.many`] = table[many];
    table[`${base}.other`] = table[many];
  }
}

export const messages = { en, ru, de };

function resolveLang(locale) {
  return messages[locale] ? locale : 'en';
}

export function translate(locale, key, params) {
  const lang = resolveLang(locale);
  const table = messages[lang] || messages.en;
  const value = table[key];
  if (value === undefined) {
    if (lang !== 'en' && messages.en[key] !== undefined) {
      return interpolate(messages.en[key], params);
    }
    return key;
  }
  return interpolate(value, params);
}

export function translatePlural(locale, key, count, params) {
  const p = { ...(params || {}), value: count };
  const lang = resolveLang(locale);
  const suffix = '.' + pluralCategory(lang, count);
  return translate(locale, key + suffix, p);
}

export function translateMsg(locale, payload, fallbackKey) {
  if (Array.isArray(payload)) {
    const rendered = payload
      .map((item) => translateMsg(locale, item))
      .filter(Boolean)
      .join(' · ');
    return rendered || (fallbackKey ? translate(locale, fallbackKey) : '');
  }
  if (payload && typeof payload === 'object' && payload.key) {
    return translate(locale, payload.key, payload.params || {});
  }
  if (typeof payload === 'string') return payload;
  if (fallbackKey) return translate(locale, fallbackKey);
  return '';
}
