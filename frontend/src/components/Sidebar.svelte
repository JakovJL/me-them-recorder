<script>
  import { settings, devices, theme } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import logoUrl from '../assets/logo.svg';

  export let collapsed = false;

  let groq = '';
  let hf = '';
  let showTokens = false;

  async function refreshDevices() {
    const d = await call('list_devices');
    devices.set(d);
  }

  async function saveKeys() {
    const r = await call('save_credentials', groq, hf);
    showToast(r.ok ? 'Ключи сохранены' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
  }

  function setTheme(t) {
    theme.set(t);
    document.documentElement.setAttribute('data-theme', t);
    call('set_theme', t);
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
    <label for="groq-key">Groq API key</label>
    <input id="groq-key" type="password" bind:value={groq} placeholder="gsk_…" />
    <label for="hf-token">HF token</label>
    <input id="hf-token" type="password" bind:value={hf} placeholder="hf_…" />
    <label class="check"><input type="checkbox" bind:checked={showTokens} /> Показать</label>
    <button class="primary" on:click={saveKeys}>Сохранить ключи</button>
  </section>

  <section class="card">
    <span>Параметры</span>
    <label class="check">
      <input type="checkbox" checked={m.autotranscribe} on:change={(e) => call('set_autotranscribe', e.target.checked)} />
      Авто-транскрипция после записи
    </label>
    <label class="check">
      <input type="checkbox" checked={m.delete_wav_after} on:change={(e) => call('set_delete_wav', e.target.checked)} />
      Удалять WAV после сохранения
    </label>
  </section>

  <section class="card theme">
    <span>Тема</span>
    <div class="seg">
      <button class:active={$theme === 'dark'} on:click={() => setTheme('dark')}>Тёмная</button>
      <button class:active={$theme === 'light'} on:click={() => setTheme('light')}>Светлая</button>
    </div>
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
  .seg { display: flex; gap: 6px; }
  .seg button { flex: 1; background: var(--bg-elev-2); color: var(--text); padding: 8px; }
  .seg button.active { background: var(--accent); color: #fff; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text); }
</style>
