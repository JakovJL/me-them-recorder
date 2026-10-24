<script>
  // The AI-models section of the settings dialog: one accordion row per
  // analysis provider (Open Router, Groq, Cerebras, Custom API) with its model
  // picker and activation inside. Extracted from SettingsDialog so the Models
  // tab and this tab stop sharing one branch — the dialog header no longer
  // has to hide the other section's markup.
  import { createEventDispatcher, onMount } from 'svelte';
  import { settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { mask } from '../lib/format.js';
  import { ANALYSIS_PROVIDERS } from '../lib/analysis-providers.js';
  import Dropdown from './Dropdown.svelte';
  import Expandable from './Expandable.svelte';
  import {
    Check,
    ChevronDown,
    Eye,
    EyeOff,
    Loader,
    RefreshCw,
    Save,
    Trash2,
  } from 'lucide-svelte';

  // Saved-credential state owned by the dialog (the API-keys section edits it).
  // ``customProfiles`` maps each Custom API profile id to its stored key, for
  // the masked placeholder and the reveal button of the profile being edited.
  export let credentials = { openrouter: false, groq: false, cerebras: false, customProfiles: {} };

  const dispatch = createEventDispatcher();

  const RANDOM_MODEL = 'openrouter/free';
  const CUSTOM_MODEL = '__custom__';
  // Provider names as the accordion shows them (product names stay
  // untranslated, matching lib/analysis-providers.js).
  const PROVIDER_LABELS = {
    openrouter: 'Open Router',
    groq: 'Groq',
    cerebras: 'Cerebras',
    custom: 'Custom API',
  };

  // Accordion: clicking a provider button expands its settings panel and
  // collapses any other; clicking the open one again collapses it (null).
  // Starts collapsed so the section shows only the button column.
  function toggleProvider(key) {
    activeProvider = activeProvider === key ? null : key;
    if (activeProvider === 'custom' && customApiBaseUrl && !customModels.length) {
      loadCustomModels(false);
    }
  }
  // Ordered provider list (shared with the models tab's AI readiness item).
  // Each renders as a self-contained accordion item so its settings panel
  // unfolds directly beneath the button (scales to many).
  const providers = ANALYSIS_PROVIDERS;

  // Every collapsed provider row says whether it can be used right now, so
  // the list answers "which one is set up" without opening each panel.
  const PROVIDER_STATE_KEYS = {
    ready: 'settings.providerReady',
    noKey: 'settings.providerNoKey',
    notSet: 'settings.providerNotSet',
    soon: 'settings.providerSoonShort',
  };
  const PROVIDER_MODEL_KEYS = {
    openrouter: 'openrouter_model',
    groq: 'groq_analysis_model',
    cerebras: 'cerebras_model',
    custom: 'custom_api_model',
  };

  // The `$settings`/`credentials` reads keep the header reactive: Svelte
  // re-runs these template calls whenever either changes.
  $: providerState = (key) => {
    if (key === 'openrouter' || key === 'groq' || key === 'cerebras') {
      return credentials[key] ? 'ready' : 'noKey';
    }
    if (key === 'custom') {
      return ($settings.custom_api_profiles || []).some((profile) => profile?.base_url && profile?.model)
        ? 'ready'
        : 'notSet';
    }
    return 'soon';
  };
  $: providerModel = (key) => {
    const field = PROVIDER_MODEL_KEYS[key];
    return field ? $settings[field] || '' : '';
  };
  let activeProvider = null;
  // Custom API: the panel edits ONE named profile at a time. ``customProfileId``
  // is that profile's id, or '' when the user is composing a new one (it is
  // only persisted by Save, so "Add" never leaves junk behind).
  let customProfileId = '';
  let customProfileName = '';
  let customApiBaseUrl = '';
  let customApiKey = '';
  let customApiModel = '';
  let customModels = [];
  let customModelsLoaded = false;
  let customModelsLoading = false;
  let customSaving = false;
  let customError = '';
  let customFieldError = '';
  let showCustomApiKey = false;
  let groqAnalysisModel = '';
  let groqModels = [];
  let groqModelsLoaded = false;
  let groqModelsLoading = false;
  let groqError = '';
  let cerebrasModel = '';
  let cerebrasModels = [];
  let cerebrasModelsLoaded = false;
  let cerebrasModelsLoading = false;
  let cerebrasError = '';
  let cerebrasReasoningEffort = 'medium';
  let openrouterModel = RANDOM_MODEL;
  let openrouterModelChoice = RANDOM_MODEL;
  let openrouterModels = [{
    id: RANDOM_MODEL,
    name: '',
    context_length: null,
    is_free: true,
    prompt_price: 0,
    completion_price: 0,
    supports_structured_output: true,
  }];
  let modelSearch = '';
  let modelQuery = '';
  let modelKind = 'all';
  let modelSort = 'name';
  let catalogFreeCount = 0;
  let catalogPaidCount = 0;
  let freeModels = [];
  let paidModels = [];
  let selectedOpenrouterModel = null;
  let selectedModelOutsideFilter = false;
  let selectedModelIsPaid = false;
  let modelListLoading = false;
  let modelListError = '';

  $: modelQuery = modelSearch.trim().toLowerCase();
  $: catalogFreeCount = openrouterModels.filter((model) => (
    model.id !== RANDOM_MODEL && model.is_free
  )).length;
  $: catalogPaidCount = openrouterModels.filter((model) => !model.is_free).length;
  $: freeModels = visibleModels(
    true,
    openrouterModels,
    modelKind,
    modelQuery,
    modelSort,
  );
  $: paidModels = visibleModels(
    false,
    openrouterModels,
    modelKind,
    modelQuery,
    modelSort,
  );
  $: selectedOpenrouterModel = openrouterModels.find((model) => model.id === openrouterModel) || null;
  $: selectedModelOutsideFilter = Boolean(
    selectedOpenrouterModel
    && selectedOpenrouterModel.id !== RANDOM_MODEL
    && ![...freeModels, ...paidModels].some((model) => model.id === selectedOpenrouterModel.id)
  );
  $: selectedModelIsPaid = selectedOpenrouterModel
    ? !selectedOpenrouterModel.is_free
    : openrouterModelChoice === CUSTOM_MODEL
      && openrouterModel !== RANDOM_MODEL
      && !openrouterModel.endsWith(':free');

  $: openrouterModelOptions = [
    { value: RANDOM_MODEL, label: $t('openrouter.randomModel') },
    ...(selectedModelOutsideFilter
      ? [{ label: $t('settings.outsideFilter'), options: [{ value: selectedOpenrouterModel.id, label: modelLabel(selectedOpenrouterModel, $t) }] }]
      : []),
    ...(freeModels.length
      ? [{ label: $t('settings.freeModels'), options: freeModels.map((model) => ({ value: model.id, label: modelLabel(model, $t) })) }]
      : []),
    ...(paidModels.length
      ? [{ label: $t('settings.paidModels'), options: paidModels.map((model) => ({ value: model.id, label: modelLabel(model, $t) })) }]
      : []),
    { value: CUSTOM_MODEL, label: $t('settings.customModelId') },
  ];
  // ---- Custom API profiles ---------------------------------------------
  $: customProfiles = $settings.custom_api_profiles || [];
  $: customProfile = customProfiles.find((profile) => profile.id === customProfileId) || null;
  $: customProviderActive = $settings.analysis_provider === 'custom';
  // The provider pill names the Custom API profile that serves summary and
  // Q&A: endpoint, model, and key all live per profile, so "Active" alone
  // left the user guessing which service the next run would call.
  $: activeCustomProfileName = String(
    (customProfiles.find((profile) => profile.active) || {}).name || '',
  ).trim();
  // "Save" stays enabled while the form differs from the stored profile: the
  // owner's invariant is that a configuration can always be saved — a key can
  // be rotated, a URL corrected — even while this provider is the active one.
  $: customDirty = !customProfile
    || customProfileName.trim() !== customProfile.name
    || customApiBaseUrl.trim().replace(/\/$/, '') !== customProfile.base_url
    || customApiModel.trim() !== customProfile.model
    || Boolean(customApiKey.trim());
  // Which profile serves requests is the active profile, so the provider flag
  // alone must not read as "active": a draft profile still missing its base
  // URL or model leaves the button actionable ("Save and use") and the hint
  // below explains what is missing, instead of claiming a state in which
  // summary/Q&A would fail.
  $: customIncomplete = !(customApiBaseUrl.trim() && customApiModel.trim());
  $: customSaveDisabled = customSaving
    || (customProviderActive && !customDirty && !customIncomplete);
  $: customStoredKey = (credentials.customProfiles || {})[customProfileId] || '';
  $: customModelChoice = customModels.some((model) => model.id === customApiModel)
    ? customApiModel
    : CUSTOM_MODEL;
  $: customModelOptions = [
    ...customModels.map((model) => ({
      value: model.id,
      label: model.name === model.id ? model.id : `${model.name} — ${model.id}`,
    })),
    { value: CUSTOM_MODEL, label: $t('settings.customModelId') },
  ];
  $: groqModelOptions = groqModels.map((model) => ({
    value: model.id,
    label: `${model.name || model.id} · ${Math.round(Number(model.context_length || 0) / 1000)}K`,
  }));
  $: selectedGroqModel = groqModels.find((model) => model.id === groqAnalysisModel) || null;
  $: cerebrasModelOptions = cerebrasModels.map((model) => ({
    value: model.id,
    label: `${model.name || model.id} · ${Math.round(Number(model.context_length || 0) / 1000)}K`,
  }));
  $: selectedCerebrasModel = cerebrasModels.find((model) => model.id === cerebrasModel) || null;
  $: cerebrasEffortOptions = [
    { value: 'low', label: $t('settings.cerebrasEffortLow') },
    { value: 'medium', label: $t('settings.cerebrasEffortMedium') },
    { value: 'high', label: $t('settings.cerebrasEffortHigh') },
  ];

  // Header pill text for the active provider. Custom API names the profile
  // that serves summary and Q&A — endpoint, model, and key all live per
  // profile, so "Active" alone named no service; every other provider keeps
  // the plain label. Declared as a reactive string, not a helper function:
  // Svelte re-runs a markup expression when the identifiers it names change,
  // and a function call would pin the label to its first render.
  $: customPillLabel = activeCustomProfileName
    ? $t('settings.activeProfile', { name: activeCustomProfileName })
    : $t('settings.activeProvider');

  // Deleting a profile's stored key invalidates the catalogue that was loaded
  // with it; keep that clear, per profile, now that the list lives here.
  let lastCustomKey = customStoredKey;
  $: if (customStoredKey !== lastCustomKey) {
    lastCustomKey = customStoredKey;
    if (!customStoredKey) {
      customModels = [];
      customModelsLoaded = false;
    }
  }

  // The dialog used to initialise these while it loaded the credentials; the
  // component mounts whenever the dialog opens and whenever the user returns
  // to this section, which is when the catalogues were previously refreshed.
  onMount(() => {
    openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
    groqAnalysisModel = $settings.groq_analysis_model || '';
    cerebrasModel = $settings.cerebras_model || '';
    cerebrasReasoningEffort = $settings.cerebras_reasoning_effort || 'medium';
    loadCustomProfile(
      customProfiles.find((profile) => profile.active) || customProfiles[0] || null,
    );
    modelSearch = '';
    modelKind = 'all';
    modelSort = 'name';
    syncOpenrouterModelChoice();
    loadOpenrouterModels(false);
    loadGroqModels();
    loadCerebrasModels();
  });

  // ``profile`` null = compose a new one (the store's active projection
  // prefills the URL, so a legacy single-slot install starts from its values).
  function loadCustomProfile(profile) {
    customProfileId = profile ? profile.id : '';
    customProfileName = profile ? profile.name : '';
    customApiBaseUrl = profile ? profile.base_url : ($settings.custom_api_base_url || '');
    customApiModel = profile ? profile.model : ($settings.custom_api_model || '');
    customApiKey = '';
    showCustomApiKey = false;
    customModels = [];
    customModelsLoaded = false;
    customError = '';
    customFieldError = '';
  }

  // Refresh the store from any profile mutation payload (list/save/select/
  // delete all carry the full list plus the active profile's projection).
  function applyProfilesPayload(r) {
    settings.update((s) => ({
      ...s,
      custom_api_profiles: Array.isArray(r.profiles) ? r.profiles : s.custom_api_profiles,
      custom_api_active_id: typeof r.active_id === 'string' ? r.active_id : s.custom_api_active_id,
      custom_api_base_url: 'active' in r ? (r.active?.base_url || '') : s.custom_api_base_url,
      custom_api_model: 'active' in r ? (r.active?.model || '') : s.custom_api_model,
      analysis_provider: r.provider || s.analysis_provider,
    }));
  }

  function customCallFailed(r) {
    return r?.error ? $msg(r.error) : $t('settings.customApiSaveError');
  }

  // "Specify ID manually…" keeps whatever was typed; picking a catalogue entry
  // fills the model field with it.
  function chooseCustomModel(modelId) {
    if (modelId === CUSTOM_MODEL) return;
    customApiModel = modelId;
  }

  async function selectCustomProfile(id) {
    if (id === customProfileId) return;
    const r = await call('select_custom_profile', id);
    if (!r?.ok) {
      showToast(customCallFailed(r), 'error');
      return;
    }
    applyProfilesPayload(r);
    loadCustomProfile((r.profiles || []).find((profile) => profile.id === id) || null);
  }

  async function deleteCustomProfile() {
    const profile = customProfile;
    if (!profile) return;
    const confirmed = await confirmDialog({
      title: $t('settings.customProfileDelete'),
      message: $t('settings.customProfileDeleteBody', { name: profile.name }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
    });
    if (!confirmed) return;
    const r = await call('delete_custom_profile', profile.id);
    if (!r?.ok) {
      showToast(customCallFailed(r), 'error');
      return;
    }
    applyProfilesPayload(r);
    // The backend promotes the next profile; the panel follows it.
    loadCustomProfile(
      (r.profiles || []).find((item) => item.active) || (r.profiles || [])[0] || null,
    );
    dispatch('credentialsChanged');
  }

  async function deleteCustomProfileKey() {
    const profile = customProfile;
    if (!profile || !customStoredKey) return;
    const r = await call('delete_custom_profile_key', profile.id);
    if (!r?.ok) {
      showToast(customCallFailed(r), 'error');
      return;
    }
    applyProfilesPayload(r);
    customApiKey = '';
    showCustomApiKey = false;
    dispatch('credentialsChanged');
    showToast($t('settings.keyDeleted'), 'info');
  }

  function revealCustomApiKey() {
    showCustomApiKey = !showCustomApiKey;
    // Revealing fills the field from the stored key so the next Load/Save uses
    // it, exactly like the keys section's reveal buttons.
    if (showCustomApiKey && !customApiKey && customStoredKey) {
      customApiKey = customStoredKey;
    }
  }

  async function loadCustomModels(forceRefresh) {
    if (customModelsLoading) return;
    customModelsLoading = true;
    customError = '';
    const r = await call(
      'list_custom_models',
      customApiBaseUrl,
      customApiKey,
      forceRefresh,
    );
    customModelsLoading = false;
    if (!r?.ok) {
      customModelsLoaded = false;
      customError = r?.error ? $msg(r.error) : $t('settings.customApiModelsError');
      return;
    }
    customApiBaseUrl = r.base_url;
    customModels = Array.isArray(r.models) ? r.models : [];
    customModelsLoaded = true;
    // A hand-typed model ID is a valid configuration, so the catalogue only
    // fills an empty field instead of overwriting what the user wrote.
    if (!customApiModel.trim()) {
      customApiModel = customModels[0]?.id || '';
    }
  }

  // The one save path for Custom API: persist the profile WITHOUT requiring a
  // live server (validation names the offending field instead of just
  // disabling the button), then activate the provider when the profile has
  // both a base URL and a model — "save now, pick a model later" stays valid.
  async function saveCustomProfile() {
    if (customSaving) return;
    customSaving = true;
    customError = '';
    customFieldError = '';
    const r = await call(
      'save_custom_profile',
      customProfileId,
      customProfileName,
      customApiBaseUrl,
      customApiModel,
      customApiKey,
    );
    customSaving = false;
    if (!r?.ok) {
      customFieldError = r?.field || '';
      customError = customCallFailed(r);
      return;
    }
    customApiKey = '';
    showCustomApiKey = false;
    const profile = r.profile || null;
    if (profile) {
      customProfileId = profile.id;
      customProfileName = profile.name;
      customApiBaseUrl = profile.base_url;
      customApiModel = profile.model;
    }
    applyProfilesPayload(r);
    // The stored keys changed too (a saved or moved profile key).
    dispatch('credentialsChanged');
    showToast(
      r.activated
        ? $t('settings.providerSelected', { provider: PROVIDER_LABELS.custom })
        : $t('settings.customApiSaved'),
      'ok',
    );
  }

  async function useOpenrouter() {
    // "Save and use" keeps every provider-owned choice: the current model
    // selection is saved even when it was typed by hand.
    if (!(await saveOpenrouterModel(false))) return;
    const r = await call('set_analysis_provider', 'openrouter');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({ ...s, analysis_provider: 'openrouter' }));
    showToast($t('settings.providerSelected', { provider: PROVIDER_LABELS.openrouter }), 'ok');
  }

  async function loadGroqModels() {
    if (groqModelsLoading) return;
    groqModelsLoading = true;
    groqError = '';
    const r = await call('list_groq_analysis_models');
    groqModelsLoading = false;
    groqModels = Array.isArray(r?.models) ? r.models : [];
    groqModelsLoaded = Boolean(r?.ok) && groqModels.length > 0;
    groqError = r?.ok
      ? ''
      : (r?.error ? $msg(r.error) : $t('settings.catalogError'));
    if (!groqModels.some((model) => model.id === groqAnalysisModel)) {
      groqAnalysisModel = groqModels[0]?.id || groqAnalysisModel;
    }
  }

  // The model pick persists as soon as it is chosen, so the provider's save
  // button is purely "activate this provider" — the same contract on all four
  // panels (and the reason the button disables while it is already active).
  async function persistGroqModel(model) {
    const r = await call('set_groq_analysis_model', model);
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return false;
    }
    settings.update((s) => ({ ...s, groq_analysis_model: model }));
    return true;
  }

  async function useGroq() {
    if (!(await persistGroqModel(groqAnalysisModel))) return;
    const r = await call('set_analysis_provider', 'groq');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({ ...s, analysis_provider: 'groq' }));
    showToast($t('settings.providerSelected', { provider: PROVIDER_LABELS.groq }), 'ok');
  }

  async function loadCerebrasModels() {
    if (cerebrasModelsLoading) return;
    cerebrasModelsLoading = true;
    cerebrasError = '';
    const r = await call('list_cerebras_analysis_models');
    cerebrasModelsLoading = false;
    cerebrasModels = Array.isArray(r?.models) ? r.models : [];
    cerebrasModelsLoaded = Boolean(r?.ok) && cerebrasModels.length > 0;
    cerebrasError = r?.ok
      ? ''
      : (r?.error ? $msg(r.error) : $t('settings.catalogError'));
    if (!cerebrasModels.some((model) => model.id === cerebrasModel)) {
      cerebrasModel = cerebrasModels[0]?.id || cerebrasModel;
    }
  }

  async function persistCerebrasModel(model) {
    const r = await call('set_cerebras_analysis_model', model);
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return false;
    }
    settings.update((s) => ({ ...s, cerebras_model: model }));
    return true;
  }

  async function persistCerebrasEffort(effort) {
    const r = await call('set_cerebras_reasoning_effort', effort);
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return false;
    }
    settings.update((s) => ({ ...s, cerebras_reasoning_effort: effort }));
    return true;
  }

  async function useCerebras() {
    if (!(await persistCerebrasModel(cerebrasModel))) return;
    if (!(await persistCerebrasEffort(cerebrasReasoningEffort))) return;
    const r = await call('set_analysis_provider', 'cerebras');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({ ...s, analysis_provider: 'cerebras' }));
    showToast($t('settings.providerSelected', { provider: PROVIDER_LABELS.cerebras }), 'ok');
  }

  function syncOpenrouterModelChoice() {
    openrouterModelChoice = openrouterModels.some((model) => model.id === openrouterModel)
      ? openrouterModel
      : CUSTOM_MODEL;
  }

  function modelMatches(model, query) {
    if (!query) return true;
    return `${model.name || ''} ${model.id}`.toLowerCase().includes(query);
  }

  function compareModels(left, right, sortMode) {
    const byName = () => (left.name || left.id).localeCompare(
      right.name || right.id,
      ['ru', 'en'],
      { sensitivity: 'base' },
    );
    if (sortMode === 'context') {
      return Number(right.context_length || 0) - Number(left.context_length || 0)
        || byName();
    }
    if (sortMode === 'price') {
      const leftPrice = Number(left.prompt_price || 0) + Number(left.completion_price || 0);
      const rightPrice = Number(right.prompt_price || 0) + Number(right.completion_price || 0);
      return leftPrice - rightPrice || byName();
    }
    if (sortMode === 'reliability') {
      return Number(Boolean(right.supports_structured_output))
        - Number(Boolean(left.supports_structured_output))
        || Number(right.context_length || 0) - Number(left.context_length || 0)
        || byName();
    }
    return byName();
  }

  function visibleModels(isFree, models, kind, query, sortMode) {
    return models
      .filter((model) => model.id !== RANDOM_MODEL && Boolean(model.is_free) === isFree)
      .filter(() => kind === 'all' || (kind === 'free') === isFree)
      .filter((model) => modelMatches(model, query))
      .sort((left, right) => compareModels(left, right, sortMode));
  }

  function formatPrice(value) {
    const price = Number(value || 0);
    const digits = price >= 1 ? 2 : price >= 0.01 ? 3 : 4;
    return price.toFixed(digits).replace(/0+$/, '').replace(/\.$/, '') || '0';
  }

  function modelLabel(model, translate) {
    if (model.id === RANDOM_MODEL) return translate('openrouter.randomModel');
    const context = Number(model.context_length || 0);
    const contextLabel = context ? ` · ${Math.round(context / 1000)}K` : '';
    const priceLabel = model.is_free
      ? ` · ${translate('settings.free')}`
      : ` · $${formatPrice(model.prompt_price)}/$${formatPrice(model.completion_price)}`;
    return `${model.name || model.id}${contextLabel}${priceLabel}`;
  }

  function paidModelMessage(model) {
    if (model) {
      const priceIn = `$${formatPrice(model.prompt_price)}`;
      const priceOut = `$${formatPrice(model.completion_price)}`;
      return $t('settings.confirmPaidBody', { priceIn, priceOut });
    }
    return $t('settings.checkActualPrice');
  }

  async function confirmPaidModel(modelId) {
    const model = openrouterModels.find((item) => item.id === modelId) || null;
    const isPaid = model
      ? !model.is_free
      : modelId !== RANDOM_MODEL && !modelId.endsWith(':free');
    if (!isPaid) return true;
    return confirmDialog({
      title: $t('settings.confirmPaidTitle'),
      message: paidModelMessage(model),
      confirmLabel: $t('dialog.continue'),
      cancelLabel: $t('dialog.cancel'),
    });
  }

  async function loadOpenrouterModels(forceRefresh) {
    if (modelListLoading) return;
    modelListLoading = true;
    modelListError = '';
    const r = await call('list_openrouter_models', forceRefresh);
    modelListLoading = false;
    openrouterModels = Array.isArray(r?.models) ? r.models : [];
    modelListError = r?.ok
      ? ''
      : (r?.error ? $msg(r.error) : $t('settings.catalogError'));
    syncOpenrouterModelChoice();
  }

  async function chooseOpenrouterModel() {
    if (openrouterModelChoice === CUSTOM_MODEL) return;
    openrouterModel = openrouterModelChoice;
    await saveOpenrouterModel(true);
  }

  async function saveOpenrouterModel(requirePaidConfirmation = false) {
    openrouterModel = openrouterModel.trim();
    if (requirePaidConfirmation && !(await confirmPaidModel(openrouterModel))) {
      openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
      syncOpenrouterModelChoice();
      return false;
    }
    const r = await call('set_openrouter_model', openrouterModel);
    if (!r.ok) {
      openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
      syncOpenrouterModelChoice();
      showToast(r.error, 'error');
      return false;
    }
    openrouterModel = r.model;
    syncOpenrouterModelChoice();
    settings.update((s) => ({ ...s, openrouter_model: r.model }));
    return true;
  }

  async function setOpenrouterDataCollection(event) {
    const enabled = event.currentTarget.checked;
    if (enabled) {
      const confirmed = await confirmDialog({
        title: $t('dialog.titleDataTraining'),
        message: $t('settings.confirmDataTraining'),
        confirmLabel: $t('dialog.allow'),
        cancelLabel: $t('dialog.cancel'),
      });
      if (!confirmed) {
        event.currentTarget.checked = false;
        return;
      }
    }
    const r = await call('set_openrouter_data_collection', enabled);
    if (!r.ok) {
      event.currentTarget.checked = !enabled;
      showToast(r.error, 'error');
      return;
    }
    settings.update((s) => ({
      ...s,
      openrouter_allow_data_collection: r.enabled,
    }));
    showToast(
      r.enabled
        ? $t('settings.privacyModeOn')
        : $t('settings.privacyModeOff'),
      r.enabled ? 'warn' : 'ok',
    );
  }
</script>

<div class="pref-group">
  <p class="tab-lead"><strong>{$t('settings.aiLeadTitle')}</strong> {$t('settings.aiLead')}</p>
  <div class="provider-list" aria-label={$t('settings.aiHelperTab')}>
  {#each providers as p (p.key)}
    <div class="provider-item">
      <button
        class="provider-btn"
        class:open={activeProvider === p.key}
        aria-expanded={activeProvider === p.key}
        aria-controls={'provider-panel-' + p.key}
        on:click={() => toggleProvider(p.key)}
      >
        <span class="provider-label">{p.label}</span>
        {#if providerModel(p.key)}
          <span class="provider-model" title={providerModel(p.key)}>{providerModel(p.key)}</span>
        {/if}
        <span class="provider-trailing">
          {#if $settings.analysis_provider === p.key}
            <span
              class="status-pill ok active-provider"
              title={p.key === 'custom' ? customPillLabel : null}
            >{p.key === 'custom' ? customPillLabel : $t('settings.activeProvider')}</span>
          {:else}
            <span class="status-pill provider-state" class:quiet={providerState(p.key) !== 'ready'}>{$t(PROVIDER_STATE_KEYS[providerState(p.key)])}</span>
          {/if}
          <ChevronDown size={15} class="chev" aria-hidden="true" />
        </span>
      </button>
      <Expandable open={activeProvider === p.key}>
        <div class="provider-panel" id={'provider-panel-' + p.key}>
          {#if p.key === 'openrouter'}
<section>
  <div class="section-head">
    <div>
      <h3>{$t('settings.modelForSummary')}</h3>
      <p>{$t('settings.modelReceivesTranscript')}</p>
    </div>
  </div>

  {#if !credentials.openrouter}
    <div class="setup-banner">
      <div>
        <strong>{$t('settings.addOpenrouterFirst')}</strong>
        <span class="hint">{$t('settings.modelForSummary')}</span>
      </div>
      <button class="btn btn-primary" on:click={() => dispatch('goKeys')}>{$t('settings.apiKeys')}</button>
    </div>
  {/if}

  <div class="current-model">
    <div>
      <span class="eyebrow">{$t('settings.currentModel')}</span>
      <strong>{selectedOpenrouterModel?.id === RANDOM_MODEL
        ? $t('openrouter.randomModel')
        : selectedOpenrouterModel?.name || openrouterModel}</strong>
      {#if selectedOpenrouterModel && selectedOpenrouterModel.id !== RANDOM_MODEL}
        <small class="hint">{selectedOpenrouterModel.id}</small>
      {/if}
    </div>
    <span class="status-pill" class:ok={!selectedModelIsPaid} class:warn={selectedModelIsPaid}>
      {selectedModelIsPaid ? $t('settings.modelTypePaid') : $t('settings.modelTypeFree')}
    </span>
  </div>

  <div class="model-toolbar">
    <div class="seg-control" aria-label={$t('settings.aiModels')}>
      <button class:active={modelKind === 'all'} aria-pressed={modelKind === 'all'} on:click={() => modelKind = 'all'}>{$t('settings.all')}</button>
      <button class:active={modelKind === 'free'} aria-pressed={modelKind === 'free'} on:click={() => modelKind = 'free'}>{$t('settings.free')}</button>
      <button class:active={modelKind === 'paid'} aria-pressed={modelKind === 'paid'} on:click={() => modelKind = 'paid'}>{$t('settings.paid')}</button>
    </div>
    <label class="sort-control">
      <span class="eyebrow">{$t('settings.sortLabel')}</span>
      <Dropdown
        value={modelSort}
        options={[
          { value: 'name', label: $t('settings.sortName') },
          { value: 'reliability', label: $t('settings.sortReliability') },
          { value: 'context', label: $t('settings.sortContext') },
          { value: 'price', label: $t('settings.sortPrice') },
        ]}
        ariaLabel={$t('settings.sortLabel')}
        on:change={(e) => (modelSort = e.detail)}
      />
    </label>
  </div>

  <div class="search-row">
    <input
      id="openrouter-model-search"
      class="input model-search"
      bind:value={modelSearch}
      placeholder={$t('settings.searchPlaceholder')}
      aria-label={$t('settings.searchPlaceholder')}
    />
    <button
      class="btn btn-icon refresh"
      on:click={() => loadOpenrouterModels(true)}
      disabled={modelListLoading}
      aria-label={$t('settings.refreshModels')}
      title={$t('settings.refreshModels')}
    >
      <RefreshCw class={modelListLoading ? 'spin' : ''} size={16} />
    </button>
  </div>

  <label class="eyebrow field-label" for="openrouter-model">{$t('settings.selectModel')}</label>
  <div class="model-row">
    <Dropdown
      id="openrouter-model"
      ariaLabel={$t('settings.selectModel')}
      value={openrouterModelChoice}
      options={openrouterModelOptions}
      disabled={modelListLoading}
      on:change={(e) => { openrouterModelChoice = e.detail; chooseOpenrouterModel(); }}
    />
  </div>
  {#if openrouterModelChoice === CUSTOM_MODEL}
    <input
      class="input model-input"
      bind:value={openrouterModel}
      on:change={() => saveOpenrouterModel(true)}
      placeholder="provider/model"
      aria-label={$t('settings.modelId')}
    />
  {/if}

  {#if modelListError}
    <div class="hint model-error">{modelListError}</div>
  {:else}
    <div class="hint catalog-hint">
      <span class="status-pill">{catalogFreeCount} {$t('settings.free')}</span>
      <span class="status-pill">{catalogPaidCount} {$t('settings.paid')}</span>
      <span class="status-pill">{$t('settings.underFilter', { count: freeModels.length + paidModels.length })}</span>
    </div>
  {/if}

  {#if selectedModelIsPaid}
    <div class="notice warn">
      <strong>{$t('settings.paidModelWarning')}</strong>
      {#if selectedOpenrouterModel}
        <span>{$t('settings.paidModelNotice', {
          priceIn: `$${formatPrice(selectedOpenrouterModel.prompt_price)}`,
          priceOut: `$${formatPrice(selectedOpenrouterModel.completion_price)}`,
        })}</span>
      {:else}
        <span>{$t('settings.checkActualPrice')}</span>
      {/if}
    </div>
  {/if}
  {#if (selectedOpenrouterModel && !selectedOpenrouterModel.supports_structured_output) || (!selectedOpenrouterModel && openrouterModelChoice === CUSTOM_MODEL)}
    <div class="notice">
      <strong>{$t('settings.compatMode')}</strong>
      <span>{$t('settings.strictJsonNote')}</span>
    </div>
  {/if}

  <div class="privacy-card panel">
    <div>
      <strong>{$t('settings.privacyTitle')}</strong>
      <span class="hint">
        {$settings.openrouter_allow_data_collection
          ? $t('settings.privacyAllowed')
          : $t('settings.privacyDenied')}
      </span>
    </div>
    <label class="check-row checkbox privacy-consent">
      <input
        type="checkbox"
        checked={$settings.openrouter_allow_data_collection}
        on:change={setOpenrouterDataCollection}
      />
      {$t('settings.allowStorageTraining')}
    </label>
    <button class="btn-link privacy-link" on:click={() => call('open_openrouter_privacy')}>
      {$t('settings.privacyLink')}
    </button>
  </div>
  <div class="actions">
    <button
      class="btn btn-primary save"
      disabled={$settings.analysis_provider === 'openrouter'}
      on:click={useOpenrouter}
    >
      <Check size={16} />
      {$settings.analysis_provider === 'openrouter'
        ? $t('settings.providerActive')
        : $t('settings.saveAndUse')}
    </button>
  </div>
</section>
          {:else if p.key === 'groq'}
<section>
  <div class="section-head">
    <div>
      <h3>Groq</h3>
      <p>{$t('settings.groqAnalysisDesc')}</p>
    </div>
  </div>

  {#if !credentials.groq}
    <div class="setup-banner">
      <div>
        <strong>{$t('settings.groqKeyNeededTitle')}</strong>
        <span class="hint">{$t('settings.groqKeyNeededDesc')}</span>
      </div>
      <button class="btn btn-primary" on:click={() => dispatch('goKeys')}>{$t('settings.apiKeys')}</button>
    </div>
  {:else}
    <span class="hint">{$t('settings.groqKeyShared')}</span>
  {/if}

  <label class="eyebrow field-label" for="groq-analysis-model">{$t('settings.selectModel')}</label>
  <div class="model-row">
    <Dropdown
      id="groq-analysis-model"
      value={groqAnalysisModel}
      options={groqModelOptions}
      disabled={groqModelsLoading || !groqModelsLoaded}
      ariaLabel={$t('settings.selectModel')}
      on:change={(e) => { groqAnalysisModel = e.detail; persistGroqModel(e.detail); }}
    />
  </div>
  {#if groqError}<div class="hint model-error">{groqError}</div>{/if}
  {#if selectedGroqModel?.strict_tpm}
    <div class="notice warn">
      <strong>{$t('settings.groqStrictLimitTitle')}</strong>
      <span>{$t('settings.groqStrictLimit')}</span>
    </div>
  {/if}

  <div class="actions">
    <button
      class="btn btn-primary save"
      on:click={useGroq}
      disabled={groqModelsLoading || !groqModelsLoaded || !groqAnalysisModel
        || $settings.analysis_provider === 'groq'}
    >
      <Check size={16} />
      {$settings.analysis_provider === 'groq'
        ? $t('settings.providerActive')
        : $t('settings.saveAndUse')}
    </button>
  </div>
</section>
          {:else if p.key === 'cerebras'}
<section>
  <div class="section-head">
    <div>
      <h3>Cerebras</h3>
      <p>{$t('settings.cerebrasDesc')}</p>
    </div>
  </div>

  {#if !credentials.cerebras}
    <div class="setup-banner">
      <div>
        <strong>{$t('settings.cerebrasKeyNeededTitle')}</strong>
        <span class="hint">{$t('settings.cerebrasKeyNeededDesc')}</span>
      </div>
      <button class="btn btn-primary" on:click={() => dispatch('goKeys')}>{$t('settings.apiKeys')}</button>
    </div>
  {/if}

  <label class="eyebrow field-label" for="cerebras-analysis-model">{$t('settings.selectModel')}</label>
  <div class="model-row">
    <Dropdown
      id="cerebras-analysis-model"
      value={cerebrasModel}
      options={cerebrasModelOptions}
      disabled={cerebrasModelsLoading || !cerebrasModelsLoaded}
      ariaLabel={$t('settings.selectModel')}
      on:change={(e) => { cerebrasModel = e.detail; persistCerebrasModel(e.detail); }}
    />
  </div>
  {#if cerebrasError}<div class="hint model-error">{cerebrasError}</div>{/if}
  {#if selectedCerebrasModel?.strict_tpm}
    <div class="notice warn">
      <strong>{$t('settings.cerebrasStrictLimitTitle')}</strong>
      <span>{$t('settings.cerebrasStrictLimit')}</span>
    </div>
  {/if}

  <label class="eyebrow field-label" for="cerebras-reasoning-effort">{$t('settings.cerebrasReasoning')}</label>
  <div class="model-row">
    <Dropdown
      id="cerebras-reasoning-effort"
      value={cerebrasReasoningEffort}
      options={cerebrasEffortOptions}
      ariaLabel={$t('settings.cerebrasReasoning')}
      on:change={(e) => { cerebrasReasoningEffort = e.detail; persistCerebrasEffort(e.detail); }}
    />
  </div>
  {#if selectedCerebrasModel && selectedCerebrasModel.reasoning_off === false}
    <span class="hint">{$t('settings.cerebrasReasoningOffUnsupported')}</span>
  {:else}
    <span class="hint">{$t('settings.cerebrasReasoningHint')}</span>
  {/if}

  <div class="actions">
    <button
      class="btn btn-primary save"
      on:click={useCerebras}
      disabled={cerebrasModelsLoading || !cerebrasModelsLoaded || !cerebrasModel
        || $settings.analysis_provider === 'cerebras'}
    >
      <Check size={16} />
      {$settings.analysis_provider === 'cerebras'
        ? $t('settings.providerActive')
        : $t('settings.saveAndUse')}
    </button>
  </div>
</section>
          {:else if p.key === 'custom'}
<section>
  <div class="section-head">
    <div>
      <h3>Custom API</h3>
      <p>{$t('settings.customApiDesc')}</p>
    </div>
  </div>

  <div class="notice">
    <strong>{$t('settings.customApiPrivacyTitle')}</strong>
    <span>{$t('settings.customApiPrivacyDesc')}</span>
  </div>

  <span class="eyebrow field-label">{$t('settings.customProfiles')}</span>
  <div class="profile-row" role="group" aria-label={$t('settings.customProfiles')}>
    {#each customProfiles as profile (profile.id)}
      <button
        class="profile-chip"
        class:active={profile.id === customProfileId}
        aria-pressed={profile.id === customProfileId}
        title={profile.base_url || $t('settings.customProfileIncomplete')}
        on:click={() => selectCustomProfile(profile.id)}
      >
        {profile.name}
        {#if profile.has_key}<span class="profile-key-dot" aria-hidden="true">•</span>{/if}
      </button>
    {/each}
    <button class="profile-chip add" on:click={() => loadCustomProfile(null)}>
      + {$t('settings.customProfileAdd')}
    </button>
  </div>

  <label class="eyebrow field-label" for="custom-profile-name-input">{$t('settings.customProfileName')}</label>
  <input
    id="custom-profile-name-input"
    class="input model-input"
    class:field-error={customFieldError === 'name'}
    aria-invalid={customFieldError === 'name' || undefined}
    aria-describedby={customError ? 'custom-profile-error' : undefined}
    bind:value={customProfileName}
    on:input={() => (customFieldError = '')}
    placeholder={$t('settings.customProfileNamePlaceholder')}
  />

  <label class="eyebrow field-label" for="custom-api-url">{$t('settings.customApiBaseUrl')}</label>
  <input
    id="custom-api-url"
    class="input model-input"
    class:field-error={customFieldError === 'base_url'}
    aria-invalid={customFieldError === 'base_url' || undefined}
    aria-describedby={customError ? 'custom-profile-error' : undefined}
    bind:value={customApiBaseUrl}
    on:input={() => { customModelsLoaded = false; customError = ''; customFieldError = ''; }}
    placeholder="http://127.0.0.1:11434/v1"
  />
  <span class="hint">{$t('settings.customApiBaseUrlHint')}</span>

  <label class="eyebrow field-label" for="custom-api-key">{$t('settings.customApiKey')}</label>
  <div class="row">
    <input
      id="custom-api-key"
      class="input"
      type={showCustomApiKey ? 'text' : 'password'}
      aria-invalid={customFieldError === 'key' || undefined}
      aria-describedby={customError ? 'custom-profile-error' : undefined}
      bind:value={customApiKey}
      on:input={() => (customError = '')}
      placeholder={customStoredKey ? mask(customStoredKey) : $t('settings.customApiKeyOptional')}
    />
    <button class="btn btn-icon reveal" on:click={revealCustomApiKey} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
      {#if showCustomApiKey}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
    </button>
    <button
      class="btn btn-icon danger"
      on:click={deleteCustomProfileKey}
      disabled={!customStoredKey}
      aria-label={$t('settings.deleteApiKey')}
      title={$t('settings.deleteApiKey')}
    ><Trash2 size={16} /></button>
  </div>

  <div class="actions custom-model-actions">
    <button
      class="btn btn-ghost check"
      on:click={() => loadCustomModels(true)}
      disabled={customModelsLoading || !customApiBaseUrl.trim()}
    >
      <RefreshCw class={customModelsLoading ? 'spin' : ''} size={16} />
      {customModelsLoading ? $t('settings.loadingModels') : $t('settings.loadModels')}
    </button>
    {#if customProfile}
      <button class="btn btn-icon danger delete-profile" on:click={deleteCustomProfile} aria-label={$t('settings.customProfileDelete')} title={$t('settings.customProfileDelete')}>
        <Trash2 size={16} />
      </button>
    {/if}
  </div>

  <span class="eyebrow field-label">{$t('settings.selectModel')}</span>
  {#if customModelsLoaded}
    <div class="model-row">
      <Dropdown
        id="custom-api-model"
        value={customModelChoice}
        options={customModelOptions}
        disabled={customModelsLoading}
        ariaLabel={$t('settings.selectModel')}
        on:change={(e) => chooseCustomModel(e.detail)}
      />
    </div>
  {/if}
  {#if !customModelsLoaded || customModelChoice === CUSTOM_MODEL}
    <input
      id="custom-api-model-input"
      class="input model-input"
      class:field-error={customFieldError === 'model'}
      aria-invalid={customFieldError === 'model' || undefined}
      aria-describedby={customError ? 'custom-profile-error' : undefined}
      bind:value={customApiModel}
      on:input={() => (customError = '')}
      placeholder={$t('settings.customApiModelPlaceholder')}
      aria-label={$t('settings.selectModel')}
    />
  {/if}
  {#if customIncomplete}
    <span class="hint">{$t('settings.customProfileIncomplete')}</span>
  {/if}

  {#if customError}<div class="hint model-error" id="custom-profile-error" role="alert">{customError}</div>{/if}

  <div class="notice">
    <strong>{$t('settings.customApiCompatibilityTitle')}</strong>
    <span>{$t('settings.customApiCompatibilityDesc')}</span>
  </div>

  <div class="actions">
    <button
      class="btn btn-primary save"
      on:click={saveCustomProfile}
      disabled={customSaveDisabled}
    >
      {#if customSaving}<Loader class="spin" size={16} />{:else}<Save size={16} />{/if}
      {customSaveDisabled
        ? $t('settings.providerActive')
        : customSaving
          ? $t('settings.saving')
          : $t('settings.saveAndUse')}
    </button>
  </div>
</section>
          {:else}
            <section class="coming-soon panel">
              <p>{$t('settings.providerSoon')}</p>
            </section>
          {/if}
        </div>
      </Expandable>
    </div>
  {/each}
  </div>
</div>

<style>
  .pref-group { display: flex; flex-direction: column; gap: 10px; }
  section { display: flex; flex-direction: column; gap: 13px; max-width: 540px; }
  .section-head { display: flex; justify-content: space-between; align-items: flex-start; }
  .section-head h3 { margin: 0; font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .section-head p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  label { font-size: var(--font-size-control); color: var(--text-dim); }
  /* Key/profile icons keep only their dim rest tone and hover shade; the
     danger tone and the disabled weight come from theme.css (.btn-icon.danger,
     the shared .btn disabled state). */
  .btn-icon.refresh, .btn-icon.reveal { color: var(--text-dim); }
  .btn-icon.refresh:hover:not(:disabled), .btn-icon.reveal:hover:not(:disabled) { color: var(--text); background: var(--hover-strong); }
  .provider-list { display: flex; flex-direction: column; gap: 8px; }
  .provider-item { display: flex; flex-direction: column; }
  .provider-btn {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    width: 100%; padding: 10px 14px; border-radius: var(--radius-sm); text-align: left;
    color: var(--text-dim); background: var(--bg-elev-2);
    border: 1px solid var(--border); font-size: var(--font-size-control);
    cursor: pointer;
    transition: background var(--dur-fast) ease, color var(--dur-fast) ease, border-color var(--dur-fast) ease;
  }
  .provider-btn:hover { color: var(--text); border-color: var(--accent); }
  .provider-btn.open { color: var(--on-accent); background: var(--accent); border-color: var(--accent); }
  .provider-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .provider-trailing { display: inline-flex; align-items: center; gap: 8px; flex: 0 0 auto; }
  .provider-label { flex: 0 0 auto; min-width: 9ch; font-weight: var(--font-weight-semibold); color: var(--text); }
  .provider-btn.open .provider-label { color: var(--on-accent); }
  /* The chosen model sits right of the provider name, dim and mono, and
     gives way first when the row is narrow. */
  .provider-model {
    flex: 1 1 auto; min-width: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-family: var(--font-mono); font-size: var(--font-size-caption); color: var(--text-dim);
  }
  .provider-btn.open .provider-model { color: color-mix(in srgb, var(--on-accent) 75%, transparent); }
  .provider-state.quiet { background: none; border: 1px dashed var(--border); color: var(--text-dim); }
  .provider-btn.open .provider-state { color: var(--on-accent); border-color: color-mix(in srgb, var(--on-accent) 40%, transparent); }
  .tab-lead {
    margin: 0 0 4px;
    color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.45;
  }
  .tab-lead strong { color: var(--text); font-weight: var(--font-weight-semibold); }
  /* The chevron is a lucide component, so the class lands on the child's own
     root element carrying the child's scope class. Svelte prunes every
     selector it cannot match against the component's own markup, so a plain
     `.chev` rule was dropped from the bundle and the icon never rotated.
     Reaching it through :global keeps the scoped button as the ancestor. */
  .provider-btn :global(svg.chev) {
    flex: 0 0 auto; color: var(--text-dim);
    transition: transform var(--dur-fast) ease, color var(--dur-fast) ease;
  }
  .provider-btn:hover :global(svg.chev) { color: var(--text); }
  .provider-btn.open :global(svg.chev) { color: var(--on-accent); transform: rotate(180deg); }
  .provider-btn.open .active-provider { color: var(--on-accent); background: color-mix(in srgb, var(--accent-active) 40%, transparent); }
  /* A profile name can be long, and the pill shares the row with the provider
     label: cap it and keep the full text in the title attribute. */
  .active-provider { max-width: 22ch; overflow: hidden; text-overflow: ellipsis; }
  .provider-panel {
    margin: 8px 0 4px; padding-left: 14px; border-left: 2px solid var(--border);
  }
  .coming-soon {
    padding: 14px 16px; border-style: dashed; color: var(--text-dim);
    font-size: var(--font-size-body); line-height: 1.5;
  }
  .setup-banner {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    padding: 11px 12px; border: 1px solid rgba(var(--accent-rgb), 0.34);
    border-radius: var(--radius-md); background: rgba(var(--accent-rgb), 0.09);
  }
  .setup-banner div { display: flex; flex-direction: column; gap: 2px; }
  .setup-banner strong { font-size: var(--font-size-body); }
  .current-model {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 11px 12px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .current-model > div { display: flex; flex-direction: column; min-width: 0; }
  .current-model strong { margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-body); }
  .current-model small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .model-toolbar { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; }
  .sort-control { display: flex; flex-direction: column; gap: 3px; min-width: 150px; }
  .search-row, .model-row, .row { display: flex; gap: 7px; align-items: center; }
  .search-row input, .row input { flex: 1; }
  .model-row :global(.dropdown) { flex: 1; min-width: 0; }
  .search-row .refresh { flex: 0 0 36px; height: 36px; border: 1px solid var(--border); background: var(--bg-elev-2); }
  .field-label { margin-bottom: -8px; }
  .model-input { width: 100%; }
  /* Validation names the field instead of just disabling the save button: the
     offending input gets the theme's danger border. */
  .input.field-error { border-color: var(--danger-border); }
  .input.field-error:focus {
    border-color: var(--danger-border);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger-border) 22%, transparent);
  }
  .profile-row { display: flex; flex-wrap: wrap; gap: 6px; }
  .profile-chip {
    display: inline-flex; align-items: center; gap: 5px; max-width: 100%;
    padding: 5px 11px; border-radius: var(--radius-full); border: 1px solid var(--border);
    background: var(--bg-elev-2); color: var(--text-dim); cursor: pointer;
    font-size: var(--font-size-caption); overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap;
    transition: background var(--dur-fast) ease, color var(--dur-fast) ease, border-color var(--dur-fast) ease;
  }
  .profile-chip:hover { color: var(--text); border-color: var(--accent); }
  .profile-chip.active { color: var(--on-accent); background: var(--accent); border-color: var(--accent); }
  .profile-chip.add { border-style: dashed; }
  .profile-chip.add:hover { color: var(--text); }
  .profile-key-dot { color: var(--accent); font-size: 1.1em; line-height: 1; }
  .profile-chip.active .profile-key-dot { color: var(--on-accent); }
  .delete-profile { flex: 0 0 36px; height: 36px; border: 1px solid var(--border); background: var(--bg-elev-2); }
  .model-error { color: var(--warning-text); }
  .catalog-hint { display: flex; flex-wrap: wrap; gap: 6px; }
  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }
  .privacy-card { padding: 12px; }
  .privacy-card { display: grid; grid-template-columns: 1fr auto; gap: 9px 14px; align-items: center; }
  .privacy-card > div { display: flex; flex-direction: column; gap: 2px; }
  .privacy-card strong { font-size: var(--font-size-body); }
  .privacy-consent { justify-self: end; white-space: nowrap; }
  .privacy-link { grid-column: 1 / -1; justify-self: start; color: var(--info-text); }
  .row .btn-icon { flex: 0 0 34px; height: 34px; border: 1px solid var(--border); background: var(--bg-elev-2); }
  .actions { display: flex; gap: 8px; padding-top: 2px; }
  .custom-model-actions { padding-top: 0; }
  .save { padding: 8px 12px; }
  .check { padding: 8px 12px; }
  .save:disabled, .check:disabled { opacity: 0.55; cursor: default; }

  /* The dialog's narrow layout stacks the catalog toolbar; the rule travels
     with the markup it styles (SettingsDialog owns the 680px breakpoint). */
  @media (max-width: 680px) {
    .model-toolbar { align-items: stretch; flex-direction: column; }
  }
</style>
