<script>
  // "This needs a key" said where the key is needed, before the click that
  // would fail: an empty Summary or Questions view, a provider without a key.
  // Pasting the key here saves it like Settings → API keys does; a custom
  // server has no single key, so it gets a link to its settings instead.
  import { KeyRound } from 'lucide-svelte';
  import { call } from '../lib/bridge.js';
  import { credentialArgs, PROVIDER_NAMES } from '../lib/readiness.js';
  import { keyPresence, openSettingsAt } from '../lib/store.js';
  import { msg, t } from '../lib/i18n.svelte.js';

  export let provider = 'openrouter';
  // What the key is for, already translated ("for a summary").
  export let purpose = '';

  let key = '';
  let busy = false;
  let error = null;

  $: name = PROVIDER_NAMES[provider] || provider;
  $: custom = !credentialArgs(provider, 'x');

  async function save() {
    if (busy || !key.trim()) return;
    busy = true;
    error = null;
    try {
      const result = await call('save_credentials', ...credentialArgs(provider, key));
      if (!result || result.ok === false) {
        error = result?.error || { key: 'error.unexpected' };
        return;
      }
      if (result[provider] && result[provider].ok === false) {
        error = result[provider].message || { key: 'error.unexpected' };
        return;
      }
      keyPresence.update((keys) => ({ ...keys, [provider]: true }));
      key = '';
    } finally {
      busy = false;
    }
  }
</script>

<div class="key-prompt">
  {#if custom}
    <p class="lead">{$t('keys.customNeeded')}</p>
    <button type="button" class="btn btn-primary" on:click={() => openSettingsAt('ai')}>{$t('keys.openAiSettings')}</button>
  {:else}
    <p class="lead">{$t('keys.needed', { provider: name })}{purpose ? ` ${purpose}` : ''}</p>
    <form class="row" on:submit|preventDefault={save}>
      <input
        class="input"
        type="password"
        autocomplete="off"
        spellcheck="false"
        bind:value={key}
        placeholder={$t('keys.placeholder', { provider: name })}
        aria-label={$t('keys.placeholder', { provider: name })}
        disabled={busy}
      />
      <button type="submit" class="btn btn-primary" disabled={busy || !key.trim()}>
        <KeyRound size={15} aria-hidden="true" />{busy ? $t('readiness.saving') : $t('readiness.saveKey')}
      </button>
    </form>
    {#if error}<p class="error" role="alert">{$msg(error, 'error.unexpected')}</p>{/if}
    <p class="hint">{$t('keys.storedLocally')}</p>
    <button type="button" class="link" on:click={() => openSettingsAt('ai')}>{$t('keys.otherProvider')}</button>
  {/if}
</div>

<style>
  .key-prompt {
    width: min(420px, 100%);
    margin-top: 14px;
    display: grid;
    gap: 8px;
    justify-items: center;
    text-align: center;
  }
  .lead { margin: 0; color: var(--text); font-size: var(--font-size-control); }
  .row { display: flex; gap: 8px; width: 100%; }
  .row input { flex: 1; min-width: 0; }
  .row .btn { display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; padding: 0 12px; }
  .hint { margin: 0; color: var(--text-dim); font-size: var(--font-size-caption); }
  .error { margin: 0; color: var(--danger-text); font-size: var(--font-size-caption); }
  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    text-decoration: underline;
    text-underline-offset: 2px;
    cursor: pointer;
  }
</style>
