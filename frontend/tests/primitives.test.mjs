import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compile } from 'svelte/compiler';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import {
  firstActionableIndex,
  focusCycleIndex,
  restoreFocus,
  tabbableControls,
} from '../src/lib/focus-trap.js';
import { popupPlacement } from '../src/lib/popup.js';

const __dirname = dirname(fileURLToPath(import.meta.url));

// --- DOM environment -------------------------------------------------------

const dom = setupJsdom();
// jsdom has no ResizeObserver; Svelte's bind:clientWidth (TranscriptView)
// needs one. Layout is not measured here, so a no-op observer is enough.
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
}

// ExitConfirmDialog calls bridge.call('cancel_exit_confirm') on cancel.
// The mock must be installed before bridge.js is imported (it reads
// window.pywebview.api lazily at call time, so a pre-set object is enough).
dom.window.pywebview = {
  api: {
    cancel_exit_confirm: async () => ({ ok: true }),
  },
};

const {
  exitConfirmOpen, messagesOpen, pushMessage, clearMessages,
  transcript, transcriptDraft, transcriptQuality, themName,
} = await import('../src/lib/store.js');
const { motionReduced } = await import('../src/lib/motion.js');
const { spaceShortcutAllowed } = await import('../src/lib/shortcuts.js');
const { SETTINGS_NAV, settingsNavIndex } = await import('../src/lib/settings-nav.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/Dialog.svelte',
    'components/ConfirmDialog.svelte',
    'components/Dropdown.svelte',
    'components/TranscriptView.svelte',
    'components/ConversationDisc.svelte', 'components/TranscriptionProgress.svelte',
    'components/ProgressBar.svelte',
    'components/TemplatePickerDialog.svelte',
    'components/ImproveTranscriptDialog.svelte',
    'components/EmptyState.svelte',
    'components/ExitConfirmDialog.svelte',
    'components/Expandable.svelte',
    'components/MessagesDialog.svelte',
  ]);
});

describe('modal and listbox keyboard regressions', () => {
  test('tab order includes native fields/links and one radio per group, excluding hidden/inert/disabled controls', () => {
    document.body.innerHTML = `<div id="scope">
      <input id="text"><select id="select"></select><textarea id="area"></textarea><a id="link" href="#">Help</a>
      <input type="radio" name="r" id="r1"><input type="radio" name="r" id="r2" checked>
      <input hidden><div style="display:none"><button>Hidden</button></div>
      <fieldset disabled><input></fieldset><div inert><input></div><button tabindex="-1">Skip</button>
    </div>`;
    assert.deepEqual(tabbableControls(document.getElementById('scope')).map((el) => el.id), ['text', 'select', 'area', 'link', 'r2']);
    document.getElementById('r2').checked = false;
    assert.equal(tabbableControls(document.getElementById('scope')).at(-1).id, 'r1');
    document.body.innerHTML = '';
  });

  test('disabling every control while open transfers focus to the modal', async () => {
    const { cleanup } = render(components.Dialog, { title: 'Working', onClose: () => {} });
    try {
      await tick();
      document.querySelector('.close').disabled = true;
      await new Promise((resolve) => setTimeout(resolve, 0));
      assert.equal(document.activeElement, document.querySelector('.modal'));
      keydown('Tab');
      assert.equal(document.activeElement, document.querySelector('.modal'));
    } finally { cleanup(); }
  });

  test('pre-existing inert content stays inert after the last dialog closes', async () => {
    document.body.innerHTML = '<section inert><button>Hidden panel</button></section><button id="start">Open</button>';
    document.getElementById('start').focus();
    const instance = mount(components.Dialog, { target: document.body, props: { title: 'Test' } });
    await tick(); await unmount(instance);
    assert.ok(document.querySelector('section').hasAttribute('inert'));
    assert.equal(document.activeElement.id, 'start');
    document.body.innerHTML = '';
  });

  test('placement flips above and clamps to the right edge and narrow viewport', () => {
    const bottomRight = popupPlacement({ left: 720, right: 920, top: 570, bottom: 610, width: 200 }, 240, { width: 800, height: 620 });
    assert.equal(bottomRight.left + bottomRight.width, 792);
    assert.equal(bottomRight.top + bottomRight.maxHeight, 566);
    const narrow = popupPlacement({ left: 4, right: 284, top: 50, bottom: 90, width: 280 }, 800, { width: 250, height: 200 });
    assert.equal(narrow.width, 234);
    assert.ok(narrow.left >= 8 && narrow.top + narrow.maxHeight <= 192);
  });

  test('transcript actions are a disclosure; Escape and child-dialog close restore its trigger', async () => {
    transcript.set([{ text: 'Test meeting', start: 0, end: 1, speaker: 'me' }]);
    transcriptDraft.set(false); transcriptQuality.set('final');
    const { cleanup } = render(components.TranscriptView);
    try {
      await tick();
      const trigger = document.querySelector('.more > button');
      trigger.focus(); trigger.click(); await tick();
      const panel = document.getElementById(trigger.getAttribute('aria-controls'));
      assert.equal(panel.getAttribute('role'), 'group');
      assert.equal(trigger.getAttribute('aria-haspopup'), null);
      panel.querySelector('button').focus(); keydown('Escape'); await tick();
      assert.equal(document.activeElement, trigger);
      assert.equal(trigger.getAttribute('aria-expanded'), 'false');
      trigger.click(); await tick();
      document.querySelector('.more-item').click(); await tick();
      assert.ok(document.querySelector('[role="dialog"]'), 'template picker opens');
      keydown('Escape'); await tick();
      assert.equal(document.activeElement, trigger, 'the vanished action is not the restore target');
    } finally { cleanup(); transcript.set([]); }
  });

  test('a name too long for the name column puts every name above its text', async () => {
    // A long name widened the name column and narrowed every line of text.
    // jsdom has no layout: the view reports a wide width and the probe about
    // 7 px a character, close to the 13 px semibold speaker font.
    const proto = HTMLElement.prototype;
    Object.defineProperty(proto, 'clientWidth', {
      configurable: true, get() { return this.classList.contains('transcript-view') ? 900 : 0; },
    });
    Object.defineProperty(proto, 'scrollWidth', {
      configurable: true, get() { return this.classList.contains('name-probe') ? this.textContent.length * 7 : 0; },
    });
    themName.set('');
    transcript.set([
      { text: 'Hello there', start: 0, end: 1, speaker: 'me' },
      { text: 'So so so', start: 1, end: 2, speaker: 'them' },
    ]);
    transcriptDraft.set(false); transcriptQuality.set('final');
    const { cleanup } = render(components.TranscriptView);
    const flow = () => document.querySelector('.flow');
    try {
      await tick();
      assert.equal(flow().classList.contains('stacked'), false, 'short labels keep the name column');
      themName.set('Евгений Кунцевич'); await tick();
      assert.equal(flow().classList.contains('stacked'), true, 'a long name stacks the whole flow');
      assert.deepEqual([...document.querySelectorAll('.turn .speaker')].map((el) => el.textContent),
        ['me', 'Евгений Кунцевич'], 'a renamed voice relabels its turns at once');
      assert.equal(document.querySelector('.name-probe').textContent, '', 'the probe is left empty');
      // A search that hides the long name's turns keeps the layout steady.
      const search = document.querySelector('.search input');
      search.value = 'hello'; search.dispatchEvent(new Event('input')); await tick();
      assert.equal(document.querySelectorAll('.turn').length, 1);
      assert.equal(flow().classList.contains('stacked'), true);
      themName.set('Eve'); await tick();
      assert.equal(flow().classList.contains('stacked'), false, 'a short name brings the column back');
    } finally {
      cleanup(); transcript.set([]); themName.set('');
      delete proto.clientWidth; delete proto.scrollWidth;
    }
  });

  test('Tab leaves a listbox via its trigger to the next dialog control', async () => {
    const dialog = mount(components.Dialog, { target: document.body, props: { title: 'Settings', onClose: () => {} } });
    await tick();
    const body = document.querySelector('.body');
    const dropdown = mount(components.Dropdown, { target: body, props: { options: ['One', 'Two'] } });
    await tick();
    const next = document.createElement('button'); next.textContent = 'Next'; body.append(next);
    try {
      document.querySelector('.trigger').click(); await tick();
      keydown('Tab'); await tick();
      assert.equal(document.activeElement, next);
      assert.equal(document.querySelector('[role="listbox"]'), null);
    } finally { await unmount(dropdown); await unmount(dialog); document.body.innerHTML = ''; }
  });

  test('unknown reverse Tab starts at the last control', () => {
    assert.equal(focusCycleIndex(-1, 3, true), 2);
  });

  test('prompt input participates in the complete Tab cycle', async () => {
    const { cleanup } = render(components.ConfirmDialog, {
      open: true, title: 'Rename', prompt: true, initialValue: 'Meeting',
      cancelLabel: 'Cancel', confirmLabel: 'Save',
    });
    try {
      await tick();
      const input = document.querySelector('input');
      assert.equal(document.activeElement, input);
      keydown('Tab', { shiftKey: true });
      assert.equal(document.activeElement, document.querySelector('.close'));
      keydown('Tab');
      assert.equal(document.activeElement, input, 'input must not be skipped');
      keydown('Tab');
      assert.equal(document.activeElement.textContent, 'Cancel');
    } finally { cleanup(); }
  });

  test('confirmation starts on Cancel and all-disabled busy stays on the modal', async () => {
    const safe = render(components.ConfirmDialog, {
      open: true, title: 'Delete', danger: true, cancelLabel: 'Cancel', confirmLabel: 'Delete',
    });
    await tick();
    try { assert.equal(document.activeElement.textContent, 'Cancel'); }
    finally { safe.cleanup(); }
    const busy = render(components.ConfirmDialog, { open: true, title: 'Saving', busy: true });
    try {
      await tick();
      const modal = document.querySelector('.modal');
      assert.equal(document.activeElement, modal);
      keydown('Tab');
      assert.equal(document.activeElement, modal);
      keydown('Tab', { shiftKey: true });
      assert.equal(document.activeElement, modal);
    } finally { busy.cleanup(); }
  });

  test('disabled close blocks Escape and pointer dismiss; backdrop is not a tab stop', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'Busy', onClose: () => closed++, closeDisabled: true,
    });
    try {
      await tick();
      keydown('Escape');
      document.querySelector('.backdrop').click();
      assert.equal(closed, 0);
      const backdrop = document.querySelector('.backdrop');
      assert.equal(backdrop.getAttribute('aria-hidden'), 'true');
      assert.equal(backdrop.tabIndex, -1);
    } finally { cleanup(); }
  });

  test('clicking a non-focusable backdrop cannot leave focus on the document body', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'Downloading', onClose: () => {}, closeHidden: true,
      closeDisabled: true, backdropClickable: false,
    });
    try {
      await tick();
      const modal = document.querySelector('.modal');
      // Native Chromium blurs to body without sending body a focusin event.
      modal.blur();
      assert.equal(document.activeElement, document.body);
      await new Promise((resolve) => setTimeout(resolve, 0));
      assert.equal(document.activeElement, modal);
    } finally { cleanup(); }
  });

  test('nested dialogs isolate the background, close only the top and restore parent then opener', async () => {
    document.body.innerHTML = '<main><button id="opener">Settings</button></main>';
    const opener = document.getElementById('opener');
    opener.focus();
    let parentClosed = 0;
    let childClosed = 0;
    const parent = mount(components.Dialog, { target: document.querySelector('main'), props: {
      title: 'Parent', onClose: () => parentClosed++,
    } });
    await tick();
    const parentModal = document.querySelector('.modal');
    const parentButton = parentModal.querySelector('.close');
    const child = mount(components.Dialog, { target: parentModal.querySelector('.body'), props: {
      title: 'Child', onClose: () => childClosed++,
    } });
    try {
      await tick();
      const childModal = [...document.querySelectorAll('.modal')].find((el) => el !== parentModal);
      assert.ok(document.querySelector('main').inert);
      assert.ok(parentModal.closest('.overlay').inert);
      assert.equal(childModal.closest('[inert]'), null, 'the child has no inert ancestor');
      opener.focus();
      assert.ok(childModal.contains(document.activeElement), 'programmatic focus cannot escape');
      keydown('Escape');
      assert.equal(childClosed, 1);
      assert.equal(parentClosed, 0);
      await unmount(child);
      assert.equal(document.activeElement, parentButton);
      await unmount(parent);
      assert.equal(document.activeElement, opener);
      assert.equal(document.querySelector('main').inert, false);
    } finally {
      await unmount(child); await unmount(parent); document.body.innerHTML = '';
    }
  });

  test('removing an opener returns focus to a useful main control', async () => {
    document.body.innerHTML = '<main><button id="next">Next meeting</button><button id="gone">Delete</button></main>';
    document.getElementById('gone').focus();
    const instance = mount(components.Dialog, { target: document.body, props: { title: 'Delete', onClose: () => {} } });
    await tick();
    document.getElementById('gone').remove();
    await unmount(instance);
    assert.equal(document.activeElement.id, 'next');
    document.body.innerHTML = '';
  });

  test('subtitle describes the dialog and the default close button has a name', async () => {
    const { cleanup } = render(components.Dialog, { title: 'Title', subtitle: 'Description', onClose: () => {} });
    try {
      await tick();
      const modal = document.querySelector('.modal');
      assert.equal(document.getElementById(modal.getAttribute('aria-describedby'))?.textContent, 'Description');
      assert.ok(document.querySelector('.close').getAttribute('aria-label'));
    } finally { cleanup(); }
  });

  test('listbox owns focus and stable IDs; navigation skips disabled options and supports type-ahead', async () => {
    const { cleanup } = render(components.Dropdown, {
      ariaLabel: 'Model', value: 'Alpha', options: [
        { label: 'Local', options: ['Alpha', { value: 'Beta', label: 'Beta', disabled: true }, 'Gamma', 'Delta'] },
      ],
    });
    try {
      await tick(); document.querySelector('.trigger').click(); await tick();
      const list = document.querySelector('[role="listbox"]');
      assert.equal(document.activeElement, list);
      assert.equal(document.querySelector('.trigger').getAttribute('aria-controls'), list.id);
      const activeText = () => document.getElementById(list.getAttribute('aria-activedescendant'))?.textContent.trim();
      assert.equal(activeText(), 'Alpha');
      keydown('ArrowDown'); await tick(); assert.equal(activeText(), 'Gamma');
      keydown('End'); await tick(); assert.equal(activeText(), 'Delta');
      keydown('Home'); await tick(); assert.equal(activeText(), 'Alpha');
      keydown('g'); await tick(); assert.equal(activeText(), 'Gamma');
      keydown(' '); await tick();
      assert.equal(document.querySelector('[role="listbox"]'), null);
      assert.equal(document.activeElement, document.querySelector('.trigger'));
    } finally { cleanup(); }
  });

  test('first Escape closes a listbox, second Escape closes its dialog', async () => {
    let closed = 0;
    const dialog = mount(components.Dialog, { target: document.body, props: { title: 'Settings', onClose: () => closed++ } });
    await tick();
    const dropdown = mount(components.Dropdown, { target: document.querySelector('.body'), props: {
      ariaLabel: 'Language', options: ['English', 'Deutsch'], value: 'English',
    } });
    try {
      await tick(); document.querySelector('.trigger').click(); await tick();
      keydown('Escape'); await tick();
      assert.equal(closed, 0);
      assert.equal(document.querySelector('[role="listbox"]'), null);
      assert.equal(document.activeElement, document.querySelector('.trigger'));
      keydown('Escape'); assert.equal(closed, 1);
    } finally { await unmount(dropdown); await unmount(dialog); document.body.innerHTML = ''; }
  });

  test('all-disabled options have no active descendant and pointer selection returns focus', async () => {
    const empty = render(components.Dropdown, { options: [{ value: 'x', label: 'Unavailable', disabled: true }] });
    try {
      await tick(); document.querySelector('.trigger').click(); await tick();
      assert.equal(document.querySelector('[role="listbox"]').getAttribute('aria-activedescendant'), null);
      keydown('ArrowUp'); keydown('Home'); keydown('End'); await tick();
      assert.equal(document.querySelector('[role="listbox"]').getAttribute('aria-activedescendant'), null);
    } finally { empty.cleanup(); }
    const pick = render(components.Dropdown, { options: ['One', 'Two'] });
    try {
      await tick(); document.querySelector('.trigger').click(); await tick();
      document.querySelectorAll('[role="option"]')[1].click(); await tick();
      assert.equal(document.activeElement, document.querySelector('.trigger'));
    } finally { pick.cleanup(); }
  });
});

function render(Component, props = {}) {
  const instance = mount(Component, { target: document.body, props });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

function keydown(key, { shiftKey = false } = {}) {
  // The focus-trap Tab handler lives on the modal element, so dispatch from
  // the focused node and let the event bubble; the Dialog Escape handler is on
  // <svelte:window>, which the bubbling event also reaches.
  const target = document.activeElement || window;
  target.dispatchEvent(new window.KeyboardEvent('keydown', {
    key, bubbles: true, cancelable: true, shiftKey,
  }));
}

// --- focus-trap.js (pure logic, no DOM) ------------------------------------

describe('focus-trap.js', () => {
  test('firstActionableIndex returns the first enabled control', () => {
    assert.equal(firstActionableIndex([{ disabled: true }, { disabled: false }, {}]), 1);
  });
  test('firstActionableIndex returns 0 when everything is disabled', () => {
    assert.equal(firstActionableIndex([{ disabled: true }, { disabled: true }]), 0);
  });
  test('firstActionableIndex returns 0 for an empty list', () => {
    assert.equal(firstActionableIndex([]), 0);
  });
  test('firstActionableIndex ignores controls without a disabled flag', () => {
    assert.equal(firstActionableIndex([{}, { disabled: true }]), 0);
  });

  test('focusCycleIndex advances forward and wraps', () => {
    assert.equal(focusCycleIndex(0, 3), 1);
    assert.equal(focusCycleIndex(1, 3), 2);
    assert.equal(focusCycleIndex(2, 3), 0);
  });
  test('focusCycleIndex moves backward with shift and wraps', () => {
    assert.equal(focusCycleIndex(0, 3, true), 2);
    assert.equal(focusCycleIndex(2, 3, true), 1);
  });
  test('focusCycleIndex treats an out-of-range current index as 0', () => {
    assert.equal(focusCycleIndex(-1, 3), 0);
    assert.equal(focusCycleIndex(5, 3), 0);
  });
  test('focusCycleIndex returns -1 when there are no controls', () => {
    assert.equal(focusCycleIndex(0, 0), -1);
  });

  test('restoreFocus focuses an element with focus()', () => {
    let focused = false;
    restoreFocus({ focus: () => { focused = true; } });
    assert.equal(focused, true);
  });
  test('restoreFocus ignores null/undefined safely', () => {
    assert.doesNotThrow(() => restoreFocus(null));
    assert.doesNotThrow(() => restoreFocus(undefined));
  });
});

// --- Dialog -----------------------------------------------------------------

describe('Dialog', () => {
  test('renders title, subtitle, close button and a labelled dialog', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'Confirm exit',
      subtitle: 'A recording is in progress.',
      onClose: () => {},
    });
    await tick();

    const modal = document.querySelector('.modal');
    assert.ok(modal, 'modal element renders');
    assert.equal(modal.getAttribute('role'), 'dialog');
    assert.equal(modal.getAttribute('aria-modal'), 'true');

    const titleId = modal.getAttribute('aria-labelledby');
    assert.ok(titleId);
    assert.equal(document.getElementById(titleId)?.textContent, 'Confirm exit');
    assert.equal(document.querySelector('.head p')?.textContent, 'A recording is in progress.');
    assert.ok(document.querySelector('.close'), 'close button renders');

    cleanup();
  });

  test('close button fires onClose', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => closed++,
    });
    await tick();
    document.querySelector('.close').click();
    assert.equal(closed, 1);
    cleanup();
  });

  test('backdrop click fires onClose', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => closed++,
    });
    await tick();
    document.querySelector('.backdrop').click();
    assert.equal(closed, 1);
    cleanup();
  });

  test('Escape fires onClose; other keys do not', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => closed++,
    });
    await tick();
    keydown('Enter');
    assert.equal(closed, 0, 'non-Escape key must not close');
    keydown('Escape');
    assert.equal(closed, 1);
    cleanup();
  });

  test('Escape without onClose is a no-op', async () => {
    const { cleanup } = render(components.Dialog, { title: 'T' });
    await tick();
    assert.doesNotThrow(() => keydown('Escape'));
    assert.ok(document.querySelector('.modal'), 'dialog stays mounted');
    cleanup();
  });

  test('closeHidden removes the close button', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => {}, closeHidden: true,
    });
    await tick();
    assert.equal(document.querySelector('.close'), null);
    cleanup();
  });

  test('closeDisabled blocks the close button', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => closed++, closeDisabled: true,
    });
    await tick();
    document.querySelector('.close').click();
    assert.equal(closed, 0);
    assert.equal(document.querySelector('.close').disabled, true);
    cleanup();
  });

  test('backdropClickable=false does not close on backdrop click', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => closed++, backdropClickable: false,
    });
    await tick();
    document.querySelector('.backdrop').click();
    assert.equal(closed, 0);
    cleanup();
  });

  test('zIndex is applied to the overlay', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => {}, zIndex: 160,
    });
    await tick();
    assert.equal(document.querySelector('.overlay').style.zIndex, '160');
    cleanup();
  });

  test('headBordered adds the bordered variant', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => {}, headBordered: true,
    });
    await tick();
    assert.ok(document.querySelector('.modal.head-bordered'));
    cleanup();
  });

  test('headless drops the header but keeps the accessible title and a floating close', async () => {
    let closed = 0;
    const { cleanup } = render(components.Dialog, {
      title: 'Hidden title', onClose: () => closed++, headless: true, size: 'xl',
    });
    await tick();
    assert.equal(document.querySelector('.head'), null, 'no visible header');
    const hidden = document.querySelector('h2.sr-only');
    assert.ok(hidden, 'the accessible title survives');
    assert.equal(hidden.textContent.trim(), 'Hidden title');
    const modal = document.querySelector('.modal');
    assert.equal(modal.getAttribute('aria-labelledby'), hidden.id);
    const close = modal.querySelector(':scope > .headless-close');
    assert.ok(close, 'the floating close renders on the modal itself');
    close.click();
    assert.equal(closed, 1, 'the floating close dismisses');
    cleanup();
  });

  test('modalTabindex is forwarded to the modal element', async () => {
    const { cleanup } = render(components.Dialog, {
      title: 'T', onClose: () => {}, modalTabindex: -1,
    });
    await tick();
    assert.equal(document.querySelector('.modal').tabIndex, -1);
    cleanup();
  });
});

// --- EmptyState --------------------------------------------------------------

describe('EmptyState', () => {
  test('renders title and description; no icon box without an icon slot', async () => {
    const { cleanup } = render(components.EmptyState, {
      title: 'Nothing found',
      description: 'Try another query.',
    });
    await tick();

    const el = document.querySelector('.empty-state');
    assert.ok(el);
    assert.equal(el.querySelector('h3').textContent, 'Nothing found');
    assert.equal(el.querySelector('p').textContent, 'Try another query.');
    assert.equal(el.querySelector('.empty-icon'), null, 'no icon slot -> no icon box');
    cleanup();
  });

  test('card variant applies the panel class, plain does not', async () => {
    const { cleanup } = render(components.EmptyState, { title: 'T', variant: 'card' });
    await tick();
    assert.ok(document.querySelector('.empty-state.panel'));
    cleanup();

    const { cleanup: c2 } = render(components.EmptyState, { title: 'T', variant: 'plain' });
    await tick();
    assert.equal(document.querySelector('.empty-state.panel'), null);
    c2();
  });

  test('iconVariant danger sets danger-icon, plain sets plain-icon', async () => {
    const { cleanup } = render(components.EmptyState, { title: 'T', iconVariant: 'danger' });
    await tick();
    assert.ok(document.querySelector('.empty-state.danger-icon'));
    cleanup();

    const { cleanup: c2 } = render(components.EmptyState, { title: 'T', iconVariant: 'plain' });
    await tick();
    assert.ok(document.querySelector('.empty-state.plain-icon'));
    c2();
  });

  test('fill stretches to fill the parent', async () => {
    const { cleanup } = render(components.EmptyState, { title: 'T', fill: true });
    await tick();
    assert.ok(document.querySelector('.empty-state.fill'));
    cleanup();
  });

  test('width prop sets the inline width', async () => {
    const { cleanup } = render(components.EmptyState, {
      title: 'T', width: '420px',
    });
    await tick();
    // A simple length so jsdom's CSSOM (which rejects min()) can parse it.
    assert.equal(document.querySelector('.empty-state').style.width, '420px');
    cleanup();
  });

});

// --- Expandable (grid-rows collapsible wrapper) -------------------------------

describe('Expandable', () => {
  // jsdom does not reflect the inert IDL attribute back to an HTML attribute
  // (it stores the property only), so these assert on the `.inert` property,
  // which is exactly what the component sets and what browsers reflect.
  test('collapsed: no open class, inert content, clip wraps the slot', () => {
    const { cleanup } = render(components.Expandable, { open: false });
    try {
      const wrap = document.querySelector('.expandable');
      assert.ok(wrap, 'wrapper renders');
      assert.ok(!wrap.classList.contains('open'), 'no open class while collapsed');
      assert.equal(wrap.inert, true, 'collapsed content is inert (untabbable)');
      assert.ok(wrap.querySelector('.clip'), 'clip wraps the slot content');
    } finally {
      cleanup();
    }
  });

  test('open: adds the open class and removes inert', async () => {
    const { cleanup } = render(components.Expandable, { open: true });
    try {
      const wrap = document.querySelector('.expandable');
      assert.ok(wrap.classList.contains('open'), 'open class while expanded');
      assert.equal(wrap.inert, false, 'expanded content is focusable');
      await tick();
      // While the expand transition runs the clip still hides overflow
      // (the grid-rows trick needs it); jsdom reports transitions as 0s,
      // so the settled state is reached synchronously — exactly the
      // reduced-motion path. The settled class is what releases
      // `.expandable.settled .clip` to overflow: visible in theme terms;
      // jsdom cannot cascade component styles, so the class is the proof.
      assert.ok(wrap.classList.contains('settled'),
        'zero-transition (reduced motion) settles immediately');
    } finally {
      cleanup();
    }
  });

  test('settled only comes from the expand end, never from a closed panel', async () => {
    // The collapse transition ends with the same property name; settling on
    // it would leave overflow visible on a closed (0fr) panel and bleed its
    // content. (The harness cannot mutate a mounted component's props, so
    // the open->closed re-arm is pinned through this guard instead: the same
    // `open` check keeps a closed panel from ever gaining the class.)
    const { cleanup } = render(components.Expandable, { open: false });
    try {
      await tick();
      const wrap = document.querySelector('.expandable');
      wrap.dispatchEvent(new window.TransitionEvent('transitionend', {
        propertyName: 'grid-template-rows', bubbles: true,
      }));
      await tick();
      assert.ok(!wrap.classList.contains('settled'),
        'a closed panel must keep its clip (the 0fr track relies on it)');
    } finally {
      cleanup();
    }
  });

  test('renders slot content inside the clip', async () => {
    // The default slot is passed programmatically as a snippet function; the
    // interop path needs $$slots flagged so slot() resolves to the children
    // prop (the same wiring the compiler produces for real slot usage).
    const instance = mount(components.Expandable, {
      target: document.body,
      props: {
        open: true,
        '$$slots': { default: true },
        children: (anchor) => {
          const div = document.createElement('div');
          div.className = 'slot-content';
          div.textContent = 'hello';
          anchor.before(div);
        },
      },
    });
    try {
      await tick();
      const slot = document.querySelector('.clip .slot-content');
      assert.ok(slot, 'slot content lands inside the clip');
      assert.equal(slot.textContent, 'hello');
    } finally {
      unmount(instance);
      document.body.innerHTML = '';
    }
  });
});

// --- motion.js (reduced-motion signal) --------------------------------------

describe('motion.js', () => {
  test('animations enabled and no OS preference means full motion', () => {
    assert.equal(motionReduced(true, false), false);
    assert.equal(motionReduced(undefined, false), false, 'missing setting defaults to animated');
  });
  test('the app toggle alone disables motion', () => {
    assert.equal(motionReduced(false, false), true);
  });
  test('the OS preference alone disables motion', () => {
    assert.equal(motionReduced(true, true), true);
  });
  test('either signal disables motion (OR semantics)', () => {
    assert.equal(motionReduced(false, true), true);
  });
});

// --- ExitConfirmDialog (Dialog + focus trap integration) ----------------------

describe('ExitConfirmDialog focus trap', () => {
  test('focuses the first control on open and cycles with Tab / Shift+Tab', async () => {
    exitConfirmOpen.set(false);
    await tick();
    const { cleanup } = render(components.ExitConfirmDialog, {});
    await tick();

    exitConfirmOpen.set(true);
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));

    // Dialog slot wiring: icon slot renders in the header, footer slot holds the actions.
    assert.ok(document.querySelector('.modal .head-icon'), 'icon slot renders in the header');
    assert.ok(document.querySelector('.modal .foot'), 'footer slot renders');

    // controls[0] is the header close (icon) button; the dialog focuses the
    // "keep working" footer button on open.
    const controls = [...document.querySelectorAll('.modal button:not([disabled])')];
    assert.ok(controls.length >= 3, `expected >=3 buttons, got ${controls.length}`);
    const keepWorking = controls.find((b) => b.textContent.trim() === 'Keep working');
    assert.ok(keepWorking, 'keep working button exists');
    assert.equal(
      document.activeElement,
      keepWorking,
      'focus lands on the keep working button',
    );

    const startIndex = controls.indexOf(keepWorking);
    keydown('Tab');
    assert.equal(document.activeElement, controls[startIndex + 1], 'Tab moves to the next control');
    keydown('Tab');
    assert.equal(document.activeElement, controls[startIndex + 2], 'Tab moves again');
    keydown('Tab');
    assert.equal(document.activeElement, controls[0], 'Tab wraps to the first control');

    keydown('Tab', { shiftKey: true });
    assert.equal(document.activeElement, controls[controls.length - 1], 'Shift+Tab wraps backward');

    exitConfirmOpen.set(false);
    await tick();
    cleanup();
  });

  test('Escape closes the dialog via the Dialog shell', async () => {
    exitConfirmOpen.set(false);
    await tick();
    const { cleanup } = render(components.ExitConfirmDialog, {});
    await tick();

    exitConfirmOpen.set(true);
    await tick();
    assert.ok(document.querySelector('.modal'), 'dialog opens');

    keydown('Escape');
    await tick();
    assert.equal(get(exitConfirmOpen), false, 'Escape cancels the exit confirm');
    assert.equal(document.querySelector('.modal'), null, 'dialog unmounts');

    cleanup();
  });
});

// --- MessagesDialog (dialog + focus trap integration) -------------------------

describe('MessagesDialog focus trap', () => {
  test('focuses a control on open and restores the opener on close', async () => {
    clearMessages();
    messagesOpen.set(false);
    pushMessage({ message: 'boom' });
    await tick();

    const opener = document.createElement('button');
    opener.textContent = 'open log';
    document.body.appendChild(opener);
    opener.focus();

    const { cleanup } = render(components.MessagesDialog, {});
    await tick();
    messagesOpen.set(true);
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const modal = document.querySelector('.modal');
    assert.ok(modal, 'dialog opens');
    assert.ok(
      modal.contains(document.activeElement),
      'focus moves inside the dialog instead of staying on the opener',
    );

    const controls = [...modal.querySelectorAll('button:not([disabled])')];
    const index = controls.indexOf(document.activeElement);
    assert.ok(index >= 0, 'the focused element is an actionable control');

    keydown('Tab');
    assert.equal(
      document.activeElement,
      controls[(index + 1) % controls.length],
      'Tab cycles inside the dialog',
    );
    keydown('Tab', { shiftKey: true });
    assert.equal(document.activeElement, controls[index], 'Shift+Tab cycles back');

    messagesOpen.set(false);
    await tick();
    assert.equal(document.activeElement, opener, 'focus returns to the opener');

    clearMessages();
    cleanup();
  });
});

// --- settings-nav.js (nav order behind the sliding plate) ---------------------

describe('settings-nav.js', () => {
  test('the nav order is stable and every section maps to its row', () => {
    assert.deepEqual(
      SETTINGS_NAV.map((entry) => entry.key),
      ['models', 'ai', 'recording', 'meet', 'interview', 'appearance', 'keys', 'assistants', 'general'],
    );
    SETTINGS_NAV.forEach((entry, index) => {
      assert.equal(settingsNavIndex(entry.key), index);
      assert.ok(entry.labelKey.startsWith('settings.'));
    });
  });

  test('an unknown section falls back to the first row', () => {
    assert.equal(settingsNavIndex('nope'), 0);
  });
});

// --- shortcuts.js (global Space gate) -----------------------------------------

describe('shortcuts.js', () => {
  const element = (tagName, isContentEditable = false) => ({ tagName, isContentEditable });

  test('allows Space on plain UI while no modal is open', () => {
    assert.equal(spaceShortcutAllowed(element('DIV'), false), true);
  });

  test('blocks Space while any modal is open', () => {
    assert.equal(spaceShortcutAllowed(element('DIV'), true), false);
  });


  test('Space activates native buttons and listboxes without starting a recording', () => {
    for (const tag of ['BUTTON', 'A', 'SUMMARY']) assert.equal(spaceShortcutAllowed(element(tag), false), false);
    const list = document.createElement('ul'); list.setAttribute('role', 'listbox');
    assert.equal(spaceShortcutAllowed(list, false), false);
  });

  test('blocks Space when a text field or contenteditable owns the key', () => {
    assert.equal(spaceShortcutAllowed(element('INPUT'), false), false);
    assert.equal(spaceShortcutAllowed(element('TEXTAREA'), false), false);
    assert.equal(spaceShortcutAllowed(element('SELECT'), false), false);
    assert.equal(spaceShortcutAllowed(element('DIV', true), false), false);
  });
});

// --- theme.css selection primitives ------------------------------------------

describe('theme.css selection primitives', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('segmented tracks and chips share one lit active fill', () => {
    assert.match(css, /\.seg-control\s*\{/);
    assert.match(css, /\.choice-chip\s*\{/);
    assert.match(css, /\.seg-control button\.active[\s\S]*?var\(--on-accent\)[\s\S]*?var\(--accent\)/);
    assert.match(css, /\.choice-chip\.active[\s\S]*?var\(--on-accent\)[\s\S]*?var\(--accent\)/);
  });

  test('link buttons have one shared style', () => {
    assert.match(css, /\.btn-link\s*\{/);
  });
});

// --- theme.css spinners -------------------------------------------------------

describe('theme.css spinners', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('rotation happens about the glyph center, never the wrapper line box', () => {
    assert.match(css, /\.spin \{[^}]*animation: spin 1s linear infinite;[^}]*transform-origin: center/);
    assert.match(css, /\.spin:not\(svg\) \{[^}]*display: inline-flex/);
  });
});

// --- theme.css status pills ---------------------------------------------------

describe('theme.css status pills', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('defines one badge recipe with tone and counter variants', () => {
    assert.match(css, /\.status-pill\s*\{/);
    assert.match(css, /\.status-pill-sm\s*\{/);
    for (const tone of ['ok', 'warn', 'danger', 'accent']) {
      assert.match(css, new RegExp(`\\.status-pill\\.${tone}\\s*\\{`));
    }
  });

  test('tones tint the plate with their own ink', () => {
    assert.match(css, /\.status-pill\.ok\s*\{[^}]*color-mix\(in srgb, var\(--success-text\) 14%/);
    assert.match(css, /\.status-pill\.warn\s*\{[^}]*color-mix\(in srgb, var\(--warning-text\) 14%/);
  });
});

// --- theme.css indicator lamps -------------------------------------------------

describe('theme.css indicator lamps', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('defines one lamp recipe with semantic tones', () => {
    assert.match(css, /\.lamp \{[^}]*width: 7px; height: 7px;[^}]*border-radius: 50%/);
    for (const tone of ['ok', 'warn', 'danger', 'accent', 'pause']) {
      assert.match(css, new RegExp(`\\.lamp\\.${tone} \\{`));
    }
    assert.doesNotMatch(css, /\.lamp-lg \{/, 'the side-panel transport dot is gone with its panel');
  });

  test('lit lamps share one soft glow, removed in daylight', () => {
    assert.match(css, /\.lamp\.ok,[\s\S]{0,220}?box-shadow: 0 0 5px color-mix\(in srgb, var\(--lamp-color\) 70%, transparent\)/);
    assert.match(css, /:root\[data-theme="light"\] \.lamp \{ box-shadow: none; \}/);
  });

  test('components compose the shared lamp instead of local dot recipes', () => {
    for (const name of [
      'SettingsDialog.svelte', 'TopBar.svelte', 'MeetingsCalendar.svelte',
    ]) {
      assert.match(component(name), /class="[^"]*\blamp\b/, `${name} uses the shared lamp`);
    }
    assert.doesNotMatch(component('SettingsDialog.svelte'), /\.assistants-led\s*\{/);
    assert.doesNotMatch(component('SettingsDialog.svelte'), /\.model-active \.led\s*\{/);
    assert.doesNotMatch(component('SettingsModelsSection.svelte'), /\.model-active \.led\s*\{/);
    assert.doesNotMatch(component('TopBar.svelte'), /\.tally-dot\s*\{/);
    assert.doesNotMatch(component('TopBar.svelte'), /\.log-dot\s*\{/);
    assert.doesNotMatch(component('MeetingsCalendar.svelte'), /\.filter-dot\s*\{/);
  });

  test('the unread dot matches its warning chip; the tally keeps the record lamp', () => {
    assert.match(component('TopBar.svelte'), /class="lamp warn"/);
    assert.match(component('TopBar.svelte'), /class="lamp danger"/);
  });

  test('the tab activity pulse is gone', () => {
    assert.doesNotMatch(component('MeetingWorkspace.svelte'), /class="activity"/);
    assert.doesNotMatch(component('MeetingWorkspace.svelte'), /\.activity\s*\{/);
    assert.doesNotMatch(component('MeetingWorkspace.svelte'), /@keyframes pulse/);
  });
});

// --- theme.css scrollbars ------------------------------------------------------

describe('theme.css scrollbars', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('defines one thin rail app-wide', () => {
    assert.match(css, /::-webkit-scrollbar \{ width: 6px; height: 6px; \}/);
    assert.match(css, /::-webkit-scrollbar-thumb \{ background: var\(--border\); border-radius: 8px; \}/);
    assert.match(css, /::-webkit-scrollbar-thumb:hover \{ background: var\(--text-dim\); \}/);
  });

  test('panels stop re-declaring their own rail', () => {
    for (const name of ['Sidebar.svelte', 'ActivityCenter.svelte']) {
      assert.doesNotMatch(component(name), /::-webkit-scrollbar/, `${name} uses the shared rail`);
    }
  });
});

// --- theme.css focus indicators -------------------------------------------------

describe('theme.css focus indicators', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('one keyboard ring for controls', () => {
    assert.match(css, /:focus-visible \{[\s\S]{0,80}?outline: 2px solid var\(--accent-ink\)/);
    assert.doesNotMatch(component('Dropdown.svelte'), /\.trigger:focus-visible/);
    assert.doesNotMatch(component('Recorder.svelte'), /\.import-btn:focus-visible/);
  });

  test('one field halo for text fields and composers', () => {
    assert.match(css, /\.focus-halo:focus,\s*\.focus-halo:focus-within \{[\s\S]{0,140}?box-shadow: 0 0 0 3px color-mix\(in srgb, var\(--accent-ink\) 22%, transparent\)/);
    for (const name of [
      'Dropdown.svelte', 'GlossaryEditor.svelte',
      'TranscriptView.svelte', 'QuestionsView.svelte', 'LivePanel.svelte',
    ]) {
      assert.match(component(name), /class="[^"]*\bfocus-halo\b/, `${name} composes the field halo`);
    }
    // A text field never gets the keyboard ring on top of its halo: browsers
    // match :focus-visible on every click into a field, which drew two frames.
    assert.doesNotMatch(css, /\.input:focus-visible/);
    assert.match(css, /\.focus-halo:focus-visible:not\(input, textarea\),\s*\.focus-halo:has\(:focus-visible:not\(input, textarea\)\) \{\s*outline: 2px solid var\(--accent-ink\)/);
    assert.doesNotMatch(component('SettingsDialog.svelte'), /\.search-row input:focus/);
    assert.doesNotMatch(component('SettingsAiSection.svelte'), /\.search-row input:focus/);
    assert.doesNotMatch(component('SettingsDialog.svelte'), /\.live-interval-num:focus/);
    assert.doesNotMatch(component('SummaryView.svelte'), /\.focus-input:focus/);
    assert.doesNotMatch(component('GlossaryEditor.svelte'), /:focus-within/);
    assert.doesNotMatch(component('QuestionsView.svelte'), /\.composer:focus-within/);
    assert.doesNotMatch(component('LivePanel.svelte'), /textarea:focus/);
  });
});

// --- theme.css typing indicator -------------------------------------------------

describe('theme.css typing indicator', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('defines one typing-dots recipe', () => {
    assert.match(css, /\.typing span \{[^}]*width: 6px; height: 6px;[^}]*animation: typing 1s infinite ease-in-out/);
    assert.match(css, /@keyframes typing \{/);
  });

  test('components keep only the markup', () => {
    for (const name of ['QuestionsView.svelte', 'LivePanel.svelte']) {
      assert.doesNotMatch(component(name), /@keyframes typing/);
      assert.doesNotMatch(component(name), /\.typing span/);
    }
  });
});

// --- theme.css check and radio controls -----------------------------------------

describe('theme.css check and radio controls', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('draws one checkbox and radio recipe', () => {
    assert.match(css, /input\[type="checkbox"\],\s*input\[type="radio"\] \{[\s\S]{0,260}?appearance: none;/);
    // The tick is a masked SVG stroke (lucide check geometry) so both arms
    // keep one even weight at fractional Windows scaling; the old
    // rotated-border L rasterized chunky there.
    assert.match(css, /input\[type="checkbox"\]:checked::after \{[\s\S]{0,900}?mask-image: url\("data:image\/svg\+xml/);
    assert.doesNotMatch(css, /border-width: 0 2px 2px 0/);
    assert.match(css, /input\[type="radio"\]:checked::after/);
    // Checkboxes and radios are drawn, never OS-tinted; the only accent-color
    // left is the native range slider's, which has no drawn recipe.
    const tinted = css.match(/[^{}]*\{[^}]*accent-color: var\(--accent\)[^}]*\}/g) || [];
    assert.deepEqual(tinted.map((rule) => rule.split('{')[0].replace(/\/\*[\s\S]*?\*\//g, '').trim()), ['input[type="range"]']);
  });

  test('rows compose one shared check row', () => {
    for (const name of [
      'SettingsDialog.svelte', 'Recorder.svelte',
      'ImproveTranscriptDialog.svelte',
    ]) {
      assert.match(component(name), /class="[^"]*\bcheck-row\b/, `${name} uses the shared check row`);
    }
    assert.doesNotMatch(component('SettingsDialog.svelte'), /\.checkbox input/);
    assert.doesNotMatch(component('Recorder.svelte'), /\.import-split input/);
  });

  test('on/off settings are switches, not a box with a Yes/No caption', () => {
    // One track-and-knob recipe on the same checkbox (role="switch"); the
    // knob is a plain dot, so the checkbox tick mask must not leak into it.
    assert.match(css, /input\[type="checkbox"\]\.switch \{[^}]*width: 30px; height: 18px/);
    assert.match(css, /input\[type="checkbox"\]\.switch:checked::after \{[^}]*transform: translateX\(12px\)/);
    assert.match(css, /\.switch:checked::after \{[^}]*mask-image: none/);
    // The track's own background must not mask the checked fill (same
    // specificity trap as a class beating :checked).
    assert.match(css, /input\[type="checkbox"\]\.switch:checked \{[^}]*background: var\(--accent\)/);
    assert.doesNotMatch(css, /check-state/);
    for (const name of ['SettingsDialog.svelte', 'GhostSettings.svelte', 'SettingsMeetSection.svelte']) {
      const src = component(name);
      assert.doesNotMatch(src, /class="check-state"/, `${name} drops the Yes/No caption`);
      const switches = src.match(/class="switch"\s*\n\s*role="switch"/g) || [];
      assert.ok(switches.length > 0, `${name} renders switches`);
    }
  });
});

// --- shared icon buttons -------------------------------------------------------

describe('shared icon buttons', () => {
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('Settings key buttons compose the shared recipe', () => {
    const src = component('SettingsDialog.svelte');
    assert.match(src, /class="btn btn-icon/);
    assert.doesNotMatch(src, /class="icon[ "]/);
    assert.doesNotMatch(src, /^\s*\.icon[\s.:,{]/m);
  });
});

// --- theme.css container surfaces ----------------------------------------------

describe('theme.css container surfaces', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('defines one panel recipe and one well variant', () => {
    assert.match(css, /\.panel \{\s*border: 1px solid var\(--border\);\s*border-radius: var\(--radius-md\);\s*background: var\(--card-bg\);\s*\}/);
    assert.match(css, /\.panel-well \{\s*border-radius: var\(--radius-sm\);\s*background: var\(--bg-elev-2\);\s*\}/);
  });

  test('defines one notice recipe with four tones', () => {
    assert.match(css, /\.notice \{\s*border: 1px solid var\(--border\);\s*border-radius: var\(--radius-sm\);\s*background: var\(--surface-subtle\);\s*color: var\(--text-dim\);\s*\}/);
    assert.match(css, /\.notice\.accent \{ --tone: var\(--accent\); --tone-ink: var\(--text\); \}/);
    assert.match(css, /\.notice\.success \{ --tone: var\(--success-text\); --tone-ink: var\(--text\); \}/);
    assert.match(css, /\.notice\.warn \{ --tone: var\(--warning-text\); --tone-ink: var\(--warning-text\); \}/);
    assert.match(css, /\.notice\.danger \{ --tone: var\(--danger-text\); --tone-ink: var\(--danger-text\); \}/);
    assert.match(css, /\.notice\.accent, \.notice\.success, \.notice\.warn, \.notice\.danger \{[\s\S]{0,240}?background: color-mix\(in srgb, var\(--tone\) 5%, var\(--card-bg\)\)/);
  });

  test('light themes make the card level frame-only', () => {
    assert.match(css, /:root\[data-theme="light"\] \{[^}]*?--card-bg: transparent;/);
    assert.match(css, /:root\[data-style="indigo"\]\[data-theme="light"\] \{[^}]*?--card-bg: transparent;/);
  });

  test('dark themes keep the card relief', () => {
    assert.match(css, /:root\[data-theme="dark"\] \{[^}]*?--card-bg: rgba\(32, 28, 22, 0\.72\);/);
    assert.match(css, /:root\[data-style="indigo"\]\[data-theme="dark"\] \{[^}]*?--card-bg: rgba\(26, 29, 36, 0\.72\);/);
  });
});

// --- theme.css light-theme surfaces -------------------------------------------

describe('theme.css light-theme surfaces', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('panel and bar tokens collapse to the desk tone in light themes', () => {
    assert.match(css, /:root\[data-theme="light"\] \{[\s\S]{0,160}?--panel-bg: var\(--bg\);\s*--bar-bg: var\(--bg\);/);
  });

  test('segments drop the recessed well in daylight', () => {
    assert.match(css, /:root\[data-theme="light"\] \.seg-control \{[^}]*background: transparent;[^}]*border: 1px solid var\(--border\);/);
  });

  test('active controls drop the lamp shadow in daylight', () => {
    assert.match(css, /:root\[data-theme="light"\] \.choice-chip\.active,[\s\S]*?box-shadow: none;/);
  });

  test('studio light cards are frame-only', () => {
    assert.match(css, /:root\[data-theme="light"\] \{[\s\S]*?--card-bg: transparent;/);
  });
});

// --- theme.css progress bars --------------------------------------------------

describe('theme.css progress bars', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('defines one bar recipe with size modifiers', () => {
    assert.match(css, /\.progress\s*\{[^}]*overflow: hidden/);
    assert.match(css, /\.progress-fill\s*\{[^}]*height: 100%;[^}]*background: var\(--accent\)/);
    assert.match(css, /\.progress-sm\s*\{ height: 4px; \}/);
    assert.match(css, /\.progress-lg\s*\{ height: 7px; \}/);
  });
});

// --- theme.css native controls -------------------------------------------------

describe('theme.css native controls', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('declares color-scheme per theme so native menus follow it', () => {
    assert.match(css, /:root\[data-theme="dark"\] \{[\s\S]*?color-scheme: dark;/);
    assert.match(css, /:root\[data-theme="light"\] \{[\s\S]*?color-scheme: light;/);
  });
});

// --- theme.css label and hint recipes -----------------------------------------

describe('theme.css label and hint recipes', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('defines one eyebrow family with strong and accent modifiers', () => {
    assert.match(css, /\.eyebrow \{[^}]*font-family: var\(--font-mono\)/);
    assert.match(css, /\.eyebrow \{[^}]*font-size: var\(--font-size-micro\)/);
    assert.match(css, /\.eyebrow \{[^}]*text-transform: uppercase/);
    assert.match(css, /\.eyebrow \{[^}]*letter-spacing: var\(--tracking-label\)/);
    assert.match(css, /\.eyebrow\.strong \{[^}]*font-weight: var\(--font-weight-semibold\)/);
    assert.match(css, /\.eyebrow\.accent \{[^}]*color: var\(--accent-ink\)/);
  });

  test('defines one hint recipe with warn and danger tones', () => {
    assert.match(css, /\.hint \{[^}]*color: var\(--text-dim\)/);
    assert.match(css, /\.hint \{[^}]*font-size: var\(--font-size-caption\)/);
    assert.match(css, /\.hint \{[^}]*line-height: 1\.4/);
    assert.match(css, /\.hint\.warn \{[^}]*color: var\(--warning-text\)/);
    assert.match(css, /\.hint\.danger \{[^}]*color: var\(--danger-text\)/);
  });

  test('no component re-declares the caps label recipe', () => {
    for (const name of [
      'Sidebar.svelte', 'SettingsDialog.svelte', 'QuestionsView.svelte',
      'LivePanel.svelte', 'GlossaryEditor.svelte', 'Dropdown.svelte',
      'SettingsAiSection.svelte', 'SettingsModelsSection.svelte',
    ]) {
      assert.doesNotMatch(
        component(name), /text-transform: uppercase/,
        `${name} keeps no local caps recipe`,
      );
    }
  });

  test('micro text comes from the type scale', () => {
    assert.doesNotMatch(component('GlossaryEditor.svelte'), /font-size: 10px/);
    assert.doesNotMatch(component('Recorder.svelte'), /font-size: 9px/);
    assert.doesNotMatch(component('SummaryView.svelte'), /font-size: 11px/);
  });

  test('prose tracking comes from one ramp', () => {
    assert.match(css, /--tracking-head: -0\.014em/);
    assert.match(css, /--tracking-body: -0\.01em/);
    assert.match(css, /body \{[^}]*letter-spacing: var\(--tracking-body\)/);
    for (const name of [
      'Dialog.svelte', 'EmptyState.svelte', 'HistoryView.svelte',
      'MeetingHeader.svelte', 'SettingsAiSection.svelte', 'SummaryView.svelte',
    ]) {
      assert.match(component(name), /letter-spacing: var\(--tracking-head\)/,
        `${name} tightens its heads through the shared ramp`);
    }
  });

  test('hint prose composes the shared recipe', () => {
    for (const name of [
      'GlossaryEditor.svelte',
      'GlossaryHubDialog.svelte', 'HistoryView.svelte',
      'ImproveTranscriptDialog.svelte', 'LivePanel.svelte', 'ParticipationView.svelte',
      'QuestionsView.svelte', 'Recorder.svelte', 'ActivityCenter.svelte',
      'SettingsAiSection.svelte', 'SettingsDialog.svelte', 'SettingsModelsSection.svelte',
      'Sidebar.svelte', 'SummaryView.svelte',
    ]) {
      assert.match(component(name), /class="[^"]*\bhint\b/, `${name} uses .hint`);
    }
  });

  test('warning and error hints use the shared tones', () => {
    assert.match(component('Sidebar.svelte'), /class="[^"]*\bhint warn\b/);
    assert.match(component('Sidebar.svelte'), /class="[^"]*\bhint danger\b/);
    assert.match(component('SettingsModelsSection.svelte'), /class="[^"]*\bhint warn\b/);
  });

  test('ANSWER and Q&A labels share the accent label family', () => {
    assert.match(component('QuestionsView.svelte'), /class="[^"]*\beyebrow accent\b/);
    assert.match(component('LivePanel.svelte'), /class="[^"]*\beyebrow accent\b/);
  });

  test('the calendar day labels share the family', () => {
    assert.match(component('MeetingsCalendar.svelte'), /class="[^"]*\beyebrow\b/);
  });

  test('interactive eyebrow labels inherit their control state colors', () => {
    // Settings nav labels left the eyebrow family for readable sans; they
    // still inherit the row's hover/active ink.
    assert.match(component('SettingsDialog.svelte'), /\.settings-nav \.nav-label \{[^}]*color: inherit;/);
    assert.match(component('SettingsDialog.svelte'), /\.settings-nav \.nav-label \{[^}]*font-family: var\(--font\)/);
  });
});

// --- shared container surfaces ------------------------------------------------

describe('shared container surfaces', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  // Grows per migration task. `panel` / `well` list the migrated classes whose
  // local rules must drop their static surface; `shape` classes may keep
  // border/radius geometry, `shadow` classes may keep a floating shadow.
  const SURFACES = {
    'MeetingWorkspace.svelte': { panel: ['panel'] },
    'MessagesDialog.svelte': { panel: ['row'] },
    'LocalSetupDialog.svelte': { panel: ['component'] },
    'UpdateDialog.svelte': { panel: ['notes'] },
    'ImproveTranscriptDialog.svelte': { panel: ['engine-card', 'diarization-option'] },
    'EmptyState.svelte': { panel: ['empty-state.panel'] },
    'Recorder.svelte': { panel: ['import-card'], well: ['import-file', 'import-nosplit'] },
    'MeetingsCalendar.svelte': { panel: ['calendar-panel'] },
    'TranscriptView.svelte': { panel: ['speaker-names'] },
    'QuestionsView.svelte': { panel: ['answer-card'], shape: ['answer-card'] },
    'LivePanel.svelte': { panel: ['qa-answer'], shape: ['qa-answer'] },
    'SummaryView.svelte': { panel: ['focus-panel-inner'] },
    'SettingsDialog.svelte': {
      panel: ['key-card', 'preference-card', 'style-card', 'choice-card'],
    },
    'SettingsAiSection.svelte': { panel: ['privacy-card', 'coming-soon'] },
    'ComputeCard.svelte': { panel: ['compute-card'] },
    'ModelGroup.svelte': { panel: ['model-group'] },
    'SettingsModelsSection.svelte': { panel: ['attention'] },
  };

  function ruleBody(src, cls) {
    const name = cls.replace(/\./g, '\\.');
    const m = src.match(new RegExp('\\.' + name + '\\s*(?:,[^{}]*)?\\{([^}]*)\\}'));
    return m ? m[1] : '';
  }

  test('the legacy .card recipe is retired', () => {
    assert.doesNotMatch(css, /^\.card\s*\{/m);
    for (const name of ['MeetingWorkspace.svelte', 'HistoryView.svelte', 'EmptyState.svelte']) {
      assert.doesNotMatch(component(name), /class="[^"]*(?<![\w-])card\b/, `${name} drops the .card class`);
    }
  });

  test('in-scope containers drop their local surfaces', () => {
    for (const [file, spec] of Object.entries(SURFACES)) {
      const src = component(file);
      for (const [recipe, classes] of [['panel', spec.panel || []], ['panel-well', spec.well || []]]) {
        for (const cls of classes) {
          const body = ruleBody(src, cls);
          assert.ok(body, `${file}: rule for .${cls} found`);
          assert.doesNotMatch(body, /background:/, `${file}: .${cls} keeps a local background`);
          if (!(spec.shape || []).includes(cls)) {
            assert.doesNotMatch(body, /border(-radius)?:/, `${file}: .${cls} keeps a local frame`);
          }
          if (!(spec.shadow || []).includes(cls)) {
            assert.doesNotMatch(body, /box-shadow:/, `${file}: .${cls} keeps a local shadow`);
          }
        }
      }
      if ((spec.panel || []).length + (spec.well || []).length > 0) {
        assert.match(src, /class="[^"]*(?<![\w-])(panel|panel-well)\b|class:(panel|panel-well)=/, `${file} composes a surface recipe`);
      }
    }
  });

  // Migrated notice classes: local rules keep layout only.
  const NOTICES = {
    'TranscriptView.svelte': ['draft-notice', 'quick-notice', 'capture-warning', 'transcription-warning'],
    'QuestionsView.svelte': ['question-error'],
    'SettingsDialog.svelte': ['notice'],
    'SettingsAiSection.svelte': ['notice'],
    'SettingsModelsSection.svelte': ['notice', 'runtime-download'],
    'ModelRow.svelte': ['row-notice'],
    'ExitConfirmDialog.svelte': ['notice'],
    'ImproveTranscriptDialog.svelte': ['cloud-note'],
    'UpdateDialog.svelte': ['security', 'warning'],
    'LocalSetupDialog.svelte': ['privacy', 'cloud', 'warning'],
  };

  test('in-scope notices compose the shared recipe', () => {
    const transcripts = component('TranscriptView.svelte');
    assert.match(transcripts, /class="draft-notice notice"/);
    assert.match(transcripts, /class:accent=\{/);
    assert.match(transcripts, /class:danger=\{/);
    // The quick notice is the neutral strip: it informs, the lit lamp stays
    // with the summary's Create.
    assert.match(transcripts, /class="quick-notice notice"/);
    assert.doesNotMatch(transcripts, /final-notice/);
    assert.match(component('ExitConfirmDialog.svelte'), /class="notice warn"/);
    assert.match(component('ImproveTranscriptDialog.svelte'), /class="cloud-note notice warn"/);
    assert.match(transcripts, /class="capture-warning notice danger"/);
    assert.match(transcripts, /class="transcription-warning notice warn"/);
    assert.match(component('QuestionsView.svelte'), /class="question-error notice danger"/);
    assert.match(component('UpdateDialog.svelte'), /class="security notice success"/);
    assert.match(component('UpdateDialog.svelte'), /class="warning notice warn"/);
    assert.match(component('LocalSetupDialog.svelte'), /class="privacy notice success"/);
    assert.match(component('LocalSetupDialog.svelte'), /class="cloud notice"/);
    assert.match(component('LocalSetupDialog.svelte'), /class="warning notice warn"/);
    const settings = component('SettingsDialog.svelte');
    assert.match(settings, /class="notice warn/);
    assert.doesNotMatch(settings, /class="notice warning/);
    assert.match(component('SettingsAiSection.svelte'), /class="notice warn/);
    assert.match(component('SettingsModelsSection.svelte'), /class="notice warn/);
    assert.match(component('ModelRow.svelte'), /class="row-sub row-notice notice warn"/);
    for (const [file, classes] of Object.entries(NOTICES)) {
      const src = component(file);
      for (const cls of classes) {
        const body = ruleBody(src, cls);
        assert.ok(body, `${file}: rule for .${cls} found`);
        assert.doesNotMatch(body, /background:|border(-radius|-color)?:|(?<![\w-])color:/, `${file}: .${cls} keeps a local surface`);
      }
    }
  });
});

describe('settings model responsibility cleanup', () => {
  const read = (name) => readFileSync(
    join(__dirname, '..', 'src', 'components', name),
    'utf8',
  );
  // The models and AI sections live in their own components since the settings
  // split, so the responsibility rules must hold in all three files.
  const sources = [
    ['SettingsDialog.svelte', read('SettingsDialog.svelte')],
    ['SettingsAiSection.svelte', read('SettingsAiSection.svelte')],
    ['SettingsModelsSection.svelte', read('SettingsModelsSection.svelte')],
  ];

  test('models section offers no activation (the sidebar is the one place)', () => {
    for (const [name, src] of sources) {
      assert.doesNotMatch(src, /activate_model/, `${name} does not activate models`);
      assert.doesNotMatch(src, /activateLocalModel/, `${name} does not activate models`);
      assert.doesNotMatch(src, /activateLiveModel/, `${name} does not activate models`);
    }
  });

  test('transcription section has no duplicated live controls', () => {
    for (const [name, src] of sources) {
      assert.doesNotMatch(src, /set_live_transcription\b/, `${name} has no live toggle`);
      assert.doesNotMatch(src, /setLiveMethod/, `${name} has no live method control`);
      assert.doesNotMatch(src, /setLiveStreamingModel/, `${name} has no live model control`);
    }
  });
});

// --- component CSS reaches the bundle -----------------------------------------

describe('component CSS survives the compile', () => {
  // Svelte prunes every selector it cannot match against the component's own
  // markup, and a selector naming a class handed to a *child component* can
  // never match: the class lands on the child's root element with the child's
  // scope class, not the parent's. Such rules must be written `:global(...)`.
  // Compiling the way the build does is the only way to see the difference —
  // the source looks right either way. The accordion chevrons were pruned this
  // way, so the provider rows and the manual-JSON row never rotated.
  const cssFor = (name) => compile(
    readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8'),
    { generate: 'client', filename: name },
  ).css.code;

  test('the accordion chevrons keep their open-state rotation', () => {
    const cases = [
      ['SettingsAiSection.svelte', /\.provider-btn\.open[^{]*svg\.chev[^{]*\{[^}]*rotate\(180deg\)/],
      ['SettingsDialog.svelte', /\.manual-toggle\[aria-expanded=["']?true["']?\][^{]*svg\.chev[^{]*\{[^}]*rotate\(180deg\)/],
    ];
    for (const [name, pattern] of cases) {
      const css = cssFor(name);
      assert.match(css, /svg\.chev/, `${name} reaches the chevron through :global`);
      assert.match(css, pattern, `${name} rotates the chevron while its row is open`);
    }
  });

  test('Expandable caps its grid column at the container width', () => {
    // The implicit `auto` column inflated to the max-content width of a long
    // unbreakable path inside the manual-JSON <pre>, pushing the panel past
    // the settings dialog and clipping the Copy button; the inner
    // overflow-x never engaged because the track itself was the scroller.
    // The explicit minmax(0, 1fr) column keeps the track at the available
    // width so scrollers inside the slot work.
    const css = cssFor('Expandable.svelte');
    assert.match(css, /\.expandable[^{]*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/,
      'Expandable constrains its implicit column');
  });
});

describe('theme.css pressed states and motion tokens', () => {
  const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('pressed buttons sink one step per variant', () => {
    assert.match(css, /\/\* Pressed: every variant sinks one step/);
    assert.match(css, /\.btn:active:not\(:disabled\) \{ background: var\(--hover-strong\); \}/);
    assert.match(css, /\.btn-primary:active:not\(:disabled\) \{ background: var\(--accent-active\); color: var\(--on-accent\); \}/);
    assert.match(css, /\.btn-ghost:active:not\(:disabled\) \{ border-color: var\(--accent\); background: color-mix\(in srgb, var\(--accent\) 10%, var\(--bg-elev-2\)\); \}/);
    assert.match(css, /\.btn-danger:active:not\(:disabled\) \{ background: color-mix\(in srgb, var\(--danger-border\) 32%, var\(--bg-elev-2\)\); \}/);
  });

  test('interactive transitions come from the two motion tokens', () => {
    assert.match(css, /--hover-pressed: color-mix\(in srgb, var\(--track-rgb\) 8%, var\(--surface-chip\)\);/);
    assert.match(css, /--dur-fast: 0\.15s;/);
    assert.match(css, /--dur-med: 0\.28s;/);
    assert.match(css, /\.btn \{[^}]*transition: background var\(--dur-fast\) ease, color var\(--dur-fast\) ease, border-color var\(--dur-fast\) ease, opacity var\(--dur-fast\) ease;/);
    assert.doesNotMatch(css, /transition: [^;]*0\.18s/);
  });
});

// --- the local-setup dialog stays icon-free ----------------------------------------

describe('the local-setup dialog stays icon-free', () => {
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('the local-setup dialog imports no icon components', () => {
    for (const name of ['LocalSetupDialog.svelte']) {
      const src = component(name);
      assert.doesNotMatch(src, /lucide-svelte/, `${name} must not import lucide icons`);
      assert.doesNotMatch(src, /<[A-Z][A-Za-z]* size=/, `${name} must not render an icon component`);
    }
  });
});

describe('stage 4: clipboard execCommand fallback', () => {
  test('hides the helper textarea from AT, copies, and restores caller focus', async () => {
    setupJsdom();
    const { copyText } = await import('../src/lib/clipboard.js');
    const anchor = document.createElement('button');
    document.body.appendChild(anchor);
    anchor.focus();
    // jsdom has no navigator.clipboard, so copyText falls through to the
    // execCommand path; capture the helper while it exists.
    let captured = null;
    document.execCommand = () => {
      captured = {
        value: document.querySelector('textarea[aria-hidden="true"]')?.value,
        tabbable: Boolean(document.querySelector('textarea[tabindex="-1"]')),
      };
      return true;
    };
    const ok = await copyText('hello stage 4');
    assert.equal(ok, true);
    assert.equal(captured.value, 'hello stage 4');
    assert.equal(captured.tabbable, true, 'the helper never joins the tab order');
    assert.equal(document.querySelector('textarea'), null, 'the helper is removed');
    assert.equal(document.activeElement, anchor, 'focus returns to the caller');
  });
});

describe('stage 6: shared recipes and token discipline', () => {
  const theme = () => readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('the quiet-danger recipe is scoped to icon buttons so exit keeps its palette', () => {
    const css = theme();
    // Scoped to .btn-icon: the exit dialog's wide ".btn danger" button must
    // NOT match this recipe (its transport-red palette is the exception), so
    // a bare .btn.danger hover rule would be the V-1 regression.
    assert.match(css, /\.btn-icon\.danger \{ color: var\(--text-dim\); \}/);
    assert.match(css, /\.btn-icon\.danger:hover:not\(:disabled\) \{ color: var\(--danger-text\); background: var\(--hover-strong\); \}/);
    assert.match(css, /\.btn-icon\.danger:active:not\(:disabled\)/);
    assert.doesNotMatch(css, /\.btn\.danger:/, 'no bare .btn.danger rule may exist');
    // The exit button keeps its own class pair and the local rest styling.
    const exit = component('ExitConfirmDialog.svelte');
    assert.match(exit, /class="btn danger"/);
    assert.match(exit, /\.danger \{ color: var\(--on-danger\); background: var\(--danger-fill\); \}/);
  });

  test('settings sections no longer duplicate the danger tone or disabled weight', () => {
    for (const name of ['SettingsDialog.svelte', 'SettingsAiSection.svelte']) {
      const src = component(name);
      assert.doesNotMatch(src, /\.btn-icon\.danger \{ color:/,
        `${name} must compose the shared .btn-icon.danger recipe`);
      assert.doesNotMatch(src, /\.btn-icon\.danger:/,
        `${name} must not re-declare danger hover/active either`);
      // The disabled weight comes from the shared .btn:disabled (0.45).
      assert.doesNotMatch(src, /\.btn-icon:disabled \{ opacity: 0\.35/, `${name} disabled weight`);
    }
    // The load-models button composites the shared button recipe.
    const ai = component('SettingsAiSection.svelte');
    assert.match(ai, /class="btn btn-ghost check"/);
    assert.doesNotMatch(ai, /class="check"\s*$/m);
  });

  test('text on solid danger fills uses the on-danger token, not literals', () => {
    const css = theme();
    assert.equal((css.match(/--on-danger: #ffffff;/g) || []).length, 2,
      'the token is defined in both theme blocks');
    assert.match(component('ExitConfirmDialog.svelte'), /color: var\(--on-danger\); background: var\(--danger-fill\);/);
    assert.match(component('TopBar.svelte'), /background: var\(--record-deep\); color: var\(--on-danger\);/);
    for (const name of ['ExitConfirmDialog.svelte', 'TopBar.svelte']) {
      assert.doesNotMatch(component(name), /color: #fff[;\s]/, `${name} keeps no white literals`);
    }
  });

  test('the accent pill pressed wash derives from the active token', () => {
    assert.match(component('SettingsAiSection.svelte'),
      /color-mix\(in srgb, var\(--accent-active\) 40%, transparent\)/);
    assert.doesNotMatch(component('SettingsAiSection.svelte'), /rgba\(38, 34, 27/);
  });

  test('small remove targets meet the 24px minimum', () => {
    assert.match(component('GlossaryEditor.svelte'),
      /width: 24px; height: 24px; margin: -4px; border-radius: 50%;/);
    assert.match(component('ModelRow.svelte'), /width: 26px; height: 26px; padding: 0;/);
  });

  test('focus rings use the accent ink per the focus contract', () => {
    assert.doesNotMatch(component('TranscriptView.svelte'),
      /seekable:focus-visible[^}]*var\(--accent\)[^}]/, 'timestamp ring');
    assert.match(component('TranscriptView.svelte'), /box-shadow: 0 0 0 2px var\(--accent-ink\); \}/);
    assert.match(component('MeetingsCalendar.svelte'), /inset 0 0 0 2px var\(--accent-ink\)/);
  });
});

describe('stage 7: long content and numeric stability', () => {
  const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');

  test('AI prose surfaces break unbroken tokens', () => {
    for (const [name, selector] of [
      ['QuestionsView.svelte', '.answer-text'],
      ['LivePanel.svelte', '.qa-text'],
      ['SummaryView.svelte', '.summary-content'],
      ['InterviewPanel.svelte', '.answer-main'],
      ['GlossaryExternalDraftDialog.svelte', '.ext-error'],
    ]) {
      const src = component(name);
      // Match the standalone rule (line-start selector), not compound
      // selectors like ".fresh .answer-text" that share the tail.
      const rule = new RegExp('\\n  ' + selector.replace('.', '\\.') + ' \\{[^}]*overflow-wrap: anywhere');
      assert.match(src, rule, `${name} ${selector}`);
    }
  });

  test('changing counters keep tabular digits', () => {
    assert.match(component('Recorder.svelte'), /\.batch-pct \{[^}]*tabular-nums/);
    assert.match(component('HistoryView.svelte'), /\.day-count \{[^}]*tabular-nums/);
    assert.match(component('GlossaryCounter.svelte'), /font-variant-numeric: tabular-nums/);
  });

  test('workspace tabs scroll instead of clipping or wrapping the header', () => {
    const src = component('MeetingWorkspace.svelte');
    // Single-row strip that scrolls: the strip is the rail card's header and
    // shares the transcript toolbar's height, so wrapping would break the
    // shared hairline (deepseek stage-7 finding #9).
    assert.match(src, /\.tabs \{ display: flex; gap: 2px; margin: 0; position: relative; z-index: 1;/);
    assert.match(src, /overflow-x: auto; overflow-y: hidden; scrollbar-width: thin; \}/);
    // Readiness is a dot drawn out of flow: an arriving result never widens
    // its tab or shifts the row.
    assert.match(src, /\.tabs button\.ready::after \{\s*content: ''; position: absolute;/);
  });
});
