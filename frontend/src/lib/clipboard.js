import { _hhmmss } from './format.js';
import { speakerLabel } from './speaker.js';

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
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}
