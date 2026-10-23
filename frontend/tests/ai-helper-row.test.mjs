// The sidebar AI-helper row: collapsed it names the active provider and its
// model; expanded it lists the built-in providers plus the complete Custom API
// profiles. A provider without a stored key stays disabled, choosing a
// built-in writes the provider, and choosing a custom profile selects that
// profile before activating the Custom provider. The whole row locks while the
// sidebar's AI pick is disabled.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();

const calls = [];
let credentials = {};
let profilesReply = { ok: true, profiles: [], active: null };

dom.window.pywebview = {
  api: {
    get_credentials: async () => credentials,
    set_analysis_provider: async (provider) => {
      calls.push(['set_analysis_provider', provider]);
      return { ok: true, provider };
    },
    select_custom_profile: async (id) => {
      calls.push(['select_custom_profile', id]);
      return profilesReply;
    },
  },
};

const { settings, toasts } = await import('../src/lib/store.js');
const BASE_SETTINGS = get(settings);

const VALID_PROFILE = {
  id: 'LOCAL',
  name: 'Local',
  base_url: 'http://127.0.0.1:11434/v1',
  model: 'qwen2.5:7b',
  active: false,
  has_key: true,
};

let components;
before(async () => {
  components = await loadComponents([
    'components/AiHelperRow.svelte',
    'components/SidebarSummary.svelte',
    'components/Expandable.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  credentials = {
    OPENROUTER_API_KEY: 'k',
    GROQ_API_KEY: 'k',
    CEREBRAS_API_KEY: 'k',
    custom_profiles: {},
  };
  profilesReply = { ok: true, profiles: [], active: null };
  toasts.set([]);
  settings.set(BASE_SETTINGS);
  settings.update((s) => ({
    ...s,
    ui_language: 'en',
    analysis_provider: 'openrouter',
    openrouter_model: 'openrouter/free',
    groq_analysis_model: 'llama-4-scout',
    cerebras_model: 'qwen-3.8-27b',
    custom_api_profiles: [],
    custom_api_base_url: '',
    custom_api_model: '',
  }));
});

async function settle() {
  for (let i = 0; i < 4; i += 1) {
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

function render(props) {
  const instance = mount(components.AiHelperRow, { target: document.body, props });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

async function openRow() {
  document.querySelector('.sum-head').click();
  await settle();
}

const providerButtons = () => [...document.querySelectorAll('.provider')];
const providerButton = (label) => providerButtons().find(
  (button) => button.querySelector('.provider-name').textContent.trim() === label,
);
const providerLabels = () => providerButtons().map(
  (button) => button.querySelector('.provider-name').textContent.trim(),
);

function resetStores() {
  settings.set(BASE_SETTINGS);
  toasts.set([]);
}

describe('collapsed summary', () => {
  test('names the active provider and shows its model in the sub line', async () => {
    settings.update((s) => ({ ...s, analysis_provider: 'groq' }));
    const { cleanup } = render();
    try {
      assert.equal(document.querySelector('.sum-title-text').textContent.trim(), 'Groq');
      assert.match(document.querySelector('.sum-sub').textContent, /llama-4-scout/);
    } finally {
      cleanup();
      resetStores();
    }
  });
});

describe('expanded provider list', () => {
  test('lists built-ins and only complete custom profiles, disabling keyless ones', async () => {
    credentials = {
      OPENROUTER_API_KEY: '',
      GROQ_API_KEY: 'k',
      CEREBRAS_API_KEY: '',
      custom_profiles: {},
    };
    settings.update((s) => ({
      ...s,
      custom_api_profiles: [
        VALID_PROFILE,
        { id: 'DRAFT', name: 'Draft', base_url: 'http://draft/v1', model: '', active: false, has_key: false },
        { id: 'EMPTY', name: 'Empty', base_url: '', model: 'm1', active: false, has_key: false },
      ],
    }));
    const { cleanup } = render();
    try {
      await openRow();
      assert.deepEqual(providerLabels(), ['Open Router', 'Groq', 'Cerebras', 'Local']);
      assert.equal(providerButton('Open Router').disabled, true, 'no Open Router key disables it');
      assert.equal(providerButton('Groq').disabled, false, 'the stored Groq key keeps it live');
      assert.equal(providerButton('Cerebras').disabled, true, 'no Cerebras key disables it');
      assert.equal(providerButton('Local').querySelector('.provider-model').textContent, 'qwen2.5:7b');
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('clicking an enabled built-in sets that provider', async () => {
    settings.update((s) => ({ ...s, analysis_provider: 'openrouter' }));
    const { cleanup } = render();
    try {
      await openRow();
      providerButton('Groq').click();
      await settle();
      assert.deepEqual(calls, [['set_analysis_provider', 'groq']]);
      assert.equal(get(settings).analysis_provider, 'groq');
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('clicking a custom profile selects it first, then activates Custom', async () => {
    settings.update((s) => ({
      ...s,
      analysis_provider: 'groq',
      custom_api_profiles: [VALID_PROFILE],
    }));
    profilesReply = {
      ok: true,
      profiles: [{ ...VALID_PROFILE, active: true, has_key: true }],
      active: { base_url: VALID_PROFILE.base_url, model: VALID_PROFILE.model },
    };
    const { cleanup } = render();
    try {
      await openRow();
      providerButton('Local').click();
      await settle();
      assert.deepEqual(calls, [
        ['select_custom_profile', 'LOCAL'],
        ['set_analysis_provider', 'custom'],
      ]);
      const current = get(settings);
      assert.equal(current.analysis_provider, 'custom');
      assert.equal(current.custom_api_base_url, VALID_PROFILE.base_url);
      assert.equal(current.custom_api_model, VALID_PROFILE.model);
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('disabled locks every provider button and never reaches the bridge', async () => {
    settings.update((s) => ({
      ...s,
      custom_api_profiles: [VALID_PROFILE],
    }));
    const { cleanup } = render({ disabled: true });
    try {
      await openRow();
      assert.ok(providerButtons().length >= 4, 'the provider list rendered');
      assert.ok(providerButtons().every((button) => button.disabled), 'every provider is disabled');
      calls.length = 0;
      for (const button of providerButtons()) button.click();
      await settle();
      assert.deepEqual(calls, [], 'a disabled provider click reaches no bridge method');
    } finally {
      cleanup();
      resetStores();
    }
  });
});
