<script>
  import { liveTranscript, liveActive, settings, themName } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { t } from '../lib/i18n.svelte.js';
  import { buildTranscriptText, copyText } from '../lib/clipboard.js';
  import { afterUpdate } from 'svelte';
  import { Copy } from 'lucide-svelte';

  $: visible = $liveActive;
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
      <button class="live-copy" on:click={copyLive} title={$t('live.copy')} aria-label={$t('live.copy')}>
        <Copy size={14} />
      </button>
    </div>
    <div class="live-list" bind:this={listEl} on:scroll={onScroll}>
      {#each $liveTranscript as seg, i (i)}
        <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}">
          <span class="speaker">{speakerLabel(seg, $settings.me_name, $themName)}:</span>
          <span class="text">{seg.text}</span>
        </div>
      {:else}
        <div class="live-empty">{$t('live.empty')}</div>
      {/each}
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
    display: inline-flex; align-items: center; justify-content: center;
    width: 28px; height: 28px; border-radius: 7px;
    color: var(--text-dim); background: transparent; cursor: pointer;
    transition: background 0.15s ease, color 0.15s ease;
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
  @keyframes slideUp { from { transform: translateY(100%); } to { transform: translateY(0); } }
</style>
