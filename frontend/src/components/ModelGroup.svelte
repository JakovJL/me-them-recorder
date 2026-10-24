<script>
  // One framed model table: the group is named by its job ("Live text",
  // "Most accurate"…), the engine and its conditions ride the muted hint, a
  // short tag says when the group works, and the readiness lamp plus at most
  // one reason line follow the same readiness the attention card derives.
  // Rows (ModelRow) are passed through the default slot.
  export let id = '';
  export let label = '';
  export let hint = '';
  export let when = '';
  export let ok = true;
  export let reason = '';
</script>

<div class="model-group panel" {id} role="table" aria-label={label}>
  <div class="group-head">
    <i class="lamp group-lamp" class:ok class:warn={!ok} aria-hidden="true"></i>
    <strong class="group-label">{label}</strong>
    {#if hint}<span class="hint group-hint">{hint}</span>{/if}
    {#if when}<span class="eyebrow group-when">{when}</span>{/if}
  </div>
  {#if !ok && reason}<span class="hint warn group-reason">{reason}</span>{/if}
  <div class="group-rows" role="rowgroup">
    <slot />
  </div>
</div>

<style>
  .model-group {
    display: flex; flex-direction: column;
    padding: 0; overflow: hidden;
    scroll-margin-top: 12px;
  }
  .group-head {
    display: flex; align-items: baseline; gap: 8px;
    padding: 9px 12px 8px;
    border-bottom: 1px solid var(--border);
  }
  .group-lamp { flex: none; align-self: center; }
  .group-label { flex: none; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .group-hint {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .group-when { margin-left: auto; flex: none; color: var(--accent-ink); }
  .group-reason { padding: 6px 12px 0; }
  .group-rows { display: flex; flex-direction: column; }
</style>
