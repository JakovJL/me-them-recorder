<script>
  // Settings → Recording: where the readable meeting folders live (OUT-009)
  // and whether every new meeting gets one by itself.
  import { onMount } from 'svelte';
  import { meetingsFolder, settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { msg, nt, t } from '../lib/i18n.svelte.js';

  let busy = false;

  async function run(method, ...args) {
    if (busy) return null;
    busy = true;
    try {
      const reply = await call(method, ...args);
      if (!reply?.ok) {
        showToast(reply?.error, 'error');
      } else if ('path' in reply) {
        meetingsFolder.set(reply);
      }
      return reply;
    } catch (error) {
      showToast($t('error.unexpected', { message: error?.message || error }), 'error');
      return null;
    } finally {
      busy = false;
    }
  }

  onMount(() => { run('get_meetings_folder_state'); });

  $: state = $meetingsFolder;
  $: auto = state ? state.auto : $settings.meetings_folder_auto !== false;

  async function change() {
    const reply = await run('choose_meetings_folder');
    if (reply?.ok && !reply.cancelled) showToast($t('settings.meetingsFolderMoved'), 'ok');
  }
</script>

<div class="preference-card panel meetings-folder">
  <div class="copy">
    <strong>{$t('settings.meetingsFolder')}</strong>
    <span class="hint">{$t('settings.meetingsFolderDesc')}</span>
  </div>
  <div class="place">
    <span class="path" title={state?.path || ''}><bdi>{state?.path || ''}</bdi></span>
    <button class="btn btn-ghost" type="button" disabled={busy} on:click={() => run('open_meetings_folder')}>{$t('settings.meetingsFolderOpen')}</button>
    <button class="btn btn-ghost" type="button" disabled={busy} on:click={change}>{$t('settings.meetingsFolderChange')}</button>
  </div>
  <div class="auto">
    <div class="copy">
      <strong>{$t('settings.meetingsFolderAuto')}</strong>
      <span class="hint" id="settings-meetings-folder-auto">{$t('settings.meetingsFolderAutoDesc')}</span>
    </div>
    <label class="check-row checkbox compact">
      <input
        type="checkbox"
        class="switch"
        role="switch"
        aria-label={$t('settings.meetingsFolderAuto')}
        aria-describedby="settings-meetings-folder-auto"
        checked={auto}
        disabled={busy}
        on:change={(event) => run('set_meetings_folder_auto', event.currentTarget.checked)}
      />
    </label>
  </div>
  {#if state?.error}
    <p class="hint danger" role="alert">{$msg(state.error)}</p>
  {/if}
  {#if auto && state?.waiting}
    <p class="hint" role="status">{$t('settings.meetingsFolderWaiting', { count: state.waiting })}</p>
  {:else if auto && state?.older}
    <div class="older">
      <span class="hint">{$nt('settings.meetingsFolderOlder', state.older, { count: state.older })}</span>
      <button class="btn btn-link" type="button" disabled={busy} on:click={() => run('add_older_meetings_to_folder')}>{$t('settings.meetingsFolderAddOlder')}</button>
    </div>
  {/if}
</div>

<style>
  /* Same card recipe as the other Settings preference cards (their rules
     are scoped to SettingsDialog). */
  .meetings-folder { display: flex; flex-direction: column; gap: 12px; padding: 12px; }
  .copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .copy strong { font-size: var(--font-size-body); }
  .place { display: flex; align-items: center; gap: 8px; }
  .path {
    flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-control);
    /* A long path is cut at its start: the folder's own name is at the end. */
    direction: rtl; text-align: left;
  }
  .auto { display: flex; align-items: center; justify-content: space-between; gap: 20px; }
  .older { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
  p { margin: 0; }
</style>
