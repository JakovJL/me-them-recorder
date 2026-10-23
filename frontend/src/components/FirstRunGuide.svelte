<script>
  // First-run guide wizard: mic check -> transcription path -> appearance &
  // saving, rendered on the shared Dialog shell. The pure step machine lives
  // in lib/guide.js; durable wizard progress lives in the guideState store.
  // This component owns only ephemeral per-open state (inline errors, the
  // local-setup disclosure, the cloud key field) and the bridge calls that
  // produce each step's one fact (mic seen, path ready).
  import { get } from 'svelte/store';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import { applyTheme, call, showToast, setUiLanguage } from '../lib/bridge.js';
  import {
    canAdvance,
    nextStep,
    guideLocalCardKind,
    guideNemotronQuant,
    GUIDE_STEPS,
  } from '../lib/guide.js';
  import { formatBytes } from '../lib/format.js';
  import { applyLocale, locale, msg, t } from '../lib/i18n.svelte.js';
  import { UI_LANGUAGES } from '../lib/i18n/index.js';
  import { whisperModelEntry } from '../lib/local-models.js';
  import {
    devices,
    guideState,
    micTestLevel,
    modelDownload,
    modelsState,
    settings,
    showLocalSetup,
  } from '../lib/store.js';

  // Presentation-only: the "stuck" offer unfolds into the full flow once the
  // user accepts; the store keeps the backend's variant untouched.
  let acceptedStuck = false;
  let micError = null; // backend payload from a failed test_microphone_start
  let cloudKey = '';
  let cloudError = null; // backend message from a failed Groq key check
  let cloudBusy = false;
  let localBusy = false; // a local-path setup is in flight; blocks re-entry
  let localError = null; // backend payload from a failed local-path call
  let plan = null; // get_local_setup_plan(engine, settings.mode) disclosure payload
  let showAltLocal = false; // reveal toggle: swap the local card to the other local engine
  let selectedLocal = null; // which local variant the user clicked: 'whisper' | 'nemotron'
  let wasOpen = false;

  $: stuckCard = $guideState.variant === 'stuck'
    && $guideState.step === 'mic'
    && !acceptedStuck;
  $: guideStepIndex = Math.max(0, GUIDE_STEPS.indexOf($guideState.step));
  $: cloudDone = $guideState.pathKind === 'cloud' && $guideState.pathReady;
  $: meterPct = Math.round(Math.min(100, Math.max(8, $micTestLevel * 100)));
  $: download = $modelDownload;
  $: localProgress = download
    && download.state === 'running'
    && download.model_id === 'whisper-small';
  $: downloadPct = localProgress && download.total_bytes > 0
    ? Math.min(100, Math.round((download.done_bytes / download.total_bytes) * 100))
    : 0;
  // Consent button label: the plan's components sum to what will download.
  $: localTotalBytes = plan && Array.isArray(plan.components)
    ? plan.components.reduce((sum, component) => sum + (component.download_bytes || 0), 0)
    : 0;

  // Hardware branch: the backend reports CUDA presence in the models
  // snapshot's runtime block (runtime.nvidia_gpu). GPU machines keep the
  // Whisper card primary (the flow they always had); CPU machines lead with
  // the light Nemotron card that runs on the processor. The reveal toggle
  // swaps the single local card slot to the other option.
  $: nvidia = Boolean($modelsState?.runtime?.nvidia_gpu);
  $: primaryCard = guideLocalCardKind(nvidia);
  $: revealedCard = primaryCard === 'whisper' ? 'nemotron' : 'whisper';
  $: localCardKind = showAltLocal ? revealedCard : primaryCard;
  $: liveStreaming = $modelsState?.live_streaming || {};
  $: nemotronReady = Boolean(
    liveStreaming.runtime?.ready
    && (liveStreaming.models || []).some(
      (model) => model.downloaded && model.id === liveStreaming.active_model,
    ),
  );
  // A reopen that lands mid-path with the local path already picked has no
  // click to name the variant: assume the visible card (showAltLocal resets
  // with every open, so that is the hardware-appropriate primary).
  $: if ($guideState.open && $guideState.step === 'path'
    && $guideState.pathKind === 'local' && selectedLocal === null) {
    selectedLocal = localCardKind;
  }

  // First level above silence proves the mic works and unlocks the step.
  $: if ($micTestLevel > 0.02 && !$guideState.micSeen) {
    guideState.update((s) => ({ ...s, micSeen: true }));
  }

  // Every open starts with clean ephemeral state; a reopen that lands
  // mid-flow on the mic step restarts the probe the close dismissed.
  $: {
    if ($guideState.open && !wasOpen) {
      acceptedStuck = false;
      micError = null;
      cloudKey = '';
      cloudError = null;
      cloudBusy = false;
      localBusy = false;
      localError = null;
      plan = null;
      showAltLocal = false;
      selectedLocal = null;
      if ($guideState.step === 'mic') startMicTest();
    }
    wasOpen = $guideState.open;
  }

  // X / Escape stops the probe but never completes the guide: the backend
  // re-offers on a later empty launch. Only "Not now" (stuck) or the finish
  // button call complete_first_run_guide.
  function close() {
    stopMicTest();
    guideState.update((s) => ({ ...s, open: false }));
  }

  async function startMicTest() {
    micError = null;
    const result = await call('test_microphone_start');
    if (result && result.ok === false) micError = result.error || null;
  }

  function stopMicTest() {
    call('test_microphone_stop');
    micTestLevel.set(0);
  }

  // The guide layers above every other dialog, so a needs_local_setup
  // fallback opened while it stays up would sit underneath and be
  // unclickable. Close the guide first (stopping any live mic probe with
  // it), then hand the flow to the app-wide Local-setup dialog.
  function openLocalSetup(fallback) {
    close();
    showLocalSetup(fallback, 'selection');
  }

  function acceptStuck() {
    acceptedStuck = true;
  }

  // Same path as Settings → Appearance: optimistic store, reactive UI,
  // bridge persists and reconfigures the tray in the new language.
  function changeLanguage(value) {
    const next = typeof value === 'string' ? value : value.target.value;
    settings.update((s) => ({ ...s, ui_language: next }));
    applyLocale(next);
    setUiLanguage(next);
  }

  async function declineStuck() {
    // "Not now" is forever: completing the guide stops future offers.
    const result = await call('complete_first_run_guide');
    if (result && result.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    // Decline bypasses close(), so the probe running behind the stuck card
    // must be stopped here — same semantics as close().
    stopMicTest();
    guideState.update((s) => ({ ...s, open: false }));
  }

  async function finish() {
    const result = await call('complete_first_run_guide');
    if (result && result.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    guideState.update((s) => ({ ...s, open: false, handoffPending: true }));
  }

  async function advance() {
    const state = get(guideState);
    // A probe that never started cannot produce micSeen; the brief keeps
    // Continue available so a machine without a working mic can still pass.
    const micSkipped = state.step === 'mic' && Boolean(micError);
    if (!micSkipped && !canAdvance(state.step, state)) return;
    if (state.step === 'personalize') {
      await finish();
      return;
    }
    if (state.step === 'mic') stopMicTest();
    guideState.update((cur) => ({ ...cur, step: nextStep(cur.step) }));
    if (get(guideState).step === 'mic') await startMicTest();
  }

  async function goBack() {
    // Back never clears a fact: micSeen/pathReady stay true, so moving
    // forward again is instant. Returning to the mic step restarts the
    // probe advance() stopped.
    const state = get(guideState);
    const index = GUIDE_STEPS.indexOf(state.step);
    if (index <= 0) return;
    guideState.update((cur) => ({ ...cur, step: GUIDE_STEPS[index - 1] }));
    if (get(guideState).step === 'mic') await startMicTest();
  }

  async function pickLocal() {
    // Clicking the card is interest, not consent: select it and load the
    // size disclosure. The download itself waits for the zone's button.
    if (localBusy) return;
    localBusy = true;
    try {
      localError = null;
      guideState.update((s) => ({ ...s, pathKind: 'local' }));
      selectedLocal = 'whisper';
      const entry = whisperModelEntry('small');
      if (
        get(guideState).pathReady
        && (localProgress || (entry && entry.downloaded))
      ) {
        return; // already started (or done); progress keeps running in background
      }

      // Disclosure payload first: component names + sizes the zone renders
      // before the user consents. Mode lives in settings (v2 dropped the
      // scenario step), so a Settings re-run by a room-mode user keeps the
      // honest pyannote component list. The card promises whisper-small,
      // so the Whisper line is priced explicitly — the settings default is
      // large-v3-turbo and must not leak into the disclosure. (Clicking is
      // not consent: nothing is persisted here; confirmLocalDownload
      // selects small through set_engine.)
      plan = await call('get_local_setup_plan', 'local', get(settings).mode || 'call', 'small');
    } finally {
      localBusy = false;
    }
  }

  async function pickNemotron() {
    // Same contract as pickLocal: clicking selects and loads the disclosure
    // (Live Runtime + GGUF components), the download waits for the zone's
    // button.
    if (localBusy) return;
    localBusy = true;
    try {
      localError = null;
      guideState.update((s) => ({ ...s, pathKind: 'local' }));
      selectedLocal = 'nemotron';
      if (get(guideState).pathReady && nemotronReady) {
        return; // already installed and completed; the consent button finishes setup
      }
      plan = await call('get_local_setup_plan', 'nemotron', get(settings).mode || 'call');
    } finally {
      localBusy = false;
    }
  }

  async function confirmLocalDownload() {
    // The zone's button is the consent: only here does the engine switch and
    // the download start — a curious click on the card must never download.
    if (localBusy) return;
    localBusy = true;
    try {
      localError = null;
      const entry = whisperModelEntry('small');
      if (
        get(guideState).pathReady
        && (localProgress || (entry && entry.downloaded))
      ) {
        return;
      }

      // The engine switch carries the promised model: set_engine('local',
      // 'small') selects and persists small BEFORE the needs_local_setup
      // plan is built, so the fallback dialog and its installer download
      // the card's model, not the large-v3-turbo settings default. (The
      // old set_engine → set_model order lost the selection whenever the
      // fresh-install dialog path returned early.)
      const switched = await call('set_engine', 'local', 'small');
      if (switched && switched.needs_local_setup) {
        openLocalSetup(switched.local_setup);
        return;
      }
      if (switched && switched.ok === false) {
        localError = switched.error || null;
        return;
      }
      // set_model emits no settings event, so the store would keep the stale
      // previous selection and relevance checks (modelDownloadRelevant, the
      // preparing-model gate) would misjudge the small-model download. The
      // model itself is already selected; this call also prewarms it now
      // that the engine is local.
      await call('set_model', 'small');
      settings.update((s) => ({ ...s, model: 'small' }));
      if (entry && entry.downloaded) {
        guideState.update((s) => ({ ...s, pathReady: true }));
        return;
      }
      // Mirror the intent before awaiting the bridge (same as
      // selectWhisperModel): a fast download may clear the store before the
      // promise resolves, and the card must not flash an empty progress bar.
      if (entry) {
        modelDownload.set({
          model_id: entry.id,
          state: 'running',
          done_bytes: 0,
          total_bytes: entry.approx_bytes,
          speed_bps: 0,
          eta_seconds: 0,
          error: null,
        });
      }
      const started = await call('download_model', 'whisper-small');
      if (started && started.ok !== false) {
        guideState.update((s) => ({ ...s, pathReady: true }));
        return;
      }
      modelDownload.set(null);
      localError = (started && started.error) || null;
      if (localError) showToast(localError, 'error');
    } finally {
      localBusy = false;
    }
  }

  async function confirmNemotronDownload() {
    // Mirrors confirmLocalDownload: the consent button switches the engine
    // and lets the setup machinery own the downloads. When components are
    // missing, set_engine refuses with needs_local_setup and the shared
    // LocalSetupDialog installs them (persisting the engine on success) —
    // direct download calls here would be unreachable in the common fresh
    // case. When everything is already installed the switch succeeds and
    // only the quant selection remains.
    if (localBusy) return;
    localBusy = true;
    try {
      localError = null;
      const switched = await call('set_engine', 'nemotron');
      if (switched?.needs_local_setup) { openLocalSetup(switched.local_setup); return; }
      if (switched?.ok === false) { localError = switched.error || null; return; }
      // Keep the quant the user already downloaded (a Q8 user re-running
      // the guide must not be switched to an undownloaded Q4); Q4 stays
      // the fresh-install default. The bridge answer is checked: a refused
      // switch (locked config, invalid id) surfaces inline instead of
      // marking the path ready with settings pointing at an undownloaded
      // quant.
      const quant = guideNemotronQuant(
        get(settings).live_streaming_model,
        liveStreaming.models || [],
      );
      const applied = await call('set_live_streaming_model', quant);
      if (applied && applied.ok === false) {
        localError = applied.error || null;
        return;
      }
      settings.update((s) => ({ ...s, engine: 'nemotron', live_streaming_model: quant }));
      guideState.update((s) => ({ ...s, pathKind: 'local', pathReady: true }));
    } finally {
      localBusy = false;
    }
  }

  function pickCloud() {
    cloudError = null;
    guideState.update((s) => ({ ...s, pathKind: 'cloud' }));
  }

  async function verifyCloudKey() {
    if (cloudBusy) return;
    cloudBusy = true;
    cloudError = null;
    // save_credentials (not verify-only) persists the key to .env and
    // refreshes the backend's in-memory key, so the first Stop after the
    // guide can actually authenticate. An empty field keeps the stored key
    // (backend resolves it) — same semantics as the Settings card.
    const result = await call('save_credentials', cloudKey.trim(), '');
    cloudBusy = false;
    if (!result || result.ok === false) {
      // The save itself failed (locked configuration, .env write error).
      cloudError = (result && result.error) || null;
      return;
    }
    if (result.groq && result.groq.ok === false) {
      // Saved, but the key did not verify: show the backend's reason inline.
      cloudError = result.groq.message || null;
      return;
    }
    const switched = await call('set_engine', 'groq');
    if (switched && switched.needs_local_setup) {
      openLocalSetup(switched.local_setup);
      return;
    }
    if (switched && switched.ok === false) {
      cloudError = switched.error || null;
      return;
    }
    guideState.update((s) => ({ ...s, pathKind: 'cloud', pathReady: true }));
  }

  // ---- personalize step ---------------------------------------------------
  // Every control applies immediately through its existing setter (same as
  // Settings), so leaving the step via «Дальше» needs no extra commit and
  // the defaults are always a complete answer.
  function setGuideTheme(value) {
    settings.update((s) => ({ ...s, theme: value }));
    applyTheme(value);
    call('set_theme', value);
  }

  function setGuideAutoSaveSummary(event) {
    const checked = event.target.checked;
    settings.update((s) => ({ ...s, auto_save_analysis: checked }));
    call('set_auto_save_analysis', checked);
  }

  function setGuideDeleteWav(value) {
    settings.update((s) => ({ ...s, delete_wav_after: value }));
    call('set_delete_wav', value);
  }

  async function setGuideMeName(event) {
    const name = (event.currentTarget.value || '').trim();
    const previous = get(settings).me_name || '';
    settings.update((s) => ({ ...s, me_name: name }));
    const result = await call('set_me_name', name);
    if (!result || result.ok === false) {
      settings.update((s) => ({ ...s, me_name: previous }));
      return;
    }
    settings.update((s) => ({ ...s, me_name: result.me_name }));
  }
</script>

{#if $guideState.open}
  <Dialog
    title={stuckCard ? $t('guide.stuckTitle') : $t('guide.title')}
    onClose={close}
    size="md"
    zIndex={170}
    backdropClickable={false}
    closeAriaLabel={$t('guide.close')}
  >
    {#if stuckCard}
      <p class="lead">{$t('guide.stuckLead')}</p>
      <div class="stuck-actions">
        <button class="btn btn-primary" on:click={acceptStuck}>{$t('guide.continue')}</button>
        <button class="btn btn-ghost" on:click={declineStuck}>{$t('guide.stuckNo')}</button>
      </div>
    {:else}
      <div class="step-head">
        <span class="eyebrow">{$t('guide.step', { current: guideStepIndex + 1, total: GUIDE_STEPS.length })}</span>
        <div class="step-track" aria-hidden="true">
          {#each GUIDE_STEPS as _step, index}
            <span class="step-seg" class:done={index <= guideStepIndex}></span>
          {/each}
        </div>
      </div>
      {#key $guideState.step}
      <div class="step mount-fade">
      {#if $guideState.step === 'mic'}
      <p class="lead">{$t('guide.micLead')}</p>
      <div class="mic-row">
        <div class="meter" aria-hidden="true">
          <div class="meter-fill" class:active={$micTestLevel > 0.02} style={`height:${meterPct}%`}></div>
        </div>
        <div class="mic-copy">
          <strong>{$devices.mic || $t('guide.micLead')}</strong>
          <small class="hint">{$t('guide.micHint')}</small>
          {#if micError}
            <p class="card-error notice danger" role="alert">
              {$msg(micError, 'error.micTestFailed')}
              {' '}{$t('guide.micSilent')}
            </p>
          {:else if !$guideState.micSeen}
            <small class="hint dim">{$t('guide.micSilent')}</small>
          {/if}
        </div>
      </div>
      {:else if $guideState.step === 'path'}
      <p class="lead">{$t('guide.pathLead')}</p>
      <div class="hw-verdict">
        <span class="hint hw-text">{$t(nvidia ? 'guide.detectedGpu' : 'guide.detectedCpu')}</span>
        <button class="hw-toggle" on:click={() => { showAltLocal = !showAltLocal; }}>
          {$t('guide.showOtherLocal')}
        </button>
      </div>
      <div class="choices">
        <div class="choice">
          {#if localCardKind === 'whisper'}
          <button
            class="choice-card panel"
            class:selected={$guideState.pathKind === 'local' && selectedLocal === 'whisper'}
            on:click={pickLocal}
          >
            <span class="choice-copy">
              <strong>{$t('guide.pathLocal')}</strong>
              <small class="hint">{$t('guide.pathLocalDesc')}</small>
            </span>
          </button>
          {#if $guideState.pathKind === 'local' && selectedLocal === 'whisper'}
            <p class="hint choice-note">{$t('guide.pathLocalQuality')}</p>
            {#if plan && plan.components && plan.components.length}
              <ul class="plan">
                {#each plan.components as component}
                  <li class="hint">
                    <span>{$t(component.name_key, { name: component.name || '' })}</span>
                    <small>{formatBytes(component.download_bytes, $t, $locale)}</small>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if localProgress}
              <div class="download">
                <div class="download-head">
                  <span>{$t('guide.downloading')}</span>
                  <strong>{downloadPct}%</strong>
                </div>
                <div class="progress progress-lg"><div class="progress-fill" style={`width:${downloadPct}%`}></div></div>
              </div>
            {:else if $guideState.pathReady}
              <p class="hint ready">{$t('guide.pathReady')}</p>
            {:else}
              <button
                class="btn btn-primary dl-btn"
                disabled={localBusy}
                on:click={confirmLocalDownload}
              >
                {$t('guide.startDownload', { size: formatBytes(localTotalBytes, $t, $locale) })}
              </button>
            {/if}
            {#if localError}
              <p class="card-error notice danger" role="alert">{$msg(localError, 'error.unexpected')}</p>
            {/if}
          {/if}
          {:else}
            <button
              class="choice-card panel"
              class:selected={$guideState.pathKind === 'local' && selectedLocal === 'nemotron'}
              on:click={pickNemotron}
            >
              <span class="choice-copy">
                <strong>{$t('guide.nemotronTitle')}</strong>
                <small class="hint">{$t('guide.nemotronDesc')}</small>
              </span>
            </button>
            {#if $guideState.pathKind === 'local' && selectedLocal === 'nemotron'}
              {#if plan && plan.components && plan.components.length}
                <ul class="plan">
                  {#each plan.components as component}
                    <li class="hint">
                      <span>{$t(component.name_key, { name: component.name || '' })}</span>
                      <small>{formatBytes(component.download_bytes, $t, $locale)}</small>
                    </li>
                  {/each}
                </ul>
              {/if}
              {#if $guideState.pathReady}
                <p class="hint ready">{$t('guide.pathReady')}</p>
              {:else}
                <button
                  class="btn btn-primary dl-btn"
                  disabled={localBusy}
                  on:click={confirmNemotronDownload}
                >
                  {$t('guide.startDownload', { size: formatBytes(localTotalBytes, $t, $locale) })}
                </button>
              {/if}
              {#if localError}
                <p class="card-error notice danger" role="alert">{$msg(localError, 'error.unexpected')}</p>
              {/if}
            {/if}
          {/if}
        </div>
        <div class="choice">
          <button
            class="choice-card panel"
            class:selected={$guideState.pathKind === 'cloud'}
            on:click={pickCloud}
          >
            <span class="choice-copy">
              <strong>{$t('guide.pathCloud')}</strong>
              <small class="hint">{$t('guide.pathCloudDesc')}</small>
            </span>
          </button>
          {#if $guideState.pathKind === 'cloud'}
            <div class="cloud-key">
              <input
                class="input"
                type="password"
                placeholder={$t('guide.keyPlaceholder')}
                aria-label={$t('guide.keyPlaceholder')}
                bind:value={cloudKey}
                disabled={cloudBusy || cloudDone}
                on:keydown={(event) => { if (event.key === 'Enter') verifyCloudKey(); }}
              />
              <button
                class="btn btn-ghost"
                disabled={cloudBusy || cloudDone}
                on:click={verifyCloudKey}
              >
                {cloudBusy ? $t('settings.verifying') : $t('settings.verifyOnly')}
              </button>
            </div>
            {#if cloudDone}
              <p class="hint ready">{$t('guide.pathReady')}</p>
            {/if}
            {#if cloudError}
              <p class="card-error notice danger" role="alert">{$msg(cloudError, 'error.unexpected')}</p>
            {/if}
          {/if}
        </div>
      </div>
      {:else if $guideState.step === 'personalize'}
      <p class="lead">{$t('guide.personalizeLead')}</p>
      <div class="pers">
        <div class="pers-row">
          <div class="pers-copy">
            <strong>{$t('guide.themeLabel')}</strong>
          </div>
          <div class="pers-pair">
            <button
              class="pers-opt choice-chip"
              class:selected={$settings.theme !== 'light'}
              aria-pressed={$settings.theme !== 'light'}
              on:click={() => setGuideTheme('dark')}
            >{$t('guide.themeDark')}</button>
            <button
              class="pers-opt choice-chip"
              class:selected={$settings.theme === 'light'}
              aria-pressed={$settings.theme === 'light'}
              on:click={() => setGuideTheme('light')}
            >{$t('guide.themeLight')}</button>
          </div>
        </div>
        <div class="pers-row">
          <div class="pers-copy">
            <strong>{$t('guide.autoSaveSummary')}</strong>
            <small class="hint" id="guide-autosave-summary-desc">{$t('guide.autoSaveSummaryHint')}</small>
          </div>
          <label class="pers-toggle check-row">
            <input
              type="checkbox"
              aria-label={$t('guide.autoSaveSummary')}
              aria-describedby="guide-autosave-summary-desc"
              checked={$settings.auto_save_analysis}
              on:change={setGuideAutoSaveSummary}
            />
            <span class="check-state">{$settings.auto_save_analysis ? $t('common.yes') : $t('common.no')}</span>
          </label>
        </div>
        <div class="pers-row">
          <div class="pers-copy">
            <strong>{$t('guide.sourceAudioLabel')}</strong>
            <small class="hint">{$t('guide.sourceAudioHint')}</small>
          </div>
          <div class="pers-pair">
            <button
              class="pers-opt choice-chip"
              class:selected={!$settings.delete_wav_after}
              aria-pressed={!$settings.delete_wav_after}
              on:click={() => setGuideDeleteWav(false)}
            >{$t('guide.sourceAudioKeep')}</button>
            <button
              class="pers-opt choice-chip"
              class:selected={$settings.delete_wav_after}
              aria-pressed={$settings.delete_wav_after}
              on:click={() => setGuideDeleteWav(true)}
            >{$t('guide.sourceAudioDelete')}</button>
          </div>
        </div>
        <div class="pers-row">
          <div class="pers-copy">
            <strong>{$t('guide.meNameLabel')}</strong>
          </div>
          <input
            class="input pers-name"
            type="text"
            value={$settings.me_name || ''}
            placeholder={$t('guide.meNamePlaceholder')}
            aria-label={$t('guide.meNameLabel')}
            on:change={setGuideMeName}
          />
        </div>
      </div>
      {/if}
      </div>
      {/key}
    {/if}
    <svelte:fragment slot="footer">
      <div class="guide-lang">
        <Dropdown
          value={$locale}
          options={UI_LANGUAGES.map((lang) => ({ value: lang.key, label: lang.label }))}
          ariaLabel={$t('settings.interfaceLanguage')}
          on:change={(e) => changeLanguage(e.detail)}
        />
      </div>
      {#if !stuckCard}
        {#if guideStepIndex > 0}
          <button class="btn btn-ghost" on:click={goBack}>{$t('guide.back')}</button>
        {/if}
        <button
          class="btn btn-primary"
          disabled={!micError && (localBusy || !canAdvance($guideState.step, $guideState))}
          on:click={advance}
        >
          {$t($guideState.step === 'personalize' ? 'guide.finish' : 'guide.continue')}
        </button>
      {/if}
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .lead { margin: 2px 0 12px; color: var(--text); }

  /* Step header: a mono counter and a three-segment track — the wizard's
     only progress chrome. */
  .step-head { display: flex; align-items: center; gap: 10px; margin: 0 0 12px; }
  .step-track { display: flex; flex: 1; gap: 4px; }
  .step-seg { height: 3px; flex: 1; border-radius: 2px; background: var(--border); }
  .step-seg.done { background: var(--accent); }

  /* Personalize step: label + control rows, everything preselected so the
     step never blocks. Selection highlights with the action color like the
     path cards above. */
  .pers { display: grid; gap: 10px; }
  .pers-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    border: 1px solid var(--border); border-radius: var(--radius);
    background: var(--bg-elev);
    padding: 10px 12px;
  }
  .pers-copy { display: grid; gap: 2px; min-width: 0; }
  .pers-copy strong { color: var(--text); font-size: var(--font-size-control); }
  .pers-pair { display: flex; gap: 6px; flex: 0 0 auto; }
  .pers-opt { border-radius: var(--radius); padding: 5px 10px; font-size: var(--font-size-control); cursor: pointer; }
  .pers-toggle {
    flex: 0 0 auto;
  }
  .pers-name { width: 140px; }

  .hw-verdict {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin: 0 0 12px;
    padding: 0 2px;
  }
  .hw-toggle {
    padding: 0;
    border: none;
    background: none;
    color: var(--accent-ink);
    font-size: var(--font-size-caption);
    text-decoration: underline;
    text-underline-offset: 2px;
    cursor: pointer;
    white-space: nowrap;
  }
  .hw-toggle:hover { filter: brightness(1.15); }
  .hw-toggle:active { filter: brightness(0.92); }

  .guide-lang { margin-right: auto; }

  .stuck-actions { display: flex; flex-wrap: wrap; gap: 9px; }
  .stuck-actions button { padding: 9px 14px; }

  .choices { display: grid; gap: 12px; }
  .choice { display: flex; flex-direction: column; gap: 6px; }
  .choice-note { margin: 0; padding: 0 12px; }
  .dl-btn { align-self: flex-start; margin-left: 12px; padding: 9px 14px; }

  .choice-card {
    width: 100%;
    padding: 11px 13px;
    text-align: left;
    color: var(--text);
    cursor: pointer;
  }
  .choice-card:hover { border-color: var(--accent); }
  .choice-card:active { background: var(--hover-quiet); }
  .choice-card.selected {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 8%, var(--card-bg));
  }
  .choice-copy { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .choice-copy strong {
    font-size: var(--font-size-body);
    line-height: var(--line-height-tight);
    font-weight: var(--font-weight-semibold);
    color: var(--text);
  }
  .choice-copy small { margin: 0; }

  .hint.ready { color: var(--success-text); }

  .plan { margin: 0; padding: 0 12px; list-style: none; display: grid; gap: 4px; }
  .plan li { display: flex; justify-content: space-between; gap: 12px; }
  .plan small { font-variant-numeric: tabular-nums; }

  .download { display: flex; flex-direction: column; gap: 5px; padding: 0 12px; }
  .download-head {
    display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
    color: var(--text-dim); font-size: var(--font-size-caption);
  }
  .download-head strong { color: var(--text); font-variant-numeric: tabular-nums; }

  .cloud-key { display: flex; gap: 9px; }
  .cloud-key input { flex: 1; min-width: 0; height: 44px; }
  .cloud-key button { height: 44px; padding: 0 14px; flex: 0 0 auto; }

  .mic-row { display: flex; align-items: center; gap: 14px; }
  .meter {
    width: 14px; height: 72px; flex: 0 0 14px;
    display: flex; align-items: flex-end;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg-elev-2);
    overflow: hidden;
  }
  .meter-fill { width: 100%; background: var(--vu-green); transition: height 0.12s ease; }
  .meter-fill.active { background: var(--accent); }
  .mic-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
  .mic-copy strong { font-size: var(--font-size-body); color: var(--text); }
  .mic-copy small.dim { opacity: 0.85; }

  .card-error {
    margin: 0;
    padding: 8px 10px;
    font-size: var(--font-size-caption);
    line-height: 1.45;
  }
</style>
