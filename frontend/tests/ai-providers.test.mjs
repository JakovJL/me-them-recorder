// Settings → AI models: the four provider panels and the named Custom API
// profiles. Two behaviors carry the owner's 2026-09-18 request and are easy to
// regress silently:
//   1. all four panels say "Save and use" while inactive (saving everything
//      that belongs to the provider, then switching) and "Provider active"
//      disabled while active, with one shared success toast;
//   2. Custom API configuration saves with the server down, a key can be set
//      ahead of time, and "save now, pick a model later" leaves the provider
//      simply not activated.
// The bridge mock mirrors the real backend rules (activation needs base_url +
// model; validation returns the offending field; keys live per profile).
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { translate } from '../src/lib/i18n/index.js';
import { mask } from '../src/lib/format.js';

const dom = setupJsdom();

// ---- backend mock ---------------------------------------------------------
const PROFILES = [];
let activeId = '';
const calls = [];

function views() {
  return PROFILES.map((profile) => ({
    id: profile.id,
    name: profile.name,
    base_url: profile.base_url,
    model: profile.model,
    active: profile.id === activeId,
    has_key: Boolean(profile.key),
  }));
}

// Mirrors the backend: the payload always reports the provider that is active
// after the mutation, so the panel can trust it.
let provider = 'openrouter';

function payload(extra = {}) {
  return {
    ok: true,
    profiles: views(),
    active_id: activeId,
    active: views().find((profile) => profile.active) || null,
    provider,
    ...extra,
  };
}

function resetBackend() {
  PROFILES.length = 0;
  activeId = '';
  provider = 'openrouter';
  calls.length = 0;
}

dom.window.pywebview = {
  api: new Proxy({
    // A dead server: the save path must never depend on this.
    list_custom_models: async () => ({
      ok: false,
      error: { key: 'error.customApiConnection', params: {} },
      models: [],
    }),
    save_custom_profile: async (id, name, baseUrl, model, apiKey) => {
      calls.push(['save_custom_profile', id, name, baseUrl, model, apiKey]);
      if (!String(name || '').trim()) {
        return { ok: false, field: 'name', error: { key: 'error.customProfileName', params: {} } };
      }
      const url = String(baseUrl || '').trim().replace(/\/$/, '');
      if (url && !/^https?:\/\/\S+$/i.test(url)) {
        return { ok: false, field: 'base_url', error: { key: 'error.customApiInvalidUrl', params: {} } };
      }
      const profileId = String(id || '').toUpperCase().replace(/[^A-Z0-9]+/g, '_') || 'CUSTOM';
      let profile = PROFILES.find((item) => item.id === profileId);
      if (!profile) {
        profile = { id: profileId, key: '' };
        PROFILES.push(profile);
      }
      profile.name = name;
      profile.base_url = url;
      profile.model = String(model || '').trim();
      if (apiKey) profile.key = apiKey;
      activeId = profileId;
      const activated = Boolean(url && profile.model);
      if (activated) provider = 'custom';
      return payload({
        activated,
        profile: views().find((item) => item.id === profileId),
      });
    },
    select_custom_profile: async (id) => {
      calls.push(['select_custom_profile', id]);
      if (!PROFILES.some((profile) => profile.id === id)) {
        return { ok: false, error: { key: 'error.customProfileMissing', params: {} } };
      }
      activeId = id;
      return payload();
    },
    delete_custom_profile: async (id) => {
      calls.push(['delete_custom_profile', id]);
      const index = PROFILES.findIndex((profile) => profile.id === id);
      if (index >= 0) PROFILES.splice(index, 1);
      if (activeId === id) activeId = PROFILES[0]?.id || '';
      return payload({ deleted: id });
    },
    delete_custom_profile_key: async (id) => {
      calls.push(['delete_custom_profile_key', id]);
      const profile = PROFILES.find((item) => item.id === id);
      if (profile) profile.key = '';
      return payload();
    },
    set_analysis_provider: async (value) => {
      calls.push(['set_analysis_provider', value]);
      provider = value;
      return { ok: true, provider: value };
    },
    list_openrouter_models: async () => ({
      ok: true,
      models: [{
        id: 'openrouter/free', name: '', context_length: null, is_free: true,
        prompt_price: 0, completion_price: 0, supports_structured_output: true,
      }],
    }),
    set_openrouter_model: async (model) => ({ ok: true, model }),
    set_groq_analysis_model: async (model) => ({ ok: true, model }),
    set_cerebras_analysis_model: async (model) => ({ ok: true, model }),
    set_cerebras_reasoning_effort: async (effort) => ({ ok: true, reasoning_effort: effort }),
    list_groq_analysis_models: async () => ({
      ok: true,
      models: [{ id: 'llama-4-scout', name: 'Llama 4 Scout', context_length: 131072, strict_tpm: false, max_chunk_chars: 24000 }],
    }),
    list_cerebras_analysis_models: async () => ({
      ok: true,
      models: [{ id: 'qwen-3.8-27b', name: 'Qwen 3.8 27B', context_length: 131072, strict_tpm: false, max_chunk_chars: 24000, reasoning_off: true }],
    }),
    set_openrouter_data_collection: async (enabled) => ({ ok: true, enabled }),
    get_credentials: async () => ({ custom_profiles: { LOCAL: 'stored-secret' } }),
  }, {
    get: (target, prop) => (prop in target ? target[prop] : async () => ({ ok: true })),
  }),
};

const {
  settings, toasts, settingsOpen,
} = await import('../src/lib/store.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/SettingsAiSection.svelte',
    'components/Dropdown.svelte',
    'components/Expandable.svelte',
  ]);
});

const seedProfile = () => ({
  id: 'LOCAL',
  name: 'Local',
  base_url: 'http://127.0.0.1:11434/v1',
  model: 'qwen2.5:7b',
  active: true,
  has_key: true,
});

beforeEach(() => {
  resetBackend();
  PROFILES.push({ id: 'LOCAL', name: 'Local', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b', key: 'stored-secret' });
  activeId = 'LOCAL';
  toasts.set([]);
  confirmRequest.set(null);
  settingsOpen.set(true);
  settings.update((s) => ({
    ...s,
    ui_language: 'en',
    analysis_provider: 'openrouter',
    openrouter_model: 'openrouter/free',
    groq_analysis_model: 'llama-4-scout',
    cerebras_model: 'qwen-3.8-27b',
    cerebras_reasoning_effort: 'medium',
    custom_api_base_url: 'http://127.0.0.1:11434/v1',
    custom_api_model: 'qwen2.5:7b',
    custom_api_active_id: 'LOCAL',
    custom_api_profiles: [seedProfile()],
  }));
});

async function settle() {
  for (let i = 0; i < 4; i += 1) {
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

function render(customProfiles = { LOCAL: 'stored-secret' }) {
  const instance = mount(components.SettingsAiSection, {
    target: document.body,
    props: {
      credentials: { openrouter: true, groq: true, cerebras: true, customProfiles },
    },
  });
  return instance;
}

function unmountAll(instance) {
  unmount(instance);
  document.body.innerHTML = '';
}

function providerItem(label) {
  return [...document.querySelectorAll('.provider-item')].find(
    (item) => item.querySelector('.provider-label')?.textContent.trim() === label,
  );
}

async function expand(label) {
  const item = providerItem(label);
  assert.ok(item, `the ${label} panel renders`);
  const header = item.querySelector('.provider-btn');
  if (header.getAttribute('aria-expanded') !== 'true') {
    header.click();
    await settle();
  }
  return item;
}

const saveButton = (item) => item.querySelector('.btn.btn-primary.save');
const lastToast = () => get(toasts).at(-1)?.message;

const unifiedToast = (provider) => translate('en', 'settings.providerSelected', { provider });

describe('provider activation is one button and one toast', () => {
  for (const [label, provider] of [
    ['Open Router', 'openrouter'],
    ['Groq', 'groq'],
    ['Cerebras', 'cerebras'],
    ['Custom API', 'custom'],
  ]) {
    test(`"${label}" saves and activates through the shared button`, async () => {
      // Every provider but this one is inactive, so its own button is live.
      settings.update((s) => ({
        ...s,
        analysis_provider: provider === 'openrouter' ? 'groq' : 'openrouter',
      }));
      const instance = render();
      try {
        const item = await expand(label);
        const button = saveButton(item);
        assert.equal(button.textContent.trim(), translate('en', 'settings.saveAndUse'));
        assert.equal(button.disabled, false);

        button.click();
        await settle();

        assert.equal(lastToast(), unifiedToast(label));
        assert.equal(get(settings).analysis_provider, provider);
        // The pill and the disabled "Provider active" label follow.
        assert.equal(saveButton(item).textContent.trim(), translate('en', 'settings.providerActive'));
        assert.equal(saveButton(item).disabled, true);
        assert.ok(item.querySelector('.active-provider'), 'the header pill marks the active provider');
      } finally {
        unmountAll(instance);
      }
    });
  }
});

describe('named Custom API profiles', () => {
  test('a profile saves while the server is down and only activates when complete', async () => {
    resetBackend();
    settings.update((s) => ({
      ...s,
      // No stored profile yet: the panel composes a new one.
      custom_api_profiles: [],
      custom_api_active_id: '',
      custom_api_base_url: '',
      custom_api_model: '',
    }));
    const instance = render();
    try {
      const item = await expand('Custom API');
      const name = item.querySelector('#custom-profile-name-input');
      const url = item.querySelector('#custom-api-url');
      const key = item.querySelector('#custom-api-key');
      name.value = 'Router';
      name.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      url.value = 'http://localhost:8080/v1/';
      url.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      key.value = 'router-key';
      key.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await settle();

      saveButton(item).click();
      await settle();

      // Saved: name, URL, and the key written ahead of time — no /models call.
      assert.deepEqual(calls[0], [
        'save_custom_profile', '', 'Router', 'http://localhost:8080/v1/', '', 'router-key',
      ]);
      assert.equal(calls.some(([name_]) => name_ === 'list_custom_models'), false);
      assert.equal(lastToast(), translate('en', 'settings.customApiSaved'));
      assert.equal(get(settings).analysis_provider, 'openrouter');
      assert.equal(item.textContent.includes(translate('en', 'settings.customProfileIncomplete')), true);
      assert.equal(get(settings).custom_api_profiles.length, 1);
      assert.equal(get(settings).custom_api_profiles[0].has_key, true);
      // The key field is cleared and the chip is rendered.
      assert.equal(key.value, '');
      assert.ok([...item.querySelectorAll('.profile-chip')].some((chip) => chip.textContent.includes('Router')));

      // Picking the model later completes the same profile and activates it.
      const model = item.querySelector('#custom-api-model-input');
      model.value = 'qwen3:8b';
      model.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await settle();
      saveButton(item).click();
      await settle();

      assert.equal(lastToast(), unifiedToast('Custom API'));
      assert.equal(get(settings).analysis_provider, 'custom');
      assert.equal(get(settings).custom_api_model, 'qwen3:8b');
    } finally {
      unmountAll(instance);
    }
  });

  test('validation paints the offending field instead of blocking the button', async () => {
    const instance = render();
    try {
      const item = await expand('Custom API');
      const url = item.querySelector('#custom-api-url');
      assert.equal(saveButton(item).disabled, false);
      url.value = 'not a url';
      url.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await settle();

      saveButton(item).click();
      await settle();

      assert.equal(url.classList.contains('field-error'), true);
      assert.equal(
        item.querySelector('#custom-profile-name-input').classList.contains('field-error'),
        false,
      );
      assert.equal(item.textContent.includes(translate('en', 'error.customApiInvalidUrl')), true);
      assert.equal(get(settings).custom_api_profiles[0].base_url, 'http://127.0.0.1:11434/v1');
    } finally {
      unmountAll(instance);
    }
  });

  test('"Add" composes a new profile and only Save creates it', async () => {
    const instance = render();
    try {
      const item = await expand('Custom API');
      const chipCount = () => item.querySelectorAll('.profile-chip:not(.add)').length;
      assert.equal(chipCount(), 1);

      [...item.querySelectorAll('.profile-chip.add')][0].click();
      await settle();

      assert.equal(chipCount(), 1, 'composing a profile leaves no chip behind');
      assert.equal(item.querySelector('#custom-profile-name-input').value, '');

      // Saving an unnamed draft names the name field.
      saveButton(item).click();
      await settle();
      assert.equal(item.querySelector('#custom-profile-name-input').classList.contains('field-error'), true);
      assert.equal(item.textContent.includes(translate('en', 'error.customProfileName')), true);
      assert.equal(chipCount(), 1);

      const name = item.querySelector('#custom-profile-name-input');
      name.value = 'Second';
      name.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await settle();
      saveButton(item).click();
      await settle();

      assert.equal(chipCount(), 2);
      assert.ok([...item.querySelectorAll('.profile-chip')].some((chip) => chip.textContent.includes('Second')));
    } finally {
      unmountAll(instance);
    }
  });

  test('deleting a profile asks through the themed confirm dialog', async () => {
    PROFILES.push({ id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', key: '' });
    settings.update((s) => ({
      ...s,
      custom_api_profiles: [
        seedProfile(),
        { id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', active: false, has_key: false },
      ],
    }));
    const instance = render();
    try {
      const item = await expand('Custom API');
      const trigger = item.querySelector('.btn-icon.danger.delete-profile');
      assert.ok(trigger, 'the panel offers profile deletion');
      trigger.click();
      await settle();

      const request = get(confirmRequest);
      assert.ok(request, 'deletion goes through the app confirm dialog, never window.confirm');
      assert.equal(request.title, translate('en', 'settings.customProfileDelete'));
      assert.equal(request.message, translate('en', 'settings.customProfileDeleteBody', { name: 'Local' }));

      resolveConfirm(true);
      await settle();

      assert.equal(calls.some(([name, id]) => name === 'delete_custom_profile' && id === 'LOCAL'), true);
      assert.equal(get(settings).custom_api_profiles.length, 1);
      assert.equal(get(settings).custom_api_active_id, 'SECOND');
    } finally {
      unmountAll(instance);
    }
  });

  test('a draft profile never reads as an active provider', async () => {
    // The provider flag says "custom", but the active profile has no model
    // yet: the button must stay actionable and the hint must say why.
    settings.update((s) => ({
      ...s,
      analysis_provider: 'custom',
      custom_api_profiles: [
        { id: 'DRAFT', name: 'Draft', base_url: 'http://draft/v1', model: '', active: true, has_key: false },
      ],
      custom_api_active_id: 'DRAFT',
      custom_api_base_url: 'http://draft/v1',
      custom_api_model: '',
    }));
    const instance = render({});
    try {
      const item = await expand('Custom API');
      const button = saveButton(item);
      assert.equal(button.textContent.trim(), translate('en', 'settings.saveAndUse'));
      assert.equal(button.disabled, false);
      assert.equal(item.textContent.includes(translate('en', 'settings.customProfileIncomplete')), true);

      // Completing the profile restores the honest "active" state.
      const model = item.querySelector('#custom-api-model-input');
      model.value = 'qwen3:8b';
      model.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
      await settle();
      button.click();
      await settle();
      assert.equal(saveButton(item).textContent.trim(), translate('en', 'settings.providerActive'));
      assert.equal(saveButton(item).disabled, true);
    } finally {
      unmountAll(instance);
    }
  });

  test('switching profiles reloads the fields and the stored-key placeholder', async () => {
    PROFILES.push({ id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', key: 'second-secret' });
    settings.update((s) => ({
      ...s,
      custom_api_profiles: [
        seedProfile(),
        { id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', active: false, has_key: true },
      ],
    }));
    const instance = render({ LOCAL: 'stored-secret', SECOND: 'second-secret' });
    try {
      const item = await expand('Custom API');
      // The first profile's stored key shows as a masked placeholder.
      assert.equal(item.querySelector('#custom-api-key').placeholder, mask('stored-secret'));

      const chip = [...item.querySelectorAll('.profile-chip')].find((el) => el.textContent.includes('Second'));
      chip.click();
      await settle();

      assert.equal(get(settings).custom_api_active_id, 'SECOND');
      assert.equal(item.querySelector('#custom-profile-name-input').value, 'Second');
      assert.equal(item.querySelector('#custom-api-url').value, 'http://second/v1');
      assert.equal(item.querySelector('#custom-api-key').value, '');
      // The placeholder follows the newly selected profile's stored key.
      assert.equal(item.querySelector('#custom-api-key').placeholder, mask('second-secret'));
    } finally {
      unmountAll(instance);
    }
  });

  test('the header pill names the active profile, and follows a switch', async () => {
    // The pill is the one place the header can answer "which service?": with
    // per-profile endpoints and keys, "Active" alone named no one.
    // The mock backend agrees, so a profile mutation cannot flip the store back.
    await dom.window.pywebview.api.set_analysis_provider('custom');
    settings.update((s) => ({ ...s, analysis_provider: 'custom' }));
    const instance = render();
    try {
      const pill = () => providerItem('Custom API').querySelector('.active-provider');
      const label = (name) => translate('en', 'settings.activeProfile', { name });
      assert.equal(pill().textContent.trim(), label('Local'));
      assert.equal(pill().getAttribute('title'), label('Local'));

      // Switching profiles renames the pill: the header must never keep
      // naming the profile that no longer serves requests.
      PROFILES.push({ id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', key: '' });
      settings.update((s) => ({
        ...s,
        custom_api_profiles: [
          seedProfile(),
          { id: 'SECOND', name: 'Second', base_url: 'http://second/v1', model: 'm2', active: false, has_key: false },
        ],
      }));
      const item = await expand('Custom API');
      [...item.querySelectorAll('.profile-chip')]
        .find((el) => el.textContent.includes('Second'))
        .click();
      await settle();

      assert.equal(get(settings).custom_api_active_id, 'SECOND');
      assert.equal(pill().textContent.trim(), label('Second'));
    } finally {
      unmountAll(instance);
    }
  });

  test('other providers keep the plain active pill', async () => {
    // A Custom profile being installed does not leak its name onto the pill of
    // the provider that is actually active.
    const instance = render();
    try {
      const pill = providerItem('Open Router').querySelector('.active-provider');
      assert.equal(pill.textContent.trim(), translate('en', 'settings.activeProvider'));
    } finally {
      unmountAll(instance);
    }
  });
});

describe('stage 4: key deletion is named as an action and confirmed', () => {
  const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');

  test('credential delete buttons name the action, not the aftermath', () => {
    const dialog = read('../src/components/SettingsDialog.svelte');
    assert.doesNotMatch(dialog, /aria-label=\{\$t\('settings\.keyDeleted'\)\}/,
      'keyDeleted is a status toast text, never a button name');
    assert.match(dialog, /aria-label=\{\$t\('settings\.deleteApiKey'\)\}/);
    const ai = read('../src/components/SettingsAiSection.svelte');
    assert.match(ai, /aria-label=\{\$t\('settings\.deleteApiKey'\)\}/);
  });

  test('deleting a stored key goes through the themed confirm first', () => {
    const dialog = read('../src/components/SettingsDialog.svelte');
    const del = dialog.slice(dialog.indexOf('async function del(name)'));
    const confirmPos = del.indexOf('confirmDialog');
    const callPos = del.indexOf("call('delete_credential'");
    assert.ok(confirmPos !== -1 && confirmPos < callPos,
      'the confirm must resolve before the bridge call');
    assert.match(del, /if \(!confirmed\) return;/);
  });

  test('custom profile fields announce validation state', () => {
    const ai = read('../src/components/SettingsAiSection.svelte');
    for (const field of ['name', 'base_url', 'key', 'model']) {
      assert.match(ai, new RegExp(`aria-invalid=\{customFieldError === '${field}' \|\| undefined\}`), field);
    }
    assert.match(ai, /id="custom-profile-error" role="alert"/);
    assert.match(ai, /aria-describedby=\{customError \? 'custom-profile-error' : undefined\}/);
  });
});
