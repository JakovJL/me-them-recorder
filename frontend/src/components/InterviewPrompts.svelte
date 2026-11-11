<script>
  import { settings } from '../lib/store.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { FULL_MODES } from '../lib/interview.js';
  import {
    DEFAULT_FORMAT, FORMAT_GROUPS, MAX_FORMAT_CHARS, MAX_FORMAT_NAME, MAX_USER_FORMATS,
    commitFormats, draftFormatFields, findFormat, formatNameError, formatNeedsName, formatStatus, formatTexts,
    isUserFormat, newFormatId, sameTexts, tierFields, userFormatKey,
  } from '../lib/interview-prompts.js';
  import { autosize } from '../lib/autosize.js';
  import Dropdown from './Dropdown.svelte';

  // One answer format at a time: the fields below hold the exact text the app
  // sends for the selected format and Full behavior.
  export let profile;
  export let errors = {};
  export let disabled = false;
  export let capturing = false;

  const STATUS_LAMP = { used: 'ok', selected: 'accent', edited: 'accent' };
  const STATUS_LABEL = {
    used: 'interview.prompts.statusUsed',
    selected: 'interview.prompts.statusSelected',
    edited: 'interview.prompts.statusEdited',
  };

  $: catalog = Array.isArray($settings.interview_answer_presets) ? $settings.interview_answer_presets : [];
  $: library = Array.isArray(profile?.answer_formats) ? profile.answer_formats : [];
  $: key = String(profile?.answer_format ?? DEFAULT_FORMAT);
  $: mode = FULL_MODES.includes(profile?.full_mode) ? profile.full_mode : FULL_MODES[0];
  $: texts = formatTexts(profile?.format_texts);
  $: fields = tierFields(mode);
  $: continues = mode !== 'standalone';
  $: source = findFormat(key, catalog, library);
  $: own = isUserFormat(key) ? source : null;
  $: edited = Boolean(source) && !sameTexts(texts, source);
  $: saved = draftFormatFields($settings.interview_profile, catalog, $settings.interview_answer_formats || []);
  $: status = formatStatus(profile, saved, catalog);
  $: groups = [
    ...FORMAT_GROUPS.map((group) => ({
      label: $t(group.label),
      options: group.ids.filter((id) => findFormat(id, catalog)).map((id) => ({ value: id, label: $t(`interview.prompts.${id}`) })),
    })).filter((group) => group.options.length),
    ...(library.length ? [{
      label: $t('interview.prompts.groupMine'),
      options: library.map((item) => ({ value: userFormatKey(item.id), label: item.name })),
    }] : []),
  ];
  $: name = own ? own.name : $t(`interview.prompts.${key}`);
  $: description = own ? $t('interview.prompts.desc.own') : $t(`interview.prompts.desc.${key}`);
  $: boxes = [
    { id: 'quick', field: fields.quick, label: $t(continues ? 'interview.prompts.quickContinue' : 'interview.prompts.quickAlone') },
    { id: 'full', field: fields.full, label: $t(continues ? 'interview.prompts.fullContinue' : 'interview.prompts.fullAlone') },
    { id: 'shared', field: 'shared', label: $t('interview.prompts.shared'), placeholder: $t('interview.prompts.sharedEmpty') },
  ];
  $: alsoApplied = [
    String(profile?.style ?? '').trim() ? $t('interview.prompts.alsoStyle') : '',
    String(profile?.instructions ?? '').trim() ? $t('interview.prompts.alsoRules') : '',
    ['b1', 'b2'].includes(profile?.english_level) ? $t(`interview.englishLevel.${profile.english_level}`) : '',
  ].filter(Boolean).join(', ');

  function setText(field, value) {
    profile = { ...profile, format_texts: { ...texts, [field]: value } };
  }

  function setMode(next) {
    if (!disabled) profile = { ...profile, full_mode: next };
  }

  async function pick(next) {
    if (disabled || next === key) return;
    const entry = findFormat(next, catalog, library);
    if (!entry) return;
    if (edited) {
      const confirmed = await confirmDialog({
        title: $t('interview.prompts.replaceTitle'),
        message: $t('interview.prompts.replaceBody'),
        confirmLabel: $t('interview.prompts.replaceConfirm'),
      });
      if (confirmed !== true) return;
    }
    profile = { ...profile, answer_format: next, format_texts: formatTexts(entry) };
  }

  function revert() {
    if (!disabled && source) profile = { ...profile, format_texts: formatTexts(source) };
  }

  async function askName(title, initialValue, { message = '', exceptId = '' } = {}) {
    const value = await confirmDialog({
      prompt: true, title, message, initialValue,
      placeholder: $t('interview.prompts.nameLabel'),
      confirmLabel: $t('interview.styleNameSave'),
      cancelLabel: $t('interview.styleNameCancel'),
      maxlength: MAX_FORMAT_NAME,
    });
    if (typeof value !== 'string') return null;
    const error = formatNameError(value, library, exceptId);
    if (error) {
      showToast($t(error, { max: MAX_FORMAT_NAME }), 'error');
      return null;
    }
    return value.trim();
  }

  function hasRoom() {
    if (library.length < MAX_USER_FORMATS) return true;
    showToast($t('interview.prompts.limit', { max: MAX_USER_FORMATS }), 'error');
    return false;
  }

  async function copy() {
    if (disabled || !hasRoom()) return;
    const value = await askName($t('interview.prompts.copyTitle'), $t('interview.prompts.copyName', { name }));
    if (!value) return;
    const id = newFormatId(value, library);
    const entry = { id, name: value, ...texts };
    profile = {
      ...profile, answer_formats: [...library, entry], answer_format: userFormatKey(id), format_texts: formatTexts(entry),
    };
  }

  async function rename() {
    if (disabled || !own) return;
    const value = await askName($t('interview.prompts.renameTitle'), own.name, { exceptId: own.id });
    if (!value || value === own.name) return;
    profile = { ...profile, answer_formats: library.map((item) => (item.id === own.id ? { ...item, name: value } : item)) };
  }

  async function remove() {
    if (disabled || !own) return;
    const confirmed = await confirmDialog({
      title: $t('interview.prompts.deleteTitle', { name: own.name }),
      message: $t('interview.prompts.deleteBody'),
      confirmLabel: $t('interview.prompts.delete'),
      danger: true,
    });
    if (confirmed !== true) return;
    profile = {
      ...profile,
      answer_formats: library.filter((item) => item.id !== own.id),
      answer_format: DEFAULT_FORMAT,
      format_texts: formatTexts(findFormat(DEFAULT_FORMAT, catalog)),
    };
  }

  // Called by the dialog's Save. Null means the user stepped back.
  export async function commitForSave() {
    let formatName = '';
    if (formatNeedsName(profile, catalog)) {
      if (!hasRoom()) return null;
      formatName = await askName(
        $t('interview.prompts.nameForEdited'),
        $t('interview.prompts.defaultOwnName', { name }),
        { message: $t('interview.prompts.nameForEditedBody') },
      );
      if (!formatName) return null;
    }
    return commitFormats(profile, catalog, formatName);
  }
</script>

<div class="format-editor">
  <header class="head">
    <h3 class="title">{$t('interview.prompts.title')}</h3>
    {#if capturing}<p class="hint note" role="note">{$t('knowledge.nextSession')}</p>{/if}
    {#if !catalog.length}<p class="hint" role="note">{$t('interview.prompts.catalogUnavailable')}</p>{/if}
  </header>

  <div class="block">
    <label class="label" for="interview-answer-format">{$t('interview.prompts.format')}</label>
    <div class="format-row">
      <div class="format-pick">
        <Dropdown
          id="interview-answer-format"
          value={key}
          options={groups}
          {disabled}
          ariaLabel={$t('interview.prompts.format')}
          on:change={(e) => pick(e.detail)}
        />
      </div>
      <span class="status" role="status"><i class="lamp {STATUS_LAMP[status]}" aria-hidden="true"></i>{$t(STATUS_LABEL[status])}</span>
    </div>
    <p class="hint">{description}</p>
  </div>

  <div class="block">
    <span class="label" id="interview-full-mode-label">{$t('interview.prompts.fullMode')}</span>
    <div class="seg-control full-mode" role="group" aria-labelledby="interview-full-mode-label">
      {#each FULL_MODES as value (value)}
        <button type="button" aria-pressed={mode === value} {disabled} on:click={() => setMode(value)}>{$t(`interview.prompts.${value}`)}</button>
      {/each}
    </div>
    <p class="hint">{$t(`interview.prompts.${mode}Hint`)} {$t(continues ? 'interview.prompts.continueNoQuick' : 'interview.prompts.standaloneNoQuick')}</p>
  </div>

  {#each boxes as box (box.id)}
    {@const error = errors[`format_${box.field}`]}
    <div class="block">
      <div class="box-head">
        <label class="label" for={`interview-format-${box.id}`}>{box.label}</label>
        <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: texts[box.field].length, max: MAX_FORMAT_CHARS })}</small>
      </div>
      <textarea
        id={`interview-format-${box.id}`}
        class="input editor focus-halo"
        value={texts[box.field]}
        placeholder={box.placeholder ?? ''}
        {disabled}
        spellcheck="false"
        maxlength={MAX_FORMAT_CHARS + 500}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `interview-format-${box.id}-error` : undefined}
        data-interview-invalid={Boolean(error)}
        use:autosize={texts[box.field]}
        on:input={(e) => setText(box.field, e.currentTarget.value)}
      ></textarea>
      {#if error}<p class="hint danger" id={`interview-format-${box.id}-error`} role="alert">{$msg(error)}</p>{/if}
    </div>
  {/each}

  <div class="actions">
    {#if edited}<button class="link" type="button" {disabled} on:click={revert}>{$t('interview.prompts.revert')}</button>{/if}
    <button class="link" type="button" {disabled} on:click={copy}>{$t('interview.prompts.copy')}</button>
    {#if own}
      <button class="link" type="button" {disabled} on:click={rename}>{$t('interview.prompts.rename')}</button>
      <button class="link" type="button" {disabled} on:click={remove}>{$t('interview.prompts.delete')}</button>
    {/if}
  </div>
  {#if alsoApplied}<p class="hint also">{$t('interview.prompts.alsoApplied', { items: alsoApplied })}</p>{/if}
</div>

<style>
  .format-editor { display: flex; flex-direction: column; gap: 12px; padding: 0 2px 12px 0; }
  .head { padding-right: 40px; }
  .title { margin: 0; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .note { margin: 4px 0 0; color: var(--warning-text); }
  .block { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .block .hint { margin: 0; }
  .label { font-size: var(--font-size-control); color: var(--text-dim); }
  .format-row { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .format-pick { flex: 0 1 280px; min-width: 0; }
  .status {
    display: inline-flex; align-items: center; gap: 6px; margin-left: auto; white-space: nowrap;
    font-size: var(--font-size-control); color: var(--text);
  }
  .seg-control.full-mode { display: flex; }
  .seg-control.full-mode button { flex: 1 1 0; min-width: 0; white-space: normal; line-height: var(--line-height-tight); }
  .box-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .counter { font-family: var(--font-mono); font-variant-numeric: tabular-nums; white-space: nowrap; }
  /* As tall as its text: the whole prompt is on screen and the pane is the
     only scroller (the autosize action covers engines without field-sizing). */
  .editor {
    display: block; width: 100%; box-sizing: border-box; min-height: 72px; resize: none;
    field-sizing: content; overflow: hidden; flex: none;
    font: inherit; font-size: var(--font-size-control); line-height: var(--line-height-body);
  }
  .editor[aria-invalid="true"] { border-color: var(--danger-border); }
  .danger { color: var(--danger-text); }
  .actions { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: var(--font-size-control); }
  .link {
    display: inline-flex; align-items: center; padding: 0; border: 0; background: none;
    color: var(--accent-ink); font: inherit; text-decoration: underline; cursor: pointer;
  }
  .link:disabled { opacity: 0.5; cursor: default; }
  .also { margin: 0; }
</style>
