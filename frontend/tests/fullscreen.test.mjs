// Full screen: the F11/Escape keyboard gate and the bridge <-> store sync.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';

import { fullscreenShortcut } from '../src/lib/fullscreen.js';
import { setupPywebviewMock } from './helpers.mjs';

describe('fullscreenShortcut', () => {
  test('F11 toggles full screen in both directions', () => {
    assert.equal(fullscreenShortcut({ key: 'F11' }, { fullscreen: false }), 'toggle');
    assert.equal(fullscreenShortcut({ key: 'F11' }, { fullscreen: true }), 'toggle');
  });

  test('F11 still toggles while a dialog is open', () => {
    assert.equal(
      fullscreenShortcut({ key: 'F11' }, { fullscreen: false, modalOpen: true }),
      'toggle',
    );
  });

  test('Escape leaves full screen when no dialog is open', () => {
    assert.equal(
      fullscreenShortcut({ key: 'Escape' }, { fullscreen: true, modalOpen: false }),
      'exit',
    );
  });

  test('Escape is ignored while a dialog is open', () => {
    assert.equal(
      fullscreenShortcut({ key: 'Escape' }, { fullscreen: true, modalOpen: true }),
      null,
    );
  });

  test('Escape is ignored outside full screen', () => {
    assert.equal(
      fullscreenShortcut({ key: 'Escape' }, { fullscreen: false, modalOpen: false }),
      null,
    );
  });

  test('repeats and unrelated keys are ignored', () => {
    assert.equal(fullscreenShortcut({ key: 'F11', repeat: true }, { fullscreen: false }), null);
    assert.equal(fullscreenShortcut({ key: 'Enter' }, { fullscreen: true }), null);
    assert.equal(fullscreenShortcut(null, { fullscreen: true }), null);
  });
});

const calls = [];
const pywebviewApi = setupPywebviewMock({
  set_fullscreen: async (enabled) => {
    calls.push(enabled);
    return { ok: true, fullscreen: enabled };
  },
});
const { setFullscreen } = await import('../src/lib/bridge.js');
const { fullscreen } = await import('../src/lib/store.js');

describe('setFullscreen', () => {
  test('calls the bridge and mirrors the returned state', async () => {
    assert.equal(await setFullscreen(true), true);
    assert.equal(get(fullscreen), true);
    assert.equal(await setFullscreen(false), false);
    assert.equal(get(fullscreen), false);
    assert.deepEqual(calls, [true, false]);
  });

  test('rolls back to the previous state when the bridge refuses', async () => {
    fullscreen.set(true);
    calls.length = 0;
    pywebviewApi.set_fullscreen = async (enabled) => {
      calls.push(enabled);
      return { ok: false, fullscreen: false };
    };
    assert.equal(await setFullscreen(false), true);
    assert.equal(get(fullscreen), true);
    assert.deepEqual(calls, [false]);
  });
});
