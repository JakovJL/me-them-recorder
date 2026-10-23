<script>
  import { AlertTriangle } from 'lucide-svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { recState, transcriptionState, transcriptionError, view, batch } from '../lib/store.js';
  import { transcribe, retrySave } from '../lib/recorder.js';

  // Failures that need the user's hand sit above the content instead of in a
  // side column: a final transcription pass that failed (Retry re-runs it)
  // and a recording that could not be saved. The recorder screen narrates a
  // save failure in its own transport, so the banner skips it there.
  $: saveError = $recState === 'save_error' && $view !== 'recorder';
  $: transcribeError = $transcriptionState === 'error' && $view !== 'history';
  // A running batch owns the engine pool: the backend would reject a
  // competing transcribe (`error.batchRunning`), so Retry stays disabled
  // AND handler-guarded until the queue finishes.
  $: batchRunning = $batch.state === 'running';

  function retryTranscription() {
    if (!batchRunning) transcribe();
  }
</script>

{#if saveError}
  <div class="notice danger recovery mount-fade" role="alert">
    <AlertTriangle size={15} aria-hidden="true" />
    <span class="copy"><strong>{$t('status.saveError')}</strong></span>
    <button class="btn btn-danger btn-sm" type="button" on:click={retrySave}>{$t('recorder.retry')}</button>
  </div>
{:else if transcribeError}
  <div class="notice danger recovery mount-fade" role="alert">
    <AlertTriangle size={15} aria-hidden="true" />
    <span class="copy">
      <strong>{$t('status.transcriptionError')}</strong>
      <span>{$msg($transcriptionError, 'recorder.unknownError')}</span>
    </span>
    <button class="btn btn-danger btn-sm" type="button" on:click={retryTranscription} disabled={batchRunning}>{$t('recorder.retry')}</button>
  </div>
{/if}

<style>
  .recovery {
    margin: 12px 18px 0; padding: 9px 12px;
    display: flex; align-items: center; gap: 10px;
    font-size: var(--font-size-body);
  }
  .copy { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 2px 8px; overflow-wrap: anywhere; }
  .recovery :global(svg) { flex: 0 0 auto; }
  .recovery button { flex: 0 0 auto; }
</style>
