<script>
  import {
    Briefcase, FileText, HardDrive, History, Lock, Mic, Phone, RefreshCw, Settings, Users, Video, Volume2,
  } from 'lucide-svelte';
  import Dropdown from './Dropdown.svelte';
  import GlossaryRow from './GlossaryRow.svelte';
  import SidebarSummary from './SidebarSummary.svelte';
  import AiHelperRow from './AiHelperRow.svelte';
  import HistoryFilters from './HistoryFilters.svelte';
  import {
    settings, devices, recState, transcriptionState, analysisState,
    questionState, storage, view, settingsOpen, modelsState,
    modelDownload, desiredSettingsSection, batch, channelHealth,
    showLocalSetup, currentMeeting, hasTranscript,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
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

  // The AI-helper picker stays live during capture (the backend reads the
  // provider at admission); saving, the final pass and a batch still lock it.
  $: aiLocked = navLocked || batchRunning;
  $: showMeetingTab = Boolean($currentMeeting?.stem && $hasTranscript);

  function openSettingsAt(section) {
    if (locked) return;
    if (section) desiredSettingsSection.set(section);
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
      // Interview for Call. The backend announces either change itself, and
      // the scenario flag mirrors the mode.
      ...(result?.mode !== undefined ? { mode: result.mode } : {}),
      ...(key === 'mode' ? { interview_enabled: value === 'interview' } : {}),
    }));
    if (key === 'mode' && value === 'interview') {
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

  $: m = $settings;

  // --- Capture mode tiles ----------------------------------------------------
  // The one choice made before nearly every recording, shown whole: four
  // tiles with the selected mode's hint underneath instead of a dropdown.
  const MODE_ICONS = { call: Phone, room: Users, online: Video, interview: Briefcase };
  // Two-person modes on the first row, many-voice modes on the second, the
  // Interview mode last; unknown future modes keep their backend order.
  const MODE_ORDER = ['call', 'room', 'online', 'interview'];
  const modeRank = (value) => {
    const index = MODE_ORDER.indexOf(value);
    return index < 0 ? MODE_ORDER.length : index;
  };
  $: modeTiles = [...(m.mode_values || [])].sort((a, b) => modeRank(a) - modeRank(b)).map((value) => ({
    value,
    label: $t('sidebar.modeTile.' + value),
    hint: $t('mode.' + value + '.hint'),
    icon: MODE_ICONS[value] || Mic,
    disabled: ['room', 'online'].includes(value) && roomBlockedByDevice,
  }));
  $: modeHint = $t('mode.' + (m.mode || 'call') + '.hint');

  function selectMode(value) {
    if (locked || value === m.mode) return;
    changeSetting('set_mode', 'mode', value);
  }

  // --- Recognition summary ------------------------------------------------------
  // Type, model, language and live text are set once, so they fold into one
  // summary line; the controls open in place below it.
  let recognitionOpen = false;
  $: modelLabel = [...whisperOptions, ...liveOptions, ...nativeOptions, ...cloudOptions]
    .find((option) => option.value === m.model)?.label || m.model || '—';
  $: typeLabel = $t(type === 'cloud' ? 'sidebar.typeCloud' : 'sidebar.typeLocal');
  $: liveState = nemotronEngine ? $t('sidebar.liveStateAlways')
    : nativeEngine ? $t('sidebar.liveStateFinal')
    : m.live_transcription ? $t('sidebar.liveStateChunks') : $t('sidebar.liveStateOff');
  $: liveSetupNeeded = nemotronEngine && !liveRuntimeReady;
  $: recognitionSub = liveSetupNeeded
    ? $t('sidebar.liveRuntimeMissing')
    : $t('sidebar.recognitionSummary', { language: $t(`language.${m.language}`), live: liveState });

  // --- Device level meters while capturing --------------------------------
  const METER_BARS = 6;
  const meterBars = Array.from({ length: METER_BARS });
  function litBars(level) {
    return Math.max(0, Math.min(METER_BARS, Math.round((Number(level) || 0) * METER_BARS)));
  }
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
  <nav class="primary-nav" class:three={showMeetingTab} aria-label={$t('sidebar.nav')}>
    <button class:active={$view === 'recorder'} on:click={() => view.set('recorder')} disabled={navLocked} title={$t('sidebar.recording')}>
      {#if active}<span class="lamp danger rec-lamp" aria-hidden="true"></span>{:else}<Mic size={15} />{/if}
      <span class="nav-label">{$t('sidebar.recording')}</span>
    </button>
    <button class:active={$view === 'history'} on:click={() => view.set('history')} disabled={navLocked} title={$t('sidebar.history')}>
      <History size={15} /><span class="nav-label">{$t('sidebar.history')}</span>
    </button>
    {#if showMeetingTab}
      <button
        class="current-meeting"
        class:active={$view === 'transcript'}
        on:click={() => view.set('transcript')}
        disabled={navLocked}
        title={$t('workspace.title')}
      ><FileText size={15} /><span class="nav-label">{$t('sidebar.meetingTab')}</span></button>
    {/if}
  </nav>

  {#if $view === 'history'}
    <!-- Browsing the archive needs its filters, not the recording rack; the
         Recording tab brings the rack back. -->
    <HistoryFilters />
  {:else}
  {#if active}
    <p class="locked-note" role="note"><Lock size={13} aria-hidden="true" />{$t('sidebar.lockedRecording')}</p>
  {/if}

  <section class="group modes-group">
    <span class="eyebrow" id="sidebar-mode-label">{$t('sidebar.capturePrompt')}</span>
    <div class="modes" id="mode" role="radiogroup" aria-labelledby="sidebar-mode-label">
      {#each modeTiles as tile (tile.value)}
        <button
          class="mode-tile"
          class:active={m.mode === tile.value}
          type="button"
          role="radio"
          aria-checked={m.mode === tile.value}
          data-mode={tile.value}
          disabled={locked || tile.disabled}
          title={tile.hint}
          on:click={() => selectMode(tile.value)}
        >
          <svelte:component this={tile.icon} size={15} aria-hidden="true" />
          <span class="mode-label">{tile.label}</span>
        </button>
      {/each}
    </div>
    <p class="hint mode-hint">{modeHint}</p>
    {#if roomBlockedByDevice}
      <p class="hint warn mode-device-hint" role="note">{$t('sidebar.roomCpuHint')}</p>
    {/if}
  </section>

  <SidebarSummary
    id="sidebar-recognition"
    bind:open={recognitionOpen}
    title={modelLabel}
    badge={typeLabel}
    openTitle={$t('sidebar.recognition')}
    sub={recognitionSub}
    locked={active}
    warn={liveSetupNeeded}
  >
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

    <div class="field live">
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
    </div>
  </SidebarSummary>

  <AiHelperRow disabled={aiLocked} />

  <GlossaryRow disabled={selectionLocked} />

  <section class="group sound">
    <div class="row-head">
      <span class="eyebrow">{$t('sidebar.sound')}</span>
      <button
        class="icon-link"
        type="button"
        on:click={refreshDevices}
        disabled={locked}
        aria-label={$t('sidebar.refresh')}
        title={$t('sidebar.refresh')}
      ><RefreshCw size={13} /></button>
    </div>
    <div class="device-row">
      <span class="device-icon" title={$t('sidebar.mic')}><Mic size={14} aria-hidden="true" /></span>
      <Dropdown
        id="mic"
        value={$devices.mic}
        options={$devices.mic_values.map((d) => ({ value: d.name, label: d.automatic ? `${$t('device.auto')} ${d.name}` : d.name }))}
        disabled={locked}
        ariaLabel={$t('sidebar.mic')}
        on:change={(e) => selectMic($devices.mic_values.find((d) => d.name === e.detail))}
      />
      {#if active && $channelHealth.me}
        <span class="device-meter" role="meter" aria-label={$t('sidebar.mic')} aria-valuemin="0" aria-valuemax="1" aria-valuenow={$channelHealth.me.level || 0}>
          {#each meterBars as _, i}<span class:on={i < litBars($channelHealth.me.level)}></span>{/each}
        </span>
      {/if}
    </div>
    <div class="device-row">
      <span class="device-icon" title={$t('sidebar.systemSound')}><Volume2 size={14} aria-hidden="true" /></span>
      <Dropdown
        id="loopback"
        value={$devices.loopback}
        options={$devices.loopback_values.map((d) => ({ value: d.name, label: d.automatic ? `${$t('device.auto')} ${d.name}` : d.name }))}
        disabled={locked}
        ariaLabel={$t('sidebar.systemSound')}
        on:change={(e) => selectLoopback($devices.loopback_values.find((d) => d.name === e.detail))}
      />
      {#if active && $channelHealth.them}
        <span class="device-meter" role="meter" aria-label={$t('sidebar.systemSound')} aria-valuemin="0" aria-valuemax="1" aria-valuenow={$channelHealth.them.level || 0}>
          {#each meterBars as _, i}<span class:on={i < litBars($channelHealth.them.level)}></span>{/each}
        </span>
      {/if}
    </div>
  </section>

  {#if $storage.over_limit}
    <div class="storage-alert" role="alert">
      <HardDrive size={15} aria-hidden="true" />
      <span class="storage-copy">
        <span class="hint danger">{$t('sidebar.storageFull', {
          bytes: formatBytes($storage.bytes, $t, $locale),
          limit: formatBytes($storage.limit_bytes, $t, $locale),
        })}</span>
        <button class="btn-link" type="button" on:click={() => openSettingsAt('recording')} disabled={locked}>{$t('sidebar.storageManage')}</button>
      </span>
    </div>
  {/if}

  {/if}

  <div class="sidebar-foot">
    <button
      class="settings-toggle"
      type="button"
      on:click={() => openSettingsAt('')}
      disabled={locked}
      title={locked ? $t('sidebar.lockedHint') : $t('sidebar.settings')}
    >
      <Settings size={15} /><span>{$t('sidebar.settings')}</span>
    </button>
  </div>
</aside>

<style>
  .sidebar {
    width: 264px;
    flex: 0 0 264px;
    /* The control surface is the rack beside the transport: the warm
       instrument-panel face the Interview rail shares. */
    background: var(--panel-bg);
    border-right: 1px solid var(--border);
    padding: 12px;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow-y: auto;
  }
  .sidebar.collapsed { display: none; }
  /* Views only: Settings is an action that opens a dialog, so it lives in
     the footer instead of posing as a tab. */
  .primary-nav { padding: 3px; display: grid; grid-template-columns: 1fr 1fr; gap: 3px; border-radius: var(--radius-md); background: var(--bg-elev-2); box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08), 0 1px 0 rgba(0, 0, 0, 0.25); }
  .primary-nav.three { grid-template-columns: 1fr 1fr 1fr; }
  .primary-nav button { position: relative; min-width: 0; min-height: 32px; padding: 0 6px; display: flex; align-items: center; justify-content: center; gap: 6px; background: transparent; color: var(--text-dim); font-size: var(--font-size-control); }
  .primary-nav button:hover:not(:disabled):not(.active) { background: var(--hover-strong); color: var(--text); }
  .primary-nav button.active { background: var(--accent); color: var(--on-accent); font-weight: var(--font-weight-semibold); box-shadow: 0 4px 12px rgba(var(--accent-rgb), 0.28); }
  .nav-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  /* A live recording keeps a lit record lamp on its tab from every view. */
  .rec-lamp { flex: 0 0 7px; }
  .primary-nav button.active .rec-lamp { --lamp-color: var(--on-accent); box-shadow: none; }
  /* Three tabs share ~76px each: the icons step aside so the longest
     localized label (fr "Enregistrer", 62px) still fits whole, and the
     record lamp moves to the tab's corner instead of taking label room. */
  .primary-nav.three button :global(svg) { display: none; }
  .primary-nav.three .rec-lamp { position: absolute; top: 5px; right: 5px; }
  /* Daylight: the recessed well and lamp glow belong to the dark console;
     in light the nav sits directly on the panel, framed by a hairline. */
  :global([data-theme="light"]) .primary-nav {
    background: transparent;
    border: 1px solid var(--border);
    box-shadow: none;
  }
  :global([data-theme="light"]) .primary-nav button.active { box-shadow: none; }
  .locked-note {
    margin: 0; padding: 8px 10px; display: flex; align-items: flex-start; gap: 8px;
    border-radius: var(--radius-md); background: var(--surface-subtle);
    color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4;
  }
  .locked-note :global(svg) { flex: 0 0 auto; margin-top: 1px; }
  .group { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
  /* A field: the silk-screen caption hugs its control (3px). */
  .field {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .modes { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .mode-tile {
    min-width: 0; min-height: 38px; padding: 0 9px;
    display: flex; align-items: center; gap: 8px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); color: var(--text); font-size: var(--font-size-control); text-align: left;
  }
  .mode-tile :global(svg) { flex: 0 0 auto; color: var(--text-dim); }
  .mode-tile:hover:not(:disabled):not(.active) { border-color: var(--accent-border-mid); }
  .mode-tile.active { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.1); font-weight: var(--font-weight-medium); }
  .mode-tile.active :global(svg) { color: var(--accent-ink); }
  .mode-tile:disabled { opacity: 0.45; }
  .mode-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mode-hint { margin: 0 2px; }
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
  .icon-link {
    width: 22px; height: 22px; padding: 0; display: grid; place-items: center;
    border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-dim);
  }
  .icon-link:hover:not(:disabled) { color: var(--accent-ink); background: var(--hover-quiet); }
  .icon-link:disabled { opacity: 0.45; }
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
  /* Sound: an icon names each input, so the rows carry no captions. */
  .device-row { display: flex; align-items: center; gap: 7px; min-width: 0; }
  .device-row :global(.dropdown) { flex: 1; min-width: 0; }
  .device-icon { flex: 0 0 auto; display: inline-flex; color: var(--text-dim); }
  .device-meter { flex: 0 0 auto; display: inline-flex; gap: 2px; }
  .device-meter span { width: 3px; height: 11px; border-radius: 1px; background: rgba(var(--track-rgb), 0.18); }
  .device-meter span.on { background: var(--vu-green); }
  .storage-alert {
    padding: 9px 10px; display: flex; gap: 9px; align-items: flex-start;
    border: 1px solid color-mix(in srgb, var(--danger-text) 45%, var(--border));
    border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--danger-text) 7%, transparent);
  }
  .storage-alert :global(svg) { flex: 0 0 auto; margin-top: 1px; color: var(--danger-text); }
  .storage-copy { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; min-width: 0; overflow-wrap: anywhere; }
  .sidebar-foot { margin-top: auto; padding-top: 10px; border-top: 1px solid var(--border); }
  .settings-toggle {
    width: 100%; min-height: 32px; padding: 0 9px;
    display: flex; align-items: center; gap: 9px;
    border: 0; border-radius: var(--radius-sm); background: transparent;
    color: var(--text); font-size: var(--font-size-control); text-align: left;
  }
  .settings-toggle :global(svg) { color: var(--text-dim); }
  .settings-toggle:hover:not(:disabled) { background: var(--hover-strong); }
  .settings-toggle:active:not(:disabled) { background: var(--hover-pressed); }
  .settings-toggle:disabled { opacity: 0.45; }
</style>
