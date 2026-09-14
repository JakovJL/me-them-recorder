<script>
  import { Clock3, Brain, Coins, Layers3, RefreshCw, Save, Settings2, Sparkles, X } from 'lucide-svelte';
  import { get } from 'svelte/store';
  import {
    analysis, analysisState, analysisError, analysisProgress,
    questionState, settingsOpen, settings, transcript, transcriptDraft,
    analysisFocus, ALL_ANALYSIS_SECTIONS,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { analyze, cancelAnalysis, saveAnalysis } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import EmptyState from './EmptyState.svelte';
  import Expandable from './Expandable.svelte';
  import { t, nt, msg } from '../lib/i18n.svelte.js';
  import { displayModel } from '../lib/format.js';

  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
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
  $: showSettings = $analysisError && [
    'error.noOpenrouterKey',
    'error.openrouterPrivacyPolicy',
    'error.customApiNotConfigured',
    'error.customApiInvalidUrl',
    'error.customApiAuth',
    'error.customApiConnection',
  ].includes($analysisError.key || '');
  let estimate = null;
  let estimating = false;
  let estimateSignature = '';
  let estimateRequest = 0;
  $: signature = $transcriptDraft ? '' : `${$settings.analysis_provider}:${$settings.openrouter_model}:${$settings.custom_api_model}:${$transcript.length}:${$transcript.reduce((total, item) => total + (item.text || '').length, 0)}`;
  $: if (signature && signature !== estimateSignature) {
    estimateSignature = signature;
    refreshEstimate();
  }

  async function refreshEstimate() {
    const request = ++estimateRequest;
    estimating = true;
    try {
      const result = await call('get_analysis_estimate');
      if (request === estimateRequest) estimate = result.ok ? result.estimate : null;
    } catch (_) {
      if (request === estimateRequest) estimate = null;
    } finally {
      if (request === estimateRequest) estimating = false;
    }
  }

  function compactNumber(value) {
    const number = Math.max(0, Number(value) || 0);
    if (number >= 1000) return $t('number.thousand', { value: (number / 1000).toFixed(number >= 10000 ? 0 : 1) });
    return `${Math.round(number)}`;
  }

  function timeValue(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    return value < 60 ? $t('summary.sec', { value: Math.round(value) }) : $t('summary.min', { value: Math.ceil(value / 60) });
  }

  function timeRange(value) {
    return `${timeValue(value.low)}–${timeValue(value.high)}`;
  }

  function tokenRange() {
    const low = estimate.input_tokens.low + estimate.output_tokens.low;
    const high = estimate.input_tokens.high + estimate.output_tokens.high;
    return `${compactNumber(low)}–${compactNumber(high)}`;
  }

  function costRange(cost) {
    if (cost.free) return $t('summary.free');
    if (!cost.known) return $t('summary.costUnknown');
    if (cost.high < 0.01) return '< $0.01';
    return `$${cost.low.toFixed(2)}–$${cost.high.toFixed(2)}`;
  }
</script>

<section class="summary-view" aria-live="polite">
  <div class="focus-bar">
    <button class="btn btn-ghost focus-toggle" on:click={() => focusOpen = !focusOpen} aria-expanded={focusOpen}>
      <Settings2 size={15} /> {$t('summary.focusTitle')}
    </button>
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

  {#if $analysis}
    <div class="actions">
      <button
        class="btn btn-ghost reasoning-toggle"
        class:off={!$settings.analysis_reasoning}
        on:click={toggleReasoning}
        aria-pressed={$settings.analysis_reasoning}
        title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}
        disabled={analyzing}
      ><Brain size={15} />{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
      <button class="btn btn-ghost" on:click={analyze} disabled={analyzing || asking || $transcriptDraft}><RefreshCw size={15} />{$t('summary.refresh')}</button>
      <button class="btn btn-primary" on:click={saveAnalysis} disabled={analyzing || asking}><Save size={15} />{$t('summary.save')}</button>
    </div>
  {/if}

  {#if analyzing}
    <div class="loading-state">
      <div class="loading-copy">
        <span class="spark"><Sparkles size={21} /></span>
        <div>
          <strong>{$t('summary.creating')}</strong>
          <span>{$t('summary.creatingDesc')}</span>
          {#if estimate}<small class="hint">{$t('summary.usual')} {timeRange(estimate.seconds)} · {$nt('summary.request', estimate.requests)}</small>{/if}
        </div>
        {#if $analysisProgress[1]}<b>{$analysisProgress[0]}/{$analysisProgress[1]}</b>{/if}
        <button class="btn btn-danger cancel" on:click={cancelAnalysis} title={$t('summary.cancel')}><X size={15} />{$t('summary.cancel')}</button>
      </div>
      <div class="progress progress-sm"><span class="progress-fill" style={`width: ${$analysisProgress[1] ? ($analysisProgress[0] / $analysisProgress[1]) * 100 : 18}%`}></span></div>
      <div class="skeleton-lines" aria-hidden="true">
        <div></div>
        <div></div>
        <div></div>
        <div></div>
      </div>
    </div>
  {:else if $analysisError}
    <EmptyState iconVariant="danger" width="min(560px, 94%)" title={$t('summary.failed')} description={$msg($analysisError)}>
      <span slot="icon">!</span>
      <div class="empty-actions">
        <button class="btn btn-primary" on:click={analyze} disabled={asking}><RefreshCw size={15} />{$t('summary.retry')}</button>
        {#if showSettings}<button class="btn btn-ghost" on:click={() => settingsOpen.set(true)}><Settings2 size={15} />{$t('summary.settings')}</button>{/if}
      </div>
    </EmptyState>
  {:else if !$analysis}
    <EmptyState width="min(560px, 94%)" title={$t($transcriptDraft ? 'summary.draftTitle' : 'summary.emptyTitle')} description={$t($transcriptDraft ? 'summary.draftDesc' : 'summary.emptyDesc')}>
      {#if !$transcriptDraft}<div class="estimate-card panel" aria-busy={estimating}>
        {#if estimating && !estimate}
          <span class="estimate-loading"><RefreshCw class="spin" size={15} />{$t('summary.estimating')}</span>
        {:else if estimate}
          <div>
            <span class="hint"><Layers3 size={15} />{$t('summary.volume')}</span>
            <strong>{estimate.parts === 1 ? $t('summary.shortTranscript') : $nt('summary.part', estimate.parts)} · {$nt('summary.request', estimate.requests)}</strong>
          </div>
          <div>
            <span class="hint"><Clock3 size={15} />{$t('summary.usual')}</span>
            <strong>{timeRange(estimate.seconds)}</strong>
          </div>
          <div>
            <span class="hint"><Coins size={15} />{$t('summary.cost')}</span>
            <strong>{costRange(estimate.cost_usd)}</strong>
          </div>
          <small class="hint">{$t('summary.tokensApprox', { tokens: tokenRange() })}</small>
        {:else}
          <span class="estimate-loading">{$t('summary.estimateUnavailable')}</span>
        {/if}
      </div>{/if}
      <button
        class="btn btn-ghost reasoning-toggle"
        class:off={!$settings.analysis_reasoning}
        on:click={toggleReasoning}
        aria-pressed={$settings.analysis_reasoning}
        title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}
      ><Brain size={15} />{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
      <button class="btn btn-primary create" on:click={analyze} disabled={asking || $transcriptDraft}><Sparkles size={16} />{$t('summary.createSummary')}</button>
      <small class="hint sent-note">{$t('summary.sentToCloud')}</small>
    </EmptyState>
  {:else}
    <div class="summary-content">
      <article class="summary-document">
        <section class="summary-section">
          <h4>{$t('summary.summary')}</h4>
          <p>{$analysis.summary || $t('summary.summaryMissing')}</p>
        </section>

        {#if resultSections.includes('decisions')}
        <section class="summary-section">
          <h4>{$t('summary.decisions')}</h4>
          {#if ($analysis.decisions || []).length}
            <ul>
              {#each $analysis.decisions || [] as item}
                <li>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>[{itemTimestamp(item)}]</button>{/if}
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
                <li>
                  <div>
                    {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>[{itemTimestamp(item)}]</button>{/if}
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
                <li>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title={$t('common.openInTranscript')}>[{itemTimestamp(item)}]</button>{/if}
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
                <li>
                  <div>
                    {#if itemTimestamp(chapter)}<button class="timestamp" on:click={() => goToTranscript(chapter)} title={$t('common.openInTranscript')}>[{itemTimestamp(chapter)}]</button>{/if}
                    <strong>{chapter.title}</strong>
                  </div>
                  {#if chapter.summary}<p>{chapter.summary}</p>{/if}
                </li>
              {/each}
            </ol>
          {:else}<p class="nothing">{$t('summary.chaptersNone')}</p>{/if}
        </section>
        {/if}

        <footer class="hint model">{$t('summary.model', {
          model: displayModel($analysis.model_name, $analysis.model, $t),
          parts: $analysis.parts,
        })}</footer>
      </article>
    </div>
  {/if}
</section>

<style>
  .reasoning-toggle.off { opacity: 0.55; }
  .reasoning-toggle:disabled { opacity: 0.55; }
  /* The hosting pane clips its children (overflow: hidden), so this section
     is the single scroll container: when the focus panel pushes content past
     the fold, the whole view scrolls and nothing becomes unreachable. The
     result body is a plain block (no inner overflow) with a floor height so
     flex can never crush it to zero — on very narrow windows the view just
     scrolls a bit further. */
  .summary-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; overflow-y: auto; overflow-x: hidden; }
  .focus-bar { display: flex; margin-bottom: 10px; }
  .focus-toggle { align-self: flex-start; color: var(--text-dim); }
  .focus-toggle:hover { color: var(--text); border-color: var(--accent); }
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
  .chip.on { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .focus-hint { width: 100%; }
  .focus-input { flex: 1 1 240px; min-width: 0; }
  .focus-actions { display: flex; gap: 7px; }
  .focus-actions .btn { color: var(--text-dim); }
  .focus-actions .btn:hover { color: var(--text); }
  .actions, .empty-actions { display: flex; gap: 7px; }
  .actions { justify-self: end; }
  .empty-actions { margin-top: 17px; }
  .spark { width: 54px; height: 54px; display: inline-flex; align-items: center; justify-content: center; border-radius: var(--radius-lg); background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink); }
  .create { margin-top: 18px; min-height: 38px; padding: 0 15px; }
  .sent-note { margin-top: 10px; }
  .estimate-card { width: 100%; min-height: 88px; margin-top: 18px; padding: 12px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; text-align: left; }
  .estimate-card > div { min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .estimate-card > div > span { display: flex; align-items: center; gap: 5px; }
  .estimate-card strong { font-size: var(--font-size-control); line-height: var(--line-height-tight); }
  .estimate-card > small { grid-column: 1 / -1; margin: 0; }
  .estimate-loading { grid-column: 1 / -1; align-self: center; display: flex; align-items: center; justify-content: center; gap: 7px; color: var(--text-dim); font-size: var(--font-size-control); }
  .loading-state { margin-top: 18px; overflow: hidden; }
  .loading-copy { display: flex; align-items: center; gap: 12px; }
  .loading-copy .spark { width: 42px; height: 42px; border-radius: var(--radius-md); }
  .loading-copy div { display: flex; flex-direction: column; gap: 3px; }
  .loading-copy strong { font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .loading-copy span { color: var(--text-dim); font-size: var(--font-size-control); }
  .loading-copy small { margin-top: 2px; }
  .loading-copy b { margin-left: auto; color: var(--text-dim); font-size: var(--font-size-control); }
  .loading-copy .cancel { margin-left: auto; align-self: center; }
  .progress { margin: 14px 0 16px; }
  .progress span { display: block; height: 100%; min-width: 12%; border-radius: inherit; background: var(--accent); transition: width 0.25s; }
  .skeleton-lines { display: flex; flex-direction: column; gap: 11px; }
  .skeleton-lines div { height: 13px; border-radius: var(--radius-full); background: linear-gradient(100deg, var(--bg-elev-2) 25%, rgba(var(--accent-rgb), 0.09) 42%, var(--bg-elev-2) 58%); background-size: 220% 100%; animation: shimmer 1.4s infinite; }
  .skeleton-lines div:nth-child(1) { width: 42%; }
  .skeleton-lines div:nth-child(2) { width: 94%; }
  .skeleton-lines div:nth-child(3) { width: 86%; }
  .skeleton-lines div:nth-child(4) { width: 68%; }
  .summary-content { flex: 1; min-height: 120px; margin-top: 16px; padding-right: 6px; user-select: text; }
  .summary-document { width: min(760px, 100%); margin: 0 auto; }
  .summary-section { padding: 18px 2px; border-top: 1px solid var(--border); }
  .summary-section:first-child { padding-top: 2px; border-top: none; }
  .summary-section h4 { margin: 0 0 9px; font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .summary-section p { margin: 0; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section ul, .summary-section ol { margin: 0; padding-left: 22px; }
  .summary-section li { margin: 7px 0; padding-left: 3px; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section li:first-child { margin-top: 0; }
  .summary-section li:last-child { margin-bottom: 0; }
  .timestamp { min-height: auto; margin: 0 4px 0 0; padding: 0; border: none; background: transparent; color: var(--accent-ink); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; vertical-align: baseline; }
  .timestamp:hover { text-decoration: underline; }
  .item-meta { display: block; margin-top: 2px; }
  .chapters li + li { margin-top: 12px; }
  .chapters p { margin-top: 2px; color: var(--text-dim); }
  .nothing { color: var(--text-dim); font-size: var(--font-size-control); }
  .model { padding: 12px 2px 2px; border-top: 1px solid var(--border); }
  @keyframes shimmer { to { background-position-x: -220%; } }
</style>
