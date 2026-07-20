<script>
  import { call } from '../lib/bridge.js';
  import { settings } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import logoUrl from '../assets/logo.svg';

  // Window drag is handled natively by pywebview: the titlebar carries the
  // `.pywebview-drag-region` class and `easy_drag=False` makes only that
  // region draggable (see webview/js/events.py). Buttons stop propagation so
  // their clicks don't start a drag. Minimize/close go through the Python
  // bridge, because pywebview does not expose window control to JS.
  function minimize() {
    call('minimize_window');
  }

  function close() {
    call('close_window');
  }
</script>

<div class="titlebar pywebview-drag-region">
  <div class="identity">
    <img src={logoUrl} alt="" class="logo" />
    <span class="title">Me/Them Recorder</span>
    <span class="version">v{$settings.version}</span>
  </div>
  <div class="btns">
    <button class="tb" on:mousedown|stopPropagation on:click={minimize} title={$t('topbar.minimize')} aria-label={$t('topbar.minimize')}>–</button>
    <button class="tb close" on:mousedown|stopPropagation on:click={close} title={$t('topbar.close')} aria-label={$t('topbar.close')}>✕</button>
  </div>
</div>

<style>
  .titlebar {
    height: 34px;
    flex: 0 0 34px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 10px;
    background: var(--bg-elev);
    border-bottom: 1px solid var(--border);
    user-select: none;
  }
  .identity { display: flex; align-items: center; gap: 7px; min-width: 0; overflow: hidden; }
  .logo { width: 20px; height: 20px; border-radius: 5px; }
  .title {
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
    color: var(--text);
  }
  .version { color: var(--text-dim); font-size: var(--font-size-micro); }
  .btns { display: flex; gap: 4px; }
  .tb {
    width: 30px;
    height: 24px;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-subheading);
    line-height: 1;
    border-radius: 6px;
  }
  .tb:hover { background: var(--bg-elev-2); color: var(--text); }
  .tb.close:hover { background: #c0392b; color: #fff; }
</style>
