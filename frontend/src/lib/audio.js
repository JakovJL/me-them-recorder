// Playback helpers for the source-audio player (workspace bar). Kept free of
// component state so the clock and the seek contract are unit-testable.
import { writable } from 'svelte/store';

/**
 * Latest seek request, or null. A fresh object per call: the player reacts to
 * object changes, so seeking twice to the same second still fires.
 */
export const seekRequest = writable(null);

/**
 * Whether the player actually loaded playable tracks for the open meeting.
 * Drives the timestamp seek affordance, so it cannot promise playback when
 * the per-file existence check found no audio (a stale `has_wav` stays true
 * when a recording was deleted outside the app).
 */
export const audioAvailable = writable(false);

/**
 * Latest shared playback clock in seconds, or null while no tracks are
 * loaded. Published by the player on every timeupdate/scrub/seek/reset so
 * other views (the participation score) can mark where playback stands —
 * the same shared-timeline contract the seek request uses.
 */
export const playbackPosition = writable(null);

/** True while the source audio is actually playing (not paused or ended). */
export const playbackPlaying = writable(false);

/**
 * The moment (seconds) a summary item or an answer source is hovered, or
 * null. The meeting map marks it, so the reader sees where on the timeline
 * the item lives before clicking.
 */
export const momentHover = writable(null);

/** Ask the player to jump to `seconds` and keep playing from there. */
export function requestAudioSeek(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value < 0) return;
  seekRequest.set({ seconds: value, at: Date.now() });
}

/** Compact playback clock: "1:23" under an hour, "1:23:45" beyond. */
export function formatPlaybackTime(seconds) {
  const raw = Number(seconds);
  const total = Number.isFinite(raw) ? Math.max(0, Math.floor(raw)) : 0;
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  const secs = total % 60;
  const two = (value) => String(value).padStart(2, '0');
  return hours > 0 ? `${hours}:${two(minutes)}:${two(secs)}` : `${minutes}:${two(secs)}`;
}
