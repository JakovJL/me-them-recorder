// Stable per-meeting look for history rows: a tiny FNV-1a hash of the
// meeting stem picks a hue (0-9) and a glyph (0-7), so each meeting owns
// the same color and icon across visits, sorts, and restarts. Pure and
// node-testable; HistoryView maps the indexes to CSS classes and icons.
export const MEETING_HUES = 10;
export const MEETING_GLYPH_KINDS = 8;

export function meetingVisual(stem) {
  const text = String(stem ?? '');
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return {
    hue: hash % MEETING_HUES,
    glyph: Math.floor(hash / MEETING_HUES) % MEETING_GLYPH_KINDS,
  };
}
