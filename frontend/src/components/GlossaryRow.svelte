<script>
  import { BookOpen, Layers3 } from 'lucide-svelte';
  import { meetingGlossary, glossaryTemplates, settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { glossaryBudget } from '../lib/glossary.js';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import GlossaryHubDialog from './GlossaryHubDialog.svelte';
  import TemplatePickerDialog from './TemplatePickerDialog.svelte';

  // The next recording's glossary is a capture setting like the language, so
  // it lives in the Capture module as one row: the term count opens the hub
  // (meeting list, add/edit), the layers button seeds the list from a stored
  // template through ``apply_glossary_template``.
  export let disabled = false;

  // The counter reflects the prompt the next transcription will actually use:
  // global terms first, then this meeting's terms.
  $: entries = [...($settings.glossary || []), ...$meetingGlossary];
  $: terms = glossaryBudget(entries).terms;

  let editorOpen = false;
  let pickerOpen = false;

  async function pickTemplate(template) {
    pickerOpen = false;
    const result = await call('apply_glossary_template', template.name);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    meetingGlossary.set(result.meeting_glossary || []);
    showToast($t('recorder.templateApplied', { name: template.name }), 'ok');
  }
</script>

<div class="field">
  <span class="eyebrow">{$t('recorder.glossaryTitle')}</span>
  <div class="glossary-row">
    <button
      class="glossary-open"
      type="button"
      {disabled}
      on:click={() => (editorOpen = true)}
      aria-label={$t('glossary.edit')}
      title={$t('glossary.edit')}
    >
      <BookOpen size={14} aria-hidden="true" />
      <span class="label">{terms ? '' : $t('glossary.placeholder')}</span>
      {#if terms}<GlossaryCounter {entries} compact />{/if}
    </button>
    <button
      class="btn btn-icon btn-ghost glossary-template"
      type="button"
      {disabled}
      on:click={() => (pickerOpen = true)}
      aria-label={$t('recorder.templateTitle')}
      title={$t('recorder.templateTitle')}
    ><Layers3 size={15} /></button>
  </div>
</div>

<GlossaryHubDialog
  mode="meeting"
  open={editorOpen}
  onClose={() => (editorOpen = false)}
/>
<TemplatePickerDialog
  open={pickerOpen}
  title={$t('recorder.templateTitle')}
  subtitle={$t('recorder.templateHint')}
  templates={$glossaryTemplates}
  onSelect={pickTemplate}
  onClose={() => (pickerOpen = false)}
/>

<style>
  .glossary-row { display: flex; gap: 6px; min-width: 0; }
  .glossary-open {
    flex: 1; min-width: 0; min-height: 32px; padding: 0 10px;
    display: flex; align-items: center; gap: 8px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--bg-elev-2); color: var(--text); text-align: left;
    font-size: var(--font-size-control);
  }
  .glossary-open:hover:not(:disabled) { border-color: var(--accent); }
  .glossary-open:disabled { opacity: 0.45; }
  .glossary-open :global(svg) { flex: 0 0 auto; color: var(--text-dim); }
  .label { color: var(--text-dim); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .label:empty { display: none; }
  .glossary-open :global(.glossary-counter) { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }
  .glossary-template { flex: 0 0 32px; width: 32px; min-height: 32px; padding: 0; color: var(--text-dim); }
</style>
