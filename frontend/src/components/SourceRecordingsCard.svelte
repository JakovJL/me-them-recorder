<script>
  import Dropdown from './Dropdown.svelte';
  import {
    storage, transcriptDraft, transcriptQuality, recState, transcriptionState, batch,
    analysisState, questionState,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { formatBytes } from '../lib/format.js';

  // Source-audio housekeeping in Settings → General: how much the kept
  // recordings take, the warning threshold, and the scoped cleanup. The
  // sidebar only raises a notice once the limit is crossed.

  // Continuous hue interpolation for the gauge: VU green while comfortable,
  // warning amber as it fills, record red at and past the limit.
  const GAUGE_STOPS = [
    { at: 0.0, color: [87, 201, 141] },    // --vu-green
    { at: 0.7, color: [240, 181, 90] },    // warning amber
    { at: 1.0, color: [229, 83, 61] },     // --record-color
    { at: 1.3, color: [192, 57, 43] },     // deeper red past the limit
  ];
  const STORAGE_SEGMENTS = 10;
  const storageSegments = Array.from({ length: STORAGE_SEGMENTS });
  $: storageLit = Math.min(STORAGE_SEGMENTS, Math.max(0, Math.round($storage.ratio * STORAGE_SEGMENTS)));
  function ratioColor(ratio) {
    const clamped = Math.max(0, Math.min(1.3, ratio));
    for (let i = 1; i < GAUGE_STOPS.length; i++) {
      const prev = GAUGE_STOPS[i - 1];
      const curr = GAUGE_STOPS[i];
      if (clamped <= curr.at) {
        const span = curr.at - prev.at || 1;
        const k = (clamped - prev.at) / span;
        const r = Math.round(prev.color[0] + (curr.color[0] - prev.color[0]) * k);
        const g = Math.round(prev.color[1] + (curr.color[1] - prev.color[1]) * k);
        const b = Math.round(prev.color[2] + (curr.color[2] - prev.color[2]) * k);
        return `rgb(${r}, ${g}, ${b})`;
      }
    }
    const last = GAUGE_STOPS[GAUGE_STOPS.length - 1];
    return `rgb(${last.color[0]}, ${last.color[1]}, ${last.color[2]})`;
  }
  $: gaugeColor = ratioColor($storage.ratio);

  // Cleanup scope: how old a file must be before the sweep touches it. "all"
  // keeps the historic delete-everything behavior; the day-based options
  // delete only recordings older than the window.
  const CLEANUP_SCOPES = [
    { value: 'all', days: null },
    { value: '7d', days: 7 },
    { value: '30d', days: 30 },
    { value: '90d', days: 90 },
  ];
  let cleanupScope = 'all';
  $: cleanupDays = CLEANUP_SCOPES.find((s) => s.value === cleanupScope)?.days ?? null;
  $: cleanupOptions = CLEANUP_SCOPES.map((s) => ({
    value: s.value,
    label: s.days === null ? $t('sidebar.cleanupScopeAll') : $t('sidebar.cleanupScopeDays', { days: s.days }),
  }));
  // Mirrors the backend's configuration lock (capture, saving, a final
  // pass, a batch, a running summary or question); a draft keeps its
  // source for Retry.
  $: busy = ['recording', 'paused', 'saving', 'save_error'].includes($recState)
    || $transcriptionState === 'running'
    || $batch.state === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';
  $: cleanupDisabled = busy || $transcriptDraft || $storage.count === 0;

  async function clearWavs() {
    const current = $storage;
    const days = cleanupDays;
    const message = $t(
      days === null ? 'sidebar.confirmClear' : 'sidebar.confirmClearOlder',
      { count: current.count, bytes: formatBytes(current.bytes, $t, $locale), path: current.path, days },
    );
    const confirmed = await confirmDialog({
      title: $t('dialog.titleClearAudio'),
      message:
        $transcriptQuality === 'quick'
          ? message + '\n\n' + $t('sidebar.quickImproveLost')
          : message,
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('clear_recordings', days);
    if (result.storage) storage.set(result.storage);
    if (result.ok) {
      const skipped = Number(result.skipped) || 0;
      const protectedDrafts = Number(result.protected_drafts) || 0;
      let note = '';
      if (days !== null && skipped > 0) {
        note += ` ${$t('sidebar.clearedSkipped', { skipped })}`;
      }
      if (protectedDrafts > 0) {
        note += ` ${$t('sidebar.clearedProtectedDrafts', { count: protectedDrafts })}`;
      }
      showToast(
        $t('sidebar.clearedWav', { deleted: result.deleted, freed: formatBytes(result.freed_bytes, $t, $locale) }) + note,
        'ok',
      );
    } else {
      showToast($t('sidebar.clearFailed'), 'error');
    }
  }
</script>

<div class="preference-card panel storage" class:over={$storage.over_limit}>
  <div class="storage-head">
    <strong>{$t('sidebar.sourceRecordings')}</strong>
    <span class="storage-value">{formatBytes($storage.bytes, $t, $locale)}</span>
  </div>
  <div
    class="storage-track"
    role="progressbar"
    aria-label={$t('sidebar.storageAria')}
    aria-valuemin="0"
    aria-valuemax={$storage.limit_bytes}
    aria-valuenow={$storage.bytes}
  >
    {#each storageSegments as _, i}
      <span class="seg" class:on={i < storageLit} style={i < storageLit ? `background: ${gaugeColor}` : ''}></span>
    {/each}
  </div>
  <span class="hint storage-meta">{$t('sidebar.storageMeta', { count: $storage.count, limit: formatBytes($storage.limit_bytes, $t, $locale) })}</span>
  {#if $storage.over_limit}
    <p class="hint danger storage-warning" role="alert">{$t('sidebar.storageWarning', { path: $storage.path })}</p>
  {/if}
  <div class="cleanup-row">
    <div class="cleanup-scope">
      <Dropdown
        value={cleanupScope}
        options={cleanupOptions}
        ariaLabel={$t('sidebar.cleanupScopeAria')}
        on:change={(e) => (cleanupScope = e.detail)}
      />
    </div>
    <button class="btn btn-danger cleanup" type="button" on:click={clearWavs} disabled={cleanupDisabled}>{$t('sidebar.cleanupWav')}</button>
  </div>
</div>

<style>
  /* Same card recipe as the other Settings preference cards (their rules
     are scoped to SettingsDialog). */
  .storage { padding: 12px; display: flex; flex-direction: column; gap: 8px; }
  .storage-head strong { font-size: var(--font-size-body); }
  .storage-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
  .storage-value { color: var(--text-dim); font-size: var(--font-size-control); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage.over .storage-value { color: var(--danger-text); }
  .storage-track { height: 12px; display: flex; gap: 3px; padding: 2px; border-radius: var(--radius-sm); background: var(--bg-elev-2); }
  .storage-track .seg { flex: 1; border-radius: 2px; background: rgba(var(--track-rgb), 0.1); transition: background var(--dur-fast) ease; }
  .storage-meta { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .storage-warning { margin: 0; overflow-wrap: anywhere; }
  .cleanup-row { display: flex; align-items: center; gap: 8px; }
  .cleanup-scope { flex: 1; min-width: 0; }
  .cleanup-scope :global(.dropdown) { width: 100%; }
  .cleanup-scope :global(.trigger) { width: 100%; justify-content: space-between; }
  .cleanup { flex: 0 0 auto; }
</style>
