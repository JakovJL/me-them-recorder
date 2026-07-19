<script>
  import { liveTranscript, recState, settings } from '../lib/store.js';
  import { afterUpdate } from 'svelte';

  $: isCall = Boolean($settings.mode) && !$settings.mode.includes('Комната');
  $: visible = $settings.live_transcription && $recState === 'recording' && isCall;

  let listEl;
  let lastCount = 0;
  afterUpdate(() => {
    if (visible && listEl && $liveTranscript.length !== lastCount) {
      lastCount = $liveTranscript.length;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });
</script>

{#if visible}
  <div class="live-drawer" aria-live="polite">
    <div class="live-head">
      <span class="live-dot"></span>
      <span class="live-label">LIVE</span>
      <span class="live-sub">Живая транскрипция</span>
    </div>
    <div class="live-list" bind:this={listEl}>
      {#each $liveTranscript as seg (seg.start + seg.text)}
        <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}">
          <span class="speaker">{seg.speaker}:</span>
          <span class="text">{seg.text}</span>
        </div>
      {:else}
        <div class="live-empty">Ожидаем первые фрагменты речи…</div>
      {/each}
    </div>
  </div>
{/if}

<style>
  .live-drawer {
    position: absolute; left: 0; right: 0; bottom: 0;
    max-height: 42%; display: flex; flex-direction: column;
    background: var(--bg-elev); border-top: 1px solid var(--border);
    box-shadow: 0 -10px 24px rgba(0,0,0,0.25);
    animation: slideUp 0.22s ease-out; z-index: 5;
  }
  .live-head { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-bottom: 1px solid var(--border); }
  .live-dot { width: 9px; height: 9px; border-radius: 50%; background: #e74c3c; animation: livepulse 1.1s ease-in-out infinite; }
  .live-label { font-size: var(--font-size-control); font-weight: var(--font-weight-bold); letter-spacing: 0.08em; color: var(--danger-text); }
  .live-sub { color: var(--text-dim); font-size: var(--font-size-caption); }
  .live-list { overflow-y: auto; padding: 10px 14px 14px; display: flex; flex-direction: column; gap: 7px; }
  .line { display: flex; gap: 8px; font-size: var(--font-size-body); line-height: 1.45; }
  .speaker { font-weight: var(--font-weight-semibold); flex: 0 0 auto; }
  .text { color: var(--text); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .unknown .speaker { color: var(--text-dim); }
  .live-empty { color: var(--text-dim); font-size: var(--font-size-caption); }
  @keyframes livepulse { 0%,100% { opacity: 0.4; transform: scale(0.85); } 50% { opacity: 1; transform: scale(1); } }
  @keyframes slideUp { from { transform: translateY(100%); } to { transform: translateY(0); } }
</style>
