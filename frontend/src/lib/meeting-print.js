// A meeting's picture — who spoke when — as arcs of a small disc.
//
// The backend sends two rings of digits (`outer`: the user and unattributed
// lines, `inner`: them), one digit 0–9 per equal slice of the meeting. Pure
// geometry here: no stores, no DOM.

const TAU = Math.PI * 2;
const TOP = -Math.PI / 2;

/** Digits → strengths 0..3 (0 silent, 3 = the slice is mostly speech). */
export function printRing(text) {
  if (typeof text !== 'string' || !/^[0-9]+$/.test(text)) return [];
  return Array.from(text, (digit) => {
    const value = Number(digit);
    if (value === 0) return 0;
    return value <= 3 ? 1 : value <= 6 ? 2 : 3;
  });
}

/** True when the print has at least one ring with speech on it. */
export function printHasSpeech(print) {
  return printRing(print?.outer).some(Boolean) || printRing(print?.inner).some(Boolean);
}

function point(cx, cy, radius, angle) {
  return `${(cx + Math.cos(angle) * radius).toFixed(2)} ${(cy + Math.sin(angle) * radius).toFixed(2)}`;
}

/**
 * One SVG path per strength for a ring: consecutive slices of the same
 * strength join into a single arc. Clockwise from 12 o'clock, like the
 * recorder disc.
 */
export function ringPaths(text, cx, cy, radius) {
  const ring = printRing(text);
  const paths = { 1: '', 2: '', 3: '' };
  const count = ring.length;
  if (!count) return paths;
  const arc = (from, to, strength) => {
    const start = TOP + (TAU * from) / count;
    const end = TOP + (TAU * to) / count;
    const span = end - start;
    if (span >= TAU - 1e-6) {
      // A full turn has no distinct endpoints: draw it as two halves.
      const half = start + Math.PI;
      paths[strength] += `M${point(cx, cy, radius, start)}A${radius} ${radius} 0 0 1 ${point(cx, cy, radius, half)}`
        + `A${radius} ${radius} 0 0 1 ${point(cx, cy, radius, start)}`;
      return;
    }
    paths[strength] += `M${point(cx, cy, radius, start)}A${radius} ${radius} 0 ${span > Math.PI ? 1 : 0} 1 ${point(cx, cy, radius, end)}`;
  };
  let runStart = 0;
  for (let i = 1; i <= count; i += 1) {
    if (i < count && ring[i] === ring[runStart]) continue;
    if (ring[runStart]) arc(runStart, i, ring[runStart]);
    runStart = i;
  }
  return paths;
}

/**
 * Everything `MeetingDisc` draws for one meeting in a `size` box: the two
 * rings (one wide ring when nobody spoke as "them").
 */
export function meetingDiscGeometry(print, size = 40) {
  const c = size / 2;
  const hasInner = printRing(print?.inner).some(Boolean);
  const outerRadius = size * (hasInner ? 0.415 : 0.375);
  const innerRadius = size * 0.31;
  const width = size * (hasInner ? 0.08 : 0.125);
  return {
    center: c,
    plate: size * 0.4875,
    hub: size * 0.235,
    width,
    outer: { radius: outerRadius, paths: ringPaths(print?.outer, c, c, outerRadius) },
    inner: hasInner ? { radius: innerRadius, paths: ringPaths(print?.inner, c, c, innerRadius) } : null,
  };
}
