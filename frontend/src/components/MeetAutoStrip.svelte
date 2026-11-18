<script>
  // Meet auto-record strip (MEET-002…004): a floating plaque over every view
  // for the first 30 seconds of an auto-started recording — the new-meeting
  // choice or "Don't record", with a bar that drains as the time runs out.
  // It never moves the screen under it, and shows nothing while the feature
  // is off or after the window has passed.
  import { onDestroy } from 'svelte';
  import { meetState } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import {
    meetCardView, stripCountdown, answerMeetPrompt, discardMeetRecording,
  } from '../lib/meet-auto.js';

  let busy = false;
  let deadline = null;
  let now = Date.now();
  let timer = null;

  // Prompt and discard live only during a claimed recording, so the recorder
  // state does not matter here; 'recording' keeps the idle line out.
  $: card = meetCardView($meetState, 'recording');
  $: active = card && (card.kind === 'prompt' || card.kind === 'discard');
  $: if (active && deadline === null) {
    deadline = Date.now() + Math.max(0, card.discardSeconds) * 1000;
    now = Date.now();
    startTimer();
  } else if (!active && deadline !== null) {
    deadline = null;
    stopTimer();
  }
  $: countdown = stripCountdown(deadline, now);
  $: visible = active && countdown.seconds > 0;
  $: title = card?.title || $t('meet.untitled');

  function startTimer() {
    stopTimer();
    timer = setInterval(() => {
      now = Date.now();
      if (deadline !== null && now >= deadline) stopTimer();
    }, 250);
  }

  function stopTimer() {
    if (timer) clearInterval(timer);
    timer = null;
  }

  onDestroy(stopTimer);

  async function act(task) {
    if (busy) return;
    busy = true;
    try {
      await task();
    } finally {
      busy = false;
    }
  }
</script>

{#if visible}
  <section class="meet-strip" aria-label={$t('meet.tray')}>
    <div class="strip-row">
      <span class="lamp" aria-hidden="true"></span>
      <p class="strip-text" role="status">
        {card.kind === 'prompt' ? $t('meet.cardNew', { title }) : $t('meet.cardRecording', { title })}
      </p>
      <span class="strip-time">{$t('meet.secondsLeft', { seconds: countdown.seconds })}</span>
    </div>
    <div class="strip-actions">
      {#if card.kind === 'prompt'}
        <button type="button" class="strip-btn primary" disabled={busy}
          on:click={() => act(() => answerMeetPrompt('always'))}>{$t('meet.answerAlways')}</button>
        <button type="button" class="strip-btn" disabled={busy}
          on:click={() => act(() => answerMeetPrompt('now'))}>{$t('meet.answerNow')}</button>
        <button type="button" class="strip-btn quiet" disabled={busy}
          on:click={() => act(() => answerMeetPrompt('never'))}>{$t('meet.answerNever')}</button>
      {:else}
        <button type="button" class="strip-btn" disabled={busy}
          on:click={() => act(discardMeetRecording)}>{$t('meet.discard')}</button>
      {/if}
    </div>
    <div class="strip-bar" aria-hidden="true">
      <span style={`transform: scaleX(${countdown.fraction})`}></span>
    </div>
  </section>
{/if}

<style>
  /* Anchored to App's zero-height host at the bottom of the content area:
     centered over the views, clear of the live ask bar, never in the flow. */
  .meet-strip {
    position: absolute;
    left: 50%;
    bottom: 76px;
    transform: translateX(-50%);
    z-index: 50;
    width: min(560px, calc(100% - 32px));
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 14px 0;
    overflow: hidden;
    border: 1px solid color-mix(in srgb, var(--text-dim) 30%, transparent);
    border-radius: var(--radius-md);
    background: var(--bg-elev-2);
    box-shadow: var(--shadow);
    color: var(--text);
    font-size: var(--font-size-control);
  }
  .strip-row {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  /* The recording lamp of the app's channel strips: steady, no pulse. */
  .lamp {
    flex: 0 0 auto;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--vu-red, #e5534b);
    box-shadow: 0 0 6px color-mix(in srgb, var(--vu-red, #e5534b) 70%, transparent);
  }
  .strip-text {
    flex: 1 1 auto;
    min-width: 0;
    margin: 0;
    font-weight: var(--font-weight-semibold);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .strip-time {
    flex: 0 0 auto;
    color: var(--text-dim);
    font-family: var(--font-mono);
    font-size: var(--font-size-caption);
    font-variant-numeric: tabular-nums;
  }
  .strip-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .strip-btn {
    padding: 6px 12px;
    border: 1px solid color-mix(in srgb, var(--text-dim) 40%, transparent);
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--text);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .strip-btn:hover:not(:disabled) { background: var(--hover-quiet); }
  .strip-btn:active:not(:disabled) { background: var(--hover-pressed); }
  .strip-btn.primary {
    border-color: rgba(var(--accent-rgb), 0.6);
    color: var(--accent-ink);
  }
  .strip-btn.quiet { color: var(--text-dim); }
  .strip-btn:disabled { opacity: 0.55; }
  .strip-bar {
    height: 3px;
    margin: 0 -14px;
    background: rgba(var(--track-rgb, 255, 255, 255), 0.08);
  }
  .strip-bar span {
    display: block;
    height: 100%;
    background: rgba(var(--accent-rgb), 0.85);
    transform-origin: left center;
    transition: transform 0.25s linear;
  }
  :global(.motion-off) .strip-bar span { transition: none; }
  @media (prefers-reduced-motion: reduce) {
    .strip-bar span { transition: none; }
  }
</style>
