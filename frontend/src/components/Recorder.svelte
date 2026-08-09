<script>
  import { onDestroy } from 'svelte';
  import { get } from 'svelte/store';
  import { level, channelHealth, captureWarning, recState, recordingElapsed, transcriptionState, liveActive, meetingTitle, meetingGlossary, modelDownload, settings, themName, importChoice, roomMaxSpeakers } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { start, stop, pause, transcribeFile, transcribeImportedFile } from '../lib/recorder.js';
  import { _hhmmss } from '../lib/format.js';
  import { Loader2, Pause, Square, Play, FileAudio } from 'lucide-svelte';
  import LivePanel from './LivePanel.svelte';
  import Expandable from './Expandable.svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import { normalizeGlossary } from '../lib/glossary.js';
  import ChipInput from './ChipInput.svelte';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  $: saving = $recState === 'saving';
  // Capture is only "live" while recording (or paused mid-recording). After
  // Stop the backend publishes one frozen channel-health snapshot and stops
  // emitting levels, so showing the meters/ring any longer would look like the
  // recording is still running (the final transcription can take a while).
  $: capturing = recording || paused;
  $: levelPct = capturing ? Math.min(1, $level) : 0;
  $: live = $liveActive;
  // The explicit bridge state keeps progress/error/ready UI independent from
  // localized status-message wording.
  $: transcribing = $transcriptionState === 'running';
  // A download/prewarm only blocks recording when it is relevant to the
  // selected engine/mode, so Groq/Call can start while a local model warms.
  $: modelPreparing = modelDownloadRelevant($modelDownload, $settings);
  $: idle = !recording && !paused && !saving && !transcribing && !modelPreparing;

  let lastThemSent = '';
  $: if ($themName !== lastThemSent) {
    lastThemSent = $themName;
    try { call('set_them_name', $themName || ''); } catch { /* bridge not ready */ }
  }

  // Imported-audio flow: after the native picker returns, an inline card shows
  // the chosen filename and, when speaker diarization is available, a "split
  // speakers" toggle. ``importSplit`` is local card state reset each time a
  // new file is picked; the default mirrors the most common case (split).
  let importSplit = true;
  let importMaxSpeakers = null;
  const speakerLimits = Array.from({ length: 9 }, (_, index) => index + 2);

  async function pickAudioFile() {
    const result = await transcribeFile();
    if (!result) return;
    importSplit = true;
    importMaxSpeakers = null;
    importChoice.set(result);
  }

  function cancelImport() {
    importChoice.set(null);
  }

  async function startImportTranscription() {
    const choice = get(importChoice);
    if (!choice) return;
    const withDiarization = choice.diarization_available ? importSplit : false;
    importChoice.set(null);
    // The optimistic ``transcription_state=running`` + rollback lives in the
    // ``transcribeImportedFile`` wrapper (mirroring ``stop``), so the idle
    // section collapses immediately while a synchronous rejection restores it.
    await transcribeImportedFile(
      choice.path,
      withDiarization,
      withDiarization ? importMaxSpeakers : null,
    );
  }

  function stateLabel(channel, translate, translateMessage) {
    if (!channel) return '';
    if (channel.state === 'missing') return translate('recorder.noData');
    if (channel.state === 'silent') return translate('recorder.weakSignal');
    return translateMessage(channel.message);
  }

  // --- Peak hold ----------------------------------------------------------
  // Tracks the loudest observed level per channel and slowly decays so the
  // user sees both the live level and the recent crest. Pure local UI state;
  // the bridge keeps emitting the live level as before.
  //
  // Reactive blocks only ever RAISE the peak; decay happens exclusively in a
  // setInterval. Writing the decay inside a `$:` block would re-trigger the
  // block on every assignment and collapse the peak to the live level within
  // a single tick.
  let peakMe = 0;
  let peakThem = 0;
  let peakDecayTimer = null;

  $: if ($channelHealth?.me) {
    const live = $channelHealth.me.level || 0;
    if (live > peakMe) peakMe = live;
    ensurePeakDecay();
  }
  $: if ($channelHealth?.them) {
    const live = $channelHealth.them.level || 0;
    if (live > peakThem) peakThem = live;
    ensurePeakDecay();
  }

  function ensurePeakDecay() {
    if (peakDecayTimer) return;
    peakDecayTimer = setInterval(() => {
      const liveMe = $channelHealth?.me?.level || 0;
      const liveThem = $channelHealth?.them?.level || 0;
      // Only decay; never raise — raising is the reactive block's job.
      if (peakMe > liveMe) peakMe = Math.max(liveMe, peakMe - 0.05);
      if (peakThem > liveThem) peakThem = Math.max(liveThem, peakThem - 0.05);
      if (peakMe <= liveMe && peakThem <= liveThem && peakDecayTimer) {
        clearInterval(peakDecayTimer);
        peakDecayTimer = null;
      }
    }, 100);
  }

  onDestroy(() => {
    if (peakDecayTimer) clearInterval(peakDecayTimer);
  });
</script>

<section class="recorder" class:live>
  <div class="topbar">
  <div class="recbar">
  <div class="stage">
    <div class="rings" class:recording>
      <span class="ring r1"></span>
      <span class="ring r2"></span>
      <span class="ring r3"></span>
    </div>

    <svg class="level" viewBox="0 0 120 120">
      <circle class="lvl-bg" cx="60" cy="60" r="54" />
      <circle
        class="lvl-fg"
        cx="60" cy="60" r="54"
        stroke-dasharray="339.29"
        stroke-dashoffset={339.29 * (1 - levelPct)}
      />
    </svg>

     <button
       class="record"
       class:recording
       class:idle
       disabled={!recording && !paused && (saving || transcribing || modelPreparing)}
       on:click={recording || paused ? stop : start}
       aria-label={$t(recording || paused ? 'rightbar.stop' : 'recorder.ariaRecord')}
     >
       {#if recording || paused}<Square size={40} color="#fff" />
       {:else if saving || modelPreparing}<Loader2 class="spin" size={38} color="#fff" />
       {:else}<span class="dot"></span>{/if}
     </button>
   </div>

   <div class="timer">{_hhmmss($recordingElapsed)}</div>

   {#if recording || paused}
     <div class="transport">
       <button
         class="transport-pause"
         class:resume={paused}
         on:click={pause}
         aria-label={$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
       >
         {#if paused}<Play size={16} color="#fff" />{:else}<Pause size={16} color="#fff" />{/if}
         {$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
       </button>
     </div>
   {/if}
   </div>

  <div class="channels">
    {#if capturing && $channelHealth.me}
      <div class="channel {$channelHealth.me.state}">
        <div class="channel-head">
          <span>{$t('recorder.mic')}</span>
          <span>{stateLabel($channelHealth.me, $t, $msg)}</span>
        </div>
        <div class="meter">
          <span style={`width: ${$channelHealth.me.level * 100}%`}></span>
          <span class="peak" style={`left: ${peakMe * 100}%`} aria-hidden="true"></span>
        </div>
      </div>
    {/if}
    {#if capturing && $channelHealth.mode === 'call' && $channelHealth.them}
      <div class="channel {$channelHealth.them.state}">
        <div class="channel-head">
          <span>{$t('recorder.systemSound')}</span>
          <span>{stateLabel($channelHealth.them, $t, $msg)}</span>
        </div>
        <div class="meter">
          <span style={`width: ${$channelHealth.them.level * 100}%`}></span>
          <span class="peak" style={`left: ${peakThem * 100}%`} aria-hidden="true"></span>
        </div>
      </div>
    {/if}
  </div>
  </div>

  {#if $captureWarning}
    <div class="capture-warning" role="alert">{$msg($captureWarning)}</div>
  {/if}

  {#if idle}
    <input
      class="input meeting-title"
      bind:value={$meetingTitle}
      placeholder={$t('recorder.titlePlaceholder')}
      aria-label={$t('recorder.titlePlaceholder')}
      maxlength="120"
    />
    {#if $settings.mode === 'call' && !$importChoice}
      <input
        class="input them-name"
        bind:value={$themName}
        placeholder={$t('recorder.themNamePlaceholder')}
        aria-label={$t('recorder.themNamePlaceholder')}
        maxlength="60"
      />
    {/if}
    {#if ['room', 'online'].includes($settings.mode) && !$importChoice}
      <label class="speaker-limit">
        <span>{$t('diarization.maxSpeakers')}</span>
        <select bind:value={$roomMaxSpeakers} aria-label={$t('diarization.maxSpeakers')}>
          <option value={null}>{$t('diarization.auto')}</option>
          {#each speakerLimits as count}
            <option value={count}>{$t('diarization.atMost', { count })}</option>
          {/each}
        </select>
        <small>{$t('diarization.limitHint')}</small>
      </label>
    {/if}
    <div class="meeting-glossary">
      <span class="meeting-glossary-label">{$t('recorder.glossaryTitle')}</span>
      <ChipInput
        values={$meetingGlossary}
        placeholder={$t('glossary.placeholder')}
        ariaLabel={$t('recorder.glossaryTitle')}
        on:change={(e) => meetingGlossary.set(normalizeGlossary(e.detail))}
      />
      <span class="meeting-glossary-hint">{$t('recorder.glossaryHint')}</span>
    </div>

    <div class="import-block">
      <Expandable open={!$importChoice}>
        <div class="import-pick">
          <button
            class="btn btn-ghost import-btn"
            type="button"
            on:click={pickAudioFile}
            aria-label={$t('recorder.transcribeFileAria')}
            title={$t('recorder.transcribeFile')}
          >
            <FileAudio size={16} />
            <span>{$t('recorder.transcribeFile')}</span>
          </button>
          <span class="import-hint">{$t('recorder.importHint')}</span>
        </div>
      </Expandable>
      <Expandable open={!!$importChoice}>
        <div class="import-card" role="group" aria-label={$t('import.title')}>
          {#if $importChoice}
          <div class="import-head">
            <FileAudio size={16} />
            <strong>{$t('import.title')}</strong>
          </div>
          <p class="import-file">{$t('import.selectedFile', { name: $importChoice.name })}</p>
          {#if $importChoice.diarization_available}
            <label class="import-split">
              <input type="checkbox" bind:checked={importSplit} />
              <span>
                <span class="import-split-label">{$t('import.splitSpeakers')}</span>
                <small>{$t('import.splitHint')}</small>
              </span>
            </label>
            {#if importSplit}
              <label class="speaker-limit import-speaker-limit">
                <span>{$t('diarization.maxSpeakers')}</span>
                <select bind:value={importMaxSpeakers} aria-label={$t('diarization.maxSpeakers')}>
                  <option value={null}>{$t('diarization.auto')}</option>
                  {#each speakerLimits as count}
                    <option value={count}>{$t('diarization.atMost', { count })}</option>
                  {/each}
                </select>
                <small>{$t('diarization.limitHint')}</small>
              </label>
            {/if}
          {:else}
            <p class="import-nosplit">{$t('import.noSplitHint')}</p>
          {/if}
          <div class="import-actions">
            <button class="btn btn-ghost import-cancel" type="button" on:click={cancelImport}>
              {$t('import.cancel')}
            </button>
            <button class="btn btn-primary import-go" type="button" on:click={startImportTranscription}>
              {$t('import.transcribe')}
            </button>
          </div>
          {/if}
        </div>
      </Expandable>
    </div>
  {/if}

  <LivePanel />
</section>

<style>
  .recorder {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: safe center;
    overflow-x: hidden;
    overflow-y: auto;
    padding-block: 14px;
    box-sizing: border-box;
    gap: 18px;
    user-select: none;
    position: relative;
    transition: gap 0.28s ease, padding 0.28s ease, justify-content 0.28s ease;
  }
  /* When the live transcript drawer is open, the centered record UI morphs into
     a compact horizontal status bar at the top (pulsing dot + timer + two mini
     meters) so the transcript can use the rest of the panel. The morph animates
     via size/axis transitions; flex-direction reflows to a row. */
  .recorder.live {
    justify-content: flex-start;
    overflow: hidden;
    padding: 14px 0 0;
    gap: 12px;
  }
  .topbar { display: contents; }
  .recorder.live .topbar {
    display: flex;
    flex-direction: row;
    align-items: center;
    gap: 18px;
  }
  .recbar {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
    transition: gap 0.28s ease;
  }
  .recorder.live .recbar {
    flex-direction: row;
    align-items: center;
    gap: 16px;
  }
  .recorder.live .stage { width: 44px; height: 44px; }
  .recorder.live .level { display: none; }
  .recorder.live .rings { width: 34px; height: 34px; }
  .recorder.live .record { width: 38px; height: 38px; }
  .recorder.live .record .dot { width: 12px; height: 12px; }
  .recorder.live .record :global(svg) { width: 18px; height: 18px; }
  .recorder.live .timer { font-size: 18px; }
  .recorder.live .channels {
    flex-direction: row;
    width: auto;
    gap: 16px;
    align-items: center;
  }
  .recorder.live .channel { width: 92px; }
  .recorder.live .channel-head { display: none; }
  .recorder.live .meter { height: 6px; }
  .recorder.live .hint,
  .recorder.live .capture-warning { display: none; }
  /* Concentric "stage": a fixed square that absolutely centers every child so
     the red button, the level ring, and the pulse rings all share one center. */
  .stage {
    position: relative;
    width: 200px;
    height: 200px;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: width 0.28s ease, height 0.28s ease;
  }
  .rings { position: absolute; z-index: 1; width: 120px; height: 120px; transition: width 0.28s ease, height 0.28s ease; }
  .ring {
    position: absolute; inset: 0; border-radius: 50%;
    border: 2px solid rgba(192,57,43,0.25);
    opacity: 0;
  }
  .rings.recording .ring { animation: expand 1.8s ease-out infinite; }
  .rings.recording .r2 { animation-delay: 0.6s; }
  .rings.recording .r3 { animation-delay: 1.2s; }
  /* level ring sits between the rings (z1) and the button (z2) */
  .level { position: absolute; z-index: 1; width: 200px; height: 200px; transform: rotate(-90deg); opacity: 0.5; pointer-events: none; transition: width 0.28s ease, height 0.28s ease; }
  .lvl-bg { fill: none; stroke: rgba(200,205,212,0.16); stroke-width: 6; }
  .lvl-fg { fill: none; stroke: #e74c3c; stroke-width: 6; stroke-linecap: round; transition: stroke-dashoffset 0.1s linear; }
  .record {
    position: relative;
    z-index: 2;
    width: 120px; height: 120px; border-radius: 50%;
    background: #c0392b; color: #fff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 0 10px rgba(192,57,43,0.15);
    transition: width 0.28s ease, height 0.28s ease;
  }
  .record.paused { background: #d98000; box-shadow: 0 0 0 10px rgba(217,128,0,0.15); }
  .record.idle { animation: breathe 2.4s ease-in-out infinite; }
  .record .dot { width: 26px; height: 26px; border-radius: 50%; background: #fff; }
  @keyframes breathe {
    0%, 100% { transform: scale(1); }
    50% { transform: scale(1.04); }
  }
  @keyframes expand {
    0% { transform: scale(1); opacity: 0.6; }
    100% { transform: scale(1.9); opacity: 0; }
  }
  .timer { font-size: var(--font-size-display); font-weight: var(--font-weight-bold); font-variant-numeric: tabular-nums; transition: font-size 0.28s ease; }
  .channels { width: min(420px, 90%); display: flex; flex-direction: column; gap: 9px; transition: width 0.28s ease; }
  .channel { display: flex; flex-direction: column; gap: 5px; }
  .channel-head { display: flex; justify-content: space-between; gap: 12px; font-size: var(--font-size-control); color: var(--text-dim); }
  .channel-head span:first-child { color: var(--text); font-weight: var(--font-weight-semibold); }
  .meter { height: 8px; overflow: hidden; border-radius: var(--radius-full); background: rgba(200,205,212,0.16); position: relative; }
  .meter > span:not(.peak) { display: block; height: 100%; min-width: 2px; border-radius: inherit; background: #4caf78; transition: width 0.12s linear; }
  .meter .peak {
    position: absolute; top: -1px; bottom: -1px; width: 2px;
    background: rgba(255, 255, 255, 0.85);
    box-shadow: 0 0 4px rgba(255, 255, 255, 0.5);
    pointer-events: none;
    transform: translateX(-1px);
  }
  .channel.silent .meter > span:not(.peak) { background: #d69a28; }
  .channel.missing .meter > span:not(.peak) { background: #d84a4a; }
  .channel.silent .channel-head span:last-child { color: var(--warning-text); }
  .channel.missing .channel-head span:last-child { color: var(--danger-text); font-weight: var(--font-weight-semibold); }
  .capture-warning { width: min(520px, 90%); padding: 10px 12px; border: 1px solid var(--danger-border); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--danger-border) 12%, transparent); color: var(--danger-text); font-size: var(--font-size-body); text-align: center; }
  .meeting-title { width: min(320px, 80%); text-align: center; }
  .them-name { width: min(320px, 80%); text-align: center; }
  .speaker-limit { width: min(320px, 80%); display: flex; flex-direction: column; gap: 5px; color: var(--text-dim); font-size: var(--font-size-caption); text-align: center; }
  .speaker-limit > span { color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); }
  .speaker-limit select { width: 100%; height: 36px; padding: 0 10px; border: 1px solid var(--border); border-radius: var(--radius-sm); outline: none; background: var(--bg-elev-2); color: var(--text); font-size: var(--font-size-control); }
  .speaker-limit select:focus { border-color: var(--accent); }
  .speaker-limit small { line-height: 1.35; }
  .import-speaker-limit { width: 100%; text-align: left; }
  .meeting-glossary { width: min(360px, 86%); display: flex; flex-direction: column; gap: 6px; }
  .meeting-glossary-label { font-size: var(--font-size-control); color: var(--text-dim); font-weight: var(--font-weight-semibold); text-align: center; }
  .meeting-glossary-hint { font-size: var(--font-size-caption); color: var(--text-dim); text-align: center; }
  .import-btn {
    min-height: 38px; padding: 0 16px; border-radius: var(--radius-full);
    color: var(--text); font-weight: var(--font-weight-semibold);
  }
  .import-btn:hover { border-color: var(--accent); color: var(--accent-hover); }
  .import-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .import-hint { font-size: var(--font-size-caption); color: var(--text-dim); text-align: center; margin-top: -6px; }
  /* The recorder column is centered with a flex gap, so the pick button and
     the import card live inside a single flex item: a collapsed Expandable
     would otherwise add phantom gap space around itself. The Expandables
     inside swap (pick out, card in) without any inter-gap. */
  .import-block { width: min(360px, 86%); display: flex; flex-direction: column; align-items: center; }
  .import-block :global(.expandable) { width: 100%; }
  .import-pick { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 18px; }
  .import-card {
    width: 100%;
    display: flex; flex-direction: column; gap: 9px;
    padding: 14px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); box-shadow: var(--shadow-soft);
  }
  .import-head { display: flex; align-items: center; gap: 8px; color: var(--accent-hover); }
  .import-head strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .import-file {
    margin: 0; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-elev-2);
    color: var(--text); font-size: var(--font-size-control);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .import-split { display: flex; align-items: flex-start; gap: 9px; cursor: pointer; }
  .import-split input { margin-top: 3px; accent-color: var(--accent); }
  .import-split span { display: flex; flex-direction: column; gap: 2px; }
  .import-split-label { font-size: var(--font-size-control); color: var(--text); font-weight: var(--font-weight-semibold); }
  .import-split small { font-size: var(--font-size-caption); color: var(--text-dim); line-height: 1.4; }
  .import-nosplit { margin: 0; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-elev-2); color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  .import-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 2px; }
  .import-cancel {
    padding: 8px 14px; color: var(--text-dim); font-weight: var(--font-weight-semibold);
  }
  .import-cancel:hover { color: var(--text); border-color: var(--text-dim); }
  .import-go {
    padding: 8px 16px; font-weight: var(--font-weight-semibold);
  }
  .transport { display: flex; gap: 10px; margin-top: 2px; }
  .transport-pause {
    display: inline-flex; align-items: center; gap: 7px;
    padding: 9px 16px; border-radius: var(--radius-full);
    border: 1px solid var(--border); background: var(--bg-elev-2);
    color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold);
  }
  .transport-pause:hover { border-color: var(--accent); }
  .transport-pause.resume { color: var(--warning-text); border-color: rgba(224, 164, 88, 0.35); }
  .recorder.live .transport { margin-left: 6px; }
</style>
