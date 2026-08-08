<script>
  import { AlertTriangle, Cloud, Cpu, Download, HardDrive, Loader, ShieldCheck } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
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

  function componentName(component) {
    return $t(component.name_key, { name: component.name || '' });
  }

  function stageLabel(stage) {
    return $t(`localSetup.stage.${stage || 'starting'}`);
  }
</script>

{#if $localSetupDialog.open}
  <Dialog
    title={$t(initial ? 'localSetup.titleInitial' : 'localSetup.titleRepeat')}
    subtitle={$t('localSetup.intro')}
    onClose={close}
    size="lg"
    zIndex={160}
    closeHidden={initial || running}
    backdropClickable={!(initial || running)}
    closeAriaLabel={$t('localSetup.close')}
    backdropAriaLabel={$t('localSetup.close')}
  >
    <svelte:fragment slot="icon"><Cpu size={22} /></svelte:fragment>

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

    <svelte:fragment slot="footer">
      {#if running}
        <button class="btn btn-ghost" on:click={cancel}>{$t('localSetup.cancel')}</button>
      {:else}
        <button class="btn btn-ghost" on:click={later}>
          {$t(initial ? 'localSetup.laterGroq' : ($settings.engine === 'groq' ? 'localSetup.stayGroq' : 'localSetup.stayCurrent'))}
        </button>
        <button class="btn btn-primary" on:click={download}>
          <Download size={16} />
          {$t(initial ? 'localSetup.downloadEnable' : 'localSetup.downloadSwitch', {
            size: formatBytes($localSetup.download_bytes, $t),
          })}
        </button>
      {/if}
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .components { display: grid; gap: 8px; margin-top: 18px; }
  .component { display: flex; align-items: center; gap: 10px; padding: 11px 12px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle); }
  .component-icon { display: grid; place-items: center; color: var(--accent-hover); }
  .component > div:last-child { flex: 1; display: flex; justify-content: space-between; gap: 12px; }
  .component span { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .totals { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
  .totals span { display: inline-flex; align-items: center; gap: 6px; padding: 5px 9px; border-radius: var(--radius-full); color: var(--text-dim); background: var(--surface-chip); font-size: var(--font-size-caption); }
  .privacy, .cloud, .warning { display: flex; align-items: flex-start; gap: 9px; margin-top: 9px; padding: 10px 12px; border-radius: var(--radius-md); font-size: var(--font-size-control); }
  .privacy { color: var(--success-text); background: color-mix(in srgb, var(--success-text) 10%, transparent); }
  .cloud { color: var(--text-dim); background: var(--bg-elev-2); }
  .warning { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; gap: 12px; }
  .track { height: 7px; margin: 7px 0 5px; overflow: hidden; border-radius: var(--radius-full); background: var(--bg-elev-2); }
  .fill { height: 100%; border-radius: inherit; background: var(--accent); transition: width .2s ease; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px; border: 1px solid var(--danger-border); border-radius: var(--radius-sm); color: var(--danger-text); }
</style>
