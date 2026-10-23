import { get } from 'svelte/store';
import { call, showToast, sanitizeRoleName } from './bridge.js';
import { msgNow } from './i18n.svelte.js';
import {
  transcript, meetingTitle, themName, meetingMetaLoaded,
  meetingTitlePushed, themNamePushed,
} from './store.js';

// Meeting context sync: the title and "them" name are plain stores that any
// field may bind (the recorder's pending-context fields, the workspace
// header). This module is their single writer to the backend, so a field
// that moves between screens never doubles or drops a send.
//
// Pending context (no saved meeting open) is sent on every change; a loaded
// meeting (``meetingMetaLoaded``) rewrites its transcript files on each
// change, so those sends wait for a 350 ms typing pause.
const DEBOUNCE_MS = 350;

function createChannel({ field, pushed, method, resultKey, sanitize, onAck }) {
  let lastSent = get(field);
  let timer;

  async function send(value) {
    try {
      const result = await call(method, value);
      // Apply a response only while the field still holds the value we sent:
      // a newer keystroke supersedes it, and the stale result could revert
      // the field (or the workspace labels) to an older name.
      const current = get(field) === value;
      if (result?.ok) {
        // The backend acknowledged this exact value; record it so the echo
        // guard never mistakes a later user revert to it for a backend push
        // (F4: revert-to-pushed would otherwise be silently dropped).
        pushed.set(value);
        if (current) onAck?.(result);
        return;
      }
      // Loaded-meeting writes are authoritative on the backend; restore the
      // field when the persist failed so it cannot drift from disk.
      if (current && typeof result?.[resultKey] === 'string') field.set(sanitize(result[resultKey]));
      if (result?.error) showToast(msgNow(result.error), 'error');
    } catch { /* bridge not ready */ }
  }

  return field.subscribe((raw) => {
    if (raw === lastSent) return;
    lastSent = raw;
    // A value the backend just pushed via meeting_context is the persisted
    // truth of the open meeting already; echoing it back would rewrite the
    // transcript files, and an empty restore push would erase the stored
    // value (BUG-001a). Only user-authored changes are sent.
    if (raw === get(pushed)) {
      // Suppressed as backend-authored: also drop any debounced send of an
      // intermediate value that is still pending — the field has moved on
      // and letting the timer fire would persist the intermediate (F4).
      clearTimeout(timer);
      return;
    }
    const value = raw || '';
    if (get(meetingMetaLoaded)) {
      clearTimeout(timer);
      timer = setTimeout(() => { send(value); }, DEBOUNCE_MS);
    } else {
      send(value);
    }
  });
}

let stop = null;

export function startMeetingContextSync() {
  if (stop) return stop;
  const unsubs = [
    createChannel({
      field: themName,
      pushed: themNamePushed,
      method: 'set_them_name',
      resultKey: 'them_name',
      sanitize: sanitizeRoleName,
      onAck: (result) => {
        // A renamed "them" on a loaded Call meeting rewrites the transcript;
        // apply the returned segments so the workspace labels update live.
        if (Array.isArray(result.segments)) transcript.set(result.segments);
        // ``them_name`` is authoritative on the backend: it restores the field
        // for a speaker-id meeting without a Call "them" identity.
        if (typeof result.them_name === 'string') themName.set(sanitizeRoleName(result.them_name));
      },
    }),
    createChannel({
      field: meetingTitle,
      pushed: meetingTitlePushed,
      method: 'set_meeting_title',
      resultKey: 'meeting_title',
      sanitize: (value) => value,
    }),
  ];
  stop = () => {
    unsubs.forEach((unsub) => unsub());
    stop = null;
  };
  return stop;
}
