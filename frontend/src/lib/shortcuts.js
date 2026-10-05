// Global keyboard shortcut gate.
//
// Space starts/stops capture from anywhere in the app, but never while a
// modal owns the screen (the focused control behind it would still receive
// the key) and never while a text field or contenteditable owns the key.
export function spaceShortcutAllowed(target, modalOpen = false) {
  if (modalOpen) return false;
  if (!target) return false;
  const tag = target.tagName;
  if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON', 'A', 'SUMMARY'].includes(tag)) return false;
  if (target.closest?.('button, a[href], summary, [role="listbox"], [role="button"], [role="checkbox"], [role="radio"], [role="tab"]')) return false;
  return !target.isContentEditable;
}
