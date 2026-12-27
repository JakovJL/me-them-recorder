// Single source of truth for mapping the app's ui_language codes to the Intl
// locales used by every date/number formatter (history list, calendar labels,
// update dialog). Keeping it here means a date is always rendered in the
// interface language, not an English fallback for locales outside en/ru.
const INTL_LOCALES = {
  en: 'en-US', ru: 'ru-RU', de: 'de-DE', es: 'es-ES', fr: 'fr-FR',
  pt: 'pt-BR', zh: 'zh-CN', ja: 'ja-JP', ko: 'ko-KR', tr: 'tr-TR',
  it: 'it-IT', pl: 'pl-PL', uk: 'uk-UA', id: 'id-ID', vi: 'vi-VN',
};

export function intlLocale(locale) {
  return INTL_LOCALES[locale] || 'en-US';
}

export function _hhmmss(seconds) {
  const s = Math.floor(seconds);
  return `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

export function timestampSeconds(value) {
  if (typeof value === 'number') return Number.isFinite(value) && value >= 0 ? value : null;
  if (typeof value !== 'string') return null;
  let text = value.trim();
  if (text.startsWith('[') && text.endsWith(']')) text = text.slice(1, -1).trim();
  if (/^\d+(?:\.\d+)?$/.test(text)) {
    const seconds = Number(text);
    return Number.isFinite(seconds) ? seconds : null;
  }
  const parts = text.split(':').map((part) => part.trim());
  if (![2, 3].includes(parts.length)) return null;
  if (!parts.slice(0, -1).every((part) => /^\d+$/.test(part))
    || !/^\d+(?:\.\d+)?$/.test(parts.at(-1))) return null;
  const numbers = parts.map(Number);
  if (numbers.at(-1) >= 60 || (numbers.length === 3 && numbers[1] >= 60)) return null;
  const seconds = numbers.reduce((total, part) => total * 60 + part, 0);
  return Number.isFinite(seconds) ? seconds : null;
}

// The recorder readout, as HH:MM:SS. While capture is live it is a clock, so it
// floors — a second must never show before it has elapsed. Once capture closes
// the same field shows the meeting's duration, and it rounds exactly like
// ``formatDuration`` so the readout and the sidebar cannot disagree by a second
// (166.9 s must read 2:47 on both, not 00:02:46 next to 2:47).
export function recordingReadout(seconds, capturing) {
  const value = Math.max(0, Number(seconds) || 0);
  return _hhmmss(capturing ? value : Math.round(value));
}

const dateTimeFormatters = new Map();

export function formatDateTime(value, activeLocale) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const resolvedLocale = intlLocale(activeLocale);
  let formatter = dateTimeFormatters.get(resolvedLocale);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(resolvedLocale, {
      day: 'numeric', month: 'long', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    });
    dateTimeFormatters.set(resolvedLocale, formatter);
  }
  return formatter.format(date);
}

const dayFormatters = new Map();

// "Wednesday, December 23"; the year appears only when it is not this one.
export function formatDay(date, activeLocale, now = new Date()) {
  const resolvedLocale = intlLocale(activeLocale);
  const withYear = date.getFullYear() !== now.getFullYear();
  const key = `${resolvedLocale}|${withYear}`;
  let formatter = dayFormatters.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(resolvedLocale, {
      weekday: 'long', day: 'numeric', month: 'long', ...(withYear ? { year: 'numeric' } : {}),
    });
    dayFormatters.set(key, formatter);
  }
  const text = formatter.format(date);
  return text.charAt(0).toLocaleUpperCase(resolvedLocale) + text.slice(1);
}

export function formatTimeOfDay(date, activeLocale) {
  return new Intl.DateTimeFormat(intlLocale(activeLocale), { hour: '2-digit', minute: '2-digit' }).format(date);
}

export function formatDuration(value) {
  const seconds = Math.max(0, Math.round(Number(value) || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, '0')}:${String(rest).padStart(2, '0')}`
    : `${minutes}:${String(rest).padStart(2, '0')}`;
}

// "31 min" / "1 h 12 min": a length that cannot be read as a time of day.
// Under a minute the clock form says more than "1 min".
export function formatLength(value, translate) {
  const seconds = Math.max(0, Math.round(Number(value) || 0));
  if (seconds < 60) return formatDuration(seconds);
  const minutes = Math.round(seconds / 60);
  return minutes < 60
    ? translate('share.file.minutes', { minutes })
    : translate('share.file.hours', { hours: Math.floor(minutes / 60), minutes: String(minutes % 60).padStart(2, '0') });
}

export function displayModel(modelName, modelId, translate, fallbackKey = 'common.no') {
  const value = modelName || modelId;
  if (value === 'openrouter/free') return translate('openrouter.randomModel');
  return value || translate(fallbackKey);
}

// Locale-aware number formatting shared by the byte/currency/token helpers:
// every formatter keeps its existing precision (the shape users know) and
// only the digits themselves follow the interface language (de 1,5 / en 1.5).
function localeNumber(value, activeLocale, digits) {
  const number = new Intl.NumberFormat(intlLocale(activeLocale), {
    minimumFractionDigits: digits.min,
    maximumFractionDigits: digits.max,
  });
  return number.format(value);
}

/**
 * Binary byte size with the number rendered in the active locale. Units stay
 * the binary KiB/MiB/GiB (1024 divisors, existing translations); precision is
 * the historical one: 2 digits in GiB, 1 in MiB, whole KiB.
 */
export function formatBytes(value, translate, activeLocale = 'en') {
  if (value >= 1024 ** 3) return `${localeNumber(value / 1024 ** 3, activeLocale, { min: 2, max: 2 })} ${translate('unit.gib')}`;
  if (value >= 1024 ** 2) return `${localeNumber(value / 1024 ** 2, activeLocale, { min: 1, max: 1 })} ${translate('unit.mib')}`;
  return `${localeNumber(Math.round(value / 1024), activeLocale, { min: 0, max: 0 })} ${translate('unit.kib')}`;
}

/**
 * Provider cost in USD, never converted: the currency is fixed, the number
 * follows the locale. Precision is the footer's rule — 3 decimals below a
 * cent, 2 otherwise.
 */
export function formatUsd(value, activeLocale = 'en') {
  const digits = value < 0.01 ? { min: 3, max: 3 } : { min: 2, max: 2 };
  return new Intl.NumberFormat(intlLocale(activeLocale), {
    style: 'currency', currency: 'USD',
    minimumFractionDigits: digits.min, maximumFractionDigits: digits.max,
  }).format(value);
}

/** Compact token total: "12.3k"-style thousands bucket, localized number. */
export function formatCompactThousands(value, activeLocale = 'en') {
  const number = Math.max(0, Number(value) || 0);
  if (number >= 1000) {
    return localeNumber(number / 1000, activeLocale, {
      min: 0, max: number >= 10000 ? 0 : 1,
    });
  }
  return localeNumber(Math.round(number), activeLocale, { min: 0, max: 0 });
}

/**
 * Case-folding for search: query and haystack must fold with the SAME locale
 * so the Turkish dotted I works ("İlk".toLocaleLowerCase('tr') → "ilk"
 * matches a typed "ilk", while host-locale folding yields "i̇lk" and misses).
 */
export function localeLower(text, activeLocale = 'en') {
  return String(text ?? '').toLocaleLowerCase(intlLocale(activeLocale));
}

export function mask(v) {
  if (!v) return '';
  if (v.length <= 8) return `${v.slice(0, 2)}••••`;
  return `${v.slice(0, 4)}••••${v.slice(-4)}`;
}
