<script>
  import Dialog from './Dialog.svelte';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import GlossaryEditor from './GlossaryEditor.svelte';
  import { Layers3, Plus, Sparkles, Trash2 } from 'lucide-svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import {
    glossaryTemplates, meetingGlossary, recState, settings,
    transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import { normalizeTemplateEntries, draftIsDirty } from '../lib/glossary.js';

  // The one glossary hub. ``mode="hub"`` is the master-detail manager (global
  // entry pinned first, then templates); ``mode="meeting"`` edits only the
  // current meeting's list. Mutations go through the existing bridge methods —
  // this dialog is presentation only.
  export let open = false;
  export let onClose = null;
  export let mode = 'hub';

  let section = 'global';
  let listQuery = '';
  // Bumped on a rejected save so the editor remounts and re-reads the
  // persisted list instead of keeping the rejected draft on screen.
  let editorRevision = 0;

  // --- AI draft of a new template (Ф3) -------------------------------------
  // The draft lives in local component state and is NEVER auto-saved: it
  // becomes a template only through the explicit Save (save_glossary_template).
  // ``saved`` snapshots the entries as of the last save so draftIsDirty can
  // guard regeneration and dialog close.
  let draft = null;
  let draftName = '';
  let draftDescription = '';
  let generating = false;
  let draftReady = false;
  let draftStateLoaded = false;

  $: locked = $recState !== 'idle'
    || $transcriptionState === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';
  $: templates = $glossaryTemplates || [];
  $: visibleTemplates = templates.filter((template) =>
    template.name.toLowerCase().includes(listQuery.trim().toLowerCase()));
  $: selectedTemplate = templates.find((template) => template.name === section) || null;
  $: meetingCounterEntries = [...($settings.glossary || []), ...$meetingGlossary];
  $: if (open && mode === 'hub' && !draftStateLoaded) {
    // Readiness is read fresh on dialog open — no stale caching.
    draftStateLoaded = true;
    call('get_glossary_draft_state').then((state) => {
      draftReady = Boolean(state?.ready);
    });
  }
  // Close handling lives in the explicit onClose path (hubClose) rather than a
  // reactive ``!open`` block: a reactive block also fires when a late draft
  // response mutates ``draft`` after the dialog closed, popping a stray
  // discard confirm for content the user never saw.
  let closeConfirmPending = false;

  async function hubClose() {
    if (closeConfirmPending) return;
    if (draft && draftIsDirty(draft)) {
      closeConfirmPending = true;
      const confirmed = await confirmDialog({
        title: $t('glossary.draftTitle'),
        message: $t('glossary.draftDirty'),
        confirmLabel: $t('dialog.delete'),
        cancelLabel: $t('dialog.cancel'),
        danger: true,
      });
      closeConfirmPending = false;
      if (!confirmed) {
        // Keep the draft: reopen lands back on the draft pane via the
        // sidebar entry, and this confirm re-arms on the next close.
        return;
      }
      resetDraft();
    }
    draftStateLoaded = false;
    section = 'global';
    if (onClose) onClose();
  }


  async function saveGlobal(values) {
    const previous = $settings.glossary || [];
    const normalized = normalizeTemplateEntries(values);
    settings.update((state) => ({ ...state, glossary: normalized }));
    const result = await call('set_glossary', normalized);
    if (!result?.ok) {
      settings.update((state) => ({ ...state, glossary: previous }));
      showToast($msg(result.error), 'error');
      editorRevision += 1;
      return;
    }
    settings.update((state) => ({ ...state, glossary: result.glossary }));
  }

  async function saveTemplate(values) {
    if (!selectedTemplate) return;
    const result = await call('save_glossary_template', selectedTemplate.name, values);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      editorRevision += 1;
    }
  }

  async function createTemplate() {
    const name = await confirmDialog({
      title: $t('templates.createTitle'),
      message: $t('templates.createMessage'),
      confirmLabel: $t('templates.create'),
      cancelLabel: $t('dialog.cancel'),
      prompt: true,
      placeholder: $t('templates.namePlaceholder'),
      maxlength: 64,
    });
    if (!name) return;
    const result = await call('save_glossary_template', name, []);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    // The backend cleans the name (" ".join(split), 64-char cap); select the
    // stored spelling so whitespace runs cannot blank the editor pane.
    section = result.template?.name || name;
    showToast($t('templates.created'), 'ok');
  }

  async function renameTemplate(event) {
    if (!selectedTemplate) return;
    const newName = (event.currentTarget.value || '').trim();
    if (!newName || newName === selectedTemplate.name) {
      event.currentTarget.value = selectedTemplate.name;
      return;
    }
    const result = await call('rename_glossary_template', selectedTemplate.name, newName);
    if (!result?.ok) {
      event.currentTarget.value = selectedTemplate.name;
      showToast($msg(result.error), 'error');
      return;
    }
    // The backend cleans the new name; use the stored spelling for the
    // selection so the editor pane cannot go blank mid-session.
    section = result.template?.name || newName;
  }

  async function deleteTemplate() {
    if (!selectedTemplate) return;
    const confirmed = await confirmDialog({
      title: $t('templates.deleteTitle'),
      message: $t('templates.deleteMessage', { name: selectedTemplate.name }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('delete_glossary_template', selectedTemplate.name);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    section = 'global';
    showToast($t('templates.deleted'), 'info');
  }

  // --- AI draft actions ---------------------------------------------------

  function resetDraft() {
    draft = null;
    draftName = '';
    draftDescription = '';
  }

  async function generateDraft() {
    if (generating) return;
    if (draft && draftIsDirty(draft)) {
      const confirmed = await confirmDialog({
        title: $t('glossary.generate'),
        message: $t('glossary.draftDirty'),
        confirmLabel: $t('dialog.continue'),
        cancelLabel: $t('dialog.cancel'),
      });
      if (!confirmed) return;
    }
    generating = true;
    try {
      const result = await call('generate_glossary_draft', draftDescription);
      if (!result?.ok) {
        showToast($msg(result.error), 'error');
        return;
      }
      draft = { entries: result.entries || [], saved: null };
      section = 'draft';
      showToast($t('glossary.draftGenerated'), 'ok');
    } finally {
      // The bridge call performs a network round-trip and can reject; the
      // Generate button must never stay disabled for the dialog's lifetime.
      generating = false;
    }
  }

  async function saveDraft() {
    if (!draft) return;
    const name = draftName.trim();
    if (!name) {
      showToast($t('glossary.draftName'), 'info');
      return;
    }
    const result = await call('save_glossary_template', name, draft.entries);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    draft = { ...draft, saved: draft.entries };
    section = result.template?.name || name;
    resetDraft();
    showToast($t('templates.created'), 'ok');
  }
</script>

{#if open && mode === 'meeting'}
  <Dialog
    title={$t('recorder.glossaryTitle')}
    size="wide"
    onClose={onClose}
    closeAriaLabel={$t('dialog.cancel')}
  >
    <GlossaryCounter entries={meetingCounterEntries} />
    <GlossaryEditor
      values={$meetingGlossary}
      placeholder={$t('glossary.placeholder')}
      ariaLabel={$t('recorder.glossaryTitle')}
      disabled={locked}
      on:change={(event) => meetingGlossary.set(event.detail)}
    />
    <span class="hint">{$t('recorder.glossaryHint')}</span>
  </Dialog>
{/if}

{#if open && mode === 'hub'}
  <Dialog
    title={$t('settings.sectionGlossary')}
    size="xl"
    onClose={hubClose}
    closeAriaLabel={$t('dialog.cancel')}
  >
    <div class="hub">
      <aside class="hub-list">
        <input
          class="input text-input focus-halo hub-search"
          type="search"
          bind:value={listQuery}
          placeholder={$t('templates.namePlaceholder')}
          aria-label={$t('templates.nameLabel')}
          disabled={locked}
        />
        <button class="btn btn-ghost hub-new" on:click={createTemplate} disabled={locked}>
          <Plus size={15} />{$t('glossary.draftManual')}
        </button>
        <label class="draft-field hub-desc">
          <span>{$t('glossary.draftDescription')}</span>
          <textarea
            class="input text-input"
            rows="3"
            bind:value={draftDescription}
            maxlength="500"
            disabled={locked || generating}
          ></textarea>
        </label>
        <button
          class="btn btn-ghost hub-new"
          on:click={generateDraft}
          disabled={locked || generating || !draftReady}
          title={draftReady ? $t('glossary.generateHint') : $t('glossary.draftNotReady')}
        >
          {#if generating}<span class="spinner" aria-hidden="true"></span>{/if}
          <Sparkles size={15} />{$t('glossary.generate')}
        </button>
        {#if !draftReady}
          <span class="hint hub-empty">{$t('glossary.draftNotReady')}</span>
        {:else}
          <span class="hint hub-empty">{$t('glossary.generateHint')}</span>
        {/if}
        {#if draft}
          <button
            class="hub-item"
            class:active={section === 'draft'}
            on:click={() => (section = 'draft')}
          ><Sparkles size={15} />{$t('glossary.generate')}</button>
        {/if}
        <button
          class="hub-item"
          class:active={section === 'global'}
          on:click={() => (section = 'global')}
        ><Layers3 size={15} />{$t('settings.glossaryGlobal')}</button>
        {#if templates.length === 0}
          <span class="hint hub-empty">{$t('templates.empty')}</span>
        {/if}
        {#each visibleTemplates as template (template.name)}
          <button
            class="hub-item"
            class:active={section === template.name
              && !(section === 'draft' && draft)}
            on:click={() => (section = template.name)}
          >{template.name}</button>
        {/each}
      </aside>

      <section class="hub-editor">
        {#if section === 'draft' && draft}
          <!-- MUST stay first: a user template literally named "draft"
               would otherwise shadow the AI draft pane. -->
          <header class="hub-editor-head">
            <span class="eyebrow strong">{$t('glossary.generate')}</span>
          </header>
          <label class="draft-field">
            <span>{$t('glossary.draftName')}</span>
            <input
              class="input text-input"
              bind:value={draftName}
              placeholder={$t('templates.namePlaceholder')}
              maxlength="64"
              disabled={locked}
            />
          </label>
          <GlossaryCounter entries={draft.entries} />
          {#key `draft-${editorRevision}`}
            <GlossaryEditor
              values={draft.entries}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('glossary.draftName')}
              disabled={locked}
              on:change={(event) => (draft = { ...draft, entries: event.detail })}
            />
          {/key}
          <div class="draft-actions">
            <button class="btn btn-primary" on:click={saveDraft} disabled={locked}>
              {$t('glossary.draftSave')}
            </button>
          </div>
          <span class="hint">{$t('glossary.generateHint')}</span>
        {:else if section === 'global'}
          <header class="hub-editor-head">
            <span class="eyebrow strong">{$t('settings.glossaryGlobal')}</span>
          </header>
          <GlossaryCounter entries={$settings.glossary || []} />
          {#key `global-${editorRevision}`}
            <GlossaryEditor
              values={$settings.glossary || []}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('settings.glossaryGlobal')}
              disabled={locked}
              on:change={(event) => saveGlobal(event.detail)}
            />
          {/key}
          <span class="hint">{$t('settings.glossaryGlobalHint')}</span>
        {:else if selectedTemplate}
          <header class="hub-editor-head">
            <input
              class="input text-input hub-name"
              value={selectedTemplate.name}
              on:change={renameTemplate}
              aria-label={$t('templates.nameLabel')}
              maxlength="64"
              disabled={locked}
            />
            <button
              class="btn btn-icon danger"
              on:click={deleteTemplate}
              aria-label={$t('templates.delete')}
              disabled={locked}
            ><Trash2 size={15} /></button>
          </header>
          <GlossaryCounter entries={selectedTemplate.terms} />
          {#key `${section}-${editorRevision}`}
            <GlossaryEditor
              values={selectedTemplate.terms}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('templates.termsLabel', { name: selectedTemplate.name })}
              disabled={locked}
              on:change={(event) => saveTemplate(event.detail)}
            />
          {/key}
        {/if}
      </section>
    </div>
  </Dialog>
{/if}

<style>
  .hub { display: grid; grid-template-columns: 230px 1fr; flex: 1; min-height: 0; }
  .hub-list {
    display: flex; flex-direction: column; gap: 6px;
    padding: 12px; border-right: 1px solid var(--border);
    overflow-y: auto; min-height: 0;
  }
  .hub-search { margin-bottom: 2px; }
  .hub-new { justify-content: flex-start; }
  .hub-item {
    display: flex; align-items: center; gap: 7px; width: 100%;
    padding: 7px 9px; border: 1px solid transparent;
    border-radius: var(--radius-sm);
    color: var(--text-dim); background: transparent; text-align: left;
  }
  .hub-item:hover { color: var(--text); }
  .hub-item.active {
    border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
    color: var(--text);
    background: color-mix(in srgb, var(--accent) 7%, transparent);
  }
  .hub-empty { margin: 2px 0; }
  .hub-editor {
    display: flex; flex-direction: column; gap: 8px;
    padding: 12px; min-height: 0; overflow-y: auto;
  }
  .hub-editor-head { display: flex; align-items: center; gap: 8px; }
  .hub-name { flex: 1; min-width: 0; }
  .draft-field { display: flex; flex-direction: column; gap: 4px; }
  .draft-field span { font-size: 12px; color: var(--text-dim); }
  .draft-actions { display: flex; justify-content: flex-end; }
  .hub-desc textarea { resize: vertical; min-height: 56px; }
  .spinner {
    width: 13px; height: 13px; flex: none;
    border: 2px solid color-mix(in srgb, var(--text-dim) 40%, transparent);
    border-top-color: var(--text);
    border-radius: 50%;
    animation: hub-spin 0.8s linear infinite;
  }
  @keyframes hub-spin { to { transform: rotate(360deg); } }
</style>
