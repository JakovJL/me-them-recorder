<script>
  import {
    AlertTriangle, CheckCircle2, FileAudio, FolderOpen, Loader2, Mic, Save, X,
  } from 'lucide-svelte';
  import { get } from 'svelte/store';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { formatDuration } from '../lib/format.js';
  import { call, showToast, sanitizeRoleName } from '../lib/bridge.js';
  import {
    recState, hasWav, hasTranscript, transcript, transcriptDraft, transcriptMode,
    transcriptSaveState, transcriptionState, transcriptionError, transcriptionProgress,
    transcriptionStage, channelHealth, displayDuration, analysisState,
    analysisJobRunning,
    analysisProgress, questionState, questionProgress, questionAnswerSeen,
    meetingTab, modelsState, modelDownload, settings,
    settingsOpen, meetingTitle, themName, meetingMetaLoaded, meetingMetaMode, view,
    meetingTitlePushed, themNamePushed, batch,
  } from '../lib/store.js';
  import { transcribe, retrySave, save, openFolder } from '../lib/recorder.js';
  import { decodeTranscriptionProgress, transcriptionLabelKey } from '../lib/transcription.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import AudioPlayer from './AudioPlayer.svelte';
  import { transcriptionSceneOwnsProgress } from '../lib/transcription-presentation.js';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  // Single-signal rule on the recorder screen: the central transport already
  // shows the red record state (and pause); the stage card's recording branch
  // has no actions of its own, so the plate hides entirely there. On every
  // other view the plate is the only recording signal and stays.
  $: stageCardHidden = ($view === 'recorder' && (recording || paused))
    || (stage === 'transcribing' && transcriptionSceneOwnsProgress(
      $view, $meetingTab, $transcriptionState, $recState,
    ));
  $: saving = $recState === 'saving';
  $: saveError = $recState === 'save_error';
  $: transcribing = $transcriptionState === 'running';
  $: transcribeError = $transcriptionState === 'error';
  $: ready = $hasTranscript && !transcribing && !transcribeError;
  $: wavReady = $hasWav && !$hasTranscript && !transcribing && !transcribeError;
  // A running batch owns the engine pool and drives the shared output tree,
  // so the save / re-transcribe actions are disabled AND handler-guarded
  // while the queue runs — the backend rejects a competing transcribe
  // (`error.batchRunning`), and a click must never turn into that toast.
  // Meeting context fields stay editable: the title and interlocutor
  // describe the current workspace, not the batch.
  $: batchRunning = $batch.state === 'running';

  function saveTranscript() {
    if (!batchRunning) save();
  }

  function retranscribe() {
    if (!batchRunning) transcribe();
  }
  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  // The question chip mirrors what the user can already see: the Questions tab
  // is on screen only when the meeting workspace is the active view AND the
  // tab is selected — leaving through the nav (recorder/history) keeps
  // meetingTab pointing at 'questions', which must not count as "watching it".
  $: onQuestionsTab = $view === 'transcript' && $meetingTab === 'questions';
  $: if (onQuestionsTab && $questionState === 'ready') {
    questionAnswerSeen.set(true);
  }
  $: questionReadyAway = $questionState === 'ready' && !$questionAnswerSeen
    && !onQuestionsTab;
  // A running summary must always be visible somewhere. While the Summary tab
  // is open AND the workspace state actually tracks the run, the live phase
  // card owns the narration and the chip would be a duplicate. But
  // `load_meeting` re-points `analysis_state` at the opened meeting — so a
  // background job for another meeting keeps its chip even on the Summary tab
  // (there the workspace shows no phase card at all).
  $: onSummaryTab = $view === 'transcript' && $meetingTab === 'summary';
  $: phaseCardCoversChip = onSummaryTab && $analysisState === 'running';

  function openQuestions() {
    questionAnswerSeen.set(true);
    meetingTab.set('questions');
    view.set('transcript');
  }
  // The background-job chip shows the same (done, total) progress the tabs
  // do, so an analysis running under the Transcript tab is not a mystery.
  // A single-request analysis (total <= 1) has no meaningful percent — it
  // would read as a stuck 0% for the whole model call.
  // Each chip reads its own job's progress — the branch predicate, not the
  // workspace's `analyzing` flag, decides which progress a rendered chip
  // shows (a background summary chip must not read a stale question percent).
  $: summaryChipVisible = (analyzing || $analysisJobRunning) && !phaseCardCoversChip;
  $: questionChipVisible = asking && !onQuestionsTab;
  $: bgPct = summaryChipVisible
    ? pctOf($analysisProgress)
    : questionChipVisible
      ? pctOf($questionProgress)
      : null;
  function pctOf([done, total]) {
    return total > 1 ? Math.min(100, Math.round((done / total) * 100)) : null;
  }
  $: savingTranscript = $transcriptSaveState === 'saving';
  $: transcriptSaved = $transcriptSaveState === 'saved';

  $: modelDl = $modelDownload;
  // Prewarming keeps its quiet stage note when it is relevant to the selected
  // engine/mode, so switching to Groq/Call drops it and frees recording even
  // while a local model keeps warming in the background.
  $: prewarmingModel = !!modelDl && modelDl.state === 'prewarming'
    && modelDownloadRelevant(modelDl, $settings);
  $: modelDlError = !!modelDl && modelDl.state === 'error';
  $: modelDlName = ($modelsState.models || []).find((m) => m.id === (modelDl ? modelDl.model_id : ''))?.name || '';

  // Live-catalog downloads (Nemotron quants, native GGUFs, the Live Runtime)
  // ride their own channel and never touch ``$modelDownload``. The snapshot
  // names its target in ``component`` (a quant id or 'runtime') in every
  // state, so the error state is renderable — keying the plate off
  // ``state === 'running'`` alone hid a failed live download behind a
  // four-second toast whenever Settings was closed.
  $: liveStreaming = $modelsState.live_streaming || { models: [], download: null };
  $: liveDl = liveStreaming.download || null;
  $: liveDlName = liveDl
    ? (liveDl.component === 'runtime'
        ? $t('rightbar.liveRuntimeName')
        : (liveStreaming.models.find((m) => m.id === liveDl.component)?.display_name || liveDl.component))
    : '';
  // One plate per download channel: they hold independent locks (Whisper /
  // pyannote on the models lock, the live catalog on the live lock), so both
  // can run at once — picking a winner hid the loser's progress AND its
  // Cancel. While the settings dialog is open the Models tab already carries
  // both, so the sidebar stays quiet.
  $: modelDlPlate = !$settingsOpen && !!modelDl && modelDl.state === 'running';
  $: liveDlPlate = !$settingsOpen && !!liveDl && liveDl.state === 'running';
  $: liveDlErrorPlate = !$settingsOpen && !!liveDl && liveDl.state === 'error';
  function platePct(download) {
    // null = ratio unknown (server sent no total yet): the plate shows no
    // percent and the bar runs the shared indeterminate shimmer instead of a
    // stuck 0%.
    return download && download.total_bytes
      ? Math.min(100, Math.round((download.done_bytes / download.total_bytes) * 100))
      : null;
  }
  function cancelPlateDownload() {
    // A cancel also clears a live error on the backend, so the ✕ on the
    // error plate doubles as its dismiss.
    call('cancel_live_download');
  }
  async function retryLiveDownload() {
    if (!liveDl) return;
    const result = liveDl.component === 'runtime'
      ? await call('download_live_runtime')
      : await call('download_live_model', liveDl.component);
    if (result && result.ok === false) showToast($msg(result.error), 'error');
  }

  // Meeting context (title + them name) is editable while idle, recording, or
  // paused and freezes at Stop: the fields hide during saving and the final
  // transcription pass. With a saved meeting open (``meetingMetaLoaded``) the
  // fields edit that meeting's persisted values instead of pending context.
  $: metaLocked = saving || saveError || transcribing;
  // The "their name" field only makes sense for Call: pending context follows
  // the selected mode, a loaded meeting its own capture mode.
  $: showThemField = $meetingMetaLoaded
    ? $meetingMetaMode === 'call'
    : $settings.mode === 'call';

  let lastThemSent = '';
  let themTimer;
  async function sendThemName(value) {
    try {
      const result = await call('set_them_name', value);
      // Apply a response only while the field still holds the value we sent:
      // a newer keystroke supersedes it, and the stale result could revert
      // the field (or the workspace labels) to an older name.
      const current = get(themName) === value;
      if (result?.ok) {
        // The backend acknowledged this exact value; record it so the echo
        // guard never mistakes a later user revert to it for a backend push
        // (F4: revert-to-pushed would otherwise be silently dropped).
        themNamePushed.set(value);
        // A renamed "them" on a loaded Call meeting rewrites the transcript;
        // apply the returned segments so the workspace labels update live.
        if (current && Array.isArray(result.segments)) transcript.set(result.segments);
        // ``them_name`` is authoritative on the backend: it restores the field
        // for a speaker-id meeting without a Call "them" identity. A one-sided
        // Call is refused below with a visible error instead of false success.
        if (current && typeof result?.them_name === 'string') themName.set(sanitizeRoleName(result.them_name));
        return;
      }
      // Loaded-meeting writes are authoritative on the backend; restore the
      // field when the persist failed so it cannot drift from disk.
      if (current && typeof result?.them_name === 'string') themName.set(sanitizeRoleName(result.them_name));
      if (result?.error) showToast($msg(result.error), 'error');
    } catch { /* bridge not ready */ }
  }
  $: if ($themName !== lastThemSent) {
    lastThemSent = $themName;
    // A value the backend just pushed via meeting_context is the persisted
    // truth of the open meeting already; echoing it back would rewrite the
    // transcript files, and an empty restore push would erase the stored
    // name (BUG-001a). Only user-authored changes are sent.
    if ($themName !== $themNamePushed) {
      const value = $themName || '';
      // Editing a loaded meeting rewrites transcript files on every change, so
      // wait for the user to pause typing before persisting.
      if ($meetingMetaLoaded) {
        clearTimeout(themTimer);
        themTimer = setTimeout(() => { sendThemName(value); }, 350);
      } else {
        sendThemName(value);
      }
    } else {
      // Suppressed as backend-authored: also drop any debounced send of an
      // intermediate value that is still pending — the field has moved on
      // and letting the timer fire would persist the intermediate (F4).
      clearTimeout(themTimer);
    }
  }
  let lastTitleSent = '';
  let titleTimer;
  async function sendMeetingTitle(value) {
    try {
      const result = await call('set_meeting_title', value);
      if (result?.ok) {
        // Acknowledged by the backend at this exact value — keep the echo
        // guard's reference current so a later user revert to it is still
        // sent, not mistaken for a backend push (F4).
        meetingTitlePushed.set(value);
        return;
      }
      // Only restore while the field still holds the failed value, so a stale
      // response cannot clobber a newer keystroke.
      if (
        get(meetingTitle) === value
        && typeof result?.meeting_title === 'string'
      ) {
        meetingTitle.set(result.meeting_title);
      }
      if (result?.error) showToast($msg(result.error), 'error');
    } catch { /* bridge not ready */ }
  }
  $: if ($meetingTitle !== lastTitleSent) {
    lastTitleSent = $meetingTitle;
    // Same suppression as the "them" field: a backend-pushed title (commit
    // boundaries, cancel-restore, meeting load) is already persisted, and an
    // empty push echoed back would delete the stored title key (BUG-001a).
    if ($meetingTitle !== $meetingTitlePushed) {
      const value = $meetingTitle || '';
      if ($meetingMetaLoaded) {
        clearTimeout(titleTimer);
        titleTimer = setTimeout(() => { sendMeetingTitle(value); }, 350);
      } else {
        sendMeetingTitle(value);
      }
    } else {
      // Suppressed as backend-authored: drop any pending debounced send of
      // an intermediate value — the field has moved past it (F4).
      clearTimeout(titleTimer);
    }
  }

  $: stage = recording ? 'recording'
    : paused ? 'paused'
    : saving ? 'saving'
    : saveError ? 'saveError'
    : modelDlError ? 'modelDownloadError'
    : prewarmingModel ? 'modelPrewarm'
    : transcribing ? 'transcribing'
    : transcribeError ? 'error'
    : ready ? 'ready'
    : wavReady ? 'wav'
    : 'empty';

  // Never render a raw i18n key: only known capture modes are translated, any
  // stale/unknown value (e.g. legacy "saved") falls back to the channel mode.
  const KNOWN_MODES = ['call', 'room', 'online'];
  $: resultMode = KNOWN_MODES.includes($transcriptMode)
    ? $transcriptMode
    : ($channelHealth?.mode || 'call');
  $: resultMeta = $t('rightbar.resultMeta', {
    count: $transcript.length,
    mode: $t('mode.' + resultMode),
    // The duration of the meeting this line describes, from the same store the
    // recorder readout uses. This line only renders in the ``ready`` stage, so
    // an in-flight transcription never reaches here.
    duration: formatDuration($displayDuration),
  });
  // The backend phase-encodes (done, total) — raw counts read as noise like
  // "1/1000" — so decode the phase and show an overall percent instead.
  $: decoded = decodeTranscriptionProgress($transcriptionProgress[0], $transcriptionProgress[1]);
  $: transcribingLabel = transcriptionLabelKey($transcriptionStage, decoded.phase, decoded.phaseTotal);
  // Unknown totals (just started), the diarizing stage, and a cold model
  // load (no granular progress exists for any of them) render an
  // indeterminate shimmer, not a stuck empty bar.
  $: transcribingIndeterminate = $transcriptionStage === 'diarizing'
    || $transcriptionStage === 'loading_model'
    || !decoded.known;

  async function cancelModelDownload() {
    await call('cancel_model_download');
  }

  async function cancelTranscription() {
    const result = await call('cancel_transcription');
    if (result && result.ok === false && result.error) {
      showToast($msg(result.error), 'error');
    }
  }

  async function retryModelDownload(modelId) {
    const r = await call('download_model', modelId);
    if (!r.ok) showToast($msg(r.error), 'error');
  }
</script>

<aside class="right">
  {#if !metaLocked}
    <section class="meeting-meta panel">
      <span class="eyebrow strong meta-label">{$t('rightbar.meetingDetails')}</span>
      <input
        class="input meta-input"
        bind:value={$meetingTitle}
        placeholder={$t('recorder.titlePlaceholder')}
        aria-label={$t('recorder.titlePlaceholder')}
        maxlength="120"
      />
      {#if showThemField}
        <input
          class="input meta-input"
          bind:value={$themName}
          placeholder={$t('recorder.themNamePlaceholder')}
          aria-label={$t('recorder.themNamePlaceholder')}
          maxlength="60"
        />
      {/if}
    </section>
  {/if}
  {#if modelDlPlate}
    <section class="download-plate panel mount-fade">
      <div class="download-head">
        <span class="download-name">
          {modelDlName ? $t('rightbar.modelDownloading', { name: modelDlName }) : $t('rightbar.downloadingGeneric')}
        </span>
        {#if platePct(modelDl) !== null}
          <span class="download-pct">{platePct(modelDl)}%</span>
        {/if}
        <button
          class="download-cancel"
          on:click={cancelModelDownload}
          aria-label={$t('settings.localModelsCancel')}
          title={$t('settings.localModelsCancel')}
        ><X size={13} /></button>
      </div>
      <div class="progress progress-sm" class:indeterminate={platePct(modelDl) === null} role="progressbar" aria-label={$t('rightbar.downloadingGeneric')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={platePct(modelDl) ?? undefined}><span class="progress-fill" style="width: {platePct(modelDl) ?? 0}%"></span></div>
    </section>
  {/if}
  {#if liveDlPlate}
    <section class="download-plate panel mount-fade">
      <div class="download-head">
        <span class="download-name">
          {liveDlName ? $t('rightbar.modelDownloading', { name: liveDlName }) : $t('rightbar.downloadingGeneric')}
        </span>
        {#if platePct(liveDl) !== null}
          <span class="download-pct">{platePct(liveDl)}%</span>
        {/if}
        <button
          class="download-cancel"
          on:click={cancelPlateDownload}
          aria-label={$t('settings.localModelsCancel')}
          title={$t('settings.localModelsCancel')}
        ><X size={13} /></button>
      </div>
      <div class="progress progress-sm" class:indeterminate={platePct(liveDl) === null} role="progressbar" aria-label={$t('rightbar.downloadingGeneric')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={platePct(liveDl) ?? undefined}><span class="progress-fill" style="width: {platePct(liveDl) ?? 0}%"></span></div>
    </section>
  {/if}
  {#if liveDlErrorPlate}
    <!-- The live channel's failure keeps a permanent, actionable home in the
         sidebar: the Models tab may be closed for hours, and a toast is gone
         in four seconds. Cancel dismisses it backend-side, so the plate
         disappears with one click. -->
    <section class="download-plate panel error mount-fade">
      <div class="download-head">
        <span class="download-name">
          <AlertTriangle size={12} aria-hidden="true" />
          {liveDlName ? $t('rightbar.modelDownloadError', { name: liveDlName }) : $t('rightbar.downloadErrorGeneric')}
        </span>
        <button
          class="download-cancel"
          on:click={cancelPlateDownload}
          aria-label={$t('settings.localModelsCancel')}
          title={$t('settings.localModelsCancel')}
        ><X size={13} /></button>
      </div>
      <small class="hint danger">{$msg(liveDl.error, 'error.liveDownloadFailed')}</small>
      <button class="btn btn-danger btn-sm retry" on:click={retryLiveDownload}>{$t('recorder.retry')}</button>
    </section>
  {/if}
  {#if !stageCardHidden}
  <section class="stage-card panel">
    {#key stage}
      <div class="stage-body">
        {#if recording || paused}
          <span class="action-icon live"><span class="lamp lamp-lg" class:danger={!paused} class:pause={paused}></span></span>
          <span class="button-copy">
            <strong>{$t(paused ? 'rightbar.recordingPaused' : 'rightbar.recordingOn')}</strong>
          </span>
        {:else if saving}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy"><strong>{$t('rightbar.saving')}</strong></span>
        {:else if saveError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('status.saveError')}</strong>
            <button class="btn btn-danger btn-sm retry" on:click={retrySave}>{$t('recorder.retry')}</button>
          </span>
        {:else if modelDlError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.modelDownloadError', { name: modelDlName })}</strong>
            <small class="hint danger">{$msg(modelDl.error, 'error.modelDownloadFailed')}</small>
            <button class="btn btn-danger btn-sm retry" on:click={() => retryModelDownload(modelDl.model_id)}>{$t('recorder.retry')}</button>
          </span>
        {:else if prewarmingModel}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.modelPrewarming', { name: modelDlName })}</strong>
          </span>
        {:else if transcribing && $view === 'recorder'}
          <!-- Single-spinner rule: on the recorder screen the central lens
               already spins; the sidebar card carries no icon at all (an
               idle square with a dot reads as a broken state) — copy,
               bar, and cancel take the full width. -->
          <span class="button-copy grow">
            <strong>{$t('rightbar.' + transcribingLabel)}</strong>
            <div class="progress" class:indeterminate={transcribingIndeterminate} role="progressbar" aria-label={$t('rightbar.' + transcribingLabel)} aria-valuemin="0" aria-valuemax="100" aria-valuenow={transcribingIndeterminate ? undefined : decoded.percent}><span class="progress-fill" style="width: {decoded.percent}%"></span></div>
            {#if !transcribingIndeterminate}<small>{decoded.percent}%</small>{/if}
            <button class="btn btn-danger btn-sm retry" on:click={cancelTranscription}>{$t('rightbar.cancelTranscription')}</button>
          </span>
        {:else if transcribing}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.' + transcribingLabel)}</strong>
            <div class="progress" class:indeterminate={transcribingIndeterminate} role="progressbar" aria-label={$t('rightbar.' + transcribingLabel)} aria-valuemin="0" aria-valuemax="100" aria-valuenow={transcribingIndeterminate ? undefined : decoded.percent}><span class="progress-fill" style="width: {decoded.percent}%"></span></div>
            {#if !transcribingIndeterminate}<small>{decoded.percent}%</small>{/if}
            <button class="btn btn-danger btn-sm retry" on:click={cancelTranscription}>{$t('rightbar.cancelTranscription')}</button>
          </span>
        {:else if transcribeError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('status.transcriptionError')}</strong>
            <small class="hint danger">{$msg($transcriptionError, 'recorder.unknownError')}</small>
            <button class="btn btn-primary btn-sm retry" on:click={retranscribe} disabled={batchRunning}>{$t('recorder.retry')}</button>
          </span>
        {:else if ready}
          <div class="result-meta">{resultMeta}</div>
          <button
            class="action-row primary"
            on:click={saveTranscript}
            disabled={$transcriptDraft || savingTranscript || batchRunning}
            aria-busy={savingTranscript}
          >
            <span class="action-icon" class:success={transcriptSaved}>
              {#if savingTranscript}<Loader2 class="spin" size={18} />{:else if transcriptSaved}<CheckCircle2 size={18} />{:else}<Save size={18} />{/if}
            </span>
            <span class="button-copy">
              <strong>{$t(savingTranscript ? 'rightbar.savingTranscript' : transcriptSaved ? 'rightbar.transcriptSaved' : 'rightbar.saveTranscript')}</strong>
              <small class="hint">{$t($transcriptDraft ? 'rightbar.draftSaveBlocked' : transcriptSaved ? 'rightbar.resaveHint' : 'rightbar.saveFormatHintAlt')}</small>
            </span>
          </button>
          <button class="action-row secondary" on:click={retranscribe} disabled={!$hasWav || batchRunning}>
            <span class="button-copy">
              <strong>{$t('rightbar.transcribeAgain')}</strong>
              <small class="hint">{$t('rightbar.transcribeAgainHint')}</small>
            </span>
          </button>
          <button class="btn btn-ghost folder" on:click={openFolder}>
            <FolderOpen size={16} /><span>{$t('rightbar.openFolder')}</span>
          </button>
        {:else if wavReady}
          <button class="action-row primary wav-ready" on:click={retranscribe} disabled={batchRunning}>
            <span class="action-icon"><FileAudio size={18} /></span>
            <span class="button-copy">
              <strong>{$t('rightbar.transcribe')}</strong>
              <small class="hint">{$t('rightbar.wavReady')}</small>
            </span>
          </button>
        {:else}
          <span class="action-icon idle"><Mic size={18} /></span>
          <span class="button-copy">
            <strong>{$t('rightbar.idleTitle')}</strong>
            <small class="hint">{$t('rightbar.idleHint')} · {$t('mode.' + ($channelHealth?.mode || 'call'))}</small>
          </span>
        {/if}
      </div>
    {/key}
  </section>
  {/if}

  <AudioPlayer />

  {#if summaryChipVisible}
    <!-- The invariant: a running summary is narrated either by the workspace's
         phase card (its own meeting, Summary tab open) or by this chip —
         never by neither. -->
    <div class="hint background-job mount-fade">
      <span class="bg-copy">
        <span class="bg-text">{$t('rightbar.analysisInSummary')} {#if bgPct !== null}· {bgPct}%{/if}</span>
        <!-- The bar is the chip's only processing signal: determinate when a
             ratio is known, the shared indeterminate shimmer when a
             single-request job (total <= 1) has no meaningful percent — it
             keeps the chip visibly working instead of reading as a stuck 0%. -->
        <span class="progress bg-meter" class:indeterminate={bgPct === null} role="progressbar" aria-label={$t('status.analyzing')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={bgPct ?? undefined}><span class="progress-fill" style="width: {bgPct ?? 0}%"></span></span>
      </span>
    </div>
  {:else if questionChipVisible}
    <!-- While the Questions tab is open the tabs already show everything the
         chip could say; it only earns its place once the user leaves. -->
    <div class="hint background-job mount-fade">
      <span class="bg-copy">
        <span class="bg-text">{$t('rightbar.answerInQuestions')} {#if bgPct !== null}· {bgPct}%{/if}</span>
        <span class="progress bg-meter" class:indeterminate={bgPct === null} role="progressbar" aria-label={$t('status.searchingAnswer')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={bgPct ?? undefined}><span class="progress-fill" style="width: {bgPct ?? 0}%"></span></span>
      </span>
    </div>
  {:else if questionReadyAway}
    <button class="hint background-job answer-ready mount-fade" on:click={openQuestions}>
      <CheckCircle2 size={15} />
      <span class="bg-copy">
        <span class="bg-text">{$t('rightbar.answerReady')}</span>
      </span>
    </button>
  {/if}
</aside>

<style>
  .right {
    width: 258px; flex: 0 0 258px; padding: 14px;
    display: flex; flex-direction: column; gap: 11px; overflow-y: auto;
    border-left: 1px solid var(--border);
    background: var(--panel-bg);
  }
  /* Compact download visibility: one plate per channel while the settings
     dialog is closed (the Models tab card owns both while it is open). The
     failure plate keeps the live channel's error actionable instead of
     letting it scroll away with a toast. */
  .download-plate { padding: 9px 11px; display: flex; flex-direction: column; gap: 7px; }
  .download-plate.error { border-color: var(--danger-border); }
  .download-plate.error .download-name { color: var(--danger-text); }
  .download-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; }
  .download-name { display: inline-flex; align-items: center; gap: 6px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-caption); font-weight: var(--font-weight-medium); color: var(--text); }
  .download-pct { flex: 0 0 auto; font-family: var(--font-mono); font-size: var(--font-size-caption); color: var(--accent-ink); }
  .download-cancel { flex: 0 0 auto; display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; padding: 0; border: 1px solid var(--border); border-radius: var(--radius-sm); background: transparent; color: var(--text-dim); }
  .download-cancel:hover { color: var(--danger-text); border-color: var(--danger-border); }
  .stage-card {
    padding: 12px;
  }
  .meeting-meta {
    display: flex; flex-direction: column; gap: 6px;
    padding: 10px 12px;
  }
  .meta-input { width: 100%; box-sizing: border-box; }
  .stage-body { display: flex; align-items: center; gap: 9px; animation: stageIn 0.16s ease; }
  .stage-body:has(.result-meta) { flex-direction: column; align-items: stretch; gap: 8px; }
  @keyframes stageIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }

  .action-icon {
    width: 33px; height: 33px; flex: 0 0 33px; display: grid; place-items: center;
    border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.17); color: var(--accent-ink);
  }
  .action-icon.idle { background: rgba(var(--track-rgb), 0.12); color: var(--text-dim); }
  .action-icon.danger { background: color-mix(in srgb, var(--danger-border) 22%, transparent); color: var(--danger-text); }
  .action-icon.success { background: color-mix(in srgb, var(--success-text) 14%, transparent); color: var(--success-text); }
  .action-icon.live { background: rgba(var(--record-rgb), 0.16); }

  .button-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
  .button-copy.grow { gap: 5px; }
  .button-copy strong { font-size: var(--font-size-body); line-height: var(--line-height-tight); font-weight: var(--font-weight-semibold); color: var(--text); }

  .progress.indeterminate > span {
    width: 40% !important;
    animation: indeterminate 1.1s ease-in-out infinite;
  }
  @keyframes indeterminate {
    from { transform: translateX(-130%); }
    to { transform: translateX(330%); }
  }
  @media (prefers-reduced-motion: reduce) {
    .progress.indeterminate > span { animation: none; width: 35% !important; }
    .stage-body { animation: none; }
  }

  .result-meta { color: var(--text-dim); font-size: var(--font-size-caption); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .result-meta::first-line { color: var(--text); font-weight: var(--font-weight-semibold); }

  .action-row {
    width: 100%; min-height: 48px; padding: 8px; display: flex; align-items: center; gap: 9px;
    text-align: left; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--text);
  }
  .action-row.primary { border-color: var(--border); background: var(--bg-elev-2); }
  .action-row.primary:hover:not(:disabled) { border-color: var(--accent); }
  .action-row.primary:active:not(:disabled) { background: var(--hover-quiet); }
  .action-row.wav-ready { border-color: transparent; background: transparent; }
  .action-row.wav-ready:hover:not(:disabled) { border-color: transparent; background: var(--surface-subtle); }
  .action-row.wav-ready:active:not(:disabled) { background: var(--surface-chip); }
  .action-row.wav-ready:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
  .action-row.secondary { min-height: 38px; color: var(--text-dim); }
  .action-row.secondary:hover:not(:disabled) { color: var(--text); background: var(--surface-subtle); }
  .action-row.secondary:active:not(:disabled) { background: var(--surface-chip); }
  .action-row:disabled { opacity: 0.5; cursor: not-allowed; }

  .retry { align-self: flex-start; margin-top: 2px; }

  .folder { width: 100%; min-height: 36px; padding: 0 9px; justify-content: flex-start; color: var(--text-dim); text-align: left; }
  .folder:hover { border-color: var(--accent); color: var(--text); }

  .background-job { margin-top: auto; padding: 9px 10px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid rgba(var(--accent-rgb), 0.25); border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.08); }
  /* The ready announcement is a button: it invites the click that opens the
     Questions tab, so it answers hover and press like any action row. */
  button.background-job { width: 100%; font: inherit; color: inherit; text-align: left; cursor: pointer; }
  .background-job.answer-ready { border-color: rgba(var(--accent-rgb), 0.55); color: var(--accent-ink); }
  .background-job.answer-ready:hover { background: rgba(var(--accent-rgb), 0.14); }
  .background-job.answer-ready:active { background: var(--hover-pressed); }
  .background-job .bg-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
  .background-job .bg-meter { width: 100%; }
  @media (max-height: 700px) { .right { gap: 8px; padding-top: 12px; } .stage-card { padding: 9px; } }
</style>
