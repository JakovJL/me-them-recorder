<script>
  import { settingsOpen, settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { Eye, EyeOff, Trash2, X, Save, Check, Loader } from 'lucide-svelte';

  let groq = '';
  let hf = '';
  let openrouter = '';
  let groqReal = '';
  let hfReal = '';
  let openrouterReal = '';
  let showGroq = false;
  let showHf = false;
  let showOpenrouter = false;
  let saving = false;
  let groqStatus = null;
  let hfStatus = null;
  let openrouterStatus = null;
  let openrouterModel = 'openrouter/free';

  async function load() {
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    openrouterReal = (c && c.OPENROUTER_API_KEY) || '';
    groq = '';
    hf = '';
    openrouter = '';
    showGroq = false;
    showHf = false;
    showOpenrouter = false;
    openrouterModel = $settings.openrouter_model || 'openrouter/free';
  }
  $: if ($settingsOpen) load();

  function mask(v) {
    if (!v) return '';
    if (v.length <= 8) return `${v.slice(0, 2)}••••`;
    return `${v.slice(0, 4)}••••${v.slice(-4)}`;
  }

  function setStatus(payload) {
    groqStatus = (groq || groqReal) && payload?.groq ? payload.groq : null;
    hfStatus = (hf || hfReal) && payload?.hf ? payload.hf : null;
    openrouterStatus = (openrouter || openrouterReal) && payload?.openrouter
      ? payload.openrouter : null;
  }

  async function saveKeys() {
    if (saving) return;
    saving = true;
    groqStatus = hfStatus = openrouterStatus = null;
    const r = await call('save_credentials', groq, hf, openrouter);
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
    if (openrouter) openrouterReal = openrouter;
    const okAll = (!groqReal || r.groq.ok)
      && (!hfReal || r.hf.ok)
      && (!openrouterReal || r.openrouter.ok);
    showToast(okAll ? 'Ключи сохранены и проверены ✓' : 'Сохранено, но есть проблемы с ключами', okAll ? 'ok' : 'warn');
  }

  async function checkOnly() {
    if (saving) return;
    saving = true;
    const r = await call('verify_credentials', groq, hf, openrouter);
    saving = false;
    setStatus(r);
    showToast('Проверка завершена', 'info');
  }

  async function del(name) {
    const r = await call('delete_credential', name);
    if (r.ok) {
      if (name === 'GROQ_API_KEY') { groq = ''; groqReal = ''; groqStatus = null; }
      else if (name === 'HF_TOKEN') { hf = ''; hfReal = ''; hfStatus = null; }
      else { openrouter = ''; openrouterReal = ''; openrouterStatus = null; }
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
  function revealOpenrouter() {
    showOpenrouter = !showOpenrouter;
    if (showOpenrouter && !openrouter && openrouterReal) openrouter = openrouterReal;
  }

  async function saveOpenrouterModel() {
    const r = await call('set_openrouter_model', openrouterModel);
    if (!r.ok) {
      openrouterModel = $settings.openrouter_model || 'openrouter/free';
      showToast(r.error, 'error');
      return;
    }
    openrouterModel = r.model;
    settings.update((s) => ({ ...s, openrouter_model: r.model }));
  }

  async function setOpenrouterDataCollection(event) {
    const enabled = event.currentTarget.checked;
    if (enabled) {
      const confirmed = window.confirm(
        'Бесплатный провайдер сможет хранить отправленный транскрипт и использовать его для обучения моделей. Разрешить?'
      );
      if (!confirmed) {
        event.currentTarget.checked = false;
        return;
      }
    }
    const r = await call('set_openrouter_data_collection', enabled);
    if (!r.ok) {
      event.currentTarget.checked = !enabled;
      showToast(r.error, 'error');
      return;
    }
    settings.update((s) => ({
      ...s,
      openrouter_allow_data_collection: r.enabled,
    }));
    showToast(
      r.enabled
        ? 'Обработка данных бесплатными провайдерами разрешена'
        : 'Включён приватный режим OpenRouter',
      r.enabled ? 'warn' : 'ok',
    );
  }

  function setTheme(t) {
    settings.update((s) => ({ ...s, theme: t }));
    document.documentElement.setAttribute('data-theme', t);
    call('set_theme', t);
  }

  function setDeleteWav(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, delete_wav_after: checked }));
    call('set_delete_wav', checked);
  }

  function close() { settingsOpen.set(false); }
  function handleKeydown(event) {
    if (event.key === 'Escape') close();
  }
</script>

<svelte:window on:keydown={handleKeydown} />

{#if $settingsOpen}
  <div class="overlay">
    <button class="backdrop" on:click={close} aria-label="Закрыть настройки"></button>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <div class="head">
        <span id="settings-title">Настройки</span>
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

        <label for="openrouter">OpenRouter API key</label>
        <div class="row">
          {#if showOpenrouter}
            <textarea id="openrouter" class="key" bind:value={openrouter} placeholder="sk-or-v1-…"></textarea>
          {:else}
            <input id="openrouter" type="password" bind:value={openrouter} placeholder="sk-or-v1-…" />
          {/if}
          <button class="icon" on:click={revealOpenrouter} aria-label="Показать">
             {#if showOpenrouter}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
           </button>
           <button class="icon danger" on:click={() => del('OPENROUTER_API_KEY')} aria-label="Удалить"><Trash2 size={16} /></button>
         </div>
         {#if openrouterStatus || saving}
           <div class="status" class:ok={openrouterStatus?.ok} class:bad={openrouterStatus && !openrouterStatus.ok}>
             {#if saving}<span class="spin"><Loader size={14} /></span>{:else if openrouterStatus?.ok}<Check size={14} />{:else if openrouterStatus}<X size={14} />{/if}
             {saving ? 'проверка…' : openrouterStatus.message}
           </div>
         {:else if openrouterReal && !showOpenrouter}
           <div class="hint">Установлено: {mask(openrouterReal)}</div>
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
        <label for="openrouter-model">Бесплатная модель OpenRouter</label>
        <input
          id="openrouter-model"
          class="model-input"
          bind:value={openrouterModel}
          on:change={saveOpenrouterModel}
          placeholder="openrouter/free"
        />
        <div class="hint">Используйте openrouter/free или идентификатор модели с суффиксом :free.</div>
        <div class="privacy-box">
          <label class="checkbox privacy-consent">
            <input
              type="checkbox"
              checked={$settings.openrouter_allow_data_collection}
              on:change={setOpenrouterDataCollection}
            />
            Разрешить провайдерам бесплатных моделей хранить транскрипт и использовать его для обучения
          </label>
          <div class="hint">
            По умолчанию запрещено. Для бесплатных моделей может потребоваться это разрешение и настройка Free model training в аккаунте OpenRouter.
          </div>
          <button class="privacy-link" on:click={() => call('open_openrouter_privacy')}>
            Открыть Privacy Settings OpenRouter
          </button>
        </div>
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
    position: fixed; inset: 0;
    display: flex; align-items: center; justify-content: center; z-index: 100;
  }
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0; border: 0; border-radius: 0; background: rgba(0,0,0,0.5); }
  .modal {
    width: 440px; max-width: 92vw; background: var(--bg-elev);
    border: 1px solid var(--border); border-radius: 12px; padding: 18px;
    display: flex; flex-direction: column; gap: 14px; position: relative;
    max-height: 90vh; overflow-y: auto;
  }
  .head { display: flex; justify-content: space-between; align-items: center; font-weight: var(--font-weight-bold); font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .icon { background: transparent; color: var(--text-dim); padding: 4px; border-radius: 6px; }
  .icon:hover { background: var(--bg-elev-2); color: var(--text); }
  .icon.danger:hover { color: #c0392b; }
  section { display: flex; flex-direction: column; gap: 6px; }
  h3 { margin: 0; font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  label { font-size: var(--font-size-control); color: var(--text-dim); }
  .row { display: flex; gap: 6px; align-items: center; }
  .row input { flex: 1; background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .row .key { flex: 1; min-height: 56px; resize: vertical; word-break: break-all; font-family: inherit; background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .model-input { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .privacy-box { margin: 5px 0; padding: 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elev-2); }
  .privacy-consent { align-items: flex-start; line-height: 1.35; }
  .privacy-link { margin-top: 8px; padding: 7px 9px; color: var(--text); background: var(--bg-elev); border: 1px solid var(--border); border-radius: 7px; font-size: var(--font-size-control); }
  .hint { font-size: var(--font-size-caption); color: var(--text-dim); }
  .save { display: flex; gap: 6px; align-items: center; justify-content: center; background: var(--accent); color: #fff; padding: 8px; border-radius: 8px; }
  .check { display: flex; gap: 6px; align-items: center; color: var(--text); font-size: var(--font-size-body); background: var(--bg-elev-2); padding: 8px 12px; border-radius: 8px; }
  .checkbox { display: flex; gap: 6px; align-items: center; color: var(--text); font-size: var(--font-size-body); }
  .seg { display: flex; gap: 6px; }
  .seg button { flex: 1; background: var(--bg-elev-2); color: var(--text); padding: 8px; border-radius: 8px; }
  .seg button.active { background: var(--accent); color: #fff; }
  .actions { display: flex; gap: 8px; }
  .status { display: flex; align-items: center; gap: 6px; font-size: var(--font-size-control); margin-top: 2px; }
  .status.ok { color: var(--success-text); }
  .status.bad { color: var(--danger-text); }
  .spin { display: inline-flex; animation: spin 1s linear infinite; }
  @keyframes spin { from { transform: rotate(0); } to { transform: rotate(360deg); } }
</style>
