<script>
  import { transcript, view } from '../lib/store.js';
  import { _hhmmss } from '../lib/format.js';
  import { call, showToast } from '../lib/bridge.js';
  import RemapDialog from './RemapDialog.svelte';

  let remapOpen = false;

  function speakerClass(sp) {
    return sp === 'me' ? 'me' : sp === 'them' ? 'them' : 'unknown';
  }

  async function copyTranscript() {
    if ($transcript.length === 0) return;
    const text = $transcript
      .map((seg) => `[${_hhmmss(seg.start)}] ${seg.speaker}: ${seg.text}`)
      .join('\n');
    try {
      const res = await call('copy_transcript', text);
      if (res && res.ok) {
        showToast('Транскрипт скопирован в буфер', 'info');
      } else {
        showToast('Не удалось скопировать: ' + (res && res.error ? res.error : 'неизвестно'), 'error');
      }
    } catch (e) {
      showToast('Ошибка копирования: ' + e, 'error');
    }
  }
</script>

<section class="transcript card">
  <div class="head">
    <h3>Транскрипт</h3>
    <div class="actions">
      <button class="again" on:click={() => view.set('recorder')}>● Новая запись</button>
      <button class="copy" on:click={copyTranscript} disabled={$transcript.length === 0}>Копировать</button>
      <button class="remap" on:click={() => (remapOpen = true)} disabled={$transcript.length === 0}>Кто есть кто</button>
    </div>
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
  .actions { display: flex; gap: 6px; }
  .again { background: var(--bg-elev-2); color: var(--text); padding: 6px 10px; font-size: 13px; }
  .copy { background: var(--accent); color: #fff; padding: 6px 10px; font-size: 13px; }
  .copy:disabled { opacity: 0.5; cursor: default; }
  .remap { background: var(--bg-elev-2); color: var(--text); padding: 6px 10px; font-size: 13px; }
  .remap:disabled { opacity: 0.5; cursor: default; }
  .body { overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 14px; user-select: text; }
  .line { display: flex; gap: 6px; }
  .ts { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .me .sp { color: var(--accent); font-weight: 600; }
  .them .sp { color: #e0a458; font-weight: 600; }
  .empty { color: var(--text-dim); }
</style>
