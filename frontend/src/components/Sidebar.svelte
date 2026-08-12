<script>
  import { History, Mic, Settings } from 'lucide-svelte';
  import Dropdown from './Dropdown.svelte';
  import {
    settings, devices, recState, transcriptionState, analysisState,
    questionState, storage, view, settingsOpen, transcriptDraft, transcriptQuality, modelsState,
    modelDownload,
    showLocalSetup,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { modelDownloadRelevant, selectWhisperModel } from '../lib/local-models.js';

  export let collapsed = false;

  $: active = ['recording', 'paused', 'saving'].includes($recState);
  // Navigation between views stays available while a summary/question runs in
  // the background, so the user can reach the record button and start a new call;
  // configuration controls stay locked (see ``locked``).
  $: navLocked = active || $transcriptionState === 'running';
  $: locked = navLocked || $analysisState === 'running' || $questionState === 'running';
  // A background local prewarm must not lock the Groq model picker: the model
  // selector only locks when the active download/prewarm is relevant to the
  // selected engine/mode.
  $: modelLocked = locked || modelDownloadRelevant($modelDownload, $settings);
  $: roomBlockedByDevice = $modelsState.runtime?.active_device === 'cpu';

  function openSettings() {
    if (locked) return;
    settingsOpen.set(true);
  }

  async function refreshDevices() {
    const d = await call('list_devices');
    devices.set(d);
  }

  function selectMic(value) {
    const loopback = $devices.loopback;
    devices.update((d) => ({ ...d, mic: value.name }));
    call('set_devices', value.name, loopback);
  }

  function selectLoopback(value) {
    const mic = $devices.mic;
    devices.update((d) => ({ ...d, loopback: value.name, loopback_auto: value.automatic }));
    call('set_devices', mic, value.name);
  }

  async function changeSetting(method, key, value) {
    if (locked) return;
    const result = await call(method, value);
    if (result?.needs_local_setup) {
      showLocalSetup(result.local_setup, 'selection');
      return;
    }
    if (result?.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    if (key === 'mode' && value === 'room' && $settings.live_transcription) {
      showToast($t('sidebar.liveRoomWarning'), 'warn');
    }
    settings.update((current) => ({ ...current, [key]: value }));
  }

  async function changeModel(value) {
    if (modelLocked) return;
    await selectWhisperModel(value);
  }

  $: activeWhisperMissing =
    $settings.engine === 'local' &&
    ($modelsState.models || []).some(
      (m) => m.id === `whisper-${$settings.whisper_model}` && !m.downloaded,
    );

  // Continuous hue interpolation for the storage gauge: VU green while
  // comfortable, warning amber as it fills, record red at and past the limit.
  const GAUGE_STOPS = [
    { at: 0.0, color: [87, 201, 141] },    // --vu-green
    { at: 0.7, color: [240, 181, 90] },    // warning amber
    { at: 1.0, color: [229, 83, 61] },     // --record-color
    { at: 1.3, color: [192, 57, 43] },     // deeper red past the limit
  ];
  const STORAGE_SEGMENTS = 10;
  const storageSegments = Array.from({ length: STORAGE_SEGMENTS });
  $: storageLit = Math.min(STORAGE_SEGMENTS, Math.max(0, Math.round($storage.ratio * STORAGE_SEGMENTS)));
  function ratioColor(ratio) {
    const clamped = Math.max(0, Math.min(1.3, ratio));
    for (let i = 1; i < GAUGE_STOPS.length; i++) {
      const prev = GAUGE_STOPS[i - 1];
      const curr = GAUGE_STOPS[i];
      if (clamped <= curr.at) {
        const span = curr.at - prev.at || 1;
        const t = (clamped - prev.at) / span;
        const r = Math.round(prev.color[0] + (curr.color[0] - prev.color[0]) * t);
        const g = Math.round(prev.color[1] + (curr.color[1] - prev.color[1]) * t);
        const b = Math.round(prev.color[2] + (curr.color[2] - prev.color[2]) * t);
        return `rgb(${r}, ${g}, ${b})`;
      }
    }
    const last = GAUGE_STOPS[GAUGE_STOPS.length - 1];
    return `rgb(${last.color[0]}, ${last.color[1]}, ${last.color[2]})`;
  }
  $: gaugeColor = ratioColor($storage.ratio);

  async function clearWavs() {
    const current = $storage;
    const confirmed = await confirmDialog({
      title: $t('dialog.titleClearAudio'),
      message: $t(
        $transcriptQuality === 'quick' ? 'sidebar.confirmClearQuick' : 'sidebar.confirmClear',
        { count: current.count, bytes: formatBytes(current.bytes, $t), path: current.path },
      ),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('clear_recordings');
    if (result.storage) storage.set(result.storage);
    if (result.ok) {
      showToast($t('sidebar.clearedWav', { deleted: result.deleted, freed: formatBytes(result.freed_bytes, $t) }), 'ok');
    } else {
      showToast($t('sidebar.clearFailed'), 'error');
    }
  }

  $: m = $settings;
  $: languageOptions = m.language_values.map((value) => ({
    value,
    label: $t(`language.${value}`),
  }));
</script>

<aside class="sidebar" class:collapsed>
  <nav class="primary-nav" aria-label={$t('sidebar.nav')}>
    <button
      class="settings-toggle"
      on:click={openSettings}
      disabled={locked}
      title={locked ? $t('sidebar.lockedHint') : $t('sidebar.settings')}
      aria-label={$t('sidebar.settings')}
    >
      <Settings size={16} />
    </button>
    <button class:active={$view === 'recorder'} on:click={() => view.set('recorder')} disabled={navLocked}>
      <Mic size={16} />{$t('sidebar.recording')}
    </button>
    <button class:active={$view === 'history'} on:click={() => view.set('history')} disabled={navLocked}>
      <History size={16} />{$t('sidebar.history')}
    </button>
  </nav>

  <section class="module capture">
    <div class="row-head"><span>{$t('sidebar.capture')}</span></div>
    <div class="field">
      <label for="mode">{$t('sidebar.mode')}</label>
      <Dropdown
        id="mode"
        value={m.mode}
        options={m.mode_values.map((v) => ({
          value: v,
          label: $t('mode.' + v),
           disabled: ['room', 'online'].includes(v) && roomBlockedByDevice,
        }))}
        disabled={locked}
        ariaLabel={$t('sidebar.mode')}
        on:change={(e) => changeSetting('set_mode', 'mode', e.detail)}
      />
    </div>
    {#if roomBlockedByDevice}
      <p class="mode-device-hint" role="note">{$t('sidebar.roomCpuHint')}</p>
    {/if}

    <div class="field">
      <label for="engine">{$t('sidebar.engine')}</label>
      <Dropdown
        id="engine"
        value={m.engine}
        options={m.engine_values.map((v) => ({ value: v, label: $t('engine.' + v) }))}
        disabled={locked}
        ariaLabel={$t('sidebar.engine')}
        on:change={(e) => changeSetting('set_engine', 'engine', e.detail)}
      />
    </div>

    <div class="field">
      <label for="model">{$t('sidebar.model')}</label>
      <Dropdown
        id="model"
        value={m.model}
        options={m.model_values}
        disabled={modelLocked}
        ariaLabel={$t('sidebar.model')}
        on:change={(e) => changeModel(e.detail)}
      />
    </div>
    {#if activeWhisperMissing}
      <p class="model-missing" role="alert">{$t('settings.localModelsNotDownloaded')}</p>
    {/if}

    <div class="field">
      <label for="language">{$t('sidebar.language')}</label>
      <Dropdown
        id="language"
        value={m.language}
        options={languageOptions}
        disabled={locked}
        ariaLabel={$t('sidebar.language')}
        on:change={(e) => changeSetting('set_language', 'language', e.detail)}
      />
    </div>
  </section>

  <section class="module devices">
    <div class="row-head">
      <span>{$t('sidebar.devices')}</span>
      <button class="link" on:click={refreshDevices} disabled={locked}>{$t('sidebar.refresh')}</button>
    </div>
    <div class="field">
      <label for="mic">{$t('sidebar.mic')}</label>
      <Dropdown
        id="mic"
        value={$devices.mic}
        options={$devices.mic_values.map((d) => ({ value: d.name, label: d.automatic ? `${$t('device.auto')} ${d.name}` : d.name }))}
        disabled={locked}
        ariaLabel={$t('sidebar.mic')}
        on:change={(e) => selectMic($devices.mic_values.find((d) => d.name === e.detail))}
      />
    </div>
    <div class="field">
      <label for="loopback">{$t('sidebar.systemSound')}</label>
      <Dropdown
        id="loopback"
        value={$devices.loopback}
        options={$devices.loopback_values.map((d) => ({ value: d.name, label: d.automatic ? `${$t('device.auto')} ${d.name}` : d.name }))}
        disabled={locked}
        ariaLabel={$t('sidebar.systemSound')}
        on:change={(e) => selectLoopback($devices.loopback_values.find((d) => d.name === e.detail))}
      />
    </div>
  </section>

  <section class="module storage" class:over={$storage.over_limit}>
    <div class="row-head">
      <span>{$t('sidebar.sourceRecordings')}</span>
      <span class="storage-value">{formatBytes($storage.bytes, $t)}</span>
    </div>
    <div
      class="storage-track"
      role="progressbar"
      aria-label={$t('sidebar.storageAria')}
      aria-valuemin="0"
      aria-valuemax={$storage.limit_bytes}
      aria-valuenow={$storage.bytes}
    >
      {#each storageSegments as _, i}
        <span class="seg" class:on={i < storageLit} style={i < storageLit ? `background: ${gaugeColor}` : ''}></span>
      {/each}
    </div>
    <div class="storage-meta">{$t('sidebar.storageMeta', { count: $storage.count, limit: formatBytes($storage.limit_bytes, $t) })}</div>
    {#if $storage.over_limit}
      <p class="storage-warning" role="alert">{$t('sidebar.storageWarning', { path: $storage.path })}</p>
    {/if}
    <button class="btn btn-ghost btn-block cleanup" on:click={clearWavs} disabled={locked || $transcriptDraft || $storage.count === 0}>{$t('sidebar.cleanupWav')}</button>
  </section>

</aside>

<style>
  .sidebar {
    width: 300px;
    flex: 0 0 300px;
    /* The control surface is the rack under the transport: the same warm
       instrument-panel face as the right sidebar, so left and right frame
       the recorder desk. */
    background: linear-gradient(180deg, var(--bg-elev), var(--panel-gradient-end));
    border-right: 1px solid var(--border);
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    overflow-y: auto;
  }
  .sidebar.collapsed { display: none; }
  /* A rack module: a recessed engraved face (hairline top edge, card fill,
     soft shadow) rather than a floating form card. Each module is one bay of
     the desk: capture chain, inputs, archive. */
  .module {
    padding: 10px 12px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--card-bg);
    box-shadow: var(--shadow-soft), inset 0 1px 0 rgba(var(--track-rgb), 0.05);
  }
  /* A field: the silk-screen caption hugs its control (3px) while modules
     separate one field from the next (8px), so a label visibly belongs to
     the knob below it instead of floating in a uniform form stack. */
  .field {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .primary-nav { padding: 4px; display: grid; grid-template-columns: 34px 1fr 1fr; gap: 4px; border-radius: var(--radius-md); background: var(--bg-elev-2); box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08), 0 1px 0 rgba(0, 0, 0, 0.25); }
  .primary-nav button { min-height: 34px; display: flex; align-items: center; justify-content: center; gap: 6px; background: transparent; color: var(--text-dim); font-size: var(--font-size-control); }
  .primary-nav button.active { background: rgba(var(--accent-rgb), 0.16); color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .primary-nav .settings-toggle { width: 34px; }
  .primary-nav .settings-toggle:hover:not(:disabled) { background: var(--bg-elev); color: var(--text); }
  label {
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-dim);
    line-height: 1.2;
  }
  .model-missing { margin: 0; color: var(--danger-text); font-size: var(--font-size-caption); }
  .mode-device-hint { margin: 0; color: var(--warning-text); font-size: var(--font-size-caption); line-height: 1.35; }
  .link { background: none; color: var(--accent-ink); padding: 0; }
  .row-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    font-weight: var(--font-weight-medium);
    text-transform: uppercase;
    letter-spacing: var(--tracking-label);
    color: var(--text-dim);
    margin-bottom: 1px;
  }
  .storage { transition: border-color 0.3s ease, background 0.3s ease; }
  .storage.over { border-color: var(--record-color); background: rgba(var(--record-rgb), 0.08); animation: storagePulse 1.6s ease-in-out infinite; }
  .storage-value { color: var(--text-dim); font-size: var(--font-size-control); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage.over .storage-value { color: var(--danger-text); }
  .storage-track { height: 12px; display: flex; gap: 3px; padding: 2px; border-radius: var(--radius-sm); background: var(--bg-elev-2); }
  .storage-track .seg { flex: 1; border-radius: 2px; background: rgba(var(--track-rgb), 0.1); transition: background 0.25s ease; }
  .storage-track .seg.on { background: var(--accent); }
  .storage-meta { color: var(--text-dim); font-size: var(--font-size-caption); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage-warning { margin: 2px 0; color: var(--danger-text); font-size: var(--font-size-caption); overflow-wrap: anywhere; }
  .cleanup { margin-top: 2px; }
  .storage.over .cleanup { background: var(--record-color); border-color: transparent; color: #fff; }
  @keyframes storagePulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(var(--record-rgb), 0); }
    50% { box-shadow: 0 0 0 2px rgba(var(--record-rgb), 0.45); }
  }
  @media (prefers-reduced-motion: reduce) {
    .storage.over { animation: none; }
  }
</style>
