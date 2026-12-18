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
import { translate } from '../src/lib/i18n/index.js';
import { SETTINGS_NAV } from '../src/lib/settings-nav.js';

const dom = setupJsdom();
dom.window.pywebview = {
  api: new Proxy({}, {
    get: () => async () => ({ ok: true }),
  }),
};

const { settings, settingsOpen, desiredSettingsSection } = await import('../src/lib/store.js');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const component = (name) =>
  readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8');

let components;
before(async () => {
  components = await loadComponents([
    'components/SettingsDialog.svelte', 'components/SettingsMeetSection.svelte',
    'components/SourceRecordingsCard.svelte',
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
