<script>
  import { afterUpdate } from 'svelte';
  import { ScrollText, Copy, Save } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { logsOpen } from '../lib/store.js';
  import { getSessionLog, copySessionLog, saveSessionLog, showToast } from '../lib/bridge.js';
  import Dialog from './Dialog.svelte';

  // Poll only while the window is open; the cursor is the backend's seq.
  const POLL_MS = 600;
  // Mirror of the backend's buffer cap so a long-open window cannot grow
  // without bound even if the viewer outlives several trims.
  const BUFFER_LIMIT = 5000;
  const FOLLOW_PX = 24;

  let entries = [];
  let total = 0;
  let trimmed = 0;
  let next = 0;
  let timer = null;
  let opening = false;
  let wasOpen = false;
  let listEl;
  // Auto-follow the newest line until the user scrolls up to read; scrolling
  // back to the bottom re-enables following (same recipe as LivePanel).
  let following = true;
  let lastPinned = -1;

  $: if ($logsOpen && !wasOpen) {
    wasOpen = true;
    openLog();
  }
  $: if (!$logsOpen && wasOpen) {
    wasOpen = false;
    stopPolling();
  }

  async function openLog() {
    opening = true;
    entries = [];
    total = 0;
    trimmed = 0;
    next = 0;
    lastPinned = -1;
    following = true;
    const res = await getSessionLog(0);
    opening = false;
    if (!res?.ok || !$logsOpen) return;
    applySnapshot(res);
    pollIfOpen();
  }

  function applySnapshot(res) {
    if (Array.isArray(res.entries) && res.entries.length) {
      entries = [...entries, ...res.entries].slice(-BUFFER_LIMIT);
    }
    total = Number.isInteger(res.total) ? res.total : entries.length;
    trimmed = Number.isInteger(res.trimmed) ? res.trimmed : 0;
    next = Number.isInteger(res.next) ? res.next : next;
  }

  function pollIfOpen() {
    if (timer || opening || !$logsOpen) return;
    timer = setInterval(pump, POLL_MS);
  }

  function stopPolling() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  async function pump() {
    const res = await getSessionLog(next);
    if (!res?.ok || !$logsOpen) return;
    applySnapshot(res);
  }

  function onScroll() {
    if (!listEl) return;
    const distance = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
    following = distance <= FOLLOW_PX;
    if (following) listEl.scrollTop = listEl.scrollHeight;
  }

  function onWheel(event) {
    // The scroll event arrives asynchronously while new lines land; wheel-up
    // is the synchronous "I want to read" signal (same as the live draft).
    if (event.deltaY < 0) following = false;
  }

  function onPointerDown(event) {
    if (event.pointerType === 'touch' || event.target === listEl) following = false;
  }

  afterUpdate(() => {
    if ($logsOpen && following && listEl && entries.length !== lastPinned) {
      lastPinned = entries.length;
      listEl.scrollTop = listEl.scrollHeight;
    }
  });

  function levelClass(level) {
    if (level === 'ERROR' || level === 'CRITICAL') return 'error';
    if (level === 'WARNING') return 'warn';
    return '';
  }

  function close() {
    logsOpen.set(false);
  }

  async function onCopy() {
    const res = await copySessionLog();
    if (res?.ok) showToast($t('logs.copied'), 'ok');
    else showToast($t('logs.copyFailed'), 'warn');
  }

  async function onSave() {
    const res = await saveSessionLog();
    if (!res || res.ok === false) {
      showToast($t('logs.saveFailed'), 'warn');
      return;
    }
    if (res.cancelled) return;
    showToast($t('logs.saved', { path: res.path || '' }), 'ok');
  }
</script>

{#if $logsOpen}
  <Dialog
    title={$t('logs.title')}
    onClose={close}
    zIndex={130}
    size="xl"
    closeAriaLabel={$t('logs.close')}
    backdropAriaLabel={$t('logs.close')}
  >
    <div class="meta">
      <span class="count">{$t('logs.count', { count: total })}</span>
      {#if trimmed > 0}
        <span class="trimmed">{$t('logs.trimmed', { count: trimmed })}</span>
      {/if}
    </div>
    <div
      class="stream"
      bind:this={listEl}
      on:scroll={onScroll}
      on:wheel={onWheel}
      on:pointerdown={onPointerDown}
      tabindex="0"
      aria-label={$t('logs.title')}
    >
      {#if entries.length === 0}
        <!-- Nothing logged yet: one quiet centered line instead of a lone
             sentence in the corner of a tall empty pane. -->
        <div class="empty">
          <ScrollText size={22} aria-hidden="true" />
          <p>{$t('logs.empty')}</p>
        </div>
      {:else}
        {#each entries as entry (entry.seq)}
          <div class="line {levelClass(entry.level)}">{entry.text}</div>
        {/each}
      {/if}
    </div>

    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={onCopy} disabled={entries.length === 0}>
        <Copy size={15} />{$t('logs.copy')}
      </button>
      <button class="btn btn-ghost" on:click={onSave} disabled={entries.length === 0}>
        <Save size={15} />{$t('logs.save')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .meta {
    display: flex;
    align-items: baseline;
    gap: 12px;
    padding: 10px 20px 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .trimmed { color: var(--warning-text); }
  .stream {
    flex: 1;
    min-height: 0;
    margin-top: 8px;
    padding: 10px 20px;
    overflow: auto;
    overscroll-behavior: contain;
    border-top: 1px solid var(--border);
    background: var(--surface-subtle);
    color: var(--text);
    font-family: var(--font-mono);
    font-size: var(--font-size-caption);
    line-height: 1.45;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .stream:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .line.warn { color: var(--warning-text); }
  .line.error { color: var(--danger-text); }
  .empty {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px;
    height: 100%; min-height: 120px; color: var(--text-dim); text-align: center;
  }
  .empty p { margin: 0; }
</style>
