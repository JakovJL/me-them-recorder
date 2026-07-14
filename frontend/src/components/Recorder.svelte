<script>
  import { level, recState, status, hasLast, lastLabel } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';

  let timer = '00:00:00';
  let elapsed = 0;
  let deleteWav = false;
  let ticker = null;

  function startTicker() {
    const start = Date.now();
    ticker = setInterval(() => {
      elapsed = (Date.now() - start) / 1000;
      const s = Math.floor(elapsed);
      timer = `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
    }, 250);
  }
  function stopTicker() {
    if (ticker) clearInterval(ticker);
    ticker = null;
    timer = '00:00:00';
    elapsed = 0;
  }

  async function start() {
    const r = await call('start_recording');
    if (!r.ok) { showToast(r.error, 'error'); return; }
    startTicker();
  }
  async function stop() {
    const r = await call('stop_recording');
    stopTicker();
    if (!r.ok) showToast(r.error, 'error');
  }
  function pause() { call('pause_recording'); }
  async function transcribe() {
    const r = await call('transcribe_last');
    if (!r.ok) showToast(r.error, 'error');
  }
  async function save() {
    if (deleteWav && !confirm('Удалить исходные WAV после сохранения? Это необратимо.')) return;
    const r = await call('save_outputs', deleteWav);
    showToast(r.ok ? 'Сохранено' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
  }
  function openFolder() { call('open_folder'); }

  $: pulse = 1 + $level * 0.35;
  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
</script>

<section class="recorder card">
  <div class="timer">{timer}</div>
  <button class="record" class:recording style="transform: scale({pulse})">
    {recording ? '●' : paused ? '⏸' : '●'}
  </button>
  <div class="state">{$status}</div>
  <div class="controls">
    <button class="primary" on:click={start} disabled={recording || paused}>Запуск</button>
    <button on:click={pause} disabled={!recording && !paused}>{paused ? 'Продолжить' : 'Пауза'}</button>
    <button class="danger" on:click={stop} disabled={!recording && !paused}>Стоп</button>
  </div>
  <div class="actions">
    <button on:click={transcribe} disabled={!$hasLast}>Транскрибировать последнюю запись</button>
    <button on:click={save} disabled={!$hasLast}>Сохранить транскрипт</button>
    <button on:click={openFolder} disabled={!$hasLast}>Открыть папку</button>
  </div>
  <label class="check"><input type="checkbox" bind:checked={deleteWav} /> Удалять WAV</label>
  {#if $lastLabel}<div class="last">{$lastLabel}</div>{/if}
</section>

<style>
  .recorder { padding: 20px; display: flex; flex-direction: column; align-items: center; gap: 12px; }
  .timer { font-size: 34px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .record {
    width: 84px; height: 84px; border-radius: 50%;
    background: #c0392b; color: #fff; font-size: 30px;
    box-shadow: 0 0 0 8px rgba(192,57,43,0.15);
    transition: transform 0.08s ease-out;
  }
  .record.recording { animation: glow 1.4s ease-in-out infinite; }
  @keyframes glow {
    0%, 100% { box-shadow: 0 0 0 8px rgba(192,57,43,0.15); }
    50% { box-shadow: 0 0 0 16px rgba(192,57,43,0.05); }
  }
  .state { color: var(--text-dim); }
  .controls, .actions { display: flex; gap: 8px; width: 100%; }
  .controls button, .actions button { flex: 1; padding: 10px; background: var(--bg-elev-2); color: var(--text); }
  .primary { background: var(--accent); color: #fff; }
  .danger { background: #c0392b; color: #fff; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text-dim); }
  .last { color: var(--text-dim); font-size: 13px; }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
