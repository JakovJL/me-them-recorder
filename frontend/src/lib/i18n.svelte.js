import { derived, get, writable } from 'svelte/store';
import { translate, translatePlural, translateMsg, UI_LANGUAGES, messages } from './i18n.js';

export const locale = writable('en');

// Components use the auto-subscribed $t/$nt/$msg values. Keeping the active
// locale as an explicit store dependency lets Svelte invalidate every
// translated expression when the user switches language at runtime.
export const t = derived(locale, ($locale) => (key, params) => (
  translate($locale, key, params)
));

export const nt = derived(locale, ($locale) => (key, count, params) => (
  translatePlural($locale, key, count, params)
));

export const msg = derived(locale, ($locale) => (payload, fallbackKey) => (
  translateMsg($locale, payload, fallbackKey)
));

// Non-component modules cannot use Svelte's $store syntax, so they translate
// imperatively at the boundary where a short-lived notification is created.
export function tNow(key, params) {
  return translate(get(locale), key, params);
}

export function msgNow(payload, fallbackKey) {
  return translateMsg(get(locale), payload, fallbackKey);
}

export function getLanguage() {
  return get(locale);
}

export function setLanguage(v) {
  if (UI_LANGUAGES.some((l) => l.key === v)) locale.set(v);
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
