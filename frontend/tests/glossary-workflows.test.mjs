// BUG-017 regression coverage — glossary editor/hub races and silent drops.
// These tests mount the real compiled components against a mocked pywebview
// bridge and pin the fixed behaviors:
//   - an accepted rename keeps the expanded variant list open (and the merged
//     entry keeps both variant lists plus the old canonical spelling), while a
//     closed row stays closed;
//   - the 250-term and 8-variant controls disable with visible localized
//     hints, and an overflowing variant paste is refused without clearing the
//     typed text;
//   - "generate more" snapshots the target template before the AI await and
//     blocks template selection while pending, so the generated terms are
//     saved only into the template they were generated for — and a failed
//     save never shows a success toast;
//   - saving a draft/creating a template asks the backend first with
//     overwrite=false; the backend owns Unicode/casefold name identity, so a
//     non-mutating refusal carrying existing_name routes through the themed
//     overwrite confirmation before any retry, and a cancel writes nothing;
//   - a rejected bridge promise releases the pending state and never shows a
//     success toast.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { translate } from '../src/lib/i18n/index.js';

const dom = setupJsdom();

const calls = [];
let saveHandler = null;
let generateHandler = null;

// The bridge mock mirrors the backend contracts the dialog depends on:
// get_glossary_draft_state gates the AI buttons, set_glossary echoes the
// accepted list, save_glossary_template takes (name, entries, overwrite) and
// generate_glossary_draft takes (description, count, existing entries).
dom.window.pywebview = {
  api: {
    get_glossary_draft_state: async () => ({ ready: true }),
    set_glossary: async (values) => {
      calls.push(['set_glossary', values]);
      return { ok: true, glossary: values };
    },
    save_glossary_template: async (...args) => {
      calls.push(['save_glossary_template', ...args]);
      return saveHandler(...args);
    },
    generate_glossary_draft: async (...args) => {
      calls.push(['generate_glossary_draft', ...args]);
      return generateHandler(...args);
    },
  },
};

const { settings, glossaryTemplates, meetingGlossary, toasts } = await import('../src/lib/store.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/GlossaryHubDialog.svelte',
    'components/Dialog.svelte',
    'components/GlossaryCounter.svelte',
    'components/GlossaryBudget.svelte',
    'components/GlossaryEditor.svelte',
    'components/GlossaryExternalDraftDialog.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  saveHandler = (name, entries) => ({ ok: true, template: { name, terms: entries } });
  generateHandler = () => ({ ok: true, entries: ['A2'] });
  toasts.set([]);
  confirmRequest.set(null);
  document.body.replaceChildren();
});

async function settle(rounds = 6) {
  for (let i = 0; i < rounds; i += 1) {
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

const q = (selector) => document.body.querySelector(selector);
const qa = (selector) => [...document.body.querySelectorAll(selector)];
const buttonWith = (text) => qa('button').find((button) => button.textContent.includes(text));
const toastMessages = () => get(toasts).map((toast) => toast.message);

// Mount the hub exactly like the app does (open + mode) and prime the two
// stores the panes read from.
async function openHub({ glossary = [], templates = [] } = {}) {
  settings.update((state) => ({ ...state, ui_language: 'en', glossary }));
  glossaryTemplates.set(templates);
  const target = document.createElement('div');
  document.body.appendChild(target);
  const instance = mount(components.GlossaryHubDialog, {
    target,
    props: { open: true, mode: 'hub' },
  });
  await settle();
  return {
    async dispose() {
      await unmount(instance);
      target.remove();
      await tick();
    },
  };
}

async function openMeeting({ glossary = [], meeting = [], onClose = () => {} } = {}) {
  settings.update((state) => ({ ...state, ui_language: 'en', glossary }));
  meetingGlossary.set(meeting);
  const target = document.createElement('div');
  document.body.appendChild(target);
  const instance = mount(components.GlossaryHubDialog, {
    target,
    props: { open: true, mode: 'meeting', onClose },
  });
  await settle();
  return {
    async dispose() {
      await unmount(instance);
      target.remove();
      meetingGlossary.set([]);
      await tick();
    },
  };
}

// Mount the shared editor standalone; ``events`` collects the dispatched
// change details (createEventDispatcher reads the $$events prop the compiled
// parent would pass).
function mountEditor(values, events = []) {
  const target = document.createElement('div');
  document.body.appendChild(target);
  const instance = mount(components.GlossaryEditor, {
    target,
    props: { values, $$events: { change: (event) => events.push(event.detail) } },
  });
  return {
    async dispose() {
      await unmount(instance);
      target.remove();
      await tick();
    },
  };
}

function variantChips(row) {
  return [...row.querySelectorAll('.variant-chip .variant-text')].map((chip) => chip.textContent);
}

describe('GlossaryEditor limits', () => {
  test('at 250 terms the add controls disable with the localized hint', async () => {
    const values = Array.from({ length: 250 }, (_, index) => `term-${index}`);
    const editor = mountEditor(values);
    try {
      await tick();
      assert.equal(q('.add-input').disabled, true);
      assert.equal(q('.add-button').disabled, true);
      const hint = q('.term-limit');
      assert.ok(hint, 'the limit hint renders');
      assert.equal(hint.textContent.trim(), translate('en', 'glossary.limitTerms', { max: 250 }));
    } finally {
      await editor.dispose();
    }
  });

  test('a full row disables the variant input with the localized hint', async () => {
    const values = [{ term: 'Kafka', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7', 'v8'] }];
    const editor = mountEditor(values);
    try {
      await tick();
      q('.term-toggle').click();
      await tick();
      assert.equal(q('.variant-add').disabled, true);
      assert.equal(
        q('.variant-limit').textContent.trim(),
        translate('en', 'glossary.limitVariants', { max: 8 }),
      );
    } finally {
      await editor.dispose();
    }
  });
});

describe('GlossaryEditor variant paste', () => {
  test('an overflowing paste is refused and keeps the typed text', async () => {
    const values = [{ term: 'Kafka', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7'] }];
    const events = [];
    const editor = mountEditor(values, events);
    try {
      await tick();
      q('.term-toggle').click();
      await tick();
      const input = q('.variant-add');
      input.value = 'a, b';
      input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await tick();
      const error = q('.term-row-error');
      assert.ok(error, 'the refusal message renders');
      assert.equal(error.textContent.trim(), translate('en', 'glossary.variantOverflow', { max: 8 }));
      assert.equal(input.value, 'a, b', 'the typed text stays for the user to trim');
      assert.equal(qa('.variant-chip').length, 7);
      assert.deepEqual(events, [], 'nothing is emitted on a refusal');
    } finally {
      await editor.dispose();
    }
  });

  test('duplicates never consume the remaining slot', async () => {
    const values = [{ term: 'Kafka', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7'] }];
    const events = [];
    const editor = mountEditor(values, events);
    try {
      await tick();
      q('.term-toggle').click();
      await tick();
      const input = q('.variant-add');
      // Only duplicates (an existing variant and the term itself): accepted
      // but empty — the field clears and nothing changes.
      input.value = 'v1, kafka';
      input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await tick();
      assert.deepEqual(events, []);
      assert.equal(input.value, '', 'an accepted all-duplicate paste clears');
      assert.equal(qa('.variant-chip').length, 7);
      // One duplicate plus one new spelling still fits the last free slot.
      input.value = 'v1, new';
      input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await tick();
      assert.equal(events.length, 1);
      assert.deepEqual(events[0], [
        { term: 'Kafka', variants: ['v1', 'v2', 'v3', 'v4', 'v5', 'v6', 'v7', 'new'] },
      ]);
      assert.equal(input.value, '');
    } finally {
      await editor.dispose();
    }
  });
});

describe('GlossaryHubDialog editor feedback', () => {
  test('an accepted rename keeps the expanded variant list open', async () => {
    const hub = await openHub({ glossary: ['Acme', { term: 'митап', variants: ['митинг'] }] });
    try {
      const rows = qa('.term-row');
      assert.equal(rows.length, 2);
      rows[1].querySelector('.term-toggle').click();
      await tick();
      assert.equal(qa('.variant-chip').length, 1);

      const nameInput = rows[1].querySelector('.term-name');
      nameInput.value = 'ACME';
      nameInput.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
      await settle();

      const merged = qa('.term-row');
      assert.equal(merged.length, 1, 'the colliding entries merge instead of dropping one');
      assert.equal(merged[0].querySelector('.term-name').value, 'ACME');
      assert.deepEqual(variantChips(merged[0]), ['митинг', 'митап']);
      assert.ok(merged[0].querySelector('.variant-list'), 'the row stays expanded across the rename');
      const saved = calls.find(([method]) => method === 'set_glossary');
      assert.deepEqual(saved[1], [{ term: 'ACME', variants: ['митинг', 'митап'] }]);
    } finally {
      await hub.dispose();
    }
  });

  test('renaming a closed row does not expand it', async () => {
    const hub = await openHub({ glossary: ['Acme', 'Beta'] });
    try {
      const rows = qa('.term-row');
      const nameInput = rows[0].querySelector('.term-name');
      nameInput.value = 'Gamma';
      nameInput.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
      await settle();

      const updated = qa('.term-row');
      assert.equal(updated.length, 2);
      assert.equal(updated[0].querySelector('.term-name').value, 'Gamma');
      assert.equal(updated[0].querySelector('.variant-list'), null);
      assert.equal(updated[1].querySelector('.variant-list'), null);
    } finally {
      await hub.dispose();
    }
  });
});

describe('GlossaryHubDialog generate more', () => {
  test('snapshots the template and blocks selection while pending', async () => {
    let release;
    const gate = new Promise((resolve) => { release = resolve; });
    generateHandler = () => gate;
    const hub = await openHub({
      templates: [{ name: 'Alpha', terms: ['A1'] }, { name: 'Beta', terms: ['B1'] }],
    });
    try {
      buttonWith('Alpha').click();
      await settle(2);
      assert.equal(q('.hub-name').value, 'Alpha');

      buttonWith('Generate more').click();
      await settle(2);
      const confirmMore = q('.foot .btn-primary');
      assert.equal(confirmMore.textContent.trim(), translate('en', 'glossary.generate'));
      confirmMore.click();
      await settle(2);

      const items = qa('.hub-item');
      const alpha = items.find((button) => button.textContent.trim() === 'Alpha');
      const beta = items.find((button) => button.textContent.trim() === 'Beta');
      assert.ok(alpha.disabled && beta.disabled, 'template selection is disabled while generating');
      assert.equal(q('.hub-name').disabled, true);

      beta.click();
      await settle(1);
      assert.ok(alpha.classList.contains('active'), 'the pending template stays selected');
      assert.ok(!beta.classList.contains('active'));

      release({ ok: true, entries: ['A2'] });
      await settle();

      const generated = calls.find(([method]) => method === 'generate_glossary_draft');
      assert.deepEqual(generated, ['generate_glossary_draft', 'Alpha', 50, ['A1']]);
      const saved = calls.filter(([method]) => method === 'save_glossary_template');
      assert.deepEqual(saved, [['save_glossary_template', 'Alpha', ['A1', 'A2']]]);
      assert.ok(
        toastMessages().includes(translate('en', 'glossary.draftGenerated')),
        'the success toast fires only after the save succeeded',
      );
    } finally {
      await hub.dispose();
    }
  });

  test('a failed save shows no success toast', async () => {
    saveHandler = () => ({ ok: false, error: { key: 'error.templateSaveFailed', params: {} } });
    const hub = await openHub({ templates: [{ name: 'Alpha', terms: ['A1'] }] });
    try {
      buttonWith('Alpha').click();
      await settle(2);
      buttonWith('Generate more').click();
      await settle(2);
      q('.foot .btn-primary').click();
      await settle();

      assert.ok(
        !toastMessages().includes(translate('en', 'glossary.draftGenerated')),
        'a failed save must not announce a generated draft',
      );
      assert.ok(get(toasts).some((toast) => toast.kind === 'error'), 'the failure is reported');
    } finally {
      await hub.dispose();
    }
  });
});

describe('GlossaryHubDialog template creation', () => {
  test('a draft save asks the backend first with overwrite=false, and a cancel writes nothing', async () => {
    generateHandler = () => ({ ok: true, entries: ['G1'] });
    saveHandler = (name, entries, overwrite) => {
      if (overwrite !== true) {
        return {
          ok: false,
          existing_name: 'Straße',
          error: { key: 'error.templateNameExists', params: {} },
        };
      }
      return { ok: true, template: { name: 'Straße', terms: entries } };
    };
    const hub = await openHub({ templates: [{ name: 'Straße', terms: ['ß1'] }] });
    try {
      buttonWith(translate('en', 'glossary.generate')).click();
      await settle();
      assert.ok(q('.draft-save'), 'the draft pane opened');

      const nameInput = q('.hub-editor input');
      nameInput.value = 'STRASSE';
      nameInput.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await tick();
      q('.draft-save').click();
      await settle();

      assert.deepEqual(
        calls.find(([method]) => method === 'save_glossary_template'),
        ['save_glossary_template', 'STRASSE', ['G1'], false],
      );
      const overwrite = get(confirmRequest);
      assert.equal(overwrite.title, translate('en', 'glossary.overwriteTemplateTitle'));
      assert.ok(overwrite.message.includes('Straße'), 'the backend spelling is named, not the typed one');
      resolveConfirm(false);
      await settle();

      assert.equal(
        calls.filter(([method]) => method === 'save_glossary_template').length,
        1,
        'a cancel writes nothing further',
      );
      assert.deepEqual(get(glossaryTemplates), [{ name: 'Straße', terms: ['ß1'] }]);
      assert.ok(q('.draft-save'), 'the draft pane stays open');
      assert.ok(
        qa('.term-row').some((row) => row.querySelector('.term-name')?.value === 'G1'),
        'the draft terms are preserved',
      );
      assert.ok(!toastMessages().includes(translate('en', 'templates.created')));

      q('.draft-save').click();
      await settle();
      resolveConfirm(true);
      await settle();

      const saves = calls.filter(([method]) => method === 'save_glossary_template');
      assert.deepEqual(saves.at(-1), ['save_glossary_template', 'STRASSE', ['G1'], true]);
      assert.ok(toastMessages().includes(translate('en', 'templates.created')));
    } finally {
      await hub.dispose();
    }
  });

  test('creating a template under an existing name confirms and retries with overwrite=true', async () => {
    saveHandler = (name, entries, overwrite) => {
      if (overwrite !== true) {
        return {
          ok: false,
          existing_name: 'Straße',
          error: { key: 'error.templateNameExists', params: {} },
        };
      }
      return { ok: true, template: { name: 'Straße', terms: entries } };
    };
    const hub = await openHub({ templates: [{ name: 'Straße', terms: ['ß1'] }] });
    try {
      buttonWith(translate('en', 'glossary.draftManual')).click();
      await settle(1);
      resolveConfirm('STRASSE');
      await settle();

      assert.deepEqual(calls[0], ['save_glossary_template', 'STRASSE', [], false]);
      assert.ok(get(confirmRequest).message.includes('Straße'));
      resolveConfirm(true);
      await settle();

      assert.deepEqual(calls[1], ['save_glossary_template', 'STRASSE', [], true]);
      assert.ok(toastMessages().includes(translate('en', 'templates.created')));
    } finally {
      await hub.dispose();
    }
  });

  test('editing a selected template autosaves with two arguments (no overwrite flag)', async () => {
    const hub = await openHub({ templates: [{ name: 'Straße', terms: ['ß1'] }] });
    try {
      buttonWith('Straße').click();
      await settle(2);

      const addInput = q('.add-input');
      addInput.value = 'NewTerm';
      addInput.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await tick();
      addInput.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await settle();

      const saved = calls.filter(([method]) => method === 'save_glossary_template');
      assert.deepEqual(saved, [['save_glossary_template', 'Straße', ['ß1', 'NewTerm']]]);
      assert.equal(saved[0].length, 3, 'method + name + entries only');
    } finally {
      await hub.dispose();
    }
  });

  test('a rejected save releases the pending state without a success toast', async () => {
    saveHandler = () => { throw new Error('bridge down'); };
    const hub = await openHub({ templates: [{ name: 'Straße', terms: ['ß1'] }] });
    try {
      const create = buttonWith(translate('en', 'glossary.draftManual'));
      create.click();
      await settle(1);
      resolveConfirm('Gamma');
      await settle();

      assert.ok(!toastMessages().includes(translate('en', 'templates.created')));
      assert.ok(get(toasts).some((toast) => toast.kind === 'error'), 'the rejection is reported');
      assert.equal(create.disabled, false, 'the pending state is released');
      assert.equal(get(confirmRequest), null);
    } finally {
      await hub.dispose();
    }
  });
});

describe('Glossary meeting dialog', () => {
  test('an empty list leads with an intro and a primary composer', async () => {
    const meeting = await openMeeting();
    try {
      assert.ok(q('.head-icon'), 'the header icon renders');
      assert.equal(q('.head p')?.textContent.trim(), translate('en', 'recorder.glossaryHint'));
      assert.ok(q('.editor-intro'), 'the empty intro renders');
      assert.equal(q('.editor-search'), null, 'the search waits for terms');
      assert.equal(q('.glossary-budget'), null, 'the budget waits for terms');
      assert.ok(q('.add-button').classList.contains('btn-primary'), 'adding is the primary action');
      assert.equal(q('.foot button').textContent.trim(), translate('en', 'glossary.done'));
    } finally {
      await meeting.dispose();
    }
  });

  test('the budget appears with terms and replaces the inline counter', async () => {
    const meeting = await openMeeting({ meeting: ['Kubernetes'] });
    try {
      const budget = q('.glossary-budget');
      assert.ok(budget, 'the budget strip renders');
      assert.match(budget.textContent, /Terms 1\/250/);
      assert.match(budget.textContent, /For the model \d+\/1024/);
      assert.equal(q('.glossary-counter'), null, 'the meeting dialog uses the budget strip');
      assert.ok(q('.editor-search'), 'search appears with terms');
    } finally {
      await meeting.dispose();
    }
  });

  test('a search with no matches explains the empty result and clears', async () => {
    const meeting = await openMeeting({ meeting: ['Kubernetes'] });
    try {
      const search = q('.editor-search input');
      search.value = 'zzz';
      search.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await tick();
      assert.match(q('.editor-no-matches').textContent, new RegExp(translate('en', 'glossary.noMatches')));
      buttonWith(translate('en', 'glossary.clearSearch')).click();
      await tick();
      assert.equal(q('.editor-no-matches'), null);
      assert.ok(q('.term-row'), 'the term list returns');
    } finally {
      await meeting.dispose();
    }
  });

  test('the Done footer closes and the close control is named Close', async () => {
    let closed = 0;
    const meeting = await openMeeting({ onClose: () => { closed += 1; } });
    try {
      assert.equal(q('.close').getAttribute('aria-label'), translate('en', 'glossary.close'));
      q('.foot button').click();
      assert.equal(closed, 1);
    } finally {
      await meeting.dispose();
    }
  });

  test('the hub editor keeps its compact empty hint instead of the meeting intro', async () => {
    const hub = await openHub();
    try {
      assert.equal(q('.editor-intro'), null);
      assert.ok(q('.editor-empty'));
    } finally {
      await hub.dispose();
    }
  });

  test('a truncated prompt shows the budget warning', async () => {
    const values = Array.from({ length: 80 }, (_, index) => `term-${index}-${'x'.repeat(20)}`);
    const target = document.createElement('div');
    document.body.appendChild(target);
    const instance = mount(components.GlossaryBudget, { target, props: { entries: values } });
    try {
      await tick();
      assert.ok(q('.glossary-budget.warn'), 'the over-budget tone is set');
      assert.match(q('.budget-warning').textContent, /Excluded: \d+/);
    } finally {
      await unmount(instance);
      target.remove();
      await tick();
    }
  });
});
