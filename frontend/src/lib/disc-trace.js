// The conversation disc's trace: who spoke when, as two rings of level slots
// that always hold the whole recording in one turn. When the capture clock
// completes the turn, the trace folds to half and one turn covers twice the
// time. Pure data — no DOM, no stores — so the folding, the bridging of
// missed paints and the redraw from the backend's history are testable.

export const DISC_SLOTS = 720;
// A gap longer than this between two updates is not painted over with the
// current level: nobody saw that stretch, the host restores it instead.
export const DISC_MAX_BRIDGE_SECONDS = 3;
// The local clock snaps to a backend tick once they differ by more than this.
export const DISC_CLOCK_DRIFT_SECONDS = 1.5;

const clamp01 = (value) => Math.max(0, Math.min(1, Number(value) || 0));

/** Meter level 0..1 → drawn height 0..1: quiet speech stays visible. */
export function discLevel(value) {
  return Math.pow(clamp01(value), 0.7);
}

export function createDiscTrace(revolution = 300, slots = DISC_SLOTS) {
  return {
    slots,
    revolution,          // seconds one turn covers before the first fold
    turn: revolution,    // seconds one turn covers now
    seconds: 0,          // captured seconds
    me: new Array(slots).fill(0),
    them: new Array(slots).fill(0),
  };
}

/** Empty both rings and put the clock at `seconds` (the turn grows to fit). */
export function resetDiscTrace(trace, seconds = 0) {
  trace.me.fill(0);
  trace.them.fill(0);
  trace.seconds = Math.max(0, Number(seconds) || 0);
  trace.turn = trace.revolution;
  while (trace.seconds >= trace.turn) trace.turn *= 2;
}

/** Keep the louder of each pair of slots: the whole trace fits the first half. */
export function foldDiscTrace(trace) {
  const half = trace.slots / 2;
  for (const ring of [trace.me, trace.them]) {
    for (let i = 0; i < half; i += 1) ring[i] = Math.max(ring[i * 2], ring[i * 2 + 1]);
    ring.fill(0, half);
  }
  trace.turn *= 2;
}

/** Where the needle stands, in slots (fractional, 0..slots). */
export function discTracePosition(trace) {
  return Math.min(trace.slots, (trace.seconds / trace.turn) * trace.slots);
}

function slotOf(trace) {
  return Math.min(trace.slots - 1, Math.floor((trace.seconds / trace.turn) * trace.slots));
}

/**
 * Move the capture clock by `dt` seconds and write the current levels
 * (already on the drawn scale). `tick` is a fresh backend clock value, or
 * null when none arrived: it corrects the local clock once they drift apart.
 * Returns how many times the trace folded.
 */
export function advanceDiscTrace(trace, dt, me, them, tick = null) {
  const before = slotOf(trace);
  const previous = trace.seconds;
  trace.seconds += Math.max(0, Number(dt) || 0);
  if (tick !== null && Number.isFinite(tick)
    && Math.abs(trace.seconds - tick) > DISC_CLOCK_DRIFT_SECONDS) {
    trace.seconds = Math.max(0, tick);
  }
  let folds = 0;
  while (trace.seconds >= trace.turn) {
    foldDiscTrace(trace);
    folds += 1;
  }
  const slot = slotOf(trace);
  const jump = trace.seconds - previous;
  const bridged = folds === 0 && jump >= 0 && jump <= DISC_MAX_BRIDGE_SECONDS;
  for (let i = bridged ? Math.min(before, slot) : slot; i <= slot; i += 1) {
    if (me > trace.me[i]) trace.me[i] = me;
    if (them > trace.them[i]) trace.them[i] = them;
  }
  return folds;
}

/**
 * Redraw the whole trace from the backend's level history: one value 0–100
 * per `step` seconds for each channel. `elapsedNow` is the capture clock at
 * the moment of the redraw. Returns the captured seconds it settled on.
 */
export function loadDiscEnvelope(trace, envelope, elapsedNow = 0) {
  const step = Number(envelope?.step) > 0 ? Number(envelope.step) : 1;
  const mine = Array.isArray(envelope?.me) ? envelope.me : [];
  const theirs = Array.isArray(envelope?.them) ? envelope.them : [];
  const total = Math.max(Number(elapsedNow) || 0, mine.length * step, theirs.length * step);
  resetDiscTrace(trace, total);
  const perSecond = trace.slots / trace.turn;
  const place = (source, ring) => {
    for (let i = 0; i < source.length; i += 1) {
      const value = discLevel((Number(source[i]) || 0) / 100);
      if (value <= 0) continue;
      const first = Math.min(trace.slots - 1, Math.floor(i * step * perSecond));
      const last = Math.min(trace.slots - 1, Math.max(first, Math.ceil((i + 1) * step * perSecond) - 1));
      for (let slot = first; slot <= last; slot += 1) {
        if (value > ring[slot]) ring[slot] = value;
      }
    }
  };
  place(mine, trace.me);
  place(theirs, trace.them);
  return total;
}
