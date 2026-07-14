<script>
  import { transcript } from '../lib/store.js';
  import { _hhmmss } from '../lib/format.js';

  function speakerClass(sp) {
    return sp === 'me' ? 'me' : sp === 'them' ? 'them' : 'unknown';
  }
</script>

<section class="transcript card">
  <h3>Транскрипт</h3>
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

<style>
  .transcript { padding: 16px; flex: 1; display: flex; flex-direction: column; min-height: 200px; }
  h3 { margin: 0 0 8px; }
  .body { overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 14px; }
  .line { display: flex; gap: 6px; }
  .ts { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .me .sp { color: var(--accent); font-weight: 600; }
  .them .sp { color: #e0a458; font-weight: 600; }
  .empty { color: var(--text-dim); }
</style>
