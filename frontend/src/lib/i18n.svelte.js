import { translate, translatePlural, translateMsg, UI_LANGUAGES, messages } from './i18n.js';

let locale = $state('en');

export function t(key, params) {
  return translate(locale, key, params);
}

export function nt(key, count, params) {
  return translatePlural(locale, key, count, params);
}

export function msg(payload, fallbackKey) {
  return translateMsg(locale, payload, fallbackKey);
}

export function getLanguage() {
  return locale;
}

export function setLanguage(v) {
  if (UI_LANGUAGES.some((l) => l.key === v)) locale = v;
}

export function applyLocale(v) {
  setLanguage(v);
  if (typeof document !== 'undefined') document.documentElement.lang = v;
}

export function initLocale(v) {
  applyLocale(v ?? 'en');
}

export function initI18n(v) {
  initLocale(v);
}

export { UI_LANGUAGES, messages };
