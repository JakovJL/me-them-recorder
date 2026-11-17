// Levels of the recorder's sound check (before Start, nothing recorded).
//
// The backend publishes `sound_check_level` events per channel. System sound
// sends nothing at all while nothing plays, so a level that stops arriving
// falls back to zero instead of freezing at its last value.
import { writable } from 'svelte/store';

export const SOUND_CHECK_STALE_MS = 350;

export const soundCheck = writable({ me: 0, them: 0 });

const timers = { me: null, them: null };

function setChannel(channel, level) {
  soundCheck.update((current) => (current[channel] === level ? current : { ...current, [channel]: level }));
}

/** Fold one `sound_check_level` payload into the store. */
export function noteSoundCheckLevel(payload) {
  const channel = payload?.channel;
  if (channel !== 'me' && channel !== 'them') return;
  const level = Math.max(0, Math.min(1, Number(payload.level) || 0));
  setChannel(channel, level);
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
  soundCheck.set({ me: 0, them: 0 });
}
