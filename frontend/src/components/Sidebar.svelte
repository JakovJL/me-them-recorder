<script>
  import { FileText, History, Mic, Settings } from 'lucide-svelte';
  import Dropdown from './Dropdown.svelte';
  import GlossaryRow from './GlossaryRow.svelte';
  import {
    settings, devices, recState, transcriptionState, analysisState,
    questionState, storage, view, settingsOpen, transcriptDraft, transcriptQuality, modelsState,
    modelDownload, desiredSettingsSection, batch,
    showLocalSetup, currentMeeting, hasTranscript,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { locale, t, msg } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { modelSelectionLocked, whisperModelOptions, liveModelOptions, nativeModelOptions, groqModelOptions, selectTranscriptionModel } from '../lib/local-models.js';

  export let collapsed = false;

  $: active = ['recording', 'paused', 'saving', 'save_error'].includes($recState);
  // View navigation stays available while capture runs: browsing history does
  // not touch the recording, the top bar keeps the REC indicator, and the
  // global hotkey still stops it. Only the save/retry moment and the final
  // transcription keep the views locked (their retry lives on the recorder
  // view); configuration controls stay locked while any work runs.
  $: navLocked = ['saving', 'save_error'].includes($recState) || $transcriptionState === 'running';
  // A batch drives the same engine pool and the backend refuses every
  // configuration write while it runs (`_configuration_locked`), so the
  // capture chain (mode, devices, Settings, live controls, cleanup) locks
  // with it — but navigation keeps working: the top bar's batch action and
  // the queue card on the recorder stay reachable while the queue runs.
  $: batchRunning = $batch.state === 'running';
  // A running summary/question locks the workspace-level configuration (mode,
  // devices, Settings) but NOT the transcription pick: engine, model, and
  // language only shape the NEXT transcription, and the running job snapshots
  // its provider/model/key at admission — the same exemption the analysis
  // setters have always had (`ignore_analysis_jobs`).
  $: locked = active || navLocked || batchRunning || $analysisState === 'running' || $questionState === 'running';
  $: selectionLocked = active || navLocked || batchRunning;
  // A running download holds the download lock and rejects a competing
  // selection, so the Model picker locks with it; a prewarm does not — the
  // backend re-warms the newly chosen size when the current load lands
  // (`models.py`), so switching models while one loads into memory is allowed.
  // A live quant/runtime download locks its own engine's picker only.
  $: modelLocked = selectionLocked
    || modelSelectionLocked($modelDownload, $settings)
    || ((nemotronEngine || nativeEngine) && liveDownloading);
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
    if (locked || !value) return;
    const loopback = $devices.loopback;
    devices.update((d) => ({ ...d, mic: value.name }));
    call('set_devices', value.name, loopback);
  }

  function selectLoopback(value) {
    if (locked || !value) return;
    const mic = $devices.mic;
    devices.update((d) => ({ ...d, loopback: value.name, loopback_auto: value.automatic }));
    call('set_devices', mic, value.name);
  }

  async function changeSetting(method, key, value, lock = locked) {
    if (lock) return;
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
    settings.update((current) => ({
      ...current,
      [key]: value,
      ...(result?.engine !== undefined
        ? {
            engine: result.engine,
            model: result.model,
            local_engine: result.local_engine ?? current.local_engine,
            live_transcription:
              result.live_transcription ?? current.live_transcription,
            live_transcription_method:
              result.live_transcription_method
              ?? current.live_transcription_method,
          }
        : {}),
      // Interview and the streaming engine move together: choosing Interview
      // may switch the engine, and leaving the streaming engine leaves
      // Interview for Call. The backend announces either change itself.
      ...(result?.mode !== undefined ? { mode: result.mode } : {}),
    }));
    if (key === 'mode' && value === 'interview') {
      settings.update((current) => ({ ...current, interview_enabled: true }));
      window.dispatchEvent(new CustomEvent('interview-prepare'));
    }
  }

  $: type = m.engine === 'groq' ? 'cloud' : 'local';
  $: whisperOptions = whisperModelOptions($modelsState.models || [], $modelDownload);
  $: liveOptions = liveModelOptions(liveStreaming.models || [], liveDownload);
  $: nativeOptions = nativeModelOptions(liveStreaming.models || [], liveDownload);
  $: cloudOptions = groqModelOptions(m.groq_model_values || []);

  function withIcon(option) {
    return {
      ...option,
      icon: option.downloading
        ? 'spinner'
        : (option.downloaded ? '' : 'download'),
    };
  }

  $: modelOptions = type === 'cloud'
    ? [{ label: $t('sidebar.typeCloud'), options: cloudOptions }]
    : [
        { label: $t('sidebar.modelGroupWhisper'), options: whisperOptions.map(withIcon) },
        { label: $t('sidebar.modelGroupNemotron'), options: liveOptions.map(withIcon) },
        { label: $t('sidebar.modelGroupNative'), options: nativeOptions.map(withIcon) },
      ];

  async function setType(value) {
    if (selectionLocked || type === value) return;
    const target = value === 'cloud'
      ? 'groq'
      : (['nemotron', 'native'].includes(m.local_engine) ? m.local_engine : 'local');
    changeSetting('set_engine', 'engine', target, selectionLocked);
  }

  async function changeModel(value) {
    if (modelLocked) return;
    const option = [...whisperOptions, ...liveOptions, ...nativeOptions, ...cloudOptions]
      .find((candidate) => candidate.value === value);
    if (!option) return;
    await selectTranscriptionModel(option);
  }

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

  // Source-audio cleanup scope: how old a file must be before the sweep
  // touches it. "all" keeps the historic delete-everything behavior; the
  // day-based options delete only recordings older than the window.
  const CLEANUP_SCOPES = [
    { value: 'all', days: null },
    { value: '7d', days: 7 },
    { value: '30d', days: 30 },
    { value: '90d', days: 90 },
  ];
  let cleanupScope = 'all';
  $: cleanupDays = CLEANUP_SCOPES.find((s) => s.value === cleanupScope)?.days ?? null;
  $: cleanupOptions = CLEANUP_SCOPES.map((s) => ({
    value: s.value,
    label: s.days === null ? $t('sidebar.cleanupScopeAll') : $t('sidebar.cleanupScopeDays', { days: s.days }),
  }));
  // A scoped sweep may still be a no-op when every recording is younger than
  // the window; the backend then reports how many files it kept.
  $: cleanupDisabled = locked || $transcriptDraft || $storage.count === 0;

  async function clearWavs() {
    const current = $storage;
    const days = cleanupDays;
    const message = $t(
      days === null ? 'sidebar.confirmClear' : 'sidebar.confirmClearOlder',
      { count: current.count, bytes: formatBytes(current.bytes, $t, $locale), path: current.path, days },
    );
    const confirmed = await confirmDialog({
      title: $t('dialog.titleClearAudio'),
      message:
        $transcriptQuality === 'quick'
          ? message + '\n\n' + $t('sidebar.quickImproveLost')
          : message,
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('clear_recordings', days);
    if (result.storage) storage.set(result.storage);
    if (result.ok) {
      const skipped = Number(result.skipped) || 0;
      const protectedDrafts = Number(result.protected_drafts) || 0;
      let note = '';
      if (days !== null && skipped > 0) {
        note += ` ${$t('sidebar.clearedSkipped', { skipped })}`;
      }
      if (protectedDrafts > 0) {
        note += ` ${$t('sidebar.clearedProtectedDrafts', { count: protectedDrafts })}`;
      }
      showToast(
        $t('sidebar.clearedWav', { deleted: result.deleted, freed: formatBytes(result.freed_bytes, $t, $locale) }) + note,
        'ok',
      );
    } else {
      showToast($t('sidebar.clearFailed'), 'error');
    }
  }

  $: m = $settings;
  $: languageOptions = m.language_values.map((value) => ({
    value,
    label: $t(`language.${value}`),
  }));

  // --- Live transcription module -------------------------------------------
  // Whisper and Groq offer Off / By chunks; Nemotron is always streaming, so
  // it shows an explanatory note instead of a control. The runtime + quant
  // install state is shown inline so starting a recording never bounces the
  // user into Settings just to fetch a missing component. Deep controls
  // (chunk interval, post-Stop policy) stay in Settings via the "Live
  // settings…" link.
  $: liveStreaming = $modelsState.live_streaming || {
    models: [], runtime: {}, download: null, total_bytes: 0, cache_path: '',
  };
  $: nemotronEngine = m.engine === 'nemotron';
  $: nativeEngine = m.engine === 'native';
  $: liveRuntimeReady = Boolean(liveStreaming.runtime?.ready);
  $: liveDownload = liveStreaming.download || null;
  $: liveDownloading = liveDownload?.state === 'running';
  $: liveLocked = locked || liveDownloading;
  $: isRoom = m.mode === 'room';

  function downloadProgress(dl) {
    return {
      percent: dl.total_bytes ? Math.min(100, Math.round((dl.done_bytes / dl.total_bytes) * 100)) : 0,
      done: formatBytes(dl.done_bytes, $t, $locale),
      total: formatBytes(dl.total_bytes, $t, $locale),
      speed: '',
    };
  }

  function setLiveMode(value) {
    if (locked) return;
    if (value === 'off') {
      if (!m.live_transcription) return;
      settings.update((s) => ({ ...s, live_transcription: false }));
      call('set_live_transcription', false);
      return;
    }
    if (isRoom) return;
    settings.update((s) => ({
      ...s,
      live_transcription: true,
      live_transcription_method: value,
    }));
    if (!m.live_transcription) call('set_live_transcription', true);
    if (m.live_transcription_method !== value) call('set_live_transcription_method', value);
  }

  function openLiveSettings() {
    if (locked) return;
    desiredSettingsSection.set('transcription');
    settingsOpen.set(true);
  }

  async function downloadLiveRuntime() {
    const result = await call('download_live_runtime');
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }

  function cancelLiveDownload() {
    call('cancel_live_download');
  }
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
    {#if $currentMeeting?.stem && $hasTranscript}
      <button
        class="current-meeting"
        class:active={$view === 'transcript'}
        on:click={() => view.set('transcript')}
        disabled={navLocked}
      ><FileText size={16} />{$t('workspace.title')}</button>
    {/if}
  </nav>

  <section class="module capture">
    <div class="row-head"><span class="eyebrow">{$t('sidebar.capture')}</span></div>
    <div class="field">
      <label class="eyebrow" for="mode">{$t('sidebar.mode')}</label>
      <Dropdown
        id="mode"
        value={m.mode}
        options={m.mode_values.map((v) => ({
          value: v,
          label: $t('mode.' + v),
          hint: $t('mode.' + v + '.hint'),
          disabled: ['room', 'online'].includes(v) && roomBlockedByDevice,
        }))}
        disabled={locked}
        ariaLabel={$t('sidebar.mode')}
        on:change={(e) => changeSetting('set_mode', 'mode', e.detail)}
      />
    </div>
    {#if roomBlockedByDevice}
      <p class="hint warn mode-device-hint" role="note">{$t('sidebar.roomCpuHint')}</p>
    {/if}

    <div class="field">
      <span class="eyebrow">{$t('sidebar.type')}</span>
      <div class="seg-control type-seg" role="group" aria-label={$t('sidebar.type')}>
        <button
          class:active={type === 'local'}
          disabled={selectionLocked}
          aria-pressed={type === 'local'}
          on:click={() => setType('local')}
        >{$t('sidebar.typeLocal')}</button>
        <button
          class:active={type === 'cloud'}
          disabled={selectionLocked}
          aria-pressed={type === 'cloud'}
          on:click={() => setType('cloud')}
        >{$t('sidebar.typeCloud')}</button>
      </div>
    </div>
    {#if nemotronEngine}
      <p class="hint engine-hint" role="note">{$t('sidebar.nemotronEngineHint')}</p>
    {:else if nativeEngine}
      <p class="hint engine-hint" role="note">{$t('sidebar.nativeEngineHint')}</p>
    {/if}

    <div class="field">
      <label class="eyebrow" for="model">{$t('sidebar.model')}</label>
      <Dropdown
        id="model"
        value={m.model}
        options={modelOptions}
        disabled={modelLocked}
        ariaLabel={$t('sidebar.model')}
        on:change={(e) => changeModel(e.detail)}
      />
    </div>

    <div class="field">
      <label class="eyebrow" for="language">{$t('sidebar.language')}</label>
      <Dropdown
        id="language"
        value={m.language}
        options={languageOptions}
        disabled={selectionLocked}
        ariaLabel={$t('sidebar.language')}
        on:change={(e) => changeSetting('set_language', 'language', e.detail, selectionLocked)}
      />
    </div>

    <GlossaryRow disabled={selectionLocked} />
  </section>

  <section class="module live">
    <div class="row-head">
      <span class="eyebrow">{$t('settings.liveTranscription')}</span>
      <button class="btn-link" on:click={openLiveSettings} disabled={locked}>{$t('sidebar.liveSettings')}</button>
    </div>
    {#if nemotronEngine}
      <p class="hint live-note" role="note">{$t('sidebar.liveAlwaysOn')}</p>
      {#if !liveRuntimeReady}
        <div class="live-install">
          <span class="live-install-name">{$t('settings.liveRuntime')}</span>
          {#if liveDownload?.component === 'runtime' && liveDownloading}
            <span class="live-install-progress">{$t('settings.localModelsProgress', downloadProgress(liveDownload))}</span>
            <button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>
          {:else}
            <button class="btn btn-primary btn-sm" on:click={downloadLiveRuntime} disabled={liveLocked}>{$t('settings.localModelsDownload')}</button>
          {/if}
        </div>
      {/if}
    {:else if nativeEngine}
      <p class="hint live-note" role="note">{$t('sidebar.nativeFinalOnly')}</p>
    {:else}
      <div class="seg-control live-seg" role="group" aria-label={$t('settings.liveMethod')}>
        <button
          class:active={!m.live_transcription}
          disabled={liveLocked}
          aria-pressed={!m.live_transcription}
          on:click={() => setLiveMode('off')}
        >{$t('sidebar.liveOff')}</button>
        <button
          class:active={m.live_transcription}
          disabled={liveLocked || isRoom}
          aria-pressed={m.live_transcription}
          on:click={() => setLiveMode('chunked')}
        >{$t('settings.liveMethodChunked')}</button>
      </div>
      {#if isRoom}
        <p class="hint warn live-note" role="note">{$t('settings.liveOnlyCall')}</p>
      {/if}
    {/if}
  </section>

  <section class="module devices">
    <div class="row-head">
      <span class="eyebrow">{$t('sidebar.devices')}</span>
      <button class="btn-link" on:click={refreshDevices} disabled={locked}>{$t('sidebar.refresh')}</button>
    </div>
    <div class="field">
      <label class="eyebrow" for="mic">{$t('sidebar.mic')}</label>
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
      <label class="eyebrow" for="loopback">{$t('sidebar.systemSound')}</label>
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
      <span class="eyebrow">{$t('sidebar.sourceRecordings')}</span>
      <span class="storage-value">{formatBytes($storage.bytes, $t, $locale)}</span>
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
    <div class="storage-meta">{$t('sidebar.storageMeta', { count: $storage.count, limit: formatBytes($storage.limit_bytes, $t, $locale) })}</div>
    {#if $storage.over_limit}
      <p class="hint danger storage-warning" role="alert">{$t('sidebar.storageWarning', { path: $storage.path })}</p>
    {/if}
    <div class="cleanup-scope">
      <Dropdown
        value={cleanupScope}
        options={cleanupOptions}
        ariaLabel={$t('sidebar.cleanupScopeAria')}
        on:change={(e) => (cleanupScope = e.detail)}
      />
    </div>
    <button class="btn btn-ghost btn-block cleanup" on:click={clearWavs} disabled={cleanupDisabled}>{$t('sidebar.cleanupWav')}</button>
  </section>

</aside>

<style>
  .sidebar {
    width: 300px;
    flex: 0 0 300px;
    /* The control surface is the rack beside the transport: the warm
       instrument-panel face the Interview rail shares. */
    background: var(--panel-bg);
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
  .primary-nav button.active { background: var(--accent); color: var(--on-accent); font-weight: var(--font-weight-semibold); box-shadow: 0 4px 12px rgba(var(--accent-rgb), 0.28); }
  /* Daylight: the recessed well and lamp glow belong to the dark console;
     in light the nav sits directly on the panel, framed by a hairline. */
  :global([data-theme="light"]) .primary-nav {
    background: transparent;
    border: 1px solid var(--border);
    box-shadow: none;
  }
  :global([data-theme="light"]) .primary-nav button.active { box-shadow: none; }
  .primary-nav .settings-toggle { width: 34px; }
  .primary-nav .current-meeting { grid-column: 1 / -1; overflow-wrap: anywhere; }
  .primary-nav .settings-toggle:hover:not(:disabled) { background: var(--hover-strong); color: var(--text); }
  .primary-nav .settings-toggle:active:not(:disabled) { background: var(--hover-pressed); color: var(--text); }
  .mode-device-hint { margin: 0; }
  /* The Nemotron engine note under Type: informational, not a warning, so
     it reads as guidance rather than an alarm. */
  .engine-hint { margin: 0; }
  .row-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 1px;
  }
  /* Live transcription: Whisper and Groq offer Off | By chunks; Nemotron has
     no control because it is always streaming. */
  .live-seg { display: grid; grid-template-columns: 1fr 1fr; gap: 3px; }
  .live-seg button { min-height: 30px; padding: 0 4px; }
  .live-note { margin: 0; }
  .live-install {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px 8px;
    font-size: var(--font-size-caption);
    line-height: 1.3;
  }
  .live-install-name { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-dim); }
  .live-install-progress { color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-micro); }
  .storage { transition: border-color 0.3s ease, background 0.3s ease; }
  .storage.over { border-color: var(--record-color); background: rgba(var(--record-rgb), 0.08); animation: storagePulse 1.6s ease-in-out infinite; }
  .storage-value { color: var(--text-dim); font-size: var(--font-size-control); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage.over .storage-value { color: var(--danger-text); }
  .storage-track { height: 12px; display: flex; gap: 3px; padding: 2px; border-radius: var(--radius-sm); background: var(--bg-elev-2); }
  .storage-track .seg { flex: 1; border-radius: 2px; background: rgba(var(--track-rgb), 0.1); transition: background var(--dur-fast) ease; }
  .storage-track .seg.on { background: var(--accent); }
  .storage-meta { color: var(--text-dim); font-size: var(--font-size-caption); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage-warning { margin: 2px 0; overflow-wrap: anywhere; }
  .cleanup { margin-top: 2px; }
  .cleanup-scope { margin-top: 6px; }
  .cleanup-scope :global(.dropdown) { width: 100%; }
  .cleanup-scope :global(.trigger) { width: 100%; justify-content: space-between; }
  .storage.over .cleanup { background: var(--record-color); border-color: transparent; color: #fff; }
  @keyframes storagePulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(var(--record-rgb), 0); }
    50% { box-shadow: 0 0 0 2px rgba(var(--record-rgb), 0.45); }
  }
  @media (prefers-reduced-motion: reduce) {
    .storage.over { animation: none; }
  }
</style>
