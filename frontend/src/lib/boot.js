// Startup boot steps for the right-sidebar stage card.
//
// Each step maps to a real milestone of bridge.init(): the pywebview bridge
// connecting, the initial state snapshot applied, and the event poll loop
// running. The card shows exactly while the app is genuinely starting — it
// is never a decorative fake load, and it disappears the moment the first
// poll cycle owns the UI.
export const BOOT_STEPS = ['bridge', 'state', 'events'];

/**
 * Per-step render state from the milestone flags.
 * Steps before the first unfinished one are 'done', the first unfinished
 * one is 'active' (its spinner owns the eye), later ones stay 'idle'.
 */
export function bootStepStates(flags) {
  let activeSeen = false;
  return BOOT_STEPS.map((key) => {
    if (flags && flags[key]) return 'done';
    if (!activeSeen) {
      activeSeen = true;
      return 'active';
    }
    return 'idle';
  });
}

/** True once every startup milestone has landed. */
export function bootComplete(flags) {
  return BOOT_STEPS.every((key) => Boolean(flags && flags[key]));
}
