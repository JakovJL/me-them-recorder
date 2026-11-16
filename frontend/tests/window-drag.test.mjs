// BUG-089: moving the frameless window by the titlebar. pywebview's own
// drag-region listener is bound once at page load, so the titlebar rebuilt
// after Ghost mode no longer moved the window. lib/window-drag.js binds on
// every press; the titlebar must keep dragging across remounts, only with the
// primary button, never from its buttons and never in full screen.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock({
  minimize_window: async () => ({ ok: true }),
  close_window: async () => ({ ok: true }),
});

const { fullscreen } = await import('../src/lib/store.js');
const { startWindowDrag, stopWindowDrag } = await import('../src/lib/window-drag.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
const moves = [];
window.pywebview = {
  api,
  _jsApiCallback: (...args) => moves.push(args),
};

let components;
before(async () => {
  components = await loadComponents([
    'components/ActivityCenter.svelte',
    'components/BackgroundJobs.svelte',
    'components/TopBar.svelte',
  ]);
});

beforeEach(() => {
  stopWindowDrag();
  moves.length = 0;
  fullscreen.set(false);
});

function press(target, init = {}) {
  target.dispatchEvent(new MouseEvent('mousedown', {
    bubbles: true, cancelable: true, button: 0, buttons: 1, clientX: 40, clientY: 10, ...init,
  }));
}

function moveTo(screenX, screenY, buttons = 1) {
  window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, buttons, screenX, screenY }));
}

function release() {
  window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
}

describe('window drag helper', () => {
  test('keeps the pressed point under the cursor and stops on release', () => {
    const event = new MouseEvent('mousedown', { cancelable: true, button: 0, clientX: 40, clientY: 10 });
    assert.equal(startWindowDrag(event), true);
    assert.equal(event.defaultPrevented, true, 'a drag never starts a text selection');
    moveTo(540, 310);
    assert.deepEqual(moves, [['pywebviewMoveWindow', [500, 300], 'move']]);
    release();
    moveTo(600, 400);
    assert.equal(moves.length, 1, 'mouseup removes the listeners');
  });

  test('only the primary button drags', () => {
    for (const button of [1, 2]) {
      const event = new MouseEvent('mousedown', { cancelable: true, button, clientX: 5, clientY: 5 });
      assert.equal(startWindowDrag(event), false);
      assert.equal(event.defaultPrevented, false);
    }
    moveTo(100, 100);
    assert.deepEqual(moves, []);
  });

  test('a move without the button held ends a drag whose release was lost', () => {
    startWindowDrag(new MouseEvent('mousedown', { button: 0, clientX: 0, clientY: 0 }));
    moveTo(10, 10, 0);
    moveTo(20, 20);
    assert.deepEqual(moves, [], 'a plain hover never moves the window');
  });

  test('a second press replaces the first drag instead of stacking listeners', () => {
    startWindowDrag(new MouseEvent('mousedown', { button: 0, clientX: 0, clientY: 0 }));
    startWindowDrag(new MouseEvent('mousedown', { button: 0, clientX: 10, clientY: 10 }));
    moveTo(110, 110);
    assert.deepEqual(moves, [['pywebviewMoveWindow', [100, 100], 'move']]);
  });

  test('without the pywebview bridge nothing starts', () => {
    const saved = window.pywebview;
    window.pywebview = { api };
    try {
      const event = new MouseEvent('mousedown', { cancelable: true, button: 0 });
      assert.equal(startWindowDrag(event), false);
      assert.equal(event.defaultPrevented, false);
    } finally {
      window.pywebview = saved;
    }
  });
});

describe('titlebar drag', () => {
  function mountTopBar() {
    const instance = mount(components.TopBar, { target: document.body });
    return {
      cleanup() {
        unmount(instance);
        document.body.innerHTML = '';
      },
    };
  }

  test('moves the window again after the titlebar is rebuilt (Ghost exit)', async () => {
    for (let round = 0; round < 2; round += 1) {
      const { cleanup } = mountTopBar();
      try {
        await tick();
        moves.length = 0;
        press(document.querySelector('.titlebar .title'));
        moveTo(240, 110);
        release();
        assert.deepEqual(moves, [['pywebviewMoveWindow', [200, 100], 'move']],
          `mount ${round + 1} drags`);
      } finally {
        cleanup();
      }
    }
  });

  test('window buttons and right-click never start a drag', async () => {
    const { cleanup } = mountTopBar();
    try {
      await tick();
      press(document.querySelector('.tb.close'));
      press(document.querySelector('.logs'));
      press(document.querySelector('.titlebar'), { button: 2 });
      moveTo(300, 300);
      assert.deepEqual(moves, []);
    } finally {
      cleanup();
    }
  });

  test('full screen keeps the window in place', async () => {
    fullscreen.set(true);
    const { cleanup } = mountTopBar();
    try {
      await tick();
      press(document.querySelector('.titlebar'));
      moveTo(300, 300);
      assert.deepEqual(moves, []);
    } finally {
      cleanup();
    }
  });

  test('the titlebar no longer relies on the load-time drag region', () => {
    const source = readFileSync(new URL('../src/components/TopBar.svelte', import.meta.url), 'utf8');
    assert.doesNotMatch(source, /class="[^"]*pywebview-drag-region/,
      'a second pywebview listener would move the window twice per event');
  });
});
