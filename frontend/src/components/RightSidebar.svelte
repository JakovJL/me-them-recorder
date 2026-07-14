<script>
  import { recState, hasLast } from '../lib/store.js';
  import { start, stop, pause, transcribe, save, openFolder } from '../lib/recorder.js';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
</script>

<aside class="right">
  <button class="primary" on:click={start} disabled={recording || paused}>Запуск</button>
  <button on:click={pause} disabled={!recording && !paused}>{paused ? 'Продолжить' : 'Пауза'}</button>
  <button class="danger" on:click={stop} disabled={!recording && !paused}>Стоп</button>
  <hr />
  <button on:click={transcribe} disabled={!$hasLast}>Транскрибировать последнюю запись</button>
  <button on:click={save} disabled={!$hasLast}>Сохранить транскрипт</button>
  <button on:click={openFolder} disabled={!$hasLast}>Открыть папку</button>
</aside>

<style>
  .right {
    width: 240px; flex: 0 0 240px;
    background: var(--bg-elev);
    border-left: 1px solid var(--border);
    padding: 16px;
    display: flex; flex-direction: column; gap: 8px;
    overflow-y: auto;
  }
  .right button {
    padding: 10px; background: var(--bg-elev-2); color: var(--text);
    border-radius: 8px; text-align: left;
  }
  .primary { background: var(--accent); color: #fff; }
  .danger { background: #c0392b; color: #fff; }
  hr { border: none; border-top: 1px solid var(--border); margin: 6px 0; }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
