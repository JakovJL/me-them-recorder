// Settings left-menu order. The sliding tonal plate positions itself by row
// index, so this list is the single source of the order: the component renders
// it, and the plate maps the active section key back to its row.
export const SETTINGS_NAV = [
  { key: 'models', labelKey: 'settings.models' },
  { key: 'ai', labelKey: 'settings.aiModels' },
  { key: 'transcription', labelKey: 'settings.transcription' },
  { key: 'appearance', labelKey: 'settings.appearance' },
  { key: 'keys', labelKey: 'settings.keys' },
  { key: 'assistants', labelKey: 'settings.assistants' },
  { key: 'general', labelKey: 'settings.general' },
];

export function settingsNavIndex(section) {
  const index = SETTINGS_NAV.findIndex((entry) => entry.key === section);
  return index < 0 ? 0 : index;
}
