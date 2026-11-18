<script>
  import Dialog from './Dialog.svelte';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import GlossaryBudget from './GlossaryBudget.svelte';
  import GlossaryEditor from './GlossaryEditor.svelte';
  import GlossaryExternalDraftDialog from './GlossaryExternalDraftDialog.svelte';
  import { BookOpen, ClipboardList, Layers3, Plus, Sparkles, Trash2 } from 'lucide-svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import {
    glossaryTemplates, meetingGlossary, recState, settings, openSettingsAt,
    transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import {
    MAX_TEMPLATE_NAME_CHARS,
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

  // Drafting needs an AI provider: point at its settings, leaving the hub
  // first (it can sit above Settings).
  function openAiSettings() {
    onClose?.();
    openSettingsAt('ai');
  }

  let section = 'global';
  let listQuery = '';
  // Bumped on a rejected save so the editor remounts and re-reads the
  // persisted list instead of keeping the rejected draft on screen.
  let editorRevision = 0;
  // One in-flight hub mutation at a time. While the AI generates or a save
  // round-trips the list, the name field, and the editors are disabled, so a
  // late response cannot overwrite newer edits — and "generate more" always
  // merges the snapshot it started with, never whatever the pane shows when
  // the answer lands. Reset in every finally.
  let saving = false;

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
  $: busy = generating || saving;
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
    if (saving) return;
    const previous = $settings.glossary || [];
    const normalized = normalizeTemplateEntries(values);
    saving = true;
    settings.update((state) => ({ ...state, glossary: normalized }));
    try {
      const result = await call('set_glossary', normalized);
      if (!result?.ok) {
        settings.update((state) => ({ ...state, glossary: previous }));
        showToast($msg(result.error), 'error');
        editorRevision += 1;
        return;
      }
      settings.update((state) => ({ ...state, glossary: result.glossary }));
    } catch (error) {
      settings.update((state) => ({ ...state, glossary: previous }));
      showBridgeError(error);
      editorRevision += 1;
    } finally {
      saving = false;
    }
  }

  // Save one template's terms. The target name is scoped BEFORE the await, so
  // a slow response can never touch a template the user has since switched
  // to; generate-more passes its own snapshot name. Resolves to the bridge
  // result on success and null on a rejected save (error toast already
  // shown), so callers only announce what actually saved.
  async function saveTemplate(values, name = null) {
    if (saving) return null;
    const targetName = name || (selectedTemplate && selectedTemplate.name);
    if (!targetName) return null;
    saving = true;
    try {
      const result = await call('save_glossary_template', targetName, values);
      if (!result?.ok) {
        showToast($msg(result.error), 'error');
        editorRevision += 1;
        return null;
      }
      return result;
    } catch (error) {
      showBridgeError(error);
      editorRevision += 1;
      return null;
    } finally {
      saving = false;
    }
  }

  // A save/create under an existing (case-insensitive) name replaces that
  // template through save_glossary_template, so the replace goes through the
  // themed confirm first, naming the affected template. A cancel means
  // nothing was written: the draft (or the existing template) stays exactly
  // as it was.
  async function confirmTemplateOverwrite(name) {
    return Boolean(await confirmDialog({
      title: $t('glossary.overwriteTemplateTitle'),
      message: $t('glossary.overwriteTemplateMessage', { name }),
      confirmLabel: $t('glossary.overwriteTemplateConfirm'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    }));
  }

  function showBridgeError(error) {
    showToast($msg({
      key: 'error.unexpected', params: { message: String(error?.message || error) },
    }), 'error');
  }

  async function saveNewTemplate(name, entries) {
    if (saving || generating) return null;
    saving = true;
    try {
      // The backend owns normalized Unicode name identity. Its refusal is
      // non-mutating; even a Straße/STRASSE collision needs confirmation.
      let result = await call('save_glossary_template', name, entries, false);
      if (!result?.ok && result?.existing_name) {
        if (!(await confirmTemplateOverwrite(result.existing_name))) return null;
        result = await call('save_glossary_template', name, entries, true);
      }
      if (!result?.ok) {
        showToast($msg(result?.error), 'error');
        return null;
      }
      return result;
    } catch (error) {
      showBridgeError(error);
      return null;
    } finally {
      saving = false;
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
      maxlength: MAX_TEMPLATE_NAME_CHARS,
    });
    if (!name) return;
    const result = await saveNewTemplate(name, []);
    if (!result) return;
    // The backend cleans the name (" ".join(split), 64-char cap); select the
    // stored spelling so whitespace runs cannot blank the editor pane.
    section = result.template?.name || name;
    showToast($t('templates.created'), 'ok');
  }

  async function renameTemplate(event) {
    if (!selectedTemplate) return;
    // currentTarget is only valid during dispatch — capture the field before
    // any await (the failure path restores it).
    const input = event.currentTarget;
    const currentName = selectedTemplate.name;
    const newName = (input.value || '').trim();
    if (saving || generating) {
      input.value = currentName;
      return;
    }
    if (!newName || newName === currentName) {
      input.value = currentName;
      return;
    }
    saving = true;
    let result;
    try {
      result = await call('rename_glossary_template', currentName, newName);
    } catch (error) {
      input.value = currentName;
      showBridgeError(error);
      return;
    } finally {
      saving = false;
    }
    if (!result?.ok) {
      input.value = currentName;
      showToast($msg(result.error), 'error');
      return;
    }
    // The backend cleans the new name; use the stored spelling for the
    // selection so the editor pane cannot go blank mid-session.
    section = result.template?.name || newName;
  }

  async function deleteTemplate() {
    if (!selectedTemplate) return;
    const name = selectedTemplate.name;
    const confirmed = await confirmDialog({
      title: $t('templates.deleteTitle'),
      message: $t('templates.deleteMessage', { name }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    saving = true;
    let result;
    try {
      result = await call('delete_glossary_template', name);
    } catch (error) {
      showBridgeError(error);
      return;
    } finally {
      saving = false;
    }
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
  // position). Name AND terms are snapshotted before the AI await: the save
  // targets that exact template (a mid-flight list refresh or selection
  // change cannot redirect or drop the generated terms), and the newcomers
  // merge onto that snapshot rather than onto whatever the pane shows when
  // the answer lands. The success toast fires only after the save actually
  // succeeded — a failed save already reported its own error.
  async function generateTemplateMore() {
    if (!selectedTemplate || generating || saving) return;
    const targetName = selectedTemplate.name;
    const targetTerms = normalizeTemplateEntries(selectedTemplate.terms || []);
    generating = true;
    try {
      const result = await call(
        'generate_glossary_draft',
        targetName,
        moreTarget,
        targetTerms,
      );
      if (!result?.ok) {
        showToast($msg(result.error), 'error');
        return;
      }
      const merged = normalizeTemplateEntries([
        ...targetTerms,
        ...(result.entries || []),
      ]);
      if (await saveTemplate(merged, targetName)) {
        showToast($t('glossary.draftGenerated'), 'ok');
      }
    } catch (error) {
      showBridgeError(error);
    } finally {
      generating = false;
    }
  }

  async function saveDraft() {
    if (!draft || saving) return;
    const name = draftName.trim();
    if (!name) {
      showToast($t('glossary.draftName'), 'info');
      return;
    }
    // An existing (case-insensitive) name would be replaced by this save —
    // confirm first, naming the template; a cancel keeps the draft intact.
    const entries = draft.entries;
    const result = await saveNewTemplate(name, entries);
    if (!result) return;
    draft = { ...draft, saved: entries };
    section = result.template?.name || name;
    resetDraft();
    showToast($t('templates.created'), 'ok');
  }
</script>

{#if open && mode === 'meeting'}
  <Dialog
    title={$t('recorder.glossaryTitle')}
    subtitle={$t('recorder.glossaryHint')}
    size="wide"
    onClose={onClose}
    closeAriaLabel={$t('glossary.close')}
  >
    <BookOpen slot="icon" size={20} />
    <div class="meeting-glossary">
      {#if meetingCounterEntries.length > 0}
        <GlossaryBudget entries={meetingCounterEntries} />
      {/if}
      <GlossaryEditor
        values={$meetingGlossary}
        placeholder={$t('glossary.placeholder')}
        ariaLabel={$t('recorder.glossaryTitle')}
        disabled={locked}
        intro={true}
        on:change={(event) => meetingGlossary.set(event.detail)}
      />
    </div>
    <button slot="footer" type="button" class="btn btn-ghost" on:click={onClose}>{$t('glossary.done')}</button>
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
          disabled={locked || generating}
        />
        <button class="btn btn-ghost hub-new" on:click={createTemplate} disabled={locked || busy}>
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
          <span class="hint hub-empty">
            {$t('glossary.draftNotReady')}
            <button type="button" class="link-inline" on:click={openAiSettings}>{$t('keys.openAiSettings')}</button>
          </span>
        {:else}
          <span class="hint hub-empty">{$t('glossary.generateHint')}</span>
        {/if}
        {#if draft}
          <button
            class="hub-item"
            class:active={section === 'draft'}
            on:click={() => (section = 'draft')}
            disabled={locked || generating}
          ><Sparkles size={15} />{$t('glossary.generate')}</button>
        {/if}
        <button
          class="hub-item"
          class:active={section === 'global'}
          on:click={() => (section = 'global')}
          disabled={locked || generating}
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
            disabled={locked || generating}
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
                disabled={locked || busy || !draftReady || draftFlatRemaining < 10 || draftBudgetFull}
                title={draftBudgetFull
                  ? $t('glossary.counterTruncated')
                  : $t('glossary.generateMore')}
              ><Sparkles size={14} />{$t('glossary.generateMore')}</button>
              <button
                type="button"
                class="btn btn-primary draft-save"
                on:click={saveDraft}
                disabled={locked || busy}
              >{$t('glossary.draftSave')}</button>
            </span>
          </header>
          <label class="draft-field">
            <span>{$t('glossary.draftName')}</span>
            <input
              class="input text-input"
              bind:value={draftName}
              placeholder={$t('templates.namePlaceholder')}
              maxlength={MAX_TEMPLATE_NAME_CHARS}
              disabled={locked || busy}
            />
          </label>
          <GlossaryCounter entries={draft.entries} />
          {#key `draft-${editorRevision}`}
            <GlossaryEditor
              values={draft.entries}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('glossary.draftName')}
              disabled={locked || busy}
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
              disabled={locked || busy}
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
              maxlength={MAX_TEMPLATE_NAME_CHARS}
              disabled={locked || busy}
            />
            <button
              class="btn btn-ghost"
              on:click={() => openMore('template')}
              disabled={locked || busy || !draftReady || templateFlatRemaining < 10 || templateBudgetFull}
              title={templateBudgetFull
                ? $t('glossary.counterTruncated')
                : $t('glossary.generateMore')}
            ><Sparkles size={14} />{$t('glossary.generateMore')}</button>
            <button
              class="btn btn-icon danger"
              on:click={deleteTemplate}
              aria-label={$t('templates.delete')}
              disabled={locked || busy}
            ><Trash2 size={15} /></button>
          </header>
          <GlossaryCounter entries={selectedTemplate.terms} />
          {#key `${section}-${editorRevision}`}
            <GlossaryEditor
              values={selectedTemplate.terms}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('templates.termsLabel', { name: selectedTemplate.name })}
              disabled={locked || busy}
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
  .link-inline {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent-ink);
    font: inherit;
    text-decoration: underline;
    text-underline-offset: 2px;
    cursor: pointer;
  }
  .meeting-glossary { display: flex; flex-direction: column; gap: 14px; }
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
  .hub-item:hover:not(:disabled) { color: var(--text); }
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
