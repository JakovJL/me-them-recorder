import { meetingTab, transcriptFocus } from './store.js';

export function itemTimestamp(item) {
  if (!item) return '';
  const value = typeof item === 'string' ? item : item.timestamp || item.start;
  return value ? String(value).replace(/^\[/, '').replace(/\]$/, '') : '';
}

export function goToTranscript(item) {
  const timestamp = itemTimestamp(item);
  if (!timestamp) return;
  meetingTab.set('transcript');
  setTimeout(() => transcriptFocus.set(timestamp), 0);
}
