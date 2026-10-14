// Compact mode of the glossary budget counter — the recorder panel's one-line
// readout. The prompt fraction always measures the already-truncated prompt,
// so inline it reads as "fits"; it and the long truncation note must move to
// the title tooltip, while the warn class still flags the cut. The default
// (non-compact) rendering used by the hub, Settings, and drafts stays inline.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mount, unmount } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();
setupJsdom();

const components = await loadComponents(['components/GlossaryCounter.svelte']);

// ~15-char terms: 80 of them need ~1370 prompt characters, so the 1024-char
// budget cuts the tail (truncated true, fewer included than total).
const overflowing = Array.from({ length: 80 }, (_, i) => `selenium-term-${i}`);
const fitting = ['Kafka', 'Selenium', 'ISTQB'];

function mountCounter(props) {
  const target = document.createElement('div');
  document.body.appendChild(target);
  const instance = mount(components.GlossaryCounter, { target, props });
  const span = target.querySelector('.glossary-counter');
  return { instance, span, text: () => span.textContent.replace(/\s+/g, ' ').trim() };
}

test('compact counter hides the prompt fraction and truncation note in the tooltip', () => {
  const { instance, span, text } = mountCounter({ entries: overflowing, compact: true });
  try {
    assert.match(text(), /Terms 80\/250/);
    assert.match(text(), /Reach the model: \d+\/80/);
    assert.ok(!text().includes('Prompt'), 'the always-fitting fraction must not render inline');
    assert.ok(!text().includes('Some terms will not reach'), 'the long note must not render inline');
    const title = span.getAttribute('title');
    assert.match(title, /Prompt \d+\/1024/);
    assert.ok(title.includes('Some terms will not reach'));
    assert.ok(span.classList.contains('warn'));
  } finally {
    unmount(instance);
  }
});

test('compact counter stays single-line without the note when the budget fits', () => {
  const { instance, span, text } = mountCounter({ entries: fitting, compact: true });
  try {
    assert.match(text(), /Terms 3\/250/);
    assert.match(text(), /Reach the model: 3\/3/);
    const title = span.getAttribute('title');
    assert.match(title, /Prompt \d+\/1024/);
    assert.ok(!title.includes('Some terms will not reach'));
    assert.ok(!span.classList.contains('warn'));
  } finally {
    unmount(instance);
  }
});

test('full counter keeps every fragment inline and no tooltip', () => {
  const { instance, span, text } = mountCounter({ entries: overflowing });
  try {
    assert.match(text(), /Terms 80\/250/);
    assert.match(text(), /Prompt \d+\/1024/);
    assert.match(text(), /Reach the model: \d+\/80/);
    assert.ok(text().includes('Some terms will not reach'));
    assert.equal(span.getAttribute('title'), null);
    assert.ok(span.classList.contains('warn'));
  } finally {
    unmount(instance);
  }
});
