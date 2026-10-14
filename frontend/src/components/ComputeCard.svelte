<script>
  // The tab's compute block: what hardware is present, what it enables, and
  // where local inference itself stands. Replaces the old device-card plus the
  // separate runtime card, so "what do I have and what can it do" is the first
  // thing the tab answers. Pure presentation: hardware facts come in through
  // the `view` prop (models-view.js computeView), actions go out as events.
  import { createEventDispatcher } from 'svelte';
  import { settings } from '../lib/store.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import Dropdown from './Dropdown.svelte';
  import { Cpu, Download, HardDrive } from 'lucide-svelte';

  export let view = {
    device: 'cpu',
    adapterName: '',
    vramBytes: null,
    runtimeReady: false,
    modes: { call: true, room: false, online: false },
  };
  export let runtimeBusy = false;
  // Two distinct runtimes: `view.runtimeReady` is the Torch/CUDA Local Runtime
  // (Whisper/pyannote inference), `liveRuntimeReady` is the native Live
  // Runtime (Nemotron streaming and the offline Parakeet/GigaAM pass).
  export let liveRuntimeReady = false;
  // While a recording, transcription, or download is in flight the compute
  // preference and the runtime install are frozen, same as the old card.
  export let locked = false;

  const dispatch = createEventDispatcher();

  function setLocalDevice(value) {
    dispatch('device', value);
  }

  function downloadRuntime() {
    dispatch('runtime');
  }
</script>

<div class="compute-card panel">
  <div class="compute-head">
    <span class="eyebrow strong">{$t('settings.modelsComputeTitle')}</span>
    <span class="adapter">
      <Cpu size={15} aria-hidden="true" />
      {#if view.adapterName}
        <span class="adapter-name">{view.adapterName}</span>
        {#if view.vramBytes}
          <small class="hint">{$t('settings.modelsComputeVram', { size: formatBytes(view.vramBytes, $t, $locale) })}</small>
        {/if}
      {:else}
        <span class="adapter-name">{$t('settings.modelsComputeAdapterNone')}</span>
      {/if}
    </span>
  </div>

  <ul class="mode-list">
    <li class:off={!view.modes.call}>
      <i class="lamp" class:ok={view.modes.call} class:warn={!view.modes.call}></i>
      {$t('settings.modelsModeCall')}
    </li>
    <li class:off={!view.modes.room}>
      <i class="lamp" class:ok={view.modes.room} class:warn={!view.modes.room}></i>
      {$t('settings.modelsModeRoom')}
    </li>
    <li class:off={!view.modes.online}>
      <i class="lamp" class:ok={view.modes.online} class:warn={!view.modes.online}></i>
      {$t('settings.modelsModeOnline')}
    </li>
  </ul>
  <span class="hint">
    {#if !view.runtimeReady}
      {$t('settings.modelsComputeNoRuntime')}
    {:else if view.modes.room}
      {$t('settings.modelsComputeCuda')}
    {:else}
      {$t('settings.modelsComputeCpu')}
    {/if}
  </span>

  <div class="device-row">
    <HardDrive size={15} aria-hidden="true" />
    <Dropdown
      value={$settings.local_device || 'auto'}
      options={[
        { value: 'auto', label: $t('settings.localDeviceAuto') },
        { value: 'cuda', label: $t('settings.localDeviceCuda') },
        { value: 'cpu', label: $t('settings.localDeviceCpu') },
      ]}
      disabled={locked || runtimeBusy}
      ariaLabel={$t('settings.localDevice')}
      on:change={(e) => setLocalDevice(e.detail)}
    />
    {#if ($settings.local_device || 'auto') === 'cpu'}
      <span class="hint warn device-warning">{$t('settings.localDeviceCpuWarning')}</span>
    {/if}
  </div>

  {#if !liveRuntimeReady}
    <div class="runtime-row">
      <span class="hint">{$t('settings.liveRuntime')}</span>
      <button class="btn btn-primary save" on:click={downloadRuntime} disabled={locked || runtimeBusy}>
        <Download size={14} /> {$t('settings.localModelsDownload')}
      </button>
    </div>
  {/if}
</div>

<style>
  .compute-card {
    display: flex; flex-direction: column; gap: 9px; padding: 12px 14px;
  }
  .compute-head {
    display: flex; flex-direction: column; gap: 6px;
  }
  .adapter { display: inline-flex; align-items: center; gap: 7px; color: var(--accent-ink); }
  .adapter-name { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .mode-list {
    display: flex; flex-wrap: wrap; gap: 6px 14px;
    margin: 0; padding: 0; list-style: none;
    font-size: var(--font-size-caption);
  }
  .mode-list li { display: inline-flex; align-items: center; gap: 6px; color: var(--text); }
  .mode-list li.off { color: var(--text-dim); }
  .device-row {
    display: flex; align-items: center; gap: 8px;
    color: var(--accent-ink);
    flex-wrap: wrap;
  }
  .device-row :global(.dropdown) { flex: 1; min-width: 0; }
  .device-warning { flex-basis: 100%; }
  .runtime-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }
  .save { padding: 8px 12px; }
  .save:disabled { opacity: 0.55; cursor: default; }
</style>
