<script>
  import { createEventDispatcher } from 'svelte';
  import { Copy } from 'lucide-svelte';
  import { call, showToast } from '../lib/bridge.js';
  import { msg, t } from '../lib/i18n.svelte.js';
  import Dialog from './Dialog.svelte';
  import { announce } from '../lib/feedback.js';

  // Manual external-AI draft flow: the app shows the paste-ready prompt,
  // the user runs it through ANY external AI and pastes the JSON answer
  // back; parsing is local (offline). A failed parse shows the raw error
  // text with a copy button so it can be pasted back into the external AI
  // together with its JSON for a fix — no provider involved at any step.
  export let description = '';
  export let target = 100;
  export let zIndex = 110;
  export let onClose = null;

  const dispatch = createEventDispatcher();

  let prompt = '';
  let promptLoaded = false;
  let paste = '';
  let importing = false;
  let errorMessage = '';
  let errorDetail = '';

  // A JS constant: a literal brace in a Svelte attribute would parse as an
  // interpolation.
  const PASTE_PLACEHOLDER = '{"entries": [{"term": "…", "variants": ["…"]}]}';

  // The parent renders this component only while the flow is active, so the
  // prompt is built fresh with the current description and target.
  buildPrompt();

  async function buildPrompt() {
    const result = await call('get_glossary_draft_prompt', description, target);
    if (result?.ok) {
      prompt = result.prompt;
    } else {
      showToast($msg(result.error), 'error');
      onClose?.();
      return;
    }
    promptLoaded = true;
  }

  async function copyText(value) {
    try {
      await navigator.clipboard.writeText(value);
      showToast($t('glossary.externalCopied'), 'ok');
    } catch {
      showToast($t('glossary.externalCopyFailed'), 'error');
    }
  }

  async function importDraft() {
    if (importing || !paste.trim()) return;
    importing = true;
    errorMessage = '';
    errorDetail = '';
    try {
      const result = await call('import_glossary_draft', paste);
      if (result?.ok) {
        dispatch('imported', result.entries || []);
        onClose?.();
        return;
      }
      errorMessage = result?.error ? $msg(result.error) : '';
      errorDetail = String(result?.detail || '');
      announce(errorMessage || { key: 'error.draftImportFailed' }, { urgent: true, channel: 'glossary-import' });
    } finally {
      importing = false;
    }
  }
</script>

<Dialog
  title={$t('glossary.draftExternal')}
  subtitle={$t('glossary.externalHint')}
  {onClose}
  size="lg"
  {zIndex}
>
  <div class="ext">
    <div class="ext-field">
      <div class="ext-field-head">
        <span class="ext-label">{$t('glossary.externalPromptLabel')}</span>
        <button
          type="button"
          class="btn btn-ghost ext-copy"
          on:click={() => copyText(prompt)}
          disabled={!prompt}
        ><Copy size={14} />{$t('glossary.externalCopy')}</button>
      </div>
      <textarea
        class="input ext-area"
        rows="10"
        readonly
        aria-label={$t('glossary.externalPromptLabel')}
        value={prompt}
      ></textarea>
    </div>
    <div class="ext-field">
      <span class="ext-label">{$t('glossary.externalPaste')}</span>
      <textarea
        class="input ext-area"
        rows="9"
        bind:value={paste}
        placeholder={PASTE_PLACEHOLDER}
        aria-label={$t('glossary.externalPaste')}
      ></textarea>
    </div>
    {#if errorMessage || errorDetail}
      <div class="ext-error notice danger">
        <span class="ext-error-title">{errorMessage || $t('error.draftImportFailed')}</span>
        <span class="ext-label">{$t('glossary.externalErrorHint')}</span>
        {#if errorDetail}
          <textarea class="input ext-area" rows="2" readonly value={errorDetail}></textarea>
          <button
            type="button"
            class="btn btn-ghost ext-copy"
            on:click={() => copyText(errorDetail)}
          ><Copy size={14} />{$t('glossary.externalCopy')}</button>
        {/if}
      </div>
    {/if}
  </div>
  <button slot="footer" type="button" class="btn btn-primary" on:click={importDraft} disabled={importing || !paste.trim()}>
    {$t('glossary.externalImport')}
  </button>
</Dialog>

<style>
  .ext { display: flex; flex-direction: column; gap: 14px; }
  .ext-field { display: flex; flex-direction: column; gap: 6px; }
  .ext-field-head { display: flex; align-items: center; justify-content: space-between; }
  .ext-label { font-size: 12px; color: var(--text-dim); }
  .ext-area {
    width: 100%;
    box-sizing: border-box;
    min-height: 44px;
    padding: 8px 10px;
    resize: vertical;
    font-family: var(--font-mono, ui-monospace, 'Cascadia Mono', monospace);
    font-size: 12px;
    line-height: 1.5;
  }
  .ext-copy { padding: 3px 10px; }
  .ext-error {
    display: flex; flex-direction: column; gap: 6px;
    padding: 10px;
    overflow-wrap: anywhere;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
  }
  .ext-error-title { color: var(--text); font-size: var(--font-size-caption); }
</style>
