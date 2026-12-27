// Levels of the recorder's sound check (before Start, nothing recorded).
//
// The backend publishes `sound_check_level` events per channel. System sound
// sends nothing at all while nothing plays, so a level that stops arriving
// falls back to zero instead of freezing at its last value.
import { writable } from 'svelte/store';

export const SOUND_CHECK_STALE_MS = 350;
// A microphone that delivers exact digital zeros this long is not merely
// quiet: it is muted, blocked by the Windows privacy switch, or not there.
export const MIC_DEAD_AFTER_MS = 5000;

const empty = () => ({ me: 0, them: 0, meDead: false, meSpectrum: null, themSpectrum: null });
export const soundCheck = writable(empty());

const timers = { me: null, them: null };
let meZeroSince = null;

function setMeDead(dead) {
  soundCheck.update((current) => (current.meDead === dead ? current : { ...current, meDead: dead }));
}

function setChannel(channel, level, spectrum = null) {
  const key = channel === 'me' ? 'meSpectrum' : 'themSpectrum';
  const bands = level && Array.isArray(spectrum) ? spectrum : null;
  soundCheck.update((current) => (
    current[channel] === level && current[key] === bands
      ? current : { ...current, [channel]: level, [key]: bands }
  ));
}

/** Fold one `sound_check_level` payload into the store. */
export function noteSoundCheckLevel(payload) {
  const channel = payload?.channel;
  if (channel !== 'me' && channel !== 'them') return;
  const level = Math.max(0, Math.min(1, Number(payload.level) || 0));
  setChannel(channel, level, payload.spectrum);
  if (channel === 'me') {
    if (payload.digital_silence) {
      const now = Date.now();
      if (meZeroSince === null) meZeroSince = now;
      if (now - meZeroSince >= MIC_DEAD_AFTER_MS) setMeDead(true);
    } else {
      meZeroSince = null;
      setMeDead(false);
    }
  }
  clearTimeout(timers[channel]);
  timers[channel] = level > 0
    ? setTimeout(() => setChannel(channel, 0), SOUND_CHECK_STALE_MS)
    : null;
}

/** The check closed: both channels read silent again. */
export function resetSoundCheck() {
  for (const channel of ['me', 'them']) {
    clearTimeout(timers[channel]);
    timers[channel] = null;
  }
  meZeroSince = null;
  soundCheck.set(empty());
}
