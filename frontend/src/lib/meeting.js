import { meetingTab, transcriptFocus } from './store.js';
import { timestampSeconds } from './format.js';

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
  meetingTab.set('transcript');
  setTimeout(() => transcriptFocus.set(timestamp), 0);
}
