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

export function formatDuration(value) {
  const seconds = Math.max(0, Math.round(Number(value) || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, '0')}:${String(rest).padStart(2, '0')}`
    : `${minutes}:${String(rest).padStart(2, '0')}`;
}

export function displayModel(modelName, modelId, translate, fallbackKey = 'common.no') {
  const value = modelName || modelId;
  if (value === 'openrouter/free') return translate('openrouter.randomModel');
  return value || translate(fallbackKey);
}

export function formatBytes(value, translate) {
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(2)} ${translate('unit.gib')}`;
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} ${translate('unit.mib')}`;
  return `${Math.round(value / 1024)} ${translate('unit.kib')}`;
}

export function mask(v) {
  if (!v) return '';
  if (v.length <= 8) return `${v.slice(0, 2)}••••`;
  return `${v.slice(0, 4)}••••${v.slice(-4)}`;
}
