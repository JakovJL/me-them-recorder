<script>
  import { settingsOpen, settings, updateDialogOpen, updateStatus, modelsState, modelDownload, recState, transcriptionState, analysisState, questionState, desiredSettingsSection, glossaryTemplates, guideState } from '../lib/store.js';
  import { call, showToast, setUiLanguage as callSetUiLanguage, applyTheme, applyThemeStyle } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
import { copyText } from '../lib/clipboard.js';  import { t, msg, UI_LANGUAGES, applyLocale } from '../lib/i18n.svelte.js';
  import { mask, formatBytes } from '../lib/format.js';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import GlossaryHubDialog from './GlossaryHubDialog.svelte';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import Expandable from './Expandable.svelte';
  import { modelCapabilityReadiness, nativeModelLabel } from '../lib/local-models.js';
  import { effectivePostStopChoice } from '../lib/transcription.js';
  import { SETTINGS_NAV, settingsNavIndex } from '../lib/settings-nav.js';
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
  // Row index of the active section for the left menu's sliding tonal plate.
  $: navIndex = settingsNavIndex(activeSection);
  // The dialog header shows the active section as a console path
  // (SETTINGS → MODELS) so you always know which bay you are in.
  $: sectionLabel = $t(SETTINGS_NAV[navIndex].labelKey);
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
    { key: 'groq', label: 'Groq' },
    { key: 'cerebras', label: 'Cerebras' },
    { key: 'openai', label: 'OpenAI' },
    { key: 'deepseek', label: 'DeepSeek API' },
    { key: 'ollama', label: 'Ollama' },
    { key: 'custom', label: 'Custom API' },
  ];
  let groq = '';
  let hf = '';
  let openrouter = '';
  let cerebras = '';
  let groqReal = '';
  let hfReal = '';
  let openrouterReal = '';
  let cerebrasReal = '';
  let showGroq = false;
  let showHf = false;
  let showOpenrouter = false;
  let showCerebras = false;
  let saving = false;
  let groqStatus = null;
  let hfStatus = null;
  let openrouterStatus = null;
  let cerebrasStatus = null;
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
  $: customModelOptions = [
    ...(!customModelsLoaded && customApiModel
      ? [{ value: customApiModel, label: customApiModel }]
      : !customModelsLoaded
        ? [{ value: '', label: $t('settings.loadModelsFirst') }]
        : []),
    ...customModels.map((model) => ({
      value: model.id,
      label: model.name === model.id ? model.id : `${model.name} — ${model.id}`,
    })),
  ];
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
  // The catalog snapshot mixes streaming Nemotron quants and offline native
  // GGUFs; each list is rendered in its own group with its own active id.
  $: nativeEngine = $settings.engine === 'native';
  $: streamingLiveModels = liveModels.filter((model) => model.streaming !== false);
  $: nativeLiveModels = liveModels.filter((model) => model.streaming === false);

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
      cerebras: Boolean(cerebrasReal),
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
    cerebrasReal = (c && c.CEREBRAS_API_KEY) || '';
    groq = '';
    hf = '';
    openrouter = '';
    cerebras = '';
    customApiKey = '';
    showGroq = false;
    showHf = false;
    showOpenrouter = false;
    showCerebras = false;
    showCustomApiKey = false;
    activeSection = pendingSection || 'models';
    activeProvider = null;
    modelSearch = '';
    modelKind = 'all';
    modelSort = 'name';
    openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
    groqAnalysisModel = $settings.groq_analysis_model || '';
    cerebrasModel = $settings.cerebras_model || '';
    cerebrasReasoningEffort = $settings.cerebras_reasoning_effort || 'medium';
    customApiBaseUrl = $settings.custom_api_base_url || '';
    customApiModel = $settings.custom_api_model || '';
    customModels = [];
    customModelsLoaded = false;
    customError = '';
    syncOpenrouterModelChoice();
    await loadOpenrouterModels(false);
    await loadGroqModels();
    await loadCerebrasModels();
  }
  $: if ($settingsOpen) load();

  function setStatus(payload) {
    groqStatus = (groq || groqReal) && payload?.groq ? payload.groq : null;
    hfStatus = (hf || hfReal) && payload?.hf ? payload.hf : null;
    openrouterStatus = (openrouter || openrouterReal) && payload?.openrouter
      ? payload.openrouter : null;
    cerebrasStatus = (cerebras || cerebrasReal) && payload?.cerebras
      ? payload.cerebras : null;
  }

  async function saveKeys() {
    if (saving) return;
    saving = true;
    groqStatus = hfStatus = openrouterStatus = cerebrasStatus = null;
    const r = await call('save_credentials', groq, hf, openrouter, cerebras);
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
    if (cerebras) cerebrasReal = cerebras;
    const okAll = (!groqReal || r.groq.ok)
      && (!hfReal || r.hf.ok)
      && (!openrouterReal || r.openrouter.ok)
      && (!cerebrasReal || r.cerebras.ok);
    showToast(okAll ? $t('settings.keysSaved') : $t('settings.keysSavedIssues'), okAll ? 'ok' : 'warn');
  }

  async function checkOnly() {
    if (saving) return;
    saving = true;
    const r = await call('verify_credentials', groq, hf, openrouter, cerebras);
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
      else if (name === 'CEREBRAS_API_KEY') { cerebras = ''; cerebrasReal = ''; cerebrasStatus = null; }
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
  function revealCerebras() {
    showCerebras = !showCerebras;
    if (showCerebras && !cerebras && cerebrasReal) cerebras = cerebrasReal;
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

  async function useGroq() {
    const save = await call('set_groq_analysis_model', groqAnalysisModel);
    if (!save?.ok) {
      showToast(save?.error ? $msg(save.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    const r = await call('set_analysis_provider', 'groq');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({
      ...s,
      analysis_provider: 'groq',
      groq_analysis_model: groqAnalysisModel,
    }));
    showToast($t('settings.groqSelected'), 'ok');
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

  async function useCerebras() {
    const save = await call('set_cerebras_analysis_model', cerebrasModel);
    if (!save?.ok) {
      showToast(save?.error ? $msg(save.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    const effort = await call('set_cerebras_reasoning_effort', cerebrasReasoningEffort);
    if (!effort?.ok) {
      showToast(effort?.error ? $msg(effort.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    const r = await call('set_analysis_provider', 'cerebras');
    if (!r?.ok) {
      showToast(r?.error ? $msg(r.error) : $t('settings.saveError', { error: '' }), 'error');
      return;
    }
    settings.update((s) => ({
      ...s,
      analysis_provider: 'cerebras',
      cerebras_model: cerebrasModel,
      cerebras_reasoning_effort: cerebrasReasoningEffort,
    }));
    showToast($t('settings.cerebrasSelected'), 'ok');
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

  function setGlossaryAutoApply(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, glossary_auto_apply: checked }));
    call('set_glossary_auto_apply', checked);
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

  // ---- glossary ------------------------------------------------------------
  // Editing lives in the shared hub (GlossaryHubDialog); the Transcription
  // panel keeps only a summary card and the entry point.
  let glossaryHubOpen = false;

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
        <nav class="settings-nav" style="--nav-active: {navIndex}" aria-label={$t('sidebar.nav')}>
          {#each SETTINGS_NAV as section (section.key)}
            <button
              class:active={activeSection === section.key}
              on:click={() => {
                activeSection = section.key;
                if (section.key === 'assistants') refreshMcp();
              }}
              aria-current={activeSection === section.key ? 'page' : undefined}
            >
              <i class="lamp" aria-hidden="true"></i>
              <span class="eyebrow">{$t(section.labelKey)}</span>
            </button>
          {/each}
        </nav>

        <div class="settings-content">
          {#key activeSection}
          {#if activeSection === 'models' || activeSection === 'ai'}
            <div class="tab-body mount-fade">
            <div class="status-strip" hidden={activeSection === 'ai'}>
              <button class="status-item panel" on:click={() => scrollToGroup('models-recognition')}>
                {#if recognitionOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusRecognition')}</strong>
                  <small class="hint">{recognitionLabel}</small>
                </span>
              </button>
              <button class="status-item panel" on:click={() => scrollToGroup('models-live')}>
                {#if liveOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusLive')}</strong>
                  <small class="hint">{liveLabel}</small>
                </span>
              </button>
              <button class="status-item panel" on:click={() => scrollToGroup('models-speakers')}>
                {#if speakersOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusSpeakers')}</strong>
                  <small class="hint">{speakersLabel}</small>
                </span>
              </button>
              <button class="status-item panel" on:click={() => activeSection = 'ai'}>
                {#if aiOk}<CheckCircle2 size={15} class="ok" />{:else}<AlertTriangle size={15} class="warn" />{/if}
                <span class="status-copy">
                  <strong>{$t('settings.statusAI')}</strong>
                  <small class="hint">{aiLabel}</small>
                </span>
              </button>
            </div>
            <div class="pref-group" id="models-live" hidden={activeSection === 'ai'}>
              <span class="eyebrow strong pref-group-label local-label">
                {$t('settings.liveResources')}
                <span class="models-total">{$t('settings.localModelsTotal', { bytes: formatBytes(liveStreaming.total_bytes || 0, $t) })}</span>
              </span>
              <span class="hint">{$t('settings.liveResourcesDesc')}</span>
              {#if liveStreaming.cache_path}<p class="hint">{liveStreaming.cache_path}</p>{/if}

              {#if $settings.live_transcription || nativeEngine}
              <div class="model-group">
                <span class="eyebrow strong model-group-label">{$t('settings.liveRuntime')}</span>
                <div class="model-card panel" class:active={liveStreaming.runtime?.ready}>
                  <div class="model-line">
                    <span class="model-name-wrap">
                      <span class="model-name">transcribe.cpp · {liveStreaming.runtime?.version || 'protocol 1'}</span>
                      {#if liveStreaming.runtime?.ready}
                        <span class="eyebrow model-active"><i class="lamp accent"></i>{$t('settings.localModelsOnDisk')}</span>
                      {:else}
                        <small>{$t('settings.localModelsNotDownloaded')}</small>
                      {/if}
                    </span>
                    {#if liveDownload?.component === 'runtime' && liveDownload.state === 'running'}
                      <button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>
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

              {#if $settings.live_transcription}
              <div class="model-group">
                <span class="eyebrow strong model-group-label">{$t('settings.liveModelsGroup')}<em>{$t('settings.liveModelsHint')}</em></span>
                {#each streamingLiveModels as model (model.id)}
                  {@const active = model.id === $settings.live_streaming_model}
                  {@const currentDownload = liveDownload?.component === model.id ? liveDownload : null}
                  <div class="model-card panel" class:active>
                    <div class="model-line">
                      <span class="model-name-wrap">
                        <span class="model-name">Nemotron 3.5 Streaming · {model.quant.replace('_K_M', '').replace('_0', '')}</span>
                        {#if active}<span class="eyebrow model-active model-badge-live"><i class="lamp accent"></i>{$t('settings.badgeLive')}</span>{/if}
                        <small>{model.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')} · {formatBytes(model.download_bytes, $t)} · {model.license}</small>
                      </span>
                    </div>
                    <div class="eyebrow model-meters">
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
                        {#if currentDownload.state === 'running'}<button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>{/if}
                      </div>
                    {/if}
                    <div class="model-actions">
                      {#if model.downloaded}
                        <button class="btn btn-danger" on:click={() => deleteLiveModel(model)} disabled={modelsLocked}><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
                      {:else}
                        <button class="btn btn-primary save" on:click={() => downloadLiveModel(model.id)} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                      {/if}
                    </div>
                  </div>
                {/each}
              </div>
              {/if}

              <div class="model-group">
                <span class="eyebrow strong model-group-label">{$t('sidebar.modelGroupNative')}<em>{$t('settings.liveModelsHint')}</em></span>
                {#each nativeLiveModels as model (model.id)}
                  {@const active = model.id === $settings.native_model}
                  {@const currentDownload = liveDownload?.component === model.id ? liveDownload : null}
                  <div class="model-card panel" class:active>
                    <div class="model-line">
                      <span class="model-name-wrap">
                        <span class="model-name">{nativeModelLabel(model)}</span>
                        <small>{model.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')} · {formatBytes(model.download_bytes, $t)} · {model.license}</small>
                      </span>
                    </div>
                    <div class="eyebrow model-meters">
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
                        {#if currentDownload.state === 'running'}<button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>{/if}
                      </div>
                    {/if}
                    <div class="model-actions">
                      {#if model.downloaded}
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
              <span class="eyebrow strong pref-group-label">{$t('settings.aiModels')}</span>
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
                        <span class="status-pill ok active-provider">{$t('settings.activeProvider')}</span>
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
                    <span class="hint">{$t('settings.modelForSummary')}</span>
                  </div>
                  <button class="btn btn-primary" on:click={() => activeSection = 'keys'}>{$t('settings.apiKeys')}</button>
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
                    : $t('settings.useProvider')}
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

              {#if !groqReal}
                <div class="setup-banner">
                  <div>
                    <strong>{$t('settings.groqKeyNeededTitle')}</strong>
                    <span class="hint">{$t('settings.groqKeyNeededDesc')}</span>
                  </div>
                  <button class="btn btn-primary" on:click={() => activeSection = 'keys'}>{$t('settings.apiKeys')}</button>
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
                  on:change={(e) => (groqAnalysisModel = e.detail)}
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
                  disabled={groqModelsLoading || !groqModelsLoaded || !groqAnalysisModel}
                >
                  <Check size={16} />
                  {$settings.analysis_provider === 'groq'
                    ? $t('settings.saveAndUse')
                    : $t('settings.useProvider')}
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

              {#if !cerebrasReal}
                <div class="setup-banner">
                  <div>
                    <strong>{$t('settings.cerebrasKeyNeededTitle')}</strong>
                    <span class="hint">{$t('settings.cerebrasKeyNeededDesc')}</span>
                  </div>
                  <button class="btn btn-primary" on:click={() => activeSection = 'keys'}>{$t('settings.apiKeys')}</button>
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
                  on:change={(e) => (cerebrasModel = e.detail)}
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
                  on:change={(e) => (cerebrasReasoningEffort = e.detail)}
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
                  disabled={cerebrasModelsLoading || !cerebrasModelsLoaded || !cerebrasModel}
                >
                  <Check size={16} />
                  {$settings.analysis_provider === 'cerebras'
                    ? $t('settings.saveAndUse')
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

              <label class="eyebrow field-label" for="custom-api-url">{$t('settings.customApiBaseUrl')}</label>
              <input
                id="custom-api-url"
                class="input model-input"
                bind:value={customApiBaseUrl}
                on:input={() => { customModelsLoaded = false; customError = ''; }}
                placeholder="http://127.0.0.1:11434/v1"
              />
              <span class="hint">{$t('settings.customApiBaseUrlHint')}</span>

              <label class="eyebrow field-label" for="custom-api-key">{$t('settings.customApiKey')}</label>
              <div class="row">
                <input
                  id="custom-api-key"
                  class="input"
                  type={showCustomApiKey ? 'text' : 'password'}
                  bind:value={customApiKey}
                  on:input={() => { customModelsLoaded = false; customError = ''; }}
                  placeholder={customApiKeyReal ? mask(customApiKeyReal) : $t('settings.customApiKeyOptional')}
                />
                <button class="btn btn-icon reveal" on:click={revealCustomApiKey} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                  {#if showCustomApiKey}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                </button>
                <button
                  class="btn btn-icon danger"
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

              <label class="eyebrow field-label" for="custom-api-model">{$t('settings.selectModel')}</label>
              <div class="model-row">
                <Dropdown
                  id="custom-api-model"
                  value={customApiModel}
                  options={customModelOptions}
                  disabled={!customModelsLoaded || customModelsLoading}
                  ariaLabel={$t('settings.selectModel')}
                  on:change={(e) => (customApiModel = e.detail)}
                />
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

            <div class="pref-group" id="models-local" hidden={activeSection === 'ai'}>
              <span class="eyebrow strong pref-group-label local-label">{$t('settings.localModels')}<span class="models-total">{$t('settings.localModelsTotal', { bytes: formatBytes($modelsState.total_bytes, $t) })}</span></span>
              <span class="hint">{$t('settings.localModelsDesc')}</span>
              <p class="hint">{$modelsState.cache_path}</p>

              <div class="device-card panel">
                <div class="device-copy">
                  <strong>{$t('settings.localDevice')}</strong>
                  <span class="hint">{$t('settings.localDeviceDesc')}</span>
                  <span class="hint">{$t('settings.localDeviceDetected', {
                    device: runtimeInfo.nvidia_gpu
                      ? $t('settings.localDeviceCuda')
                      : $t('settings.localDeviceCpu'),
                  })}</span>
                </div>
                <div class="device-control">
                  <Cpu size={17} aria-hidden="true" />
                  <Dropdown
                    value={$settings.local_device || 'auto'}
                    options={[
                      { value: 'auto', label: $t('settings.localDeviceAuto') },
                      { value: 'cuda', label: $t('settings.localDeviceCuda') },
                      { value: 'cpu', label: $t('settings.localDeviceCpu') },
                    ]}
                    disabled={modelsLocked}
                    ariaLabel={$t('settings.localDevice')}
                    on:change={(e) => setLocalDevice(e.detail)}
                  />
                </div>
                {#if ($settings.local_device || 'auto') === 'cpu'}
                  <span class="hint warn device-warning">{$t('settings.localDeviceCpuWarning')}</span>
                {/if}
              </div>

              <div class="model-group" id="models-recognition">
                <span class="eyebrow strong model-group-label">{$t('settings.localModelsWhisperGroup')}<em>{$t('settings.localModelsWhisperHint')}</em></span>
                {#each whisperModels as m (m.id)}
                  {@const isActive = m.size_id === $modelsState.active_whisper}
                  {@const dl = activeDownload && activeDownload.model_id === m.id ? activeDownload : null}
                  {@const failed = downloadError && downloadError.model_id === m.id ? downloadError : null}
                  <div class="model-card panel" class:active={isActive}>
                    <div class="model-line">
                      <span class="model-name-wrap">
                        <span class="model-name">{m.name}</span>
                        {#if isActive && m.downloaded}
                          <span class="eyebrow model-active model-badge-recognition"><i class="lamp accent"></i>{$t('settings.badgeRecognition')}</span>
                        {/if}
                      </span>
                      <span class="model-size">
                        {formatBytes(m.downloaded ? m.disk_bytes : m.approx_bytes, $t)}
                        <small>{m.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
                      </span>
                    </div>
                    <p class="hint model-desc">{$t(m.desc_key)}</p>
                    <div class="eyebrow model-meters">
                      <span>{$t('settings.localModelsMeterSpeed')}<span class="dots">{#each meterDots(m.speed) as filled}<i class:filled></i>{/each}</span></span>
                      <span>{$t('settings.localModelsMeterAccuracy')}<span class="dots">{#each meterDots(m.accuracy) as filled}<i class:filled></i>{/each}</span></span>
                    </div>
                    {#if dl}
                      <div class="model-progress">
                        <div class="progress"><span class="progress-fill" style="width: {dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0}%"></span></div>
                        <div class="model-progress-meta">
                          <span>{$t('settings.localModelsProgress', { percent: dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0, done: formatBytes(dl.done_bytes, $t), total: formatBytes(dl.total_bytes, $t), speed: downloadSpeedText(dl) })}</span>
                          <button class="btn-link" on:click={cancelLocalModelDownload}>{$t('settings.localModelsCancel')}</button>
                        </div>
                      </div>
                    {:else if failed}
                      <div class="notice warn">
                        <strong>{$msg(failed.error, 'error.modelDownloadFailed')}</strong>
                        <span><button class="btn-link" on:click={() => downloadLocalModel(m.id)}>{$t('settings.localModelsRetry')}</button></span>
                      </div>
                    {:else}
                      <div class="model-actions">
                        {#if m.downloaded}
                          <button
                            class="btn btn-danger"
                            on:click={() => deleteLocalModel(m)}
                            disabled={isActive || modelsLocked}
                            title={isActive ? $t('settings.localModelsDeleteActiveTip') : undefined}
                          ><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
                        {:else}
                          <button class="btn btn-primary save" on:click={() => downloadLocalModel(m.id)} disabled={modelsLocked}>{$t('settings.localModelsDownload')}</button>
                        {/if}
                      </div>
                    {/if}
                  </div>
                {/each}
              </div>

              <div class="model-group" id="models-speakers">
                <span class="eyebrow strong model-group-label">{$t('settings.localModelsPyannoteGroup')}<em>{$t('settings.localModelsPyannoteHint')}</em></span>
                {#each pyannoteModels as m (m.id)}
                  {@const dl = activeDownload && activeDownload.model_id === m.id ? activeDownload : null}
                  {@const failed = downloadError && downloadError.model_id === m.id ? downloadError : null}
                  {@const gated = !m.downloaded && !$modelsState.has_hf_token}
                  <div class="model-card panel">
                    <div class="model-line">
                      <span class="model-name">{m.name}</span>
                      <span class="model-size">
                        {formatBytes(m.downloaded ? m.disk_bytes : m.approx_bytes, $t)}
                        <small>{m.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
                      </span>
                    </div>
                    <p class="hint model-desc">{$t(m.desc_key)}</p>
                    {#if gated}
                      <div class="notice warn">
                        <strong>{$t('settings.localModelsHfGate')}</strong>
                        <span><button class="btn-link" on:click={goToKeys}>{$t('settings.localModelsHfGateAction')}</button></span>
                      </div>
                    {:else if dl}
                      <div class="model-progress">
                        <div class="progress"><span class="progress-fill" style="width: {dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0}%"></span></div>
                        <div class="model-progress-meta">
                          <span>{$t('settings.localModelsProgress', { percent: dl.total_bytes ? Math.min(100, Math.round(dl.done_bytes / dl.total_bytes * 100)) : 0, done: formatBytes(dl.done_bytes, $t), total: formatBytes(dl.total_bytes, $t), speed: downloadSpeedText(dl) })}</span>
                          <button class="btn-link" on:click={cancelLocalModelDownload}>{$t('settings.localModelsCancel')}</button>
                        </div>
                      </div>
                    {:else if failed}
                      <div class="notice warn">
                        <strong>{$msg(failed.error, 'error.modelDownloadFailed')}</strong>
                        <span><button class="btn-link" on:click={() => downloadLocalModel(m.id)}>{$t('settings.localModelsRetry')}</button></span>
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

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>OpenRouter</strong><span class="hint">{$t('settings.openrouterDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(openrouterReal)}>{openrouterReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="openrouter" class="input" type={showOpenrouter ? 'text' : 'password'} bind:value={openrouter} placeholder={openrouterReal ? mask(openrouterReal) : 'sk-or-v1-…'} />
                  <button class="btn btn-icon reveal" on:click={revealOpenrouter} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showOpenrouter}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('OPENROUTER_API_KEY')} disabled={!openrouterReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if openrouterStatus || saving}
                  <div class="status" class:ok={openrouterStatus?.ok} class:bad={openrouterStatus && !openrouterStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if openrouterStatus?.ok}<Check size={14} />{:else if openrouterStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(openrouterStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Groq</strong><span class="hint">{$t('settings.groqDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(groqReal)}>{groqReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="groq" class="input" type={showGroq ? 'text' : 'password'} bind:value={groq} placeholder={groqReal ? mask(groqReal) : 'gsk_…'} />
                  <button class="btn btn-icon reveal" on:click={revealGroq} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showGroq}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('GROQ_API_KEY')} disabled={!groqReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if groqStatus || saving}
                  <div class="status" class:ok={groqStatus?.ok} class:bad={groqStatus && !groqStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if groqStatus?.ok}<Check size={14} />{:else if groqStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(groqStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Cerebras</strong><span class="hint">{$t('settings.cerebrasDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(cerebrasReal)}>{cerebrasReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="cerebras" class="input" type={showCerebras ? 'text' : 'password'} bind:value={cerebras} placeholder={cerebrasReal ? mask(cerebrasReal) : 'csk-…'} />
                  <button class="btn btn-icon reveal" on:click={revealCerebras} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showCerebras}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('CEREBRAS_API_KEY')} disabled={!cerebrasReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
                </div>
                {#if cerebrasStatus || saving}
                  <div class="status" class:ok={cerebrasStatus?.ok} class:bad={cerebrasStatus && !cerebrasStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if cerebrasStatus?.ok}<Check size={14} />{:else if cerebrasStatus}<X size={14} />{/if}
                    {saving ? $t('settings.verifying') : $msg(cerebrasStatus.message)}
                  </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Hugging Face</strong><span class="hint">{$t('settings.huggingfaceDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(hfReal)}>{hfReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="hf" class="input" type={showHf ? 'text' : 'password'} bind:value={hf} placeholder={hfReal ? mask(hfReal) : 'hf_…'} />
                  <button class="btn btn-icon reveal" on:click={revealHf} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showHf}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('HF_TOKEN')} disabled={!hfReal} aria-label={$t('settings.keyDeleted')} title={$t('settings.keyDeleted')}><Trash2 size={16} /></button>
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
              <span class="eyebrow strong pref-group-label">{$t('settings.sectionSpeakers')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.meNameLabel')}</strong>
                    <span class="hint">{$t('settings.meNameDesc')}</span>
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
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionGlossary')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.glossaryGlobal')}</strong>
                    <span class="hint">{$t('settings.glossaryDesc')}</span>
                  </div>
                  <GlossaryCounter entries={$settings.glossary || []} />
                  <div class="templates-manage-row">
                    <button class="btn btn-ghost" on:click={() => (glossaryHubOpen = true)}>
                      <Layers3 size={15} />{$t('glossary.manage')}
                    </button>
                    <span class="hint">
                      {$glossaryTemplates.length
                        ? $t('templates.templatesCount', { count: $glossaryTemplates.length })
                        : $t('templates.empty')}
                    </span>
                  </div>
                  <span class="hint">{$t('settings.glossaryGlobalHint')}</span>
                  <span class="hint">{$t('settings.glossaryPerMeetingHint')}</span>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      checked={$settings.glossary_auto_apply}
                      on:change={setGlossaryAutoApply}
                    />
                    <span class="check-state">{$settings.glossary_auto_apply ? $t('common.yes') : $t('common.no')}</span>
                  </label>
                  <span class="hint">{$t('glossary.autoApplyDesc')}</span>
                </div>
                <GlossaryHubDialog
                  open={glossaryHubOpen}
                  onClose={() => (glossaryHubOpen = false)}
                />
              </div>

            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.sectionLive')}</span>
              <div class="notice" role="note">{$t('settings.livePerModelNote')}</div>
              <div class="preference-card panel">
                <div>
                  <strong>{$t('settings.liveInterval')}</strong>
                  <span class="hint">{$t('settings.liveIntervalDesc')}</span>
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
                    class="input live-interval-num"
                    aria-label={$t('settings.liveInterval')}
                    disabled={modelsLocked}
                  />
                  <span class="live-interval-unit">{$t('summary.sec', { value: '' })}</span>
                </div>
                {#if Number(liveChunkInput) < 30}
                  <div class="notice warn live-quality-warning" role="note">
                    <strong>{$t('settings.liveIntervalQualityTitle')}</strong>
                    <span>{$t('settings.liveIntervalQualityWarning')}</span>
                  </div>
                {/if}
              </div>
              <div class="choice-card panel" role="radiogroup" aria-label={$t('settings.postStop')}>
                <strong>{$t('settings.postStop')}</strong>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'ask'} on:change={() => setPostStopTranscription('ask')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAsk')}</b><small class="hint">{$t('settings.postStopAskDesc')}</small></span>
                </label>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'auto_improve'} on:change={() => setPostStopTranscription('auto_improve')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAuto')}</b><small class="hint">{$t('settings.postStopAutoDesc')}</small></span>
                </label>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'keep_quick'} on:change={() => setPostStopTranscription('keep_quick')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopKeep')}</b><small class="hint">{$t('settings.postStopKeepDesc')}</small></span>
                </label>
              </div>
            </div>
            </div>
          {:else if activeSection === 'appearance'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.language')}</span>
              <div class="lang-grid" role="radiogroup" aria-label={$t('settings.interfaceLanguage')}>
                {#each UI_LANGUAGES as lang (lang.key)}
                  {@const active = $settings.ui_language === lang.key}
                  <button
                    class="lang-chip choice-chip"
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
              <span class="eyebrow strong pref-group-label">{$t('settings.themeStyle')}</span>
                <div class="style-grid" role="radiogroup" aria-label={$t('settings.themeStyle')}>
                  {#each themeStyles as style (style.key)}
                    {@const active = $settings.theme_style === style.key}
                    <button
                      class="style-card panel"
                      class:active
                      role="radio"
                      aria-checked={active}
                      on:click={() => setThemeStyle(style.key)}
                    >
                      <span class="style-swatch" class:studio={style.key === 'studio'} class:indigo={style.key === 'indigo'} aria-hidden="true"></span>
                      <span class="style-copy">
                        <strong>{$t(style.labelKey)}</strong>
                        <small class="hint">{$t(style.descKey)}</small>
                      </span>
                      <span class="style-check" class:show={active} aria-hidden="true"><Check size={15} strokeWidth={2.5} /></span>
                    </button>
                  {/each}
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionBrightness')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.theme')}</strong>
                  </div>
                  <div class="seg-control" aria-label={$t('settings.theme')}>
                    <button class:active={$settings.theme === 'dark'} on:click={() => setTheme('dark')}>{$t('settings.dark')}</button>
                    <button class:active={$settings.theme === 'light'} on:click={() => setTheme('light')}>{$t('settings.light')}</button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionMotion')}</span>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.animations')}</strong>
                    <span class="hint">{$t('settings.animationsDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input type="checkbox" checked={$settings.animations !== false} on:change={setAnimations} />
                    <span class="check-state">{$settings.animations !== false ? $t('common.yes') : $t('common.no')}</span>
                  </label>
                </div>
              </div>
            </div>
          {:else if activeSection === 'assistants'}
            <div class="pref-group">
              <p class="hint assistants-desc">{$t('assistants.desc')}</p>
              {#each mcpClients as client (client.id)}
                <div class="assistants-row" class:connected={client.registered}>
                  <span class="lamp" class:ok={client.registered} aria-hidden="true"></span>
                  <div class="assistants-copy">
                    <strong>{$t(`assistants.${client.id}`)}</strong>
                    <small class="hint">{client.registered ? $t('assistants.registered') : $t('assistants.notRegistered')}</small>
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
                  <small class="hint manual-hint">{manualJsonOpen ? $t('assistants.manualJsonHide') : $t('assistants.manualJsonShow')}</small>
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
                      <span class="hint manual-empty">{$t('assistants.manualJsonEmpty')}</span>
                    {/if}
                  </div>
                </Expandable>
              </div>
            </div>
          {:else}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.sectionRecording')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.recordingFormat')}</strong>
                    <span class="hint">{$t('settings.recordingFormatDesc')}</span>
                  </div>
                  <div class="seg-control recording-format" aria-label={$t('settings.recordingFormat')}>
                    {#each recordingFormats as format}
                      <button
                        class:active={$settings.recording_audio_format === format.key}
                        disabled={modelsLocked}
                        on:click={() => setRecordingAudioFormat(format.key)}
                      >{$t(format.labelKey)}</button>
                    {/each}
                  </div>
                  <small class="hint format-detail">
                    {$t(recordingFormatDetailKeys[$settings.recording_audio_format] || recordingFormatDetailKeys.opus)}
                  </small>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.deleteWav')}</strong>
                    <span class="hint">{$t('settings.deleteWavDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input type="checkbox" checked={$settings.delete_wav_after} on:change={setDeleteWav} />
                    <span class="check-state">{$settings.delete_wav_after ? $t('common.yes') : $t('common.no')}</span>
                  </label>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveTranscript')}</strong>
                    <span class="hint">{$t('settings.autoSaveTranscriptDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input type="checkbox" checked={$settings.auto_save_transcript} on:change={setAutoSaveTranscript} />
                    <span class="check-state">{$settings.auto_save_transcript ? $t('common.yes') : $t('common.no')}</span>
                  </label>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveSummary')}</strong>
                    <span class="hint">{$t('settings.autoSaveSummaryDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input type="checkbox" checked={$settings.auto_save_analysis} on:change={setAutoSaveSummary} />
                    <span class="check-state">{$settings.auto_save_analysis ? $t('common.yes') : $t('common.no')}</span>
                  </label>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionHotkeys')}</span>
                <label class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStart')}</strong>
                  </div>
                  <input
                    class="input text-input hotkey-input"
                    type="text"
                    value={$settings.global_hotkey_start}
                    placeholder="alt+r"
                    disabled={modelsLocked}
                    on:change={setGlobalHotkeyStart}
                  />
                </label>
                <label class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStop')}</strong>
                  </div>
                  <input
                    class="input text-input hotkey-input"
                    type="text"
                    value={$settings.global_hotkey_stop}
                    placeholder="alt+s"
                    disabled={modelsLocked}
                    on:change={setGlobalHotkeyStop}
                  />
                </label>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionUpdates')}</span>
                <div class="preference-card panel update-card">
                  <div>
                    <strong>{$t('settings.updates')}</strong>
                    <span class="hint">{$t('settings.updatesDesc')}</span>
                    {#if $updateStatus.state === 'up_to_date'}
                      <small class="hint update-result ok">{$t('update.upToDate')}</small>
                    {:else if $updateStatus.state === 'error'}
                      <small class="hint update-result bad">{$msg($updateStatus.error)}</small>
                    {:else if ['available', 'downloading', 'ready'].includes($updateStatus.state)}
                      <button class="btn-link update-link" on:click={openAvailableUpdate}>{$t('update.available', { version: $updateStatus.available_version })}</button>
                    {:else if $updateStatus.state === 'unsupported'}
                      <small class="hint update-result">{$t('update.installedOnly')}</small>
                    {/if}
                  </div>
                  <div class="update-actions">
                <label class="check-row checkbox compact">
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
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionSupport')}</span>
                <div class="preference-card panel contact-card">
                  <div>
                    <strong>{$t('settings.contactTitle')}</strong>
                    <span class="hint">{$t('settings.contactDesc', { name: $settings.contact?.name || '' })}</span>
                  </div>
                  <div class="contact-actions">
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_telegram_contact', 'settings.contactTelegramCopied')}
                      title={$t('settings.contactCopyTelegram')}
                    >
                      <MessageCircle size={18} />
                      <span><strong>Telegram</strong><small class="hint">{$settings.contact?.telegram || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_email_contact', 'settings.contactEmailCopied')}
                      title={$t('settings.contactCopyEmail')}
                    >
                      <Mail size={18} />
                      <span><strong>Email</strong><small class="hint">{$settings.contact?.email || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <div class="preference-card panel horizontal run-setup-card">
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
  /* Settings key icons compose the shared .btn btn-icon recipe; only the
     dim-at-rest tone, the hover shade and the disabled weight stay local. */
  .btn-icon.refresh, .btn-icon.reveal, .btn-icon.danger { color: var(--text-dim); }
  .btn-icon.refresh:hover:not(:disabled), .btn-icon.reveal:hover:not(:disabled) { color: var(--text); background: var(--bg-elev-2); }
  .btn-icon.danger:hover:not(:disabled) { color: var(--record-deep); background: var(--bg-elev-2); }
  .btn-icon:disabled { opacity: 0.35; cursor: default; }

  .settings-layout { display: grid; grid-template-columns: 208px minmax(0, 1fr); flex: 1; min-height: 0; }
  /* The nav is the patch-bay strip of the console: every section is a channel
     strip — silk-screened label plus a lamp that lights when the section is
     patched (active). The patched row is one sliding accent plate (the
     language-chip treatment: accent fill, on-accent ink, soft lamp shadow) —
     same rect as a row (38px + 4px gap = 42px stride), no side strip — so the
     selection travels between bays instead of being stamped per button. */
  .settings-nav {
    position: relative;
    display: flex; flex-direction: column; gap: 4px; padding: 12px;
    background: var(--bg-elev-2); border-right: 1px solid var(--border);
    box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08);
  }
  .settings-nav::before {
    content: ''; position: absolute; left: 12px; right: 12px; top: 12px; height: 38px;
    border-radius: var(--radius-sm);
    background: var(--accent);
    box-shadow: 0 6px 18px rgba(var(--accent-rgb), 0.32);
    transform: translateY(calc(var(--nav-active, 0) * 42px));
    transition: transform 0.28s cubic-bezier(0.22, 0.8, 0.24, 1);
    pointer-events: none;
  }
  @media (prefers-reduced-motion: reduce) {
    .settings-nav::before { transition: none; }
  }
  :global([data-theme="light"]) .settings-nav::before { box-shadow: none; }
  .settings-nav button {
    position: relative; z-index: 1;
    display: flex; align-items: center; gap: 10px; width: 100%;
    min-height: 38px; padding: 0 12px;
    color: var(--text-dim); background: transparent; text-align: left; border-radius: var(--radius-sm);
    transition: background 0.15s ease, color 0.15s ease;
  }
  .settings-nav button:hover { background: var(--surface-chip); color: var(--text); }
  .settings-nav button.active,
  .settings-nav button.active:hover { color: var(--on-accent); background: transparent; }
  /* The shared label recipe owns the typography; the row's state owns the ink,
     so the label inherits hover/active colors instead of freezing grey. */
  .settings-nav .eyebrow { color: inherit; }
  .settings-nav .lamp {
    transition: background 0.15s ease, box-shadow 0.15s ease;
  }
  .settings-nav button:hover .lamp { background: var(--text-dim); }
  .settings-nav button.active .lamp {
    background: var(--on-accent);
    opacity: 0.75;
    box-shadow: none;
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
    padding: 9px 10px; color: var(--text); text-align: left; cursor: pointer;
  }
  .status-item:hover { border-color: var(--accent); }
  .status-item :global(svg.ok) { color: var(--success-text); flex: 0 0 auto; }
  .status-item :global(svg.warn) { color: var(--warning-text); flex: 0 0 auto; }
  .status-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .status-copy strong { font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .status-copy small {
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
  .provider-btn.open .active-provider { color: var(--on-accent); background: rgba(38, 34, 27, 0.14); }
  .provider-panel {
    margin: 8px 0 4px; padding-left: 14px; border-left: 2px solid var(--border);
  }
  .coming-soon {
    padding: 14px 16px; border-style: dashed; color: var(--text-dim);
    font-size: var(--font-size-body); line-height: 1.5;
  }
  section { display: flex; flex-direction: column; gap: 13px; max-width: 540px; }
  .pref-group { display: flex; flex-direction: column; gap: 10px; }
  .pref-group + .pref-group { margin-top: 8px; }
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
  .model-error { color: var(--warning-text); }
  .catalog-hint { display: flex; flex-wrap: wrap; gap: 6px; }

  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }

  .privacy-card, .key-card, .preference-card { padding: 12px; }
  .privacy-card { display: grid; grid-template-columns: 1fr auto; gap: 9px 14px; align-items: center; }
  .privacy-card > div, .preference-card > div:first-child { display: flex; flex-direction: column; gap: 2px; }
  .privacy-card strong, .preference-card strong { font-size: var(--font-size-body); }
  .privacy-consent { justify-self: end; white-space: nowrap; }
  .privacy-link { grid-column: 1 / -1; justify-self: start; color: var(--info-text); }

  .key-card { display: flex; flex-direction: column; gap: 9px; }
  .key-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .key-head > div { display: flex; flex-direction: column; gap: 1px; }
  .key-head strong { font-size: var(--font-size-body); }
  .row .btn-icon { flex: 0 0 34px; height: 34px; border: 1px solid var(--border); background: var(--bg-elev-2); }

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
  .update-link { align-self: flex-start; margin-top: 5px; }
  .update-result { display: block; margin-top: 5px; }
  .update-result.ok { color: var(--success-text); }
  .update-result.bad { color: var(--danger-text); }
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
    border-radius: var(--radius-md);
    text-align: left;
  }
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
    color: var(--text);
    text-align: left;
    transition: border-color .18s ease, background .18s ease, transform .12s ease, box-shadow .2s ease;
  }
  .style-card:hover { background: var(--surface-chip); border-color: var(--accent); transform: translateY(-1px); }
  .style-card:active { transform: translateY(0); }
  .style-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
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
  .style-check { display: inline-flex; opacity: 0; transform: scale(0.5); transition: opacity .18s ease, transform .2s cubic-bezier(0.34, 1.56, 0.64, 1); color: var(--accent-ink); }
  .style-check.show { opacity: 1; transform: scale(1); }
  .recording-format button { min-width: 0; }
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
  .assistants-desc { margin: 0 0 10px; }
  .assistants-row {
    display: flex; align-items: center; gap: 10px; min-width: 0;
    padding: 10px 12px; margin-bottom: 8px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .assistants-row:last-child { margin-bottom: 0; }
  .assistants-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
  .assistants-copy strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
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
  .manual-hint { flex: 0 0 auto; }
  .manual-json-panel { display: flex; flex-direction: column; gap: 9px; padding: 9px; }
  .manual-json-panel pre {
    margin: 0; padding: 9px 11px; overflow-x: auto;
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
    color: var(--text); font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.5;
  }
  .manual-json-panel .btn { align-self: flex-end; }
  .contact-link strong { font-size: var(--font-size-control); }
  .contact-link small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .device-card {
    display: flex; flex-direction: column; gap: 8px; padding: 11px 13px;
  }
  .device-copy { display: flex; flex-direction: column; gap: 2px; }
  .device-control { display: flex; align-items: center; gap: 8px; color: var(--accent-ink); }
  .device-control :global(.dropdown) { flex: 1; min-width: 0; }
  .checkbox.compact { flex: 0 0 auto; }
  .live-interval { display: flex; align-items: center; gap: 10px; }
  .live-interval input[type="range"] { flex: 1; accent-color: var(--accent); }
  .live-interval-num { width: 72px; height: 36px; }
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
    .settings-nav::before { display: none; }
    .settings-nav button.active,
    .settings-nav button.active:hover { background: var(--accent); color: var(--on-accent); }
    .settings-content { padding: 16px; }
    .model-toolbar { align-items: stretch; flex-direction: column; }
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
  }
  .model-group-label em { font-style: normal; font-weight: var(--font-weight-medium); letter-spacing: 0; text-transform: none; color: var(--text-dim); opacity: 0.75; }
  .model-card {
    display: flex; flex-direction: column; gap: 6px;
    padding: 11px 13px;
    transition: border-color 0.15s ease, transform 0.15s ease;
  }
  .model-card:hover { border-color: var(--accent); transform: translateY(-1px); }
  .model-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
  }
  .model-line { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .model-name-wrap { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
  .model-name { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .model-active {
    display: inline-flex; align-items: center; gap: 5px;
  }
  .model-size { font-size: var(--font-size-control); color: var(--text-dim); font-variant-numeric: tabular-nums; text-align: right; }
  .model-size small { display: block; font-size: var(--font-size-micro); opacity: 0.7; }
  .model-desc { margin: 0; }
  .model-meters { display: flex; gap: 16px; }
  .model-meters span { display: inline-flex; align-items: center; gap: 6px; }
  .dots { display: inline-flex; gap: 3px; }
  .dots i { width: 6px; height: 6px; border-radius: 50%; background: var(--border); }
  .dots i.filled { background: var(--accent); }
  .model-actions { display: flex; align-items: center; gap: 8px; }
  .model-progress { display: flex; flex-direction: column; gap: 5px; }
  .model-progress-meta { display: flex; justify-content: space-between; font-size: var(--font-size-caption); color: var(--text-dim); font-variant-numeric: tabular-nums; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }

  .templates-manage-row {
    display: flex; align-items: center; gap: 10px; margin-top: 6px;
  }
  .choice-card { padding: 12px; display: flex; flex-direction: column; gap: 9px; }
</style>
