<script>
  import { onDestroy } from 'svelte';
  import { get } from 'svelte/store';
  import { Brain, Check, Copy, Loader2, RefreshCw, SlidersHorizontal, Sparkles } from 'lucide-svelte';
  import {
    analysis, analysisState, analysisSaved, analysisError, analysisProgress, analysisPhase,
    settings, transcript, transcriptDraft,
    analysisFocus, ALL_ANALYSIS_SECTIONS, currentMeeting, keyPresence, openSettingsAt,
    resultsOnOldText, titleGenerating,
  } from '../lib/store.js';
  import { providerHasKey, settingsSectionForError } from '../lib/readiness.js';
  import ProviderKeyPrompt from './ProviderKeyPrompt.svelte';
  import { call, showToast } from '../lib/bridge.js';
  import { analyze, cancelAnalysis, generateTitle, saveAnalysis } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import { momentHover, formatPlaybackTime } from '../lib/audio.js';
  import { timestampSeconds } from '../lib/format.js';
  import { buildSummaryText } from '../lib/clipboard.js';
  import EmptyState from './EmptyState.svelte';
  import Expandable from './Expandable.svelte';
  import SummaryProgress from './SummaryProgress.svelte';
  import { t, nt, msg, locale } from '../lib/i18n.svelte.js';
  import { displayModel, formatUsd, formatCompactThousands } from '../lib/format.js';

  $: analyzing = $analysisState === 'running';

  // Hovering an item marks its moment on the meeting map below.
  function hoverMoment(item) {
    momentHover.set(timestampSeconds(itemTimestamp(item)));
  }
  function leaveMoment() {
    momentHover.set(null);
  }
  // "5:12" reads faster than "[00:05:12]"; an unparsable stamp shows as is.
  function shortStamp(item) {
    const raw = itemTimestamp(item);
    const seconds = timestampSeconds(raw);
    return seconds === null ? raw : formatPlaybackTime(seconds);
  }
  onDestroy(leaveMoment);

  async function copySummary() {
    const text = buildSummaryText($analysis, $t);
    if (!text || analyzing) return;
    try {
      const result = await call('copy_transcript', text);
      showToast(
        result?.ok ? $t('summary.copied') : $t('summary.copyFailed', {
          error: $msg(result?.error, 'recorder.unknownError'),
        }),
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast($t('summary.copyFailed', { error }), 'error');
    }
  }

  // Celebrate a new successful result only. Loading another meeting, a
  // saved snapshot, and cancel/error must not replay the completion motion.
  let wasAnalyzing = false;
  let runMeeting;
  let runResult;
  let completedResult = null;
  let completionTimer;
  $: trackRun(analyzing, $analysisState, $analysis, $currentMeeting?.stem);
  function trackRun(running, state, result, stem) {
    if (running && !wasAnalyzing) {
      clearTimeout(completionTimer);
      runMeeting = stem;
      runResult = result;
      completedResult = null;
    } else if (wasAnalyzing && !running && state === 'ready'
      && result && result !== runResult && stem === runMeeting) {
      completedResult = result;
      // Consume the entrance even when its pane is hidden or motion is
      // off, so returning to the tab cannot replay an old success.
      completionTimer = setTimeout(() => { completedResult = null; }, 2000);
    }
    wasAnalyzing = running;
  }
  onDestroy(() => clearTimeout(completionTimer));

  // The bridge's settings event keeps the store in sync after the call.
  function toggleReasoning() {
    call('set_analysis_reasoning', !$settings.analysis_reasoning);
  }
  // The displayed result carries the focus it was generated with (old saved
  // analyses have none and default to showing every section).
  $: resultSections = Array.isArray($analysis?.focus?.sections)
    ? $analysis.focus.sections
    : ALL_ANALYSIS_SECTIONS;
  let focusOpen = false;

  function toggleSection(key) {
    analysisFocus.update((f) => ({
      ...f,
      sections: f.sections.includes(key)
        ? f.sections.filter((section) => section !== key)
        : [...f.sections, key],
    }));
  }

  function setEmphasis(value) {
    analysisFocus.update((f) => ({ ...f, emphasis: value }));
  }

  function onInstructionsInput(event) {
    analysisFocus.update((f) => ({ ...f, instructions: event.target.value }));
  }

  function resetFocus() {
    const focusDefault = get(settings).analysis_focus || {
      sections: ALL_ANALYSIS_SECTIONS,
      emphasis: 'standard',
    };
    analysisFocus.set({ ...focusDefault, instructions: '' });
  }

  async function saveFocusDefault() {
    const focus = get(analysisFocus);
    const result = await call('set_analysis_focus_default', focus.sections, focus.emphasis);
    if (result.ok) {
      showToast($t('summary.focusSavedDefault'), 'ok');
    } else {
      showToast($msg(result.error), 'error');
    }
  }
  // A provider without its key says so before "Create summary" is pressed.
  $: providerReady = providerHasKey($settings.analysis_provider, $keyPresence, $settings);
  $: showSettings = $analysisError && [
    'error.noOpenrouterKey',
    'error.noGroqAnalysisKey',
    'error.noCerebrasKey',
    'error.openrouterPrivacyPolicy',
    'error.customApiNotConfigured',
    'error.customApiInvalidUrl',
    'error.customApiAuth',
    'error.customApiConnection',
  ].includes($analysisError.key || '');
  // Real provider usage, when the analysis pipeline reported it (see
  // analysis/core.py `_sum_usage`): token totals plus an optional cost that is
  // only present when every counted pass reported one. Old saved analyses have
  // no `usage` and the footer renders exactly as before.
  function formatTokens(value) {
    const number = Math.max(0, Number(value) || 0);
    if (number >= 1000) return $t('number.thousand', { value: formatCompactThousands(number, $locale) });
    return formatCompactThousands(number, $locale);
  }

  function usageLabel(usage) {
    if (!usage || !usage.total_tokens) return '';
    const tokens = formatTokens(usage.total_tokens);
    let label = $nt('summary.token', usage.total_tokens, { tokens });
    const cost = usage.cost_usd;
    // USD stays USD (never converted); the digits follow the locale and the
    // footer's precision rule: three decimals below a cent, two otherwise.
    if (typeof cost === 'number' && cost > 0) {
      label += ' · ' + formatUsd(cost, $locale);
    }
    return label;
  }
</script>

<section class="summary-view">
  <div class="focus-bar">
    <div class="actions">
      <button
        class="btn btn-icon focus-toggle"
        class:on={focusOpen}
        on:click={() => focusOpen = !focusOpen}
        aria-expanded={focusOpen}
        aria-label={$t('summary.focusTitle')}
        title={$t('summary.focusTitle')}
      ><SlidersHorizontal size={15} /></button>
      {#if $analysis}
        <button
          class="btn btn-icon reasoning-toggle"
          class:off={!$settings.analysis_reasoning}
          on:click={toggleReasoning}
          aria-pressed={$settings.analysis_reasoning}
          aria-label={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}
          title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}
          disabled={analyzing}
        ><Brain size={15} /></button>
        <button
          class="btn btn-icon"
          on:click={analyze}
          disabled={analyzing || $transcriptDraft}
          aria-label={$t('summary.refresh')}
          title={$t('summary.refresh')}
        ><RefreshCw size={15} /></button>
        <button
          class="btn btn-icon"
          on:click={copySummary}
          disabled={analyzing}
          aria-label={$t('summary.copy')}
          title={$t('summary.copy')}
        ><Copy size={15} /></button>
        <!-- Saved-on-disk state mirrors the providers' "Provider active" button:
             disabled, but the label says why instead of silently dead-ending. -->
        <button class="btn btn-primary save" class:saved={$analysisSaved} on:click={saveAnalysis} disabled={analyzing || $analysisSaved}>
          {#if $analysisSaved}<Check size={14} />{/if}{$t($analysisSaved ? 'summary.saved' : 'summary.save')}
        </button>
      {/if}
    </div>
  </div>
  <Expandable open={focusOpen}>
    <div class="focus-panel-inner panel">
      <div class="focus-row">
        <span class="focus-label">{$t('summary.focusSections')}</span>
        <div class="focus-chips">
          <button class="chip" class:on={$analysisFocus.sections.includes('decisions')} on:click={() => toggleSection('decisions')}>{$t('summary.decisions')}</button>
          <button class="chip" class:on={$analysisFocus.sections.includes('tasks')} on:click={() => toggleSection('tasks')}>{$t('summary.tasks')}</button>
          <button class="chip" class:on={$analysisFocus.sections.includes('questions')} on:click={() => toggleSection('questions')}>{$t('summary.questions')}</button>
          <button class="chip" class:on={$analysisFocus.sections.includes('chapters')} on:click={() => toggleSection('chapters')}>{$t('summary.chapters')}</button>
        </div>
        <small class="hint focus-hint">{$t('summary.focusSummaryAlways')}</small>
      </div>
      <div class="focus-row">
        <span class="focus-label">{$t('summary.focusEmphasis')}</span>
        <div class="seg-control focus-seg">
          <button class:on={$analysisFocus.emphasis === 'concise'} on:click={() => setEmphasis('concise')}>{$t('summary.focusEmphasisConcise')}</button>
          <button class:on={$analysisFocus.emphasis === 'standard'} on:click={() => setEmphasis('standard')}>{$t('summary.focusEmphasisStandard')}</button>
          <button class:on={$analysisFocus.emphasis === 'detailed'} on:click={() => setEmphasis('detailed')}>{$t('summary.focusEmphasisDetailed')}</button>
        </div>
      </div>
      <div class="focus-row">
        <span class="focus-label">{$t('summary.focusInstructions')}</span>
        <input class="input focus-input" type="text" maxlength="500" placeholder={$t('summary.focusInstructionsHint')} value={$analysisFocus.instructions} on:input={onInstructionsInput} />
      </div>
      <div class="focus-actions">
        <button class="btn btn-ghost" on:click={saveFocusDefault}>{$t('summary.focusSaveDefault')}</button>
        <button class="btn btn-ghost" on:click={resetFocus}>{$t('summary.focusReset')}</button>
      </div>
    </div>
  </Expandable>

  {#if $resultsOnOldText}
    <!-- Improve is replacing the text (TRN-007): say so above Create/Refresh. -->
    <p class="notice warn old-text-note" role="status">{$t('improve.resultsOnOldText')}</p>
  {/if}

  {#if analyzing}
    <SummaryProgress phaseState={$analysisPhase} progress={$analysisProgress} onCancel={cancelAnalysis} />
  {:else if $analysisError && !$analysis}
    <EmptyState iconVariant="danger" width="min(560px, 94%)" title={$t('summary.failed')} description={$msg($analysisError)}>
      <span slot="icon">!</span>
      <div class="empty-actions">
        <button class="btn btn-primary" on:click={analyze}>{$t('summary.retry')}</button>
        {#if showSettings}<button class="btn btn-ghost" on:click={() => openSettingsAt(settingsSectionForError($analysisError?.key))}>{$t('summary.settings')}</button>{/if}
      </div>
    </EmptyState>
  {:else if !$analysis}
    <EmptyState width="min(560px, 94%)" title={$t($transcriptDraft ? 'summary.draftTitle' : 'summary.emptyTitle')} description={$t($transcriptDraft ? 'summary.draftDesc' : 'summary.emptyDesc')}>
      {#if !providerReady && !$transcriptDraft}
        <ProviderKeyPrompt provider={$settings.analysis_provider} purpose={$t('keys.forSummary')} />
      {:else}
      <!-- Create is the one lit lamp; reasoning is a toggle beside it that
           shows its state (lit ink when on), not a second button. -->
      <div class="start-row">
        <button class="btn btn-primary create" on:click={analyze} disabled={$transcriptDraft}>{$t('summary.createSummary')}</button>
        <button class="btn reasoning-toggle reasoning-switch" class:off={!$settings.analysis_reasoning} on:click={toggleReasoning} aria-pressed={$settings.analysis_reasoning} title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}>{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
      </div>
      <!-- A summary is a long, costly run; naming the meeting alone is not. -->
      <div class="title-row">
        <button class="btn btn-ghost title-only" type="button" on:click={generateTitle} disabled={$transcriptDraft || $titleGenerating} aria-busy={$titleGenerating} title={$t('summary.titleOnlyHint')}>
          {#if $titleGenerating}<Loader2 class="spin" size={14} />{:else}<Sparkles size={14} />{/if}
          {$t($titleGenerating ? 'summary.titleWorking' : 'summary.titleOnly')}
        </button>
      </div>
      {/if}
    </EmptyState>
  {/if}
  {#if $analysisError && $analysis && !analyzing}
    <div class="summary-error notice danger">
      <div><strong>{$t('summary.failed')}</strong><span>{$msg($analysisError)}</span></div>
      <div class="error-actions">
        <button class="btn btn-ghost btn-sm" on:click={analyze}>{$t('summary.retry')}</button>
        {#if showSettings}<button class="btn btn-ghost btn-sm" on:click={() => openSettingsAt(settingsSectionForError($analysisError?.key))}>{$t('summary.settings')}</button>{/if}
      </div>
    </div>
  {/if}
  {#if $analysis && !analyzing}
    <div class="summary-content" class:fresh={$analysis === completedResult}>
      <article class="summary-document">
        <section class="summary-section">
          <h4>{$t('summary.summary')}{#if $resultsOnOldText}<span class="old-text-badge">{$t('improve.previousTextBadge')}</span>{/if}</h4>
          <p>{$analysis.summary || $t('summary.summaryMissing')}</p>
        </section>

        {#if resultSections.includes('decisions')}
        <section class="summary-section">
          <h4>{$t('summary.decisions')}</h4>
          {#if ($analysis.decisions || []).length}
            <ul>
              {#each $analysis.decisions || [] as item}
                <li on:mouseenter={() => hoverMoment(item)} on:mouseleave={leaveMoment}>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>{shortStamp(item)}</button>{/if}
                  <span>{item.text}</span>
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">{$t('summary.none')}</p>{/if}
        </section>
        {/if}

        {#if resultSections.includes('tasks')}
        <section class="summary-section">
          <h4>{$t('summary.tasks')}</h4>
          {#if ($analysis.tasks || []).length}
            <ul>
              {#each $analysis.tasks || [] as item}
                <li on:mouseenter={() => hoverMoment(item)} on:mouseleave={leaveMoment}>
                  <div>
                    {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>{shortStamp(item)}</button>{/if}
                    <span>{item.text}</span>
                  </div>
                  {#if item.assignee || item.deadline}
                    <span class="hint item-meta">
                      {#if item.assignee}{$t('summary.assignee', { name: item.assignee })}{/if}{#if item.assignee && item.deadline} · {/if}{#if item.deadline}{$t('summary.deadline', { date: item.deadline })}{/if}
                    </span>
                  {/if}
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">{$t('summary.none')}</p>{/if}
        </section>
        {/if}

        {#if resultSections.includes('questions')}
        <section class="summary-section">
          <h4>{$t('summary.questions')}</h4>
          {#if ($analysis.questions || []).length}
            <ul>
              {#each $analysis.questions || [] as item}
                <li on:mouseenter={() => hoverMoment(item)} on:mouseleave={leaveMoment}>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>{shortStamp(item)}</button>{/if}
                  <span>{item.text}</span>
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">{$t('summary.none')}</p>{/if}
        </section>
        {/if}

        {#if resultSections.includes('chapters')}
        <section class="summary-section">
          <h4>{$t('summary.chapters')}</h4>
          {#if ($analysis.chapters || []).length}
            <ol class="chapters">
              {#each $analysis.chapters || [] as chapter}
                <li on:mouseenter={() => hoverMoment(chapter)} on:mouseleave={leaveMoment}>
                  <div>
                    {#if itemTimestamp(chapter)}<button class="timestamp" on:click={() => goToTranscript(chapter)} title={$t('common.openInTranscript')}>{shortStamp(chapter)}</button>{/if}
                    <strong>{chapter.title}</strong>
                  </div>
                  {#if chapter.summary}<p>{chapter.summary}</p>{/if}
                </li>
              {/each}
            </ol>
          {:else}<p class="nothing">{$t('summary.chaptersNone')}</p>{/if}
        </section>
        {/if}

        <footer class="hint model">
          {#if $analysis.profile_name}
            <span class="profile-chip" title={$analysis.profile_name}>{$t('summary.profile', { name: $analysis.profile_name })}</span>
          {/if}
          <span>{$t('summary.model', {
            model: displayModel($analysis.model_name, $analysis.model, $t),
            parts: $analysis.parts,
            usage: usageLabel($analysis.usage),
          })}</span>
        </footer>
      </article>
    </div>
  {/if}
</section>

<style>
  .reasoning-toggle.off { opacity: 0.55; }
  .reasoning-toggle:disabled { opacity: 0.55; }
  .old-text-note { margin: 0 0 12px; }
  .old-text-badge {
    margin-left: 8px; padding: 1px 6px; border-radius: var(--radius-full); vertical-align: middle;
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); color: var(--warning-text);
    background: color-mix(in srgb, var(--warning-text) 12%, transparent);
  }
  /* The hosting pane clips its children (overflow: hidden), so this section
     is the single scroll container: when the focus panel pushes content past
     the fold, the whole view scrolls and nothing becomes unreachable. The
     result body is a plain block (no inner overflow) with a floor height so
     flex can never crush it to zero — on very narrow windows the view just
     scrolls a bit further. */
  .summary-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; overflow-y: auto; overflow-x: hidden; }
  .focus-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
  .focus-toggle.on { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.12); }

  /* The panel animates open/closed through the shared Expandable (grid-rows +
     opacity, inert while closed, disabled under prefers-reduced-motion). The
     inner div carries the visual chrome plus the bottom margin that keeps the
     panel clear of the actions row / empty state below. */
  .focus-panel-inner { margin: 0 0 14px; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  .focus-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .focus-label { flex: 0 0 auto; min-width: 150px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .focus-chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip {
    min-height: 28px; padding: 0 11px; border: 1px solid var(--border); border-radius: var(--radius-full);
    background: transparent; color: var(--text-dim); font-size: var(--font-size-control);
  }
  .chip:hover { border-color: var(--accent); color: var(--text); }
  .chip:active { background: rgba(var(--accent-rgb), 0.08); }
  .chip.on { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .focus-hint { width: 100%; }
  .focus-input { flex: 1 1 240px; min-width: 0; }
  .focus-actions { display: flex; gap: 7px; }
  .focus-actions .btn { color: var(--text-dim); }
  .focus-actions .btn:hover { color: var(--text); }
  .actions, .empty-actions { display: flex; flex-wrap: wrap; gap: 7px; }
  .actions { margin-left: auto; align-items: center; gap: 4px; }
  .actions .btn-icon { color: var(--text-dim); }
  .actions .btn-icon:hover:not(:disabled) { color: var(--text); background: var(--hover-strong); }
  .actions .btn-icon:active:not(:disabled) { background: var(--hover-pressed); }
  /* Reasoning beside Create: a framed toggle whose lit ink says "on". */
  .reasoning-switch { min-height: 38px; padding: 0 13px; border-color: var(--border); color: var(--text-dim); }
  .reasoning-switch:hover:not(:disabled) { color: var(--text); border-color: var(--accent-border-mid); }
  .reasoning-switch[aria-pressed="true"] { color: var(--accent-ink); border-color: var(--accent-border-soft); background: rgba(var(--accent-rgb), 0.08); }
  .reasoning-switch.off { opacity: 1; }
  .save { display: inline-flex; align-items: center; gap: 6px; margin-left: 4px; }
  .save.saved:disabled { opacity: 1; background: transparent; color: var(--success-text); border-color: transparent; box-shadow: none; }
  .empty-actions { margin-top: 17px; }
  .create { min-height: 38px; padding: 0 15px; }
  .start-row { margin-top: 18px; display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; align-items: center; }
  .title-row { margin-top: 8px; display: flex; justify-content: center; }
  .title-only { display: inline-flex; align-items: center; gap: 6px; color: var(--text-dim); }
  .title-only:hover:not(:disabled) { color: var(--text); }
  .summary-error { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 12px; padding: 12px; overflow-wrap: anywhere; }
  .summary-error > div:first-child { min-width: 0; flex: 1 1 180px; display: flex; flex-direction: column; gap: 4px; }
  .error-actions { display: flex; flex-wrap: wrap; gap: 6px; }
  .summary-content { position: relative; flex: 1; min-height: 120px; margin-top: 6px; padding-right: 6px; user-select: text;
    /* AI prose must survive unbroken 300-char tokens (URLs, paths): pre-wrapped
       sections keep their line breaks while long tokens break here. */
    overflow-wrap: anywhere; }
  .summary-content.fresh { transform-origin: 50% 0; animation: summary-unfold 1800ms cubic-bezier(0.22, 0.68, 0.26, 1) both; }
  .summary-content.fresh::before { content: ''; position: absolute; top: -7px; left: 0; right: 0; height: 2px; background: var(--accent-ink); box-shadow: 0 0 12px rgba(var(--accent-rgb), 0.4); transform-origin: left; pointer-events: none; animation: result-streak 1200ms ease-out both; }
  .fresh .summary-section { animation: section-arrive 950ms cubic-bezier(0.22, 0.68, 0.26, 1) both; }
  .fresh .summary-section:nth-child(2) { animation-delay: 120ms; }
  .fresh .summary-section:nth-child(3) { animation-delay: 240ms; }
  .fresh .summary-section:nth-child(4) { animation-delay: 360ms; }
  .fresh .summary-section:nth-child(5) { animation-delay: 480ms; }
  @keyframes summary-unfold { from { opacity: 0.15; transform: perspective(900px) rotateX(-12deg) translateY(24px) scale(0.96); } to { opacity: 1; transform: perspective(900px) rotateX(0) translateY(0) scale(1); } }
  @keyframes section-arrive { from { opacity: 0; transform: translate(12px, 8px); clip-path: inset(0 0 100% 0); } to { opacity: 1; transform: translate(0, 0); clip-path: inset(0); } }
  @keyframes result-streak { 0% { opacity: 0; transform: scaleX(0); } 30% { opacity: 0.7; } 80% { transform: scaleX(1); } 100% { opacity: 0; transform: scaleX(1); } }
  @media (prefers-reduced-motion: reduce) {
    .summary-content, .fresh .summary-section { animation: none !important; }
    .summary-content::before { display: none; }
  }
  :global(.motion-off) .summary-content, :global(.motion-off) .fresh .summary-section { animation: none !important; }
  :global(.motion-off) .summary-content::before { display: none; }
  .summary-document { width: min(760px, 100%); margin: 0 auto; }
  .summary-section { padding: 18px 2px; border-top: 1px solid var(--border); }
  .summary-section:first-child { padding-top: 2px; border-top: none; }
  .summary-section h4 { margin: 0 0 9px; font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .summary-section p { margin: 0; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section ul, .summary-section ol { margin: 0; padding-left: 22px; }
  .summary-section li { margin: 7px 0; padding-left: 3px; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section li:first-child { margin-top: 0; }
  .summary-section li:last-child { margin-bottom: 0; }
  .timestamp {
    min-height: auto; margin: 0 6px 0 0; padding: 1px 6px; border: none; border-radius: var(--radius-full);
    background: rgba(var(--accent-rgb), 0.12); color: var(--accent-ink);
    font-family: var(--font-mono); font-size: var(--font-size-micro); font-variant-numeric: tabular-nums;
    vertical-align: 1px;
  }
  .timestamp:hover { background: rgba(var(--accent-rgb), 0.24); }
  .item-meta { display: block; margin-top: 2px; }
  .chapters li + li { margin-top: 12px; }
  .chapters p { margin-top: 2px; color: var(--text-dim); }
  .nothing { color: var(--text-dim); font-size: var(--font-size-control); }
  .model { padding: 12px 2px 2px; border-top: 1px solid var(--border); display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; }
  /* Which Custom API profile produced this summary: the model line names the
     model, this names the endpoint+key pair that served it. Old saved
     analyses carry no profile and render exactly as before. */
  .profile-chip {
    align-self: center; padding: 1px 9px; border-radius: var(--radius-full);
    color: var(--accent-ink); background: color-mix(in srgb, var(--accent) 14%, transparent);
    white-space: nowrap;
  }
</style>
