// Resolve the visible speaker label. The frozen display name (speaker_name,
// set when a meeting is saved) wins so history keeps its recorded names;
// otherwise resolve live from the global "me" name and the per-meeting "them"
// name, falling back to the stable role key.
export function speakerLabel(seg, meName, themName) {
  if (seg && seg.speaker_name) return seg.speaker_name;
  const role = seg && seg.speaker ? seg.speaker : 'unknown';
  if (role === 'me') return (meName || '').trim() || 'me';
  if (role === 'them') return (themName || '').trim() || 'them';
  return 'unknown';
}
