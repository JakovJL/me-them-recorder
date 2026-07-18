export function _hhmmss(seconds) {
  const s = Math.floor(seconds);
  return `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

/** Parse an "HH:MM:SS" (or "MM:SS") string back into seconds. Returns NaN on garbage. */
export function parseTimestamp(value) {
  if (typeof value !== 'string') return NaN;
  const parts = value.trim().split(':').map((part) => parseInt(part, 10));
  if (parts.some((part) => Number.isNaN(part))) return NaN;
  while (parts.length < 3) parts.unshift(0);
  const [hours, minutes, seconds] = parts;
  if (minutes < 0 || minutes > 59 || seconds < 0 || seconds > 59) return NaN;
  return hours * 3600 + minutes * 60 + seconds;
}
