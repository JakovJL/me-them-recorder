<script>
  import { toasts } from '../lib/store.js';
</script>

<div class="toasts">
  {#each $toasts as t}
    <div class="toast {t.kind}">{t.message}</div>
  {/each}
</div>

<style>
  .toasts { position: fixed; bottom: 16px; right: 16px; display: flex; flex-direction: column; gap: 8px; z-index: 1000; }
  .toast { padding: 10px 14px; border-radius: 8px; background: var(--bg-elev-2); color: var(--text); box-shadow: var(--shadow); border: 1px solid var(--border); }
  .toast.error { border-color: #c0392b; }
  .toast.warn { border-color: #b8860b; }
  .toast.ok { border-color: #2e8b57; }
</style>
