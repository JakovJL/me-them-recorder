<script>
  import { recordingSaves } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { t, msg } from '../lib/i18n.svelte.js';

  let busy = {};
  let errors = {};

  async function retry(job) {
    if (busy[job.stem] || job.state === 'saving') return;
    busy = { ...busy, [job.stem]: true };
    errors = { ...errors, [job.stem]: '' };
    try {
      const reply = await call('retry_recording_save', job.stem);
      if (!reply?.ok) errors = { ...errors, [job.stem]: reply?.error || job.error };
    } catch (error) {
      errors = { ...errors, [job.stem]: {
        key: 'error.unexpected', params: { message: error?.message || String(error) },
      } };
    } finally {
      busy = { ...busy, [job.stem]: false };
    }
  }
</script>

{#if $recordingSaves.length}
  <section class="recording-saves" aria-live="polite">
    {#each $recordingSaves as job (job.stem)}
      <div class="save-row" class:failed={job.state === 'error'}>
        <div class="save-copy">
          <span class="save-title" title={job.title || job.stem}>{job.title || job.stem}</span>
          <span class="hint" class:danger={job.state === 'error'}>
            {job.state === 'error' ? $msg(errors[job.stem] || job.error) : $t('status.savingWav')}
          </span>
        </div>
        {#if job.state === 'error'}
          <button class="btn btn-ghost btn-sm" type="button"
            disabled={busy[job.stem]} aria-busy={Boolean(busy[job.stem])}
            on:click={() => retry(job)}>{$t('interview.retrySave')}</button>
        {/if}
      </div>
    {/each}
  </section>
{/if}

<style>
  .recording-saves { display: grid; gap: 4px; margin: 4px 6px; min-width: 0; }
  .save-row {
    display: flex; align-items: center; gap: 8px; padding: 5px 8px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--bg-elev); min-width: 0;
  }
  .save-copy { display: grid; gap: 2px; min-width: 0; flex: 1; }
  .save-title { font-size: var(--font-size-caption); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hint { overflow-wrap: anywhere; }
  .save-row button { flex: 0 0 auto; }
</style>
