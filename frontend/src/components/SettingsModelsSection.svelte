<script>
  // The Models section of the settings dialog, rebuilt as an honest
  // inventory-first tab: the compute block answers "what do I have and what
  // can it do", the attention card lists what a first run still needs, the
  // filter chips narrow the list, and every model group always renders — the
  // inventory is never gated by the live toggle (the reported bug: with live
  // off, Nemotron and Parakeet/GigaAM vanished). The sidebar remains the
  // quick selection path; rows here select through the same shared flow.
  import { createEventDispatcher } from 'svelte';
  import { settings, modelsState, modelDownload, recState, transcriptionState, analysisState, questionState } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { locale, t, msg } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { modelCapabilityReadiness, selectTranscriptionModel } from '../lib/local-models.js';
  import {
    computeView,
    missingRequirements,
    modelFamilies,
    nativeModelLabel,
    recommendQuant,
  } from '../lib/models-view.js';
  import ComputeCard from './ComputeCard.svelte';
  import ModelGroup from './ModelGroup.svelte';
  import ModelFamilyRow from './ModelFamilyRow.svelte';
  import Expandable from './Expandable.svelte';
  import { AlertTriangle, ChevronDown } from 'lucide-svelte';

  // Saved-credential flags owned by the dialog; readiness and the attention
  // card fold them in so the reasons a cloud user sees stay honest.
  export let credentials = { openrouter: false, groq: false, cerebras: false };

  const dispatch = createEventDispatcher();

  const FILTERS = [
    { id: 'all', key: 'settings.modelsFilterAll' },
    { id: 'whisperx', key: 'settings.modelsFilterWhisperx' },
    { id: 'nemotron', key: 'settings.modelsFilterNemotron' },
    { id: 'native', key: 'settings.modelsFilterNative' },
    { id: 'speakers', key: 'settings.modelsFilterSpeakers' },
  ];

  const WHISPER_RECOMMENDED = 'whisper-medium';
  // Per-row descriptions: a one-line caption under the row name (the
  // 2026-10-18 card review moved them out of tooltip-only presentation).
  const WHISPER_DESC_KEYS = {
    small: 'settings.localModelsDescWhisperSmall',
    medium: 'settings.localModelsDescWhisperMedium',
    'large-v3-turbo': 'settings.localModelsDescWhisperTurbo',
    'large-v3': 'settings.localModelsDescWhisperLarge',
  };

  let filter = 'all';
  let advancedOpen = false;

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
    models: [], runtime: {}, download: null, total_bytes: 0,
  };
  $: liveDownload = liveStreaming.download || null;
  $: liveModels = liveStreaming.models || [];
  // The catalog snapshot mixes streaming Nemotron quants and offline native
  // GGUFs; each becomes its own quant-families list with its own active id.
  $: streamingFamilies = modelFamilies(liveModels.filter((m) => m.streaming !== false), {
    streaming: true,
    download: liveDownload,
  });
  $: nativeFamilies = modelFamilies(liveModels.filter((m) => m.streaming === false), {
    streaming: false,
    download: liveDownload,
  });
  // Whisper sizes and pyannote are single-model rows: one entry per model,
  // grouped into a family of one so every row shares one component.
  $: whisperFamilies = whisperModels.map((m) => ({
    key: m.id,
    label: m.name,
    engine: 'local',
    group: 'whisperx',
    description: WHISPER_DESC_KEYS[m.size_id] ? $t(WHISPER_DESC_KEYS[m.size_id]) : '',
    quants: [{
      id: m.id,
      short: '',
      quant: m.size_id,
      downloaded: Boolean(m.downloaded),
      downloading: Boolean(activeDownload && activeDownload.model_id === m.id),
      percent: activeDownload && activeDownload.model_id === m.id && activeDownload.total_bytes
        ? Math.round((activeDownload.done_bytes / activeDownload.total_bytes) * 100)
        : null,
      downloadBytes: m.approx_bytes || 0,
      sizeBytes: m.downloaded ? m.disk_bytes : (m.approx_bytes || 0),
      languages: m.languages || null,
      speed: m.speed,
      accuracy: m.accuracy,
    }],
  }));
  $: pyannoteFamilies = pyannoteModels.map((m) => ({
    key: m.id,
    label: m.name,
    engine: 'local',
    group: 'speakers',
    description: $t('settings.localModelsDescPyannote'),
    quants: [{
      id: m.id,
      short: '',
      quant: '',
      downloaded: Boolean(m.downloaded),
      downloading: Boolean(activeDownload && activeDownload.model_id === m.id),
      percent: activeDownload && activeDownload.model_id === m.id && activeDownload.total_bytes
        ? Math.round((activeDownload.done_bytes / activeDownload.total_bytes) * 100)
        : null,
      downloadBytes: m.approx_bytes || 0,
      sizeBytes: m.downloaded ? m.disk_bytes : (m.approx_bytes || 0),
      languages: null,
      speed: null,
      accuracy: null,
      gated: !m.downloaded && !$modelsState.has_hf_token,
    }],
  }));

  // The compute card grades the real Local Runtime flag; the native Live
  // Runtime readiness travels separately (liveRuntimeReady), so a Whisper-only
  // machine with the CUDA stack installed never sees a false "local inference
  // is not installed".
  $: compute = computeView(runtimeInfo, $settings);
  // The store's default snapshot already carries device:'cpu', so "arrived"
  // is detected by the gpu_name key every real runtime_snapshot() returns —
  // otherwise the first paint grades the machine as CPU-only and flashes a
  // false "Processor only" and a false attention card.
  $: stateReady = 'gpu_name' in runtimeInfo;
  $: readiness = modelCapabilityReadiness($settings, $modelsState, credentials);
  $: reasons = missingRequirements({
    settings: $settings,
    state: $modelsState,
    credentials,
  });
  // The attention card lists each reason with a button that narrows the tab
  // to the group that can fix it; keys/ai leave the tab entirely.
  $: attention = reasons.map((reason) => ({
    ...reason,
    label: $t(reason.reasonKey, reason.params || {}),
  }));

  function applyFilter(id) {
    filter = id;
  }

  // The percent itself is shown once, right of the bar; this line carries
  // only bytes and (when the channel reports a real one) speed.
  function progressText(done, total, speedText = '') {
    const line = $t('settings.localModelsProgress', {
      done: formatBytes(done, $t, $locale),
      total: formatBytes(total, $t, $locale),
      speed: speedText,
    });
    return speedText ? line : line.replace(/[\s·]+$/, '');
  }

  function downloadSpeedText(dl) {
    if (!dl || !Number.isFinite(dl.speed_bps) || dl.speed_bps <= 0) return '';
    return `${formatBytes(Math.round(dl.speed_bps), $t, $locale)}${$t('unit.perSecond')}`;
  }

  // A streaming/native family's live progress or failure. The live download
  // state is one object for the whole live catalog and names its target in
  // `component` (a quant id or 'runtime'), so a family owns the entry only
  // while it matches one of its quants — including the error state, where
  // nothing is flagged `downloading` anymore (the old code keyed the error
  // off `downloading` and could never render it).
  function familyProgress(family) {
    if (!liveDownload) return null;
    const ids = new Set(family.quants.map((entry) => entry.id));
    if (!ids.has(liveDownload.component)) return null;
    if (liveDownload.state === 'error') {
      return { errorText: $msg(liveDownload.error) };
    }
    if (liveDownload.state === 'running') {
      return {
        percent: liveDownload.total_bytes
          ? Math.min(100, Math.round((liveDownload.done_bytes / liveDownload.total_bytes) * 100))
          : 0,
        text: progressText(
          liveDownload.done_bytes,
          liveDownload.total_bytes,
          downloadSpeedText(liveDownload),
        ),
      };
    }
    return null;
  }

  // Whisper/pyannote progress and failures ride the models-state download
  // tuple, matched by model id; the failure text maps to a retry-friendly
  // notice inside the row.
  function modelProgress(family) {
    const quant = family.quants[0];
    if (!quant) return null;
    if (quant.downloading && activeDownload) {
      return {
        percent: activeDownload.total_bytes
          ? Math.min(100, Math.round((activeDownload.done_bytes / activeDownload.total_bytes) * 100))
          : 0,
        text: progressText(
          activeDownload.done_bytes,
          activeDownload.total_bytes,
          downloadSpeedText(activeDownload),
        ),
      };
    }
    if (downloadError && downloadError.model_id === quant.id) {
      return { errorText: $msg(downloadError.error, 'error.modelDownloadFailed') };
    }
    return null;
  }

  async function commitDevice(value) {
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

  async function cancelLocalModelDownload() {
    await call('cancel_model_download');
  }

  async function downloadLiveRuntime() {
    const result = await call('download_live_runtime');
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  async function cancelLiveDownload() {
    await call('cancel_live_download');
  }

  // A quant chip or Use button on any row funnels into the one shared
  // selection flow (confirm → set_engine → download → rollback), so picking
  // from the tab behaves exactly like picking from the sidebar.
  function selectFromRow(family, quantId) {
    const quant = family.quants.find((entry) => entry.id === quantId) || family.quants[0];
    if (!quant) return;
    if (family.group === 'speakers') {
      if (!quant.downloaded) downloadLocalModel(quant.id);
      return;
    }
    // Clicking the already-running engine's active quant is a no-op: the
    // pressed style is the whole response, and a set_engine round-trip would
    // only churn the busy locks.
    const engineActive = (family.engine === 'local' && $settings.engine === 'local' && $settings.model === String(quant.id).replace(/^whisper-/, ''))
      || (family.engine === 'nemotron' && $settings.engine === 'nemotron' && $settings.live_streaming_model === quant.id)
      || (family.engine === 'native' && $settings.engine === 'native' && $settings.native_model === quant.id);
    if (engineActive && quant.downloaded) return;
    if (family.engine === 'local') {
      // Whisper rows: the option value is the Whisper size, the download id
      // carries the full `whisper-` prefix — the sidebar's shape.
      selectTranscriptionModel({
        engine: 'local',
        value: String(quant.id).replace(/^whisper-/, ''),
        label: family.label,
        downloaded: quant.downloaded,
        downloadBytes: quant.downloadBytes,
      }).then((outcome) => {
        if (outcome?.ok) dispatch('selected');
      });
      return;
    }
    selectTranscriptionModel({
      engine: family.engine,
      value: quant.id,
      label: quant.short ? `${family.label} · ${quant.short}` : family.label,
      downloaded: quant.downloaded,
      downloadBytes: quant.downloadBytes,
    }).then((outcome) => {
      if (outcome?.ok) dispatch('selected');
    });
  }

  // Direct download for pyannote rows and the row-level Retry action; the
  // toast-on-failure mirrors the sidebar's download path.
  async function downloadLocalModel(modelId) {
    const r = await call('download_model', modelId);
    if (!r.ok) showToast($msg(r.error), 'error');
  }

  function deleteFamilyQuant(family, quant) {
    if (family.group === 'speakers' || family.group === 'whisperx') {
      const model = ($modelsState.models || []).find((m) => m.id === quant.id);
      if (model) deleteLocalModel(model);
      return;
    }
    deleteLiveQuant(quant);
  }

  async function deleteLiveQuant(quant) {
    const confirmed = await confirmDialog({
      title: $t('dialog.titleDeleteModel'),
      message: $t('settings.localModelsConfirmDelete', {
        name: quant.id,
        bytes: formatBytes(quant.sizeBytes || quant.downloadBytes, $t, $locale),
      }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('delete_live_model', quant.id);
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  async function deleteLocalModel(m) {
    const confirmed = await confirmDialog({
      title: $t('dialog.titleDeleteModel'),
      message: $t('settings.localModelsConfirmDelete', { name: m.name, bytes: formatBytes(m.disk_bytes, $t, $locale) }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const r = await call('delete_model', m.id);
    if (r.ok) {
      showToast($t('settings.localModelsDeleted', { bytes: formatBytes(r.freed_bytes, $t, $locale) }), 'ok');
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
      showToast($t('settings.localModelsDeleted', { bytes: formatBytes(r.freed_bytes, $t, $locale) }), 'ok');
    } else {
      showToast($msg(r.error), 'error');
    }
  }
</script>

{#if stateReady}
  <ComputeCard
    view={compute}
    runtimeBusy={liveDownload?.component === 'runtime' && liveDownload.state === 'running'}
    liveRuntimeReady={Boolean(liveStreaming.runtime?.ready)}
    locked={modelsLocked}
    on:device={(e) => commitDevice(e.detail)}
    on:runtime={downloadLiveRuntime}
  />

  {#if liveDownload?.component === 'runtime'}
    <div class="notice warn runtime-download">
      {#if liveDownload.state !== 'error'}
        <div class="progress progress-sm"><span class="progress-fill" style="width: {liveDownload.total_bytes ? Math.min(100, Math.round((liveDownload.done_bytes / liveDownload.total_bytes) * 100)) : 0}%"></span></div>
      {/if}
      <span>{liveDownload.state === 'error'
        ? $msg(liveDownload.error)
        : progressText(liveDownload.done_bytes, liveDownload.total_bytes)}</span>
      {#if liveDownload.state === 'running'}
        <button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>
      {/if}
    </div>
  {/if}

  {#if attention.length > 0}
    <div class="attention panel">
      <span class="eyebrow strong attention-title"><AlertTriangle size={14} aria-hidden="true" /> {$t('settings.modelsAttentionTitle')}</span>
      {#each attention as reason (reason.groupKey + reason.reasonKey)}
        <div class="attention-row">
          <span class="hint warn">{reason.label}</span>
          {#if reason.groupKey === 'keys'}
            <button class="btn-link" on:click={() => dispatch('goKeys')}>{$t('settings.modelsShow')}</button>
          {:else if reason.groupKey === 'ai'}
            <button class="btn-link" on:click={() => dispatch('goAi')}>{$t('settings.modelsShow')}</button>
          {:else}
            <button class="btn-link" on:click={() => applyFilter(reason.groupKey)}>{$t('settings.modelsShow')}</button>
          {/if}
        </div>
      {/each}
    </div>
  {/if}

  <div class="filter-row" role="group" aria-label={$t('settings.modelsFilterLabel')}>
    <span class="hint filter-label">{$t('settings.modelsFilterLabel')}</span>
    {#each FILTERS as chip (chip.id)}
      <button
        class="filter-chip"
        class:active={filter === chip.id}
        aria-pressed={filter === chip.id}
        on:click={() => applyFilter(chip.id)}
      >{$t(chip.key)}</button>
    {/each}
  </div>

  {#if filter === 'all' || filter === 'whisperx'}
  <ModelGroup
    label={$t('settings.localModelsWhisperGroup')}
    hint={$t('settings.localModelsWhisperHint')}
    ok={$settings.engine !== 'local' || readiness.recognition}
    reason={$settings.engine === 'local' && !readiness.recognition
      ? $t('settings.modelsReasonRecognitionMissing', { name: $settings.whisper_model })
      : ''}
  >
    {#each whisperFamilies as family (family.key)}
      <ModelFamilyRow
        family={family}
        description={family.description}
        activeQuantId={$settings.engine === 'local' ? `whisper-${$settings.model}` : ''}
        recommended={family.key === WHISPER_RECOMMENDED}
        locked={modelsLocked}
        progress={modelProgress(family)}
        retryable={true}
        on:select={(e) => selectFromRow(family, e.detail)}
        on:download={(e) => downloadLocalModel(e.detail)}
        on:delete={(e) => deleteFamilyQuant(family, e.detail)}
        on:cancel={cancelLocalModelDownload}
        on:retry={(e) => downloadLocalModel(e.detail)}
      />
    {/each}
  </ModelGroup>
  {/if}

  {#if filter === 'all' || filter === 'nemotron'}
  <ModelGroup
    label={$t('settings.modelsFilterNemotron')}
    hint={$t('settings.liveModelsHint')}
    ok={readiness.live}
    reason={!readiness.live && $settings.live_transcription_method === 'streaming' ? $t('settings.modelsReasonStreamingMissing') : ''}
  >
    {#if streamingFamilies.length === 0}
      <span class="hint">{$t('settings.localModelsNotDownloaded')}</span>
    {/if}
    {#each streamingFamilies as family (family.key)}
      <ModelFamilyRow
        family={family}
        activeQuantId={$settings.engine === 'nemotron' ? $settings.live_streaming_model : ''}
        liveOnly={true}
        locked={modelsLocked}
        progress={familyProgress(family)}
        on:select={(e) => selectFromRow(family, e.detail)}
        on:delete={(e) => deleteFamilyQuant(family, e.detail)}
        on:cancel={cancelLiveDownload}
      />
    {/each}
  </ModelGroup>
  {/if}

  {#if filter === 'all' || filter === 'native'}
  <ModelGroup
    label={$t('settings.modelsFilterNative')}
    hint={$t('settings.liveModelsHint')}
    ok={$settings.engine !== 'native' || readiness.recognition}
    reason={$settings.engine === 'native' && !readiness.recognition
      ? $t('settings.modelsReasonRecognitionMissing', { name: nativeModelLabel({ id: $settings.native_model }) })
      : ''}
  >
    {#if nativeFamilies.length === 0}
      <span class="hint">{$t('settings.localModelsNotDownloaded')}</span>
    {/if}
    {#each nativeFamilies as family (family.key)}
      <ModelFamilyRow
        family={family}
        activeQuantId={$settings.engine === 'native' ? $settings.native_model : ''}
        offlineFinal={true}
        locked={modelsLocked}
        progress={familyProgress(family)}
        on:select={(e) => selectFromRow(family, e.detail)}
        on:delete={(e) => deleteFamilyQuant(family, e.detail)}
        on:cancel={cancelLiveDownload}
      />
    {/each}
  </ModelGroup>
  {/if}

  {#if filter === 'all' || filter === 'speakers'}
  <ModelGroup
    label={$t('settings.localModelsPyannoteGroup')}
    hint={$t('settings.localModelsPyannoteHint')}
    ok={readiness.speakers}
    reason={readiness.speakers ? '' : $t('settings.modelsReasonSpeakersMissing')}
  >
    {#each pyannoteFamilies as family (family.key)}
      <ModelFamilyRow
        family={family}
        description={family.description}
        recommended={family.key === 'pyannote-3.1'}
        locked={modelsLocked}
        selectable={false}
        retryable={true}
        progress={modelProgress(family)}
        on:select={(e) => selectFromRow(family, e.detail)}
        on:download={(e) => downloadLocalModel(e.detail)}
        on:delete={(e) => deleteFamilyQuant(family, e.detail)}
        on:cancel={cancelLocalModelDownload}
        on:retry={(e) => downloadLocalModel(e.detail)}
        on:gate={() => dispatch('goKeys')}
      />
    {/each}
  </ModelGroup>
  {/if}

  <div class="advanced">
    <button class="advanced-toggle" class:open={advancedOpen} aria-expanded={advancedOpen} on:click={() => (advancedOpen = !advancedOpen)}>
      <span class="eyebrow strong">{$t('settings.modelsAdvanced')}</span>
      <ChevronDown size={15} class="chev" aria-hidden="true" />
    </button>
    <Expandable open={advancedOpen}>
      <div class="advanced-body">
        <span class="hint">
          {$t('settings.modelsAdvancedDisk', { bytes: formatBytes(($modelsState.total_bytes || 0) + (liveStreaming.total_bytes || 0), $t, $locale) })}
          {#if liveStreaming.runtime?.version}
            · {$t('settings.modelsAdvancedRuntime', { version: liveStreaming.runtime.version })}
          {/if}
        </span>
        <div class="actions">
          <button class="btn btn-danger" on:click={clearAllLocalModels} disabled={modelsLocked}>{$t('settings.localModelsClearAll')}</button>
        </div>
      </div>
    </Expandable>
  </div>
{/if}

<style>
  .attention {
    display: flex; flex-direction: column; gap: 6px; padding: 11px 13px;
  }
  .attention-title {
    display: inline-flex; align-items: center; gap: 6px;
    color: var(--warning-text);
  }
  .attention-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }
  .filter-row {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  .filter-label { flex: none; }
  .filter-chip {
    padding: 5px 11px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: none; color: var(--text-dim);
    font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold);
    cursor: pointer; transition: border-color var(--dur-fast) ease, color var(--dur-fast) ease;
  }
  .filter-chip:hover { border-color: var(--accent); color: var(--text); }
  .filter-chip.active {
    border-color: var(--accent); color: var(--accent-ink);
    background: rgba(var(--accent-rgb), 0.12);
  }
  .runtime-download {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    font-variant-numeric: tabular-nums;
  }
  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }
  .advanced {
    display: flex; flex-direction: column; gap: 8px;
    margin-top: 4px;
  }
  .advanced-toggle {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    width: 100%; padding: 6px 2px;
    border: none; background: none; cursor: pointer;
    color: var(--text-dim);
  }
  .advanced-toggle:hover { color: var(--text); }
  .advanced-toggle :global(svg.chev) { flex: 0 0 auto; transition: transform var(--dur-fast) ease; }
  .advanced-toggle.open :global(svg.chev) { transform: rotate(180deg); }
  .advanced-body {
    display: flex; flex-direction: column; gap: 8px;
  }
  .attention { position: relative; }
  .attention::before {
    content: ''; position: absolute; inset: 0;
    border-radius: inherit; pointer-events: none;
  }
  .attention-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }
  .attention-row .hint.warn { color: var(--warning-text); }
  .actions { display: flex; gap: 8px; padding-top: 2px; }
</style>
