<script>
  import { liveTranscript, liveActive, settings, themName, transcriptionStage, liveState } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { t } from '../lib/i18n.svelte.js';
  import { buildTranscriptText, copyText } from '../lib/clipboard.js';
  import { afterUpdate, onMount, onDestroy } from 'svelte';
  import { Copy, Loader2 } from 'lucide-svelte';

  $: visible = $liveActive;
  // A cold local engine loads its model on the first chunk; the backend
  // reports it as the loading_model stage so the drawer says what is
  // actually happening instead of "Waiting for the first speech…".
  $: modelLoading = $transcriptionStage === 'loading_model';
  // Worker-level phase: a chunk's inference is in flight right now.
  $: processing = $liveState.phase === 'processing';
  // Live elapsed counter: ticks once a second so a chunk that takes longer
  // than the cadence visibly counts up instead of looking like a hang.
  let now = 0;
  let clock;
  onMount(() => { clock = setInterval(() => { now = Date.now(); }, 1000); });
  onDestroy(() => clearInterval(clock));
  $: processingElapsed = processing
    ? Math.max(0, Math.round((now - $liveState.at) / 1000))
    : 0;
  // Longer than one full chunk interval means recognition is slower than
  // real time — worth an explicit hint, not just the counting seconds.
  $: processingSlow = processing
    && processingElapsed >= Math.max(10, $settings.live_chunk_seconds || 30);
  // Auto-follow the newest line until the user scrolls up to read; scrolling
  // back to the bottom re-enables following.
  let following = true;

  let listEl;
  let lastCount = 0;

  $: if (visible) following = true;

  function onScroll() {
    if (!listEl) return;
    const distance = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
    following = distance <= 24;
    // Snap to the very latest line when the user returns to the bottom.
    if (following) listEl.scrollTop = listEl.scrollHeight;
  }

  afterUpdate(() => {
    if (visible && following && listEl && $liveTranscript.length !== lastCount) {
      lastCount = $liveTranscript.length;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });

  async function copyLive() {
    const text = buildTranscriptText($liveTranscript, {
      withTimestamp: false,
      meName: $settings.me_name,
      themName: $themName,
    });
    const ok = await copyText(text);
    if (!ok && listEl) {
      // Clipboard blocked; fall back to a temporary selection the user can copy.
      const range = document.createRange();
      range.selectNodeContents(listEl);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    }
  }
</script>

{#if visible}
  <div class="live-drawer" aria-live="polite">
    <div class="live-head">
      <span class="live-dot"></span>
      <span class="live-label">LIVE</span>
      <span class="live-sub">{$t('live.title')}</span>
      <button class="btn btn-icon btn-sm live-copy" on:click={copyLive} title={$t('live.copy')} aria-label={$t('live.copy')}>
        <Copy size={14} />
      </button>
    </div>
    {#if modelLoading}
      <div class="live-status"><Loader2 class="spin" size={13} /> {$t('rightbar.loadingModel')}</div>
    {:else if processing}
      <div class="live-status">
        <Loader2 class="spin" size={13} />
        <span>{$t('live.processing', { seconds: processingElapsed })}</span>
        {#if processingSlow}<span class="live-slow">{$t('live.processingSlow')}</span>{/if}
      </div>
    {/if}
    <div class="live-list" bind:this={listEl} on:scroll={onScroll}>
      {#each $liveTranscript as seg, i (i)}
        <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}">
          <span class="speaker">{speakerLabel(seg, $settings.me_name, $themName)}:</span>
          <span class="text">{seg.text}</span>
        </div>
      {/each}
      {#if $liveTranscript.length === 0 && !modelLoading && !processing}
        <div class="live-empty">{$t('live.empty')}</div>
      {/if}
    </div>
  </div>
{/if}

<style>
  /* The drawer only renders while live transcription is active. It sits in the
     normal flex flow below the compact top controls and grows to fill the rest
     of the panel (flex:1) so it can never collapse to zero height. */
  .live-drawer {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    width: 100%;
    margin-top: 12px;
    display: flex; flex-direction: column;
    background: var(--bg-elev); border-top: 1px solid var(--border);
    box-shadow: 0 -10px 24px rgba(0,0,0,0.25);
    animation: slideUp 0.22s ease-out; z-index: 5;
  }
  .live-head { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-bottom: 1px solid var(--border); }
  .live-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--danger-text); }
  .live-label { font-size: var(--font-size-control); font-weight: var(--font-weight-bold); letter-spacing: 0.08em; color: var(--danger-text); }
  .live-sub { color: var(--text-dim); font-size: var(--font-size-caption); }
  .live-copy {
    margin-left: auto;
    color: var(--text-dim);
  }
  .live-copy:hover { background: var(--bg-elev-2); color: var(--text); }
  /* The list owns the scroll: it fills the remaining drawer height and scrolls
     internally. Re-enable text selection (the parent .recorder disables it). */
  .live-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 10px 14px 14px;
    display: flex; flex-direction: column; gap: 7px;
    user-select: text;
    -webkit-user-select: text;
  }
  .line { display: flex; gap: 8px; font-size: var(--font-size-body); line-height: 1.45; }
  .speaker { font-weight: var(--font-weight-semibold); flex: 0 0 auto; }
  .text { color: var(--text); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .unknown .speaker { color: var(--text-dim); }
  .live-empty { color: var(--text-dim); font-size: var(--font-size-caption); }
  /* Status strip: model warmup and in-flight window processing. The live
     elapsed counter is what tells a user on a slow CPU the app is working,
     not hung. */
  .live-status {
    display: flex; align-items: center; gap: 7px; padding: 7px 14px;
    border-bottom: 1px solid var(--border); color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .live-status .spin { color: var(--accent-hover); }
  .live-slow { color: var(--danger-text); }
  @keyframes slideUp { from { transform: translateY(100%); } to { transform: translateY(0); } }
</style>
