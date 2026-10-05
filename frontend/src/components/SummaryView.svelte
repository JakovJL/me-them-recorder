<script>
  import { Brain, GitMerge, ListChecks, PenLine, SendHorizontal } from 'lucide-svelte';
  import { onDestroy } from 'svelte';
  import { get } from 'svelte/store';
  import {
    analysis, analysisState, analysisSaved, analysisError, analysisProgress, analysisPhase,
    settingsOpen, settings, transcript, transcriptDraft,
    analysisFocus, ALL_ANALYSIS_SECTIONS,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { analyze, cancelAnalysis, saveAnalysis } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import { visiblePhases } from '../lib/analysisPhases.js';
  import EmptyState from './EmptyState.svelte';
  import Expandable from './Expandable.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import { t, nt, msg } from '../lib/i18n.svelte.js';
  import { displayModel } from '../lib/format.js';

  $: analyzing = $analysisState === 'running';

  // ---- Live phase card (mirrors mockups/summary-phases.html) ----
  // The stepper mirrors the reducer's PHASES order via visiblePhases();
  // `merge` is only a real step when the summary runs in more than one part.
  const PHASE_STEP_KEYS = {
    send: 'summary.phaseSend',
    reason: 'summary.phaseReason',
    write: 'summary.phaseWrite',
    merge: 'summary.phaseMerge',
    finalize: 'summary.phaseFinalize',
  };
  $: phaseState = $analysisPhase;
  $: livePhase = phaseState?.phase || null;
  $: liveParts = phaseState?.parts || 1;
  $: livePart = phaseState?.part || 1;
  $: reasoningTail = phaseState?.tail || '';
  $: writtenChars = phaseState?.written || 0;
  $: visibleSteps = visiblePhases(liveParts).map((id) => ({ id, key: PHASE_STEP_KEYS[id] }));
  $: currentIdx = visibleSteps.findIndex((step) => step.id === livePhase);
  function stepDone(id) {
    const idx = visibleSteps.findIndex((step) => step.id === id);
    return currentIdx >= 0 && idx >= 0 && idx < currentIdx;
  }
  $: phaseTitle = !livePhase
    ? $t('summary.phaseIdle')
    : livePhase === 'send'
      ? (liveParts > 1
        ? $t('summary.phaseSendTitle', { part: livePart, parts: liveParts })
        : $t('summary.phaseSendSingleTitle'))
      : livePhase === 'reason' ? $t('summary.phaseReasonTitle')
      : livePhase === 'write' ? $t('summary.phaseWriteTitle')
      : livePhase === 'merge' ? $t('summary.phaseMergeTitle')
      : $t('summary.phaseFinalizeTitle');
  $: iconBusy = livePhase === null
    || livePhase === 'send' || livePhase === 'reason' || livePhase === 'write';
  $: meterLabel = !livePhase || livePhase === 'send' || livePhase === 'reason' || livePhase === 'write'
    ? $t('summary.phaseParts', { part: livePart, parts: liveParts })
    : livePhase === 'merge' ? $t('summary.phaseMerge')
    : $t('summary.phaseFinalize');

  // Elapsed clock: a component-local 100 ms interval that runs only while
  // the analysis is live (same pattern as LivePanel's clock). The origin
  // lives in the phase state, so a workspace remount (leaving the meeting
  // and coming back) resumes the run's real elapsed time instead of
  // restarting at zero.
  let elapsedMs = 0;
  let elapsedTimer = null;
  let elapsedOrigin = null;
  $: if (analyzing) startElapsed(phaseState?.startedAt || Date.now()); else stopElapsed();
  function startElapsed(origin) {
    if (elapsedTimer && elapsedOrigin === origin) return;
    if (elapsedTimer) clearInterval(elapsedTimer);
    elapsedOrigin = origin;
    elapsedMs = Math.max(0, Date.now() - origin);
    elapsedTimer = setInterval(() => { elapsedMs = Date.now() - origin; }, 100);
  }
  function stopElapsed() {
    if (elapsedTimer) {
      clearInterval(elapsedTimer);
      elapsedTimer = null;
    }
  }
  onDestroy(stopElapsed);
  function clockLabel(ms) {
    const s = Math.max(0, ms) / 1000;
    const mm = String(Math.floor(s / 60)).padStart(2, '0');
    const ss = String(Math.floor(s % 60)).padStart(2, '0');
    return `${mm}:${ss}.${Math.floor((s % 1) * 10)}`;
  }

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
  // Real provider usage, when the analysis pipeline reported it (see
  // analysis/core.py `_sum_usage`): token totals plus an optional cost that is
  // only present when every counted pass reported one. Old saved analyses have
  // no `usage` and the footer renders exactly as before.
  function formatTokens(value) {
    const number = Math.max(0, Number(value) || 0);
    if (number >= 1000) return $t('number.thousand', { value: (number / 1000).toFixed(number >= 10000 ? 0 : 1) });
    return `${Math.round(number)}`;
  }

  function usageLabel(usage) {
    if (!usage || !usage.total_tokens) return '';
    const tokens = formatTokens(usage.total_tokens);
    let label = $nt('summary.token', usage.total_tokens, { tokens });
    const cost = usage.cost_usd;
    if (typeof cost === 'number' && cost > 0) {
      label += ' · $' + (cost < 0.01 ? cost.toFixed(3) : cost.toFixed(2));
    }
    return label;
  }
</script>

<section class="summary-view">
  <div class="focus-bar">
    <button class="btn btn-ghost focus-toggle" on:click={() => focusOpen = !focusOpen} aria-expanded={focusOpen}>
      {$t('summary.focusTitle')}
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
      >{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
      <button class="btn btn-ghost" on:click={analyze} disabled={analyzing || $transcriptDraft}>{$t('summary.refresh')}</button>
      <!-- Saved-on-disk state mirrors the providers' "Provider active" button:
           disabled, but the label says why instead of silently dead-ending. -->
      <button class="btn btn-primary" on:click={saveAnalysis} disabled={analyzing || $analysisSaved}>
        {$t($analysisSaved ? 'summary.saved' : 'summary.save')}
      </button>
    </div>
  {/if}

  {#if analyzing}
    <div class="phase-card">
      <div class="stepper">
        {#each visibleSteps as step, i}
          {#if i > 0}<span class="step-sep" aria-hidden="true">·</span>{/if}
          <span class="step" class:current={step.id === livePhase} class:done={stepDone(step.id)}>
            <span class="dot" aria-hidden="true"></span><span class="tick" aria-hidden="true">✓</span>{$t(step.key)}
          </span>
        {/each}
      </div>

      <div class="hero">
        <div class="phase-icon" class:busy={iconBusy} aria-hidden="true">
          <SendHorizontal size={24} class={livePhase === 'send' ? 'on' : ''} />
          <Brain size={24} class={livePhase === null || livePhase === 'reason' ? 'on' : ''} />
          <PenLine size={24} class={livePhase === 'write' ? 'on' : ''} />
          <GitMerge size={24} class={livePhase === 'merge' ? 'on' : ''} />
          <ListChecks size={24} class={livePhase === 'finalize' ? 'on' : ''} />
        </div>
        <div class="status">
          <h2>{phaseTitle}</h2>
          {#if livePhase === 'write'}
            <div class="live">{$nt('summary.phaseWritten', writtenChars, { written: writtenChars })}</div>
          {/if}
        </div>
      </div>

      {#if reasoningTail}
        <div class="tail"><span class="tail-text">{reasoningTail}<span class="caret" aria-hidden="true"></span></span></div>
      {/if}

      {#if livePhase === null || livePhase === 'write'}
        <div class="writing" aria-hidden="true"><div></div><div></div><div></div></div>
      {/if}

      <div class="meter">
        <span class="label">{meterLabel}</span>
        <div class="track"><ProgressBar label={$t('status.analyzing')} done={$analysisProgress[0]} total={$analysisProgress[1] > 1 ? $analysisProgress[1] : 0} /></div>
        <span class="clock">{clockLabel(elapsedMs)}</span>
      </div>

      <div class="cardfoot">
        <button class="btn btn-danger cancel" on:click={cancelAnalysis} title={$t('summary.cancel')}>{$t('summary.cancel')}</button>
      </div>
    </div>
  {:else if $analysisError && !$analysis}
    <EmptyState iconVariant="danger" width="min(560px, 94%)" title={$t('summary.failed')} description={$msg($analysisError)}>
      <span slot="icon">!</span>
      <div class="empty-actions">
        <button class="btn btn-primary" on:click={analyze}>{$t('summary.retry')}</button>
        {#if showSettings}<button class="btn btn-ghost" on:click={() => settingsOpen.set(true)}>{$t('summary.settings')}</button>{/if}
      </div>
    </EmptyState>
  {:else if !$analysis}
    <EmptyState width="min(560px, 94%)" title={$t($transcriptDraft ? 'summary.draftTitle' : 'summary.emptyTitle')} description={$t($transcriptDraft ? 'summary.draftDesc' : 'summary.emptyDesc')}>
      <div class="start-row">
        <button class="btn btn-ghost reasoning-toggle" class:off={!$settings.analysis_reasoning} on:click={toggleReasoning} aria-pressed={$settings.analysis_reasoning} title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}>{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
        <button class="btn btn-primary create" on:click={analyze} disabled={$transcriptDraft}>{$t('summary.createSummary')}</button>
      </div>
    </EmptyState>
  {/if}
  {#if $analysisError && $analysis && !analyzing}
    <div class="summary-error notice danger">
      <div><strong>{$t('summary.failed')}</strong><span>{$msg($analysisError)}</span></div>
      <div class="error-actions">
        <button class="btn btn-ghost btn-sm" on:click={analyze}>{$t('summary.retry')}</button>
        {#if showSettings}<button class="btn btn-ghost btn-sm" on:click={() => settingsOpen.set(true)}>{$t('summary.settings')}</button>{/if}
      </div>
    </div>
  {/if}
  {#if $analysis && !analyzing}
    <div class="summary-content mount-fade">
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

        <footer class="hint model">
          {#if $analysis.profile_name}
            <span class="profile-chip">{$t('summary.profile', { name: $analysis.profile_name })}</span>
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
  .focus-toggle:active { background: rgba(var(--accent-rgb), 0.08); }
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
  .actions, .empty-actions { display: flex; gap: 7px; }
  .actions { justify-self: end; }
  .empty-actions { margin-top: 17px; }
  .create { min-height: 38px; padding: 0 15px; }
  .start-row { margin-top: 18px; display: flex; gap: 7px; align-items: center; }
  /* Live phase card — mirrors mockups/summary-phases.html: a console-style
     stepper, a crossfading phase icon with a breathing glow while tokens
     flow, the live reasoning tail, a shimmer placeholder while the model
     writes, and the parts meter with the elapsed clock. */
  .phase-card {
    width: min(760px, 100%);
    margin: 18px auto 0;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--panel-bg);
    padding: 18px 18px 14px;
  }
  .stepper { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; margin-bottom: 16px; }
  .step {
    display: inline-flex; align-items: center; gap: 5px; font-family: var(--font-mono);
    font-size: var(--font-size-micro); letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-dim);
    opacity: 0.45; transition: opacity 0.3s, color 0.3s;
  }
  .step .dot { width: 5px; height: 5px; border-radius: 50%; background: var(--text-dim); }
  .step.current { opacity: 1; color: var(--accent-ink); }
  .step.current .dot { background: var(--accent-ink); animation: dotpulse 1.2s ease-in-out infinite; }
  .step.done { opacity: 0.8; color: var(--success-text); }
  .step.done .dot { display: none; }
  .step .tick { display: none; }
  .step.done .tick { display: inline; }
  .step-sep { color: var(--border); font-size: var(--font-size-micro); }
  @keyframes dotpulse { 50% { transform: scale(1.7); opacity: 0.55; } }
  .hero { display: flex; gap: 14px; align-items: flex-start; min-height: 58px; }
  .phase-icon {
    position: relative; flex: 0 0 56px; height: 56px; border-radius: var(--radius-md);
    background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink);
    display: grid; place-items: center;
  }
  .phase-icon.busy { animation: breathe 2.6s ease-in-out infinite; }
  @keyframes breathe {
    0%, 100% { box-shadow: 0 0 0 0 rgba(var(--accent-rgb), 0); }
    50% { box-shadow: 0 0 0 9px rgba(var(--accent-rgb), 0.07); }
  }
  /* The icons come from the lucide-svelte child components, so the scoped
     selectors must go global — every icon is mounted once and the active
     phase's `.on` class fades it in (crossfade with a slight unscale). */
  .phase-icon :global(svg) {
    position: absolute; width: 24px; height: 24px; opacity: 0;
    transform: scale(0.7) rotate(-12deg); transition: opacity 0.35s, transform 0.35s;
  }
  .phase-icon :global(svg.on) { opacity: 1; transform: scale(1) rotate(0); }
  .status { min-width: 0; padding-top: 3px; }
  .status h2 { margin: 0 0 4px; font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head); font-weight: var(--font-weight-semibold); line-height: var(--line-height-tight); }
  .status .live {
    font-family: var(--font-mono); font-size: var(--font-size-control); color: var(--accent-ink);
    font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  /* Reasoning tail: a terminal-style ribbon showing the tail of the live
     reasoning window. Flex + justify-flex-end pins the newest lines to the
     bottom while overflow clips the old ones under the top fade. */
  .tail {
    position: relative; margin: 12px 0 0 70px; padding: 9px 12px 8px; overflow: hidden;
    border-left: 2px solid rgba(var(--accent-rgb), 0.5); border-radius: 4px;
    background: rgba(var(--accent-rgb), 0.055);
    font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.55; color: var(--text-dim);
    max-height: 56px;
    display: flex; flex-direction: column; justify-content: flex-end;
  }
  .tail::before {
    content: ""; position: absolute; inset: 0 0 auto 0; height: 18px;
    background: linear-gradient(180deg, var(--bg-elev), transparent); pointer-events: none;
  }
  .tail .tail-text { white-space: pre-wrap; word-break: break-word; }
  .tail .caret {
    display: inline-block; width: 7px; height: 12px; margin-left: 2px; vertical-align: -2px;
    background: var(--accent-ink); opacity: 0.8; animation: caretblink 1s steps(1) infinite;
  }
  @keyframes caretblink { 50% { opacity: 0; } }
  .writing { margin: 14px 0 2px 70px; display: flex; flex-direction: column; gap: 11px; }
  .writing div {
    height: 12px; border-radius: var(--radius-full);
    background: linear-gradient(100deg, var(--bg-elev-2) 25%, rgba(var(--accent-rgb), 0.13) 42%, var(--bg-elev-2) 58%);
    background-size: 220% 100%; animation: shimmer 1.4s infinite linear;
  }
  @keyframes shimmer { to { background-position-x: -220%; } }
  .writing div:nth-child(1) { width: 42%; }
  .writing div:nth-child(2) { width: 88%; }
  .writing div:nth-child(3) { width: 74%; }
  .meter { display: flex; align-items: center; gap: 12px; margin-top: 16px; }
  .meter .label {
    font-family: var(--font-mono); font-size: var(--font-size-micro); letter-spacing: 0.1em;
    color: var(--text-dim); text-transform: uppercase; white-space: nowrap;
  }
  .track { flex: 1; min-width: 32px; }
  .clock { font-family: var(--font-mono); font-size: var(--font-size-caption); color: var(--text-dim); font-variant-numeric: tabular-nums; min-width: 52px; text-align: right; }
  .cardfoot { display: flex; align-items: center; gap: 10px; margin-top: 13px; }
  .cardfoot .cancel { margin-left: auto; }
  @media (prefers-reduced-motion: reduce) {
    .phase-icon.busy, .step.current .dot, .writing div, .tail .caret { animation: none; }
  }
  .summary-error { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 12px; padding: 12px; overflow-wrap: anywhere; }
  .summary-error > div:first-child { min-width: 0; flex: 1 1 180px; display: flex; flex-direction: column; gap: 4px; }
  .error-actions { display: flex; flex-wrap: wrap; gap: 6px; }
  .summary-content { flex: 1; min-height: 120px; margin-top: 16px; padding-right: 6px; user-select: text; }
  .summary-document { width: min(760px, 100%); margin: 0 auto; }
  .summary-section { padding: 18px 2px; border-top: 1px solid var(--border); }
  .summary-section:first-child { padding-top: 2px; border-top: none; }
  .summary-section h4 { margin: 0 0 9px; font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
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
