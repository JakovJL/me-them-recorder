<script>
  import { transcript } from '../lib/store.js';
  import { _hhmmss } from '../lib/format.js';
  import RemapDialog from './RemapDialog.svelte';

  let remapOpen = false;

  function speakerClass(sp) {
    return sp === 'me' ? 'me' : sp === 'them' ? 'them' : 'unknown';
  }
</script>

<section class="transcript card">
  <div class="head">
    <h3>Транскрипт</h3>
    <button class="remap" on:click={() => (remapOpen = true)} disabled={$transcript.length === 0}>Переназначити спикеров</button>
  </div>
  <div class="body">
    {#each $transcript as seg}
      <div class="line {speakerClass(seg.speaker)}">
        <span class="ts">[{_hhmmss(seg.start)}]</span>
        <span class="sp">{seg.speaker}:</span>
        <span class="tx">{seg.text}</span>
      </div>
    {:else}
      <div class="empty">Текст не распознан.</div>
    {/each}
  </div>
</section>

<RemapDialog open={remapOpen} />

<style>
  .transcript { padding: 16px; flex: 1; display: flex; flex-direction: column; min-height: 200px; }
  .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
  h3 { margin: 0; }
  .remap { background: var(--bg-elev-2); color: var(--text); padding: 6px 10px; font-size: 13px; }
  .remap:disabled { opacity: 0.5; cursor: default; }
  .body { overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 14px; }
  .line { display: flex; gap: 6px; }
  .ts { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .me .sp { color: var(--accent); font-weight: 600; }
  .them .sp { color: #e0a458; font-weight: 600; }
  .empty { color: var(--text-dim); }
</style>
