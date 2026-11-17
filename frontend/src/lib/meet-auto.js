import { get } from 'svelte/store';
import { call, showToast, playMeetStartSound } from './bridge.js';
import { meetAuto, meetState, recordingContext } from './store.js';
import { start, stop } from './recorder.js';
import { tNow } from './i18n.svelte.js';

// The new-meeting choice and "Don't record" stay on screen this long after an
// auto start (the backend accepts a discard a few seconds later still).
export const MEET_WINDOW_SECONDS = 30;

// Meet auto-record (MEET-001…005), frontend half.
//
// The backend watcher decides; it dispatches `meet-start` (with a one-time
// token) and `meet-stop` through the global-hotkey channel. A start goes
// through the ordinary recorder `start()`, so every readiness check and
// dialog is unchanged, and only an admitted capture is claimed with the
// token. Remembered names fill the Recorder form only when it is empty.

// What the Recorder card shows for a `meet_state` snapshot (pure).
export function meetCardView(state, recState = 'idle') {
  if (!state || state.enabled !== true) return null;
  if (state.claimed) {
    if (state.prompt && state.can_remember !== false) {
      return {
        kind: 'prompt',
        title: String(state.title || ''),
        discardSeconds: Math.max(0, Number(state.discard_seconds) || 0),
      };
    }
    const seconds = Math.max(0, Number(state.discard_seconds) || 0);
    if (seconds > 0) {
      return { kind: 'discard', title: String(state.title || ''), discardSeconds: seconds };
    }
    return null;
  }
  if (recState !== 'idle') return null;
  return { kind: 'status', paused: state.paused === true, available: state.available !== false };
}

// Fill empty Recorder fields with the remembered meeting name and person.
// Returns whether anything changed. Never touches an active recording form.
export function prefillRecordingForm(detail) {
  const current = get(recordingContext);
  if (current.phase === 'recording') return false;
  const title = String(current.meeting_title || '').trim()
    ? current.meeting_title
    : String(detail?.title || '');
  const name = String(current.them_name || '').trim()
    ? current.them_name
    : String(detail?.them_name || '');
  if (title === current.meeting_title && name === current.them_name) return false;
  recordingContext.update((value) => ({ ...value, meeting_title: title, them_name: name }));
  return true;
}

// Seconds left and the bar fraction of the strip's window (pure).
export function stripCountdown(deadline, now) {
  if (!Number.isFinite(deadline)) return { seconds: 0, fraction: 0 };
  const remaining = Math.max(0, deadline - now);
  return {
    seconds: Math.ceil(remaining / 1000),
    fraction: Math.min(1, remaining / (MEET_WINDOW_SECONDS * 1000)),
  };
}

function windowFocused() {
  return typeof document !== 'undefined' && typeof document.hasFocus === 'function'
    ? document.hasFocus()
    : true;
}

// Tell the user an auto start happened when they cannot see the window:
// a short sound plus a Windows notification from the tray icon. A focused
// window already shows the strip, so it stays quiet.
export async function announceMeetStart(detail, { focused = windowFocused() } = {}) {
  if (detail?.notify === false || focused) return false;
  playMeetStartSound(true);
  const title = String(detail?.title || '') || tNow('meet.untitled');
  try {
    const reply = await call('notify_meet_recording', tNow('meet.notifyTitle'), tNow('meet.notifyBody', { title }));
    return Boolean(reply?.ok);
  } catch {
    return false;
  }
}

export async function onMeetStart(event) {
  const detail = event?.detail || {};
  const token = typeof detail.token === 'string' ? detail.token : '';
  if (!token) return false;
  prefillRecordingForm(detail);
  const admitted = await start('meet');
  if (!admitted) return false;
  let claimed = false;
  try {
    const reply = await call('claim_meet_session', token);
    claimed = Boolean(reply?.ok);
  } catch {
    claimed = false;
  }
  if (claimed) await announceMeetStart(detail);
  return claimed;
}

export async function onMeetStop() {
  await stop('meet');
}

function report(reply) {
  if (!reply?.ok && reply?.error) showToast(reply.error, 'error');
  return reply;
}

function adopt(reply) {
  if (reply?.ok && reply.settings) {
    meetAuto.set(reply);
    if (reply.state) meetState.set(reply.state);
  }
  return report(reply);
}

export async function answerMeetPrompt(choice) {
  return report(await call('answer_meet_prompt', choice));
}

export async function discardMeetRecording() {
  return report(await call('discard_recording'));
}

export async function loadMeetAuto() {
  return adopt(await call('get_meet_auto_state'));
}

export async function saveMeetSettings(patch) {
  return adopt(await call('set_meet_auto_settings', patch));
}

export async function saveMeetRule(code, patch) {
  return adopt(await call('set_meet_rule', code, patch));
}

export async function forgetMeetRule(code) {
  return adopt(await call('delete_meet_rule', code));
}

export async function setMeetPaused(paused) {
  return adopt(await call('set_meet_paused', Boolean(paused)));
}

// "18 Nov" style date of a rule's last_seen (epoch seconds); '' when unknown.
export function formatLastSeen(epochSeconds, locale = 'en') {
  const value = Number(epochSeconds);
  if (!Number.isFinite(value) || value <= 0) return '';
  try {
    return new Date(value * 1000).toLocaleDateString(locale, { day: 'numeric', month: 'short' });
  } catch {
    return new Date(value * 1000).toISOString().slice(0, 10);
  }
}
