<script>
  import { onDestroy, onMount } from 'svelte';
  import { get } from 'svelte/store';
  import { level, channelHealth, recState, displayDuration, transcriptionState, transcriptionStage, transcriptionProgress, liveActive, modelDownload, modelsState, settings, importChoice, batchChoice, batch, roomMaxSpeakers, interviewSession, recordTabDismissedInterview, recordingContext, recordingContextBusy, hasWav, hasTranscript, devices, audioDevices, headsetLine, localSetup, recordReadiness, readinessAttention, windowVisible } from '../lib/store.js';
  import { recordReadiness as deriveReadiness } from '../lib/readiness.js';
  import { formatBytes } from '../lib/format.js';
  import RecordReadiness from './RecordReadiness.svelte';
  import { call, showToast } from '../lib/bridge.js';
  import { start, stop, retrySave, pause, transcribe, transcribeFiles, transcribeImportedFile, transcribeImportedBatch, cancelBatch } from '../lib/recorder.js';
  import { can, refusal, defers } from '../lib/admission.js';
  import { recordingReadout } from '../lib/format.js';
  import { Loader2, Pause, Play, FileAudio, Files, Check, X, RotateCcw, Upload } from 'lucide-svelte';
  import LivePanel from './LivePanel.svelte';
  import InterviewSetup from './InterviewSetup.svelte';
  import InterviewPanel from './InterviewPanel.svelte';
  import KnownNameInput from './KnownNameInput.svelte';
  import { interviewVisible, recordTabHidesInterview, DISC_DEMO } from '../lib/interview.js';
  import { soundCheck, resetSoundCheck } from '../lib/sound-check.js';
  import { discHeadset, microphoneLabel, outputLabel } from '../lib/headset.js';
  import Dropdown from './Dropdown.svelte';
  import Expandable from './Expandable.svelte';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import { motionReduced } from '../lib/motion.js';
  import TranscriptionProgress from './TranscriptionProgress.svelte';
  import ConversationDisc from './ConversationDisc.svelte';
  import MeetAutoCard from './MeetAutoCard.svelte';
  import { transcriptionSession, batchTranscriptionSession, postTranscriptionRunning } from '../lib/transcription-presentation.js';

  // The conversation disc is the transport. `?disc=demo` (Vite dev only)
  // feeds it a synthetic meeting for design work.
  const discDemo = DISC_DEMO;
  // While the recorder is on screen and idle, the disc runs the sound check
  // by itself: level probes on the devices the next recording would use,
  // nothing recorded — so a working (or silent) microphone is visible
  // without pointing at anything. It closes a moment after the page hides
  // or the recorder leaves the screen, at once at Start (the backend closes
  // it there by itself as well), and reopens on the new devices when the
  // microphone, system sound or mode changes.
  const DISC_HIDE_LINGER_MS = 2000;
  // A refused open (the bridge still starting, a device busy) is retried a
  // few times; after that it waits for the next device, mode or visibility
  // change instead of polling the microphone forever.
  const DISC_RETRY_MS = 1500;
  const DISC_RETRIES = 3;
  let disc = null;
  let discChannels = [];
  let discOpened = false;     // the check answered: its channel list is final
  let discChecking = false;   // a check is opening or open
  let discSleepTimer = null;
  let discRetryTimer = null;
  let discRetries = 0;
  let discCheckGeneration = 0;
  let discCheckQueue = Promise.resolve();
  let pageVisible = typeof document === 'undefined' ? true : !document.hidden;
  function discCheckCall(method) {
    // A device change must finish closing the old probes before opening the
    // new ones. Otherwise Start can reuse probes a queued Stop then closes.
    const pending = discCheckQueue.then(() => call(method));
    discCheckQueue = pending.catch(() => {});
    return pending;
  }
  function closeSoundCheck() {
    discCheckCall('sound_check_stop').catch(() => {});
  }
  async function discOpenCheck() {
    clearTimeout(discRetryTimer);
    discRetryTimer = null;
    if (discChecking || !idle) return;
    discChecking = true;
    const generation = ++discCheckGeneration;
    let result = null;
    try {
      result = await discCheckCall('sound_check_start');
    } catch {
      result = null;
    }
    // Stop already queued the matching close. A stale reply must not mark
    // a newer check open, or close the probes that newer check now owns.
    if (generation !== discCheckGeneration) return;
    if (result && result.ok) {
      discChannels = result.channels || [];
      discOpened = true;
      discRetries = 0;
    } else {
      discChecking = false;
      if (discRetries < DISC_RETRIES) {
        discRetries += 1;
        discRetryTimer = setTimeout(() => { if (discWanted) discOpenCheck(); }, DISC_RETRY_MS);
      }
    }
  }
  function discStopListening() {
    clearTimeout(discSleepTimer);
    discSleepTimer = null;
    clearTimeout(discRetryTimer);
    discRetryTimer = null;
    if (!discChecking) return;
    discCheckGeneration += 1;
    discChecking = false;
    discChannels = [];
    discOpened = false;
    resetSoundCheck();
    closeSoundCheck();
  }
  $: discWanted = idle && pageVisible && $windowVisible && !discDemo;
  $: syncDiscCheck(discWanted, $windowVisible);
  function syncDiscCheck(wanted, hostVisible) {
    clearTimeout(discSleepTimer);
    discSleepTimer = null;
    if (wanted) {
      discRetries = 0;
      discOpenCheck();
    } else if (!hostVisible) {
      // Native hide/minimize already closed the backend probes. Clear our
      // open state now so even a quick restore starts a fresh check.
      discStopListening();
    } else if (discChecking) {
      discSleepTimer = setTimeout(discStopListening, DISC_HIDE_LINGER_MS);
    }
  }
  // Other devices or another mode: the open probes listen to the wrong thing,
  // and a check that could not open deserves another try. The automatic system
  // sound follows the Windows output in the backend, without a restart here.
  let discDeviceKey = '';
  $: discRestartOn(`${$settings.mode}|${$devices.mic}|${$devices.loopback_auto ? 'auto' : $devices.loopback}`);
  function discRestartOn(key) {
    if (key === discDeviceKey) return;
    const changed = discDeviceKey !== '';
    discDeviceKey = key;
    if (!changed) return;
    discStopListening();
    discRetries = 0;
    if (discWanted) discOpenCheck();
  }
  // The host refuses the check while a local setup runs (its retries give
  // up); the moment the setup ends, the disc listens again.
  let discJobState = 'idle';
  $: discAfterSetup($localSetup?.job?.state || 'idle');
  function discAfterSetup(state) {
    const was = discJobState;
    discJobState = state;
    if (was === 'running' && state !== 'running' && discWanted && !discChecking) {
      discRetries = 0;
      discOpenCheck();
    }
  }
  // The trace lives in the disc while it is on screen. When the disc appears
  // in the middle of a recording, or the window returns from hiding, the
  // backend's level history redraws what the disc did not see.
  let discRestoring = false;
  async function discRestore() {
    if (discDemo || discRestoring || !disc) return;
    discRestoring = true;
    try {
      const envelope = await call('get_capture_envelope');
      if (envelope && envelope.active && disc) disc.loadEnvelope(envelope, get(displayDuration));
    } catch {
      // The live trace keeps drawing; only the missed stretch stays empty.
    } finally {
      discRestoring = false;
    }
  }
  function discOnVisibility() {
    if (typeof document === 'undefined') return;
    pageVisible = !document.hidden;
    // The host's "hidden" can miss its matching "restored" (a taskbar
    // restore, say): any sign the page is seen again clears it.
    if (pageVisible) windowVisible.set(true);
    if (pageVisible && capturing) discRestore();
  }
  function discOnFocus() {
    windowVisible.set(true);
  }
  $: if (disc && capturing) discRestore();
  onMount(() => {
    if (typeof document === 'undefined') return undefined;
    document.addEventListener('visibilitychange', discOnVisibility);
    window.addEventListener('focus', discOnFocus);
    return () => {
      document.removeEventListener('visibilitychange', discOnVisibility);
      window.removeEventListener('focus', discOnFocus);
    };
  });
  $: if (!idle) discStopListening();
  onDestroy(discStopListening);
  onDestroy(() => clearTimeout(readinessReadyTimer));

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  $: saving = $recState === 'saving';
  $: saveError = $recState === 'save_error';
  // Capture is only "live" while recording (or paused mid-recording). After
  // Stop the backend publishes one frozen channel-health snapshot and stops
  // emitting levels, so showing the meters/ring any longer would look like the
  // recording is still running (the final transcription can take a while).
  $: capturing = recording || paused;
  $: live = $liveActive;
  // Interview answer panel: visible whenever the scenario owns something to
  // show (a live/paused session, a job, history, or an error) — independent
  // of the ordinary live Q&A drawer, which the panel never replaces. A
  // session finished in Ghost and left behind is the meeting's, not this
  // screen's (BUG-027).
  $: showInterview = interviewVisible($interviewSession)
    && !recordTabHidesInterview($interviewSession, $recordTabDismissedInterview);
  // The explicit bridge state keeps progress/error/ready UI independent from
  // localized status-message wording.
  $: transcribing = $transcriptionState === 'running';
  // A download/prewarm only blocks recording when it is relevant to the
  // selected engine/mode, so Groq/Call can start while a local model warms.
  $: modelPreparing = modelDownloadRelevant($modelDownload, $settings);
  // Start follows the backend admission (`lib/admission.js`); while capture
  // runs or a save failed the disc stops or retries instead.
  $: startRefusal = (recording || paused || saveError) ? null : $refusal('start_recording');
  $: startBlocked = Boolean(startRefusal);
  // A Start now finishes the previous meeting's final pass after this
  // recording (REC-006): the disc stays live and says so.
  $: startDefers = !(recording || paused || saveError) && $defers('start_recording');
  // The transport is lit red only while actually capturing. Model prewarm
  // and the post-stop final pass are busy, not recording: the disc keeps
  // its dark label.
  $: processing = postTranscriptionRunning($transcriptionState, $recState);
  $: currentBatchJob = $batch.state === 'running' && $batch.current !== null
    ? $batch.jobs[$batch.current] : null;
  $: tapeVisible = processing || !!currentBatchJob;
  $: idle = !recording && !paused && !saving && !saveError && !transcribing && !modelPreparing
    && $batch.state !== 'running';
  // Prewarm is the no-progress half of model preparation (weights being
  // loaded into memory); a download has real progress and keeps the plain
  // spinner. While prewarm lasts a pilot light circles the disc, and a flash
  // marks the moment the model is ready.
  $: prewarming = modelPreparing && $modelDownload?.state === 'prewarming';

  // Can the next Start record? The host's preflight decides; until it has
  // answered (or on an older host) the disc stays the plain transport.
  $: readiness = deriveReadiness({
    preflight: $recordReadiness,
    setupJob: $localSetup?.job,
    modelDownload: $modelDownload,
    liveDownload: $modelsState?.live_streaming?.download,
  });
  $: discReady = capturing || saveError || readiness.state === 'unknown' || readiness.state === 'ready';
  $: discFace = {
    needs_download: 'download', downloading: 'downloading', needs_key: 'key', blocked: 'blocked',
  }[readiness.state] || '';
  $: discFaceText = readiness.state === 'needs_download'
    ? formatBytes(readiness.bytes, $t, $locale)
    : readiness.state === 'downloading'
      ? (readiness.pct === null || readiness.pct === undefined ? '' : `${readiness.pct}%`)
      : readiness.state === 'needs_key' ? $t('readiness.faceKey') : '';
  $: discProgress = readiness.state === 'downloading'
    ? (readiness.pct === null || readiness.pct === undefined ? -1 : readiness.pct / 100)
    : null;
  $: showReadiness = !capturing && !saving && !saveError && !transcribing && !tapeVisible;
  // "Ready" is said once, right after the missing piece arrived this session.
  let readinessSeenMissing = false;
  let readinessJustReady = false;
  let readinessReadyTimer = null;
  $: noteReadiness(readiness.state);
  function noteReadiness(state) {
    if (state === 'needs_download' || state === 'downloading' || state === 'needs_key') {
      readinessSeenMissing = true;
      readinessJustReady = false;
    } else if (state === 'ready' && readinessSeenMissing) {
      readinessSeenMissing = false;
      readinessJustReady = true;
      clearTimeout(readinessReadyTimer);
      readinessReadyTimer = setTimeout(() => { readinessJustReady = false; }, 6000);
    }
  }
  function onDiscBlocked() {
    readinessAttention.update((n) => n + 1);
  }

  // Pending meeting context sits next to the transport, where it is filled
  // in right before Record. It is an independent draft for the next capture:
  // an open saved meeting no longer takes these fields over (BUG-053), and
  // the workspace header keeps editing its own meeting. The form stays
  // visible through capture so metadata can follow the live call.
  $: showMeetingFields = (capturing || idle) && !tapeVisible;
  $: showThemField = $settings.mode === 'call' || $settings.mode === 'interview';
  // A source recording without a transcript (no final pass ran, or it was
  // cancelled) keeps its one action on the recorder.
  $: wavReady = idle && $hasWav && !$hasTranscript && !['running', 'error'].includes($transcriptionState);
  function transcribeSource() {
    if ($can('transcribe_last')) transcribe();
  }
  // The Interview mode owns the scenario and its preparation card; plain
  // Call/Room/Online recordings never show the card or open a session.
  $: showInterviewSetup = $settings.mode === 'interview';

  // Imported-audio flow: after the native picker returns, an inline card shows
  // the chosen filename and, when speaker diarization is available, a "split
  // speakers" toggle. ``importSplit`` is local card state reset each time a
  // new file is picked; the default mirrors the most common case (split).
  let importSplit = true;
  let importMaxSpeakers = null;
  const speakerLimits = Array.from({ length: 9 }, (_, index) => index + 2);
  $: speakerOptions = [
    { value: null, label: $t('diarization.auto') },
    ...speakerLimits.map((count) => ({ value: count, label: $t('diarization.atMost', { count }) })),
  ];
  // The Nemotron engine cannot diarize an import (its replay is a plain
  // single-stream decode), so the split toggle is hidden and the request is
  // always sent without diarization — otherwise the backend's synchronous
  // ``error.nemotronNoDiarization`` refusal would greet a default-on toggle
  // the UI never showed.
  $: nemotronEngine = $settings.engine === 'nemotron';

  async function pickAudioFile() {
    // One button opens the multi-select picker: a single file keeps the exact
    // existing single-card flow, two or more route to the batch card.
    const result = await transcribeFiles();
    if (!result) return;
    importSplit = true;
    importMaxSpeakers = null;
    const files = result.files || [];
    if (files.length > 1) {
      batchChoice.set(result);
    } else if (files.length === 1) {
      importChoice.set({
        path: files[0].path,
        name: files[0].name,
        diarization_available: result.diarization_available,
      });
    }
  }

  function cancelImport() {
    importChoice.set(null);
  }

  function cancelBatchChoice() {
    batchChoice.set(null);
  }

  // The dial button's one handler: stop/retry/start with an explicit mouse
  // origin (a bare `start` here would receive the click event as the origin).
  function onRecordClick() {
    if (recording || paused) stop('mouse');
    else if (saveError) retrySave();
    else start('mouse');
  }

  // Tooltip mirrors the aria-label and, while idle, advertises the configured
  // global start hotkey in display form ("Alt+R"). Hover-only, so the stage
  // stays text-free.
  function fmtBindingDisplay(binding) {
    return String(binding || '').trim()
      .split('+')
      .map((part) => (part ? part.charAt(0).toUpperCase() + part.slice(1) : part))
      .join('+');
  }
  $: recordTitle = $t(recording || paused ? 'rightbar.stop' : saveError ? 'recorder.retry' : 'recorder.ariaRecord')
    + (idle && $settings.global_hotkey_start ? ` · ${fmtBindingDisplay($settings.global_hotkey_start)}` : '');

  async function startBatchTranscription() {
    const choice = get(batchChoice);
    if (!choice) return;
    const withDiarization = choice.diarization_available && !nemotronEngine ? importSplit : false;
    // The optimistic ``batch=running`` snapshot + rollback lives in the
    // ``transcribeImportedBatch`` wrapper, so the batch panel appears
    // immediately while a synchronous rejection restores the idle section.
    await transcribeImportedBatch(
      choice.files.map((f) => f.path),
      withDiarization,
      withDiarization ? importMaxSpeakers : null,
    );
  }

  async function openBatchResult(stem) {
    const r = await call('load_meeting', stem);
    if (!r.ok) showToast(r.error, 'error');
  }

  function dismissBatch() {
    batch.set({
      state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
      current: null, current_name: '', jobs: [],
    });
    batchChoice.set(null);
  }

  // Overall completion for the batch progress bar (done+failed+cancelled).
  $: batchCompleted = $batch.total ? $batch.done + $batch.failed + $batch.cancelled : 0;
  $: batchPercent = $batch.total
    ? Math.min(100, Math.round((batchCompleted / $batch.total) * 100))
    : 0;
  // "File N of M" position: completed + the one currently running.
  $: batchPosition = $batch.total
    ? Math.min($batch.total, batchCompleted + ($batch.state === 'running' ? 1 : 0))
    : 0;

  async function startImportTranscription() {
    const choice = get(importChoice);
    if (!choice) return;
    const withDiarization = choice.diarization_available && !nemotronEngine ? importSplit : false;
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

  // --- Headset ------------------------------------------------------------
  // The disc wears it (`discHeadset`); the bridge says in one line that it
  // came or went, with a way to use it when another microphone was chosen.
  $: micWords = $t(microphoneLabel($audioDevices));
  $: soundWords = $t(outputLabel($audioDevices, capturing));
  async function useHeadset() {
    headsetLine.set(null);
    const result = await call('use_windows_devices');
    if (result && result.ok === false) showToast($msg(result.error), 'error');
  }

  // What the disc's legend says about a channel instead of its device name:
  // nothing while it is fine, the capture state while recording, and before
  // Start a channel the sound check could not open.
  function channelNote(channel, translate) {
    if (!channel) return null;
    if (channel.state === 'missing') return { text: translate('recorder.noData'), tone: 'danger' };
    if (channel.state === 'silent') return { text: translate('recorder.weakSignal'), tone: 'warn' };
    return null;
  }
  function checkNote(label, expected, channels, translate) {
    if (!expected || channels.includes(label)) return null;
    return { text: translate('recorder.noData'), tone: 'danger' };
  }
  $: discTwoChannel = $settings.mode !== 'room';
  // Before Start, a microphone that sends exact zeros is called out: it is
  // muted, blocked by Windows, or not delivering audio — not just quiet.
  $: micDead = !capturing && discChecking && $soundCheck.meDead;
  $: discMeNote = capturing
    ? channelNote($channelHealth.me, $t)
    : micDead
      ? { text: $t('readiness.micSilentShort'), tone: 'danger' }
      : checkNote('me', discOpened, discChannels, $t);
  // An output that turned up after the check opened is heard through it too.
  $: discThemNote = capturing
    ? channelNote($channelHealth.them, $t)
    : checkNote('them', discOpened && discTwoChannel && !$audioDevices?.them?.name, discChannels, $t);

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

  onMount(() => {
    if (typeof matchMedia === 'function') {
      motionMql = matchMedia('(prefers-reduced-motion: reduce)');
      motionMql.addEventListener('change', syncMotion);
    }
    unsubMotion = settings.subscribe(syncMotion);
    syncMotion();
  });

  onDestroy(() => {
    if (peakDecayTimer) clearInterval(peakDecayTimer);
    unsubMotion?.();
    motionMql?.removeEventListener('change', syncMotion);
  });

  // --- Live mini meters ---------------------------------------------------
  // Segmented LED rows beside the compact transport. Zones encode the
  // signal honestly: green healthy, amber weak, red hot/missing — the
  // classic VU banding.
  const MINI_SEGMENTS = 12;
  const MINI_GREEN = Math.floor(MINI_SEGMENTS * 0.6); // 7
  const MINI_AMBER = Math.floor(MINI_SEGMENTS * 0.85); // 10
  const miniSegments = Array.from({ length: MINI_SEGMENTS });
  function litCount(level, total) {
    if (!level || level <= 0) return 0;
    return Math.max(1, Math.min(total, Math.ceil(level * total)));
  }

  // Reactive reduced-motion signal: the OS ``prefers-reduced-motion`` media
  // query OR the app setting (Settings → Appearance → Animations). Either one
  // disables decorative motion. ``matchMedia`` may be absent in tests.
  let reducedMotion = false;
  let motionMql = null;
  let unsubMotion = null;
  function syncMotion() {
    reducedMotion = motionReduced(
      get(settings).animations,
      Boolean(motionMql?.matches),
    );
  }
</script>

<div class="recorder-shell">
<section class="recorder" class:live={live && !tapeVisible}>
  <!-- Screen-reader view heading: each view owns an h2 (history and the
       meeting workspace render their own), so heading navigation covers the
       recorder too without adding visible chrome. -->
  <h2 class="sr-only">{$t('recorder.ariaRecord')}</h2>
  {#if processing && $transcriptionSession}
    <TranscriptionProgress session={$transcriptionSession} stage={$transcriptionStage} progress={$transcriptionProgress}>
      <svelte:fragment slot="actions">
        {#if startDefers}
          <!-- The tape replaces the disc during the final pass, so the
               "record now, finish later" entry (REC-006) lives here too. -->
          <button class="btn btn-primary btn-interrupt" type="button" title={$t('interrupt.discTitle')} on:click={() => start('mouse')}>
            {$t('interrupt.newRecording')}
          </button>
        {/if}
      </svelte:fragment>
    </TranscriptionProgress>
  {:else if currentBatchJob && $batchTranscriptionSession}
    <TranscriptionProgress
      session={$batchTranscriptionSession}
      progress={currentBatchJob.progress || [0, 0]}
      title={$batch.current_name || currentBatchJob.name}
      cancellable={false}
    />
  {/if}
  {#if !tapeVisible}
  <div class="topbar">
  <div class="recbar">
  <ConversationDisc
    bind:this={disc}
    compact={live}
    {capturing}
    {paused}
    {saveError}
    busy={(saving || modelPreparing || transcribing) && !prewarming}
    warming={prewarming}
    disabled={!recording && !paused && !saveError && (startBlocked || modelPreparing)}
    title={startDefers ? $t('interrupt.discTitle') : startRefusal ? $t(startRefusal.reason) : discReady ? recordTitle : $t('readiness.discLabel')}
    ariaLabel={discReady ? $t(recording || paused ? 'rightbar.stop' : saveError ? 'recorder.retry' : 'recorder.ariaRecord') : $t('readiness.discLabel')}
    ready={discReady}
    face={discFace}
    faceText={discFaceText}
    setupProgress={discProgress}
    meLabel={micWords}
    themLabel={soundWords}
    meTitle={$audioDevices?.me?.name || ''}
    themTitle={$audioDevices?.them?.name || ''}
    headset={discHeadset($audioDevices)}
    marks={$audioDevices?.marks || []}
    shown={$windowVisible}
    note={$headsetLine && { text: $t($headsetLine.key), action: $headsetLine.offer && !capturing ? $t('headset.switch') : '' }}
    on:accept={useHeadset}
    meLevel={capturing ? Math.min(1, $level) : $soundCheck.me}
    themLevel={capturing ? ($channelHealth.them?.level || 0) : $soundCheck.them}
    meSpectrum={capturing ? $channelHealth.me?.spectrum : $soundCheck.meSpectrum}
    themSpectrum={capturing ? $channelHealth.them?.spectrum : $soundCheck.themSpectrum}
    twoChannel={discTwoChannel}
    listening={discChannels.includes('me') || (discChecking && $soundCheck.me > 0)}
    listeningThem={discChannels.includes('them') || (discChecking && $soundCheck.them > 0)}
    meNote={discMeNote}
    themNote={discThemNote}
    elapsed={$displayDuration}
    readout={recordingReadout($displayDuration, capturing)}
    engraving={$recordingContext.meeting_title || ''}
    demo={discDemo}
    revolution={discDemo ? 75 : 300}
    reduced={reducedMotion}
    on:toggle={onRecordClick}
    on:blocked={onDiscBlocked}
  />

  {#if micDead && showReadiness}
    <p class="mic-dead" role="status">{$t('readiness.micSilent')}</p>
  {/if}

  {#if showReadiness && (!discReady || readinessJustReady)}
    <RecordReadiness {readiness} attention={$readinessAttention} justReady={readinessJustReady} />
  {/if}

  <!-- The big disc carries the clock on its label; the compact one of the
       live-text layout shows it beside the transport. -->
  {#if live}
    <div class="timer">{recordingReadout($displayDuration, capturing)}</div>
  {/if}

  {#if saveError}
    <div class="save-recovery" role="alert">
      <span>{$t('status.saveError')}</span>
      <button type="button" on:click={retrySave}>
        <RotateCcw size={15} />{$t('recorder.retry')}
      </button>
    </div>
  {/if}

  {#if recording || paused}
    <div class="transport">
      <button
        class="transport-pause"
        class:resume={paused}
        on:click={pause}
        aria-label={$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
      >
        {#if paused}<Play size={16} />{:else}<Pause size={16} />{/if}
        {$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
      </button>
    </div>
  {/if}
  </div>

  {#if live && capturing}
    <div class="live-channels">
      {#if $channelHealth.me}
        <div class="mini-channel">
          <span class="mini-label silkscreen me">ME</span>
          <div class="mini-meter">
            {#each miniSegments as _, i}
              <span
                class="seg"
                class:on={i < litCount($channelHealth.me.level, MINI_SEGMENTS)}
                class:zone-green={i < MINI_GREEN}
                class:zone-amber={i >= MINI_GREEN && i < MINI_AMBER}
                class:zone-red={i >= MINI_AMBER}
              ></span>
            {/each}
            <span class="peak" style={`left: ${peakMe * 100}%`} aria-hidden="true"></span>
          </div>
          {#if $audioDevices}<span class="mini-device" title={$audioDevices.me?.name || undefined}>{micWords}</span>{/if}
        </div>
      {/if}
      {#if $channelHealth.mode === 'call' && $channelHealth.them}
        <div class="mini-channel">
          <span class="mini-label silkscreen them">THEM</span>
          <div class="mini-meter">
            {#each miniSegments as _, i}
              <span
                class="seg"
                class:on={i < litCount($channelHealth.them.level, MINI_SEGMENTS)}
                class:zone-green={i < MINI_GREEN}
                class:zone-amber={i >= MINI_GREEN && i < MINI_AMBER}
                class:zone-red={i >= MINI_AMBER}
              ></span>
            {/each}
            <span class="peak" style={`left: ${peakThem * 100}%`} aria-hidden="true"></span>
          </div>
          {#if $audioDevices}<span class="mini-device" title={$audioDevices.them?.name || undefined}>{soundWords}</span>{/if}
        </div>
      {/if}
    </div>
  {/if}
  <MeetAutoCard />
  {#if showMeetingFields}
    <div class="meeting-context" class:compact={live && capturing}>
      <span class="meeting-context-label">{$t($recordingContext.phase === 'recording' ? 'recorder.currentMeeting' : 'recorder.nextMeeting')}</span>
      <div class="meeting-fields">
        <input
          class="input text-input meeting-input focus-halo"
          bind:value={$recordingContext.meeting_title}
          placeholder={$t('recorder.titlePlaceholder')}
          aria-label={$t('recorder.titlePlaceholder')}
          maxlength="120"
          disabled={$recordingContextBusy || !$recordingContext.initialized}
        />
        {#if showThemField}
          <!-- Known interlocutors drop down on focus: one click fills a name
               the user already talked to. -->
          <div class="meeting-input them">
            <KnownNameInput
              id="recorder-them"
              inputClass="input text-input focus-halo"
              bind:value={$recordingContext.them_name}
              placeholder={$t('recorder.themNamePlaceholder')}
              ariaLabel={$t('recorder.themNamePlaceholder')}
              maxlength={60}
              disabled={$recordingContextBusy || !$recordingContext.initialized}
            />
          </div>
        {/if}
      </div>
    </div>
  {/if}
  </div>

  {/if}
  {#if idle || $batch.state !== 'idle'}
    {#if idle}
    {#if wavReady}
      <div class="source-ready notice accent" role="status">
        <FileAudio size={16} aria-hidden="true" />
        <span>{$t('rightbar.wavReady')}</span>
        <button class="btn btn-primary btn-sm" type="button" on:click={transcribeSource} disabled={!$can('transcribe_last')}>
          {$t('rightbar.transcribe')}
        </button>
      </div>
    {/if}
    {#if showInterviewSetup}<InterviewSetup />{/if}
    {#if ['room', 'online'].includes($settings.mode) && !$importChoice}
      <label class="hint speaker-limit">
        <span>{$t('diarization.maxSpeakers')}</span>
        <Dropdown
          value={$roomMaxSpeakers}
          options={speakerOptions}
          ariaLabel={$t('diarization.maxSpeakers')}
          on:change={(e) => roomMaxSpeakers.set(e.detail)}
        />
        <small>{$t('diarization.limitHint')}</small>
      </label>
    {/if}
    {/if}

    <div class="import-block">
      <Expandable open={!$importChoice && !$batchChoice && $batch.state === 'idle'}>
        <div class="import-pick">
          <button
            class="import-link"
            type="button"
            on:click={pickAudioFile}
            aria-label={$t('recorder.transcribeFileAria')}
            title={$t('recorder.transcribeFile')}
          >
            <Upload size={14} aria-hidden="true" />
            <span>{$t('recorder.transcribeFile')}</span>
          </button>
        </div>
      </Expandable>
      <Expandable open={!!$importChoice}>
        <div class="import-card panel" role="group" aria-label={$t('import.title')}>
          {#if $importChoice}
          <div class="import-head">
            <FileAudio size={16} />
            <strong>{$t('import.title')}</strong>
          </div>
          <p class="import-file panel-well" title={$importChoice.name}>{$t('import.selectedFile', { name: $importChoice.name })}</p>
          {#if $importChoice.diarization_available && !nemotronEngine}
            <label class="import-split check-row multi">
              <input type="checkbox" bind:checked={importSplit} />
              <span>
                <span class="import-split-label">{$t('import.splitSpeakers')}</span>
                <small class="hint">{$t('import.splitHint')}</small>
              </span>
            </label>
            {#if importSplit}
              <label class="hint speaker-limit import-speaker-limit">
                <span>{$t('diarization.maxSpeakers')}</span>
                <Dropdown
                  value={importMaxSpeakers}
                  options={speakerOptions}
                  ariaLabel={$t('diarization.maxSpeakers')}
                  on:change={(e) => (importMaxSpeakers = e.detail)}
                />
                <small>{$t('diarization.limitHint')}</small>
              </label>
            {/if}
          {:else}
            <p class="hint import-nosplit panel-well">{$t('import.noSplitHint')}</p>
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
      <Expandable open={!!$batchChoice}>
        <div class="import-card panel" role="group" aria-label={$t('batch.title', { count: $batchChoice?.files?.length || 0 })}>
          {#if $batchChoice}
          <div class="import-head">
            <Files size={16} />
            <strong>{$t('batch.title', { count: $batchChoice.files.length })}</strong>
          </div>
          <ul class="batch-list">
            {#each $batchChoice.files as file}
              <li title={file.name}><FileAudio size={14} /><span>{file.name}</span></li>
            {/each}
          </ul>
          {#if $batchChoice.diarization_available && !nemotronEngine}
            <label class="import-split check-row multi">
              <input type="checkbox" bind:checked={importSplit} />
              <span>
                <span class="import-split-label">{$t('import.splitSpeakers')}</span>
                <small class="hint">{$t('import.splitHint')}</small>
              </span>
            </label>
            {#if importSplit}
              <label class="hint speaker-limit import-speaker-limit">
                <span>{$t('diarization.maxSpeakers')}</span>
                <Dropdown
                  value={importMaxSpeakers}
                  options={speakerOptions}
                  ariaLabel={$t('diarization.maxSpeakers')}
                  on:change={(e) => (importMaxSpeakers = e.detail)}
                />
                <small>{$t('diarization.limitHint')}</small>
              </label>
            {/if}
          {:else}
            <p class="hint import-nosplit panel-well">{$t('import.noSplitHint')}</p>
          {/if}
          <div class="import-actions">
            <button class="btn btn-ghost import-cancel" type="button" on:click={cancelBatchChoice}>
              {$t('import.cancel')}
            </button>
            <button class="btn btn-primary import-go" type="button" on:click={startBatchTranscription}>
              {$t('batch.transcribeAll')}
            </button>
          </div>
          {/if}
        </div>
      </Expandable>
      <Expandable open={!$importChoice && !$batchChoice && $batch.state !== 'idle'}>
        <div class="import-card panel" role="group" aria-label={$t('batch.progressTitle')}>
          <div class="import-head">
            {#if $batch.state === 'running'}
              <Loader2 size={16} class="spin" />
              <strong>{$t('batch.transcribing', { name: $batch.current_name })}</strong>
            {:else}
              <Files size={16} />
              <strong>{$t('batch.completeTitle')}</strong>
            {/if}
          </div>
          {#if $batch.state === 'running'}
            <div class="progress" role="progressbar" aria-valuenow={batchPercent} aria-valuemin="0" aria-valuemax="100">
              <div class="progress-fill" style={`width: ${batchPercent}%`}></div>
            </div>
            <p class="hint batch-summary">{$t('batch.progress', { done: batchPosition, total: $batch.total })}</p>
          {:else}
            <p class="hint batch-summary">{$t('batch.complete', { done: $batch.done, failed: $batch.failed })}</p>
          {/if}
          <ul class="batch-list batch-results">
            {#each $batch.jobs as job, i}
              <li class:current={$batch.state === 'running' && $batch.current === i}>
                {#if job.status === 'done'}
                  <Check class="batch-status-ok" size={14} />
                {:else if job.status === 'failed'}
                  <X class="batch-status-bad" size={14} />
                {:else if job.status === 'cancelled'}
                  <X class="batch-status-dim" size={14} />
                {:else}
                  <Loader2 size={14} class="spin" />
                {/if}
                <span class="batch-name" title={job.name} tabindex="0">{job.name}</span>
                {#if job.status === 'running' && job.progress && job.progress[1]}
                  <span class="batch-pct">{Math.round((job.progress[0] / job.progress[1]) * 100)}%</span>
                {:else if job.status === 'done' && job.stem}
                  <button class="btn-link batch-open" type="button" on:click={() => openBatchResult(job.stem)}>
                    {$t('batch.openResult')}
                  </button>
                {:else if job.status === 'failed' && job.error}
                  <span class="batch-error" title={$msg(job.error)}>{$msg(job.error)}</span>
                {/if}
              </li>
            {/each}
          </ul>
          <div class="import-actions">
            {#if $batch.state === 'running'}
              <button class="btn btn-ghost import-cancel" type="button" on:click={cancelBatch}>
                {$t('batch.cancel')}
              </button>
            {:else}
              <button class="btn btn-primary import-go" type="button" on:click={dismissBatch}>
                {$t('batch.dismiss')}
              </button>
            {/if}
          </div>
        </div>
      </Expandable>
    </div>
  {/if}

  <div class="live-row">
    <LivePanel />
  </div>

</section>
{#if showInterview}
  <!-- Interview answers get their own column beside the capture, the one
       place the window grows a right column: the transcript stays readable
       in the centre while suggestions arrive at the side. -->
  <aside class="interview-rail">
    <InterviewPanel />
  </aside>
{/if}
</div>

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
    transition: gap var(--dur-med) ease, padding var(--dur-med) ease, justify-content var(--dur-med) ease;
  }
  /* When the live transcript drawer is open, the centered record UI morphs into
     a compact horizontal status bar at the top (lit transport button + timer +
     two mini meters) so the transcript can use the rest of the panel. The morph
     animates via size/axis transitions; flex-direction reflows to a row. */
  .recorder.live {
    justify-content: flex-start;
    overflow: hidden;
    padding: 14px 0 0;
    gap: 12px;
    container-type: inline-size;
    container-name: recorder;
  }
  /* The capture column and, in the Interview scenario, the answer rail beside
     it. The rail is fixed-width and full-height; each pane keeps its own
     scroller (.live-list, .interview-body), so the row itself never scrolls. */
  .recorder-shell {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
  }
  .interview-rail {
    flex: 0 0 320px;
    width: 320px;
    min-height: 0;
    box-sizing: border-box;
    padding: 14px 12px 12px;
    display: flex;
    flex-direction: column;
    border-left: 1px solid var(--border);
    background: var(--panel-bg);
  }
  .interview-rail > :global(.interview) { flex: 1 1 auto; min-height: 0; }
  .live-row {
    display: flex;
    width: 100%;
    min-width: 0;
    min-height: 0;
    flex: 0 1 auto;
  }
  .recorder.live .live-row {
    flex: 1 1 0;
    overflow: hidden;
  }
  .live-row > :global(.live-drawer) {
    min-width: 0;
    min-height: 0;
    margin-top: 0;
    width: 100%;
  }
  .topbar { display: contents; }
  .recorder.live .topbar {
    display: flex;
    flex-direction: row;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    width: 100%;
    gap: 8px 18px;
  }
  .recbar {
    display: flex;
    flex-direction: column;
    align-items: center;
    max-width: 100%;
    gap: 16px;
    transition: gap var(--dur-med) ease;
  }
  .recorder.live .recbar {
    flex-direction: row;
    align-items: center;
    gap: 16px;
  }
  /* The timecode beside the compact transport: mono, tabular, steady. */
  .timer {
    font-family: var(--font-mono);
    font-size: var(--font-size-display);
    font-weight: var(--font-weight-medium);
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.02em;
    transition: font-size var(--dur-med) ease;
  }
  .recorder.live .timer { font-size: 18px; }
  .mic-dead {
    margin: -6px 0 0;
    max-width: min(460px, calc(100% - 32px));
    color: var(--danger-text);
    font-size: var(--font-size-caption);
    line-height: 1.45;
    text-align: center;
    user-select: text;
  }
  .save-recovery {
    display: flex;
    align-items: center;
    gap: 12px;
    max-width: min(420px, calc(100% - 32px));
    padding: 10px 12px;
    border: 1px solid color-mix(in srgb, var(--danger-border) 45%, transparent);
    border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--danger-border) 10%, var(--bg-elev-2));
    color: var(--text);
    font-size: var(--font-size-control);
  }
  .save-recovery button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
    padding: 7px 11px;
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-full);
    color: var(--danger-text);
    background: transparent;
    font-weight: var(--font-weight-semibold);
  }
  .save-recovery button:hover { background: color-mix(in srgb, var(--danger-border) 14%, transparent); }

  /* --- Live-mode mini segmented meters ----------------------------------- */
  .live-channels { display: none; flex-direction: row; align-items: center; gap: 16px; }
  .recorder.live .live-channels { display: flex; }
  .mini-channel { display: flex; flex-direction: column; align-items: center; gap: 3px; }
  /* Wider than its meter without widening the strip, which is full already. */
  .mini-device {
    width: 106px;
    margin-inline: -7px;
    overflow: hidden;
    text-align: center;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-dim);
    font-size: var(--font-size-micro);
    line-height: 1.25;
  }
  .mini-label { font-size: var(--font-size-micro); }
  .mini-label.me { color: var(--me-color); }
  .mini-label.them { color: var(--them-color); }
  .mini-meter {
    position: relative;
    width: 92px;
    height: 7px;
    padding: 1px;
    display: flex;
    gap: 2px;
    border-radius: 3px;
    border: 1px solid rgba(var(--track-rgb), 0.14);
    background: rgba(var(--track-rgb), 0.07);
  }
  .mini-meter .seg { flex: 1; border-radius: 2px; background: rgba(var(--track-rgb), 0.09); transition: background 0.1s linear; }
  .mini-meter .seg.on.zone-green { background: var(--vu-green); }
  .mini-meter .seg.on.zone-amber { background: var(--vu-amber); }
  .mini-meter .seg.on.zone-red { background: var(--vu-red); }
  .mini-meter .peak {
    position: absolute;
    top: 1px; bottom: 1px;
    width: 2px;
    background: var(--text);
    box-shadow: 0 0 4px rgba(var(--accent-rgb), 0.5);
    pointer-events: none;
    transform: translateX(-50%);
  }

  .speaker-limit { width: min(480px, 86%); display: flex; flex-direction: column; gap: 5px; text-align: center; }
  .speaker-limit > span { color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); }
  .speaker-limit small { line-height: 1.35; }
  .import-speaker-limit { width: 100%; text-align: left; }
  /* Pending meeting context under the timer: one shared center-column width
     with the idle stack below it. In the live strip it joins the row as a
     compact pair after the transport. */
  .meeting-context {
    display: flex; flex-direction: column; gap: 5px;
    width: min(480px, 86%);
    margin-inline: auto;
  }
  .meeting-context-label {
    color: var(--text-dim);
    font-size: var(--font-size-caption);
    letter-spacing: var(--tracking-caps, 0.08em);
    text-transform: uppercase;
  }
  .meeting-fields {
    display: flex; gap: 8px;
    width: 100%;
  }
  .meeting-input { flex: 1 1 0; min-width: 0; }
  .meeting-input.them { flex: 0.8 1 0; display: flex; }
  .meeting-input.them :global(.known-name) { flex: 1; }
  .meeting-context.compact { width: auto; min-width: 0; flex: 0 1 360px; margin-inline: 0; }
  .source-ready {
    width: min(480px, 86%); box-sizing: border-box; padding: 9px 12px;
    display: flex; align-items: center; gap: 10px;
    font-size: var(--font-size-body);
  }
  .source-ready > span { flex: 1; min-width: 0; }
  /* Importing files is the quiet alternative to recording: a link-weight
     action, not a second call to action competing with the transport. */
  .import-link {
    display: inline-flex; align-items: center; gap: 7px; padding: 4px 8px;
    border: 0; border-radius: var(--radius-sm); background: transparent;
    color: var(--text-dim); font-size: var(--font-size-control);
  }
  .import-link:hover { color: var(--accent-ink); background: var(--hover-quiet); }
  .import-link:active { background: var(--hover-pressed); }
  /* The recorder column is centered with a flex gap, so the pick button and
     the import card live inside a single flex item: a collapsed Expandable
     would otherwise add phantom gap space around itself. The Expandables
     inside swap (pick out, card in) without any inter-gap. */
  .import-block { width: min(480px, 86%); display: flex; flex-direction: column; align-items: center; }
  .import-block :global(.expandable) { width: 100%; }
  .import-pick { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 18px; }
  .import-card {
    width: 100%;
    display: flex; flex-direction: column; gap: 9px;
    padding: 14px;
  }
  .import-head { display: flex; align-items: center; gap: 8px; color: var(--accent-ink); }
  .import-head strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .import-file {
    margin: 0; padding: 8px 10px;
    color: var(--text); font-size: var(--font-size-control);
    font-family: var(--font-mono);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .import-split-label { font-size: var(--font-size-control); color: var(--text); font-weight: var(--font-weight-semibold); }
  .import-nosplit { margin: 0; padding: 8px 10px; }
  .import-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 2px; }
  .import-cancel {
    padding: 8px 14px; color: var(--text-dim); font-weight: var(--font-weight-semibold);
  }
  .import-cancel:hover { color: var(--text); border-color: var(--text-dim); }
  .import-cancel:active { background: var(--surface-subtle); }
  .import-go {
    padding: 8px 16px; font-weight: var(--font-weight-semibold);
  }
  .batch-list {
    margin: 0; padding: 0; list-style: none;
    display: flex; flex-direction: column; gap: 4px;
    max-height: 168px; overflow-y: auto;
  }
  .batch-list li {
    display: flex; align-items: center; gap: 8px;
    padding: 5px 9px; border-radius: var(--radius-sm);
    background: var(--bg-elev-2); color: var(--text-dim);
    font-size: var(--font-size-caption); min-width: 0;
  }
  .batch-list li svg { flex-shrink: 0; }
  .batch-list li.current { outline: 1px solid var(--accent); color: var(--text); }
  .batch-list li .batch-name {
    flex: 1; min-width: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-family: var(--font-mono);
  }
  .batch-status-ok { color: var(--success-text); flex-shrink: 0; }
  .batch-status-bad { color: var(--danger-text); flex-shrink: 0; }
  .batch-status-dim { color: var(--text-dim); flex-shrink: 0; }
  .batch-pct { color: var(--accent-ink); font-family: var(--font-mono); font-variant-numeric: tabular-nums; flex-shrink: 0; }
  .batch-open { flex-shrink: 0; }
  .batch-error {
    flex-shrink: 0; max-width: 45%;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    color: var(--danger-text);
  }
  .batch-summary { margin: 0; text-align: center; }
  .transport { display: flex; gap: 10px; margin-top: 2px; }
  .transport-pause {
    display: inline-flex; align-items: center; gap: 7px;
    padding: 9px 16px; border-radius: var(--radius-full);
    border: 1px solid var(--border); background: var(--bg-elev-2);
    color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold);
  }
  .transport-pause:hover { border-color: var(--accent); }
  .transport-pause:active { background: rgba(var(--accent-rgb), 0.1); }
  .transport-pause.resume { color: var(--pause-color); border-color: rgba(232, 163, 61, 0.4); }
  .recorder.live .transport { margin-left: 6px; }
</style>
