import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import { copyText } from './clipboard.js';
import { flushMeetingContext } from './meeting-context.js';
import { shareJob, sharePanelOpen } from './store.js';
import { nt, tNow as t } from './i18n.svelte.js';

// Sharing one meeting (OUT-008): the page picks files, the backend builds them
// in the meeting's folder and puts them on the Windows clipboard together. The
// call link is copied on its own, because a chat that receives files drops the
// text next to them.

export const SHARE_KINDS = ['recording', 'summary', 'transcript', 'questions'];
export const SHARE_FORMATS = ['mp3', 'flac', 'wav'];

// ------------------------------------------------- the user's last choice
const CHOICE_KEY = 'mt.shareChoice';
const DEFAULT_CHOICE = {
  recording: true, summary: true, transcript: false, questions: false, format: 'mp3',
};

export function loadShareChoice() {
  try {
    const saved = JSON.parse(localStorage.getItem(CHOICE_KEY) || '{}');
    const choice = { ...DEFAULT_CHOICE };
    for (const kind of SHARE_KINDS) {
      if (typeof saved?.[kind] === 'boolean') choice[kind] = saved[kind];
    }
    if (SHARE_FORMATS.includes(saved?.format)) choice.format = saved.format;
    return choice;
  } catch {
    return { ...DEFAULT_CHOICE };
  }
}

export function saveShareChoice(choice) {
  try { localStorage.setItem(CHOICE_KEY, JSON.stringify(choice)); } catch { /* storage unavailable */ }
}

// Kinds this meeting can offer, in the window's order.
export function availableKinds(info) {
  if (!info?.ok) return [];
  const texts = new Set((info.items || []).map((item) => item.kind));
  return SHARE_KINDS.filter((kind) => (
    kind === 'recording' ? Object.keys(info.formats || {}).length > 0 : texts.has(kind)
  ));
}

// The remembered choice cut to what this meeting has; never an empty window.
export function pickKinds(choice, available) {
  const picked = available.filter((kind) => choice[kind]);
  return picked.length || !available.length ? picked : [available[0]];
}

export function pickFormat(choice, info) {
  const formats = Object.keys(info?.formats || {});
  return formats.includes(choice.format) ? choice.format : (formats[0] || 'mp3');
}

export function sizeOf(info, kind, format) {
  if (kind === 'recording') {
    const entry = info?.formats?.[format];
    return entry ? { bytes: Number(entry.size) || 0, estimated: entry.ready !== true } : null;
  }
  const item = (info?.items || []).find((entry) => entry.kind === kind);
  return item ? { bytes: Number(item.size) || 0, estimated: false } : null;
}

// ------------------------------------------------------------------ jobs
// Merge a backend event into the current job. Events of an older job are
// ignored: the newer one already owns the clipboard.
export function applyShareJob(payload) {
  if (!payload || typeof payload !== 'object') return;
  const current = get(shareJob);
  if (current && Number(payload.id) < Number(current.id)) return;
  const known = current?.id === payload.id ? current : {};
  shareJob.set({ ...known, ...payload });
  if (payload.state === 'done' && payload.action === 'copy' && !get(sharePanelOpen)) {
    const count = Array.isArray(payload.files) ? payload.files.length : 0;
    showToast(count > 1 ? get(nt)('share.copied', count, { count }) : t('share.toastFile'), 'ok');
  } else if (payload.state === 'error' && !get(sharePanelOpen)) {
    showToast(payload.error, 'error');
  }
}

export async function shareFiles(stem, kinds, format, action = 'copy', origin = 'panel') {
  try {
    // A title still waiting in the header's debounce names the files.
    if (!(await flushMeetingContext())) return false;
    const reply = await call('share_meeting', stem, kinds, format, action);
    if (!reply?.ok) {
      showToast(reply?.error, 'error');
      return false;
    }
    // The worker may have reported before this reply arrived.
    const current = get(shareJob);
    const page = { kinds, origin };
    shareJob.set(current?.id === reply.job
      ? { ...current, ...page }
      : { id: reply.job, stem, action, state: 'running', percent: 0, ...page });
    return true;
  } catch (error) {
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    return false;
  }
}

export function cancelShare() {
  return call('cancel_share').catch(() => {});
}

// The window is closed or a different choice is wanted: forget a finished job.
export function clearShareJob() {
  shareJob.update((job) => (job?.state === 'running' ? job : null));
}

export function loadShareInfo(stem) {
  return call('get_share_info', stem);
}

// ------------------------------------------------------------------ link
export function isMeetLink(link) {
  try {
    return new URL(link).hostname === 'meet.google.com';
  } catch {
    return false;
  }
}

// What the row shows: the address without its scheme.
export function shortLink(link) {
  return String(link || '').replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
}

export async function copyMeetingLink(link) {
  const ok = await copyText(link);
  showToast(ok ? t('share.toastLink') : t('error.copyFailed', { message: '' }), ok ? 'ok' : 'error');
  return ok;
}

export async function saveMeetingLink(stem, link) {
  const reply = await call('set_meeting_link', stem, link);
  if (!reply?.ok) showToast(reply?.error, 'error');
  return reply;
}

// ------------------------------------------------------------------ time
// When the meeting began, from the recording's own name. ``saved_at`` is the
// moment the text was saved, which comes later by the meeting's length.
export function meetingStart(stem, savedAt = '') {
  const match = /^meeting_(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)(?:_\d+)?$/.exec(String(stem || ''));
  if (match) {
    const [year, month, day, hour, minute, second] = match.slice(1).map(Number);
    return new Date(year, month - 1, day, hour, minute, second);
  }
  const saved = savedAt ? new Date(savedAt) : null;
  return saved && !Number.isNaN(saved.getTime()) ? saved : null;
}
