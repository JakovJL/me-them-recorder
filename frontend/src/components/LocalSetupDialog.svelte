<script>
  import { AlertTriangle, Cloud, Cpu, Download, HardDrive, Loader, ShieldCheck, X } from 'lucide-svelte';
  import { call, showToast } from '../lib/bridge.js';
  import {
    desiredSettingsSection,
    localSetup,
    localSetupDialog,
    settings,
    settingsOpen,
  } from '../lib/store.js';
  import { formatBytes } from '../lib/format.js';
  import { msg, t } from '../lib/i18n.svelte.js';

  $: job = $localSetup.job || { state: 'idle' };
  $: running = job.state === 'running';
  $: total = Number(job.total_bytes || 0);
  $: done = Number(job.done_bytes || 0);
  $: progress = total > 0 ? Math.min(100, Math.max(0, done / total * 100)) : 0;
  $: initial = $localSetupDialog.context === 'initial';

  function close() {
    if (!running && !initial) {
      localSetupDialog.update((dialog) => ({ ...dialog, open: false }));
    }
  }

  async function download() {
    const result = await call(
      'download_local_setup',
      $localSetupDialog.targetEngine,
      $localSetupDialog.targetMode,
    );
    if (result?.needs_hf_token) {
      localSetupDialog.update((dialog) => ({ ...dialog, open: false }));
      desiredSettingsSection.set('keys');
      settingsOpen.set(true);
      showToast(result.error, 'warn');
      return;
    }
    if (result?.ok === false) showToast(result.error, 'error');
  }

  async function later() {
    if (!initial) {
      localSetupDialog.update((dialog) => ({ ...dialog, open: false }));
      return;
    }
    const result = await call('defer_local_setup');
    if (result?.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    settings.update((current) => ({
      ...current,
      engine: 'groq',
      mode: 'call',
      model: current.groq_model || 'whisper-large-v3-turbo',
      model_values: ['whisper-large-v3-turbo', 'whisper-large-v3'],
    }));
    localSetupDialog.update((dialog) => ({ ...dialog, open: false }));
    if (result.needs_groq_key) {
      desiredSettingsSection.set('keys');
      settingsOpen.set(true);
      showToast($t('localSetup.groqKeyNeeded'), 'warn');
    }
  }

  async function cancel() {
    await call('cancel_local_setup');
  }

  function handleKeydown(event) {
    if (event.key === 'Escape') close();
  }

  function componentName(component) {
    return $t(component.name_key, { name: component.name || '' });
  }

  function stageLabel(stage) {
    return $t(`localSetup.stage.${stage || 'starting'}`);
  }
</script>

<svelte:window on:keydown={handleKeydown} />

{#if $localSetupDialog.open}
  <div class="overlay">
    {#if initial || running}
      <div class="backdrop" aria-hidden="true"></div>
    {:else}
      <button class="backdrop" on:click={close} aria-label={$t('localSetup.close')}></button>
    {/if}
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="local-setup-title">
      <header>
        <div class="icon"><Cpu size={22} /></div>
        <div>
          <h2 id="local-setup-title">
            {$t(initial ? 'localSetup.titleInitial' : 'localSetup.titleRepeat')}
          </h2>
          <p>{$t('localSetup.intro')}</p>
        </div>
        {#if !initial && !running}
          <button class="close" on:click={close} aria-label={$t('localSetup.close')}><X size={18} /></button>
        {/if}
      </header>

      <section class="components" aria-label={$t('localSetup.components')}>
        {#each $localSetup.components as component}
          <div class="component">
            <div class="component-icon">
              {#if component.id === 'runtime'}<Cpu size={18} />{:else}<HardDrive size={18} />{/if}
            </div>
            <div>
              <strong>{componentName(component)}</strong>
              <span>{formatBytes(component.download_bytes, $t)}</span>
            </div>
          </div>
        {/each}
      </section>

      <div class="totals">
        <span><Download size={16} /> {$t('localSetup.downloadTotal', { size: formatBytes($localSetup.download_bytes, $t) })}</span>
        <span><HardDrive size={16} /> {$t('localSetup.diskTotal', { size: formatBytes($localSetup.disk_bytes, $t) })}</span>
      </div>

      <div class="privacy" role="note">
        <ShieldCheck size={18} />
        <span>{$t('localSetup.localPrivacy')}</span>
      </div>
      <div class="cloud" role="note">
        <Cloud size={18} />
        <span>{$t('localSetup.groqDisclosure')}</span>
      </div>
      {#if $localSetup.components.some((component) => component.needs_hf_token)}
        <div class="warning" role="note">
          <AlertTriangle size={18} />
          <span>{$t('localSetup.hfTokenNeeded')}</span>
        </div>
      {/if}
      {#if ['room', 'online'].includes($localSetupDialog.targetMode)}
        <div class="warning" role="note">
          <AlertTriangle size={18} />
          <span>{$t('localSetup.roomNotice')}</span>
        </div>
      {/if}

      {#if running}
        <div class="download-progress">
          <div><span>{stageLabel(job.stage)}</span><strong>{Math.round(progress)}%</strong></div>
          <div class="track"><div class="fill" style={`width:${progress}%`}></div></div>
          {#if total > 0}<small>{formatBytes(done, $t)} / {formatBytes(total, $t)}</small>{/if}
        </div>
      {/if}

      {#if job.error}
        <div class="error">{$msg(job.error)}</div>
      {/if}

      <footer>
        {#if running}
          <button class="secondary" on:click={cancel}>{$t('localSetup.cancel')}</button>
        {:else}
          <button class="secondary" on:click={later}>
            {$t(initial ? 'localSetup.laterGroq' : ($settings.engine === 'groq' ? 'localSetup.stayGroq' : 'localSetup.stayCurrent'))}
          </button>
          <button class="primary" on:click={download}>
            <Download size={16} />
            {$t(initial ? 'localSetup.downloadEnable' : 'localSetup.downloadSwitch', {
              size: formatBytes($localSetup.download_bytes, $t),
            })}
          </button>
        {/if}
      </footer>
    </div>
  </div>
{/if}

<style>
  .overlay { position: fixed; inset: 0; z-index: 160; display: grid; place-items: center; }
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 0; background: rgba(0,0,0,.66); }
  .modal { position: relative; width: min(610px, calc(100vw - 40px)); max-height: calc(100vh - 48px); overflow: auto; padding: 22px; border: 1px solid var(--border); border-radius: 16px; background: var(--bg-elev); box-shadow: var(--shadow); }
  header { display: flex; align-items: flex-start; gap: 12px; }
  header .icon { display: grid; place-items: center; width: 42px; height: 42px; flex: 0 0 42px; border-radius: 12px; color: var(--accent-hover); background: color-mix(in srgb, var(--accent) 15%, transparent); }
  h2 { margin: 0; color: var(--text); font-size: var(--font-size-heading); }
  header p { margin: 4px 0 0; color: var(--text-dim); }
  .close { margin-left: auto; padding: 6px; color: var(--text-dim); background: transparent; }
  .components { display: grid; gap: 8px; margin-top: 18px; }
  .component { display: flex; align-items: center; gap: 10px; padding: 11px 12px; border: 1px solid var(--border); border-radius: 11px; background: var(--surface-subtle); }
  .component-icon { display: grid; place-items: center; color: var(--accent-hover); }
  .component > div:last-child { flex: 1; display: flex; justify-content: space-between; gap: 12px; }
  .component span { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .totals { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
  .totals span { display: inline-flex; align-items: center; gap: 6px; padding: 5px 9px; border-radius: 999px; color: var(--text-dim); background: var(--surface-chip); font-size: var(--font-size-caption); }
  .privacy, .cloud, .warning { display: flex; align-items: flex-start; gap: 9px; margin-top: 9px; padding: 10px 12px; border-radius: 10px; font-size: var(--font-size-control); }
  .privacy { color: var(--success-text); background: color-mix(in srgb, var(--success-text) 10%, transparent); }
  .cloud { color: var(--text-dim); background: var(--bg-elev-2); }
  .warning { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; gap: 12px; }
  .track { height: 7px; margin: 7px 0 5px; overflow: hidden; border-radius: 999px; background: var(--bg-elev-2); }
  .fill { height: 100%; border-radius: inherit; background: var(--accent); transition: width .2s ease; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px; border: 1px solid var(--danger-border); border-radius: 9px; color: var(--danger-text); }
  footer { display: flex; justify-content: flex-end; gap: 9px; margin-top: 18px; }
  footer button { display: inline-flex; align-items: center; gap: 7px; padding: 9px 14px; }
  .secondary { color: var(--text); background: var(--bg-elev-2); }
  .primary { color: #fff; background: var(--accent-active); }
  @media (max-width: 640px) {
    .modal { width: calc(100vw - 24px); padding: 18px; }
    footer { flex-direction: column-reverse; }
    footer button { justify-content: center; }
  }
</style>
