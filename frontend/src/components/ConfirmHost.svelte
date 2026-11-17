<script>
  import { confirmRequest, resolveConfirm } from '../lib/confirm.js';
  import ConfirmDialog from './ConfirmDialog.svelte';

  // Global host for programmatic confirmDialog() calls (model downloads, clear
  // audio, delete model, paid-model and data-training consents). Renders the
  // themed ConfirmDialog from the confirm store and settles its promise.
  $: request = $confirmRequest;

  function onConfirm(value) {
    const current = $confirmRequest;
    resolveConfirm(current?.prompt ? value : true);
  }

  function onCancel() {
    resolveConfirm(false);
  }

  function onExtra() {
    resolveConfirm('extra');
  }
</script>

<ConfirmDialog
  open={Boolean(request)}
  title={request?.title || ''}
  message={request?.message || ''}
  confirmLabel={request?.confirmLabel || ''}
  cancelLabel={request?.cancelLabel || ''}
  danger={Boolean(request?.danger)}
  extraLabel={request?.extraLabel || ''}
  onExtra={onExtra}
  prompt={Boolean(request?.prompt)}
  placeholder={request?.placeholder || ''}
  initialValue={request?.initialValue || ''}
  maxlength={request?.maxlength || 120}
  zIndex={request?.zIndex || 180}
  onConfirm={onConfirm}
  onCancel={onCancel}
/>
