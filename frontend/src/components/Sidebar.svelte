<script>
  import { History, Mic, Settings } from 'lucide-svelte';
  import {
    settings, devices, recState, transcriptionState, analysisState,
    questionState, storage, view, settingsOpen,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';

  export let collapsed = false;

  $: active = ['recording', 'paused', 'saving'].includes($recState);
  $: locked = active || $transcriptionState === 'running'
    || $analysisState === 'running' || $questionState === 'running';

  function openSettings() {
    if (locked) return;
    settingsOpen.set(true);
  }

  async function refreshDevices() {
    const d = await call('list_devices');
    devices.set(d);
  }

  function selectMic(value) {
    const loopback = $devices.loopback;
    devices.update((d) => ({ ...d, mic: value }));
    call('set_devices', value, loopback);
  }

  function selectLoopback(value) {
    const mic = $devices.mic;
    devices.update((d) => ({ ...d, loopback: value, loopback_auto: value.startsWith('Авто —') }));
    call('set_devices', mic, value);
  }

  function changeSetting(method, key, value) {
    if (locked) return;
    settings.update((current) => ({ ...current, [key]: value }));
    call(method, value);
  }

  function formatBytes(value) {
    if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(2)} ГиБ`;
    if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} МиБ`;
    return `${Math.round(value / 1024)} КиБ`;
  }

  // Continuous hue interpolation for the storage gauge: indigo at empty,
  // amber near the limit, red over the limit. Replaces the former binary
  // "flip to red at 5 GiB" for a smoother perception of approach.
  const GAUGE_STOPS = [
    { at: 0.0, color: [99, 102, 241] },    // indigo (--accent)
    { at: 0.7, color: [224, 164, 88] },    // amber (--warning-text dark)
    { at: 1.0, color: [216, 74, 74] },     // red
    { at: 1.3, color: [192, 60, 60] },     // deeper red past the limit
  ];
  function ratioColor(ratio) {
    const clamped = Math.max(0, Math.min(1.3, ratio));
    for (let i = 1; i < GAUGE_STOPS.length; i++) {
      const prev = GAUGE_STOPS[i - 1];
      const curr = GAUGE_STOPS[i];
      if (clamped <= curr.at) {
        const span = curr.at - prev.at || 1;
        const t = (clamped - prev.at) / span;
        const r = Math.round(prev.color[0] + (curr.color[0] - prev.color[0]) * t);
        const g = Math.round(prev.color[1] + (curr.color[1] - prev.color[1]) * t);
        const b = Math.round(prev.color[2] + (curr.color[2] - prev.color[2]) * t);
        return `rgb(${r}, ${g}, ${b})`;
      }
    }
    const last = GAUGE_STOPS[GAUGE_STOPS.length - 1];
    return `rgb(${last.color[0]}, ${last.color[1]}, ${last.color[2]})`;
  }
  $: gaugeColor = ratioColor($storage.ratio);

  async function clearWavs() {
    const current = $storage;
    const confirmed = window.confirm(
      `Удалить ${current.count} WAV-файл(а/ов) (${formatBytes(current.bytes)}) из папки?\n\n${current.path}\n\nГотовые TXT и JSON не будут удалены.`
    );
    if (!confirmed) return;
    const result = await call('clear_recordings');
    if (result.storage) storage.set(result.storage);
    if (result.ok) {
      showToast(`Удалено WAV: ${result.deleted}, освобождено ${formatBytes(result.freed_bytes)}`, 'ok');
    } else {
      showToast(result.error || 'Не удалось очистить папку записей.', 'error');
    }
  }

  $: m = $settings;
</script>

<aside class="sidebar" class:collapsed>
  <nav class="primary-nav" aria-label="Основные разделы">
    <button
      class="settings-toggle"
      on:click={openSettings}
      disabled={locked}
      title={locked ? 'Недоступно во время записи или обработки' : 'Настройки'}
      aria-label="Настройки"
    >
      <Settings size={16} />
    </button>
    <button class:active={$view === 'recorder'} on:click={() => view.set('recorder')} disabled={locked}>
      <Mic size={16} />Запись
    </button>
    <button class:active={$view === 'history'} on:click={() => view.set('history')} disabled={locked}>
      <History size={16} />История встреч
    </button>
  </nav>

  <section class="card">
    <label for="mode">Режим</label>
    <select id="mode" value={m.mode} disabled={locked} on:change={(e) => changeSetting('set_mode', 'mode', e.target.value)}>
      {#each m.mode_values as v}<option>{v}</option>{/each}
    </select>

    <label for="engine">Движок</label>
    <select id="engine" value={m.engine} disabled={locked} on:change={(e) => changeSetting('set_engine', 'engine', e.target.value)}>
      {#each m.engine_values as v}<option>{v}</option>{/each}
    </select>

    <label for="model">Модель</label>
    <select id="model" value={m.model} disabled={locked} on:change={(e) => changeSetting('set_model', 'model', e.target.value)}>
      {#each m.model_values as v}<option>{v}</option>{/each}
    </select>

    <label for="language">Язык</label>
    <select id="language" value={m.language} disabled={locked} on:change={(e) => changeSetting('set_language', 'language', e.target.value)}>
      {#each m.language_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card">
    <div class="row-head">
      <span>Устройства</span>
      <button class="link" on:click={refreshDevices} disabled={locked}>Обновить</button>
    </div>
    <label for="mic">Микрофон</label>
    <select id="mic" value={$devices.mic} disabled={locked} on:change={(e) => selectMic(e.target.value)}>
      {#each $devices.mic_values as v}<option>{v}</option>{/each}
    </select>
    <label for="loopback">Системный звук</label>
    <select id="loopback" value={$devices.loopback} disabled={locked} on:change={(e) => selectLoopback(e.target.value)}>
      {#each $devices.loopback_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card storage" class:over={$storage.over_limit}>
    <div class="row-head">
      <span>Исходные записи</span>
      <span class="storage-value">{formatBytes($storage.bytes)}</span>
    </div>
    <div
      class="storage-track"
      role="progressbar"
      aria-label="Заполненность папки записей"
      aria-valuemin="0"
      aria-valuemax={$storage.limit_bytes}
      aria-valuenow={$storage.bytes}
    >
      <span style={`width: ${Math.min(100, Math.max(0, $storage.ratio * 100))}%; background: ${gaugeColor};`}></span>
    </div>
    <div class="storage-meta">{$storage.count} WAV · лимит предупреждения {formatBytes($storage.limit_bytes)}</div>
    {#if $storage.over_limit}
      <p class="storage-warning" role="alert">Папка записей превышает 5 ГиБ. Очистите: {$storage.path}</p>
    {/if}
    <button class="cleanup" on:click={clearWavs} disabled={locked || $storage.count === 0}>Очистить WAV</button>
  </section>

  <section class="card">
    <div class="row-head"><span>API-ключи</span></div>
    <p class="hint">Управление ключами — в окне «Настройки» (кнопка слева в верхнем меню).</p>
  </section>
</aside>

<style>
  .sidebar {
    width: 300px;
    flex: 0 0 300px;
    background: var(--bg-elev);
    border-right: 1px solid var(--border);
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow-y: auto;
  }
  .sidebar.collapsed { display: none; }
  .card { padding: 12px; display: flex; flex-direction: column; gap: 6px; }
  .primary-nav { padding: 4px; display: grid; grid-template-columns: 34px 1fr 1fr; gap: 4px; border-radius: 10px; background: var(--bg-elev-2); }
  .primary-nav button { min-height: 34px; display: flex; align-items: center; justify-content: center; gap: 6px; background: transparent; color: var(--text-dim); font-size: var(--font-size-control); }
  .primary-nav button.active { background: var(--bg-elev); color: var(--text); box-shadow: var(--shadow-soft); }
  .primary-nav .settings-toggle { width: 34px; }
  .primary-nav .settings-toggle:hover:not(:disabled) { background: var(--bg-elev); color: var(--text); }
  label { font-size: var(--font-size-control); color: var(--text-dim); }
  select { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  select:disabled, button:disabled { opacity: 0.5; cursor: default; }
  .link { background: none; color: var(--accent); padding: 0; }
  .row-head { display: flex; justify-content: space-between; align-items: center; font-weight: var(--font-weight-semibold); }
  .hint { font-size: var(--font-size-control); color: var(--text-dim); margin: 0; }
  .storage { border: 1px solid var(--border); transition: border-color 0.3s ease, background 0.3s ease; }
  .storage.over { border-color: #c94b4b; background: rgba(201,75,75,0.08); animation: storagePulse 1.6s ease-in-out infinite; }
  .storage-value { color: var(--text-dim); font-size: var(--font-size-control); font-variant-numeric: tabular-nums; }
  .storage.over .storage-value { color: var(--danger-text); }
  .storage-track { height: 9px; overflow: hidden; border-radius: 999px; background: var(--bg-elev-2); }
  .storage-track span { display: block; height: 100%; border-radius: inherit; background: var(--accent); transition: width 0.25s ease, background 0.3s ease; }
  .storage-meta { color: var(--text-dim); font-size: var(--font-size-caption); }
  .storage-warning { margin: 2px 0; color: var(--danger-text); font-size: var(--font-size-caption); overflow-wrap: anywhere; }
  .cleanup { margin-top: 2px; padding: 7px 9px; border-radius: 7px; background: var(--bg-elev-2); color: var(--text); transition: background 0.3s ease, color 0.3s ease; }
  .storage.over .cleanup { background: #b83f3f; color: #fff; }
  @keyframes storagePulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(216, 74, 74, 0); }
    50% { box-shadow: 0 0 0 2px rgba(216, 74, 74, 0.45); }
  }
  @media (prefers-reduced-motion: reduce) {
    .storage.over { animation: none; }
  }
</style>
