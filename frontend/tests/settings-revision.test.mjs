// Regressions for the 2026-10-22 start/settings revision batch in
// docs/plans_bugs.md:
//   BUG-041 — the seven Yes/No checkboxes (Settings tabs + first-run guide)
//             had no accessible name: a screen reader announced only the
//             Yes/No state, never which setting it belongs to.
//   BUG-042 — the floating headless close overlapped the first line of the
//             settings content; the content column must reserve the corner.
//   BUG-043 — the Ghost tier model inputs used the full sentence hint as
//             their placeholder; placeholders are short, the sentence stays
//             under the field.
//   BUG-045 — the idle stage card labeled the selected Interview mode as
//             "Call" because it read the capture mode, not $settings.mode.
// The DOM is ground truth for the aria wiring (compiled components); CSS
// geometry that jsdom cannot compute is pinned at the source level, like the
// specificity guard in settings-dialog-mount.test.mjs.
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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

const {
  settings, settingsOpen, guideState, recState, transcriptionState,
  hasWav, hasTranscript, channelHealth, view,
} = await import('../src/lib/store.js');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const component = (name) =>
  readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8');

let components;
before(async () => {
  components = await loadComponents([
    'components/SettingsDialog.svelte',
    'components/Dialog.svelte',
    'components/Expandable.svelte',
    'components/GlossaryCounter.svelte',
    'components/GlossaryHubDialog.svelte',
    'components/GlossaryEditor.svelte',
    'components/GlossaryExternalDraftDialog.svelte',
    'components/SettingsAiSection.svelte',
    'components/SettingsModelsSection.svelte',
    'components/GhostSettings.svelte',
    'components/ComputeCard.svelte',
    'components/ModelGroup.svelte',
    'components/ModelFamilyRow.svelte',
    'components/Dropdown.svelte',
    'components/FirstRunGuide.svelte',
    'components/RightSidebar.svelte',
    'components/BackgroundJobs.svelte',
    'components/AudioPlayer.svelte',
  ]);
});

// BUG-041: every Yes/No checkbox that has no visible label text of its own
// must carry the setting's name as its accessible name, wired to the
// description shown beside it (aria-describedby → a real element).
const SETTINGS_CHECKBOXES = [
  // [section key, aria-describedby id, label translation key]
  ['transcription', 'settings-glossary-auto-apply-desc', 'glossary.autoApply'],
  ['appearance', 'settings-animations-desc', 'settings.animations'],
  ['general', 'settings-delete-wav-desc', 'settings.deleteWav'],
  ['general', 'settings-autosave-transcript-desc', 'settings.autoSaveTranscript'],
  ['general', 'settings-autosave-summary-desc', 'settings.autoSaveSummary'],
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

  test('the first-run guide personalize checkbox names the setting', async () => {
    guideState.set({
      open: true, variant: 'fresh', step: 'personalize',
      micSeen: true, pathKind: 'local', pathReady: true, handoffPending: false,
    });
    const instance = mount(components.FirstRunGuide, { target: document.body });
    try {
      await tick();
      await sleep(100);
      const box = document.querySelector('input[aria-describedby="guide-autosave-summary-desc"]');
      assert.ok(box, 'the guide checkbox is wired to its description');
      assert.equal(
        box.getAttribute('aria-label'),
        translate('en', 'guide.autoSaveSummary'),
        'the guide checkbox names the auto-save setting',
      );
      assert.ok(document.getElementById('guide-autosave-summary-desc'), 'the guide description renders');
    } finally {
      guideState.set({
        open: false, variant: null, step: 'mic',
        micSeen: false, pathKind: '', pathReady: false, handoffPending: false,
      });
      await tick();
      unmount(instance);
    }
  });
});

describe('BUG-042: the floating close keeps its corner clear', () => {
  test('the settings content column reserves the top band under the close', () => {
    const src = component('SettingsDialog.svelte');
    // The headless close is absolute at top:10px and 32px tall (its zone ends
    // at 42px); 48px left only a 6px seam that still read as overlapping at
    // the owner's manual pass, so the band must keep real air (>= 16px).
    assert.match(
      src, /\.settings-content \{[^}]*padding: 6[4-9]px 22px 24px/,
      'the content column reserves >= 64px above its first line',
    );
    // The <=680px layout moves the nav to the top row; the close then hovers
    // over the nav (which reserves its own right padding), while the content
    // below keeps its compact padding — no 16px-style collapse rule on the
    // content column itself other than that narrow layout.
    const collapsed = src.match(/@media \(max-width: 680px\)\s*\{([\s\S]*?)\n\s*\}/);
    assert.ok(collapsed, 'the narrow-window media block exists');
    assert.match(collapsed[1], /\.settings-content \{ padding: 1[0-9]px; \}/,
      'the narrow layout keeps its compact content padding');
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

describe('BUG-045: the idle stage card names the selected mode', () => {
  test('Interview selection reads "Interview", not the capture mode "Call"', async () => {
    view.set('recorder');
    recState.set('idle');
    transcriptionState.set('idle');
    hasWav.set(false);
    hasTranscript.set(false);
    channelHealth.set({ mode: 'call', me: null, them: null });
    settings.update((s) => ({ ...s, mode: 'interview' }));

    const instance = mount(components.RightSidebar, { target: document.body });
    try {
      await tick();
      await sleep(50);
      const idle = document.querySelector('.action-icon.idle');
      assert.ok(idle, 'the idle stage card renders');
      const hint = idle.nextElementSibling.querySelector('small.hint');
      assert.ok(hint, 'the idle hint line renders');
      const text = hint.textContent || '';
      assert.match(text, new RegExp(`·\\s*${translate('en', 'mode.interview')}$`), 'the card names the selected Interview mode');
      assert.doesNotMatch(text, /Call/, 'the capture-mode fallback must not override the selection');
    } finally {
      settings.update((s) => ({ ...s, mode: 'call' }));
      await tick();
      unmount(instance);
    }
  });
});
