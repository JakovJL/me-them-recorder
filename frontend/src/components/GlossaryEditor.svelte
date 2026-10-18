<script>
  import { createEventDispatcher } from 'svelte';
  import { ChevronDown, Eye, EyeOff, GripVertical, Plus, X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    MAX_TERMS,
    MAX_VARIANTS,
    addGlossaryEntry,
    appendGlossaryVariants,
    entryExcluded,
    entryOutOfBudget,
    entryTerm,
    entryVariants,
    filterGlossaryEntries,
    moveGlossaryEntry,
    normalizeTemplateEntries,
    removeGlossaryEntry,
    renameGlossaryEntry,
    setGlossaryEntry,
    toggleGlossaryPrompt,
  } from '../lib/glossary.js';

  // The one glossary editor: term rows with variants expanded on demand and a
  // search field. ``values`` is the mixed string/{term, variants} wire shape;
  // every operation re-normalizes through glossary.js, so the emitted list is
  // always exactly what the backend stores. ``includedTerms`` (optional Set of
  // lowercased prompt terms) marks rows beyond the budget cut line: dimmed,
  // crossed eye, and a disabled eye toggle — the prompt cannot take them.
  export let values = [];
  export let placeholder = '';
  export let ariaLabel = '';
  export let disabled = false;
  export let includedTerms = null;

  const dispatch = createEventDispatcher();
  let query = '';
  let draft = '';
  let expanded = new Set();
  // Per-row refusal messages keyed by lowercased canonical term. A limit
  // refusal never touches the row or the typed text — the message is the
  // only trace, and it names the limit that was hit.
  let rowErrors = {};

  $: normalized = normalizeTemplateEntries(values);
  $: visible = filterGlossaryEntries(normalized, query);
  // The cached 250-term cap: at the limit normalization can no longer hold a
  // new entry, so the add controls turn off with a visible explanation
  // instead of silently dropping the typed term.
  $: atTermLimit = normalized.length >= MAX_TERMS;

  function rowErrorKey(entry) {
    return entryTerm(entry).toLowerCase();
  }

  function setRowError(key, message) {
    rowErrors = { ...rowErrors, [key]: message };
  }

  function clearRowError(key) {
    if (!(key in rowErrors)) return;
    const next = { ...rowErrors };
    delete next[key];
    rowErrors = next;
  }

  function variantLimitReached(entry) {
    return entryVariants(entry).length >= MAX_VARIANTS;
  }

  function rowOutOfPrompt(entry) {
    return entryExcluded(entry) || entryOutOfBudget(entry, includedTerms);
  }

  function rowOverBudget(entry) {
    // Beyond the budget cut line (not user-excluded): the eye toggle is
    // meaningless there — the prompt cannot take the term either way.
    return !entryExcluded(entry) && entryOutOfBudget(entry, includedTerms);
  }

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
    if (disabled || atTermLimit) return;
    const term = draft.trim();
    if (!term) return;
    // Below the cap normalization cannot drop the typed term: it is added (or
    // already present) either way, so the field may clear.
    draft = '';
    emit(addGlossaryEntry(normalized, term));
  }

  function rename(entry, event) {
    if (disabled) return;
    const index = indexOf(entry);
    if (index < 0) return;
    const oldKey = rowErrorKey(entry);
    const result = renameGlossaryEntry(normalized, index, event.currentTarget.value);
    if (!result.ok) {
      // Both entries and the typed text stay as they are; a collision merge
      // that would exceed the variant cap is refused whole, never sliced.
      setRowError(oldKey, $t('glossary.renameOverflow', { max: MAX_VARIANTS }));
      return;
    }
    clearRowError(oldKey);
    const newKey = String(result.term || '').toLowerCase();
    if (newKey !== oldKey) {
      // The expanded variant list follows the row across the rename (and
      // across a collision merge, which keeps the edited row's position).
      const next = new Set(expanded);
      next.delete(oldKey);
      if (newKey && expanded.has(oldKey)) next.add(newKey);
      expanded = next;
    }
    emit(result.entries);
  }

  function remove(entry) {
    const index = indexOf(entry);
    if (index < 0) return;
    expanded.delete(rowErrorKey(entry));
    expanded = new Set(expanded);
    clearRowError(rowErrorKey(entry));
    emit(removeGlossaryEntry(normalized, index));
  }

  // Position is the prompt-priority signal, so rows reorder by dragging the
  // grip handle (real indices via ``indexOf`` — works in the filtered view).
  let dragIndex = null;
  let dropIndex = null;

  function onDragStart(entry, event) {
    dragIndex = indexOf(entry);
    event.dataTransfer.effectAllowed = 'move';
    try {
      event.dataTransfer.setData('text/plain', String(dragIndex));
    } catch {
      // Some engines refuse setData; the drop still uses dragIndex.
    }
  }

  function onDragOver(entry, event) {
    if (dragIndex === null) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    dropIndex = indexOf(entry);
  }

  function onDrop(entry, event) {
    event.preventDefault();
    const from = dragIndex;
    const to = indexOf(entry);
    dragIndex = null;
    dropIndex = null;
    if (from === null || to === null || from === to) return;
    emit(moveGlossaryEntry(normalized, from, to));
  }

  function onDragEnd() {
    dragIndex = null;
    dropIndex = null;
  }

  // Keyboard fallback on the focused grip: ↑/↓ move the row (WCAG 2.1.1 —
  // HTML5 drag-and-drop alone is mouse-only).
  function onReorderKeydown(entry, event) {
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
    event.preventDefault();
    const index = indexOf(entry);
    if (index < 0) return;
    emit(moveGlossaryEntry(normalized, index, index + (event.key === 'ArrowUp' ? -1 : 1)));
  }

  function togglePrompt(entry) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(toggleGlossaryPrompt(normalized, index));
  }

  function addVariant(entry, event) {
    if (disabled) return;
    const index = indexOf(entry);
    if (index < 0) return;
    const key = rowErrorKey(entry);
    const result = appendGlossaryVariants(
      normalized,
      index,
      (event.currentTarget.value || '').split(','),
    );
    if (!result.ok) {
      // A paste that would exceed the remaining variants is refused whole:
      // the typed text stays in the field for the user to trim and retry.
      if (result.error === 'variant-overflow') {
        setRowError(key, $t('glossary.variantOverflow', { max: MAX_VARIANTS }));
      }
      return;
    }
    event.currentTarget.value = '';
    if (!result.added) return;
    clearRowError(key);
    emit(result.entries);
  }

  function removeVariant(entry, variantIndex) {
    const index = indexOf(entry);
    if (index < 0) return;
    emit(setGlossaryEntry(normalized, index, {
      variants: entryVariants(entry).filter((_, i) => i !== variantIndex),
    }));
  }

  function onAddKeydown(event) {
    // An IME's commit Enter must never add the term mid-composition.
    if (event.isComposing) return;
    if (event.key !== 'Enter') return;
    event.preventDefault();
    add();
  }

  function onVariantKeydown(entry, event) {
    if (event.isComposing) return;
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
      <li
        class="term-row"
        class:excluded={rowOutOfPrompt(entry)}
        class:drag-over={dragIndex !== null && dropIndex === indexOf(entry)}
        on:dragover={(event) => onDragOver(entry, event)}
        on:drop={(event) => onDrop(entry, event)}
      >
        <div class="term-head">
          <button
            type="button"
            class="btn btn-icon term-drag"
            draggable="true"
            on:dragstart={(event) => onDragStart(entry, event)}
            on:dragend={onDragEnd}
            on:keydown={(event) => onReorderKeydown(entry, event)}
            aria-label={$t('glossary.dragToReorder')}
            title={$t('glossary.dragToReorder')}
            disabled={disabled}
          ><GripVertical size={15} /></button>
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
            class="btn btn-icon term-toggle"
            on:click={() => toggle(entryTerm(entry).toLowerCase())}
            aria-expanded={expanded.has(entryTerm(entry).toLowerCase())}
            aria-label={$t('glossary.alternativesLabel')}
            disabled={disabled}
          ><ChevronDown size={15} /></button>
          <!-- The eye shows the STATE: open = the term is in the prompt,
               crossed = excluded. Clicking flips it. -->
          <button
            type="button"
            class="btn btn-icon term-prompt-toggle"
            class:off={rowOutOfPrompt(entry)}
            on:click={() => togglePrompt(entry)}
            aria-pressed={entryExcluded(entry)}
            aria-label={rowOutOfPrompt(entry)
              ? $t('glossary.counterTruncated')
              : entryExcluded(entry)
              ? $t('glossary.includeInPrompt')
              : $t('glossary.excludeFromPrompt')}
            title={rowOutOfPrompt(entry)
              ? $t('glossary.counterTruncated')
              : entryExcluded(entry)
              ? $t('glossary.includeInPrompt')
              : $t('glossary.excludeFromPrompt')}
            disabled={disabled || rowOverBudget(entry)}
          >{#if rowOutOfPrompt(entry)}<EyeOff size={15} />{:else}<Eye size={15} />{/if}</button>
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
        {#if rowErrors[rowErrorKey(entry)]}
          <p class="hint danger term-row-error" role="alert">{rowErrors[rowErrorKey(entry)]}</p>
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
            {#if variantLimitReached(entry)}
              <span class="hint variant-limit">{$t('glossary.limitVariants', { max: MAX_VARIANTS })}</span>
            {/if}
            <input
              class="input text-input variant-add focus-halo"
              type="text"
              placeholder={$t('glossary.alternativesPlaceholder')}
              aria-label={$t('glossary.alternativesLabel')}
              on:keydown={(event) => onVariantKeydown(entry, event)}
              on:blur={(event) => addVariant(entry, event)}
              disabled={disabled || variantLimitReached(entry)}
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
      disabled={disabled || atTermLimit}
    />
    <button
      type="button"
      class="btn btn-ghost add-button"
      on:click={add}
      disabled={disabled || atTermLimit || !draft.trim()}
    ><Plus size={15} />{$t('glossary.addTerm')}</button>
  </div>
  {#if atTermLimit}
    <p class="hint term-limit">{$t('glossary.limitTerms', { max: MAX_TERMS })}</p>
  {/if}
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
  .term-drag { cursor: grab; color: var(--text-dim); }
  .term-drag:active { cursor: grabbing; }
  .term-row.drag-over { border-color: var(--accent); }
  .term-prompt-toggle.off { color: var(--text-dim); }
  .term-row.excluded { opacity: 0.55; }
  .term-excluded-hint {
    margin: 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .term-row-error { margin: 0; font-size: var(--font-size-caption); }
  .variant-limit { flex-basis: 100%; }
  .variant-list { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .variant-chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 2px 4px 2px 8px; border-radius: var(--radius-full);
    background: var(--surface-chip); color: var(--text);
    font-size: var(--font-size-caption);
  }
  .variant-remove {
    /* 24×24 hit box (WCAG 2.5.8) around the 11px glyph: the negative margin
       refunds the extra footprint so the row rhythm stays unchanged. */
    display: inline-flex; align-items: center; justify-content: center;
    width: 24px; height: 24px; margin: -4px; border-radius: 50%;
    color: var(--text-dim); background: transparent;
  }
  .variant-remove:hover:not(:disabled) { color: var(--text); background: rgba(var(--track-rgb), 0.18); }
  .variant-remove:active:not(:disabled) { background: rgba(var(--track-rgb), 0.3); }
  .variant-add { flex: 1; min-width: 12ch; }
  .add-row { display: flex; align-items: center; gap: 6px; }
  .add-input { flex: 1; min-width: 0; }
</style>
