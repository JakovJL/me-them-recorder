<script>
  import {
    liveTranscript, liveUnstable, liveActive, settings, liveThemName, transcriptionStage, liveState, liveLag, liveLagKnown,
    liveQuestionState, liveQuestionError, liveQuestionProgress, liveQuestionHistory, liveQuestionDraft,
    interviewSession,
  } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { buildTranscriptText, copyText } from '../lib/clipboard.js';
  import { afterUpdate, onMount, onDestroy } from 'svelte';
  import { ArrowUp, Clock3, Copy, Loader2, MessageCircle, X } from 'lucide-svelte';
  import { askLiveQuestion, cancelLiveQuestion } from '../lib/recorder.js';
  import { itemTimestamp } from '../lib/meeting.js';
  import { displayModel, timestampSeconds } from '../lib/format.js';

  $: visible = $liveActive;
  // The Interview mode owns its own question flow (InterviewPanel): the
  // ordinary live Q&A thread and composer hide while the scenario is on, so
  // two answer threads never compete. Transcript, tails, lag, and clock are
  // untouched — the drawer keeps showing the conversation either way.
  $: ordinaryQa = !$interviewSession.enabled;
  // A cold local engine loads its model on the first chunk; the backend
  // reports it as the loading_model stage so the drawer says what is
  // actually happening instead of "Waiting for the first speech…".
  $: modelLoading = $transcriptionStage === 'loading_model';
  // Worker-level phase: a chunk's inference is in flight right now.
  $: processing = $liveState.phase === 'processing';
  // Live elapsed counter: ticks once a second so a chunk that takes longer
  // than the cadence visibly counts up instead of looking like a hang.
  let now = 0;
  let clock;
  onMount(() => { clock = setInterval(() => { now = Date.now(); }, 1000); });
  onDestroy(() => clearInterval(clock));
  $: processingElapsed = processing
    ? Math.max(0, Math.round((now - $liveState.at) / 1000))
    : 0;
  // Longer than one full chunk interval means recognition is slower than
  // real time — worth an explicit hint, not just the counting seconds.
  $: processingSlow = processing
    && processingElapsed >= Math.max(10, $settings.live_chunk_seconds || 30);
  // The streaming worker reports how much captured sound the live text has not
  // reached yet. The reading is always shown once that worker reports one — a number
  // that only appears when something is wrong cannot be trusted to be working —
  // and past the threshold the strip switches to a warning tone.
  const LAG_WARN_SECONDS = 5;
  $: lagging = $liveLag >= LAG_WARN_SECONDS;
  // One decimal: at the honest sub-second readings the integer would always be
  // 0, which is exactly the "is this thing even measuring?" doubt worth
  // answering on screen.
  $: lagDisplay = Math.round($liveLag * 10) / 10;
  // Auto-follow the newest line until the user scrolls up to read; scrolling
  // back to the bottom re-enables following.
  let following = true;

  let listEl;
  let lastCount = 0;
  let qaText = '';
  let lastSubmitted = '';
  let lastQaCount = 0;
  let lastQaError = false;
  $: liveAsking = $liveQuestionState === 'running';

  $: if (visible) following = true;

  function onScroll() {
    if (!listEl) return;
    const distance = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
    following = distance <= 24;
    // Snap to the very latest line when the user returns to the bottom.
    if (following) listEl.scrollTop = listEl.scrollHeight;
  }

  function onWheel(event) {
    // The scroll event arrives asynchronously while live updates land several
    // times a second: without a synchronous intent signal the next
    // afterUpdate re-pinned the list before `following` could flip, and a
    // manual wheel scroll looked frozen. Wheel-up is that intent signal.
    if (event.deltaY < 0) following = false;
  }

  function onPointerDown(event) {
    // Scrollbar drags and touch gestures never fire a wheel event; the
    // pointerdown is the earliest synchronous intent. Only the list itself
    // (the scrollbar strip) and touch count — clicking a line or the evidence
    // buttons must not silently stop following. Returning to the bottom
    // re-arms following through onScroll.
    if (event.pointerType === 'touch' || event.target === listEl) following = false;
  }

  afterUpdate(() => {
    if (visible && following && listEl &&
        ($liveTranscript.length !== lastCount
          || $liveQuestionHistory.length !== lastQaCount
          || !!$liveQuestionError !== lastQaError)) {
      lastCount = $liveTranscript.length;
      lastQaCount = $liveQuestionHistory.length;
      lastQaError = !!$liveQuestionError;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });

  async function copyLive() {
    const text = buildTranscriptText($liveTranscript, {
      withTimestamp: false,
      meName: $settings.me_name,
      themName: $liveThemName,
    });
    const ok = await copyText(text);
    if (!ok && listEl) {
      // Clipboard blocked; fall back to a temporary selection the user can copy.
      const range = document.createRange();
      range.selectNodeContents(listEl);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    }
  }

  async function submitLiveQuestion() {
    const clean = qaText.trim();
    if (!clean || liveAsking) return;
    lastSubmitted = clean;
    if (await askLiveQuestion(clean)) qaText = '';
  }

  async function retryLiveQuestion() {
    // The composer text is already cleared after a successful ask; the last
    // submitted question is the only copy left for the Retry card.
    if (!lastSubmitted || liveAsking) return;
    await askLiveQuestion(lastSubmitted);
  }

  function qaKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submitLiveQuestion();
    }
  }

  function focusEvidence(timestamp) {
    const t = timestampSeconds(timestamp);
    if (t === null || !listEl) return;
    const lines = listEl.querySelectorAll('.line[data-start]');
    for (const el of lines) {
      const start = parseFloat(el.dataset.start || '');
      if (Math.abs(start - t) < 1.5) {
        el.scrollIntoView({ block: 'center' });
        el.classList.add('evidence-highlight');
        setTimeout(() => el.classList.remove('evidence-highlight'), 2200);
        following = false;
        return;
      }
    }
  }
</script>

{#if visible}
  <div class="live-drawer">
    <div class="live-head">
      <span class="hint live-sub">{$t('live.title')}</span>
      <button class="btn btn-icon btn-sm live-copy" on:click={copyLive} title={$t('live.copy')} aria-label={$t('live.copy')}>
        <Copy size={14} />
      </button>
    </div>
    {#if modelLoading}
      <div class="live-status"><Loader2 class="spin" size={13} /> {$t('rightbar.loadingModel')}</div>
    {:else if processing}
      <div class="live-status">
        <Loader2 class="spin" size={13} />
        <span>{$t('live.processing', { seconds: processingElapsed })}</span>
        {#if processingSlow}<span class="live-slow">{$t('live.processingSlow')}</span>{/if}
      </div>
    {/if}
    {#if $liveLagKnown}
      <div class="live-status live-lag-strip" class:live-behind={lagging}>
        <Clock3 size={13} />
        <span>{$t('live.behind', { seconds: lagDisplay })}</span>
      </div>
    {/if}
    <div class="live-list" bind:this={listEl} on:scroll={onScroll} on:wheel={onWheel} on:pointerdown={onPointerDown}>
      {#each $liveTranscript as seg (`${seg.speaker}@${seg.start}@${seg.text}`)}
        <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'} line-settle" data-start={seg.start}>
          <span class="speaker">{speakerLabel(seg, $settings.me_name, $liveThemName)}:</span>
          <span class="text">{seg.text}</span>
        </div>
      {/each}
      {#each ['me', 'them'] as role}
        {#if $liveUnstable[role]?.text}
          <div class="line unstable {role}" aria-hidden="true">
            <span class="speaker">{speakerLabel({ speaker: role }, $settings.me_name, $liveThemName)}:</span>
            <span class="text">{$liveUnstable[role].text}</span>
          </div>
        {/if}
      {/each}
      {#if $liveTranscript.length === 0 && !$liveUnstable.me && !$liveUnstable.them && !modelLoading && !processing}
        <div class="hint live-empty">{$t('live.empty')}</div>
      {/if}
      {#if ordinaryQa && ($liveQuestionHistory.length || liveAsking || $liveQuestionError)}
        <div class="qa-thread">
          {#each $liveQuestionHistory as item}
            <div class="qa-exchange">
              <div class="qa-question">{$t('live.askYou')}: {item.question}</div>
              <div class="qa-answer panel" class:not-found={item.answer.not_found}>
                <div class="eyebrow accent qa-label"><MessageCircle size={13} />{$t('questions.answerLabel')}</div>
                <div class="qa-text">{item.answer.answer}</div>
                {#if item.answer.evidence?.length}
                  <div class="qa-evidence">
                    <div class="qa-evidence-title">{$t('questions.evidenceTitle')}</div>
                    {#each item.answer.evidence as source}
                      <button class="qa-source" on:click={() => focusEvidence(source.timestamp)} title={$t('common.openInTranscript')}>
                        <span class="qa-source-time"><Clock3 size={12} />{itemTimestamp(source)}</span>
                        <span class="qa-source-text">{#if source.speaker}<strong>{speakerLabel(source, $settings.me_name, $liveThemName)}:</strong>{/if} «{source.excerpt}»</span>
                      </button>
                    {/each}
                  </div>
                {/if}
                <div class="hint qa-model">{$t('questions.model', {
                  model: displayModel(item.answer.model_name, item.answer.model, $t, 'questions.notFound'),
                  parts: item.answer.parts,
                })}</div>
              </div>
            </div>
          {/each}
          {#if liveAsking}
            <div class="qa-exchange">
              <div class="qa-question">{$t('live.askYou')}: {lastSubmitted}</div>
              <div class="qa-answer panel" class:qa-streaming={!!$liveQuestionDraft}>
                {#if $liveQuestionDraft}
                  <!-- Streamed preview: deliberately not a live region, so a
                       screen reader is not flooded; the finished answer is
                       announced once by live_question_done. -->
                  <div class="qa-stream-head">
                    <div class="eyebrow accent qa-label"><MessageCircle size={13} />{$t('questions.answerLabel')}</div>
                    <span class="qa-writing">{$t('questions.writing')}</span>
                  </div>
                  <div class="qa-text" aria-busy="true">{$liveQuestionDraft}</div>
                {:else}
                  <div class="eyebrow accent qa-label">{$t('questions.searching')}</div>
                  <div class="typing"><span></span><span></span><span></span></div>
                {/if}
                {#if !$liveQuestionDraft && $liveQuestionProgress[1] > 0}<div class="hint qa-progress" role="progressbar" aria-label={$t('questions.searching')} aria-valuemin="0" aria-valuemax={$liveQuestionProgress[1]} aria-valuenow={Math.min($liveQuestionProgress[1], Math.max(0, $liveQuestionProgress[0]))}>{$t('questions.processed', { done: $liveQuestionProgress[0], total: $liveQuestionProgress[1] })}</div>{/if}
                <button class="btn btn-danger btn-sm" on:click={cancelLiveQuestion}><X size={13} />{$t('questions.cancel')}</button>
              </div>
            </div>
          {/if}
          {#if $liveQuestionError}
            <!-- The async failure has no other home: the drawer stays open
                 while the user watches the transcript, so the card sits in
                 the thread with the same Retry affordance as QuestionsView. -->
            <div class="qa-error notice danger">
              <div><strong>{$t('questions.failed')}</strong><span>{$msg($liveQuestionError)}</span></div>
              {#if lastSubmitted}<button class="btn btn-ghost btn-sm" on:click={retryLiveQuestion} disabled={liveAsking}>{$t('questions.retry')}</button>{/if}
            </div>
          {/if}
        </div>
      {/if}
    </div>
    {#if ordinaryQa}
    <footer class="qa-composer-wrap">
      <div class="qa-composer focus-halo">
        <textarea
          bind:value={qaText}
          on:keydown={qaKeydown}
          maxlength="2000"
          rows="1"
          placeholder={$t('live.askPlaceholder')}
          aria-label={$t('live.askPlaceholder')}
          disabled={liveAsking}
        ></textarea>
        <button class="btn btn-primary qa-send" on:click={submitLiveQuestion} disabled={liveAsking || !qaText.trim()} aria-label={$t('questions.send')}><ArrowUp size={16} /></button>
      </div>
    </footer>
    {/if}
  </div>
{/if}

<style>
  /* The drawer only renders while live transcription is active. It sits in the
     normal flex flow below the compact top controls and grows to fill the rest
     of the panel (flex:1) so it can never collapse to zero height. */
  .live-drawer {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    width: 100%;
    margin-top: 12px;
    display: flex; flex-direction: column;
    background: var(--bg-elev); border-top: 1px solid var(--border);
    box-shadow: 0 -10px 24px rgba(0,0,0,0.25);
    animation: slideUp 0.22s ease-out; z-index: 5;
  }
  .live-head { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-bottom: 1px solid var(--border); }
  .live-copy {
    margin-left: auto;
    color: var(--text-dim);
  }
  .live-copy:hover { background: var(--hover-strong); color: var(--text); }
  .live-copy:active { background: var(--hover-pressed); }
  /* The list owns the scroll: it fills the remaining drawer height and scrolls
     internally. Re-enable text selection (the parent .recorder disables it). */
  .live-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 10px 14px 14px;
    display: flex; flex-direction: column; gap: 7px;
    user-select: text;
    -webkit-user-select: text;
  }
  .line { display: flex; gap: 8px; font-size: var(--font-size-body); line-height: 1.45; }
  .speaker { font-weight: var(--font-weight-semibold); flex: 0 0 auto; }
  .text { color: var(--text); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .unknown .speaker { color: var(--text-dim); }
  .line.unstable { opacity: 0.55; font-style: italic; }
  .line.evidence-highlight { background: rgba(var(--accent-rgb), 0.16); border-radius: var(--radius-sm); }
  .qa-thread { margin-top: 14px; padding-top: 12px; border-top: 1px dashed var(--border); display: flex; flex-direction: column; gap: 12px; }
  .qa-exchange { display: flex; flex-direction: column; gap: 6px; }
  .qa-question { overflow-wrap: anywhere; align-self: flex-end; max-width: 88%; padding: 7px 10px; border-radius: var(--radius-md) var(--radius-md) 3px var(--radius-md); background: var(--accent); color: var(--on-accent); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .qa-answer { max-width: 92%; padding: 10px; border-radius: var(--radius-sm) 12px 12px 12px; }
  .qa-answer.not-found .qa-text { color: var(--text-dim); }
  .qa-label { display: inline-flex; align-items: center; gap: 5px; }
  .qa-text { margin-top: 6px; white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .qa-evidence { margin-top: 9px; padding-top: 8px; border-top: 1px solid var(--border); }
  .qa-evidence-title { margin-bottom: 5px; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .qa-source { width: 100%; margin-top: 4px; padding: 6px 8px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid transparent; border-radius: var(--radius-sm); background: var(--surface-subtle); color: var(--text); text-align: left; }
  .qa-source:hover { border-color: var(--accent-border-soft); background: rgba(var(--accent-rgb), 0.08); }
  .qa-source:active { background: rgba(var(--accent-rgb), 0.16); }
  .qa-source-time { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-ink); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .qa-source-text { min-width: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .qa-source-text strong { color: var(--text); }
  .qa-model { margin-top: 8px; }
  .qa-stream-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .qa-writing { color: var(--text-dim); font-size: var(--font-size-caption); animation: qa-writing 1.6s ease-in-out infinite; }
  .qa-streaming .btn { margin-top: 8px; }
  @keyframes qa-writing { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
  /* Same recipe as the Questions composer (variant A): the footer carries the
     top border and 12px side insets, the rounded field inside owns the
     focus-halo. A full-width borderless strip had its halo sliced by the
     drawer's overflow:hidden and lost its accent border to the shared
     .focus-halo:focus-within rule (equal specificity, later bundle order). */
  .qa-composer-wrap { flex: 0 0 auto; padding: 8px 12px 10px; border-top: 1px solid var(--border); }
  .qa-composer { display: flex; align-items: flex-end; gap: 8px; padding: 7px 7px 7px 11px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev-2); }
  .qa-composer textarea { min-height: 32px; max-height: 84px; flex: 1; resize: none; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .qa-send { width: 32px; height: 32px; flex: 0 0 32px; display: grid; place-items: center; }
  .qa-send:disabled { opacity: 0.42; cursor: default; }
  .qa-error { margin-top: 2px; padding: 10px 11px; display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: var(--font-size-control); flex-wrap: wrap; }
  .qa-error div { min-width: 0; flex: 1 1 180px; display: flex; flex-direction: column; gap: 2px; overflow-wrap: anywhere; }
  .qa-error button { padding: 7px 9px; }
  /* Status strip: model warmup and in-flight window processing. The live
     elapsed counter is what tells a user on a slow CPU the app is working,
     not hung. */
  .live-status {
    display: flex; align-items: center; gap: 7px; padding: 7px 14px;
    border-bottom: 1px solid var(--border); color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .live-status :global(.spin) { color: var(--accent-ink); }
  .live-slow { color: var(--danger-text); }
  /* The always-on lag reading is reference information: dim by default, tabular
     so the number does not jitter as it updates. */
  .live-lag-strip { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  /* ...until it is a real problem: the strip below the text is no longer live,
     so it is toned like capture warnings. */
  .live-behind { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  @keyframes slideUp { from { transform: translateY(100%); } to { transform: translateY(0); } }
  @media (prefers-reduced-motion: reduce) {
    .live-drawer { animation: none; }
    .qa-writing { animation: none; }
  }
  :global(.motion-off) .qa-writing { animation: none; }
</style>
