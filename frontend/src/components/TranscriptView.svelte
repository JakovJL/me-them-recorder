<script>
  import { Copy, Pencil, Plus, RefreshCw, RotateCcw, Search, Sparkles } from 'lucide-svelte';
  import { onDestroy, tick } from 'svelte';
  import {
    transcript, analysis, analysisState, questionState, captureWarning, transcriptMode, transcriptFocus,
    transcriptDraft, transcriptQuality, transcriptionState, transcriptionWarning, settings, themName, currentMeeting,
    resetRecordingUi, glossaryTemplates, hasWav, modelsState,
  } from '../lib/store.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { _hhmmss } from '../lib/format.js';
  import { buildTranscriptText } from '../lib/clipboard.js';
  import { itemTimestamp } from '../lib/meeting.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Expandable from './Expandable.svelte';
  import TemplatePickerDialog from './TemplatePickerDialog.svelte';
  import ImproveTranscriptDialog from './ImproveTranscriptDialog.svelte';

  let namesOpen = false;
  let namesSaving = false;
  let namesStem = '';
  let speakerNameDrafts = {};
  let search = '';
  let highlighted = '';
  let highlightTimer;

  // Glossary template post-apply: the "Apply template" / "Re-transcribe"
  // buttons open a modal listing the stored templates; choosing one previews
  // the deterministic rewrites (preview_only), confirms, and applies (the
  // backend emits ``done``, which marks the transcript unsaved and refreshes
  // the view). A one-level undo restores the backend snapshot.
  let templatePickerOpen = false;
  // 'apply' previews the post pass; 'retranscribe' re-runs the engine.
  let templatePickerMode = 'apply';
  let templateUndo = false;
  let improveOpen = false;
  $: transcriptBusy = $transcript.length === 0
    || $transcriptDraft
    || $transcriptionState === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';
  // Re-transcription needs the source audio still on disk (the recordings/
  // copies load_meeting restores into ``has_wav``); without it only the
  // deterministic post pass is offered.
  $: retranscribeDisabled = transcriptBusy || !$hasWav;
  // Groq final ASR can still use the local pyannote pass, so availability comes
  // from the backend's exact runtime/device/model check rather than engine type.
  $: diarizationAvailable = Boolean($modelsState.diarization_available);

  async function improveTranscript(options) {
    const result = await call(
      'improve_transcript',
      options.glossaryMode,
      options.templateName,
      options.withDiarization,
    );
    if (!result?.ok) {
      showToast($msg(result?.error), 'error');
      return;
    }
    improveOpen = false;
    showToast($t('improve.started'), 'info');
  }

  async function cancelImprovement() {
    const result = await call('cancel_transcription');
    if (!result?.ok) showToast($msg(result?.error), 'error');
  }

  function openTemplatePicker(mode) {
    templatePickerMode = mode;
    templatePickerOpen = true;
  }

  // The dialog reports the picked template; route it by the mode the picker
  // was opened in (post-apply preview vs. full re-transcription).
  function onTemplateSelect(template) {
    templatePickerOpen = false;
    if (templatePickerMode === 'retranscribe') {
      reTranscribeWithTemplate(template.name);
    } else {
      applyTemplateToTranscript(template.name);
    }
  }

  function truncate(text, max = 40) {
    const value = String(text ?? '');
    return value.length > max ? `${value.slice(0, max)}…` : value;
  }

  // Build the confirm message: a localized summary plus up to four examples
  // of concrete rewrites (old spelling → canonical, ×count).
  function templatePreviewSummary(preview) {
    const counts = new Map();
    for (const change of preview.changes || []) {
      const key = `${change.old}\u0000${change.new}`;
      counts.set(key, (counts.get(key) || 0) + change.count);
    }
    const examples = [...counts.entries()]
      .slice(0, 4)
      .map(([key, count]) => {
        const [oldText, newText] = key.split('\u0000');
        return `“${truncate(oldText)}” → “${truncate(newText)}” ×${count}`;
      });
    const lines = [$t('transcript.templatePreview', {
      count: preview.applied,
      segments: (preview.changes || []).length,
    })];
    if (examples.length) lines.push(examples.join('\n'));
    return lines.join('\n');
  }

  async function applyTemplateToTranscript(name) {
    const preview = await call('apply_template_to_transcript', name, true);
    if (!preview?.ok) {
      showToast($msg(preview.error), 'error');
      return;
    }
    if (!preview.applied) {
      showToast($t('transcript.templateNoChanges'), 'info');
      return;
    }
    const confirmed = await confirmDialog({
      title: $t('transcript.templateApplyTitle'),
      message: templatePreviewSummary(preview),
      confirmLabel: $t('transcript.templateApply'),
      cancelLabel: $t('dialog.cancel'),
    });
    if (!confirmed) return;
    const result = await call('apply_template_to_transcript', name, false);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    templateUndo = true;
    showToast($t('transcript.templateApplied', { count: result.applied }), 'ok');
  }

  async function reTranscribeWithTemplate(name) {
    const confirmed = await confirmDialog({
      title: $t('transcript.retranscribeTitle'),
      message: $t('transcript.retranscribeMessage', { name }),
      confirmLabel: $t('transcript.retranscribe'),
      cancelLabel: $t('dialog.cancel'),
    });
    if (!confirmed) return;
    const result = await call('re_transcribe_with_template', name);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    showToast($t('transcript.retranscribeStarted', { name }), 'info');
  }

  async function undoTemplateApply() {
    const result = await call('undo_template_apply');
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    if (!result.undone) {
      templateUndo = false;
      showToast($t('transcript.templateUndoNone'), 'info');
      return;
    }
    templateUndo = false;
    showToast($t('transcript.templateUndone'), 'ok');
  }

  $: query = search.trim().toLocaleLowerCase();
  $: filtered = query
    ? $transcript.filter((segment) => (
      `${displaySpeaker(segment)} ${segment.speaker || ''} ${segment.text || ''} ${_hhmmss(segment.start)}`
        .toLocaleLowerCase()
        .includes(query)
    ))
    : $transcript;
  $: if ($transcriptFocus) revealTimestamp($transcriptFocus);
  $: speakerGroups = collectSpeakerGroups($transcript);
  $: canNameSpeakers = speakerGroups.length > 0;
  $: if (
    namesOpen
    && ($transcript.length === 0 || namesStem !== ($currentMeeting?.stem || ''))
  ) namesOpen = false;

  // --- Inline Decision/Task Highlights -----------------------------------
  // Match transcript segments to analysis items by exact HH:MM:SS string,
  // the same key the rest of the cross-view navigation already uses.
  $: decisionTimestamps = new Set(
    ($analysis?.decisions || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );
  $: taskTimestamps = new Set(
    ($analysis?.tasks || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );

  function lineAnnotation(segment) {
    const ts = _hhmmss(segment.start);
    if (decisionTimestamps.has(ts)) return 'decision';
    if (taskTimestamps.has(ts)) return 'task';
    return '';
  }

  onDestroy(() => clearTimeout(highlightTimer));

  function speakerClass(speaker) {
    return speaker === 'me' ? 'me' : speaker === 'them' ? 'them' : 'unknown';
  }

  function displaySpeaker(segment) {
    const number = speakerNumber(segment?.speaker_id);
    const detectedLabel = number
      ? $t('transcript.defaultSpeaker', { number })
      : '';
    return speakerLabel(
      segment,
      $settings.me_name,
      $themName,
      detectedLabel,
    );
  }

  function collectSpeakerGroups(segments) {
    const groups = new Map();
    for (const segment of segments) {
      if (!segment.speaker_id) continue;
      if (!groups.has(segment.speaker_id)) {
        groups.set(segment.speaker_id, {
          id: segment.speaker_id,
          number: speakerNumber(segment.speaker_id) || groups.size + 1,
          name: segment.speaker_name || '',
          sample: segment.text || '',
        });
      } else if (!groups.get(segment.speaker_id).name && segment.speaker_name) {
        groups.get(segment.speaker_id).name = segment.speaker_name;
      }
    }
    return [...groups.values()];
  }

  async function revealTimestamp(timestamp) {
    transcriptFocus.set(null);
    search = '';
    await tick();
    const target = Array.from(document.querySelectorAll('[data-transcript-timestamp]'))
      .find((node) => node.dataset.transcriptTimestamp === timestamp);
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    highlighted = timestamp;
    clearTimeout(highlightTimer);
    highlightTimer = setTimeout(() => (highlighted = ''), 2600);
  }

  async function copyTranscript() {
    if ($transcript.length === 0) return;
    const text = buildTranscriptText($transcript, {
      withTimestamp: true,
      meName: $settings.me_name,
      themName: $themName,
      labelFor: displaySpeaker,
    });
    try {
      const result = await call('copy_transcript', text);
      showToast(
        result?.ok
          ? $t('transcript.copied')
          : $t('transcript.copyFailed', {
            error: $msg(result?.error, 'recorder.unknownError'),
          }),
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast($t('transcript.copyError', { error }), 'error');
    }
  }

  function openSpeakerNames() {
    namesStem = $currentMeeting?.stem || '';
    speakerNameDrafts = Object.fromEntries(
      speakerGroups.map((speaker) => [speaker.id, speaker.name]),
    );
    namesOpen = true;
  }

  async function applySpeakerNames() {
    if (namesSaving) return;
    namesSaving = true;
    try {
      const result = await call('set_speaker_names', speakerNameDrafts);
      if (!result?.ok) {
        showToast($msg(result?.error, 'recorder.unknownError'), 'error');
        return;
      }
      if (Array.isArray(result.segments)) transcript.set(result.segments);
      namesOpen = false;
      showToast($t('transcript.speakerNamesSaved'), 'ok');
    } catch (error) {
      showToast(
        $t('transcript.speakerNamesFailed', { error: error?.message || error }),
        'error',
      );
    } finally {
      namesSaving = false;
    }
  }
</script>

<section class="transcript-view">
  <div class="actions">
    <button class="btn btn-ghost" on:click={resetRecordingUi}><Plus size={15} />{$t('transcript.newRecording')}</button>
    <button class="btn btn-primary" on:click={copyTranscript} disabled={$transcript.length === 0}><Copy size={15} />{$t('transcript.copy')}</button>
    <div class="template-apply">
      <button
        class="btn btn-ghost"
        on:click={() => openTemplatePicker('apply')}
        disabled={transcriptBusy}
      ><Sparkles size={15} />{$t('transcript.templateApply')}</button>
      <button
        class="btn btn-ghost"
        on:click={() => openTemplatePicker('retranscribe')}
        disabled={retranscribeDisabled}
        title={$hasWav ? undefined : $t('transcript.retranscribeNoAudioTip')}
      ><RefreshCw size={15} />{$t('transcript.retranscribe')}</button>
      {#if templateUndo}
        <button class="btn btn-ghost" on:click={undoTemplateApply}><RotateCcw size={15} />{$t('transcript.templateUndo')}</button>
      {/if}
    </div>
    {#if canNameSpeakers}
      <button
        class="btn btn-ghost"
        on:click={openSpeakerNames}
        disabled={$transcriptDraft || $transcriptionState === 'running'}
      ><Pencil size={15} />{$t('transcript.speakerNames')}</button>
    {/if}
  </div>

  <Expandable open={namesOpen}>
    <div class="speaker-names" role="group" aria-label={$t('transcript.speakerNames')}>
      <div class="speaker-names-head">
        <strong>{$t('transcript.speakerNames')}</strong>
        <span>{$t('transcript.speakerNamesHint')}</span>
        {#if speakerGroups.length === 1}
          <span class="single-speaker-warning">{$t('transcript.singleSpeakerHint')}</span>
        {/if}
      </div>
      <div class="speaker-name-fields">
        {#each speakerGroups as speaker}
          <label>
            <span>{$t('transcript.defaultSpeaker', { number: speaker.number })}</span>
            <input
              class="input"
              bind:value={speakerNameDrafts[speaker.id]}
              placeholder={$t('transcript.defaultSpeaker', { number: speaker.number })}
              maxlength="60"
            />
            <small>{speaker.sample}</small>
          </label>
        {/each}
      </div>
      <div class="speaker-name-actions">
        <button class="btn btn-ghost" on:click={() => (namesOpen = false)} disabled={namesSaving}>
          {$t('import.cancel')}
        </button>
        <button class="btn btn-primary" on:click={applySpeakerNames} disabled={namesSaving}>
          {$t('transcript.applySpeakerNames')}
        </button>
      </div>
    </div>
  </Expandable>

  <Expandable open={!!$captureWarning}>
    {#if $captureWarning}<div class="capture-warning" role="alert">{$msg($captureWarning)}</div>{/if}
  </Expandable>
  <Expandable open={!!$transcriptionWarning}>
    {#if $transcriptionWarning}<div class="transcription-warning" role="alert">{$msg($transcriptionWarning)}</div>{/if}
  </Expandable>
  <Expandable open={!!$transcriptDraft}>
    <!-- One draft indicator only: the notice below already says the transcript
         is a draft and explains what is happening (finalizing vs. failed). The
         former separate "Draft" badge duplicated that message. -->
    {#if $transcriptDraft}
    <div class="draft-notice" class:error={$transcriptionState === 'error'} role="status">
      <strong>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingTitle' : 'transcript.draftFailedTitle')}</strong>
      <span>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingDesc' : 'transcript.draftFailedDesc')}</span>
    </div>
    {/if}
  </Expandable>

  <Expandable open={$transcriptQuality === 'quick'}>
    {#if $transcriptQuality === 'quick'}
      <div class="quick-card" role="status">
        <div>
          <strong>{$t($transcriptionState === 'running' ? 'quick.improvingTitle' : 'quick.title')}</strong>
          <span>{$t($transcriptionState === 'running' ? 'quick.improvingDesc' : 'quick.desc')}</span>
          {#if !$hasWav}<small>{$t('quick.noSource')}</small>{/if}
          {#if $transcriptMode === 'online'}<small>{$t('quick.remoteCombined')}</small>{/if}
        </div>
        {#if $transcriptionState === 'running'}
          <button class="btn btn-ghost" on:click={cancelImprovement}>{$t('quick.cancel')}</button>
        {:else}
          <button class="btn btn-primary" on:click={() => (improveOpen = true)} disabled={!$hasWav}>
            <Sparkles size={15} />{$t('quick.improve')}
          </button>
        {/if}
      </div>
    {/if}
  </Expandable>

  <div class="toolbar">
    <label class="search">
      <Search size={15} />
      <input bind:value={search} placeholder={$t('transcript.searchPlaceholder')} aria-label={$t('transcript.searchAria')} />
      {#if query}<span>{$t('transcript.ofCount', { found: filtered.length, total: $transcript.length })}</span>{/if}
    </label>
  </div>

  <div class="transcript-body">
    {#each filtered as segment}
      <article
        class="line {speakerClass(segment.speaker)}"
        class:highlighted={highlighted === _hhmmss(segment.start)}
        class:decision={lineAnnotation(segment) === 'decision'}
        class:task={lineAnnotation(segment) === 'task'}
        data-transcript-timestamp={_hhmmss(segment.start)}
      >
        <span class="timestamp">[{_hhmmss(segment.start)}]</span>
        <span class="speaker">{displaySpeaker(segment)}:</span>
        <span class="text">{segment.text}</span>
      </article>
    {:else}
      <div class="empty">{query ? $t('transcript.emptySearch') : $t('transcript.empty')}</div>
    {/each}
  </div>

  <TemplatePickerDialog
    open={templatePickerOpen}
    title={$t(templatePickerMode === 'retranscribe' ? 'transcript.retranscribeTitle' : 'transcript.templateApplyTitle')}
    subtitle={$t(templatePickerMode === 'retranscribe' ? 'transcript.retranscribeHint' : 'transcript.templateChoose')}
    templates={$glossaryTemplates}
    onSelect={onTemplateSelect}
    onClose={() => (templatePickerOpen = false)}
  />
  <ImproveTranscriptDialog
    open={improveOpen}
    engine={$settings.engine}
    model={$settings.model}
    language={$settings.language}
    mode={$transcriptMode || $settings.mode}
    templates={$glossaryTemplates}
    {diarizationAvailable}
    onImprove={improveTranscript}
    onClose={() => (improveOpen = false)}
  />
</section>

<style>
  .transcript-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; }
  .actions { display: flex; align-items: center; justify-content: flex-end; gap: 7px; flex-wrap: wrap; }
  .template-apply { display: flex; align-items: center; gap: 7px; }
  .speaker-names { margin-top: 12px; padding: 12px; display: flex; flex-direction: column; gap: 10px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--card-bg); }
  .speaker-names-head { display: flex; flex-direction: column; gap: 2px; }
  .speaker-names-head strong { font-size: var(--font-size-body); }
  .speaker-names-head span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-names-head .single-speaker-warning { color: var(--warn-fg, #f59e0b); }
  .speaker-name-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
  .speaker-name-fields label { display: flex; flex-direction: column; gap: 5px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-name-fields small { overflow: hidden; color: var(--text-dim); text-overflow: ellipsis; white-space: nowrap; }
  .speaker-name-actions { display: flex; justify-content: flex-end; gap: 7px; }
  .capture-warning { margin-top: 12px; padding: 9px 11px; border: 1px solid var(--danger-border); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--danger-border) 12%, transparent); color: var(--danger-text); font-size: var(--font-size-control); }
  .transcription-warning { margin-top: 12px; padding: 9px 11px; border: 1px solid color-mix(in srgb, var(--warning-text) 45%, var(--border)); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--warning-text) 10%, transparent); color: var(--warning-text); font-size: var(--font-size-control); }
  .draft-notice { margin-top: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border)); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--accent) 10%, transparent); font-size: var(--font-size-control); }
  .draft-notice span { color: var(--text-dim); }
  .draft-notice.error { border-color: var(--danger-border); background: color-mix(in srgb, var(--danger-border) 10%, transparent); }
  .draft-notice.error strong { color: var(--danger-text); }
  .quick-card { margin-top: 12px; padding: 12px; display: flex; align-items: center; justify-content: space-between; gap: 14px; border: 1px solid color-mix(in srgb, var(--accent) 48%, var(--border)); border-radius: var(--radius-md); background: color-mix(in srgb, var(--accent) 9%, var(--card-bg)); }
  .quick-card > div { display: flex; flex-direction: column; gap: 3px; }
  .quick-card span, .quick-card small { color: var(--text-dim); font-size: var(--font-size-caption); }
  .quick-card small { color: var(--warning-text); }
  .toolbar { margin: 14px 0 12px; display: flex; align-items: center; }
  .search { width: min(440px, 100%); height: 36px; padding: 0 10px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--bg-elev-2); color: var(--text-dim); }
  .search:focus-within { border-color: var(--accent); }
  .search input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); }
  .search span { font-size: var(--font-size-caption); white-space: nowrap; }

  .transcript-body { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding-right: 7px; display: flex; flex-direction: column; gap: 5px; -webkit-user-select: text; -moz-user-select: text; user-select: text; cursor: text; }
  .line { padding: 7px 9px; display: grid; grid-template-columns: 72px max-content 1fr; gap: 7px; border-radius: var(--radius-sm); font-size: var(--font-size-body); line-height: var(--line-height-body); transition: background 0.2s, box-shadow 0.2s; }
  .line:hover { background: var(--surface-subtle); }
  .line.highlighted { background: rgba(var(--accent-rgb), 0.18); box-shadow: inset 3px 0 var(--accent) !important; }
  .line.decision { box-shadow: inset 3px 0 var(--decision-color); background: color-mix(in srgb, var(--decision-color) 7%, transparent); }
  .line.task { box-shadow: inset 3px 0 var(--task-color); background: color-mix(in srgb, var(--task-color) 7%, transparent); }
  .timestamp { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .speaker { font-weight: var(--font-weight-semibold); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .empty { margin: auto; color: var(--text-dim); font-size: var(--font-size-body); }
  @media (max-width: 980px) {
    .actions { justify-content: flex-start; }
    .line { grid-template-columns: 72px max-content 1fr; }
  }
  @media (max-width: 640px) {
    .speaker-name-fields { grid-template-columns: 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    .line { transition: none; }
  }
</style>
