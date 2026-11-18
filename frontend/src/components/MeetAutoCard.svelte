<script>
  // Meet auto-record on the idle Recorder: one quiet line with a lamp while
  // watching ("on" / "paused"). The choice and "Don't record" during a
  // recording live in the floating MeetAutoStrip, so the Recorder layout
  // never shifts. Nothing while the feature is off (MEET-001).
  import { meetState, recState } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import { meetCardView } from '../lib/meet-auto.js';

  $: view = meetCardView($meetState, $recState);
</script>

{#if view?.kind === 'status' && view.available}
  <p class="meet-status" class:paused={view.paused}>
    <span class="lamp" aria-hidden="true"></span>
    {$t(view.paused ? 'meet.statusPaused' : 'meet.statusOn')}
  </p>
{/if}

<style>
  .meet-status {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .lamp {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--vu-green, #4caf50);
    box-shadow: 0 0 5px color-mix(in srgb, var(--vu-green, #4caf50) 60%, transparent);
  }
  .paused .lamp {
    background: var(--vu-amber, #d4a72c);
    box-shadow: none;
  }
</style>
