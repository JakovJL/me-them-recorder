import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import { meetAuto, meetState, recordingContext } from './store.js';
import { start, stop } from './recorder.js';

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

export async function onMeetStart(event) {
  const detail = event?.detail || {};
  const token = typeof detail.token === 'string' ? detail.token : '';
  if (!token) return false;
  prefillRecordingForm(detail);
  const admitted = await start('meet');
  if (!admitted) return false;
  try {
    const reply = await call('claim_meet_session', token);
    return Boolean(reply?.ok);
  } catch {
    return false;
  }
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
