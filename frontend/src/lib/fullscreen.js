// Full screen keyboard gate.
//
// F11 toggles the window in and out of full screen, even while a dialog is
// open (it is a window control, not app content). Escape leaves full screen
// only while no dialog owns the keyboard: an open dialog keeps Escape for
// closing its topmost instance (see Dialog.svelte's escape stack).
export function fullscreenShortcut(event, { fullscreen = false, modalOpen = false } = {}) {
  if (!event || event.repeat) return null;
  if (event.key === 'F11') return 'toggle';
  if (event.key === 'Escape' && fullscreen && !modalOpen) return 'exit';
  return null;
}
