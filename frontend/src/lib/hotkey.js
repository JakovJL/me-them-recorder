// Global shortcut values in the backend's form (``ctrl+alt+r``), as
// hotkey.py's HotkeyManager._parse accepts them: modifiers ctrl / alt /
// shift / win plus one key — a-z, 0-9, f1-f12, space, enter, esc, tab.
// Keys come from KeyboardEvent.code, the physical key, so every keyboard
// layout records the key Windows registers (Ctrl+К on a Russian layout is
// ctrl+r).

const MODIFIER_KEYS = new Set(['Control', 'Alt', 'Shift', 'Meta', 'OS', 'AltGraph']);
const MODIFIER_ORDER = ['ctrl', 'alt', 'shift', 'win'];
const LABELS = { ctrl: 'Ctrl', control: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win', space: 'Space', enter: 'Enter', esc: 'Esc', tab: 'Tab' };

function keyFromCode(code) {
  let m = /^Key([A-Z])$/.exec(code || '');
  if (m) return m[1].toLowerCase();
  m = /^Digit([0-9])$/.exec(code || '');
  if (m) return m[1];
  m = /^F([1-9]|1[0-2])$/.exec(code || '');
  if (m) return `f${m[1]}`;
  if (code === 'Space') return 'space';
  if (code === 'Enter') return 'enter';
  return null;
}

function modifiersOf(event) {
  const mods = [];
  if (event.ctrlKey) mods.push('ctrl');
  if (event.altKey) mods.push('alt');
  if (event.shiftKey) mods.push('shift');
  if (event.metaKey) mods.push('win');
  return MODIFIER_ORDER.filter((name) => mods.includes(name));
}

/** The modifiers held right now, as a readable prefix ("Ctrl + Alt"). */
export function heldModifiers(event) {
  return modifiersOf(event).map((name) => LABELS[name]).join(' + ');
}

/**
 * Turn a keydown into a shortcut value.
 * → { pending: true } while only modifiers are down,
 *   { error: '<i18n key>' } for a key that cannot be a shortcut or a bare
 *   key that would swallow normal typing, or { value: 'ctrl+alt+r' }.
 */
export function hotkeyFromEvent(event) {
  if (MODIFIER_KEYS.has(event.key)) return { pending: true };
  const key = keyFromCode(event.code);
  if (!key) return { error: 'hotkey.unsupported' };
  const mods = modifiersOf(event);
  // Shift alone still types a character; a global shortcut needs Ctrl, Alt
  // or Win — except the F-keys, which type nothing.
  const typing = !mods.some((name) => name !== 'shift');
  if (typing && !/^f\d+$/.test(key)) return { error: 'hotkey.needsModifier' };
  return { value: [...mods, key].join('+') };
}

/** Display parts for a stored value: "alt+r" → ["Alt", "R"]. */
export function hotkeyParts(value) {
  return String(value || '')
    .split('+')
    .map((part) => part.trim().toLowerCase())
    .filter(Boolean)
    .map((part) => LABELS[part] || (/^f\d+$/.test(part) ? part.toUpperCase() : part.length === 1 ? part.toUpperCase() : part));
}
