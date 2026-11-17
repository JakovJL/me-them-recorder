import { get } from 'svelte/store';
import { currentMeeting, meetingTab, transcriptFocus, workspaceSplit } from './store.js';
import { _hhmmss, timestampSeconds } from './format.js';

export function itemTimestamp(item) {
  if (item == null) return '';
  const value = ['string', 'number'].includes(typeof item) ? item : item.timestamp ?? item.start;
  return value == null ? '' : String(value).replace(/^\[/, '').replace(/\]$/, '');
}

export function closestTimestampIndex(timestamps, timestamp, tolerance = Infinity) {
  const seconds = timestampSeconds(timestamp);
  if (seconds === null) return -1;
  let selected = -1;
  let distance = Infinity;
  timestamps.forEach((value, index) => {
    const candidate = timestampSeconds(value);
    if (candidate === null) return;
    const delta = Math.abs(candidate - seconds);
    if (delta <= tolerance && delta < distance) {
      selected = index;
      distance = delta;
    }
  });
  return selected;
}

export function goToTranscript(item) {
  const timestamp = itemTimestamp(item);
  if (!timestamp) return;
  // On the split canvas the transcript is already on screen beside the
  // rail: scroll it, and leave the rail on the summary or answer the reader
  // came from.
  if (!get(workspaceSplit)) meetingTab.set('transcript');
  setTimeout(() => transcriptFocus.set(timestamp), 0);
}

/**
 * Jump to ``seconds`` in the transcript of ``stem`` once that meeting is the
 * open one. A history search hit calls this right after ``load_meeting``:
 * the meeting arrives later through the bridge's ``done`` event (which resets
 * the focus), so the jump waits for ``currentMeeting`` to name the stem and
 * gives up after ``timeoutMs``. Returns a cancel handle.
 */
export function focusTranscriptWhenOpen(stem, seconds, timeoutMs = 5000) {
  let done = false;
  let unsubscribe = () => {};
  const finish = () => {
    done = true;
    clearTimeout(timer);
    unsubscribe();
  };
  const timer = setTimeout(finish, timeoutMs);
  // Skip the synchronous first call: when the same meeting is already open,
  // its stale value would jump before ``load_meeting``'s ``done`` resets the
  // focus. The reload publishes a fresh ``currentMeeting`` either way.
  let primed = false;
  unsubscribe = currentMeeting.subscribe((meeting) => {
    if (!primed || done || !meeting || meeting.stem !== stem) return;
    goToTranscript(_hhmmss(Math.max(0, Number(seconds) || 0)));
    finish();
  });
  primed = true;
  return finish;
}
