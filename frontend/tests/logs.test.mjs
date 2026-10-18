// Session-log viewer (APP-011): the exact behaviors the window promises —
// opening loads the whole session from cursor 0, level tones render, closing
// removes the window, and the polling/follow recipe matches the live draft.
// A real mount is ground truth (same lesson as settings-dialog-mount).
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const entriesCalls = [];
const dom = setupJsdom();
dom.window.pywebview = {
  api: {
    get_session_log: async (since) => {
      entriesCalls.push(since);
      if (since === 0) {
        return {
          ok: true,
          entries: [
            { seq: 1, t: '2026-10-18 10:00:00', level: 'INFO', logger: 'gui', text: '2026-10-18 10:00:00 INFO    gui: started' },
            { seq: 2, t: '2026-10-18 10:00:01', level: 'WARNING', logger: 'gui', text: '2026-10-18 10:00:01 WARNING gui: wobbly' },
            { seq: 3, t: '2026-10-18 10:00:02', level: 'ERROR', logger: 'gui', text: '2026-10-18 10:00:02 ERROR   gui: exploded' },
          ],
          next: 3,
          total: 3,
          trimmed: 0,
          session_started_at: '2026-10-18 10:00:00',
        };
      }
      return {
        ok: true,
        entries: [
          { seq: 4, t: '2026-10-18 10:00:03', level: 'INFO', logger: 'gui', text: '2026-10-18 10:00:03 INFO    gui: fresh' },
        ],
        next: 4,
        total: 4,
        trimmed: 0,
        session_started_at: '2026-10-18 10:00:00',
      };
    },
    copy_session_log: async () => ({ ok: true }),
    save_session_log: async () => ({ ok: true, cancelled: true }),
  },
};

const { logsOpen } = await import('../src/lib/store.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/LogsDialog.svelte',
    'components/Dialog.svelte',
  ]);
});

describe('logs window', () => {
  test('the store starts closed and opens on demand', () => {
    assert.equal(get(logsOpen), false);
    logsOpen.set(true);
    assert.equal(get(logsOpen), true);
    logsOpen.set(false);
  });

  test('opening loads the whole session and renders level tones', async () => {
    entriesCalls.length = 0;
    logsOpen.set(true);
    await tick();
    const target = dom.window.document.createElement('div');
    dom.window.document.body.appendChild(target);
    const app = mount(components.LogsDialog, { target });
    try {
      await tick();
      // Let the initial async fetch resolve.
      await new Promise((resolve) => setTimeout(resolve, 50));
      await tick();

      assert.deepEqual(entriesCalls, [0], 'first load starts from cursor 0');
      // Dialog's focus trap re-parents the modal layer onto document.body
      // (focus-trap registerModal), so the window's markup lives there.
      const lines = dom.window.document.body.querySelectorAll('.line');
      assert.equal(lines.length, 3);
      assert.match(lines[0].textContent, /started/);
      assert.ok(!lines[0].classList.contains('warn'), 'info stays untinted');
      assert.ok(lines[1].classList.contains('warn'), 'WARNING gets the warning tone');
      assert.ok(lines[2].classList.contains('error'), 'ERROR gets the danger tone');
    } finally {
      logsOpen.set(false);
      await tick();
      unmount(app);
      assert.equal(
        dom.window.document.body.querySelector('.stream'),
        null,
        'closing removes the window',
      );
      target.remove();
    }
  });
});

describe('logs wiring guards', () => {
  const source = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');

  test('TopBar carries the always-visible logs button', () => {
    const src = source('../src/components/TopBar.svelte');
    assert.match(src, /ScrollText/);
    assert.match(src, /logs\.open/);
    assert.match(src, /logsOpen\.set\(true\)/);
    assert.match(src, /class="logs"/);
  });

  test('LogsDialog polls only while open and cleans the interval up', () => {
    const src = source('../src/components/LogsDialog.svelte');
    assert.match(src, /const POLL_MS = 600;/);
    assert.match(src, /setInterval\(pump, POLL_MS\)/);
    assert.match(src, /clearInterval\(timer\)/);
    assert.match(src, /getSessionLog\(0\)/, 'opening reloads the whole session');
    assert.match(src, /levelClass/, 'level tones exist');
    assert.match(src, /\.line\.error \{ color: var\(--danger-text\); \}/);
    assert.match(src, /\.line\.warn \{ color: var\(--warning-text\); \}/);
  });

  test('the follow recipe matches the live draft', () => {
    const src = source('../src/components/LogsDialog.svelte');
    assert.match(src, /deltaY < 0/, 'wheel-up pauses following');
    assert.match(src, /pointerType === 'touch'/, 'touch drags pause following');
    assert.match(src, /scrollTop = listEl\.scrollHeight/, 'bottom re-pins the list');
  });

  test('mounting wires the window into the shell keyboard guard', () => {
    const src = source('../src/App.svelte');
    assert.match(src, /<LogsDialog \/>/);
    assert.match(src, /\$logsOpen/, 'the modal guard includes logsOpen');
  });
});
