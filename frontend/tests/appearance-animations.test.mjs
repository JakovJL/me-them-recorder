// Quiet entrances for dialogs, toasts, and finished results.
//
// The rules are checked on the same surfaces the user sees and through the
// Svelte compiler (not raw source): a scoped animation declaration can be
// pruned silently, and every new keyframe must carry its own
// prefers-reduced-motion guard (the OS preference is not folded into the
// app-level .motion-off class).
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compile } from 'svelte/compiler';

const __dirname = dirname(fileURLToPath(import.meta.url));
const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');
const cssFor = (name) => compile(component(name), { generate: 'client', filename: name }).css.code;

describe('quiet entrances', () => {
  test('the dialog backdrop fades in and honors reduced motion', () => {
    const css = cssFor('Dialog.svelte');
    assert.match(css, /@keyframes [\w-]*dialog-backdrop/, 'backdrop keyframes survive the compile');
    assert.match(css, /\.backdrop[^{]*\{[^}]*animation: [^;}]*dialog-backdrop/);
    assert.match(
      css,
      /@media \(prefers-reduced-motion: reduce\) \{[^@]*\.backdrop[^{]*\{[^}]*animation: none/,
      'the backdrop animation has its own reduced-motion guard',
    );
  });

  test('the dialog panel reuses the shared mount fade', () => {
    assert.match(component('Dialog.svelte'), /class="modal modal-\{size\}[^"]*mount-fade/);
  });

  test('toasts rise in with their own reduced-motion guard', () => {
    const css = cssFor('Toasts.svelte');
    assert.match(css, /@keyframes [\w-]*toast-in/);
    assert.match(css, /\.toast[^{]*\{[^}]*animation: [^;}]*toast-in/);
    assert.match(
      css,
      /@media \(prefers-reduced-motion: reduce\) \{[^@]*\.toast[^{]*\{[^}]*animation: none/,
      'the toast animation has its own reduced-motion guard',
    );
  });

  test('the ready summary document reuses the shared mount fade', () => {
    assert.match(component('SummaryView.svelte'), /class="summary-content mount-fade"/);
  });

  test('a new grounded answer reuses the shared mount fade', () => {
    assert.match(component('QuestionsView.svelte'), /class="answer-card panel mount-fade"/);
  });
});
