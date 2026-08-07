export function speakerNumber(speakerId) {
  const match = /^speaker_(\d+)$/.exec(String(speakerId || ''));
  return match ? Number(match[1]) : null;
}

// Resolve the visible speaker label. A custom frozen name wins. Room/import
// segments then use their stable detected-speaker identity; Call segments keep
// the existing me/them fallbacks.
export function speakerLabel(seg, meName, themName, detectedLabel = '') {
  if (seg && seg.speaker_name) return seg.speaker_name;
  const number = speakerNumber(seg && seg.speaker_id);
  if (number) return detectedLabel || `Speaker ${number}`;
  const role = seg && seg.speaker ? seg.speaker : 'unknown';
  if (role === 'me') return (meName || '').trim() || 'me';
  if (role === 'them') return (themName || '').trim() || 'them';
  return role || 'unknown';
}
