<script>
  import { onDestroy, tick } from 'svelte';
  import {
    CalendarDays, Clock, Copy, FileAudio, FileHeadphone, FileText, Link, Loader2, MoreHorizontal, Pencil,
    RotateCcw, Save, Share2, UserRound, Video,
  } from 'lucide-svelte';
  import {
    transcript, currentMeeting, meetings, meetingTitle,
    themName, meetingMetaLoaded, meetingMetaMode, settings,
    transcriptMode, channelHealth, transcriptDraft, transcriptSaveState,
    hasWav, hasTranscript, transcriptionState, recState, shareJob,
  } from '../lib/store.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime, formatDay, formatLength, formatTimeOfDay } from '../lib/format.js';
  import { can } from '../lib/admission.js';
  import { save, transcribe } from '../lib/recorder.js';
  import { copyMeetingLink, isMeetLink, loadShareChoice, meetingStart, shareFiles } from '../lib/share.js';
  import KnownNameInput from './KnownNameInput.svelte';
  import SharePanel from './SharePanel.svelte';

  // The workspace title names the open meeting: the explicit title wins,
  // otherwise the moment it began becomes the name. The start comes from the
  // recording itself; ``saved_at`` is when its text was saved (BUG-128).
  // ``meetingTitle`` is pending context, or the persisted title of a loaded
  // meeting (meeting-context.js sends edits); the ``meetings`` lookup covers
  // an auto-saved fresh meeting whose title was consumed on save.
  $: headMeeting = $meetings.find((m) => m.stem === $currentMeeting?.stem) || null;
  $: started = headMeeting ? meetingStart(headMeeting.stem, headMeeting.saved_at) : null;
  $: startedText = started ? formatDateTime(started, $locale) : '';
  $: headTitle = $meetingTitle || headMeeting?.title || '';
  $: headName = headTitle || startedText;
  $: headDuration = Number.isFinite(headMeeting?.duration) ? headMeeting.duration
    : Number.isFinite($currentMeeting?.duration) ? $currentMeeting.duration : null;
  // Never render a raw i18n key: only known capture modes are translated.
  const KNOWN_MODES = ['call', 'room', 'online'];
  $: headMode = [$transcriptMode, $meetingMetaMode, $channelHealth?.mode]
    .find((mode) => KNOWN_MODES.includes(mode)) || '';

  // Title and "them" edit in place. They freeze while the recording is being
  // saved or a final pass runs, as the pending-context fields always did.
  $: transcribing = $transcriptionState === 'running';
  $: metaLocked = ['saving', 'save_error'].includes($recState) || transcribing;
  // "Them" only makes sense for Call: a loaded meeting follows its own
  // capture mode, pending context the selected mode.
  $: showThem = $meetingMetaLoaded ? $meetingMetaMode === 'call' : $settings.mode === 'call';

  let editing = '';
  let editStart = '';
  let editInput;
  async function beginEdit(field) {
    if (metaLocked) return;
    editing = field;
    editStart = field === 'title' ? ($meetingTitle || '') : ($themName || '');
    await tick();
    editInput?.focus();
    editInput?.select();
  }
  function onEditKeydown(event) {
    // The name list handles its own keys (Escape closes it) first.
    if (event.defaultPrevented) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      (editing === 'title' ? meetingTitle : themName).set(editStart);
      editing = '';
    } else if (event.key === 'Enter') {
      event.preventDefault();
      editing = '';
    }
  }
  $: if (metaLocked && editing) editing = '';

  // Result actions. The transcript saves itself by default, so Save is a
  // header button only for an unsaved result; re-save and re-transcribe sit
  // in the overflow menu. Both follow the backend admission table
  // (`lib/admission.js`) — a running batch owns the engine pool and the
  // shared output tree — and are disabled AND handler-guarded.
  $: saveLocked = !$can('save_outputs');
  $: retranscribeLocked = !$can('transcribe_last');
  $: savingTranscript = $transcriptSaveState === 'saving';
  $: hasResult = $hasTranscript && $transcript.length > 0;
  $: unsaved = hasResult && !$currentMeeting?.stem && $transcriptSaveState !== 'saved';
  $: sourceOnly = $hasWav && !$hasTranscript && !transcribing && $transcriptionState !== 'error';

  function saveTranscript() {
    menuOpen = false;
    if (!saveLocked && !$transcriptDraft) save();
  }
  function retranscribe() {
    menuOpen = false;
    if (!retranscribeLocked) transcribe();
  }

  let menuOpen = false;
  let menuRoot;
  function onDocumentPointer(event) {
    if (menuOpen && menuRoot && !menuRoot.contains(event.target)) menuOpen = false;
    if (shareOpen && shareRoot && !shareRoot.contains(event.target)) shareOpen = false;
  }
  function onMenuKeydown(event) {
    if (event.key === 'Escape' && menuOpen) {
      event.preventDefault();
      menuOpen = false;
      menuRoot?.querySelector('.menu-btn')?.focus();
    }
  }
  if (typeof document !== 'undefined') document.addEventListener('pointerdown', onDocumentPointer, true);
  onDestroy(() => {
    if (typeof document !== 'undefined') document.removeEventListener('pointerdown', onDocumentPointer, true);
  });

  // Sharing (OUT-008). The window picks several files; each chip under the
  // title copies one thing at once: the recording, the text or the call link.
  $: shareable = hasResult && Boolean($currentMeeting?.stem) && $can('share_meeting');
  $: link = headMeeting?.link || '';
  $: chipJob = $shareJob?.stem === $currentMeeting?.stem && $shareJob?.origin === 'chip' && $shareJob.state === 'running'
    ? $shareJob : null;
  let shareOpen = false;
  let shareRoot;
  let sharedStem = '';
  // Another meeting took the workspace: its window must be opened anew.
  $: if (sharedStem !== ($currentMeeting?.stem || '')) {
    sharedStem = $currentMeeting?.stem || '';
    shareOpen = false;
  }
  $: if (!shareable) shareOpen = false;

  function closeShare() {
    shareOpen = false;
    shareRoot?.querySelector('.share-btn')?.focus();
  }
  function onShareKeydown(event) {
    if (event.key === 'Escape' && shareOpen && !event.defaultPrevented) {
      event.preventDefault();
      closeShare();
    }
  }
  function copyChip(kind) {
    if (!chipJob) shareFiles($currentMeeting.stem, [kind], loadShareChoice().format, 'copy', 'chip');
  }
</script>

<header class="workspace-head">
  <div class="head-main">
    {#if editing === 'title'}
      <input
        class="head-input"
        bind:this={editInput}
        bind:value={$meetingTitle}
        placeholder={startedText || $t('recorder.titlePlaceholder')}
        aria-label={$t('recorder.titlePlaceholder')}
        maxlength="120"
        on:keydown={onEditKeydown}
        on:blur={() => (editing = '')}
      />
    {:else}
      <h2 class="head-name">
        <button
          class="head-title"
          class:placeholder={!headName}
          type="button"
          disabled={metaLocked}
          title={$t('workspace.renameMeeting')}
          on:click={() => beginEdit('title')}
        >
          <span class="head-text">{headName || $t('recorder.titlePlaceholder')}</span>
          <Pencil size={14} aria-hidden="true" />
        </button>
      </h2>
    {/if}
    {#if started || headDuration !== null || showThem || headMode}
      <div class="head-meta">
        {#if started && headTitle}
          <span class="fact"><CalendarDays size={13} aria-hidden="true" />{formatDay(started, $locale)}</span>
        {/if}
        {#if (started && headTitle) || headDuration !== null}
          <span class="fact">
            <Clock size={13} aria-hidden="true" />
            {#if started && headTitle}{formatTimeOfDay(started, $locale)}{/if}{#if started && headTitle && headDuration !== null},{/if}
            {#if headDuration !== null}<strong>{formatLength(headDuration, $t)}</strong>{/if}
          </span>
        {/if}
        {#if showThem}
          {#if editing === 'them'}
            <KnownNameInput
              id="header-them"
              inputClass="them-input"
              bind:input={editInput}
              bind:value={$themName}
              placeholder={$t('recorder.themNamePlaceholder')}
              ariaLabel={$t('recorder.themNamePlaceholder')}
              maxlength={60}
              on:keydown={onEditKeydown}
              on:blur={() => (editing = '')}
              on:pick={() => (editing = '')}
            />
          {:else}
            <button
              class="them-chip"
              class:empty={!$themName}
              type="button"
              disabled={metaLocked}
              title={$t('recorder.themNamePlaceholder')}
              on:click={() => beginEdit('them')}
            >
              <UserRound size={11} aria-hidden="true" />
              {$themName ? $t('workspace.withName', { name: $themName }) : $t('workspace.addThem')}
            </button>
          {/if}
        {/if}
        {#if headMode}<span>{$t('mode.' + headMode)}</span>{/if}
      </div>
    {/if}
    {#if shareable}
      <div class="file-chips">
        {#if $hasWav}
          <button class="file-chip" type="button" disabled={Boolean(chipJob)} aria-busy={chipJob?.kinds?.[0] === 'recording'}
            title={$t('share.copyOne', { name: $t('share.recording') })} on:click={() => copyChip('recording')}>
            <FileHeadphone size={14} aria-hidden="true" />{$t('share.recordingShort')}
            {#if chipJob?.kinds?.[0] === 'recording'}
              <span class="chip-percent" role="status">{chipJob.percent || 0}%</span>
            {:else}
              <Copy size={12} aria-hidden="true" />
            {/if}
          </button>
        {/if}
        <button class="file-chip" type="button" disabled={Boolean(chipJob)}
          title={$t('share.copyOne', { name: $t('workspace.transcript') })} on:click={() => copyChip('transcript')}>
          <FileText size={14} aria-hidden="true" />{$t('workspace.transcript')}<Copy size={12} aria-hidden="true" />
        </button>
        {#if link}
          <button class="file-chip" type="button" title={$t('share.copyOne', { name: link })} on:click={() => copyMeetingLink(link)}>
            {#if isMeetLink(link)}<Video size={14} aria-hidden="true" />{:else}<Link size={14} aria-hidden="true" />{/if}
            {$t(isMeetLink(link) ? 'share.meetLinkShort' : 'share.callLink')}<Copy size={12} aria-hidden="true" />
          </button>
        {/if}
      </div>
    {/if}
  </div>
  <div class="workspace-actions">
    {#if sourceOnly}
      <button class="btn btn-primary" type="button" on:click={retranscribe} disabled={retranscribeLocked}>
        <FileAudio size={15} />{$t('rightbar.transcribe')}
      </button>
    {/if}
    {#if unsaved}
      <button
        class="btn btn-primary"
        type="button"
        on:click={saveTranscript}
        disabled={$transcriptDraft || savingTranscript || saveLocked}
        aria-busy={savingTranscript}
        title={$t($transcriptDraft ? 'rightbar.draftSaveBlocked' : 'rightbar.saveFormatHintAlt')}
      >
        {#if savingTranscript}<Loader2 class="spin" size={15} />{:else}<Save size={15} />{/if}
        {$t(savingTranscript ? 'rightbar.savingTranscript' : 'rightbar.saveTranscript')}
      </button>
    {/if}
    {#if shareable}
      <div class="menu-root" bind:this={shareRoot} on:keydown={onShareKeydown} role="presentation">
        <button class="btn btn-primary share-btn" type="button" aria-haspopup="dialog" aria-expanded={shareOpen}
          on:click={() => (shareOpen = !shareOpen)}>
          <Share2 size={14} aria-hidden="true" />{$t('share.button')}
        </button>
        {#if shareOpen}
          {#key $currentMeeting?.stem}
            <SharePanel stem={$currentMeeting.stem} on:close={closeShare} />
          {/key}
        {/if}
      </div>
    {/if}
    {#if hasResult && !transcribing}
      <div class="menu-root" bind:this={menuRoot} on:keydown={onMenuKeydown} role="presentation">
        <button
          class="btn btn-icon menu-btn"
          type="button"
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-label={$t('workspace.moreActions')}
          title={$t('workspace.moreActions')}
          on:click={() => (menuOpen = !menuOpen)}
        >
          <MoreHorizontal size={16} />
        </button>
        {#if menuOpen}
          <div class="menu mount-fade" role="menu">
            <button class="menu-item" role="menuitem" type="button" on:click={retranscribe} disabled={!$hasWav || retranscribeLocked}>
              <RotateCcw size={15} aria-hidden="true" />
              <span class="menu-copy">
                <span>{$t('rightbar.transcribeAgain')}</span>
                <small class="hint">{$t('rightbar.transcribeAgainHint')}</small>
              </span>
            </button>
            <button class="menu-item" role="menuitem" type="button" on:click={saveTranscript}
              disabled={$transcriptDraft || savingTranscript || saveLocked}>
              <Save size={15} aria-hidden="true" />
              <span class="menu-copy">
                <span>{$t('rightbar.saveTranscript')}</span>
                <small class="hint">{$t($transcriptDraft ? 'rightbar.draftSaveBlocked' : $transcriptSaveState === 'saved' ? 'rightbar.resaveHint' : 'rightbar.saveFormatHintAlt')}</small>
              </span>
            </button>
          </div>
        {/if}
      </div>
    {/if}
  </div>
</header>

<style>
  .workspace-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin: 0 2px 12px; min-height: 28px; }
  .head-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .workspace-actions { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
  .head-name { margin: 0; min-width: 0; display: flex; font-size: var(--font-size-page-title); letter-spacing: var(--tracking-head); line-height: 1.25; }
  /* The title is its own rename control: a quiet button that reveals the
     pencil on hover/focus and swaps to a same-sized input while editing. */
  .head-title, .head-input {
    min-width: 0; max-width: 100%; margin-left: -7px; padding: 1px 6px;
    border: 1px solid transparent; border-radius: var(--radius-sm);
    font: inherit; font-size: var(--font-size-page-title); font-weight: var(--font-weight-semibold);
    letter-spacing: var(--tracking-head); line-height: 1.25; color: var(--text);
  }
  .head-title { display: inline-flex; align-items: center; gap: 8px; background: transparent; text-align: left; }
  .head-title.placeholder { color: var(--text-dim); }
  .head-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .head-title :global(svg) { flex: 0 0 auto; color: var(--text-dim); opacity: 0; transition: opacity var(--dur-fast) ease; }
  .head-title:hover:not(:disabled) :global(svg), .head-title:focus-visible :global(svg) { opacity: 1; }
  .head-title:hover:not(:disabled) { background: var(--hover-quiet); }
  .head-input { width: 100%; box-sizing: border-box; border-color: var(--accent); background: var(--bg-elev-2); outline: none; }
  .head-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; color: var(--text-dim); font-size: var(--font-size-control); }
  .fact { display: inline-flex; align-items: center; gap: 5px; font-variant-numeric: tabular-nums; }
  .fact strong { color: var(--text); font-weight: var(--font-weight-semibold); }
  /* What the meeting can give away: one click copies one thing. */
  .file-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 5px; }
  .file-chip {
    display: inline-flex; align-items: center; gap: 7px; min-height: 28px; padding: 0 11px;
    border: 1px solid var(--border); border-radius: var(--radius-full);
    background: var(--bg-elev-2); color: var(--text);
    font-size: var(--font-size-control); font-weight: var(--font-weight-medium); white-space: nowrap;
    transition: border-color var(--dur-fast) ease, background var(--dur-fast) ease;
  }
  .file-chip :global(svg:first-child) { color: var(--accent-ink); }
  .file-chip :global(svg:last-child) { color: var(--text-dim); }
  .file-chip:hover:not(:disabled) { border-color: var(--accent); }
  .file-chip:active:not(:disabled) { background: color-mix(in srgb, var(--accent) 10%, var(--bg-elev-2)); }
  .file-chip:disabled { cursor: default; }
  .chip-percent { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .them-chip {
    display: inline-flex; align-items: center; gap: 5px; height: 20px; padding: 0 8px;
    border: 1px solid transparent; border-radius: var(--radius-full);
    background: rgba(var(--them-rgb), 0.13); color: var(--them-color); font-size: var(--font-size-caption);
  }
  .them-chip.empty { background: transparent; border-color: var(--border); color: var(--text-dim); }
  .them-chip:hover:not(:disabled) { border-color: rgba(var(--them-rgb), 0.55); }
  .head-meta :global(.them-input) {
    height: 22px; width: 180px; padding: 0 8px; box-sizing: border-box;
    border: 1px solid var(--accent); border-radius: var(--radius-full);
    background: var(--bg-elev-2); color: var(--text); font: inherit; font-size: var(--font-size-caption); outline: none;
  }
  .menu-root { position: relative; }
  /* Quiet icon tools, like the toolbars inside the cards below. */
  .menu-btn { color: var(--text-dim); }
  .menu-btn:hover, .menu-btn[aria-expanded="true"] { color: var(--text); background: var(--hover-strong); }
  .menu {
    position: absolute; top: calc(100% + 6px); right: 0; z-index: 20; width: 270px; padding: 5px;
    display: flex; flex-direction: column; gap: 2px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--bg-elev); box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
  }
  .menu-item {
    display: flex; align-items: flex-start; gap: 9px; padding: 8px 9px; width: 100%;
    border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text);
    font: inherit; font-size: var(--font-size-body); text-align: left;
  }
  .menu-item :global(svg) { flex: 0 0 auto; margin-top: 1px; color: var(--text-dim); }
  .menu-item:hover:not(:disabled), .menu-item:focus-visible { background: var(--hover-quiet); outline: none; }
  .menu-item:disabled { opacity: 0.45; }
  .menu-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
</style>
