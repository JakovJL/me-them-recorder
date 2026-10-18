<script>
  // One inventory row: a model family (one name, several quantizations) with
  // its badges, size, meters, and quant chips. Choosing a chip means using it
  // — the section maps `select` to the shared selection flow, which confirms
  // and downloads an undownloaded quant. Single-model rows (Whisper, pyannote)
  // carry one chip-less quant and render Use/Download buttons instead. The
  // row itself carries no engine logic, and it always renders (the tab is
  // never gated by the live toggle).
  import { createEventDispatcher } from 'svelte';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import { languageSummary } from '../lib/models-view.js';
  import {
    ArrowDownToLine,
    AudioLines,
    AudioWaveform,
    Layers,
    Radio,
    Trash2,
    Users,
    X,
  } from 'lucide-svelte';

  export let family = null;
  export let activeQuantId = '';
  export let recommended = false;
  export let liveOnly = false;
  export let offlineFinal = false;
  export let locked = false;
  // pyannote rows are inventory only: no Use, download goes through `download`.
  export let selectable = true;
  // Whisper/pyannote rows retry their last failed download from the row.
  export let retryable = false;
  // Live progress for this row: { text } while running or { errorText } after
  // a failure; null when nothing here is downloading.
  export let progress = null;
  // The row's one-line description (what this model is for); shown as the
  // name's tooltip — spec decision 8 keeps rows single-line.
  export let description = '';

  const dispatch = createEventDispatcher();

  // The family's glyph on the left icon plate: what kind of recognition this
  // module is (speech lines for WhisperX, broadcast for streaming Nemotron,
  // a waveform for the offline native GGUFs, a crowd for the speaker models).
  const GROUP_GLYPHS = {
    whisperx: AudioLines,
    nemotron: Radio,
    native: AudioWaveform,
    speakers: Users,
  };
  $: glyph = (family && GROUP_GLYPHS[family.group]) || Layers;

  $: quants = family?.quants || [];
  $: activeQuant = quants.find((quant) => quant.id === activeQuantId) || null;
  $: defaultQuant = quants.find((quant) => quant.downloaded) || quants[0] || null;
  $: shownQuant = activeQuant || defaultQuant;
  $: badgeLanguages = languageSummary(shownQuant?.languages);
  $: isActive = Boolean(activeQuant);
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
  <span class="model-icon" aria-hidden="true">
    <svelte:component this={glyph} size={20} />
  </span>
  <div class="model-body">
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
          <strong>{formatBytes(sizeOf(shownQuant), $t, $locale)}</strong>
          <small>{shownQuant.downloaded ? $t('settings.localModelsOnDisk') : $t('settings.localModelsNotDownloaded')}</small>
        </span>
      {/if}
    </div>

    {#if description}
      <!-- The family's one-line description rides under the name: cards
           carried only tooltips before, which left them looking empty. -->
      <p class="model-desc" title={description}>{description}</p>
    {/if}

    {#if shownQuant && (shownQuant.speed != null || shownQuant.accuracy != null || shownQuant.license)}
      <!-- The spec strip: meter chips left, license right, separated from the
           name row by a hairline so the card reads as named module -> specs
           -> controls instead of loose text. -->
      <div class="model-spec">
        <div class="model-meters">
          {#if shownQuant.speed != null}
            <span class="eyebrow meter-chip">{$t('settings.localModelsMeterSpeed')}<span class="dots">{#each [1, 2, 3] as step}<i class:filled={step <= shownQuant.speed}></i>{/each}</span></span>
          {/if}
          {#if shownQuant.accuracy != null}
            <span class="eyebrow meter-chip">{$t('settings.localModelsMeterAccuracy')}<span class="dots">{#each [1, 2, 3] as step}<i class:filled={step <= shownQuant.accuracy}></i>{/each}</span></span>
          {/if}
        </div>
        {#if shownQuant.license}
          <span class="hint chip-license">{shownQuant.license}</span>
        {/if}
      </div>
    {/if}

    {#if showQuantRow}
      <div class="quant-row seg-control" role="group" aria-label={$t('settings.modelsQuantLabel')}>
        {#each quants as quant (quant.id)}
        <span class="chip-wrap">
          <!-- A downloaded chip is two in-flow sections — "Q4 | x" — so the
               delete zone participates in layout and can never overlap a
               neighbor. The connected Nemotron quant is refused by the
               backend (the runtime holds its file) with an honest message. -->
          <button
            class="quant-chip"
            class:joined={quant.downloaded}
            class:active={quant.id === activeQuantId}
            disabled={locked || quant.downloading}
            title={quant.downloaded
              ? $t('settings.modelsUse')
              : `${$t('settings.localModelsDownload')} · ${formatBytes(quant.downloadBytes, $t, $locale)}`}
            on:click={() => select(quant)}
          >
            {quant.short}
            {#if !quant.downloaded}<ArrowDownToLine size={11} aria-hidden="true" />{/if}
          </button>
          {#if quant.downloaded}
            <button
              class="quant-chip-x"
              class:active={quant.id === activeQuantId}
              disabled={locked}
              aria-label={$t('settings.localModelsDelete')}
              title={$t('settings.localModelsDelete')}
              on:click={() => dispatch('delete', quant)}
            ><X size={10} aria-hidden="true" /></button>
          {/if}
        </span>
      {/each}
      </div>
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
        <div class="progress progress-sm grow"><span class="progress-fill" style="width: {progress.percent ?? 0}%"></span></div>
        <span class="model-progress-pct">{progress.percent ?? 0}%</span>
      </div>
      <div class="model-progress">
        <span class="hint">{progress.text}</span>
        <button class="btn-link" on:click={() => dispatch('cancel')}>{$t('settings.localModelsCancel')}</button>
      </div>
    {:else if shownQuant?.gated}
      <div class="row-notice notice warn">
        <strong>{$t('settings.localModelsHfGate')}</strong>
        <span><button class="btn-link" on:click={() => dispatch('gate')}>{$t('settings.localModelsHfGateAction')}</button></span>
      </div>
    {:else if !showQuantRow}
      <div class="model-actions" class:has-delete={shownQuant?.downloaded}>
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
          <!-- Hover-revealed trash at the row's right edge: the same delete
               gesture on every family card. The backend stays the single
               source of truth and refuses a protected model with a message. -->
          <button
            class="row-delete"
            on:click={remove}
            disabled={locked}
            aria-label={$t('settings.localModelsDelete')}
            title={$t('settings.localModelsDelete')}
          ><Trash2 size={14} aria-hidden="true" /></button>
        {/if}
      </div>
    {/if}
  </div>
</div>

<style>
  .model-card {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    column-gap: 12px;
    align-items: start;
    padding: 12px 14px;
    transition: border-color var(--dur-fast) ease, transform var(--dur-fast) ease;
  }
  .model-card:hover { border-color: var(--accent); transform: translateY(-1px); }
  .model-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
  }
  /* The family plate anchors the card on the left, the same icon-plate
     recipe as the history rows; an active card lights its plate so the
     chosen module reads at a glance. */
  .model-icon {
    width: 42px; height: 42px; flex: none;
    display: grid; place-items: center;
    border-radius: var(--radius-md);
    background: rgba(var(--accent-rgb), 0.13);
    color: var(--accent-ink);
  }
  .model-card.active .model-icon { background: var(--accent); color: var(--on-accent); }
  .model-body { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
  .model-line { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  .model-name-wrap { display: inline-flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; padding-top: 1px; }
  .model-name { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .model-active { display: inline-flex; align-items: center; gap: 5px; }
  .model-recommended { color: var(--success-text); }
  .model-scope { color: var(--text-dim); }
  .model-lang { color: var(--accent-ink); }
  /* The size stat is the card's right-hand reading: the number carries the
     weight, the state word sits under it in micro type. */
  .model-size {
    display: flex; flex-direction: column; align-items: flex-end; gap: 1px;
    flex: none; text-align: right; font-variant-numeric: tabular-nums;
    padding-top: 1px;
  }
  .model-size strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .model-size small { font-size: var(--font-size-micro); color: var(--text-dim); }
  .model-desc {
    margin: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    color: var(--text-dim); font-size: var(--font-size-caption);
  }
  .model-spec {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px;
    padding-top: 8px; border-top: 1px solid var(--border);
  }
  .model-meters { display: flex; gap: 8px; flex-wrap: wrap; }
  /* Each meter rides its own chip — the shared status-pill language — so the
     spec strip carries visible weight instead of floating text. */
  .meter-chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 9px;
    border: 1px solid var(--border); border-radius: var(--radius-full);
    background: var(--surface-subtle);
    color: var(--text-dim);
  }
  .dots { display: inline-flex; gap: 4px; }
  .dots i { width: 7px; height: 7px; border-radius: 50%; background: var(--border); }
  .dots i.filled { background: var(--accent); box-shadow: 0 0 6px rgba(var(--accent-rgb), 0.4); }
  .chip-license { margin-left: auto; }
  .quant-row {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  /* The quant chips compose the shared seg-control (the Local/Cloud
     language): one joined track, the active quant takes the amber fill.
     Chips keep their natural width instead of the segment's flex stretch,
     and a downloaded quant reads plain — only the active state is lit. */
  .quant-row :global(button) { flex: 0 1 auto; font-weight: var(--font-weight-semibold); }
  .chip-wrap { display: inline-flex; }
  /* The delete section: seamlessly joined to its chip, its own button. */
  .quant-chip.joined { border-radius: var(--radius-sm) 0 0 var(--radius-sm); }
  .quant-chip-x {
    display: inline-flex; align-items: center; justify-content: center;
    /* 24px minimum hit width (WCAG 2.5.8): the bare 0 6px padding left the
       target ~22px wide against the abutting chip. */
    min-width: 24px;
    padding: 0 6px;
    border: 0; border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
    background: transparent; color: var(--text-dim);
    cursor: pointer;
    transition: color var(--dur-fast) ease, background var(--dur-fast) ease;
  }
  .quant-chip-x:hover:not(:disabled) { color: var(--danger-text); background: color-mix(in srgb, var(--danger-border) 14%, transparent); }
  .quant-chip-x.active { background: var(--accent); color: var(--on-accent); }
  .quant-chip-x.active:hover:not(:disabled) { background: var(--accent-hover); color: var(--on-accent); }
  .quant-chip-x:disabled { opacity: 0.45; cursor: default; }
  .row-delete {
    margin-left: auto;
    display: inline-flex; align-items: center; justify-content: center;
    width: 28px; height: 28px; padding: 0;
    border: 1px solid transparent; border-radius: var(--radius-sm);
    background: none; color: var(--text-dim);
    cursor: pointer; opacity: 0;
    transition: opacity var(--dur-fast) ease, color var(--dur-fast) ease, border-color var(--dur-fast) ease;
  }
  .model-card:hover .row-delete, .row-delete:focus-visible, .row-delete:disabled { opacity: 1; }
  .row-delete:hover:not(:disabled) { color: var(--danger-text); border-color: var(--danger-border); }
  .row-delete:disabled { cursor: default; color: var(--border); }
  .model-progress {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    font-variant-numeric: tabular-nums;
  }
  .model-progress .grow { flex: 1; min-width: 0; }
  .model-progress-pct { flex: 0 0 auto; min-width: 4ch; text-align: right; font-family: var(--font-mono); font-size: var(--font-size-caption); color: var(--accent-ink); }
  .model-actions { display: flex; align-items: center; gap: 8px; }
  .row-notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }
</style>
