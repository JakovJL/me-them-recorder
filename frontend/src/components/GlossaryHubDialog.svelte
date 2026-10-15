<script>
  import Dialog from './Dialog.svelte';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import GlossaryEditor from './GlossaryEditor.svelte';
  import GlossaryExternalDraftDialog from './GlossaryExternalDraftDialog.svelte';
  import { ClipboardList, Layers3, Plus, Sparkles, Trash2 } from 'lucide-svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import {
    glossaryTemplates, meetingGlossary, recState, settings,
    transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import {
    MAX_TERMS,
    draftIsDirty,
    glossaryBudget,
    normalizeTemplateEntries,
  } from '../lib/glossary.js';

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
  // Requested entry count for the AI draft; the backend clamps to 10..250.
  // Deliberately NOT reset with the draft — it is a per-session preference.
  let draftTarget = 100;
  let generating = false;
  let draftReady = false;
  let draftStateLoaded = false;

  // --- generate-more + manual external-AI flow -----------------------------
  let externalOpen = false;
  let moreOpen = false;
  let moreFor = 'draft';
  let moreMax = 250;
  let moreTarget = 50;

  // The 250 budget the counter shows is the FLATTENED term count (canonical
  // terms + variants), so "generate more" must be bounded by that same
  // number. Bounding by entry count would promise additions the budget
  // cannot hold (44 flat terms + 225 new entries ≠ 250).
  $: draftFlatRemaining = Math.max(0, MAX_TERMS - glossaryBudget(draft?.entries || []).terms);
  $: templateFlatRemaining = Math.max(0, MAX_TERMS - glossaryBudget(selectedTemplate?.terms || []).terms);

  // The prompt-budget cut line for every hub-mode editor: rows beyond it
  // render dimmed with a crossed eye (the meeting-mode editor is exempt —
  // its real prompt combines the global and meeting lists).
  $: draftIncluded = new Set(glossaryBudget(draft?.entries || []).included.map((t) => t.toLowerCase()));
  $: globalIncluded = new Set(glossaryBudget($settings.glossary || []).included.map((t) => t.toLowerCase()));
  $: templateIncluded = new Set(glossaryBudget(selectedTemplate?.terms || []).included.map((t) => t.toLowerCase()));
  // An already-overflowing draft leaves no room for "generate more": new
  // terms would not reach the model either.
  $: draftBudgetFull = draft ? glossaryBudget(draft.entries).truncated : false;
  $: templateBudgetFull = selectedTemplate
    ? glossaryBudget(selectedTemplate.terms || []).truncated
    : false;

  // The external-AI button stays enabled; an empty description lights the
  // description field up in the danger color instead of dead-ending the
  // click on a disabled control.
  let descInvalid = false;
  $: if (descInvalid && draftDescription.trim()) descInvalid = false;

  function openExternal() {
    if (!draftDescription.trim()) {
      descInvalid = true;
      return;
    }
    descInvalid = false;
    externalOpen = true;
  }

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

  async function generateDraft(append = false) {
    if (generating) return;
    // Appending cannot lose the existing draft, so the dirty confirm only
    // guards a full regeneration that would replace it.
    if (!append && draft && draftIsDirty(draft)) {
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
      const result = await call(
        'generate_glossary_draft',
        draftDescription,
        append ? moreTarget : draftTarget,
        append ? draft.entries : undefined,
      );
      if (!result?.ok) {
        showToast($msg(result.error), 'error');
        return;
      }
      if (append) {
        // normalize keeps the first occurrence of every term, so existing
        // entries keep their position and duplicate newcomers are dropped.
        draft = {
          ...draft,
          entries: normalizeTemplateEntries([...(draft.entries || []), ...(result.entries || [])]),
        };
      } else {
        draft = { entries: result.entries || [], saved: null };
        // Suggest a name from the description; an explicit user name survives.
        if (!draftName.trim()) {
          draftName = draftDescription.replace(/\s+/g, ' ').trim().slice(0, 64);
        }
      }
      section = 'draft';
      showToast($t('glossary.draftGenerated'), 'ok');
    } finally {
      // The bridge call performs a network round-trip and can reject; the
      // Generate button must never stay disabled for the dialog's lifetime.
      generating = false;
    }
  }

  function applyExternalEntries(entries) {
    const incoming = normalizeTemplateEntries(entries || []);
    if (!incoming.length) return;
    if (draft) {
      draft = {
        ...draft,
        entries: normalizeTemplateEntries([...(draft.entries || []), ...incoming]),
      };
    } else {
      draft = { entries: incoming, saved: null };
      if (!draftName.trim()) {
        draftName = draftDescription.replace(/\s+/g, ' ').trim().slice(0, 64);
      }
    }
    section = 'draft';
    showToast($t('glossary.draftGenerated'), 'ok');
  }

  function openMore(forWhat) {
    moreFor = forWhat;
    const flatRemaining = forWhat === 'draft'
      ? draftFlatRemaining
      : templateFlatRemaining;
    moreMax = Math.max(10, flatRemaining);
    moreTarget = Math.min(moreTarget, moreMax);
    moreOpen = true;
  }

  async function generateMore() {
    moreOpen = false;
    if (moreFor === 'template') await generateTemplateMore();
    else await generateDraft(true);
  }

  // "Generate more" for a saved template: the template name is the domain
  // description, fresh entries append to the stored terms through the
  // regular save path (first occurrence wins, so existing terms keep their
  // position).
  async function generateTemplateMore() {
    if (!selectedTemplate || generating) return;
    generating = true;
    try {
      const result = await call(
        'generate_glossary_draft',
        selectedTemplate.name,
        moreTarget,
        selectedTemplate.terms,
      );
      if (!result?.ok) {
        showToast($msg(result.error), 'error');
        return;
      }
      await saveTemplate(
        normalizeTemplateEntries([...(selectedTemplate.terms || []), ...(result.entries || [])]),
      );
      showToast($t('glossary.draftGenerated'), 'ok');
    } finally {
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
            class:desc-invalid={descInvalid}
            rows="3"
            bind:value={draftDescription}
            maxlength="500"
            disabled={locked || generating}
          ></textarea>
        </label>
        <label class="draft-field">
          <span>{$t('glossary.draftTarget')}</span>
          <span class="draft-target">
            <input
              type="range"
              min="10"
              max="250"
              step="5"
              bind:value={draftTarget}
              disabled={locked || generating}
              aria-label={$t('glossary.draftTarget')}
            />
            <span class="draft-target-value">{draftTarget}</span>
          </span>
        </label>
        <button
          class="btn btn-ghost hub-new"
          on:click={() => generateDraft()}
          disabled={locked || generating || !draftReady}
          title={draftReady ? $t('glossary.generateHint') : $t('glossary.draftNotReady')}
        >
          {#if generating}<span class="spinner spin" aria-hidden="true"></span>{/if}
          <Sparkles size={15} />{$t('glossary.generate')}
        </button>
        <button
          class="btn btn-ghost hub-new"
          on:click={openExternal}
          disabled={locked || generating}
          title={$t('glossary.externalHint')}
        >
          <ClipboardList size={15} />{$t('glossary.draftExternal')}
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
          <header class="hub-editor-head draft-head">
            <span class="eyebrow strong">{$t('glossary.generate')}</span>
            <span class="draft-head-actions">
              <button
                type="button"
                class="btn btn-ghost draft-more"
                on:click={() => openMore('draft')}
                disabled={locked || generating || !draftReady || draftFlatRemaining < 10 || draftBudgetFull}
                title={draftBudgetFull
                  ? $t('glossary.counterTruncated')
                  : $t('glossary.generateMore')}
              ><Sparkles size={14} />{$t('glossary.generateMore')}</button>
              <button
                type="button"
                class="btn btn-primary draft-save"
                on:click={saveDraft}
                disabled={locked}
              >{$t('glossary.draftSave')}</button>
            </span>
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
              includedTerms={draftIncluded}
              on:change={(event) => (draft = { ...draft, entries: event.detail })}
            />
          {/key}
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
              includedTerms={globalIncluded}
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
              class="btn btn-ghost"
              on:click={() => openMore('template')}
              disabled={locked || generating || !draftReady || templateFlatRemaining < 10 || templateBudgetFull}
              title={templateBudgetFull
                ? $t('glossary.counterTruncated')
                : $t('glossary.generateMore')}
            ><Sparkles size={14} />{$t('glossary.generateMore')}</button>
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
              includedTerms={templateIncluded}
              on:change={(event) => saveTemplate(event.detail)}
            />
          {/key}
        {/if}
      </section>
    </div>
  </Dialog>
  {#if externalOpen}
    <GlossaryExternalDraftDialog
      description={draftDescription}
      target={draftTarget}
      zIndex={110}
      onClose={() => (externalOpen = false)}
      on:imported={(event) => applyExternalEntries(event.detail)}
    />
  {/if}
  {#if moreOpen}
    <Dialog
      title={$t('glossary.generateMore')}
      subtitle={$t('glossary.generateMoreCount', { max: moreMax })}
      onClose={() => (moreOpen = false)}
      size="md"
      zIndex={110}
    >
      <label class="draft-field">
        <span class="draft-target">
          <input
            type="range"
            min="10"
            max={moreMax}
            step="5"
            bind:value={moreTarget}
            disabled={generating}
          />
          <span class="draft-target-value">{moreTarget}</span>
        </span>
      </label>
      <button
        slot="footer"
        type="button"
        class="btn btn-primary"
        on:click={generateMore}
        disabled={generating}
      >{#if generating}<span class="spinner spin" aria-hidden="true"></span>{/if}{$t('glossary.generate')}</button>
    </Dialog>
  {/if}
{/if}

<style>
  .hub { display: grid; grid-template-columns: 230px 1fr; flex: 1; min-height: 0; }
  .hub-list {
    display: flex; flex-direction: column; gap: 6px;
    padding: 12px; border-right: 1px solid var(--border);
    overflow-y: auto; overscroll-behavior: contain; min-height: 0;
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
  .hub-item:active { color: var(--accent-ink); }
  .hub-item.active {
    border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
    color: var(--text);
    background: color-mix(in srgb, var(--accent) 7%, transparent);
  }
  .hub-empty { margin: 2px 0; }
  .hub-editor {
    display: flex; flex-direction: column; gap: 8px;
    padding: 12px; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
  }
  .hub-editor-head { display: flex; align-items: center; gap: 8px; }
  .hub-name { flex: 1; min-width: 0; }
  .draft-head { justify-content: space-between; }
  .draft-head-actions { display: flex; align-items: center; gap: 6px; }
  .draft-save { padding: 5px 12px; }
  .draft-more { padding: 5px 10px; }
  .draft-field { display: flex; flex-direction: column; gap: 4px; }
  .draft-field span { font-size: 12px; color: var(--text-dim); }
  /* Empty-description nudge: the danger border + soft halo mirrors the
     focus-halo recipe, so the state is unmistakable but not alarming. */
  .desc-invalid {
    border-color: var(--danger-border);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger-border) 25%, transparent);
  }
  .draft-target { display: flex; align-items: center; gap: 8px; }
  .draft-target input[type="range"] { flex: 1; }
  .draft-target-value {
    font-variant-numeric: tabular-nums;
    min-width: 3ch; text-align: right;
    font-size: var(--font-size-caption); color: var(--text);
  }
  .hub-desc textarea { resize: vertical; min-height: 56px; }
  /* Geometry only: the rotation comes from the shared .spin recipe, so the
     app-wide Animations-off kill list re-enables this loader like every
     other (the frozen custom keyframe used to leave an unreadable state). */
  .spinner {
    width: 13px; height: 13px; flex: none;
    border: 2px solid color-mix(in srgb, var(--text-dim) 40%, transparent);
    border-top-color: var(--text);
    border-radius: 50%;
  }
</style>
