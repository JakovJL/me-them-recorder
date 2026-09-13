<script>
  import { createEventDispatcher } from 'svelte';
  import { ChevronDown, ChevronUp, Eye, EyeOff, Plus, X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    addGlossaryEntry,
    entryExcluded,
    entryTerm,
    entryVariants,
    filterGlossaryEntries,
    moveGlossaryEntry,
    normalizeTemplateEntries,
    removeGlossaryEntry,
    setGlossaryEntry,
    toggleGlossaryPrompt,
  } from '../lib/glossary.js';

  // The one glossary editor: term rows with variants expanded on demand and a
  // search field. ``values`` is the mixed string/{term, variants} wire shape;
  // every operation re-normalizes through glossary.js, so the emitted list is
  // always exactly what the backend stores.
  export let values = [];
  export let placeholder = '';
  export let ariaLabel = '';
  export let disabled = false;

  const dispatch = createEventDispatcher();
  let query = '';
  let draft = '';
  let expanded = new Set();

  $: normalized = normalizeTemplateEntries(values);
  $: visible = filterGlossaryEntries(normalized, query);

  function emit(next) {
    dispatch('change', normalizeTemplateEntries(next));
  }

  function indexOf(entry) {
    // Filtering re-normalizes, so objects from ``visible`` are not the same
    // references as ``normalized`` — match by canonical term instead (terms
    // are casefold-unique after normalization).
    const term = entryTerm(entry).toLowerCase();
    return normalized.findIndex((candidate) => entryTerm(candidate).toLowerCase() === term);
  }

  function toggle(term) {
    const next = new Set(expanded);
    if (next.has(term)) next.delete(term);
    else next.add(term);
    expanded = next;
  }

  function add() {
    const term = draft.trim();
    if (!term) return;
    draft = '';
    emit(addGlossaryEntry(normalized, term));
  }

  function rename(entry, event) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(setGlossaryEntry(normalized, index, { term: event.currentTarget.value }));
  }

  function remove(entry) {
    const index = indexOf(entry);
    if (index < 0) return;
    expanded.delete(entryTerm(entry).toLowerCase());
    expanded = new Set(expanded);
    emit(removeGlossaryEntry(normalized, index));
  }

  function move(entry, delta) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(moveGlossaryEntry(normalized, index, index + delta));
  }

  function togglePrompt(entry) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(toggleGlossaryPrompt(normalized, index));
  }

  function addVariant(entry, event) {
    const parts = (event.currentTarget.value || '')
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean);
    if (!parts.length) return;
    event.currentTarget.value = '';
    const index = indexOf(entry);
    if (index < 0) return;
    emit(setGlossaryEntry(normalized, index, {
      variants: [...entryVariants(entry), ...parts],
    }));
  }

  function removeVariant(entry, variantIndex) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(setGlossaryEntry(normalized, index, {
      variants: entryVariants(entry).filter((_, i) => i !== variantIndex),
    }));
  }

  function onAddKeydown(event) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    add();
  }

  function onVariantKeydown(entry, event) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    addVariant(entry, event);
  }
</script>

<div class="glossary-editor">
  <div class="editor-search focus-halo">
    <input
      class="input text-input"
      type="search"
      bind:value={query}
      placeholder={$t('glossary.search')}
      aria-label={$t('glossary.search')}
      disabled={disabled}
    />
  </div>

  {#if normalized.length === 0}
    <p class="hint editor-empty">{$t('glossary.empty')}</p>
  {/if}

  <ul class="term-list">
    {#each visible as entry (entryTerm(entry).toLowerCase())}
      <li class="term-row" class:excluded={entryExcluded(entry)}>
        <div class="term-head">
          <input
            class="input text-input term-name"
            value={entryTerm(entry)}
            on:change={(event) => rename(entry, event)}
            aria-label={$t('glossary.term')}
            maxlength="80"
            disabled={disabled}
          />
          {#if entryVariants(entry).length}
            <span class="term-variant-count eyebrow">{entryVariants(entry).length}</span>
          {/if}
          <button
            type="button"
            class="btn btn-icon term-move"
            on:click={() => move(entry, -1)}
            aria-label={$t('glossary.moveUp')}
            disabled={disabled || indexOf(entry) <= 0}
          ><ChevronUp size={15} /></button>
          <button
            type="button"
            class="btn btn-icon term-move"
            on:click={() => move(entry, 1)}
            aria-label={$t('glossary.moveDown')}
            disabled={disabled || indexOf(entry) === normalized.length - 1}
          ><ChevronDown size={15} /></button>
          <button
            type="button"
            class="btn btn-icon term-toggle"
            on:click={() => toggle(entryTerm(entry).toLowerCase())}
            aria-expanded={expanded.has(entryTerm(entry).toLowerCase())}
            aria-label={$t('glossary.alternativesLabel')}
            disabled={disabled}
          ><ChevronDown size={15} /></button>
          <button
            type="button"
            class="btn btn-icon term-prompt-toggle"
            class:off={entryExcluded(entry)}
            on:click={() => togglePrompt(entry)}
            aria-pressed={entryExcluded(entry)}
            aria-label={entryExcluded(entry)
              ? $t('glossary.includeInPrompt')
              : $t('glossary.excludeFromPrompt')}
            disabled={disabled}
          >{#if entryExcluded(entry)}<Eye size={15} />{:else}<EyeOff size={15} />{/if}</button>
          <button
            type="button"
            class="btn btn-icon danger term-remove"
            on:click={() => remove(entry)}
            aria-label={$t('glossary.remove', { value: entryTerm(entry) })}
            disabled={disabled}
          ><X size={15} /></button>
        </div>
        {#if entryExcluded(entry)}
          <p class="term-excluded-hint">{$t('glossary.excludedHint')}</p>
        {/if}
        {#if expanded.has(entryTerm(entry).toLowerCase())}
          <div class="variant-list">
            {#each entryVariants(entry) as variant, variantIndex (variant.toLowerCase())}
              <span class="variant-chip">
                <span class="variant-text">{variant}</span>
                <button
                  type="button"
                  class="variant-remove"
                  on:click={() => removeVariant(entry, variantIndex)}
                  aria-label={$t('glossary.remove', { value: variant })}
                  disabled={disabled}
                ><X size={11} /></button>
              </span>
            {/each}
            <input
              class="input text-input variant-add focus-halo"
              type="text"
              placeholder={$t('glossary.alternativesPlaceholder')}
              aria-label={$t('glossary.alternativesLabel')}
              on:keydown={(event) => onVariantKeydown(entry, event)}
              on:blur={(event) => addVariant(entry, event)}
              disabled={disabled}
            />
          </div>
        {/if}
      </li>
    {/each}
  </ul>

  <div class="add-row">
    <input
      class="input text-input add-input focus-halo"
      type="text"
      bind:value={draft}
      placeholder={placeholder || $t('glossary.placeholder')}
      aria-label={ariaLabel}
      on:keydown={onAddKeydown}
      on:blur={add}
      disabled={disabled}
    />
    <button
      type="button"
      class="btn btn-ghost add-button"
      on:click={add}
      disabled={disabled || !draft.trim()}
    ><Plus size={15} />{$t('glossary.addTerm')}</button>
  </div>
</div>

<style>
  .glossary-editor { display: flex; flex-direction: column; gap: 8px; min-height: 0; }
  .editor-search { border-radius: var(--radius-sm); }
  .editor-empty { margin: 2px 0; }
  .term-list {
    display: flex; flex-direction: column; gap: 6px;
    margin: 0; padding: 0; list-style: none;
    overflow-y: auto; min-height: 0;
  }
  .term-row {
    display: flex; flex-direction: column; gap: 6px;
    padding: 6px 8px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .term-head { display: flex; align-items: center; gap: 6px; }
  .term-name { flex: 1; min-width: 0; }
  .term-variant-count { min-width: 16px; text-align: center; color: var(--text-dim); }
  .term-toggle[aria-expanded="true"] { color: var(--accent); }
  .term-prompt-toggle.off { color: var(--text-dim); }
  .term-prompt-toggle:hover:not(:disabled):not(.off) { color: var(--text-dim); }
  .term-row.excluded { opacity: 0.55; }
  .term-excluded-hint {
    margin: 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .variant-list { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .variant-chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 2px 4px 2px 8px; border-radius: var(--radius-full);
    background: var(--surface-chip); color: var(--text);
    font-size: var(--font-size-caption);
  }
  .variant-remove {
    display: inline-flex; align-items: center; justify-content: center;
    width: 16px; height: 16px; border-radius: 50%;
    color: var(--text-dim); background: transparent;
  }
  .variant-remove:hover:not(:disabled) { color: var(--text); background: rgba(var(--track-rgb), 0.18); }
  .variant-add { flex: 1; min-width: 12ch; }
  .add-row { display: flex; align-items: center; gap: 6px; }
  .add-input { flex: 1; min-width: 0; }
</style>
