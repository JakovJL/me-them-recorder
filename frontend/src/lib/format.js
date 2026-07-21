export function _hhmmss(seconds) {
  const s = Math.floor(seconds);
  return `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

export function formatDateTime(value, activeLocale) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat(activeLocale === 'ru' ? 'ru-RU' : 'en-US', {
    day: 'numeric', month: 'long', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  }).format(date);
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
