<script>
  // Meet auto-record on the Recorder (MEET-002…004): the new-meeting choice,
  // the 30-second "Don't record", and a quiet line while watching. Shows
  // nothing while the feature is off (MEET-001).
  import { meetState, recState } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import { meetCardView, answerMeetPrompt, discardMeetRecording } from '../lib/meet-auto.js';

  let busy = false;

  $: view = meetCardView($meetState, $recState);
  $: title = view?.title || $t('meet.untitled');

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

{#if view?.kind === 'prompt'}
  <div class="meet-card" role="group" aria-label={$t('meet.tray')}>
    <span class="meet-text">{$t('meet.cardNew', { title })}</span>
    <div class="meet-actions">
      <button type="button" class="meet-btn primary" disabled={busy}
        on:click={() => act(() => answerMeetPrompt('always'))}>{$t('meet.answerAlways')}</button>
      <button type="button" class="meet-btn" disabled={busy}
        on:click={() => act(() => answerMeetPrompt('now'))}>{$t('meet.answerNow')}</button>
      <button type="button" class="meet-btn" disabled={busy}
        on:click={() => act(() => answerMeetPrompt('never'))}>{$t('meet.answerNever')}</button>
    </div>
  </div>
{:else if view?.kind === 'discard'}
  <div class="meet-card" role="group" aria-label={$t('meet.tray')}>
    <span class="meet-text">{$t('meet.cardRecording', { title })}</span>
    <div class="meet-actions">
      <button type="button" class="meet-btn" disabled={busy}
        on:click={() => act(discardMeetRecording)}>{$t('meet.discardCountdown', { seconds: view.discardSeconds })}</button>
    </div>
  </div>
{:else if view?.kind === 'status' && view.available}
  <p class="meet-status">{$t(view.paused ? 'meet.statusPaused' : 'meet.statusOn')}</p>
{/if}

<style>
  .meet-card {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 12px;
    width: min(480px, 86%);
    box-sizing: border-box;
    margin-inline: auto;
    padding: 9px 12px;
    border: 1px solid color-mix(in srgb, var(--text-dim) 28%, transparent);
    border-radius: var(--radius-md);
    background: var(--bg-elev-2);
    color: var(--text);
    font-size: var(--font-size-control);
  }
  .meet-text {
    flex: 1 1 180px;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .meet-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .meet-btn {
    padding: 6px 11px;
    border: 1px solid color-mix(in srgb, var(--text-dim) 40%, transparent);
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--text);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .meet-btn:hover:not(:disabled) { background: var(--hover-quiet); }
  .meet-btn:active:not(:disabled) { background: var(--hover-pressed); }
  .meet-btn.primary {
    border-color: rgba(var(--accent-rgb), 0.55);
    color: var(--accent-ink);
  }
  .meet-btn:disabled { opacity: 0.55; }
  .meet-status {
    margin: 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
    text-align: center;
  }
</style>
