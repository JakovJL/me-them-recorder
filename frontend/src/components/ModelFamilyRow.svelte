<script>
  // One inventory row: a model family (one name, several quantizations) with
  // its badges, size, meters, and quant chips. Choosing a chip means using it
  // — the section maps `select` to the shared selection flow, which confirms
  // and downloads an undownloaded quant. Single-model rows (Whisper, pyannote)
  // carry one chip-less quant and render Use/Download buttons instead. The
  // row itself carries no engine logic, and it always renders (the tab is
  // never gated by the live toggle).
  import { createEventDispatcher } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { languageSummary } from '../lib/models-view.js';
  import { ArrowDownToLine, Sparkles, Trash2 } from 'lucide-svelte';

  export let family = null;
  export let activeQuantId = '';
  export let recommended = false;
  export let liveOnly = false;
  export let offlineFinal = false;
  export let locked = false;
  // Whisper's active model cannot be deleted (recordings depend on it).
  export let protectActive = false;
  // The id the backend still treats as the active Whisper size — protected
  // from deletion even when another engine (Groq, Nemotron, native) is
  // selected and no row carries the Active badge. The backend refuses the
  // delete either way; this keeps the UI guard honest.
  export let protectedQuantId = '';
  // pyannote rows are inventory only: no Use, download goes through `download`.
  export let selectable = true;
  // Whisper/pyannote rows retry their last failed download from the row.
  export let retryable = false;
  // The quant `recommendQuant` graded as the best fit for the detected GPU's
  // VRAM (empty when grading is impossible or the pick is already active).
  export let recommendedQuantId = '';
  // Live progress for this row: { text } while running or { errorText } after
  // a failure; null when nothing here is downloading.
  export let progress = null;
  // The row's one-line description (what this model is for); shown as the
  // name's tooltip — spec decision 8 keeps rows single-line.
  export let description = '';

  const dispatch = createEventDispatcher();

  $: quants = family?.quants || [];
  $: activeQuant = quants.find((quant) => quant.id === activeQuantId) || null;
  $: defaultQuant = quants.find((quant) => quant.downloaded) || quants[0] || null;
  $: shownQuant = activeQuant || defaultQuant;
  $: badgeLanguages = languageSummary(shownQuant?.languages);
  $: isActive = Boolean(activeQuant);
  $: protectedShown = Boolean(shownQuant && shownQuant.id === protectedQuantId);
  $: recommendedQuant = quants.find((quant) => quant.id === recommendedQuantId) || null;
  $: recommendedShort = recommendedQuant?.short || '';
  // Chip-less rows (Whisper, pyannote) show buttons instead of quant chips.
  $: showQuantRow = quants.length > 1 || Boolean(quants[0]?.short);

  function select(quant) {
    if (locked || quant.downloading) return;
    dispatch('select', quant.id);
  }

  function primary() {
    if (!shownQuant || locked || shownQuant.downloading) return;
    if (shownQuant.downloaded) dispatch('select', shownQuant.id);
    else if (selectable) dispatch('select', shownQuant.id);
    else dispatch('download', shownQuant.id);
  }

  function remove() {
    if (locked || !shownQuant?.downloaded) return;
    dispatch('delete', shownQuant);
  }

  function sizeOf(quant) {
    return quant?.sizeBytes || quant?.downloadBytes || 0;
  }
</script>

<div class="model-card panel" class:active={isActive} role="group" aria-label={$t('settings.modelsRowsAria', { name: family?.label || '' })}>
  <div class="model-line">
    <span class="model-name-wrap">
      <span class="model-name" title={description || undefined}>{family?.label || ''}</span>
      {#if isActive}
        <span class="eyebrow model-active"><i class="lamp accent"></i>{$t('settings.modelsActive')}</span>
      {/if}
      {#if recommended}
        <span class="eyebrow model-recommended">{$t('settings.modelsRecommended')}</span>
      {/if}
      {#if liveOnly}
        <span class="eyebrow model-scope">{$t('settings.modelsLiveOnly')}</span>
      {/if}
      {#if offlineFinal}
        <span class="eyebrow model-scope">{$t('settings.modelsOfflineFinal')}</span>
      {/if}
      {#if badgeLanguages === 'multilingual'}
        <span class="eyebrow model-lang">{$t('settings.modelsMultilingual')}</span>
      {:else if badgeLanguages}
        <span class="eyebrow model-lang">{badgeLanguages}</span>
      {/if}
    </span>
    {#if shownQuant}
      <span class="model-size">
        {formatBytes(sizeOf(shownQuant), $t)}
        <small>{shownQuant.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
      </span>
    {/if}
  </div>

  {#if shownQuant && (shownQuant.speed != null || shownQuant.accuracy != null)}
    <div class="eyebrow model-meters">
      {#if shownQuant.speed != null}
        <span>{$t('settings.localModelsMeterSpeed')}<span class="dots">{#each [1, 2, 3] as step}<i class:filled={step <= shownQuant.speed}></i>{/each}</span></span>
      {/if}
      {#if shownQuant.accuracy != null}
        <span>{$t('settings.localModelsMeterAccuracy')}<span class="dots">{#each [1, 2, 3] as step}<i class:filled={step <= shownQuant.accuracy}></i>{/each}</span></span>
      {/if}
    </div>
  {/if}

  {#if showQuantRow}
    <div class="quant-row" role="group" aria-label={$t('settings.modelsQuantLabel')}>
      {#each quants as quant (quant.id)}
      <button
        class="quant-chip"
        class:active={quant.id === activeQuantId}
        class:downloaded={quant.downloaded}
        class:fits={quant.id === recommendedQuantId}
        disabled={locked || quant.downloading}
        title={quant.downloaded
          ? (quant.id === recommendedQuantId
            ? `${$t('settings.modelsUse')} · ${$t('settings.modelsQuantFitsVram')}`
            : $t('settings.modelsUse'))
          : (quant.id === recommendedQuantId
            ? `${$t('settings.localModelsDownload')} · ${formatBytes(quant.downloadBytes, $t)} · ${$t('settings.modelsQuantFitsVram')}`
            : `${$t('settings.localModelsDownload')} · ${formatBytes(quant.downloadBytes, $t)}`)}
        on:click={() => select(quant)}
      >
        {#if quant.downloading}
          <span class="chip-progress">{quant.percent ?? 0}%</span>
        {:else}
          {quant.short}
          {#if quant.id === recommendedQuantId}<Sparkles size={11} aria-hidden="true" />{/if}
          {#if !quant.downloaded}<ArrowDownToLine size={11} aria-hidden="true" />{/if}
        {/if}
      </button>
    {/each}
    {#if shownQuant?.license}
      <span class="hint chip-license">{shownQuant.license}</span>
    {/if}
  </div>
  {#if recommendedQuant}
    <span class="hint quant-fit">{$t('settings.modelsQuantFitsVram')}: {recommendedShort}</span>
  {/if}
  {/if}

  {#if progress?.errorText}
    <div class="row-notice notice warn">
      <strong>{progress.errorText}</strong>
      {#if retryable}
        <span><button class="btn-link" on:click={() => dispatch('retry', shownQuant.id)}>{$t('settings.localModelsRetry')}</button></span>
      {/if}
    </div>
  {:else if progress}
    <div class="model-progress">
      <span class="hint">{progress.text}</span>
      <button class="btn-link" on:click={() => dispatch('cancel')}>{$t('settings.localModelsCancel')}</button>
    </div>
  {:else if shownQuant?.gated}
    <div class="row-notice notice warn">
      <strong>{$t('settings.localModelsHfGate')}</strong>
      <span><button class="btn-link" on:click={() => dispatch('gate')}>{$t('settings.localModelsHfGateAction')}</button></span>
    </div>
  {:else if !showQuantRow || shownQuant?.downloaded}
    <div class="model-actions">
      {#if !showQuantRow && !shownQuant.downloaded}
        <button class="btn btn-primary save" on:click={primary} disabled={locked}>
          {$t('settings.localModelsDownload')}
        </button>
      {:else if selectable && shownQuant.downloaded && !isActive && !showQuantRow}
        <button class="btn btn-primary save" on:click={primary} disabled={locked}>
          {$t('settings.modelsUse')}
        </button>
      {/if}
      {#if shownQuant?.downloaded}
        <button
          class="btn btn-danger"
          on:click={remove}
          disabled={locked || (protectActive && (isActive || protectedShown))}
          title={protectActive && (isActive || protectedShown) ? $t('settings.localModelsDeleteActiveTip') : formatBytes(sizeOf(shownQuant), $t)}
        ><Trash2 size={14} /> {$t('settings.localModelsDelete')}</button>
      {/if}
    </div>
  {/if}
</div>

<style>
  .model-card {
    display: flex; flex-direction: column; gap: 6px;
    padding: 11px 13px;
    transition: border-color var(--dur-fast) ease, transform var(--dur-fast) ease;
  }
  .model-card:hover { border-color: var(--accent); transform: translateY(-1px); }
  .model-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
  }
  .model-line { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .model-name-wrap { display: inline-flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; }
  .model-name { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .model-active { display: inline-flex; align-items: center; gap: 5px; }
  .model-recommended { color: var(--success-text); }
  .model-scope { color: var(--text-dim); }
  .model-lang { color: var(--accent-ink); }
  .model-size {
    font-size: var(--font-size-control); color: var(--text-dim);
    font-variant-numeric: tabular-nums; text-align: right; flex: none;
  }
  .model-size small { display: block; font-size: var(--font-size-micro); opacity: 0.7; }
  .model-meters { display: flex; gap: 16px; }
  .model-meters span { display: inline-flex; align-items: center; gap: 6px; }
  .dots { display: inline-flex; gap: 3px; }
  .dots i { width: 6px; height: 6px; border-radius: 50%; background: var(--border); }
  .dots i.filled { background: var(--accent); }
  .quant-row {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  .quant-chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 5px 10px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: none; color: var(--text-dim);
    font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold);
    font-variant-numeric: tabular-nums;
    cursor: pointer; transition: border-color var(--dur-fast) ease, color var(--dur-fast) ease;
  }
  .quant-chip:hover:not(:disabled) { border-color: var(--accent); color: var(--text); }
  .quant-chip.downloaded { color: var(--text); border-color: var(--accent); }
  .quant-chip.fits { border-color: var(--success-text); }
  .quant-chip.fits :global(svg) { color: var(--success-text); }
  .quant-chip.active {
    background: rgba(var(--accent-rgb), 0.12);
    color: var(--accent-ink); border-color: var(--accent);
  }
  .quant-chip:disabled { opacity: 0.5; cursor: not-allowed; }
  .quant-chip :global(svg) { flex: 0 0 auto; }
  .chip-progress { min-width: 3ch; text-align: center; }
  .chip-license { font-variant-numeric: tabular-nums; }
  .quant-fit { margin-top: -3px; color: var(--success-text); }
  .model-progress {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    font-variant-numeric: tabular-nums;
  }
  .model-actions { display: flex; align-items: center; gap: 8px; }
  .row-notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }
  .save { padding: 8px 12px; }
  .save:disabled, .btn-danger:disabled { opacity: 0.45; cursor: not-allowed; }
</style>
