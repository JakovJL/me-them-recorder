<script>
  // The one row under the record disc that says what the next Start still
  // needs and offers the single action that provides it. No steps and no
  // wizard: the recommended download carries its size on the button (the
  // press is the consent), the cloud path and the full model list stay one
  // click away. Disappears once Start can record.
  import { createEventDispatcher, tick } from 'svelte';
  import { ArrowDownToLine, Cloud, KeyRound } from 'lucide-svelte';
  import { formatBytes } from '../lib/format.js';
  import { locale, msg, t } from '../lib/i18n.svelte.js';
  import { cancelSetup, installTarget, saveGroqKey } from '../lib/setup-path.js';
  import { call } from '../lib/bridge.js';
  import { openSettingsAt, settings } from '../lib/store.js';

  // recordReadiness() output: needs_download | downloading | needs_key | blocked.
  export let readiness = { state: 'unknown' };
  // Bumped by the host when a refused Start should draw the eye here.
  export let attention = 0;
  // A few seconds of "ready" after the missing piece arrived this session.
  export let justReady = false;

  const dispatch = createEventDispatcher();
  let primary;
  let keyInput;
  let groqOpen = false;
  let groqKey = '';
  let groqBusy = false;
  let groqError = null;
  let busy = false;
  let pulse = false;
  let lastAttention = attention;

  $: kind = readiness?.state || 'unknown';
  $: showGroqForm = kind === 'needs_key' || (groqOpen && kind === 'needs_download');
  $: size = (bytes) => formatBytes(bytes || 0, $t, $locale);
  $: targetName = (readiness?.target || readiness?.fallback)?.engine === 'nemotron' ? 'Nemotron 0.6B' : 'Whisper small';
  $: parts = (readiness?.components || [])
    .map((item) => `${$t(item.name_key, { name: item.name || '' })} ${size(item.download_bytes)}`)
    .join(' + ');

  $: if (attention !== lastAttention) {
    lastAttention = attention;
    flagAttention();
  }

  async function flagAttention() {
    pulse = false;
    await tick();
    pulse = true;
    setTimeout(() => { pulse = false; }, 900);
    (showGroqForm ? keyInput : primary)?.focus();
  }

  async function download() {
    if (busy) return;
    busy = true;
    try {
      await installTarget(readiness.target);
    } finally {
      busy = false;
    }
  }

  async function submitKey() {
    if (groqBusy || !groqKey.trim()) return;
    groqBusy = true;
    groqError = null;
    const result = await saveGroqKey(groqKey);
    groqBusy = false;
    if (!result.ok) {
      groqError = result.error || { key: 'error.unexpected' };
      return;
    }
    groqKey = '';
    groqOpen = false;
  }

  function openGroq() {
    groqOpen = true;
    groqError = null;
    tick().then(() => keyInput?.focus());
  }

  async function switchToCall() {
    const result = await call('set_mode', 'call');
    if (result && result.ok !== false) settings.update((s) => ({ ...s, mode: 'call' }));
    dispatch('changed');
  }
</script>

{#if justReady && kind === 'ready'}
  <p class="readiness ready" role="status">{$t('readiness.readyNow')}</p>
{:else if kind === 'needs_download' || kind === 'downloading' || kind === 'needs_key' || kind === 'blocked'}
  <section class="readiness" class:pulse aria-live="polite">
    {#if kind === 'downloading'}
      <div class="head">
        <strong>
          {readiness.pct === null || readiness.pct === undefined
            ? $t('readiness.downloadingPlain', { name: targetName })
            : $t('readiness.downloading', { name: targetName, pct: readiness.pct })}
        </strong>
        <button type="button" class="link" on:click={() => cancelSetup(readiness.source)}>{$t('readiness.cancel')}</button>
      </div>
      <p class="line">{$t('readiness.downloadingHint')}</p>
    {:else if kind === 'blocked'}
      <div class="head"><strong>{$t('readiness.roomBlocked')}</strong></div>
      <div class="actions">
        <button type="button" class="btn btn-primary" bind:this={primary} on:click={switchToCall}>{$t('readiness.switchToCall')}</button>
      </div>
    {:else if showGroqForm}
      <div class="head">
        <strong>{$t(kind === 'needs_key' ? 'readiness.needKeyTitle' : 'readiness.groqTitle')}</strong>
      </div>
      <p class="line">{$t('readiness.groqNote')}</p>
      <form class="key-row" on:submit|preventDefault={submitKey}>
        <input
          class="input"
          type="password"
          autocomplete="off"
          spellcheck="false"
          bind:this={keyInput}
          bind:value={groqKey}
          placeholder={$t('readiness.keyPlaceholder')}
          aria-label={$t('readiness.keyPlaceholder')}
          disabled={groqBusy}
        />
        <button type="submit" class="btn btn-primary" disabled={groqBusy || !groqKey.trim()}>
          <KeyRound size={15} aria-hidden="true" />
          {groqBusy ? $t('readiness.saving') : $t('readiness.saveKey')}
        </button>
      </form>
      {#if groqError}<p class="error" role="alert">{$msg(groqError, 'error.unexpected')}</p>{/if}
      {#if kind === 'needs_download'}
        <div class="links">
          <button type="button" class="link" on:click={() => { groqOpen = false; }}>{$t('readiness.backToLocal')}</button>
        </div>
      {:else if readiness.fallback}
        <div class="links">
          <button type="button" class="link" on:click={() => openSettingsAt('models')}>{$t('readiness.otherOptions')}</button>
        </div>
      {/if}
    {:else}
      <div class="head"><strong>{$t('readiness.needModelTitle')}</strong></div>
      <p class="line">{$t(readiness.kind === 'nemotron' ? 'readiness.nemotronLine' : 'readiness.whisperLine')}</p>
      {#if parts}
        <p class="sizes">{$t('readiness.sizes', { parts, disk: size(readiness.diskBytes) })}</p>
      {/if}
      {#if readiness.error}
        <p class="error" role="alert">{$t('readiness.failed')} {$msg(readiness.error, 'error.unexpected')}</p>
      {/if}
      <div class="actions">
        <button type="button" class="btn btn-primary" bind:this={primary} disabled={busy} on:click={download}>
          <ArrowDownToLine size={15} aria-hidden="true" />
          {$t('readiness.download', { size: size(readiness.bytes) })}
        </button>
        <button type="button" class="link" on:click={openGroq}>
          <Cloud size={14} aria-hidden="true" />{$t('readiness.useGroq')}
        </button>
        <button type="button" class="link" on:click={() => openSettingsAt('models')}>{$t('readiness.otherOptions')}</button>
      </div>
    {/if}
  </section>
{/if}

<style>
  .readiness {
    box-sizing: border-box;
    width: min(460px, calc(100% - 32px));
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--bg-elev);
    color: var(--text);
    font-size: var(--font-size-control);
    display: grid;
    gap: 6px;
    text-align: left;
    user-select: text;
  }
  .readiness.pulse { animation: readiness-pulse 0.9s ease; }
  @keyframes readiness-pulse {
    0%, 100% { border-color: var(--border); box-shadow: none; }
    35% { border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent); }
  }
  @media (prefers-reduced-motion: reduce) { .readiness.pulse { animation: none; border-color: var(--accent); } }
  p.readiness.ready {
    margin: 0;
    width: auto;
    padding: 6px 12px;
    border-color: color-mix(in srgb, var(--success-text) 40%, transparent);
    color: var(--success-text);
    text-align: center;
  }
  .head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
  .head strong { font-weight: var(--font-weight-semibold); line-height: var(--line-height-tight); }
  .line, .sizes, .error { margin: 0; line-height: 1.45; }
  .line { color: var(--text-dim); }
  .sizes {
    color: var(--text-dim);
    font-size: var(--font-size-caption);
    font-variant-numeric: tabular-nums;
  }
  .error { color: var(--danger-text); font-size: var(--font-size-caption); }
  .actions, .links { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; margin-top: 4px; }
  .actions .btn { display: inline-flex; align-items: center; gap: 7px; padding: 8px 14px; }
  .link {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    text-decoration: underline;
    text-underline-offset: 2px;
    cursor: pointer;
  }
  .link:hover { filter: brightness(1.15); }
  .key-row { display: flex; gap: 8px; margin-top: 2px; }
  .key-row input { flex: 1; min-width: 0; }
  .key-row .btn { display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; padding: 0 12px; }
</style>
