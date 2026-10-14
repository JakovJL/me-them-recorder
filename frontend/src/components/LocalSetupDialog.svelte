<script>
  import Dialog from './Dialog.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import { progressPercent } from '../lib/feedback.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    desiredSettingsSection,
    localSetup,
    localSetupDialog,
    settings,
    settingsOpen,
  } from '../lib/store.js';
  import { formatBytes } from '../lib/format.js';
  import { locale, msg, t } from '../lib/i18n.svelte.js';

  $: job = $localSetup.job || { state: 'idle' };
  $: running = job.state === 'running';
  $: total = Number(job.total_bytes || 0);
  $: done = Number(job.done_bytes || 0);
  $: progress = progressPercent(done, total);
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
    closeDisabled={initial || running}
    backdropClickable={!(initial || running)}
    closeAriaLabel={$t('localSetup.close')}
    backdropAriaLabel={$t('localSetup.close')}
  >
      <section class="components" aria-label={$t('localSetup.components')}>
        {#each $localSetup.components as component}
          <div class="component panel">
            <strong>{componentName(component)}</strong>
            <span>{formatBytes(component.download_bytes, $t, $locale)}</span>
          </div>
        {/each}
      </section>

      <div class="totals">
        <span>{$t('localSetup.downloadTotal', { size: formatBytes($localSetup.download_bytes, $t, $locale) })}</span>
        <span>{$t('localSetup.diskTotal', { size: formatBytes($localSetup.disk_bytes, $t, $locale) })}</span>
      </div>

      <div class="privacy notice success" role="note">{$t('localSetup.localPrivacy')}</div>
      <div class="cloud notice" role="note">{$t('localSetup.groqDisclosure')}</div>
      {#if $localSetup.components.some((component) => component.needs_hf_token)}
        <div class="warning notice warn" role="note">{$t('localSetup.hfTokenNeeded')}</div>
      {/if}
      {#if ['room', 'online'].includes($localSetupDialog.targetMode)}
        <div class="warning notice warn" role="note">{$t('localSetup.roomNotice')}</div>
      {/if}

      {#if running}
        <div class="download-progress">
          <div><span>{stageLabel(job.stage)}</span>{#if progress !== null}<strong>{Math.round(progress)}%</strong>{/if}</div>
          <div class="track"><ProgressBar label={stageLabel(job.stage)} {done} {total} large /></div>
          {#if total > 0}<small>{formatBytes(done, $t, $locale)} / {formatBytes(total, $t, $locale)}</small>{/if}
        </div>
      {/if}

      {#if job.error}
        <div class="error notice danger"><strong>{$t('feedback.error')}</strong><span>{$msg(job.error)}</span></div>
      {/if}

    <svelte:fragment slot="footer">
      {#if running}
        <button class="btn btn-ghost" on:click={cancel}>{$t('localSetup.cancel')}</button>
      {:else}
        <button class="btn btn-ghost" on:click={later}>
          {$t(initial ? 'localSetup.laterGroq' : ($settings.engine === 'groq' ? 'localSetup.stayGroq' : 'localSetup.stayCurrent'))}
        </button>
        <button class="btn btn-primary" on:click={download}>
          {$t(initial ? 'localSetup.downloadEnable' : 'localSetup.downloadSwitch', {
            size: formatBytes($localSetup.download_bytes, $t, $locale),
          })}
        </button>
      {/if}
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .components { display: grid; gap: 8px; margin-top: 16px; }
  .component { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; padding: 11px 12px; }
  .component span { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .totals { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 10px 2px 2px; color: var(--text-dim); font-size: var(--font-size-control); }
  .privacy, .cloud, .warning { margin-top: 9px; padding: 9px 12px; font-size: var(--font-size-control); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; gap: 12px; }
  .download-progress strong { flex-shrink: 0; font-variant-numeric: tabular-nums; }
  .track { margin: 7px 0 5px; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; overflow-wrap: anywhere; user-select: text; }
</style>
