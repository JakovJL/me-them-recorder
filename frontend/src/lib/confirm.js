import { writable, get } from 'svelte/store';

// Programmatic themed confirmation — replaces window.confirm across the app.
// The single global ConfirmHost component (mounted in App.svelte) renders a
// ConfirmDialog from this store; callers await the resolved promise. Options
// mirror ConfirmDialog's props minus ``open``/``busy``/``onConfirm``/``onCancel``:
//   { title, message, confirmLabel, cancelLabel, extraLabel, danger, prompt,
//     placeholder, initialValue, maxlength, zIndex }
// Resolves with `true`/`false` in confirm mode, or the trimmed input string in
// prompt mode (an empty string when the user confirms with no input). With an
// `extraLabel` a third button resolves with the string 'extra'.
export const confirmRequest = writable(null);

export function confirmDialog(options = {}) {
  return new Promise((resolve) => {
    confirmRequest.set({
      title: options.title || '',
      message: options.message || '',
      confirmLabel: options.confirmLabel || '',
      cancelLabel: options.cancelLabel || '',
      danger: Boolean(options.danger),
      extraLabel: options.extraLabel || '',
      prompt: Boolean(options.prompt),
      placeholder: options.placeholder || '',
      initialValue: options.initialValue || '',
      maxlength: options.maxlength || 120,
      zIndex: options.zIndex || 180,
      resolve,
    });
  });
}

// Settle the pending request. ``value`` is the confirmed boolean or input
// string; pass ``false`` to cancel. Always settles (never leaves a dangling
// promise) and clears the request so the host closes.
export function resolveConfirm(value) {
  const request = get(confirmRequest);
  confirmRequest.set(null);
  if (request && typeof request.resolve === 'function') request.resolve(value);
}
