import { _hhmmss, timestampSeconds } from './format.js';
import { speakerLabel } from './speaker.js';

export function buildSummaryText(result, t = (key) => key) {
  if (!result) return '';
  const lines = [];
  const sections = Array.isArray(result.focus?.sections)
    ? result.focus.sections : ['decisions', 'tasks', 'questions', 'chapters'];
  const summary = String(result.summary || '').trim();
  if (summary) lines.push(t('summary.summary'), summary);
  for (const key of sections) {
    const items = (result[key] || []).filter((item) => item && typeof item === 'object');
    if (!items.length) continue;
    lines.push('', t(`summary.${key}`));
    for (const item of items) {
      const seconds = timestampSeconds(item.timestamp ?? item.start);
      const prefix = seconds === null ? '' : `[${_hhmmss(seconds)}] `;
      let text = String(item[key === 'chapters' ? 'title' : 'text'] || '').trim();
      if (key === 'chapters' && item.summary) text += ` — ${item.summary}`;
      if (key === 'tasks') {
        const details = [];
        if (item.assignee) details.push(t('summary.assignee', { name: item.assignee }));
        if (item.deadline) details.push(t('summary.deadline', { date: item.deadline }));
        if (details.length) text += ` (${details.join('; ')})`;
      }
      lines.push(`- ${prefix}${text}`);
    }
  }
  return lines.join('\n').trim();
}

export function buildTranscriptText(
  segments,
  { withTimestamp = false, meName, themName, labelFor } = {},
) {
  return (segments ?? [])
    .map((seg) => {
      const label = labelFor ? labelFor(seg) : speakerLabel(seg, meName, themName);
      return withTimestamp
        ? `[${_hhmmss(seg.start)}] ${label}: ${seg.text}`
        : `${label}: ${seg.text}`;
    })
    .join('\n');
}

export async function copyText(text) {
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* clipboard API may be blocked; fall through */ }
  // execCommand fallback: the temporary textarea must never join the tab
  // order or the AT tree, and focus returns to where it was — select() in
  // Chromium moves focus, and a modal caller would otherwise lose it.
  const previous = document.activeElement;
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('aria-hidden', 'true');
    ta.tabIndex = -1;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  } finally {
    if (previous && previous.isConnected && document.activeElement !== previous) {
      previous.focus();
    }
  }
}
