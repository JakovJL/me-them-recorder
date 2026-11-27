<script>
  import { onMount, onDestroy } from 'svelte';
  import { settings } from '../lib/store.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import { decodeTranscriptionProgress, transcriptionLabelKey } from '../lib/transcription.js';
  import { formatDuration } from '../lib/format.js';
  import { tapeDeck } from '../lib/tape-deck.js';
  import { diarizationWave } from '../lib/diarization-wave.js';
  import ProgressBar from './ProgressBar.svelte';

  export let compact = false;
  export let session;
  export let stage = 'transcribing';
  export let progress = [0, 0];
  export let title = '';
  export let active = true;
  export let cancellable = true;
  export let onCancel = () => call('cancel_transcription');

  let cancelling = false;
  let cancelSession;
  let elapsed = 0;
  let mounted = false;
  let timer;
  $: decoded = decodeTranscriptionProgress(...progress);
  $: label = $t('rightbar.' + transcriptionLabelKey(stage, decoded.phase, decoded.phaseTotal));
  $: if (session !== cancelSession) { cancelSession = session; cancelling = false; }
  $: known = stage === 'transcribing' && decoded.known;
  $: deckOptions = {
    session, active, moving: stage === 'transcribing', animations: $settings.animations,
    cassetteLabel: (number) => $t('transcription.cassette', { number }),
  };
  $: waveOptions = { active, animations: $settings.animations };
  $: if (mounted) {
    clearInterval(timer);
    if (active && session) {
      updateElapsed();
      timer = setInterval(updateElapsed, 1000);
    }
  }

  function updateElapsed() {
    elapsed = Math.max(0, Math.floor((Date.now() - session.startedAt) / 1000));
  }

  async function cancel() {
    if (cancelling) return;
    cancelling = true;
    try {
      const result = await onCancel();
      if (result?.ok === false) {
        cancelling = false;
        showToast($msg(result.error), 'error');
      }
    } catch (error) {
      showToast(error?.message || $t('error.transcriptionStartFailed'), 'error');
      cancelling = false;
    }
  }

  onMount(() => { mounted = true; });
  onDestroy(() => { clearInterval(timer); });
</script>

<section class="transcription-progress mount-fade" class:compact aria-label={label}>
  <header>
    <div class="heading">
      <h3>{label}</h3>
      {#if title}<p class="job-title">{title}</p>{/if}
    </div>
  </header>
  <div class="tape-scene">
    {#if stage === 'diarizing'}
      <div class="diarization-signal" aria-hidden="true">
        <span class="signal-datum"></span>
        <canvas class="diarization-wave" aria-hidden="true" use:diarizationWave={waveOptions}></canvas>
      </div>
    {:else}
      <svg class="tape-deck" aria-hidden="true" focusable="false" use:tapeDeck={deckOptions}></svg>
    {/if}
  </div>
  <footer>
    <div class="progress-readout">
      <ProgressBar {label} done={known ? decoded.percent : 0} total={known ? 100 : 0} />
      {#if known}<span class="percent" aria-hidden="true">{decoded.percent}%</span>{/if}
    </div>
    <div class="controls">
      <span class="elapsed" aria-hidden="true">{formatDuration(elapsed)}</span>
      <slot name="actions" />
      {#if cancellable}
        <button class="btn btn-ghost" disabled={cancelling} aria-busy={cancelling} on:click={cancel}>
          {$t('rightbar.cancelTranscription')}
        </button>
      {/if}
    </div>
  </footer>
</section>

<style>
  .transcription-progress {
    width: min(900px, calc(100% - 32px));
    min-width: 0;
    flex-shrink: 0;
    margin: auto;
    padding: 16px 0;
  }
  header { text-align: center; }
  .heading { min-width: 0; max-width: 620px; margin: auto; }
  h3 { margin: 0; font-size: var(--font-size-page-title); font-weight: 600; line-height: 1.35; }
  .job-title { margin: 8px 0 0; color: var(--text-dim); font-size: var(--font-size-control); overflow-wrap: anywhere; }
  .elapsed, .percent { font-family: var(--font-mono); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .elapsed { color: var(--text-dim); flex-shrink: 0; }
  .tape-scene { position: relative; margin: 24px 0 20px; }
  .tape-deck { display: block; width: 100%; height: auto; aspect-ratio: 2.5; min-height: 264px; max-height: 360px; overflow: hidden; }
  .diarization-signal {
    position: relative; width: 100%; aspect-ratio: 2.5;
    min-height: 264px; max-height: 360px; overflow: hidden; isolation: isolate;
    background: radial-gradient(ellipse at center, color-mix(in srgb, var(--accent), transparent 96%), transparent 74%);
  }
  .diarization-wave { position: absolute; inset: 0; width: 100%; height: 100%; display: block; filter: drop-shadow(0 0 3px color-mix(in srgb, var(--accent), transparent 86%)); }
  .signal-datum { position: absolute; top: 50%; left: 2%; right: 2%; height: 1px; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent), transparent 84%) 20%, color-mix(in srgb, var(--accent), transparent 84%) 80%, transparent); }
  footer { width: min(620px, 100%); margin: auto; display: grid; gap: 16px; }
  .progress-readout { min-width: 0; display: flex; align-items: center; gap: 12px; }
  .progress-readout :global(.progress) { flex: 1; }
  .percent { color: var(--accent-ink); }
  .controls { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 20px; }
  .controls .btn { min-height: 32px; height: auto; max-width: 100%; white-space: normal; }
  .compact { margin: 0 0 14px; width: 100%; padding: 4px 0 12px; }
  .compact header { text-align: left; }
  .compact .heading { max-width: none; }
  .compact h3 { font-size: var(--font-size-subheading); }
  .compact .tape-scene { margin: 6px 0 10px; }
  .compact .tape-deck { height: 264px; aspect-ratio: auto; }
  .compact .diarization-signal { height: 264px; aspect-ratio: auto; }
  .compact footer { gap: 12px; }
  .compact .controls { justify-content: flex-start; }
</style>
