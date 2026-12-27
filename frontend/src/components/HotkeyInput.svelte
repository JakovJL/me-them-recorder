<script>
  import { createEventDispatcher } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { hotkeyFromEvent, hotkeyParts, heldModifiers } from '../lib/hotkey.js';

  // Shortcut field: click it (or Enter/Space on it), then press the
  // combination. The value is the backend's ``ctrl+alt+r`` form, read from
  // the physical key (event.code), so a Russian or German layout records the
  // same key the Windows hotkey registers. Escape cancels, Backspace/Delete
  // clears (an empty shortcut is off), Tab leaves the field as usual.
  export let value = '';
  export let disabled = false;
  export let ariaLabel = '';

  const dispatch = createEventDispatcher();
  let recording = false;
  let held = '';
  let problem = '';

  $: parts = hotkeyParts(value);

  let fieldEl;

  function start() {
    if (disabled) return;
    // A click on the card's label activates the button without focusing it;
    // the key presses only reach a focused field.
    fieldEl?.focus();
    recording = true;
    held = '';
    problem = '';
  }

  function stop() {
    recording = false;
    held = '';
  }

  function commit(next) {
    stop();
    problem = '';
    if (next !== String(value || '')) dispatch('change', next);
  }

  function onKeydown(event) {
    if (!recording) return;
    if (event.key === 'Tab') { stop(); return; }
    // The modal stack and the app shell skip handled keys, so Escape here
    // cancels the capture instead of closing Settings.
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat) return;
    if (event.key === 'Escape') { stop(); problem = ''; return; }
    if (event.key === 'Backspace' || event.key === 'Delete') { commit(''); return; }
    const result = hotkeyFromEvent(event);
    if (result.pending) { held = heldModifiers(event); problem = ''; return; }
    if (result.error) { problem = result.error; held = ''; return; }
    commit(result.value);
  }

  function onKeyup(event) {
    if (recording) held = heldModifiers(event);
  }
</script>

<span class="hotkey-field">
  <button
    type="button"
    class="input hotkey-input"
    class:recording
    bind:this={fieldEl}
    {disabled}
    aria-label={ariaLabel}
    title={$t('hotkey.changeHint')}
    on:click={start}
    on:blur={stop}
    on:keydown={onKeydown}
    on:keyup={onKeyup}
  >
    {#if recording}
      <span class="prompt">{held ? `${held} + …` : $t('hotkey.press')}</span>
    {:else if parts.length}
      {#each parts as part, index (index)}
        {#if index > 0}<span class="plus" aria-hidden="true">+</span>{/if}<kbd>{part}</kbd>
      {/each}
    {:else}
      <span class="prompt">{$t('hotkey.none')}</span>
    {/if}
  </button>
  {#if problem}
    <span class="hint danger problem" role="alert">{$t(problem)}</span>
  {/if}
</span>

<style>
  .hotkey-field { display: inline-flex; flex-direction: column; align-items: flex-end; gap: 4px; flex: 0 0 auto; }
  .hotkey-input {
    display: inline-flex; align-items: center; justify-content: center; gap: 4px;
    width: 140px; min-height: 32px; padding: 4px 8px;
    cursor: pointer; text-align: center;
  }
  .hotkey-input.recording { border-color: var(--accent); }
  .hotkey-input:disabled { cursor: default; }
  kbd {
    display: inline-block; min-width: 20px; padding: 1px 6px;
    border: 1px solid var(--border); border-bottom-width: 2px; border-radius: 5px;
    background: var(--bg-elev-2); color: var(--text);
    font: inherit; font-size: var(--font-size-control); font-weight: 600; line-height: 18px;
  }
  .plus { color: var(--text-dim); font-size: var(--font-size-caption); }
  .prompt { color: var(--text-dim); font-size: var(--font-size-control); }
  .recording .prompt { color: var(--text); }
  .problem { max-width: 220px; text-align: right; }
</style>
