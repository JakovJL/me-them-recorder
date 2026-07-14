<script>
  import { settings, devices } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import logoUrl from '../assets/logo.svg';

  export let collapsed = false;

  async function refreshDevices() {
    const d = await call('list_devices');
    devices.set(d);
  }

  $: m = $settings;
</script>

<aside class="sidebar" class:collapsed>
  <div class="brand">
    <img src={logoUrl} alt="logo" class="logo" />
    <span>Me/Them Recorder</span>
  </div>
  <div class="ver">v{$settings.version}</div>

  <section class="card">
    <label for="mode">Режим</label>
    <select id="mode" value={m.mode} on:change={(e) => call('set_mode', e.target.value)}>
      {#each m.mode_values as v}<option>{v}</option>{/each}
    </select>

    <label for="engine">Движок</label>
    <select id="engine" value={m.engine} on:change={(e) => call('set_engine', e.target.value)}>
      {#each m.engine_values as v}<option>{v}</option>{/each}
    </select>

    <label for="model">Модель</label>
    <select id="model" value={m.model} on:change={(e) => call('set_model', e.target.value)}>
      {#each m.model_values as v}<option>{v}</option>{/each}
    </select>

    <label for="language">Язык</label>
    <select id="language" value={m.language} on:change={(e) => call('set_language', e.target.value)}>
      {#each m.language_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card">
    <div class="row-head">
      <span>Устройства</span>
      <button class="link" on:click={refreshDevices}>Обновить</button>
    </div>
    <label for="mic">Микрофон</label>
    <select id="mic" value={$devices.mic} on:change={(e) => call('set_devices', e.target.value, $devices.loopback)}>
      {#each $devices.mic_values as v}<option>{v}</option>{/each}
    </select>
    <label for="loopback">Системный звук</label>
    <select id="loopback" value={$devices.loopback} on:change={(e) => call('set_devices', $devices.mic, e.target.value)}>
      {#each $devices.loopback_values as v}<option>{v}</option>{/each}
    </select>
  </section>

  <section class="card">
    <div class="row-head"><span>API-ключи</span></div>
    <p class="hint">Управление ключами — в окне «Настройки» (кнопка вверху).</p>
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
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 18px; }
  .logo { width: 28px; height: 28px; border-radius: 6px; }
  .ver { font-size: 11px; color: var(--text-dim); margin-top: -4px; }
  .card { padding: 12px; display: flex; flex-direction: column; gap: 6px; }
  label { font-size: 12px; color: var(--text-dim); }
  select, input { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .primary { background: var(--accent); color: #fff; padding: 8px; margin-top: 4px; }
  .link { background: none; color: var(--accent); padding: 0; }
  .row-head { display: flex; justify-content: space-between; align-items: center; font-weight: 600; }
  .hint { font-size: 12px; color: var(--text-dim); margin: 0; }
  .seg { display: flex; gap: 6px; }
  .seg button { flex: 1; background: var(--bg-elev-2); color: var(--text); padding: 8px; }
  .seg button.active { background: var(--accent); color: #fff; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text); }
</style>
