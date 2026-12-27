<script>
  // Sharing one meeting (OUT-008): pick the files, copy them to the Windows
  // clipboard in one go, paste them into a chat. The window stays open after
  // copying and says what was copied and what to press next. The call link has
  // its own button, because a chat that receives files drops the text.
  import { afterUpdate, createEventDispatcher, onDestroy, onMount, tick } from 'svelte';
  import { Check, Copy, FileHeadphone, FileText, FolderOpen, Link, Loader2, Pencil, Video, X } from 'lucide-svelte';
  import { shareJob, sharePanelOpen } from '../lib/store.js';
  import { locale, msg, nt, t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';
  import {
    SHARE_FORMATS, availableKinds, cancelShare, clearShareJob, copyMeetingLink, isMeetLink,
    loadShareChoice, loadShareInfo, pickFormat, pickKinds, saveMeetingLink, saveShareChoice,
    shareFiles, shortLink, sizeOf,
  } from '../lib/share.js';

  export let stem;

  const dispatch = createEventDispatcher();
  const LABELS = {
    recording: ['share.recording', 'share.recordingNote'],
    summary: ['workspace.summary', 'share.summaryNote'],
    transcript: ['workspace.transcript', 'share.transcriptNote'],
    questions: ['share.questions', ''],
  };
  const FORMAT_NOTES = { mp3: 'share.formatMp3', flac: 'share.formatFlac', wav: 'share.formatWav' };

  let root;
  let info = null;
  let choice = loadShareChoice();
  let picked = [];
  let format = 'mp3';

  async function load() {
    const wanted = stem;
    let reply;
    try {
      reply = await loadShareInfo(wanted);
    } catch (error) {
      reply = { ok: false, error: { key: 'error.unexpected', params: { message: error?.message || String(error) } } };
    }
    if (wanted !== stem) return;
    info = reply;
    picked = pickKinds(choice, availableKinds(info));
    format = pickFormat(choice, info);
  }
  onMount(() => {
    sharePanelOpen.set(true);
    clearShareJob();
    load();
    root?.focus({ preventScroll: true });
  });
  onDestroy(() => {
    sharePanelOpen.set(false);
    clearShareJob();
    clearTimeout(copiedTimer);
  });

  // A pressed button can leave with its state (Copy, Add): the focus stays in
  // the window, so Escape keeps closing it.
  afterUpdate(() => {
    if (document.activeElement === document.body) root?.focus({ preventScroll: true });
  });

  $: kinds = availableKinds(info);
  // Only this window's own job is shown here; a chip's job has its toast.
  $: job = $shareJob?.stem === stem && $shareJob?.origin === 'panel' ? $shareJob : null;
  $: running = job?.state === 'running';
  $: done = job?.state === 'done' && job.action === 'copy';
  $: files = done && Array.isArray(job.files) ? job.files : [];
  $: pasteHint = $t('share.pasteHint', { keys: '\u0000' }).split('\u0000');

  function toggle(kind) {
    picked = picked.includes(kind) ? picked.filter((item) => item !== kind) : kinds.filter((item) => item === kind || picked.includes(item));
    choice = { ...choice, [kind]: picked.includes(kind) };
    saveShareChoice(choice);
  }
  function setFormat(value) {
    format = value;
    choice = { ...choice, format: value };
    saveShareChoice(choice);
  }
  function run(action) {
    if (!running) shareFiles(stem, picked, format, action, 'panel');
  }
  async function again() {
    clearShareJob();
    load(); // the recording is ready now: its size is no longer an estimate
    await tick();
    root?.querySelector('input')?.focus();
  }
  function sizeText(kind, format, info, locale) {
    const size = sizeOf(info, kind, format);
    if (!size) return '';
    return `${size.estimated ? '≈ ' : ''}${formatBytes(Math.max(1024, size.bytes), $t, locale)}`;
  }

  // ---------------------------------------------------------------- link
  let editingLink = false;
  let linkDraft = '';
  let linkInput;
  let linkCopied = false;
  let copiedTimer;
  $: link = info?.link || '';

  async function editLink() {
    linkDraft = link;
    editingLink = true;
    await tick();
    linkInput?.focus();
    linkInput?.select();
  }
  async function saveLink() {
    const reply = await saveMeetingLink(stem, linkDraft);
    if (!reply?.ok) return;
    info = { ...info, link: reply.link };
    editingLink = false;
  }
  async function copyLink() {
    // The link replaces the files on the clipboard, so the window must not
    // keep saying that they are there.
    clearShareJob();
    linkCopied = await copyMeetingLink(link);
    clearTimeout(copiedTimer);
    copiedTimer = setTimeout(() => (linkCopied = false), 2500);
  }
  function onLinkKeydown(event) {
    if (event.key === 'Enter') {
      event.preventDefault();
      saveLink();
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      editingLink = false;
    }
  }
</script>

<div class="share-panel mount-fade" role="dialog" aria-label={$t('share.title')} tabindex="-1" bind:this={root}>
  <div class="head">
    <strong>{$t('share.title')}</strong>
    <button class="btn btn-icon btn-sm" type="button" aria-label={$t('share.close')} title={$t('share.close')} on:click={() => dispatch('close')}>
      <X size={15} aria-hidden="true" />
    </button>
  </div>

  {#if info && !info.ok}
    <p class="hint danger" role="alert">{$msg(info.error)}</p>
  {:else if done}
    <div class="notice success result" role="status">
      <strong><Check size={16} aria-hidden="true" />{$nt('share.copied', files.length, { count: files.length })}</strong>
      <ul>
        {#each files as file (file.name)}
          <li>
            {#if file.kind === 'recording'}<FileHeadphone size={15} aria-hidden="true" />{:else}<FileText size={15} aria-hidden="true" />{/if}
            <span class="file-name">{file.name}</span>
            <span class="size">{formatBytes(Math.max(1024, file.size), $t, $locale)}</span>
          </li>
        {/each}
      </ul>
      <p class="paste">
        {pasteHint[0]}<kbd>Ctrl</kbd> + <kbd>V</kbd>{pasteHint[1] ?? ''}
        {#if files.length > 1}{$t('share.pasteAll')}{/if}
      </p>
    </div>
    <div class="actions">
      <button class="btn btn-ghost grow" type="button" on:click={again}>{$t('share.chooseOther')}</button>
      <button class="btn btn-ghost" type="button" on:click={() => run('show')}>
        <FolderOpen size={14} aria-hidden="true" />{$t('share.showInFolder')}
      </button>
    </div>
  {:else}
    <div class="kinds" aria-busy={!info}>
      {#each kinds as kind (kind)}
        <label class="kind">
          <input type="checkbox" checked={picked.includes(kind)} disabled={running} on:change={() => toggle(kind)} />
          <span class="kind-copy">
            {$t(LABELS[kind][0])}
            {#if LABELS[kind][1]}<small class="hint">{$t(LABELS[kind][1])}</small>{/if}
          </span>
          <span class="size">{sizeText(kind, format, info, $locale)}</span>
        </label>
      {/each}
    </div>
    {#if picked.includes('recording')}
      <div class="formats">
        <span class="hint formats-label">{$t('share.format')}</span>
        <div class="seg-control" role="group" aria-label={$t('share.format')}>
          {#each SHARE_FORMATS.filter((name) => info?.formats?.[name]) as name (name)}
            <button type="button" aria-pressed={format === name} disabled={running} on:click={() => setFormat(name)}>{name.toUpperCase()}</button>
          {/each}
        </div>
        <span class="hint">{$t(FORMAT_NOTES[format])}</span>
      </div>
    {/if}
    {#if job?.state === 'error'}
      <p class="hint danger" role="alert">{$msg(job.error)}</p>
    {/if}
    <div class="actions">
      {#if running}
        <div class="preparing grow" style={`--done: ${job.percent || 0}%`} role="status">
          <Loader2 class="spin" size={14} aria-hidden="true" />{$t('share.preparing', { percent: job.percent || 0 })}
        </div>
        <button class="btn btn-ghost" type="button" on:click={cancelShare}>{$t('dialog.cancel')}</button>
      {:else}
        <button class="btn btn-primary grow" type="button" disabled={!picked.length} on:click={() => run('copy')}>
          <Copy size={14} aria-hidden="true" />
          {picked.length ? $nt('share.copyFiles', picked.length, { count: picked.length }) : $t('share.nothing')}
        </button>
        <button class="btn btn-ghost" type="button" disabled={!kinds.length} on:click={() => run('show')}>
          <FolderOpen size={14} aria-hidden="true" />{$t('share.showInFolder')}
        </button>
      {/if}
    </div>
  {/if}

  {#if info?.ok}
    <div class="link">
      {#if editingLink}
        <input
          class="input link-input"
          type="url"
          bind:this={linkInput}
          bind:value={linkDraft}
          placeholder="https://meet.google.com/…"
          aria-label={$t('share.callLink')}
          maxlength="500"
          on:keydown={onLinkKeydown}
        />
        <button class="btn btn-ghost" type="button" on:click={saveLink}>{$t('share.linkSave')}</button>
      {:else}
        {#if link && isMeetLink(link)}<Video size={16} aria-hidden="true" />{:else}<Link size={16} aria-hidden="true" />{/if}
        <span class="link-copy">
          {$t(link && isMeetLink(link) ? 'share.meetLink' : 'share.callLink')}
          <small class="hint" title={link}>{link ? shortLink(link) : $t('share.linkMissing')}</small>
        </span>
        {#if link}
          <button class="btn btn-icon btn-sm" type="button" aria-label={$t('share.linkEdit')} title={$t('share.linkEdit')} on:click={editLink}>
            <Pencil size={13} aria-hidden="true" />
          </button>
          <button class="btn btn-ghost link-button" type="button" disabled={running} on:click={copyLink}>{$t(linkCopied ? 'share.linkCopied' : 'share.copyLink')}</button>
        {:else}
          <button class="btn btn-ghost link-button" type="button" on:click={editLink}>{$t('share.linkAdd')}</button>
        {/if}
      {/if}
    </div>
  {/if}
</div>

<style>
  .share-panel {
    position: absolute; top: calc(100% + 8px); right: 0; z-index: 20;
    width: 380px; max-width: calc(100vw - 32px); box-sizing: border-box; padding: 14px;
    display: flex; flex-direction: column; gap: 12px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--bg-elev); box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
    font-size: var(--font-size-body); text-align: left; outline: none;
  }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .head strong { font-size: var(--font-size-subheading); font-weight: var(--font-weight-semibold); }
  .head .btn, .link .btn-icon { padding: 0; color: var(--text-dim); }
  .head .btn:hover, .link .btn-icon:hover { color: var(--text); background: var(--hover-strong); }
  p { margin: 0; }

  .kinds { display: flex; flex-direction: column; gap: 2px; min-height: 66px; }
  .kind {
    display: grid; grid-template-columns: 16px minmax(0, 1fr) auto; align-items: center; gap: 10px;
    min-height: 32px; padding: 0 6px; border-radius: var(--radius-sm); cursor: pointer;
  }
  .kind:hover { background: var(--hover-quiet); }
  .kind-copy .hint { margin-left: 4px; font-size: var(--font-size-control); }
  .size {
    color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-control);
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }

  .formats { display: flex; flex-direction: column; gap: 5px; }
  .formats-label { font-weight: var(--font-weight-semibold); }
  .formats .seg-control { display: flex; }

  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  .grow { flex: 1; }
  /* The button's place fills up while the recording is put together. */
  .preparing {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 32px; padding: 0 11px;
    box-sizing: border-box; border: 1px solid var(--accent-border-mid); border-radius: var(--radius-sm);
    background: linear-gradient(90deg, rgba(var(--accent-rgb), 0.24) var(--done), rgba(var(--accent-rgb), 0.07) var(--done));
    font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); font-variant-numeric: tabular-nums; white-space: nowrap;
  }

  .result { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
  .result strong { display: flex; align-items: center; gap: 8px; font-size: 14px; }
  .result ul { display: flex; flex-direction: column; gap: 7px; margin: 0; padding: 0; list-style: none; }
  .result li { display: grid; grid-template-columns: 15px minmax(0, 1fr) auto; gap: 9px; line-height: 18px; }
  .result li :global(svg) { margin-top: 1px; color: var(--text-dim); }
  .file-name { overflow-wrap: anywhere; }
  .paste { line-height: 22px; }
  kbd {
    display: inline-block; padding: 0 6px; border: 1px solid var(--border); border-bottom-width: 2px;
    border-radius: 5px; background: var(--bg-elev-2); font: var(--font-weight-medium) var(--font-size-caption)/18px var(--font-mono);
  }

  .link { display: flex; align-items: center; gap: 8px; padding-top: 12px; border-top: 1px solid var(--border); }
  .link > :global(svg) { flex: 0 0 auto; color: var(--accent-ink); }
  .link-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .link-copy small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-control); }
  .link-input { flex: 1; min-width: 0; }
</style>
