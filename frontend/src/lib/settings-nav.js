// Settings left-menu order. The sliding tonal plate positions itself by row
// index, so this list is the single source of the order: the component renders
// it, and the plate maps the active section key back to its row.
export const SETTINGS_NAV = [
  // Speech recognition: every model that turns sound into text plus the
  // live-text and glossary settings (the old Models + Transcription).
  { key: 'models', labelKey: 'settings.speechTab' },
  // The AI helper: summaries, questions and interview answers.
  { key: 'ai', labelKey: 'settings.aiHelperTab' },
  // Recording housekeeping, the "me" name and its hotkeys; the Interview scenario's Ghost
  // window, answer routes and hotkeys. Both used to crowd General.
  { key: 'recording', labelKey: 'settings.sectionRecording' },
  // Meet auto-record: off by default; only its switch shows until enabled.
  { key: 'meet', labelKey: 'settings.meetTab' },
  { key: 'interview', labelKey: 'settings.interviewTab' },
  { key: 'appearance', labelKey: 'settings.appearance' },
  { key: 'keys', labelKey: 'settings.keys' },
  { key: 'assistants', labelKey: 'settings.assistants' },
  { key: 'general', labelKey: 'settings.general' },
];

export function settingsNavIndex(section) {
  const index = SETTINGS_NAV.findIndex((entry) => entry.key === section);
  return index < 0 ? 0 : index;
}
