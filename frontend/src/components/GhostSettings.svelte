<script>
  import { onMount } from 'svelte';
  import { Loader2 } from 'lucide-svelte';
  import { keyPresence, settings } from '../lib/store.js';
  import { providerHasKey, PROVIDER_NAMES } from '../lib/readiness.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    ghostState, setGhostSetting, applyGhostState, applyGhostSession,
  } from '../lib/ghost.js';
  import { ANALYSIS_PROVIDERS } from '../lib/analysis-providers.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Dropdown from './Dropdown.svelte';

  export let routesOnly = false;
  export let locked = false;
  // routesOnly: the unsaved tier edits ({ quick?, full? }), owned by the host
  // so they survive closing the dialog; null when nothing is edited.
  export let edits = null;
  // routesOnly: both tiers as they are on screen, in the shape the bridge
  // takes (the preparation check answers with them); null until mounted.
  export let routes = null;

  // Settings → General block for ghost mode. Generic flags, hotkeys and value
  // settings go through setGhostSetting; provider/model pairs use
  // set_interview_tier. Each tier keeps its unsaved edits until its explicit
  // Save, so editing Quick cannot silently commit Full.
  // routesOnly reuses the same tier editor inside Interview preparation,
  // where the dialog's one Save writes the edited tiers (saveRoutes) and no
  // tier has a button of its own;
  // locked disables every control while the host owns a pending write.
  const TIERS = ['quick', 'full'];
  const TIER_KEYS = {
    quick: {
      provider: 'interview_quick_provider',
      model: 'interview_quick_model',
      fallbackProvider: 'interview_quick_fallback_provider',
      fallbackModel: 'interview_quick_fallback_model',
      reasoning: 'interview_quick_reasoning',
    },
    full: {
      provider: 'interview_full_provider',
      model: 'interview_full_model',
      fallbackProvider: 'interview_full_fallback_provider',
      fallbackModel: 'interview_full_fallback_model',
      reasoning: 'interview_full_reasoning',
    },
  };
  // Hidden-reasoning levels; the defaults match the backend
  // (analysis.interview.DEFAULT_TIER_REASONING).
  const REASONING_LEVELS = ['off', 'low', 'medium', 'high'];
  const DEFAULT_REASONING = { quick: 'off', full: 'medium' };
  const BOOL_ROWS = [
    { field: 'interview_ghost_default', labelKey: 'ghost.defaultOn', descKey: 'ghost.defaultOnDesc' },
    { field: 'interview_save_meeting', labelKey: 'ghost.saveMeeting', descKey: 'ghost.saveMeetingDesc' },
  ];
  const HOTKEYS = [
    { field: 'interview_hotkey_quick_answer', labelKey: 'ghost.actionQuick' },
    { field: 'interview_hotkey_full_answer', labelKey: 'ghost.actionFull' },
    { field: 'interview_hotkey_window', labelKey: 'ghost.actionWindow' },
    { field: 'interview_hotkey_click_through', labelKey: 'ghost.actionClickThrough' },
    { field: 'interview_hotkey_opacity_down', labelKey: 'ghost.actionOpacityDown' },
    { field: 'interview_hotkey_opacity_up', labelKey: 'ghost.actionOpacityUp' },
    { field: 'interview_hotkey_help', labelKey: 'ghost.actionHelp' },
  ];
  const PROVIDER_OPTIONS = ANALYSIS_PROVIDERS
    .filter((provider) => ['openrouter', 'groq', 'cerebras', 'custom'].includes(provider.key))
    .map((provider) => ({ value: provider.key, label: provider.label }));

  function emptyDraft() {
    return { provider: '', model: '', fallbackProvider: '', fallbackModel: '', reasoning: '' };
  }

  function clampOpacity(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return 85;
    return Math.min(100, Math.max(20, Math.round(number)));
  }

  function defaultProvider() {
    return String($settings.analysis_provider || 'openrouter');
  }

  function providerDefaultModel(provider) {
    const values = {
      openrouter: $settings.openrouter_model,
      groq: $settings.groq_analysis_model,
      cerebras: $settings.cerebras_model,
      custom: $settings.custom_api_model,
    };
    return String(values[provider] || '');
  }

  let drafts = { quick: emptyDraft(), full: emptyDraft() };
  let dirty = { quick: false, full: false };
  let saving = { quick: false, full: false };
  let saved = { quick: false, full: false };
  let errors = { quick: '', full: '' };
  let initialized = false;

  let boolBusy = '';
  let boolError = '';
  let hotkeyBusy = '';
  let hotkeyError = '';
  let opacityInput = 85;
  let opacityTouched = false;
  let opacityBusy = false;
  let opacityError = '';

  $: reasoningOptions = REASONING_LEVELS.map((level) => ({
    value: level,
    label: $t(`ghost.reasoning.${level}`),
  }));
  $: fallbackOptions = [
    { value: '', label: $t('ghost.fallbackNone') },
    ...PROVIDER_OPTIONS,
  ];
  $: if (!opacityTouched) {
    opacityInput = clampOpacity($settings.interview_ghost_opacity ?? $ghostState.opacity ?? 85);
  }

  function hydrateTier(tier, force = false) {
    if (!force && dirty[tier]) return;
    const keys = TIER_KEYS[tier];
    const provider = String($settings[keys.provider] || defaultProvider());
    const fallbackProvider = String($settings[keys.fallbackProvider] || '');
    drafts = {
      ...drafts,
      [tier]: {
        provider,
        model: String(
          $settings[keys.model]
          || (provider === defaultProvider() ? providerDefaultModel(provider) : ''),
        ),
        fallbackProvider,
        fallbackModel: String($settings[keys.fallbackModel] || ''),
        reasoning: REASONING_LEVELS.includes($settings[keys.reasoning])
          ? $settings[keys.reasoning]
          : DEFAULT_REASONING[tier],
      },
    };
  }

  onMount(() => {
    TIERS.forEach((tier) => hydrateTier(tier, true));
    // Edits made before the dialog was closed come back as they were.
    for (const tier of TIERS) {
      const kept = routesOnly ? edits?.[tier] : null;
      if (kept && typeof kept === 'object') {
        drafts = { ...drafts, [tier]: { ...drafts[tier], ...kept } };
        dirty = { ...dirty, [tier]: true };
      }
    }
    initialized = true;
  });

  function bridgeRoute(draft) {
    return {
      provider: draft.provider.trim(),
      model: draft.model.trim(),
      fallback_provider: draft.fallbackProvider,
      fallback_model: draft.fallbackModel.trim(),
      reasoning: draft.reasoning,
    };
  }

  function publishRoutes(ready, tierDrafts, tierDirty) {
    if (!routesOnly || !ready) return;
    routes = { quick: bridgeRoute(tierDrafts.quick), full: bridgeRoute(tierDrafts.full) };
    const kept = {};
    for (const tier of TIERS) if (tierDirty[tier]) kept[tier] = { ...tierDrafts[tier] };
    edits = Object.keys(kept).length ? kept : null;
  }
  $: publishRoutes(initialized, drafts, dirty);

  // The host's Save: writes each edited tier, Quick first. A failure stops
  // there and stays on screen under its tier.
  export async function saveRoutes() {
    for (const tier of TIERS) {
      if (!dirty[tier]) continue;
      await saveTier(tier, { hostSave: true });
      if (dirty[tier]) return { ok: false, tier };
    }
    return { ok: true };
  }

  function editTier(tier, field, value) {
    drafts = { ...drafts, [tier]: { ...drafts[tier], [field]: value } };
    dirty = { ...dirty, [tier]: true };
    saved = { ...saved, [tier]: false };
    errors = { ...errors, [tier]: '' };
  }

  function changeProvider(tier, field, value) {
    const current = drafts[tier];
    const next = { ...current, [field]: value };
    // A provider change starts from that provider's own default model; an old
    // provider's model id would only produce rejected requests.
    if (field === 'provider' && value !== current.provider) next.model = '';
    if (field === 'fallbackProvider' && value !== current.fallbackProvider) next.fallbackModel = '';
    drafts = { ...drafts, [tier]: next };
    dirty = { ...dirty, [tier]: true };
    saved = { ...saved, [tier]: false };
    errors = { ...errors, [tier]: '' };
  }

  async function saveTier(tier, { hostSave = false } = {}) {
    // The host holds ``locked`` during its own save, which calls this.
    if (!initialized || (locked && !hostSave) || saving[tier] || !dirty[tier]) return;
    const draft = drafts[tier];
    saving = { ...saving, [tier]: true };
    errors = { ...errors, [tier]: '' };
    try {
      const reply = await call(
        'set_interview_tier',
        tier,
        draft.provider.trim(),
        draft.model.trim(),
        draft.fallbackProvider,
        draft.fallbackModel.trim(),
        draft.reasoning,
      );
      if (reply?.ok === false) {
        if (reply?.ghost) applyGhostState(reply.ghost);
        if (reply?.session) applyGhostSession(reply.session);
        const payload = reply.error || { key: 'ghost.saveFailed', params: {} };
        errors = { ...errors, [tier]: payload };
        if (!hostSave) showToast(payload, 'error');
        return;
      }
      if (reply?.settings && typeof reply.settings === 'object') {
        settings.update((current) => ({ ...current, ...reply.settings }));
      } else {
        const keys = TIER_KEYS[tier];
        settings.update((current) => ({
          ...current,
          [keys.provider]: draft.provider,
          [keys.model]: draft.model,
          [keys.fallbackProvider]: draft.fallbackProvider,
          [keys.fallbackModel]: draft.fallbackModel,
          [keys.reasoning]: draft.reasoning,
        }));
      }
      if (reply?.ghost) applyGhostState(reply.ghost);
      if (reply?.session) applyGhostSession(reply.session);
      dirty = { ...dirty, [tier]: false };
      hydrateTier(tier, true);
      saved = { ...saved, [tier]: true };
    } catch (error) {
      const payload = {
        key: 'error.unexpected',
        params: { message: error?.message || String(error || '') },
      };
      errors = { ...errors, [tier]: payload };
      if (!hostSave) showToast(payload, 'error');
    } finally {
      saving = { ...saving, [tier]: false };
    }
  }

  async function toggleBool(field, event) {
    const checked = event.currentTarget.checked;
    if (locked || boolBusy) return;
    const previous = $settings[field] !== false;
    boolBusy = field;
    boolError = '';
    settings.update((current) => ({ ...current, [field]: checked }));
    const reply = await setGhostSetting(field, checked);
    if (reply?.ok === false) {
      settings.update((current) => ({ ...current, [field]: previous }));
      boolError = reply.error || { key: 'ghost.invalidSetting', params: {} };
    }
    boolBusy = '';
  }

  async function saveHotkey(field, event) {
    if (locked || hotkeyBusy) return;
    const input = event.currentTarget;
    const value = String(input.value || '').trim().toLowerCase();
    input.value = value;
    const previous = String($settings[field] || '');
    if (value === previous) return;
    hotkeyBusy = field;
    hotkeyError = '';
    settings.update((current) => ({ ...current, [field]: value }));
    const reply = await setGhostSetting(field, value);
    if (reply?.ok === false) {
      settings.update((current) => ({ ...current, [field]: previous }));
      input.value = previous;
      hotkeyError = reply.error || { key: 'ghost.invalidSetting', params: {} };
    }
    hotkeyBusy = '';
  }

  function onOpacityInput(event) {
    opacityTouched = true;
    opacityInput = clampOpacity(event.currentTarget.value);
  }

  async function commitOpacity(event) {
    if (locked || opacityBusy) return;
    const value = clampOpacity(event.currentTarget.value);
    const previous = clampOpacity($settings.interview_ghost_opacity ?? 85);
    opacityBusy = true;
    opacityError = '';
    settings.update((current) => ({ ...current, interview_ghost_opacity: value }));
    const reply = await setGhostSetting('interview_ghost_opacity', value);
    if (reply?.ok === false) {
      settings.update((current) => ({ ...current, interview_ghost_opacity: previous }));
      opacityError = reply.error || { key: 'ghost.opacityUnavailable', params: {} };
    }
    opacityBusy = false;
    opacityTouched = false;
  }
</script>

<div class="ghost-settings" class:routes-only={routesOnly}>
  {#if !routesOnly}
  <div class="settings-group">
    <span class="eyebrow strong pref-group-label">{$t('ghost.settingsTitle')}</span>
    <p class="hint">{$t('ghost.settingsDesc')}</p>
    {#each BOOL_ROWS as row (row.field)}
      <div class="settings-card panel horizontal">
        <div class="card-copy">
          <strong>{$t(row.labelKey)}</strong>
          <span class="hint" id={`ghost-setting-description-${row.field}`}>{$t(row.descKey)}</span>
        </div>
        <label class="check-row checkbox compact">
          <input
            type="checkbox"
            aria-label={$t(row.labelKey)}
            aria-describedby={`ghost-setting-description-${row.field}`}
            checked={$settings[row.field] !== false}
            disabled={locked || boolBusy === row.field}
            on:change={(event) => toggleBool(row.field, event)}
          />
          <span class="check-state">{$settings[row.field] !== false ? $t('common.yes') : $t('common.no')}</span>
        </label>
      </div>
    {/each}
    {#if boolError}
      <p class="hint danger" role="alert">{$msg(boolError)}</p>
    {/if}
    {#if $settings.interview_save_meeting === false}
      <div class="notice warn" role="alert">{$t('ghost.saveMeetingOff')}</div>
    {/if}
  </div>

  <div class="settings-group">
    <span class="eyebrow strong pref-group-label">{$t('ghost.opacity')}</span>
    <div class="settings-card panel">
      <div class="opacity-head">
        <strong>{$t('ghost.opacity')}</strong>
        <span class="opacity-value">{$t('ghost.opacityValue', { value: Math.round(opacityInput) })}</span>
      </div>
      <input
        type="range"
        min="20"
        max="100"
        step="1"
        value={opacityInput}
        disabled={locked || opacityBusy}
        aria-label={$t('ghost.opacity')}
        aria-describedby="ghost-opacity-status"
        on:input={onOpacityInput}
        on:change={commitOpacity}
      />
      {#if $ghostState.background_opacity_supported}
        <span class="hint" id="ghost-opacity-status">{$t('ghost.opacityDesc')}</span>
      {:else}
        <span class="hint warn" id="ghost-opacity-status">{$t('ghost.opacityUnavailable')}</span>
      {/if}
      {#if opacityError}
        <p class="hint danger" role="alert">{$msg(opacityError)}</p>
      {/if}
    </div>
  </div>
  {/if}

  <div class="settings-group">
    {#if routesOnly}
      <!-- Inside Interview preparation: the dialog's section header, and the
           tiers named by the product names used there. -->
      <header class="prep-head">
        <h3 class="prep-heading">{$t('ghost.routesTitle')}</h3>
        <p class="prep-hint">{$t('ghost.routesSavedWithPrep')}</p>
      </header>
    {/if}
    <span class="eyebrow strong pref-group-label">{$t(routesOnly ? 'interview.routes.quick' : 'ghost.tierQuick')}</span>
    <div class="settings-card panel">
      <div class="tier-grid">
        <div class="field">
          <span class="eyebrow">{$t('ghost.primaryProvider')}</span>
          <Dropdown
            value={drafts.quick.provider}
            options={PROVIDER_OPTIONS}
            disabled={locked || saving.quick}
            ariaLabel={`${$t('ghost.quick')}: ${$t('ghost.primaryProvider')}`}
            on:change={(event) => changeProvider('quick', 'provider', event.detail)}
          />
          {#if !providerHasKey(drafts.quick.provider, $keyPresence, $settings)}
            <span class="hint warn">{$t('keys.routeMissing', { provider: PROVIDER_NAMES[drafts.quick.provider] || drafts.quick.provider })}</span>
          {/if}
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.primaryModel')}</span>
          <input
            class="input text-input"
            type="text"
            value={drafts.quick.model}
            aria-label={`${$t('ghost.quick')}: ${$t('ghost.primaryModel')}`}
            disabled={locked || saving.quick}
            placeholder={$t('ghost.modelDefaultPlaceholder')}
            on:input={(event) => editTier('quick', 'model', event.currentTarget.value)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.fallbackProvider')}</span>
          <Dropdown
            value={drafts.quick.fallbackProvider}
            options={fallbackOptions}
            disabled={locked || saving.quick}
            ariaLabel={`${$t('ghost.quick')}: ${$t('ghost.fallbackProvider')}`}
            on:change={(event) => changeProvider('quick', 'fallbackProvider', event.detail)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.fallbackModel')}</span>
          <input
            class="input text-input"
            type="text"
            value={drafts.quick.fallbackModel}
            aria-label={`${$t('ghost.quick')}: ${$t('ghost.fallbackModel')}`}
            disabled={locked || saving.quick || !drafts.quick.fallbackProvider}
            placeholder={$t('ghost.modelDefaultPlaceholder')}
            on:input={(event) => editTier('quick', 'fallbackModel', event.currentTarget.value)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.reasoningLabel')}</span>
          <Dropdown
            value={drafts.quick.reasoning}
            options={reasoningOptions}
            disabled={locked || saving.quick}
            ariaLabel={`${$t('ghost.quick')}: ${$t('ghost.reasoningLabel')}`}
            on:change={(event) => editTier('quick', 'reasoning', event.detail)}
          />
        </div>
        <p class="hint reasoning-hint">{$t('ghost.reasoningHint')}</p>
      </div>
      <div class="tier-actions">
        {#if errors.quick}
          <p class="hint danger" role="alert">{$msg(errors.quick)}</p>
        {:else if saved.quick && !routesOnly}
          <p class="hint">{$t('ghost.saved')}</p>
        {:else}
          <span class="hint">{$t('ghost.modelDefaultHint')}</span>
        {/if}
        {#if !routesOnly}
          <button
            class="btn btn-primary btn-sm"
            type="button"
            disabled={locked || !dirty.quick || saving.quick}
            on:click={() => saveTier('quick')}
          >
            {#if saving.quick}<Loader2 class="spin" size={13} />{/if}
            {saving.quick ? $t('ghost.saving') : $t('ghost.saveTier', { tier: $t('ghost.quick') })}
          </button>
        {/if}
      </div>
    </div>

    <span class="eyebrow strong pref-group-label">{$t(routesOnly ? 'interview.routes.full' : 'ghost.tierFull')}</span>
    <div class="settings-card panel">
      <div class="tier-grid">
        <div class="field">
          <span class="eyebrow">{$t('ghost.primaryProvider')}</span>
          <Dropdown
            value={drafts.full.provider}
            options={PROVIDER_OPTIONS}
            disabled={locked || saving.full}
            ariaLabel={`${$t('ghost.full')}: ${$t('ghost.primaryProvider')}`}
            on:change={(event) => changeProvider('full', 'provider', event.detail)}
          />
          {#if !providerHasKey(drafts.full.provider, $keyPresence, $settings)}
            <span class="hint warn">{$t('keys.routeMissing', { provider: PROVIDER_NAMES[drafts.full.provider] || drafts.full.provider })}</span>
          {/if}
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.primaryModel')}</span>
          <input
            class="input text-input"
            type="text"
            value={drafts.full.model}
            aria-label={`${$t('ghost.full')}: ${$t('ghost.primaryModel')}`}
            disabled={locked || saving.full}
            placeholder={$t('ghost.modelDefaultPlaceholder')}
            on:input={(event) => editTier('full', 'model', event.currentTarget.value)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.fallbackProvider')}</span>
          <Dropdown
            value={drafts.full.fallbackProvider}
            options={fallbackOptions}
            disabled={locked || saving.full}
            ariaLabel={`${$t('ghost.full')}: ${$t('ghost.fallbackProvider')}`}
            on:change={(event) => changeProvider('full', 'fallbackProvider', event.detail)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.fallbackModel')}</span>
          <input
            class="input text-input"
            type="text"
            value={drafts.full.fallbackModel}
            aria-label={`${$t('ghost.full')}: ${$t('ghost.fallbackModel')}`}
            disabled={locked || saving.full || !drafts.full.fallbackProvider}
            placeholder={$t('ghost.modelDefaultPlaceholder')}
            on:input={(event) => editTier('full', 'fallbackModel', event.currentTarget.value)}
          />
        </div>
        <div class="field">
          <span class="eyebrow">{$t('ghost.reasoningLabel')}</span>
          <Dropdown
            value={drafts.full.reasoning}
            options={reasoningOptions}
            disabled={locked || saving.full}
            ariaLabel={`${$t('ghost.full')}: ${$t('ghost.reasoningLabel')}`}
            on:change={(event) => editTier('full', 'reasoning', event.detail)}
          />
        </div>
        <p class="hint reasoning-hint">{$t('ghost.reasoningHint')}</p>
      </div>
      <div class="tier-actions">
        {#if errors.full}
          <p class="hint danger" role="alert">{$msg(errors.full)}</p>
        {:else if saved.full && !routesOnly}
          <p class="hint">{$t('ghost.saved')}</p>
        {:else}
          <span class="hint">{$t('ghost.modelDefaultHint')}</span>
        {/if}
        {#if !routesOnly}
          <button
            class="btn btn-primary btn-sm"
            type="button"
            disabled={locked || !dirty.full || saving.full}
            on:click={() => saveTier('full')}
          >
            {#if saving.full}<Loader2 class="spin" size={13} />{/if}
            {saving.full ? $t('ghost.saving') : $t('ghost.saveTier', { tier: $t('ghost.full') })}
          </button>
        {/if}
      </div>
    </div>
    <p class="hint">{$t('ghost.providerNote')}</p>
  </div>

  {#if !routesOnly}
  <div class="settings-group">
    <span class="eyebrow strong pref-group-label">{$t('ghost.hotkeysTitle')}</span>
    <p class="hint">{$t('ghost.hotkeyEmptyHint')}</p>
    <div class="hotkey-grid">
      {#each HOTKEYS as hotkey (hotkey.field)}
        <label class="settings-card panel horizontal hotkey-row">
          <div class="card-copy">
            <strong>{$t(hotkey.labelKey)}</strong>
          </div>
          <input
            class="input text-input hotkey-input"
            type="text"
            value={$settings[hotkey.field] ?? ''}
            disabled={locked || hotkeyBusy === hotkey.field}
            aria-label={$t(hotkey.labelKey)}
            on:change={(event) => saveHotkey(hotkey.field, event)}
          />
        </label>
      {/each}
    </div>
    {#if hotkeyError}
      <p class="hint danger" role="alert">{$msg(hotkeyError)}</p>
    {/if}
  </div>
  {/if}
</div>

<style>
  .ghost-settings {
    display: flex;
    flex-direction: column;
    gap: 13px;
    max-width: 540px;
  }
  .settings-group {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .settings-group + .settings-group { margin-top: 8px; }
  .ghost-settings.routes-only { max-width: none; }
  .routes-only .settings-group { gap: 8px; }
  .routes-only .settings-card { max-width: 640px; }
  .routes-only .settings-card + .pref-group-label { margin-top: 10px; }
  .settings-card {
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .settings-card.horizontal {
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
  }
  .settings-card.horizontal > .check-row { flex: 0 0 auto; }
  .card-copy {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .card-copy strong { font-size: var(--font-size-body); }

  .opacity-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .opacity-value {
    font-family: var(--font-mono);
    font-size: var(--font-size-control);
    color: var(--text-dim);
    min-width: 3.5em;
    text-align: right;
  }
  input[type="range"] { width: 100%; }

  .tier-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 12px;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }
  .field :global(.dropdown) { width: 100%; }
  .reasoning-hint {
    margin: 0;
    align-self: end;
  }
  .text-input {
    width: 100%;
    box-sizing: border-box;
    padding: 8px 10px;
  }
  .tier-actions {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .tier-actions p,
  .tier-actions span { margin: 0; }
  .tier-actions .btn { margin-left: auto; }

  .hotkey-grid {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .hotkey-row { padding: 10px 12px; }
  .hotkey-input {
    width: 150px;
    flex: 0 0 150px;
    font-family: var(--font-mono);
    font-size: var(--font-size-control);
  }

  @media (max-width: 520px) {
    .tier-grid { grid-template-columns: minmax(0, 1fr); }
    .hotkey-row { align-items: stretch; }
    .hotkey-input { width: 100%; flex: 1 1 auto; }
  }
</style>
