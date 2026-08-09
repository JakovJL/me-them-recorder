<script>
  import { toasts } from '../lib/store.js';
  import { msg } from '../lib/i18n.svelte.js';

  function toastMessage(payload, translateMessage) {
    if (Array.isArray(payload)) {
      return payload.map((item) => translateMessage(item)).filter(Boolean).join('\n');
    }
    return translateMessage(payload);
  }
</script>

<div class="toasts">
  {#each $toasts as t}
    <div class="toast {t.kind}">{toastMessage(t.message, $msg)}</div>
  {/each}
</div>

<style>
  .toasts { position: fixed; bottom: 16px; right: 16px; display: flex; flex-direction: column; gap: 8px; z-index: 1000; }
  .toast { padding: 10px 14px; border-radius: var(--radius-sm); background: var(--bg-elev-2); color: var(--text); box-shadow: var(--shadow); border: 1px solid var(--border); }
  .toast.error { border-color: var(--danger-border); }
  .toast.warn { border-color: var(--pause-color); }
  .toast.ok { border-color: var(--vu-green); }
</style>
