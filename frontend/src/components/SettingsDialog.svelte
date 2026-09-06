<script>
  import { settingsOpen, settings, updateDialogOpen, updateStatus, modelsState, modelDownload, recState, transcriptionState, analysisState, questionState, desiredSettingsSection, glossaryTemplates, guideState } from '../lib/store.js';
  import { call, showToast, setUiLanguage as callSetUiLanguage, applyTheme, applyThemeStyle } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
import { copyText } from '../lib/clipboard.js';  import { t, msg, UI_LANGUAGES, applyLocale } from '../lib/i18n.svelte.js';
  import { mask, formatBytes } from '../lib/format.js';
  import VariantChipInput from './VariantChipInput.svelte';
  import Dialog from './Dialog.svelte';
  import Expandable from './Expandable.svelte';
  import TemplateManagerDialog from './TemplateManagerDialog.svelte';
  import { normalizeTemplateEntries } from '../lib/glossary.js';
  import { modelCapabilityReadiness } from '../lib/local-models.js';
  import { effectivePostStopChoice } from '../lib/transcription.js';
  import {
    AlertTriangle,
    Braces,
    Check,
    CheckCircle2,
    ChevronDown,
    Copy,
    Cpu,
    Eye,
    EyeOff,
    Layers3,
    Loader,
    Mail,
    MessageCircle,
    Plug2,
    RefreshCw,
    Save,
    Trash2,
    Unplug,
    X,
  } from 'lucide-svelte';

  const RANDOM_MODEL = 'openrouter/free';
  const CUSTOM_MODEL = '__custom__';
  const recordingFormats = [
    { key: 'opus', labelKey: 'settings.recordingFormatOpus' },
    { key: 'flac', labelKey: 'settings.recordingFormatFlac' },
    { key: 'wav', labelKey: 'settings.recordingFormatWav' },
  ];
  const recordingFormatDetailKeys = {
    opus: 'settings.recordingFormatOpusDesc',
    flac: 'settings.recordingFormatFlacDesc',
    wav: 'settings.recordingFormatWavDesc',
  };
  // Visual styles offered in the Appearance section. ``studio`` is the
  // current console look; ``indigo`` restores the pre-redesign palette.
  const themeStyles = [
    { key: 'studio', labelKey: 'settings.styleStudio', descKey: 'settings.styleStudioDesc' },
    { key: 'indigo', labelKey: 'settings.styleIndigo', descKey: 'settings.styleIndigoDesc' },
  ];

  let activeSection = 'models';
  // The dialog header shows the active section as a console path
  // (SETTINGS → MODELS) so you always know which bay you are in.
  const sectionLabels = {
    models: 'settings.models',
    ai: 'settings.aiModels',
    transcription: 'settings.transcription',
    appearance: 'settings.appearance',
    keys: 'settings.keys',
    assistants: 'settings.assistants',
    general: 'settings.general',
  };
  $: sectionLabel = $t(sectionLabels[activeSection] || 'settings.models');
  let activeProvider = null;
  let mcpClients = [];
  let mcpManualJson = '';
  let manualJsonOpen = false;
  let mcpJsonCopied = false;
  let mcpJsonCopiedTimer;
  let mcpBusy = ''; // client id while its connect/disconnect call is in flight

  async function refreshMcp() {
    const state = await call('get_mcp_state');
    mcpClients = state?.clients || [];
    mcpManualJson = state?.manual_json || '';
  }

  async function connectMcp(client) {
    mcpBusy = client;
    try {
      const result = await call('connect_mcp_client', client);
      if (result?.ok === false) {
        showToast($msg(result.error), 'error');
        return;
      }
      showToast($t('assistants.registered'), 'ok');
      await refreshMcp();
    } finally {
      mcpBusy = '';
    }
  }

  async function disconnectMcp(client) {
    mcpBusy = client;
    try {
      const result = await call('disconnect_mcp_client', client);
      if (result?.ok === false) {
        showToast($msg(result.error), 'error');
        return;
      }
      await refreshMcp();
    } finally {
      mcpBusy = '';
    }
  }

  async function copyMcpJson() {
    await copyText(mcpManualJson);
    mcpJsonCopied = true;
    clearTimeout(mcpJsonCopiedTimer);
    mcpJsonCopiedTimer = setTimeout(() => (mcpJsonCopied = false), 2000);
    showToast($t('assistants.manualJsonCopied'), 'ok');
  }
  // Accordion: clicking a provider button expands its settings panel and
  // collapses any other; clicking the open one again collapses it (null).
  // Starts collapsed so the AI-models section shows only the button column.
  function toggleProvider(key) {
    activeProvider = activeProvider === key ? null : key;
    if (activeProvider === 'custom' && customApiBaseUrl && !customModels.length) {
      loadCustomModels(false);
    }
  }
  // Ordered provider list. Each renders as a self-contained accordion item so
  // its settings panel unfolds directly beneath the button (scales to many).
  const providers = [
    { key: 'openrouter', label: 'Open Router' },
    { key: 'openai', label: 'OpenAI' },
    { key: 'deepseek', label: 'DeepSeek API' },
    { key: 'ollama', label: 'Ollama' },
    { key: 'custom', label: 'Custom API' },
  ];
  let groq = '';
  let hf = '';
  let openrouter = '';
  let groqReal = '';
  let hfReal = '';
  let openrouterReal = '';
  let showGroq = false;
  let showHf = false;
  let showOpenrouter = false;
  let saving = false;
  let groqStatus = null;
  let hfStatus = null;
  let openrouterStatus = null;
  let customApiBaseUrl = '';
  let customApiKey = '';
  let customApiKeyReal = '';
  let customApiModel = '';
  let customModels = [];
  let customModelsLoaded = false;
  let customModelsLoading = false;
  let customSaving = false;
  let customError = '';
  let showCustomApiKey = false;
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

  $: whisperModels = ($modelsState.models || []).filter((m) => m.kind === 'whisper');
  $: pyannoteModels = ($modelsState.models || []).filter((m) => m.kind === 'pyannote');
  $: activeDownload = $modelDownload && $modelDownload.state === 'running' ? $modelDownload : null;
  $: downloadError = $modelsState.download && $modelsState.download.state === 'error' ? $modelsState.download : null;
  $: modelsLocked = $recState !== 'idle' || ['running'].includes($transcriptionState)
    || ['running'].includes($analysisState) || ['running'].includes($questionState)
    || !!activeDownload || $modelDownload?.state === 'prewarming'
    || liveDownload?.state === 'running';
  $: runtimeInfo = $modelsState.runtime || {};
  $: liveStreaming = $modelsState.live_streaming || {
    models: [], runtime: {}, download: null, total_bytes: 0, cache_path: '',
  };
  $: liveDownload = liveStreaming.download || null;
  $: liveModels = liveStreaming.models || [];

  // Models-tab status strip: one glance at the state of each capability
  // group (recognition, live, speakers, AI). Each item links to its block
  // so a newcomer never has to hunt for what is missing.
  $: activeWhisper = ($modelsState.models || []).find(
    (m) => m.kind === 'whisper' && m.size_id === $modelsState.active_whisper,
  ) || null;
  $: recognitionLabel = $settings.engine === 'groq'
    ? $settings.groq_model
    : (activeWhisper?.name || $settings.whisper_model);
  $: capabilityReadiness = modelCapabilityReadiness(
    $settings,
    $modelsState,
    {
      groq: Boolean(groqReal),
      openrouter: Boolean(openrouterReal),
      custom: Boolean(customApiKeyReal),
    },
  );
  $: recognitionOk = capabilityReadiness.recognition;
  $: liveLabel = !$settings.live_transcription
    ? $t('sidebar.liveOff')
    : $settings.live_transcription_method === 'streaming'
      ? $t('settings.liveMethodStreaming')
      : $t('settings.liveMethodChunked');
  $: liveOk = capabilityReadiness.live;
  $: speakersOk = capabilityReadiness.speakers;
  $: speakersLabel = speakersOk
    ? $t('settings.localModelsOnDisk')
    : $t('settings.localModelsNotDownloaded');
  $: aiProvider = providers.find((p) => p.key === $settings.analysis_provider) || null;
  $: aiLabel = aiProvider ? aiProvider.label : $settings.analysis_provider;
  $: aiOk = capabilityReadiness.ai;

  function scrollToGroup(id) {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function meterDots(value) {
    return [1, 2, 3].map((step) => step <= value);
  }

  function downloadSpeedText(dl) {
    return `${formatBytes(Math.round(dl.speed_bps), $t)}${$t('unit.perSecond')}`;
  }

  async function downloadLocalModel(modelId) {
    const r = await call('download_model', modelId);
    if (!r.ok) showToast($msg(r.error), 'error');
  }

  async function setLocalDevice(value) {
    if (modelsLocked) return;
    const result = await call('set_local_device', value);
    if (result?.ok === false) {
      showToast($msg(result.error), 'error');
      return;
    }
    settings.update((current) => ({
      ...current,
      local_device: result?.local_device || value,
      ...(result?.mode ? { mode: result.mode } : {}),
    }));
  }

  async function copyContact(method, successKey) {
    const result = await call(method);
    if (result?.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    showToast($t(successKey), 'ok');
  }

  async function cancelLocalModelDownload() {
    await call('cancel_model_download');
  }

  async function downloadLiveRuntime() {
    const result = await call('download_live_runtime');
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  async function downloadLiveModel(modelId) {
    const result = await call('download_live_model', modelId);
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  async function cancelLiveDownload() {
    await call('cancel_live_download');
  }

  async function deleteLiveModel(model) {
    const confirmed = await confirmDialog({
      title: $t('dialog.titleDeleteModel'),
      message: $t('settings.localModelsConfirmDelete', {
        name: model.id,
        bytes: formatBytes(model.download_bytes, $t),
      }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('delete_live_model', model.id);
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  async function activateLocalModel(m) {
    const r = await call('activate_model', m.id);
    if (r.ok) {
      settings.update((s) => ({ ...s, model: r.model }));
    } else {
      showToast($msg(r.error), 'error');
    }
  }

  async function deleteLocalModel(m) {
    const confirmed = await confirmDialog({
      title: $t('dialog.titleDeleteModel'),
      message: $t('settings.localModelsConfirmDelete', { name: m.name, bytes: formatBytes(m.disk_bytes, $t) }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const r = await call('delete_model', m.id);
    if (r.ok) {
      showToast($t('settings.localModelsDeleted', { bytes: formatBytes(r.freed_bytes, $t) }), 'ok');
    } else {
      showToast($msg(r.error), 'error');
    }
  }

  async function clearAllLocalModels() {
    const confirmed = await confirmDialog({
      title: $t('dialog.titleClearModels'),
      message: $t('settings.localModelsConfirmClear'),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const r = await call('clear_all_models');
    if (r.ok) {
      showToast($t('settings.localModelsDeleted', { bytes: formatBytes(r.freed_bytes, $t) }), 'ok');
    } else {
      showToast($msg(r.error), 'error');
    }
  }

  function goToKeys() {
    activeSection = 'keys';
  }

  async function load() {
    // A caller can pre-select a Settings section right before opening (the
    // sidebar's "Live settings…" link, a forced API-keys detour, or a missing
    // local model). load() resets activeSection after its first await, which
    // would clobber that selection, so capture the pending section before
    // awaiting and re-apply it after the reset below. A separate reactive
    // statement cannot do this: Svelte orders legacy effects so it would run
    // first and consume (null) the store before load() ever reads it.
    const pendingSection = $desiredSettingsSection;
    if (pendingSection) desiredSettingsSection.set(null);
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    openrouterReal = (c && c.OPENROUTER_API_KEY) || '';
    customApiKeyReal = (c && c.CUSTOM_API_KEY) || '';
    groq = '';
    hf = '';
    openrouter = '';
    customApiKey = '';
    showGroq = false;
    showHf = false;
    showOpenrouter = false;
    showCustomApiKey = false;
    activeSection = pendingSection || 'models';
    activeProvider = null;
    modelSearch = '';
    modelKind = 'all';
    modelSort = 'name';
    openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
    customApiBaseUrl = $settings.custom_api_base_url || '';
    customApiModel = $settings.custom_api_model || '';
    customModels = [];
    customModelsLoaded = false;
    customError = '';
    syncOpenrouterModelChoice();
    await loadOpenrouterModels(false);
  }
  $: if ($settingsOpen) load();

  function setStatus(payload) {
    groqStatus = (groq || groqReal) && payload?.groq ? payload.groq : null;
    hfStatus = (hf || hfReal) && payload?.hf ? payload.hf : null;
    openrouterStatus = (openrouter || openrouterReal) && payload?.openrouter
      ? payload.openrouter : null;
  }

  async function saveKeys() {
    if (saving) return;
    saving = true;
    groqStatus = hfStatus = openrouterStatus = null;
    const r = await call('save_credentials', groq, hf, openrouter);
    saving = false;
    if (!r.ok) {
      showToast($t('settings.saveError', { error: $msg(r.error) }), 'error');
      return;
    }
    setStatus(r);
    // Refresh the masked "stored" values so the hint stays accurate if the
    // status row is later cleared. Empty field => kept existing (already current).
    if (groq) groqReal = groq;
    if (hf) hfReal = hf;
    if (openrouter) openrouterReal = openrouter;
    const okAll = (!groqReal || r.groq.ok)
      && (!hfReal || r.hf.ok)
      && (!openrouterReal || r.openrouter.ok);
    showToast(okAll ? $t('settings.keysSaved') : $t('settings.keysSavedIssues'), okAll ? 'ok' : 'warn');
  }

  async function checkOnly() {
    if (saving) return;
    saving = true;
    const r = await call('verify_credentials', groq, hf, openrouter);
    saving = false;
    setStatus(r);
    showToast($t('settings.verifyDone'), 'info');
  }

  async function del(name) {
    const r = await call('delete_credential', name);
    if (r.ok) {
      if (name === 'GROQ_API_KEY') { groq = ''; groqReal = ''; groqStatus = null; }
      else if (name === 'HF_TOKEN') { hf = ''; hfReal = ''; hfStatus = null; }
      else if (name === 'OPENROUTER_API_KEY') { openrouter = ''; openrouterReal = ''; openrouterStatus = null; }
      else { customApiKey = ''; customApiKeyReal = ''; customModels = []; customModelsLoaded = false; }
      showToast($t('settings.keyDeleted'), 'info');
    } else {
      showToast(r.error || $t('settings.saveError', { error: '' }), 'error');
    }
  }

  function revealGroq() {
    showGroq = !showGroq;
    if (showGroq && !groq && groqReal) groq = groqReal;
  }
  function revealHf() {
    showHf = !showHf;
    if (showHf && !hf && hfReal) hf = hfReal;
  }
  function revealOpenrouter() {
    showOpenrouter = !showOpenrouter;
    if (showOpenrouter && !openrouter && openrouterReal) openrouter = openrouterReal;
  }
  function revealCustomApiKey() {
    showCustomApiKey = !showCustomApiKey;
    if (showCustomApiKey && !customApiKey && customApiKeyReal) customApiKey = customApiKeyReal;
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
    if (!customModels.some((model) => model.id === customApiModel)) {
      customApiModel = customModels[0]?.id || '';
    }
  }

  async function saveCustomApi() {
    if (customSaving || !customModelsLoaded) return;
    customSaving = true;
    customError = '';
    const r = await call(
      'save_custom_api',
      customApiBaseUrl,
      customApiModel,
      customApiKey,
    );
    customSaving = false;
    if (!r?.ok) {
      customError = r?.error ? $msg(r.error) : $t('settings.customApiSaveError');
      return;
    }
    if (customApiKey) customApiKeyReal = customApiKey;
    customApiKey = '';
    showCustomApiKey = false;
    customApiBaseUrl = r.base_url;
    customApiModel = r.model;
    settings.update((s) => ({
      ...s,
      analysis_provider: 'custom',
      custom_api_base_url: r.base_url,
      custom_api_model: r.model,
    }));
    showToast($t('settings.customApiSaved'), 'ok');
  }

  async function useOpenrouter() {
    const r = await call('set_analysis_provider', 'openrouter');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({ ...s, analysis_provider: 'openrouter' }));
    showToast($t('settings.openrouterSelected'), 'ok');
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
      return;
    }
    const r = await call('set_openrouter_model', openrouterModel);
    if (!r.ok) {
      openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
      syncOpenrouterModelChoice();
      showToast(r.error, 'error');
      return;
    }
    openrouterModel = r.model;
    syncOpenrouterModelChoice();
    settings.update((s) => ({ ...s, openrouter_model: r.model }));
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

  function setTheme(theme) {
    settings.update((s) => ({ ...s, theme }));
    applyTheme(theme);
    call('set_theme', theme);
  }

  function setThemeStyle(style) {
    settings.update((s) => ({ ...s, theme_style: style }));
    applyThemeStyle(style);
    call('set_theme_style', style);
  }

  function setUiLanguage(value) {
    settings.update((s) => ({ ...s, ui_language: value }));
    applyLocale(value);
    callSetUiLanguage(value);
  }

  // Re-run the first-run guide from Settings (Settings → General). The exact
  // reset shape restarts the mic → path wizard from scratch; FirstRunGuide
  // renders the full wizard for the 'settings' variant (only 'stuck' at the
  // mic step shows the compact card).
  function runSetupAgain() {
    guideState.set({
      open: true,
      variant: 'settings',
      step: 'mic',
      micSeen: false,
      pathKind: '',
      pathReady: false,
      handoffPending: false,
    });
  }

  function setAnimations(e) {
    const enabled = e.target.checked;
    settings.update((s) => ({ ...s, animations: enabled }));
    call('set_animations', enabled);
  }


  function setDeleteWav(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, delete_wav_after: checked }));
    call('set_delete_wav', checked);
  }

  async function setRecordingAudioFormat(value) {
    const previous = $settings.recording_audio_format;
    if (value === previous) return;
    settings.update((s) => ({ ...s, recording_audio_format: value }));
    const result = await call('set_recording_audio_format', value);
    if (!result.ok) {
      settings.update((s) => ({ ...s, recording_audio_format: previous }));
      showToast($msg(result.error), 'error');
    }
  }

  function setAutoSaveTranscript(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, auto_save_transcript: checked }));
    call('set_auto_save_transcript', checked);
  }

  function setAutoSaveSummary(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, auto_save_analysis: checked }));
    call('set_auto_save_analysis', checked);
  }

  async function setGlobalHotkey(field, method, event) {
    const previous = $settings[field] || '';
    const value = event.currentTarget.value.trim().toLowerCase();
    settings.update((s) => ({ ...s, [field]: value }));
    const result = await call(method, value);
    if (!result?.ok) {
      settings.update((s) => ({ ...s, [field]: previous }));
      showToast($msg(result?.error), 'error');
      return;
    }
    settings.update((s) => ({ ...s, [field]: result.value ?? value }));
  }

  function setGlobalHotkeyStart(event) {
    return setGlobalHotkey('global_hotkey_start', 'set_global_hotkey_start', event);
  }

  function setGlobalHotkeyStop(event) {
    return setGlobalHotkey('global_hotkey_stop', 'set_global_hotkey_stop', event);
  }

  async function setGlossary(values) {
    const previous = $settings.glossary || [];
    const normalized = normalizeTemplateEntries(values);
    settings.update((s) => ({ ...s, glossary: normalized }));
    const result = await call('set_glossary', normalized);
    if (!result.ok) {
      settings.update((s) => ({ ...s, glossary: previous }));
      showToast($msg(result.error), 'error');
      return;
    }
    settings.update((s) => ({ ...s, glossary: result.glossary }));
  }

  // ---- glossary templates --------------------------------------------------
  // The template manager lives in its own modal (TemplateManagerDialog); the
  // Transcription panel only shows a "Manage templates…" button, so the
  // settings screen never sprawls into an open book of template cards.
  let templateManagerOpen = false;

  async function setMeName(value) {
    const name = (value || '').trim();
    const previous = $settings.me_name || '';
    settings.update((s) => ({ ...s, me_name: name }));
    const result = await call('set_me_name', name);
    if (!result?.ok) {
      settings.update((s) => ({ ...s, me_name: previous }));
      return;
    }
    settings.update((s) => ({ ...s, me_name: result.me_name }));
  }

  async function setAutomaticUpdateChecks(event) {
    const enabled = event.currentTarget.checked;
    settings.update((s) => ({ ...s, automatic_update_checks: enabled }));
    const result = await call('set_automatic_update_checks', enabled);
    if (!result.ok) {
      settings.update((s) => ({ ...s, automatic_update_checks: !enabled }));
      showToast($msg(result.error), 'error');
    }
  }

  async function checkForUpdates() {
    const result = await call('check_for_updates');
    if (!result.ok) showToast($msg(result.error), 'error');
  }

  function openAvailableUpdate() {
    settingsOpen.set(false);
    updateDialogOpen.set(true);
  }

  let liveChunkInput = 30;
  $: liveChunkInput = Number($settings.live_chunk_seconds) || 30;
  $: isRoom = $settings.mode === 'room';

  function setLiveTranscription(event) {
    const checked = event.currentTarget.checked;
    settings.update((s) => ({ ...s, live_transcription: checked }));
    call('set_live_transcription', checked);
  }

  function setLiveMethod(value) {
    settings.update((s) => ({ ...s, live_transcription_method: value }));
    call('set_live_transcription_method', value);
  }

  function setLiveStreamingModel(event) {
    const value = typeof event === 'string' ? event : event.currentTarget.value;
    settings.update((s) => ({ ...s, live_streaming_model: value }));
    call('set_live_streaming_model', value);
  }

  function activateLiveModel(modelId) {
    setLiveMethod('streaming');
    setLiveStreamingModel(modelId);
  }

  // The post-Stop choice has a method-aware default ("auto"): until the user
  // picks one explicitly, the highlighted radio follows the active live
  // method — streaming keeps the quick transcript, chunked asks. On the
  // nemotron engine "auto" resolves to the offline final (no visible radio):
  // highlight nothing rather than mislabel it "keep quick"
  // (effectivePostStopChoice in lib/transcription.js mirrors the backend).
  $: effectivePostStop = effectivePostStopChoice(
    $settings.post_stop_transcription,
    $settings.live_transcription_method,
    $settings.engine,
  );

  function setPostStopTranscription(value) {
    settings.update((s) => ({ ...s, post_stop_transcription: value }));
    call('set_post_stop_transcription', value);
  }

  function setLiveChunkSeconds() {
    const value = Number(liveChunkInput);
    settings.update((s) => ({ ...s, live_chunk_seconds: value }));
    call('set_live_chunk_seconds', value);
  }

  function close() { settingsOpen.set(false); }
</script>

{#if $settingsOpen}
  <Dialog
    size="xl"
    headBordered
    title={$t('settings.title')}
    subtitle={sectionLabel}
    onClose={close}
    closeAriaLabel={$t('settings.close')}
  >
    <div class="settings-layout">
        <nav class="settings-nav" aria-label={$t('sidebar.nav')}>
          <button
            class:active={activeSection === 'models'}
            on:click={() => activeSection = 'models'}
            aria-current={activeSection === 'models' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.models')}</span>
          </button>
          <button
            class:active={activeSection === 'ai'}
            on:click={() => activeSection = 'ai'}
            aria-current={activeSection === 'ai' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.aiModels')}</span>
          </button>
          <button
            class:active={activeSection === 'transcription'}
            on:click={() => activeSection = 'transcription'}
            aria-current={activeSection === 'transcription' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.transcription')}</span>
          </button>
          <button
            class:active={activeSection === 'appearance'}
            on:click={() => activeSection = 'appearance'}
            aria-current={activeSection === 'appearance' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.appearance')}</span>
          </button>
          <button
            class:active={activeSection === 'keys'}
            on:click={() => activeSection = 'keys'}
            aria-current={activeSection === 'keys' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.keys')}</span>
          </button>
          <button
            class:active={activeSection === 'assistants'}
            on:click={() => { activeSection = 'assistants'; refreshMcp(); }}
            aria-current={activeSection === 'assistants' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.assistants')}</span>
          </button>
          <button
            class:active={activeSection === 'general'}
            on:click={() => activeSection = 'general'}
            aria-current={activeSection === 'general' ? 'page' : undefined}
          >
            <i class="led" aria-hidden="true"></i>
            <span class="nav-label">{$t('settings.general')}</span>
          </button>
        </nav>

        <div class="settings-content">
          {#key activeSection}
          {#if activeSection === 'models' || activeSection === 'ai'}
            <div class="tab-body mount-fade">
            <div class="status-strip" hidden={activeSection === 'ai'}>
              <button class="status-item" on:click={() => scrollToGroup('models-recognition')}>
                {#if recognitionOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusRecognition')}</strong>
                  <small>{recognitionLabel}</small>
                </span>
              </button>
              <button class="status-item" on:click={() => scrollToGroup('models-live')}>
                {#if liveOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusLive')}</strong>
                  <small>{liveLabel}</small>
                </span>
              </button>
              <button class="status-item" on:click={() => scrollToGroup('models-speakers')}>
                {#if speakersOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusSpeakers')}</strong>
                  <small>{speakersLabel}</small>
                </span>
              </button>
              <button class="status-item" on:click={() => activeSection = 'ai'}>
                {#if aiOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusAI')}</strong>
                  <small>{aiLabel}</small>
                </span>
              </button>
            </div>
            <div class="pref-group" id="models-live" hidden={activeSection === 'ai'}>
              <span class="pref-group-label local-label">
                {$t('settings.liveResources')}
                <span class="models-total">{$t('settings.localModelsTotal', { bytes: formatBytes(liveStreaming.total_bytes || 0, $t) })}</span>
              </span>
              <span class="hint">{$t('settings.liveResourcesDesc')}</span>
              {#if liveStreaming.cache_path}<p class="hint">{liveStreaming.cache_path}</p>{/if}

              {#if $settings.live_transcription}
              <div class="model-group">
                <span class="model-group-label">{$t('settings.liveRuntime')}</span>
                <div class="model-card" class:active={liveStreaming.runtime?.ready}>
                  <div class="model-line">
                    <span class="model-name-wrap">
                      <span class="model-name">transcribe.cpp · {liveStreaming.runtime?.version || 'protocol 1'}</span>
                      {#if liveStreaming.runtime?.ready}
                        <span class="model-active"><i class="led"></i>{$t('settings.localModelsOnDisk')}</span>
                      {:else}
                        <small>{$t('settings.localModelsNotDownloaded')}</small>
                      {/if}
                    </span>
                    {#if liveDownload?.component === 'runtime' && liveDownload.state === 'running'}
                      <button class="linkish" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>
                    {:else if !liveStreaming.runtime?.ready}
                      <button class="btn btn-primary save" on:click={downloadLiveRuntime} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                    {/if}
                  </div>
                  {#if liveDownload?.component === 'runtime'}
                    <div class="download-row" class:error={liveDownload.state === 'error'}>
                      <span>{liveDownload.state === 'error'
                        ? $msg(liveDownload.error)
                        : $t('settings.localModelsProgress', {
                          percent: liveDownload.total_bytes ? Math.min(100, Math.round(liveDownload.done_bytes / liveDownload.total_bytes * 100)) : 0,
                          done: formatBytes(liveDownload.done_bytes, $t),
                          total: formatBytes(liveDownload.total_bytes, $t),
                          speed: '',
                        })}</span>
                    </div>
                  {/if}
                </div>
              </div>

              <div class="model-group">
                <span class="model-group-label">{$t('settings.liveModelsGroup')}<em>{$t('settings.liveModelsHint')}</em></span>
                {#each liveModels as model (model.id)}
                  {@const active = model.id === $settings.live_streaming_model}
                  {@const currentDownload = liveDownload?.component === model.id ? liveDownload : null}
                  <div class="model-card" class:active>
                    <div class="model-line">
                      <span class="model-name-wrap">
                        <span class="model-name">Nemotron 3.5 Streaming · {model.quant.replace('_K_M', '').replace('_0', '')}</span>
                        {#if active}<span class="model-active model-badge-live"><i class="led"></i>{$t('settings.badgeLive')}</span>{/if}
                        <small>{model.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')} · {formatBytes(model.download_bytes, $t)} · {model.license}</small>
                      </span>
                    </div>
                    <div class="model-meters">
                      <span>{$t('settings.localModelsMeterSpeed')}<span class="dots">{#each meterDots(model.speed) as filled}<i class:filled></i>{/each}</span></span>
                      <span>{$t('settings.localModelsMeterAccuracy')}<span class="dots">{#each meterDots(model.accuracy) as filled}<i class:filled></i>{/each}</span></span>
                    </div>
                    {#if currentDownload}
                      <div class="download-row" class:error={currentDownload.state === 'error'}>
                        <span>{currentDownload.state === 'error'
                          ? $msg(currentDownload.error)
                          : $t('settings.localModelsProgress', {
                            percent: currentDownload.total_bytes ? Math.min(100, Math.round(currentDownload.done_bytes / currentDownload.total_bytes * 100)) : 0,
                            done: formatBytes(currentDownload.done_bytes, $t),
                            total: formatBytes(currentDownload.total_bytes, $t),
                            speed: '',
                          })}</span>
                        {#if currentDownload.state === 'running'}<button class="linkish" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>{/if}
                      </div>
                    {/if}
                    <div class="model-actions">
                      {#if model.downloaded}
                        <button class="btn btn-ghost check" on:click={() => activateLiveModel(model.id)} disabled={modelsLocked || active}>{active ? $t('settings.localModelsActive') : $t('settings.localModelsActivate')}</button>
                        <button class="btn btn-danger" on:click={() => deleteLiveModel(model)} disabled={modelsLocked}><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
                      {:else}
                        <button class="btn btn-primary save" on:click={() => downloadLiveModel(model.id)} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                      {/if}
                    </div>
                  </div>
                {/each}
              </div>
              {:else}
                <span class="hint">{$t('settings.liveDisabledInModels')}</span>
              {/if}
            </div>

            <div class="pref-group" hidden={activeSection === 'models'}>
              <span class="pref-group-label">{$t('settings.aiModels')}</span>
              <div class="provider-list" aria-label={$t('settings.aiModels')}>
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
                    <span class="provider-trailing">
                      {#if $settings.analysis_provider === p.key}
                        <span class="active-provider">{$t('settings.activeProvider')}</span>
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

              {#if !openrouterReal && !openrouter}
                <div class="setup-banner">
                  <div>
                    <strong>{$t('settings.addOpenrouterFirst')}</strong>
                    <span>{$t('settings.modelForSummary')}</span>
                  </div>
                  <button on:click={() => activeSection = 'keys'}>{$t('settings.apiKeys')}</button>
                </div>
              {/if}

              <div class="current-model">
                <div>
                  <span>{$t('settings.currentModel')}</span>
                  <strong>{selectedOpenrouterModel?.id === RANDOM_MODEL
                    ? $t('openrouter.randomModel')
                    : selectedOpenrouterModel?.name || openrouterModel}</strong>
                  {#if selectedOpenrouterModel && selectedOpenrouterModel.id !== RANDOM_MODEL}
                    <small>{selectedOpenrouterModel.id}</small>
                  {/if}
                </div>
                <span class="model-type" class:paid={selectedModelIsPaid}>
                  {selectedModelIsPaid ? $t('settings.modelTypePaid') : $t('settings.modelTypeFree')}
                </span>
              </div>

              <div class="model-toolbar">
                <div class="kind-filter" aria-label={$t('settings.aiModels')}>
                  <button class:active={modelKind === 'all'} aria-pressed={modelKind === 'all'} on:click={() => modelKind = 'all'}>{$t('settings.all')}</button>
                  <button class:active={modelKind === 'free'} aria-pressed={modelKind === 'free'} on:click={() => modelKind = 'free'}>{$t('settings.free')}</button>
                  <button class:active={modelKind === 'paid'} aria-pressed={modelKind === 'paid'} on:click={() => modelKind = 'paid'}>{$t('settings.paid')}</button>
                </div>
                <label class="sort-control">
                  <span>{$t('settings.sortLabel')}</span>
                  <select bind:value={modelSort} aria-label={$t('settings.sortLabel')}>
                    <option value="name">{$t('settings.sortName')}</option>
                    <option value="reliability">{$t('settings.sortReliability')}</option>
                    <option value="context">{$t('settings.sortContext')}</option>
                    <option value="price">{$t('settings.sortPrice')}</option>
                  </select>
                </label>
              </div>

              <div class="search-row">
                <input
                  id="openrouter-model-search"
                  class="model-search"
                  bind:value={modelSearch}
                  placeholder={$t('settings.searchPlaceholder')}
                  aria-label={$t('settings.searchPlaceholder')}
                />
                <button
                  class="icon refresh"
                  on:click={() => loadOpenrouterModels(true)}
                  disabled={modelListLoading}
                  aria-label={$t('settings.refreshModels')}
                  title={$t('settings.refreshModels')}
                >
                  <RefreshCw class={modelListLoading ? 'spin' : ''} size={16} />
                </button>
              </div>

              <label class="field-label" for="openrouter-model">{$t('settings.selectModel')}</label>
              <div class="model-row">
                <select
                  id="openrouter-model"
                  aria-label={$t('settings.selectModel')}
                  bind:value={openrouterModelChoice}
                  on:change={chooseOpenrouterModel}
                  disabled={modelListLoading}
                >
                  <option value={RANDOM_MODEL}>{$t('openrouter.randomModel')}</option>
                  {#if selectedModelOutsideFilter}
                    <optgroup label={$t('settings.outsideFilter')}>
                      <option value={selectedOpenrouterModel.id}>{modelLabel(selectedOpenrouterModel, $t)}</option>
                    </optgroup>
                  {/if}
                  {#if freeModels.length}
                    <optgroup label={$t('settings.freeModels')}>
                      {#each freeModels as model (model.id)}
                        <option value={model.id}>{modelLabel(model, $t)}</option>
                      {/each}
                    </optgroup>
                  {/if}
                  {#if paidModels.length}
                    <optgroup label={$t('settings.paidModels')}>
                      {#each paidModels as model (model.id)}
                        <option value={model.id}>{modelLabel(model, $t)}</option>
                      {/each}
                    </optgroup>
                  {/if}
                  <option value={CUSTOM_MODEL}>{$t('settings.customModelId')}</option>
                </select>
              </div>
              {#if openrouterModelChoice === CUSTOM_MODEL}
                <input
                  class="model-input"
                  bind:value={openrouterModel}
                  on:change={() => saveOpenrouterModel(true)}
                  placeholder="provider/model"
                  aria-label={$t('settings.modelId')}
                />
              {/if}

              {#if modelListError}
                <div class="hint model-error">{modelListError}</div>
              {:else}
                <div class="catalog-hint">
                  <span>{catalogFreeCount} {$t('settings.free')}</span>
                  <span>{catalogPaidCount} {$t('settings.paid')}</span>
                  <span>{$t('settings.underFilter', { count: freeModels.length + paidModels.length })}</span>
                </div>
              {/if}

              {#if selectedModelIsPaid}
                <div class="notice warning">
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

              <div class="privacy-card">
                <div>
                  <strong>{$t('settings.privacyTitle')}</strong>
                  <span>
                    {$settings.openrouter_allow_data_collection
                      ? $t('settings.privacyAllowed')
                      : $t('settings.privacyDenied')}
                  </span>
                </div>
                <label class="checkbox privacy-consent">
                  <input
                    type="checkbox"
                    checked={$settings.openrouter_allow_data_collection}
                    on:change={setOpenrouterDataCollection}
                  />
                  {$t('settings.allowStorageTraining')}
                </label>
                <button class="privacy-link" on:click={() => call('open_openrouter_privacy')}>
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
                    : $t('settings.useProvider')}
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

              <label class="field-label" for="custom-api-url">{$t('settings.customApiBaseUrl')}</label>
              <input
                id="custom-api-url"
                class="model-input"
                bind:value={customApiBaseUrl}
                on:input={() => { customModelsLoaded = false; customError = ''; }}
                placeholder="http://127.0.0.1:11434/v1"
              />
              <span class="hint">{$t('settings.customApiBaseUrlHint')}</span>

              <label class="field-label" for="custom-api-key">{$t('settings.customApiKey')}</label>
              <div class="row">
                <input
                  id="custom-api-key"
                  type={showCustomApiKey ? 'text' : 'password'}
                  bind:value={customApiKey}
                  on:input={() => { customModelsLoaded = false; customError = ''; }}
                  placeholder={customApiKeyReal ? mask(customApiKeyReal) : $t('settings.customApiKeyOptional')}
                />
                <button class="icon" on:click={revealCustomApiKey} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                  {#if showCustomApiKey}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                </button>
                <button
                  class="icon danger"
                  on:click={() => del('CUSTOM_API_KEY')}
                  disabled={!customApiKeyReal}
                  aria-label={$t('settings.keyDeleted')}
                  title={$t('settings.keyDeleted')}
                ><Trash2 size={16} /></button>
              </div>

              <div class="actions custom-model-actions">
                <button
                  class="check"
                  on:click={() => loadCustomModels(true)}
                  disabled={customModelsLoading || !customApiBaseUrl.trim()}
                >
                  <RefreshCw class={customModelsLoading ? 'spin' : ''} size={16} />
                  {customModelsLoading ? $t('settings.loadingModels') : $t('settings.loadModels')}
                </button>
              </div>

              <label class="field-label" for="custom-api-model">{$t('settings.selectModel')}</label>
              <div class="model-row">
                <select
                  id="custom-api-model"
                  bind:value={customApiModel}
                  disabled={!customModelsLoaded || customModelsLoading}
                >
                  {#if !customModelsLoaded && customApiModel}
                    <option value={customApiModel}>{customApiModel}</option>
                  {:else if !customModelsLoaded}
                    <option value="">{$t('settings.loadModelsFirst')}</option>
                  {/if}
                  {#each customModels as model (model.id)}
                    <option value={model.id}>{model.name === model.id ? model.id : `${model.name} — ${model.id}`}</option>
                  {/each}
                </select>
              </div>

              {#if customError}<div class="hint model-error">{customError}</div>{/if}

              <div class="notice">
                <strong>{$t('settings.customApiCompatibilityTitle')}</strong>
                <span>{$t('settings.customApiCompatibilityDesc')}</span>
              </div>

              <div class="actions">
                <button
                  class="btn btn-primary save"
                  on:click={saveCustomApi}
                  disabled={customSaving || !customModelsLoaded || !customApiModel}
                >
                  {#if customSaving}<Loader class="spin" size={16} />{:else}<Save size={16} />{/if}
                  {customSaving ? $t('settings.saving') : $t('settings.saveAndUse')}
                </button>
              </div>
            </section>
                      {:else}
                        <section class="coming-soon">
                          <p>{$t('settings.providerSoon')}</p>
                        </section>
                      {/if}
                    </div>
                  </Expandable>
                </div>
              {/each}
              </div>
            </div>

            <div class="pref-group" id="models-local" hidden={activeSection === 'ai'}>
              <span class="pref-group-label local-label">{$t('settings.localModels')}<span class="models-total">{$t('settings.localModelsTotal', { bytes: formatBytes($modelsState.total_bytes, $t) })}</span></span>
              <span class="hint">{$t('settings.localModelsDesc')}</span>
              <p class="hint">{$modelsState.cache_path}</p>

              <div class="device-card">
                <div class="device-copy">
                  <strong>{$t('settings.localDevice')}</strong>
                  <span>{$t('settings.localDeviceDesc')}</span>
                  <span>{$t('settings.localDeviceDetected', {
                    device: runtimeInfo.nvidia_gpu
                      ? $t('settings.localDeviceCuda')
                      : $t('settings.localDeviceCpu'),
                  })}</span>
                </div>
                <div class="device-control">
                  <Cpu size={17} aria-hidden="true" />
                  <select
                    class="input text-input"
                    value={$settings.local_device || 'auto'}
                    on:change={(event) => setLocalDevice(event.currentTarget.value)}
                    disabled={modelsLocked}
                    aria-label={$t('settings.localDevice')}
                  >
                    <option value="auto">{$t('settings.localDeviceAuto')}</option>
                    <option value="cuda">{$t('settings.localDeviceCuda')}</option>
                    <option value="cpu">{$t('settings.localDeviceCpu')}</option>
                  </select>
                </div>
                {#if ($settings.local_device || 'auto') === 'cpu'}
                  <span class="device-warning">{$t('settings.localDeviceCpuWarning')}</span>
                {/if}
              </div>

              <div class="model-group" id="models-recognition">
                <span class="model-group-label">{$t('settings.localModelsWhisperGroup')}<em>{$t('settings.localModelsWhisperHint')}</em></span>
                {#each whisperModels as m (m.id)}
                  {@const isActive = m.size_id === $modelsState.active_whisper}
                  {@const dl = activeDownload && activeDownload.model_id === m.id ? activeDownload : null}
                  {@const failed = downloadError && downloadError.model_id === m.id ? downloadError : null}
                  <div class="model-card" class:active={isActive}>
                    <div class="model-line">
                      <span class="model-name-wrap">
                        <span class="model-name">{m.name}</span>
                        {#if isActive && m.downloaded}
                          <span class="model-active model-badge-recognition"><i class="led"></i>{$t('settings.badgeRecognition')}</span>
                        {/if}
                      </span>
                      <span class="model-size">
                        {formatBytes(m.downloaded ? m.disk_bytes : m.approx_bytes, $t)}
                        <small>{m.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
                      </span>
                    </div>
                    <p class="model-desc">{$t(m.desc_key)}</p>
                    <div class="model-meters">
                      <span>{$t('settings.localModelsMeterSpeed')}<span class="dots">{#each meterDots(m.speed) as filled}<i class:filled></i>{/each}</span></span>
                      <span>{$t('settings.localModelsMeterAccuracy')}<span class="dots">{#each meterDots(m.accuracy) as filled}<i class:filled></i>{/each}</span></span>
                    </div>
                    {#if dl}
                      <div class="model-progress">
                        <div class="meter"><span style="width: {dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0}%"></span></div>
                        <div class="model-progress-meta">
                          <span>{$t('settings.localModelsProgress', { percent: dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0, done: formatBytes(dl.done_bytes, $t), total: formatBytes(dl.total_bytes, $t), speed: downloadSpeedText(dl) })}</span>
                          <button class="linkish" on:click={cancelLocalModelDownload}>{$t('settings.localModelsCancel')}</button>
                        </div>
                      </div>
                    {:else if failed}
                      <div class="notice warning">
                        <strong>{$msg(failed.error, 'error.modelDownloadFailed')}</strong>
                        <span><button class="linkish" on:click={() => downloadLocalModel(m.id)}>{$t('settings.localModelsRetry')}</button></span>
                      </div>
                    {:else}
                      <div class="model-actions">
                        {#if m.downloaded && !isActive}
                          <button class="btn btn-ghost check" on:click={() => activateLocalModel(m)} disabled={modelsLocked}>{$t('settings.localModelsActivate')}</button>
                        {:else if !m.downloaded}
                          <button class="btn btn-primary save" on:click={() => downloadLocalModel(m.id)} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                        {/if}
                        {#if m.downloaded}
                          <button
                            class="btn btn-danger"
                            on:click={() => deleteLocalModel(m)}
                            disabled={isActive || modelsLocked}
                            title={isActive ? $t('settings.localModelsDeleteActiveTip') : undefined}
                          ><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
                        {/if}
                      </div>
                    {/if}
                  </div>
                {/each}
              </div>

              <div class="model-group" id="models-speakers">
                <span class="model-group-label">{$t('settings.localModelsPyannoteGroup')}<em>{$t('settings.localModelsPyannoteHint')}</em></span>
                {#each pyannoteModels as m (m.id)}
                  {@const dl = activeDownload && activeDownload.model_id === m.id ? activeDownload : null}
                  {@const failed = downloadError && downloadError.model_id === m.id ? downloadError : null}
                  {@const gated = !m.downloaded && !$modelsState.has_hf_token}
                  <div class="model-card">
                    <div class="model-line">
                      <span class="model-name">{m.name}</span>
                      <span class="model-size">
                        {formatBytes(m.downloaded ? m.disk_bytes : m.approx_bytes, $t)}
                        <small>{m.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
                      </span>
                    </div>
                    <p class="model-desc">{$t(m.desc_key)}</p>
                    {#if gated}
                      <div class="notice warning">
                        <strong>{$t('settings.localModelsHfGate')}</strong>
                        <span><button class="linkish" on:click={goToKeys}>{$t('settings.localModelsHfGateAction')}</button></span>
                      </div>
                    {:else if dl}
                      <div class="model-progress">
                        <div class="meter"><span style="width: {dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0}%"></span></div>
                        <div class="model-progress-meta">
                          <span>{$t('settings.localModelsProgress', { percent: dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0, done: formatBytes(dl.done_bytes, $t), total: formatBytes(dl.total_bytes, $t), speed: downloadSpeedText(dl) })}</span>
                          <button class="linkish" on:click={cancelLocalModelDownload}>{$t('settings.localModelsCancel')}</button>
                        </div>
                      </div>
                    {:else if failed}
                      <div class="notice warning">
                        <strong>{$msg(failed.error, 'error.modelDownloadFailed')}</strong>
                        <span><button class="linkish" on:click={() => downloadLocalModel(m.id)}>{$t('settings.localModelsRetry')}</button></span>
                      </div>
                    {:else}
                      <div class="model-actions">
                        {#if m.downloaded}
                          <button class="btn btn-danger" on:click={() => deleteLocalModel(m)} disabled={modelsLocked}><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
                        {:else}
                          <button class="btn btn-primary save" on:click={() => downloadLocalModel(m.id)} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                        {/if}
                      </div>
                    {/if}
                  </div>
                {/each}
              </div>

              <p class="hint">{$t('settings.localModelsAutoNote')}</p>
              <div class="actions">
                <button class="btn btn-danger" on:click={clearAllLocalModels} disabled={modelsLocked}>{$t('settings.localModelsClearAll')}</button>
              </div>
            </div>
            </div>
          {:else if activeSection === 'keys'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="hint">{$t('settings.apiKeysIntro')}</span>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>OpenRouter</strong><span>{$t('settings.openrouterDesc')}</span></div>
                  <span class="saved-badge" class:ready={Boolean(openrouterReal)}>{openrouterReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="openrouter" class="input" type={showOpenrouter ? 'text' : 'password'} bind:value={openrouter} placeholder={openrouterReal ? mask(openrouterReal) : 'sk-or-v1-…'} />
                  <button class="icon" on:click={revealOpenrouter} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showOpenrouter}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('OPENROUTER_API_KEY')} disabled={!openrouterReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if openrouterStatus || saving}
                  <div class="status" class:ok={openrouterStatus?.ok} class:bad={openrouterStatus && !openrouterStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if openrouterStatus?.ok}<Check size={14} />{:else if openrouterStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(openrouterStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>Groq</strong><span>{$t('settings.groqDesc')}</span></div>
                  <span class="saved-badge" class:ready={Boolean(groqReal)}>{groqReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="groq" class="input" type={showGroq ? 'text' : 'password'} bind:value={groq} placeholder={groqReal ? mask(groqReal) : 'gsk_…'} />
                  <button class="icon" on:click={revealGroq} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showGroq}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('GROQ_API_KEY')} disabled={!groqReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if groqStatus || saving}
                  <div class="status" class:ok={groqStatus?.ok} class:bad={groqStatus && !groqStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if groqStatus?.ok}<Check size={14} />{:else if groqStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(groqStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>Hugging Face</strong><span>{$t('settings.huggingfaceDesc')}</span></div>
                  <span class="saved-badge" class:ready={Boolean(hfReal)}>{hfReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="hf" class="input" type={showHf ? 'text' : 'password'} bind:value={hf} placeholder={hfReal ? mask(hfReal) : 'hf_…'} />
                  <button class="icon" on:click={revealHf} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showHf}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('HF_TOKEN')} disabled={!hfReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if hfStatus || saving}
                  <div class="status" class:ok={hfStatus?.ok} class:bad={hfStatus && !hfStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if hfStatus?.ok}<Check size={14} />{:else if hfStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(hfStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="actions">
                <button class="btn btn-primary save" on:click={saveKeys} disabled={saving}><Save size={16} /> {saving ? $t('settings.verifying') : $t('settings.saveAndVerify')}</button>
                <button class="btn btn-ghost check" on:click={checkOnly} disabled={saving}>{$t('settings.verifyOnly')}</button>
              </div>
            </div>
            </div>
          {:else if activeSection === 'transcription'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.sectionSpeakers')}</span>
                <div class="preference-card">
                  <div>
                    <strong>{$t('settings.meNameLabel')}</strong>
                    <span>{$t('settings.meNameDesc')}</span>
                  </div>
                  <input
                    class="input text-input"
                    value={$settings.me_name || ''}
                    on:change={(e) => setMeName(e.target.value)}
                    placeholder={$t('settings.meNamePlaceholder')}
                    aria-label={$t('settings.meNameLabel')}
                    maxlength="60"
                  />
                </div>
              </div>

              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionGlossary')}</span>
                <div class="preference-card">
                  <div>
                    <strong>{$t('settings.glossaryGlobal')}</strong>
                    <span>{$t('settings.glossaryDesc')}</span>
                  </div>
                  <VariantChipInput
                    values={$settings.glossary || []}
                    placeholder={$t('glossary.placeholder')}
                    ariaLabel={$t('settings.glossaryGlobal')}
                    disabled={modelsLocked}
                    on:change={(e) => setGlossary(e.detail)}
                  />
                  <span class="hint">{$t('settings.glossaryGlobalHint')}</span>
                </div>

                <div class="templates-manage-row">
                  <button class="btn btn-ghost" on:click={() => (templateManagerOpen = true)}>
                    <Layers3 size={15} />{$t('templates.manage')}
                  </button>
                  <span class="hint">
                    {$glossaryTemplates.length
                      ? $t('templates.templatesCount', { count: $glossaryTemplates.length })
                      : $t('templates.empty')}
                  </span>
                </div>
                <TemplateManagerDialog
                  open={templateManagerOpen}
                  onClose={() => (templateManagerOpen = false)}
                />

                <span class="hint">{$t('settings.glossaryPerMeetingHint')}</span>
              </div>

            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.sectionLive')}</span>
              <div class="preference-card horizontal">
                <div>
                  <strong>{$t('settings.liveTranscription')}</strong>
                  <span>{$t('settings.liveTranscriptionDesc')}</span>
                </div>
                <label class="checkbox compact">
                  <input
                    type="checkbox"
                    checked={$settings.live_transcription}
                    on:change={setLiveTranscription}
                    disabled={isRoom || modelsLocked}
                  />
                  {$settings.live_transcription ? $t('common.yes') : $t('common.no')}
                </label>
              </div>
              {#if isRoom}
                <div class="hint live-hint">{$t('settings.liveOnlyCall')}</div>
              {/if}
              {#if $settings.live_transcription && !isRoom}
                <div class="choice-card" role="radiogroup" aria-label={$t('settings.liveMethod')}>
                  <strong>{$t('settings.liveMethod')}</strong>
                  {#if $settings.engine !== 'nemotron'}
                    <label>
                      <input type="radio" checked={$settings.live_transcription_method === 'chunked'} on:change={() => setLiveMethod('chunked')} disabled={modelsLocked} />
                      <span><b>{$t('settings.liveMethodChunked')}</b><small>{$t('settings.liveMethodChunkedDesc')}</small></span>
                    </label>
                  {/if}
                  <label>
                    <input type="radio" checked={$settings.live_transcription_method === 'streaming'} on:change={() => setLiveMethod('streaming')} disabled={modelsLocked} />
                    <span><b>{$t('settings.liveMethodStreaming')}</b><small>{$t('settings.liveMethodStreamingDesc')}</small></span>
                  </label>
                </div>
              {/if}
              {#if $settings.live_transcription && $settings.live_transcription_method === 'chunked' && $settings.engine === 'groq'}
                <div class="notice warning live-quality-warning" role="note">
                  <strong>{$t('settings.liveGroqRequestsTitle')}</strong>
                  <span>{$t('settings.liveGroqRequestsDesc')}</span>
                </div>
              {/if}
              {#if $settings.live_transcription_method === 'chunked'}
              <div class="preference-card">
                <div>
                  <strong>{$t('settings.liveInterval')}</strong>
                  <span>{$t('settings.liveIntervalDesc')}</span>
                </div>
                <div class="live-interval">
                  <input
                    type="range" min="5" max="120" step="5"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    aria-label={$t('settings.liveInterval')}
                    disabled={modelsLocked}
                  />
                  <input
                    type="number" min="1" max="600" step="1"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    class="live-interval-num"
                    aria-label={$t('settings.liveInterval')}
                    disabled={modelsLocked}
                  />
                  <span class="live-interval-unit">{$t('summary.sec', { value: '' })}</span>
                </div>
                {#if Number(liveChunkInput) < 30}
                  <div class="notice warning live-quality-warning" role="note">
                    <strong>{$t('settings.liveIntervalQualityTitle')}</strong>
                    <span>{$t('settings.liveIntervalQualityWarning')}</span>
                  </div>
                {/if}
              </div>
              {:else}
                <div class="preference-card">
                  <div>
                    <strong>{$t('settings.liveModel')}</strong>
                    <span>{$t('settings.liveModelDesc')}</span>
                  </div>
                  <select class="input" value={$settings.live_streaming_model} on:change={setLiveStreamingModel} disabled={modelsLocked}>
                    <option value="nemotron-3.5-asr-streaming-0.6b-Q4_K_M">Nemotron 3.5 Streaming · Q4</option>
                    <option value="nemotron-3.5-asr-streaming-0.6b-Q5_K_M">Nemotron 3.5 Streaming · Q5</option>
                    <option value="nemotron-3.5-asr-streaming-0.6b-Q8_0">Nemotron 3.5 Streaming · Q8</option>
                  </select>
                </div>
              {/if}

              <div class="choice-card" role="radiogroup" aria-label={$t('settings.postStop')}>
                <strong>{$t('settings.postStop')}</strong>
                <label>
                  <input type="radio" checked={effectivePostStop === 'ask'} on:change={() => setPostStopTranscription('ask')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAsk')}</b><small>{$t('settings.postStopAskDesc')}</small></span>
                </label>
                <label>
                  <input type="radio" checked={effectivePostStop === 'auto_improve'} on:change={() => setPostStopTranscription('auto_improve')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAuto')}</b><small>{$t('settings.postStopAutoDesc')}</small></span>
                </label>
                <label>
                  <input type="radio" checked={effectivePostStop === 'keep_quick'} on:change={() => setPostStopTranscription('keep_quick')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopKeep')}</b><small>{$t('settings.postStopKeepDesc')}</small></span>
                </label>
              </div>
            </div>
            </div>
          {:else if activeSection === 'appearance'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.language')}</span>
              <div class="lang-grid" role="radiogroup" aria-label={$t('settings.interfaceLanguage')}>
                {#each UI_LANGUAGES as lang (lang.key)}
                  {@const active = $settings.ui_language === lang.key}
                  <button
                    class="lang-chip"
                    class:active
                    role="radio"
                    aria-checked={active}
                    on:click={() => setUiLanguage(lang.key)}
                  >
                    <span class="lang-native">{lang.label}</span>
                    <span class="lang-check" class:show={active} aria-hidden="true"><Check size={15} strokeWidth={2.5} /></span>
                  </button>                {/each}
              </div>
            </div>

            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.themeStyle')}</span>
                <div class="style-grid" role="radiogroup" aria-label={$t('settings.themeStyle')}>
                  {#each themeStyles as style (style.key)}
                    {@const active = $settings.theme_style === style.key}
                    <button
                      class="style-card"
                      class:active
                      role="radio"
                      aria-checked={active}
                      on:click={() => setThemeStyle(style.key)}
                    >
                      <span class="style-swatch" class:studio={style.key === 'studio'} class:indigo={style.key === 'indigo'} aria-hidden="true"></span>
                      <span class="style-copy">
                        <strong>{$t(style.labelKey)}</strong>
                        <small>{$t(style.descKey)}</small>
                      </span>
                      <span class="style-check" class:show={active} aria-hidden="true"><Check size={15} strokeWidth={2.5} /></span>
                    </button>
                  {/each}
                </div>
              </div>

              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionMotion')}</span>
                <div class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.animations')}</strong>
                    <span>{$t('settings.animationsDesc')}</span>
                  </div>
                  <label class="checkbox compact">
                    <input type="checkbox" checked={$settings.animations !== false} on:change={setAnimations} />
                    {$settings.animations !== false ? $t('common.yes') : $t('common.no')}
                  </label>
                </div>
              </div>


              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionBrightness')}</span>
                <div class="preference-card">
                  <div>
                    <strong>{$t('settings.theme')}</strong>
                    <span>{$t('settings.themeDesc')}</span>
                  </div>
                  <div class="seg" aria-label={$t('settings.theme')}>
                    <button class:active={$settings.theme === 'dark'} on:click={() => setTheme('dark')}>{$t('settings.dark')}</button>
                    <button class:active={$settings.theme === 'light'} on:click={() => setTheme('light')}>{$t('settings.light')}</button>
                  </div>
                </div>
              </div>
            </div>
          {:else if activeSection === 'assistants'}
            <div class="pref-group">
              <p class="assistants-desc">{$t('assistants.desc')}</p>
              {#each mcpClients as client (client.id)}
                <div class="assistants-row" class:connected={client.registered}>
                  <span class="assistants-led" aria-hidden="true"></span>
                  <div class="assistants-copy">
                    <strong>{$t(`assistants.${client.id}`)}</strong>
                    <small>{client.registered ? $t('assistants.registered') : $t('assistants.notRegistered')}</small>
                  </div>
                  {#if client.registered}
                    <button class="btn btn-ghost btn-sm" disabled={mcpBusy === client.id} on:click={() => disconnectMcp(client.id)}>
                      {#if mcpBusy === client.id}<span class="spin"><Loader size={12} /></span>{:else}<Unplug size={13} />{/if}
                      {$t('assistants.disconnect')}
                    </button>
                  {:else}
                    <button class="btn btn-primary btn-sm" disabled={mcpBusy === client.id} on:click={() => connectMcp(client.id)}>
                      {#if mcpBusy === client.id}<span class="spin"><Loader size={12} /></span>{:else}<Plug2 size={13} />{/if}
                      {$t('assistants.connect')}
                    </button>
                  {/if}
                </div>
              {/each}
              <div class="assistants-row manual">
                <button
                  class="manual-toggle"
                  aria-expanded={manualJsonOpen}
                  aria-controls="manual-json-panel"
                  on:click={() => manualJsonOpen = !manualJsonOpen}
                >
                  <Braces size={13} aria-hidden="true" />
                  <span class="manual-copy">{$t('assistants.manualJson')}</span>
                  <small class="manual-hint">{manualJsonOpen ? $t('assistants.manualJsonHide') : $t('assistants.manualJsonShow')}</small>
                  <ChevronDown size={14} class="chev" aria-hidden="true" />
                </button>
                <Expandable open={manualJsonOpen}>
                  <div class="manual-json-panel" id="manual-json-panel">
                    {#if mcpManualJson}
                      <pre>{mcpManualJson}</pre>
                      <button class="btn btn-ghost btn-sm" on:click={copyMcpJson}>
                        {#if mcpJsonCopied}<Check size={13} />{:else}<Copy size={13} />{/if}
                        {mcpJsonCopied ? $t('assistants.manualJsonCopied') : $t('assistants.manualJsonCopy')}
                      </button>
                    {:else}
                      <span class="manual-empty">{$t('assistants.manualJsonEmpty')}</span>
                    {/if}
                  </div>
                </Expandable>
              </div>
            </div>
          {:else}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.sectionRecording')}</span>
                <div class="preference-card">
                  <div>
                    <strong>{$t('settings.recordingFormat')}</strong>
                    <span>{$t('settings.recordingFormatDesc')}</span>
                  </div>
                  <div class="seg recording-format" aria-label={$t('settings.recordingFormat')}>
                    {#each recordingFormats as format}
                      <button
                        class:active={$settings.recording_audio_format === format.key}
                        disabled={modelsLocked}
                        on:click={() => setRecordingAudioFormat(format.key)}
                      >{$t(format.labelKey)}</button>
                    {/each}
                  </div>
                  <small class="format-detail">
                    {$t(recordingFormatDetailKeys[$settings.recording_audio_format] || recordingFormatDetailKeys.opus)}
                  </small>
                </div>
                <div class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.deleteWav')}</strong>
                    <span>{$t('settings.deleteWavDesc')}</span>
                  </div>
                  <label class="checkbox compact">
                    <input type="checkbox" checked={$settings.delete_wav_after} on:change={setDeleteWav} />
                    {$settings.delete_wav_after ? $t('common.yes') : $t('common.no')}
                  </label>
                </div>
                <div class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveTranscript')}</strong>
                    <span>{$t('settings.autoSaveTranscriptDesc')}</span>
                  </div>
                  <label class="checkbox compact">
                    <input type="checkbox" checked={$settings.auto_save_transcript} on:change={setAutoSaveTranscript} />
                    {$settings.auto_save_transcript ? $t('common.yes') : $t('common.no')}
                  </label>
                </div>
                <div class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveSummary')}</strong>
                    <span>{$t('settings.autoSaveSummaryDesc')}</span>
                  </div>
                  <label class="checkbox compact">
                    <input type="checkbox" checked={$settings.auto_save_analysis} on:change={setAutoSaveSummary} />
                    {$settings.auto_save_analysis ? $t('common.yes') : $t('common.no')}
                  </label>
                </div>
              </div>

              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionHotkeys')}</span>
                <label class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStart')}</strong>
                  </div>
                  <input
                    class="text-input hotkey-input"
                    type="text"
                    value={$settings.global_hotkey_start}
                    placeholder="alt+r"
                    disabled={modelsLocked}
                    on:change={setGlobalHotkeyStart}
                  />
                </label>
                <label class="preference-card horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStop')}</strong>
                  </div>
                  <input
                    class="text-input hotkey-input"
                    type="text"
                    value={$settings.global_hotkey_stop}
                    placeholder="alt+s"
                    disabled={modelsLocked}
                    on:change={setGlobalHotkeyStop}
                  />
                </label>
              </div>

              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionUpdates')}</span>
                <div class="preference-card update-card">
                  <div>
                    <strong>{$t('settings.updates')}</strong>
                    <span>{$t('settings.updatesDesc')}</span>
                    {#if $updateStatus.state === 'up_to_date'}
                      <small class="update-result ok">{$t('update.upToDate')}</small>
                    {:else if $updateStatus.state === 'error'}
                      <small class="update-result bad">{$msg($updateStatus.error)}</small>
                    {:else if ['available', 'downloading', 'ready'].includes($updateStatus.state)}
                      <button class="update-link" on:click={openAvailableUpdate}>{$t('update.available', { version: $updateStatus.available_version })}</button>
                    {:else if $updateStatus.state === 'unsupported'}
                      <small class="update-result">{$t('update.installedOnly')}</small>
                    {/if}
                  </div>
                  <div class="update-actions">
                    <label class="checkbox compact">
                      <input type="checkbox" checked={$settings.automatic_update_checks} on:change={setAutomaticUpdateChecks} />
                      {$t('settings.updateAutomatically')}
                    </label>
                    <button class="btn btn-ghost check" on:click={checkForUpdates} disabled={['checking', 'downloading'].includes($updateStatus.state) || $updateStatus.state === 'unsupported'}>
                      {#if $updateStatus.state === 'checking'}<span class="spin"><Loader size={14} /></span>{:else}<RefreshCw size={14} />{/if}
                      {$updateStatus.state === 'checking' ? $t('update.checking') : $t('update.checkNow')}
                    </button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <span class="pref-group-label">{$t('settings.sectionSupport')}</span>
                <div class="preference-card contact-card">
                  <div>
                    <strong>{$t('settings.contactTitle')}</strong>
                    <span>{$t('settings.contactDesc', { name: $settings.contact?.name || '' })}</span>
                  </div>
                  <div class="contact-actions">
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_telegram_contact', 'settings.contactTelegramCopied')}
                      title={$t('settings.contactCopyTelegram')}
                    >
                      <MessageCircle size={18} />
                      <span><strong>Telegram</strong><small>{$settings.contact?.telegram || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_email_contact', 'settings.contactEmailCopied')}
                      title={$t('settings.contactCopyEmail')}
                    >
                      <Mail size={18} />
                      <span><strong>Email</strong><small>{$settings.contact?.email || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <div class="preference-card horizontal run-setup-card">
                  <button class="btn run-setup" on:click={runSetupAgain}>{$t('settings.runSetupAgain')}</button>
                </div>
              </div>
            </div>
          {/if}
          {/key}
        </div>
    </div>
  </Dialog>
{/if}

<style>
  .icon {
    display: inline-flex; align-items: center; justify-content: center;
    background: transparent; color: var(--text-dim); padding: 6px; border-radius: var(--radius-sm);
  }
  .icon:hover { background: var(--bg-elev-2); color: var(--text); }
  .icon:disabled { opacity: 0.35; cursor: default; }
  .icon.danger:hover { color: var(--record-deep); }

  .settings-layout { display: grid; grid-template-columns: 208px minmax(0, 1fr); flex: 1; min-height: 0; }
  /* The nav is the patch-bay strip of the console: every section is a
     channel strip — silk-screened label plus a lamp that lights amber when
     the section is patched (active). Same voice as the CAPTURE / MODE /
     ENGINE fields on the recorder desk. */
  .settings-nav {
    display: flex; flex-direction: column; gap: 4px; padding: 12px;
    background: var(--bg-elev-2); border-right: 1px solid var(--border);
    box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08);
  }
  .settings-nav button {
    display: flex; align-items: center; gap: 10px; width: 100%;
    min-height: 38px; padding: 0 12px;
    color: var(--text-dim); background: transparent; text-align: left; border-radius: var(--radius-sm);
    transition: background 0.15s ease, color 0.15s ease;
  }
  .settings-nav button:hover { background: var(--surface-chip); color: var(--text); }
  .settings-nav button.active {
    color: var(--text); background: var(--bg-elev);
    box-shadow: inset 2px 0 0 var(--accent);
  }
  .settings-nav .led {
    width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%;
    background: var(--border);
    transition: background 0.15s ease, box-shadow 0.15s ease;
  }
  .settings-nav button:hover .led { background: var(--text-dim); }
  .settings-nav button.active .led {
    background: var(--accent);
    box-shadow: 0 0 6px rgba(var(--accent-rgb), 0.9);
  }
  .settings-nav .nav-label {
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    font-weight: var(--font-weight-medium);
    text-transform: uppercase;
    letter-spacing: var(--tracking-label);
    line-height: 1.2;
  }
  /* Layout role only; the quiet entrance comes from the shared .mount-fade
     utility in theme.css (replayed via {#key activeSection}, killed by
     motion-off / prefers-reduced-motion). */
  .tab-body {
    display: flex; flex-direction: column; gap: 13px; max-width: 540px;
  }

  /* Models-tab status strip: one glance at each capability group's state. */
  .status-strip {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px;
  }
  .status-item {
    display: flex; align-items: center; gap: 8px; min-width: 0;
    padding: 9px 10px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); color: var(--text); text-align: left; cursor: pointer;
  }
  .status-item:hover { border-color: var(--accent); }
  .status-item :global(svg.ok) { color: var(--success-text); flex: 0 0 auto; }
  .status-item :global(svg.warn) { color: var(--warning-text); flex: 0 0 auto; }
  .status-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .status-copy strong { font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .status-copy small {
    color: var(--text-dim); font-size: var(--font-size-caption);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .pref-group[hidden], .status-strip[hidden] { display: none; }

  .settings-content { min-width: 0; overflow-y: auto; padding: 20px 22px 24px; }
  .provider-list { display: flex; flex-direction: column; gap: 8px; }
  .provider-item { display: flex; flex-direction: column; }
  .provider-btn {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    width: 100%; padding: 10px 14px; border-radius: var(--radius-sm); text-align: left;
    color: var(--text-dim); background: var(--bg-elev-2);
    border: 1px solid var(--border); font-size: var(--font-size-control);
    cursor: pointer;
    transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .provider-btn:hover { color: var(--text); border-color: var(--accent); }
  .provider-btn.open { color: var(--on-accent); background: var(--accent); border-color: var(--accent); }
  .provider-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .provider-trailing { display: inline-flex; align-items: center; gap: 8px; flex: 0 0 auto; }
  .chev {
    flex: 0 0 auto; color: var(--text-dim);
    transition: transform 0.18s ease, color 0.15s ease;
  }
  .provider-btn:hover .chev { color: var(--text); }
  .provider-btn.open .chev { color: var(--on-accent); transform: rotate(180deg); }
  .active-provider {
    flex: 0 0 auto; padding: 3px 7px; border-radius: var(--radius-full);
    color: var(--success-text); background: var(--surface-chip);
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
  }
  .provider-btn.open .active-provider { color: var(--on-accent); background: rgba(38, 34, 27, 0.14); }
  .provider-panel {
    margin: 8px 0 4px; padding-left: 14px; border-left: 2px solid var(--border);
  }
  .coming-soon {
    padding: 14px 16px; border: 1px dashed var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle); color: var(--text-dim);
    font-size: var(--font-size-body); line-height: 1.5;
  }
  section { display: flex; flex-direction: column; gap: 13px; max-width: 540px; }
  .pref-group { display: flex; flex-direction: column; gap: 10px; }
  .pref-group + .pref-group { margin-top: 8px; }
  .pref-group-label {
    color: var(--text-dim); font-size: var(--font-size-micro);
    font-weight: var(--font-weight-semibold);
    font-family: var(--font-mono);
    text-transform: uppercase; letter-spacing: 0.07em;
  }
  .pref-group-label.local-label { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .section-head { display: flex; justify-content: space-between; align-items: flex-start; }
  .section-head h3 { margin: 0; font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .section-head p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  label { font-size: var(--font-size-control); color: var(--text-dim); }

  .setup-banner {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    padding: 11px 12px; border: 1px solid rgba(var(--accent-rgb), 0.34);
    border-radius: var(--radius-md); background: rgba(var(--accent-rgb), 0.09);
  }
  .setup-banner div { display: flex; flex-direction: column; gap: 2px; }
  .setup-banner strong { font-size: var(--font-size-body); }
  .setup-banner span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .setup-banner button { flex: 0 0 auto; padding: 7px 10px; color: var(--on-accent); background: var(--accent); border-radius: var(--radius-sm); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); }

  .current-model {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 11px 12px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .current-model > div { display: flex; flex-direction: column; min-width: 0; }
  .current-model div > span { color: var(--text-dim); font-size: var(--font-size-micro); text-transform: uppercase; letter-spacing: 0.06em; }
  .current-model strong { margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-body); }
  .current-model small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-dim); font-size: var(--font-size-micro); }
  .model-type { flex: 0 0 auto; padding: 4px 7px; border-radius: var(--radius-full); color: var(--success-text); background: var(--surface-chip); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); }
  .model-type.paid { color: var(--warning-text); }

  .model-toolbar { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; }
  .kind-filter { display: flex; padding: 3px; border-radius: var(--radius-sm); background: var(--bg-elev-2); }
  .kind-filter button { padding: 6px 9px; color: var(--text-dim); background: transparent; border-radius: var(--radius-sm); font-size: var(--font-size-control); }
  .kind-filter button:hover { color: var(--text); }
  .kind-filter button.active { color: var(--on-accent); background: var(--accent); font-weight: var(--font-weight-semibold); }
  .sort-control { display: flex; flex-direction: column; gap: 3px; min-width: 150px; }
  .sort-control select { width: 100%; }

  .search-row, .model-row, .row { display: flex; gap: 7px; align-items: center; }
  .search-row input, .model-row select, .row input, .model-input, .sort-control select {
    min-width: 0; height: 36px; padding: 7px 9px; color: var(--text);
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
    outline: none;
  }
  .search-row input:focus, .model-row select:focus, .row input:focus, .model-input:focus, .sort-control select:focus { border-color: var(--accent); }
  .search-row input, .model-row select, .row input { flex: 1; }
  .search-row .refresh { flex: 0 0 36px; height: 36px; border: 1px solid var(--border); background: var(--bg-elev-2); }
  .field-label { margin-bottom: -8px; }
  .model-input { width: 100%; }
  .model-error { color: var(--warning-text); }
  .catalog-hint { display: flex; flex-wrap: wrap; gap: 6px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .catalog-hint span { padding: 3px 7px; border-radius: var(--radius-full); background: var(--surface-chip); }

  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface-subtle);
    color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4;
  }
  .notice strong { color: var(--text); }
  .notice.warning { border-color: rgba(224, 164, 88, 0.45); background: rgba(224, 164, 88, 0.09); color: var(--warning-text); }
  .notice.warning strong { color: var(--warning-text); }

  .privacy-card, .key-card, .preference-card { padding: 12px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle); }
  .privacy-card { display: grid; grid-template-columns: 1fr auto; gap: 9px 14px; align-items: center; }
  .privacy-card > div, .preference-card > div:first-child { display: flex; flex-direction: column; gap: 2px; }
  .privacy-card strong, .preference-card strong { font-size: var(--font-size-body); }
  .privacy-card span, .preference-card span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .privacy-consent { justify-self: end; white-space: nowrap; }
  .privacy-link { grid-column: 1 / -1; justify-self: start; padding: 0; color: var(--info-text); background: transparent; border-radius: 0; font-size: var(--font-size-control); }
  .privacy-link:hover { text-decoration: underline; }

  .key-card { display: flex; flex-direction: column; gap: 9px; }
  .key-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .key-head > div { display: flex; flex-direction: column; gap: 1px; }
  .key-head strong { font-size: var(--font-size-body); }
  .key-head div span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .saved-badge { flex: 0 0 auto; padding: 3px 7px; color: var(--text-dim); background: var(--surface-chip); border-radius: var(--radius-full); font-size: var(--font-size-micro); }
  .saved-badge.ready { color: var(--success-text); }
  .row .icon { flex: 0 0 34px; height: 34px; border: 1px solid var(--border); background: var(--bg-elev-2); }

  .preference-card { display: flex; flex-direction: column; gap: 12px; }
  .preference-card.horizontal { flex-direction: row; align-items: center; justify-content: space-between; gap: 20px; }
  /* The setup-again action spans the whole card: a wide inert card around a
     small button read as "dead" to clicks aimed at the row center, while
     every neighboring card (contact links, hotkey labels) is interactive
     across its full area. No dead space left to absorb real clicks. */
  .run-setup-card { padding: 6px; }
  .run-setup { flex: 1; width: 100%; }
  .text-input { width: 100%; padding: 8px 12px; }
  .hotkey-input { width: 140px; flex: 0 0 140px; }
  .update-card { align-items: stretch; }
  .update-actions {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px 16px; flex-wrap: wrap;
  }
  .update-actions .checkbox { white-space: nowrap; }
  .update-actions .check { margin-left: auto; }
  .update-link { align-self: flex-start; margin-top: 5px; padding: 0; color: var(--accent-ink); background: transparent; font-size: var(--font-size-control); }
  .update-link:hover { text-decoration: underline; }
  .update-result { display: block; margin-top: 5px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .update-result.ok { color: var(--success-text); }
  .update-result.bad { color: var(--danger-text); }
  .seg { display: flex; gap: 5px; padding: 3px; border-radius: var(--radius-sm); background: var(--bg-elev-2); }
  .seg button { flex: 1; padding: 7px 12px; color: var(--text-dim); background: transparent; border-radius: var(--radius-sm); }
  .seg button.active { color: var(--on-accent); background: var(--accent); font-weight: var(--font-weight-semibold); }
  .lang-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(124px, 1fr));
    gap: 8px;
  }
  .lang-chip {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    min-height: 46px;
    padding: 10px 13px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-subtle);
    color: var(--text-dim);
    text-align: left;
    transition: border-color .18s ease, background .18s ease, color .18s ease, transform .12s ease, box-shadow .2s ease;
  }
  .lang-chip:hover {
    color: var(--text);
    background: var(--surface-chip);
    border-color: var(--accent);
    transform: translateY(-1px);
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.22);
  }
  .lang-chip:active { transform: translateY(0); }
  .lang-chip.active {
    color: var(--on-accent);
    background: var(--accent);
    border-color: var(--accent);
    box-shadow: 0 6px 18px rgba(var(--accent-rgb), 0.32);
  }
  .lang-chip.active:hover { background: var(--accent-hover); border-color: var(--accent-hover); }
  .lang-native { font-size: var(--font-size-body); font-weight: var(--font-weight-medium); line-height: 1.2; }
  .lang-chip.active .lang-native { font-weight: var(--font-weight-semibold); }
  .lang-check { display: inline-flex; opacity: 0; transform: scale(0.5); transition: opacity .18s ease, transform .2s cubic-bezier(0.34, 1.56, 0.64, 1); }
  .lang-check.show { opacity: 1; transform: scale(1); }
  .style-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 8px;
  }
  .style-card {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-subtle);
    color: var(--text);
    text-align: left;
    transition: border-color .18s ease, background .18s ease, transform .12s ease, box-shadow .2s ease;
  }
  .style-card:hover { background: var(--surface-chip); border-color: var(--accent); transform: translateY(-1px); }
  .style-card:active { transform: translateY(0); }
  .style-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
    box-shadow: inset 3px 0 0 var(--accent);
  }
  /* Swatch preview: a fixed surface chip with the style's accent lamp. The
     colors are hardcoded brand previews, so they must not use the live CSS
     variables (which already reflect the active style). */
  .style-swatch {
    width: 40px; height: 40px; flex: 0 0 40px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    position: relative; overflow: hidden;
  }
  .style-swatch.studio { background: #17140f; }
  .style-swatch.indigo { background: #0f1115; }
  .style-swatch::before {
    content: ''; position: absolute; left: 5px; right: 5px; top: 5px; height: 12px;
    border-radius: 3px;
  }
  .style-swatch.studio::before { background: #f2b34a; }
  .style-swatch.indigo::before { background: #6366f1; }
  .style-swatch::after {
    content: ''; position: absolute; left: 5px; right: 5px; bottom: 5px; height: 7px;
    border-radius: 3px;
  }
  .style-swatch.studio::after { background: #29241c; }
  .style-swatch.indigo::after { background: #1a1d24; }
  .style-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .style-copy strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); line-height: 1.2; }
  .style-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.35; }
  .style-check { display: inline-flex; opacity: 0; transform: scale(0.5); transition: opacity .18s ease, transform .2s cubic-bezier(0.34, 1.56, 0.64, 1); color: var(--accent-ink); }
  .style-check.show { opacity: 1; transform: scale(1); }
  .recording-format button { min-width: 0; }
  .format-detail { color: var(--text-dim); font-size: var(--font-size-caption); }
  .contact-card { margin-top: 2px; }
  .contact-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .contact-link {
    display: flex; align-items: center; gap: 9px; min-width: 0; padding: 9px 10px;
    color: var(--text); background: var(--bg-elev-2); border: 1px solid var(--border);
    border-radius: var(--radius-sm); text-align: left;
  }
  .contact-link:hover { color: var(--accent-ink); border-color: var(--accent); }
  .contact-link > span { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 1px; }
  .contact-link :global(.copy-glyph) { flex: 0 0 auto; color: var(--text-dim); }
  .assistants-desc { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; margin: 0 0 10px; }
  .assistants-row {
    display: flex; align-items: center; gap: 10px; min-width: 0;
    padding: 10px 12px; margin-bottom: 8px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .assistants-row:last-child { margin-bottom: 0; }
  .assistants-led {
    width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%;
    background: var(--border);
    transition: background 0.15s ease, box-shadow 0.15s ease;
  }
  .assistants-row.connected .assistants-led {
    background: var(--success-text);
    box-shadow: 0 0 5px color-mix(in srgb, var(--success-text) 70%, transparent);
  }
  .assistants-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
  .assistants-copy strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .assistants-copy small { color: var(--text-dim); font-size: var(--font-size-caption); }
  /* Manual-JSON card: a toggle header (provider-accordion style) that expands
     into a JSON panel with a labeled copy action, so the action is discoverable
     and the raw JSON stays tucked away until needed. */
  .assistants-row.manual { flex-direction: column; align-items: stretch; gap: 0; padding: 6px; }
  .manual-toggle {
    display: flex; align-items: center; gap: 9px; width: 100%; padding: 7px 9px;
    background: none; border: 0; border-radius: var(--radius-sm); cursor: pointer;
    color: var(--text); font-size: var(--font-size-control); text-align: left;
  }
  .manual-toggle:hover { background: var(--bg-elev-2); }
  .manual-toggle :global(svg) { flex: 0 0 auto; color: var(--text-dim); }
  .manual-toggle .chev { margin-left: auto; transition: transform 0.18s ease; }
  .manual-toggle[aria-expanded="true"] .chev { transform: rotate(180deg); }
  .manual-copy { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .manual-hint { flex: 0 0 auto; color: var(--text-dim); font-size: var(--font-size-caption); }
  .manual-json-panel { display: flex; flex-direction: column; gap: 9px; padding: 9px; }
  .manual-json-panel pre {
    margin: 0; padding: 9px 11px; overflow-x: auto;
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
    color: var(--text); font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.5;
  }
  .manual-json-panel .btn { align-self: flex-end; }
  .manual-empty { color: var(--text-dim); font-size: var(--font-size-caption); }
  .contact-link strong { font-size: var(--font-size-control); }
  .contact-link small { overflow: hidden; color: var(--text-dim); font-size: var(--font-size-micro); text-overflow: ellipsis; white-space: nowrap; }

  .hint { font-size: var(--font-size-caption); color: var(--text-dim); }
  .device-card {
    display: flex; flex-direction: column; gap: 8px; padding: 11px 13px;
    border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle);
  }
  .device-copy { display: flex; flex-direction: column; gap: 2px; }
  .device-copy span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .device-control { display: flex; align-items: center; gap: 8px; color: var(--accent-ink); }
  .device-control .text-input { color: var(--text); }
  .device-warning { color: var(--warning-text); font-size: var(--font-size-caption); }
  .checkbox { display: flex; gap: 7px; align-items: center; color: var(--text); font-size: var(--font-size-control); }
  .checkbox input { accent-color: var(--accent); }
  .checkbox.compact { flex: 0 0 auto; }
  .live-hint { color: var(--warning-text); }
  .live-interval { display: flex; align-items: center; gap: 10px; }
  .live-interval input[type="range"] { flex: 1; accent-color: var(--accent); }
  .live-interval-num {
    width: 72px; height: 36px; padding: 7px 9px; color: var(--text);
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm); outline: none;
  }
  .live-interval-num:focus { border-color: var(--accent); }
  .live-interval-unit { color: var(--text-dim); font-size: var(--font-size-control); }
  .live-quality-warning { margin-top: -2px; }
  .actions { display: flex; gap: 8px; padding-top: 2px; }
  .custom-model-actions { padding-top: 0; }
  .custom-model-actions .check { gap: 7px; }
  .save { padding: 8px 12px; }
  .check { padding: 8px 12px; }
  .save:disabled, .check:disabled { opacity: 0.55; cursor: default; }
  .status { display: flex; align-items: center; gap: 6px; min-height: 16px; font-size: var(--font-size-control); }
  .status.ok { color: var(--success-text); }
  .status.bad { color: var(--danger-text); }
  .spin { display: inline-flex; }

  @media (max-width: 680px) {
    .settings-layout { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
    .settings-nav { flex-direction: row; overflow-x: auto; border-right: 0; border-bottom: 1px solid var(--border); }
    .settings-nav button { justify-content: center; min-height: 36px; padding: 0 12px; flex: 0 0 auto; }
    .settings-nav button.active { box-shadow: inset 0 -2px 0 var(--accent); }
    .settings-content { padding: 16px; }
    .model-toolbar { align-items: stretch; flex-direction: column; }
    .kind-filter button { flex: 1; }
    .preference-card.horizontal { align-items: flex-start; flex-direction: column; }
    .contact-actions { grid-template-columns: 1fr; }
  }

  .models-total {
    flex: none; font-size: var(--font-size-caption); color: var(--text-dim);
    background: var(--surface-chip); border: 1px solid var(--border);
    border-radius: var(--radius-sm); padding: 6px 10px; font-variant-numeric: tabular-nums;
  }
  .model-group { display: flex; flex-direction: column; gap: 8px; }
  .model-group-label {
    display: flex; align-items: baseline; gap: 8px;
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
    font-family: var(--font-mono);
    letter-spacing: 0.08em; text-transform: uppercase; color: var(--text-dim);
  }
  .model-group-label em { font-style: normal; font-weight: var(--font-weight-medium); letter-spacing: 0; text-transform: none; color: var(--text-dim); opacity: 0.75; }
  .model-card {
    display: flex; flex-direction: column; gap: 6px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle); padding: 11px 13px;
    transition: border-color 0.15s ease, transform 0.15s ease;
  }
  .model-card:hover { border-color: var(--accent); transform: translateY(-1px); }
  .model-card.active { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.07); box-shadow: inset 3px 0 0 var(--accent); }
  .model-line { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .model-name-wrap { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
  .model-name { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .model-active {
    display: inline-flex; align-items: center; gap: 5px;
    color: var(--text-dim); font-size: var(--font-size-micro);
    font-weight: var(--font-weight-medium); letter-spacing: 0.05em; text-transform: uppercase;
  }
  .model-active .led {
    width: 6px; height: 6px; border-radius: 50%; flex: 0 0 auto;
    background: var(--accent); box-shadow: 0 0 5px rgba(var(--accent-rgb), 0.8);
  }
  .model-size { font-size: var(--font-size-control); color: var(--text-dim); font-variant-numeric: tabular-nums; text-align: right; }
  .model-size small { display: block; font-size: var(--font-size-micro); opacity: 0.7; }
  .model-desc { margin: 0; font-size: var(--font-size-caption); color: var(--text-dim); line-height: var(--line-height-body); }
  .model-meters { display: flex; gap: 16px; font-size: var(--font-size-micro); letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-dim); }
  .model-meters span { display: inline-flex; align-items: center; gap: 6px; }
  .dots { display: inline-flex; gap: 3px; }
  .dots i { width: 6px; height: 6px; border-radius: 50%; background: var(--border); }
  .dots i.filled { background: var(--accent); }
  .model-actions { display: flex; align-items: center; gap: 8px; }
  .model-progress { display: flex; flex-direction: column; gap: 5px; }
  .meter { height: 6px; overflow: hidden; border-radius: var(--radius-full); background: rgba(var(--track-rgb), 0.16); }
  .meter > span { display: block; height: 100%; border-radius: inherit; background: var(--accent); transition: width 0.2s linear; }
  .model-progress-meta { display: flex; justify-content: space-between; font-size: var(--font-size-caption); color: var(--text-dim); font-variant-numeric: tabular-nums; }
  button.linkish { background: none; border: 0; padding: 0; color: var(--accent-ink); font-size: var(--font-size-caption); cursor: pointer; text-decoration: underline dotted; }
  button.linkish:hover { color: var(--accent); }
  button:disabled { opacity: 0.45; cursor: not-allowed; }

  .templates-manage-row {
    display: flex; align-items: center; gap: 10px; margin-top: 6px;
  }
  .templates-manage-row .hint { font-size: var(--font-size-caption); }
  .choice-card { padding: 12px; display: flex; flex-direction: column; gap: 9px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--card-bg); }
  .choice-card > label { display: flex; align-items: flex-start; gap: 9px; cursor: pointer; }
  .choice-card > label span { display: flex; flex-direction: column; gap: 2px; }
  .choice-card b { font-size: var(--font-size-control); }
  .choice-card small { color: var(--text-dim); font-size: var(--font-size-caption); }
</style>
