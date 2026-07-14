<script>
  import { call } from '../lib/bridge.js';
  import { settingsOpen } from '../lib/store.js';

  function openSettings() {
    settingsOpen.set(true);
  }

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
  <span class="title">Me/Them Recorder</span>
  <button class="settings-btn" on:click={openSettings}>Настройки</button>
  <div class="btns" on:mousedown|stopPropagation>
    <button class="tb" on:click={minimize} title="Свернуть" aria-label="Свернуть">–</button>
    <button class="tb close" on:click={close} title="Закрыть" aria-label="Закрыть">✕</button>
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
  .title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-dim);
  }
  .settings-btn {
    background: transparent;
    color: var(--text-dim);
    font-size: 13px;
    padding: 4px 10px;
    border-radius: 6px;
  }
  .settings-btn:hover { background: var(--bg-elev-2); color: var(--text); }
  .btns { display: flex; gap: 4px; }
  .tb {
    width: 30px;
    height: 24px;
    background: transparent;
    color: var(--text-dim);
    font-size: 15px;
    line-height: 1;
    border-radius: 6px;
  }
  .tb:hover { background: var(--bg-elev-2); color: var(--text); }
  .tb.close:hover { background: #c0392b; color: #fff; }
</style>
