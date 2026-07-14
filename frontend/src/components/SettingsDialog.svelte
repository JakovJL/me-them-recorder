<script>
  import { settingsOpen, settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { Eye, EyeOff, Trash2, X, Save, Check, Loader } from 'lucide-svelte';

  let groq = '';
  let hf = '';
  let groqReal = '';
  let hfReal = '';
  let showGroq = false;
  let showHf = false;
  let saving = false;
  let groqStatus = null;
  let hfStatus = null;

  async function load() {
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    groq = '';
    hf = '';
    showGroq = false;
    showHf = false;
  }
  $: if ($settingsOpen) load();

  function mask(v) {
    if (!v) return '';
    return `${v.split('_', 1)[0]}_••••${v.slice(-4)}`;
  }

  function setStatus(payload) {
    groqStatus = payload && payload.groq ? payload.groq : null;
    hfStatus = payload && payload.hf ? payload.hf : null;
  }

  async function saveKeys() {
    if (saving) return;
    saving = true;
    groqStatus = hfStatus = null;
    const r = await call('save_credentials', groq, hf);
    saving = false;
    if (!r.ok) {
      showToast(`Ошибка сохранения: ${r.error}`, 'error');
      return;
    }
    setStatus(r);
    // Refresh the masked "stored" values so the hint stays accurate if the
    // status row is later cleared. Empty field => kept existing (already current).
    if (groq) groqReal = groq;
    if (hf) hfReal = hf;
    const okAll = r.groq.ok && r.hf.ok;
    showToast(okAll ? 'Ключи сохранены и проверены ✓' : 'Сохранено, но есть проблемы с ключами', okAll ? 'ok' : 'warn');
  }

  async function checkOnly() {
    if (saving) return;
    saving = true;
    const r = await call('verify_credentials', groq, hf);
    saving = false;
    setStatus(r);
    showToast('Проверка завершена', 'info');
  }

  async function del(name) {
    const r = await call('delete_credential', name);
    if (r.ok) {
      if (name === 'GROQ_API_KEY') { groq = ''; groqReal = ''; groqStatus = null; }
      else { hf = ''; hfReal = ''; hfStatus = null; }
      showToast('Ключ удалён', 'info');
    } else {
      showToast(r.error || 'Ошибка', 'error');
    }
  }

  function revealGroq() {
    showGroq = !showGroq;
    if (showGroq && !groq && groqReal) groq = groqReal;
  }
  function revealHf() {
    showHf = !showHf;
    if (showHf && !hf && hfReal) hf = hfReal;
  }

  function setTheme(t) {
    settings.update((s) => ({ ...s, theme: t }));
    document.documentElement.setAttribute('data-theme', t);
    call('set_theme', t);
  }

  function setDeleteWav(e) {
    call('set_delete_wav', e.target.checked);
  }

  function close() { settingsOpen.set(false); }
</script>

{#if $settingsOpen}
  <div class="overlay" on:click={close}>
    <div class="modal" on:click|stopPropagation>
      <div class="head">
        <span>Настройки</span>
        <button class="icon" on:click={close} aria-label="Закрыть"><X size={18} /></button>
      </div>

      <section>
        <h3>API-ключи</h3>
        <label for="groq">Groq API key</label>
        <div class="row">
          {#if showGroq}
            <textarea id="groq" class="key" bind:value={groq} placeholder="gsk_…"></textarea>
          {:else}
            <input id="groq" type="password" bind:value={groq} placeholder="gsk_…" />
          {/if}
          <button class="icon" on:click={revealGroq} aria-label="Показать">
             {#if showGroq}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
           </button>
           <button class="icon danger" on:click={() => del('GROQ_API_KEY')} aria-label="Удалить"><Trash2 size={16} /></button>
         </div>
         {#if groqStatus || saving}
           <div class="status" class:ok={groqStatus?.ok} class:bad={groqStatus && !groqStatus.ok}>
             {#if saving}<span class="spin"><Loader size={14} /></span>{:else if groqStatus?.ok}<Check size={14} />{:else if groqStatus}<X size={14} />{/if}
             {saving ? 'проверка…' : groqStatus.message}
           </div>
         {:else if groqReal && !showGroq}
           <div class="hint">Установлено: {mask(groqReal)}</div>
         {/if}

        <label for="hf">HF token</label>
        <div class="row">
          {#if showHf}
            <textarea id="hf" class="key" bind:value={hf} placeholder="hf_…"></textarea>
          {:else}
            <input id="hf" type="password" bind:value={hf} placeholder="hf_…" />
          {/if}
          <button class="icon" on:click={revealHf} aria-label="Показать">
             {#if showHf}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
           </button>
           <button class="icon danger" on:click={() => del('HF_TOKEN')} aria-label="Удалить"><Trash2 size={16} /></button>
         </div>
         {#if hfStatus || saving}
           <div class="status" class:ok={hfStatus?.ok} class:bad={hfStatus && !hfStatus.ok}>
             {#if saving}<span class="spin"><Loader size={14} /></span>{:else if hfStatus?.ok}<Check size={14} />{:else if hfStatus}<X size={14} />{/if}
             {saving ? 'проверка…' : hfStatus.message}
           </div>
         {:else if hfReal && !showHf}
           <div class="hint">Установлено: {mask(hfReal)}</div>
         {/if}

        <div class="actions">
          <button class="save" on:click={saveKeys} disabled={saving}><Save size={16} /> {saving ? 'проверка…' : 'Сохранить ключи'}</button>
          <button class="check" on:click={checkOnly} disabled={saving}>Проверить</button>
        </div>
      </section>

      <section>
        <h3>Параметры</h3>
        <label class="checkbox">
          <input type="checkbox" checked={$settings.delete_wav_after} on:change={setDeleteWav} />
          Удалять WAV после сохранения
        </label>
        <div class="seg">
          <button class:active={$settings.theme === 'dark'} on:click={() => setTheme('dark')}>Тёмная</button>
          <button class:active={$settings.theme === 'light'} on:click={() => setTheme('light')}>Светлая</button>
        </div>
      </section>
    </div>
  </div>
{/if}

<style>
  .overlay {
    position: fixed; inset: 0; background: rgba(0,0,0,0.5);
    display: flex; align-items: center; justify-content: center; z-index: 100;
  }
  .modal {
    width: 440px; max-width: 92vw; background: var(--bg-elev);
    border: 1px solid var(--border); border-radius: 12px; padding: 18px;
    display: flex; flex-direction: column; gap: 14px;
  }
  .head { display: flex; justify-content: space-between; align-items: center; font-weight: 700; font-size: 18px; }
  .icon { background: transparent; color: var(--text-dim); padding: 4px; border-radius: 6px; }
  .icon:hover { background: var(--bg-elev-2); color: var(--text); }
  .icon.danger:hover { color: #c0392b; }
  section { display: flex; flex-direction: column; gap: 6px; }
  h3 { margin: 0; font-size: 14px; }
  label { font-size: 12px; color: var(--text-dim); }
  .row { display: flex; gap: 6px; align-items: center; }
  .row input { flex: 1; background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .row .key { flex: 1; min-height: 56px; resize: vertical; word-break: break-all; font-family: inherit; background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .hint { font-size: 11px; color: var(--text-dim); }
  .save { display: flex; gap: 6px; align-items: center; justify-content: center; background: var(--accent); color: #fff; padding: 8px; border-radius: 8px; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text); font-size: 13px; background: var(--bg-elev-2); padding: 8px 12px; border-radius: 8px; }
  .checkbox { display: flex; gap: 6px; align-items: center; color: var(--text); font-size: 13px; }
  .seg { display: flex; gap: 6px; }
  .seg button { flex: 1; background: var(--bg-elev-2); color: var(--text); padding: 8px; border-radius: 8px; }
  .seg button.active { background: var(--accent); color: #fff; }
  .actions { display: flex; gap: 8px; }
  .status { display: flex; align-items: center; gap: 6px; font-size: 12px; margin-top: 2px; }
  .status.ok { color: #2ecc71; }
  .status.bad { color: #e74c3c; }
  .spin { display: inline-flex; animation: spin 1s linear infinite; }
  @keyframes spin { from { transform: rotate(0); } to { transform: rotate(360deg); } }
</style>
