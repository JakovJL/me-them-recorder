<script>
  // One model as one table row: state dot, name with its quant and language
  // tags, size, speed and accuracy meters, and a single action. The row
  // carries no engine logic — the section maps `select` to the shared
  // selection flow (confirm → set_engine → download), `download` to a direct
  // download for inventory-only rows (pyannote), and `delete` to the
  // confirm-and-delete path. Progress, failures and the pyannote access gate
  // ride a full-width sub-line under the row.
  import { createEventDispatcher } from 'svelte';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { languageSummary } from '../lib/models-view.js';
  import { Trash2 } from 'lucide-svelte';

  // { id, short, downloaded, downloading, sizeBytes, downloadBytes,
  //   languages, speed, accuracy, gated }
  export let entry = null;
  export let name = '';
  // What this model is for; the name's tooltip.
  export let description = '';
  export let active = false;
  export let recommended = false;
  // pyannote rows are inventory only: no Use, download goes through `download`.
  export let selectable = true;
  export let locked = false;
  // Whisper/pyannote rows retry their last failed download from the row.
  export let retryable = false;
  // { percent, text } while running or { errorText } after a failure.
  export let progress = null;

  const dispatch = createEventDispatcher();
  const STEPS = [1, 2, 3];

  $: languages = languageSummary(entry?.languages);
  $: sizeBytes = entry?.sizeBytes || entry?.downloadBytes || 0;
  $: busy = locked || Boolean(entry?.downloading) || Boolean(progress && !progress.errorText);
  $: showDelete = Boolean(entry?.downloaded) && !(progress && !progress.errorText);

  function primary() {
    if (busy || !entry) return;
    if (selectable) dispatch('select', entry.id);
    else dispatch('download', entry.id);
  }

  function remove() {
    if (locked || !entry?.downloaded) return;
    dispatch('delete', entry);
  }
</script>

<div
  class="model-row"
  class:active
  class:downloaded={entry?.downloaded}
  role="row"
  aria-label={entry?.short ? `${name} ${entry.short}` : name}
>
  <span class="row-state" aria-hidden="true"></span>
  <span class="row-name" role="cell">
    <span class="name" title={description ? `${name} — ${description}` : name}>{name}</span>
    {#if entry?.short}<span class="tag tag-quant">{entry.short}</span>{/if}
    <!-- Only a single-language model is tagged (EN, RU): that is the limit
         worth seeing before a download; multilingual is the default. -->
    {#if languages && languages !== 'multilingual'}
      <span class="tag">{languages}</span>
    {/if}
    {#if recommended}<span class="tag tag-ok">{$t('settings.modelsRecommended')}</span>{/if}
  </span>
  <span class="row-size" class:on-disk={entry?.downloaded} role="cell"
    title={entry?.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}
  >{formatBytes(sizeBytes, $t, $locale)}</span>
  <span class="row-meter" role="cell" aria-label={entry?.speed ? `${$t('settings.localModelsMeterSpeed')} ${entry.speed}/3` : undefined}>
    {#if entry?.speed}{#each STEPS as step}<i class:filled={step <= entry.speed}></i>{/each}{/if}
  </span>
  <span class="row-meter" role="cell" aria-label={entry?.accuracy ? `${$t('settings.localModelsMeterAccuracy')} ${entry.accuracy}/3` : undefined}>
    {#if entry?.accuracy}{#each STEPS as step}<i class:filled={step <= entry.accuracy}></i>{/each}{/if}
  </span>
  <span class="row-action" class:has-delete={showDelete} role="cell">
    <span class="row-primary">
      {#if progress && !progress.errorText}
        <button class="btn-link" on:click={() => dispatch('cancel')}>{$t('settings.localModelsCancel')}</button>
      {:else if active}
        <span class="active-pill">{$t('settings.modelsActive')}</span>
      {:else if !entry?.downloaded}
        <button class="btn btn-ghost row-btn" on:click={primary} disabled={busy || entry?.gated}
          title={`${$t('settings.localModelsDownload')} · ${formatBytes(entry?.downloadBytes || sizeBytes, $t, $locale)}`}
        >{$t('settings.localModelsDownload')}</button>
      {:else if selectable}
        <button class="btn btn-ghost row-btn" on:click={primary} disabled={busy} title={$t('settings.modelsUse')}>{$t('settings.modelsPick')}</button>
      {/if}
    </span>
    {#if showDelete}
      <span class="row-delete-slot">
        <!-- The same delete gesture on every row; the backend stays the source
             of truth and refuses a protected model with a message. -->
        <button
          class="row-delete"
          on:click={remove}
          disabled={locked}
          aria-label={$t('settings.localModelsDelete')}
          title={$t('settings.localModelsDelete')}
        ><Trash2 size={14} aria-hidden="true" /></button>
      </span>
    {/if}
  </span>

  {#if progress?.errorText}
    <div class="row-sub row-notice notice warn">
      <strong>{progress.errorText}</strong>
      {#if retryable}
        <button class="btn-link" on:click={() => dispatch('retry', entry.id)}>{$t('settings.localModelsRetry')}</button>
      {/if}
    </div>
  {:else if progress}
    <div class="row-sub row-progress">
      <div class="progress progress-sm grow"><span class="progress-fill" style="width: {progress.percent ?? 0}%"></span></div>
      <span class="hint">{progress.text}</span>
      <span class="row-pct">{progress.percent ?? 0}%</span>
    </div>
  {:else if entry?.gated}
    <div class="row-sub row-notice notice warn">
      <strong>{$t('settings.localModelsHfGate')}</strong>
      <button class="btn-link" on:click={() => dispatch('gate')}>{$t('settings.localModelsHfGateAction')}</button>
    </div>
  {/if}
</div>

<style>
  .model-row {
    display: grid;
    grid-template-columns: var(--model-cols);
    align-items: center;
    column-gap: 8px;
    min-height: 40px;
    padding: 5px 12px;
    font-size: var(--font-size-caption);
  }
  .model-row + :global(.model-row) {
    border-top: 1px solid color-mix(in srgb, var(--border) 65%, transparent);
  }
  .model-row:hover { background: var(--surface-subtle); }
  .model-row.active { background: rgba(var(--accent-rgb), 0.08); }
  /* State dot: dashed ring = not downloaded, solid ring = on disk, filled
     amber = the model the app uses right now. */
  .row-state {
    width: 10px; height: 10px; border-radius: 50%;
    border: 1.5px dashed var(--border);
  }
  .model-row.downloaded .row-state { border-style: solid; border-color: var(--text-dim); }
  .model-row.active .row-state {
    border-color: var(--accent); background: var(--accent);
    box-shadow: 0 0 6px rgba(var(--accent-rgb), 0.45);
  }
  .row-name { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .name {
    font-size: var(--font-size-body); font-weight: var(--font-weight-medium);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;
  }
  .model-row:not(.downloaded) .name { color: var(--text-dim); }
  .tag {
    flex: none;
    padding: 1px 6px; border-radius: var(--radius-xs, 4px);
    background: var(--surface-chip); color: var(--text-dim);
    font-family: var(--font-mono); font-size: var(--font-size-micro);
    white-space: nowrap;
  }
  .tag-quant { color: var(--text); }
  .tag-ok { color: var(--success-text); background: color-mix(in srgb, var(--success-text) 14%, transparent); }
  .row-size {
    text-align: right; font-family: var(--font-mono); font-size: var(--font-size-micro);
    color: var(--text-dim); font-variant-numeric: tabular-nums; white-space: nowrap;
  }
  .row-size.on-disk { color: var(--text); }
  .row-meter { display: flex; justify-content: center; gap: 4px; }
  .row-meter i { width: 6px; height: 6px; border-radius: 50%; background: var(--border); }
  .row-meter i.filled { background: var(--accent); }
  .row-action {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-items: center;
    gap: 4px;
    min-width: 0;
  }
  /* The trash owns a fixed track left of the action: a finished download
     inserts the icon without moving the Use/Download button. */
  .row-action.has-delete { grid-template-columns: 26px minmax(0, 1fr); }
  .row-primary {
    grid-column: 1; grid-row: 1;
    display: flex; align-items: center; justify-content: flex-end;
    min-width: 0;
  }
  .row-action.has-delete .row-primary { grid-column: 2; }
  .row-delete-slot {
    grid-column: 1; grid-row: 1;
    display: flex; align-items: center; justify-content: center;
    width: 26px; height: 26px;
  }
  .row-btn {
    display: block; min-width: 0; max-width: 100%; min-height: 28px; padding: 0 10px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: var(--font-size-caption);
  }
  .active-pill {
    padding: 2px 8px; border-radius: var(--radius-full);
    background: color-mix(in srgb, var(--success-text) 16%, transparent);
    color: var(--success-text);
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
    white-space: nowrap;
  }
  .row-delete {
    display: inline-flex; align-items: center; justify-content: center;
    width: 26px; height: 26px; padding: 0; flex: none;
    border: 1px solid transparent; border-radius: var(--radius-sm);
    background: none; color: var(--text-dim);
    cursor: pointer; opacity: 0.45;
    transition: opacity var(--dur-fast) ease, color var(--dur-fast) ease, border-color var(--dur-fast) ease;
  }
  .model-row:hover .row-delete, .row-delete:focus-visible { opacity: 1; }
  .row-delete:hover:not(:disabled) { color: var(--danger-text); border-color: var(--danger-border); }
  .row-delete:disabled { cursor: default; opacity: 0.3; }
  .row-sub { grid-column: 1 / -1; margin: 4px 0 2px; }
  .row-progress {
    display: flex; align-items: center; gap: 10px;
    font-variant-numeric: tabular-nums;
  }
  .row-progress .grow { flex: 1; min-width: 0; }
  .row-pct { flex: none; min-width: 4ch; text-align: right; font-family: var(--font-mono); font-size: var(--font-size-caption); color: var(--accent-ink); }
  .row-notice {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 7px 10px; font-size: var(--font-size-caption); line-height: 1.4;
  }
</style>
