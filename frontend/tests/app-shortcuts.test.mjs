// App-level keyboard routing: Space is a Recorder-only shortcut (BUG-008).
//
// The test executes the REAL on:keydown handler from src/App.svelte: the app
// shell is compiled with the Svelte compiler and mounted, its child components
// are swapped for inert stubs (their rendering is not under test) while every
// `./lib` import stays the real module — the real store gate
// (spaceShortcutAllowed), the real fullscreen gate, the real recorder actions
// and the real bridge. Real KeyboardEvents dispatched at div/body/button
// targets then flow through that handler, so each assertion observes product
// behavior rather than a copy of the condition.
import { test, describe, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { compile } from 'svelte/compiler';
import { get } from 'svelte/store';
import { setupJsdom, withCompiledCacheLock } from './svelte-components.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC_ROOT = path.resolve(HERE, '../src');
// Inside the git-ignored tests/.compiled cache; the subdirectory keeps clear
// of loadComponents' rm of the cache root.
const OUT_DIR = path.join(HERE, '.compiled', 'app-shortcuts');
const SVELTE_CLIENT = pathToFileURL(
  path.resolve(HERE, '../node_modules/svelte/src/index-client.js'),
).href;

const dom = setupJsdom();

// Bridge calls the mounted App can make. The counters are the observable
// outcome of the real start()/stop()/setFullscreen() actions.
const calls = { start: 0, stop: 0, fullscreen: [] };
dom.window.pywebview = {
  api: {
    start_recording: async () => { calls.start += 1; return { ok: true }; },
    stop_recording: async () => { calls.stop += 1; return { ok: true }; },
    set_fullscreen: async (enabled) => {
      calls.fullscreen.push(enabled);
      return { ok: true, fullscreen: enabled };
    },
    configure_tray: async () => ({ ok: true }),
    get_initial_state: async () => ({ theme: 'dark', theme_style: 'studio', ui_language: 'en' }),
    // init()'s poll loop would otherwise keep re-arming timers for the whole
    // run: a never-settling promise parks it without holding the event loop.
    poll: () => new Promise(() => {}),
  },
};

const { view, recState, fullscreen, settingsOpen, messagesOpen, updateDialogOpen,
  exitConfirmOpen, localSetupDialog, guideState } = await import('../src/lib/store.js');
const { confirmRequest } = await import('../src/lib/confirm.js');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

// Compile the real App.svelte, pointing `svelte` at the client entry and every
// relative import at either the real module or the one compiled child stub.
// Returns the path of the compiled app module.
function compileAppShell() {
  mkdirSync(OUT_DIR, { recursive: true });
  const stubPath = path.join(OUT_DIR, 'stub.svelte.mjs');
  writeFileSync(
    stubPath,
    compile('<div class="app-stub"></div>', { generate: 'client', filename: 'stub.svelte' }).js.code,
    'utf8',
  );
  const stubUrl = pathToFileURL(stubPath).href;
  const appPath = path.join(OUT_DIR, 'App.svelte.mjs');
  let code = compile(
    readFileSync(path.join(SRC_ROOT, 'App.svelte'), 'utf8'),
    { generate: 'client', filename: 'App.svelte' },
  ).js.code;
  code = code.replace(
    /(from\s*)(['"])svelte\2/g,
    (match, prefix, quote) => `${prefix}${quote}${SVELTE_CLIENT}${quote}`,
  );
  code = code.replace(/(from\s*|import\s*)(['"])(\.[^'"]+)\2/g, (match, prefix, quote, spec) => {
    const target = spec.endsWith('.svelte')
      ? stubUrl
      : pathToFileURL(path.resolve(SRC_ROOT, spec)).href;
    return `${prefix}${quote}${target}${quote}`;
  });
  writeFileSync(appPath, code, 'utf8');
  return appPath;
}

const flush = async () => {
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
};

let instance = null;

before(async () => {
  let App;
  await withCompiledCacheLock(async () => {
    const appPath = compileAppShell();
    ({ default: App } = await import(pathToFileURL(appPath).href));
  });
  instance = mount(App, { target: document.body });
  await tick();
  await flush();
});

after(async () => {
  if (instance) await unmount(instance);
  rmSync(OUT_DIR, { recursive: true, force: true });
});

beforeEach(() => {
  calls.start = 0;
  calls.stop = 0;
  calls.fullscreen.length = 0;
  view.set('recorder');
  recState.set('idle');
  fullscreen.set(false);
  settingsOpen.set(false);
  messagesOpen.set(false);
  updateDialogOpen.set(false);
  exitConfirmOpen.set(false);
  confirmRequest.set(null);
  guideState.update((state) => ({ ...state, open: false }));
  localSetupDialog.update((state) => ({ ...state, open: false }));
  for (const probe of document.querySelectorAll('.space-probe')) probe.remove();
});

const keydown = (init) => new dom.window.KeyboardEvent('keydown', {
  bubbles: true, cancelable: true, ...init,
});
const space = (init = {}) => keydown({ key: ' ', code: 'Space', ...init });

// A plain, focusable-looking DIV: the target class BUG-008 was filed from
// (a reader surface, not a control).
function probe() {
  const div = document.createElement('div');
  div.className = 'space-probe';
  document.body.append(div);
  return div;
}

const press = (target, event) => {
  target.dispatchEvent(event);
  return event;
};

describe('BUG-008: Space in reader views is never the recording shortcut', () => {
  test('History: Space on a plain div neither starts nor swallows scrolling', async () => {
    view.set('history');
    const event = press(probe(), space());
    await flush();
    assert.equal(event.defaultPrevented, false, 'native scrolling must stay available');
    assert.equal(calls.start, 0, 'no recording may start from a reader view');
    assert.equal(calls.stop, 0);
    assert.equal(get(recState), 'idle');
  });

  test('History while recording: Space does not stop the recording', async () => {
    view.set('history');
    recState.set('recording');
    const event = press(probe(), space());
    await flush();
    assert.equal(event.defaultPrevented, false);
    assert.equal(calls.stop, 0, 'the open meeting keeps its recording');
    assert.equal(get(recState), 'recording');
  });

  test('transcript workspace: Space on body while paused does not stop', async () => {
    view.set('transcript');
    recState.set('paused');
    const event = press(document.body, space());
    await flush();
    assert.equal(event.defaultPrevented, false);
    assert.equal(calls.stop, 0);
    assert.equal(get(recState), 'paused', 'the paused recording must stay paused');
  });

  test('transcript workspace: Space on a div while idle never starts', async () => {
    view.set('transcript');
    const event = press(probe(), space());
    await flush();
    assert.equal(event.defaultPrevented, false);
    assert.equal(calls.start, 0);
    assert.equal(get(recState), 'idle');
  });
});

describe('Space stays the Recorder shortcut inside the Recorder view', () => {
  test('idle Space starts through the real bridge call', async () => {
    const event = press(probe(), space());
    await flush();
    assert.equal(calls.start, 1);
    assert.equal(calls.stop, 0);
    assert.equal(event.defaultPrevented, true, 'the page must not scroll behind the recorder');
  });

  test('Space stops a recording and a paused session', async () => {
    recState.set('recording');
    press(probe(), space());
    await flush();
    assert.equal(calls.stop, 1);

    recState.set('paused');
    press(probe(), space());
    await flush();
    assert.equal(calls.stop, 2);
    assert.equal(get(recState), 'saving', 'the accepted Stop intent reflects immediately');
  });

  test('key auto-repeat is not a second start', async () => {
    const event = press(probe(), space({ repeat: true }));
    await flush();
    assert.equal(calls.start, 0);
    assert.equal(calls.stop, 0);
    assert.equal(event.defaultPrevented, false);
  });

  test('an IME composition Space never starts a recording', async () => {
    const event = press(probe(), space({ isComposing: true }));
    await flush();
    assert.equal(calls.start, 0, 'a composing Space belongs to the IME');
    assert.equal(event.defaultPrevented, false);
  });

  test('a modal owns Space while it is open', async () => {
    settingsOpen.set(true);
    const event = press(probe(), space());
    await flush();
    assert.equal(calls.start, 0);
    assert.equal(calls.stop, 0);
    assert.equal(event.defaultPrevented, false);
  });

  test('interactive controls keep their own Space behavior', async () => {
    const button = document.createElement('button');
    document.body.append(button);
    const event = press(button, space());
    await flush();
    assert.equal(calls.start, 0, 'a focused button presses itself, not the recorder');
    assert.equal(event.defaultPrevented, false);
  });
});

describe('F11 and Escape stay global outside the Recorder', () => {
  test('F11 toggles full screen and back from a reader view', async () => {
    view.set('history');
    const on = press(probe(), keydown({ key: 'F11', code: 'F11' }));
    await flush();
    assert.equal(on.defaultPrevented, true);
    assert.equal(get(fullscreen), true);

    const off = press(probe(), keydown({ key: 'F11', code: 'F11' }));
    await flush();
    assert.equal(off.defaultPrevented, true);
    assert.equal(get(fullscreen), false);
    assert.deepEqual(calls.fullscreen, [true, false]);
  });

  test('Escape leaves full screen from a reader view', async () => {
    view.set('history');
    fullscreen.set(true);
    const event = press(probe(), keydown({ key: 'Escape', code: 'Escape' }));
    await flush();
    assert.equal(event.defaultPrevented, true);
    assert.equal(get(fullscreen), false);
    assert.deepEqual(calls.fullscreen, [false]);
  });

  test('an open dialog keeps Escape for itself', async () => {
    view.set('history');
    fullscreen.set(true);
    settingsOpen.set(true);
    const event = press(probe(), keydown({ key: 'Escape', code: 'Escape' }));
    await flush();
    assert.equal(event.defaultPrevented, false);
    assert.equal(get(fullscreen), true);
    assert.deepEqual(calls.fullscreen, []);
  });
});

describe('harness', () => {
  test('the real App shell is mounted with stubbed children', () => {
    assert.ok(document.querySelector('.app .layout .content'), 'App shell rendered');
    assert.ok(document.querySelector('.app .app-stub'), 'child components are the inert stubs');
  });
});
