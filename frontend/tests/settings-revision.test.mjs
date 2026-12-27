// Regressions for the 2026-10-22 start/settings revision batch in
// docs/plans_bugs.md:
//   BUG-041 — the seven Yes/No checkboxes (Settings tabs + first-run guide)
//             had no accessible name: a screen reader announced only the
//             Yes/No state, never which setting it belongs to.
//   BUG-042 — the floating headless close overlapped the first line of the
//             settings content; the content column must reserve the corner.
//             Scrolled content also slid under the × itself: a sticky,
//             opaque section head now owns that band.
//   BUG-043 — the Ghost tier model inputs used the full sentence hint as
//             their placeholder; placeholders are short, the sentence stays
//             under the field.
// The DOM is ground truth for the aria wiring (compiled components); CSS
// geometry that jsdom cannot compute is pinned at the source level, like the
// specificity guard in settings-dialog-mount.test.mjs.
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { translate, translatePlural } from '../src/lib/i18n/index.js';
import { SETTINGS_NAV } from '../src/lib/settings-nav.js';

const dom = setupJsdom();
// Records bridge calls so per-key saves can be checked; every call succeeds.
const bridgeCalls = [];
dom.window.pywebview = {
  api: new Proxy({}, {
    get: (_target, name) => async (...args) => {
      bridgeCalls.push([name, args]);
      if (name === 'save_credentials' || name === 'verify_credentials') {
        return { ok: true, openrouter: { ok: true, message: 'ok' }, groq: { ok: false, message: 'bad' } };
      }
      return { ok: true };
    },
  }),
};

const { settings, settingsOpen, desiredSettingsSection, logsOpen } = await import('../src/lib/store.js');
const { hotkeyFromEvent, hotkeyParts } = await import('../src/lib/hotkey.js');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const component = (name) =>
  readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8');

let components;
before(async () => {
  components = await loadComponents([
    'components/SettingsDialog.svelte', 'components/HotkeyInput.svelte', 'components/SettingsMeetSection.svelte',
    'components/MeetingsFolderCard.svelte', 'components/SourceRecordingsCard.svelte',
    'components/Dialog.svelte',
    'components/Expandable.svelte',
    'components/GlossaryCounter.svelte',
    'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
    'components/GlossaryEditor.svelte',
    'components/GlossaryExternalDraftDialog.svelte',
    'components/SettingsAiSection.svelte',
    'components/SettingsModelsSection.svelte',
    'components/GhostSettings.svelte',
    'components/ComputeCard.svelte',
    'components/ModelGroup.svelte',
    'components/ModelRow.svelte',
    'components/Dropdown.svelte',
    'components/TemplatePickerDialog.svelte',
    'components/LogsDialog.svelte',
  ]);
});

// BUG-041: every Yes/No checkbox that has no visible label text of its own
// must carry the setting's name as its accessible name, wired to the
// description shown beside it (aria-describedby → a real element).
const SETTINGS_CHECKBOXES = [
  // [section key, aria-describedby id, label translation key]
  ['models', 'settings-glossary-auto-apply-desc', 'glossary.autoApply'],
  ['appearance', 'settings-animations-desc', 'settings.animations'],
  ['recording', 'settings-delete-wav-desc', 'settings.deleteWav'],
  ['recording', 'settings-autosave-transcript-desc', 'settings.autoSaveTranscript'],
  ['recording', 'settings-autosave-summary-desc', 'settings.autoSaveSummary'],
  ['general', 'settings-sound-notifications-desc', 'settings.soundNotifications'],
];

describe('BUG-041: Yes/No checkboxes carry accessible names', () => {
  before(() => {
    settings.update((s) => ({ ...s, mode: 'call', engine: 'local', model: 'medium' }));
  });

  test('settings checkboxes name the setting and link their description', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      // load() resolves after its first bridge await and may reset the
      // section to 'models'; only then do the strip clicks stick.
      await sleep(150);
      const strips = () => document.querySelectorAll('.nav-strip');
      assert.ok(strips().length === SETTINGS_NAV.length, 'section strips render');
      const stripIndex = (key) => SETTINGS_NAV.findIndex((entry) => entry.key === key);

      for (const [section, descId, labelKey] of SETTINGS_CHECKBOXES) {
        strips()[stripIndex(section)].click();
        await tick();
        await sleep(30);
        const box = document.querySelector(`input[aria-describedby="${descId}"]`);
        assert.ok(box, `${section}: checkbox wired to #${descId} renders`);
        const expected = translate('en', labelKey);
        assert.ok(expected && expected !== labelKey, `${labelKey} resolves in en`);
        assert.equal(
          box.getAttribute('aria-label'), expected,
          `${section}: the accessible name must be the setting name, not Yes/No`,
        );
        const desc = document.getElementById(descId);
        assert.ok(desc, `${section}: #${descId} exists in the same document`);
        assert.ok((desc.textContent || '').trim().length > 0, `${section}: the description is not empty`);
      }
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

});

describe('BUG-042: the floating close keeps its corner clear', () => {
  test('a sticky opaque section head owns the band under the close', () => {
    const src = component('SettingsDialog.svelte');
    // The headless close is absolute at top:10px and 32px tall (its zone ends
    // at 42px). The head is sticky, opaque and at least 56px tall, with right
    // padding past the ×, so the first line keeps air below the close and
    // scrolled rows pass under the head, never under the × alone.
    const head = src.match(/\n  \.section-head \{([^}]*)\}/);
    assert.ok(head, 'the section head rule exists');
    assert.match(head[1], /position: sticky; top: 0/);
    assert.match(head[1], /height: 5[6-9]px/);
    assert.match(head[1], /background: var\(--bg-elev\)/);
    assert.match(head[1], /padding: 0 (4[4-9]|5[0-9]|6[0-9])px 0 22px/, 'right padding clears the ×');
    assert.match(src, /\.settings-content \{[^}]*padding: 0 22px 24px;[^}]*scroll-padding-top: 6[0-9]px/,
      'anchor jumps land below the sticky head');
    const collapsed = src.match(/@media \(max-width: 680px\)\s*\{([\s\S]*?)\n\s*\}/);
    assert.ok(collapsed, 'the narrow-window media block exists');
    assert.match(collapsed[1], /\.settings-content \{ padding: 0 1[0-9]px 1[0-9]px; \}/,
      'the narrow layout keeps its compact content padding');
  });

  test('the head names the open section and follows the nav', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await sleep(50);
      const head = () => document.querySelector('.section-head h3')?.textContent.trim();
      assert.equal(head(), translate('en', SETTINGS_NAV[0].labelKey));
      const strips = [...document.querySelectorAll('.nav-strip')];
      const keysIndex = SETTINGS_NAV.findIndex((entry) => entry.key === 'keys');
      strips[keysIndex].click();
      await tick();
      assert.equal(head(), translate('en', 'settings.keys'));
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('switching sections starts the content column at its top', () => {
    const src = component('SettingsDialog.svelte');
    // jsdom has no scroll geometry; pin the reset wiring at the source level
    // (verified in the real browser: a section never inherits the previous
    // section's offset).
    assert.match(src, /\$: resetContentScroll\(activeSection\);/);
    assert.match(src, /function resetContentScroll\(\) \{\s*if \(contentEl\) contentEl\.scrollTop = 0;/);
    assert.match(src, /class="settings-content" bind:this=\{contentEl\}/);
  });
});

describe('Empty template picker leads to the glossary', () => {
  test('the button closes the picker and opens Settings at the glossary', async () => {
    let closed = 0;
    desiredSettingsSection.set(null);
    settingsOpen.set(false);
    const instance = mount(components.TemplatePickerDialog, {
      target: document.body,
      props: { open: true, title: 'Apply glossary', templates: [], onClose: () => { closed += 1; } },
    });
    try {
      await tick();
      const button = document.querySelector('.empty-actions button');
      assert.ok(button, 'the empty state offers a button');
      assert.equal(button.textContent.trim(), translate('en', 'glossary.manage'));
      button.click();
      await tick();
      assert.equal(closed, 1, 'the picker closes first');
      assert.equal(get(settingsOpen), true);
      assert.equal(get(desiredSettingsSection), 'glossary');
    } finally {
      desiredSettingsSection.set(null);
      settingsOpen.set(false);
      unmount(instance);
    }
  });

  test('no locale points at a Settings section that no longer exists', () => {
    for (const lang of ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi']) {
      const speech = translate(lang, 'settings.speechTab');
      for (const key of ['templates.pickEmpty', 'error.localModelNotDownloaded']) {
        assert.ok(translate(lang, key, { name: 'x' }).includes(speech), `${lang} ${key} names ${speech}`);
      }
    }
  });
});

describe('BUG-043: short placeholders in the Ghost tier fields', () => {
  test('the model inputs use the short placeholder, the sentence stays a hint', () => {
    const src = component('GhostSettings.svelte');
    const short = (src.match(/placeholder=\{\$t\('ghost\.modelDefaultPlaceholder'\)\}/g) || []).length;
    assert.equal(short, 4, 'all four tier model inputs use the short placeholder');
    assert.doesNotMatch(
      src, /placeholder=\{\$t\('ghost\.modelDefaultHint'\)\}/,
      'the full sentence hint must not be a placeholder anymore',
    );
    assert.match(src, />\{\$t\('ghost\.modelDefaultHint'\)\}<\/span>/, 'the sentence remains the under-field hint');
  });
});

describe('Settings P2 polish', () => {
  async function openAt(section) {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    await tick();
    await sleep(150);
    const index = SETTINGS_NAV.findIndex((entry) => entry.key === section);
    document.querySelectorAll('.nav-strip')[index].click();
    await tick();
    await sleep(30);
    return instance;
  }
  async function close(instance) {
    settingsOpen.set(false);
    await tick();
    unmount(instance);
  }

  test('"Your name" lives in Recording, not in Speech recognition', async () => {
    const label = translate('en', 'settings.meNameLabel');
    let instance = await openAt('models');
    try {
      assert.equal(document.querySelector(`input[aria-label="${label}"]`), null);
    } finally { await close(instance); }
    instance = await openAt('recording');
    try {
      assert.ok(document.querySelector(`input[aria-label="${label}"]`), 'the name field renders in Recording');
    } finally { await close(instance); }
  });

  test('glossary auto-apply is a titled row with its switch beside it', async () => {
    const instance = await openAt('models');
    try {
      const row = document.querySelector('#settings-speech-glossary .inline-toggle');
      assert.ok(row, 'the auto-apply row renders inside the glossary card');
      assert.equal(row.querySelector('strong').textContent.trim(), translate('en', 'glossary.autoApply'));
      const box = row.querySelector('input[role="switch"]');
      assert.ok(box, 'the switch sits in the same row');
      assert.equal(box.getAttribute('aria-describedby'), 'settings-glossary-auto-apply-desc');
    } finally { await close(instance); }
  });

  test('each key card saves only its own key', async () => {
    const instance = await openAt('keys');
    try {
      assert.equal(document.querySelector('.actions .save'), null, 'no shared save for all keys');
      assert.equal(document.querySelectorAll('.key-card .key-action').length, 0,
        'nothing typed or stored: the cards show no action at all');

      const field = document.getElementById('openrouter');
      field.value = ' sk-or-test ';
      field.dispatchEvent(new window.Event('input', { bubbles: true }));
      await tick();
      const card = field.closest('.key-card');
      const action = card.querySelector('.key-action');
      assert.equal(action.disabled, false);
      assert.match(action.textContent, new RegExp(translate('en', 'settings.saveAndVerify')));
      bridgeCalls.length = 0;
      action.click();
      await sleep(30);
      await tick();
      const save = bridgeCalls.find(([name]) => name === 'save_credentials');
      assert.deepEqual(save?.[1], ['', '', 'sk-or-test'], 'only the OpenRouter slot carries a value');
      assert.match(card.querySelector('.status').textContent, /ok/);
      const groqCard = document.getElementById('groq').closest('.key-card');
      assert.equal(groqCard.querySelector('.status'), null, 'other cards keep their status line untouched');
      assert.equal(field.value, '', 'the field empties once the key is stored');
      assert.match(card.querySelector('.key-action').textContent, new RegExp(translate('en', 'settings.verifyOnly')));
    } finally { await close(instance); }
  });

  test('the source-audio count is pluralised', () => {
    const line = (lang, n) => translatePlural(lang, 'sidebar.storageMeta', n, { count: n, limit: '5 GB' });
    assert.equal(line('en', 1), '1 audio file · warning limit 5 GB');
    assert.equal(line('en', 0), '0 audio files · warning limit 5 GB');
    assert.equal(line('ru', 3), '3 аудиофайла · лимит предупреждения 5 GB');
    assert.equal(line('ru', 5), '5 аудиофайлов · лимит предупреждения 5 GB');
    for (const lang of ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi']) {
      assert.doesNotMatch(line(lang, 2), /\(|sidebar\./, `${lang} has a real plural form`);
    }
  });

  test('a destructive action with nothing to delete is neutral and disabled', () => {
    const css = readFileSync(new URL('../src/styles/theme.css', import.meta.url), 'utf8');
    assert.match(css, /\.btn-danger:disabled \{[^}]*border-color: var\(--border\)/);
    assert.match(component('SettingsModelsSection.svelte'),
      /on:click=\{clearAllLocalModels\} disabled=\{modelsLocked \|\| !\(\(\$modelsState\.total_bytes \|\| 0\) > 0\)\}/);
  });
});

describe('Settings P3 polish', () => {
  const key = (code, mods = {}, keyName = 'x') => ({
    code, key: keyName, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...mods,
  });

  test('a key press becomes the backend shortcut form, read from the physical key', () => {
    assert.deepEqual(hotkeyFromEvent(key('KeyR', { ctrlKey: true, altKey: true }, 'r')), { value: 'ctrl+alt+r' });
    // Russian layout: the R key types "к" but registers as R.
    assert.deepEqual(hotkeyFromEvent(key('KeyR', { altKey: true }, 'к')), { value: 'alt+r' });
    assert.deepEqual(hotkeyFromEvent(key('Digit1', { altKey: true, shiftKey: true }, '!')), { value: 'alt+shift+1' });
    assert.deepEqual(hotkeyFromEvent(key('F5', {}, 'F5')), { value: 'f5' }, 'F-keys need no modifier');
    assert.deepEqual(hotkeyFromEvent(key('KeyR', {}, 'r')), { error: 'hotkey.needsModifier' });
    assert.deepEqual(hotkeyFromEvent(key('KeyA', { shiftKey: true }, 'A')), { error: 'hotkey.needsModifier' });
    assert.deepEqual(hotkeyFromEvent(key('ArrowUp', { altKey: true }, 'ArrowUp')), { error: 'hotkey.unsupported' });
    assert.deepEqual(hotkeyFromEvent(key('ControlLeft', { ctrlKey: true }, 'Control')), { pending: true });
    assert.deepEqual(hotkeyParts('ctrl+alt+r'), ['Ctrl', 'Alt', 'R']);
    assert.deepEqual(hotkeyParts('f10'), ['F10']);
    assert.deepEqual(hotkeyParts(''), []);
  });

  test('the Settings hotkey field captures a combination and Escape only cancels', async () => {
    settings.update((s) => ({ ...s, global_hotkey_start: 'alt+r', global_hotkey_stop: 'alt+s' }));
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await sleep(150);
      const index = SETTINGS_NAV.findIndex((entry) => entry.key === 'recording');
      document.querySelectorAll('.nav-strip')[index].click();
      await tick();
      await sleep(30);
      const field = document.querySelector(`button.hotkey-input[aria-label="${translate('en', 'settings.hotkeyStart')}"]`);
      assert.ok(field, 'the start hotkey is a capture field');
      assert.deepEqual([...field.querySelectorAll('kbd')].map((k) => k.textContent), ['Alt', 'R']);

      field.click();
      await tick();
      assert.match(field.textContent, new RegExp(translate('en', 'hotkey.press')));
      const esc = new window.KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true });
      field.dispatchEvent(esc);
      await tick();
      assert.equal(esc.defaultPrevented, true, 'Escape is consumed by the field');
      assert.equal(get(settingsOpen), true, 'Settings stays open');

      field.click();
      await tick();
      bridgeCalls.length = 0;
      field.dispatchEvent(new window.KeyboardEvent('keydown', {
        key: 'k', code: 'KeyK', ctrlKey: true, altKey: true, bubbles: true, cancelable: true,
      }));
      await sleep(30);
      await tick();
      const call = bridgeCalls.find(([name]) => name === 'set_global_hotkey_start');
      assert.deepEqual(call?.[1], ['ctrl+alt+k']);

      field.click();
      await tick();
      field.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'r', code: 'KeyR', bubbles: true, cancelable: true }));
      await tick();
      assert.match(field.parentElement.textContent, new RegExp(translate('en', 'hotkey.needsModifier').slice(0, 20)));
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('an empty session log shows one centered line and no actions to run', async () => {
    logsOpen.set(true);
    const instance = mount(components.LogsDialog, { target: document.body });
    try {
      await tick();
      await sleep(30);
      assert.ok(document.querySelector('.stream .empty svg, .stream .empty'), 'the empty state renders');
      const footer = [...document.querySelectorAll('.foot button')];
      assert.equal(footer.length, 2, 'Copy and Save only — the header × closes');
      for (const button of footer) assert.equal(button.disabled, true, 'nothing to copy or save yet');
    } finally {
      logsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('a missing model with no name to show still reads as a sentence', () => {
    const src = component('SettingsModelsSection.svelte');
    assert.match(src, /missingReason\(\$settings\.whisper_model\)/);
    assert.match(src, /: \$t\('settings\.modelsReasonSelectedMissing'\)/);
    for (const lang of ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi']) {
      const text = translate(lang, 'settings.modelsReasonSelectedMissing');
      assert.ok(text && text !== 'settings.modelsReasonSelectedMissing', `${lang} has the fallback`);
      for (const k of ['hotkey.press', 'hotkey.none', 'hotkey.changeHint', 'hotkey.unsupported', 'hotkey.needsModifier']) {
        assert.notEqual(translate(lang, k), k, `${lang} has ${k}`);
      }
    }
  });
});
