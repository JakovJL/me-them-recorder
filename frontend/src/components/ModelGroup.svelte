<script>
  // One inventory group header: the group's name, its state dot (the same
  // readiness the attention card derives), and at most one reason line. Rows
  // are passed through the default slot so the group owns spacing only.
  export let label = '';
  export let hint = '';
  export let ok = true;
  export let reason = '';
</script>

<div class="model-group">
  <div class="group-head">
    <span class="eyebrow strong model-group-label">
      <i class="lamp group-lamp" class:ok class:warn={!ok}></i>
      {label}
    </span>
    {#if hint}<span class="hint group-hint">{hint}</span>{/if}
  </div>
  {#if !ok && reason}<span class="hint warn group-reason">{reason}</span>{/if}
  <slot />
</div>

<style>
  .model-group { display: flex; flex-direction: column; gap: 8px; }
  .group-head {
    display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap;
  }
  .model-group-label {
    display: inline-flex; align-items: center; gap: 7px;
  }
  .group-lamp { flex: 0 0 auto; }
  .group-hint {
    font-weight: var(--font-weight-medium); letter-spacing: 0;
    text-transform: none; color: var(--text-dim); opacity: 0.75;
  }
  .group-reason { margin: -4px 0 0; }
</style>
