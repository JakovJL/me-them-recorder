<script>
  import { afterUpdate } from 'svelte';
  import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from 'lucide-svelte';
  import { toasts } from '../lib/store.js';
  import { msg, msgNow, t } from '../lib/i18n.svelte.js';
  import { connectAnnouncements, feedbackText, toastLifetime } from '../lib/feedback.js';
  import { restoreFocus, subscribeModal, tabbableControls } from '../lib/focus-trap.js';

  let stack;
  let polite;
  let urgent;
  let returnFocus;
  let modal;
  const icons = { error: AlertCircle, warn: AlertTriangle, ok: CheckCircle2, info: Info };
  const supportsPopover = typeof HTMLElement !== 'undefined' && typeof HTMLElement.prototype.showPopover === 'function';

  function showStack() {
    if (!stack?.showPopover) return;
    if ($toasts.length && !stack.matches(':popover-open')) stack.showPopover();
    else if (!$toasts.length && stack.matches(':popover-open')) stack.hidePopover();
  }
  afterUpdate(showStack);

  function feedbackHost(node) {
    const delivery = connectAnnouncements(polite, urgent, msgNow);
    const unsubscribe = subscribeModal((active) => {
      modal = active;
      delivery.clear(); // Moving a dialog must not replay an old announcement.
      (active || node.ownerDocument.body).append(node);
      showStack();
    });
    return { destroy() { unsubscribe(); delivery.destroy(); node.remove(); } };
  }

  function rememberFocus(event) {
    if (event.relatedTarget && !stack.contains(event.relatedTarget)) returnFocus = event.relatedTarget;
  }

  function dismiss(id) {
    const toast = [...stack.querySelectorAll('[data-toast]')].find((node) => node.dataset.toast === String(id));
    if (toast?.contains(document.activeElement)) {
      const next = [...stack.querySelectorAll('button')].find((button) => !toast.contains(button));
      if (!restoreFocus(next) && !restoreFocus(returnFocus)) {
        restoreFocus(tabbableControls(modal || document.querySelector('main')).find((node) => !stack.contains(node)) || modal);
      }
    }
    toasts.update((items) => items.filter((item) => item.id !== id));
  }
</script>

<div class="feedback-host" use:feedbackHost>
  <div class="sr-only" role="status" aria-atomic="true" bind:this={polite}></div>
  <div class="sr-only" role="alert" aria-atomic="true" bind:this={urgent}></div>
  <div class="toasts" popover={supportsPopover ? 'manual' : undefined} bind:this={stack} on:focusin={rememberFocus}>
    {#each $toasts as toast (toast.id)}
      <div class="toast {toast.kind}" data-toast={toast.id} use:toastLifetime={() => dismiss(toast.id)}>
        <span class="severity" aria-hidden="true"><svelte:component this={icons[toast.kind] || Info} size={18} /></span>
        <div class="toast-copy">
          <strong>{$t(`feedback.${icons[toast.kind] ? toast.kind : 'info'}`)}</strong>
          <div>{feedbackText(toast.message, $msg)}</div>
        </div>
        <button type="button" class="btn btn-icon btn-ghost dismiss" on:click={() => dismiss(toast.id)} aria-label={$t('feedback.dismiss')} title={$t('feedback.dismiss')}><X size={16} /></button>
      </div>
    {/each}
  </div>
</div>

<style>
  .feedback-host { display: contents; }
  .toasts { position: fixed; inset: auto 12px 12px auto; margin: 0; width: min(420px, calc(100vw - 24px)); max-height: calc(100dvh - 58px); padding: 4px; box-sizing: border-box; overflow-y: auto; overscroll-behavior: contain; border: 0; background: transparent; color: var(--text); z-index: 1000; }
  .toasts:popover-open { display: flex; flex-direction: column; gap: 8px; }
  .toasts:not([popover]) { display: flex; flex-direction: column; gap: 8px; }
  .toasts:empty { display: none; }
  .toast { display: flex; align-items: flex-start; gap: 10px; padding: 12px; border-radius: var(--radius-md); background: var(--bg-elev-2); border: 1px solid var(--border); box-shadow: var(--shadow); animation: toast-in 0.16s ease-out; }
  .toast-copy { flex: 1; min-width: 0; font-size: var(--font-size-control); line-height: var(--line-height-body); overflow-wrap: anywhere; user-select: text; }
  .toast-copy > div { white-space: pre-wrap; }
  .toast-copy strong { display: block; margin-bottom: 3px; font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); color: var(--text-dim); }
  .severity { display: flex; flex: 0 0 auto; margin-top: 2px; color: var(--accent-ink); }
  .toast.error .severity { color: var(--danger-text); }
  .toast.warn .severity { color: var(--warning-text); }
  .toast.ok .severity { color: var(--success-text); }
  .toast.error { border-color: var(--danger-border); }
  .dismiss { flex: 0 0 28px; width: 28px; height: 28px; margin: -3px -3px 0 0; }
  @keyframes toast-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
  @media (prefers-reduced-motion: reduce) { .toast { animation: none; } }
</style>
