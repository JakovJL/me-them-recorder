<script>
  import { call } from '../lib/bridge.js';

  function drag(e) {
    if (e.target.closest('.btns')) return;
    const w = window.pywebview && window.pywebview.window;
    if (w && w.start_drag) w.start_drag();
  }

  function minimize() {
    const w = window.pywebview && window.pywebview.window;
    if (w && w.minimize) w.minimize();
  }

  async function close() {
    try {
      await call('prepare_close');
    } catch (e) {
      // dev/browser: prepare_close may be absent; closing is still fine
    }
    const w = window.pywebview && window.pywebview.window;
    if (w && w.destroy) w.destroy();
    else window.close();
  }
</script>

<div class="titlebar" on:mousedown={drag}>
  <span class="title">Me/Them Recorder</span>
  <div class="btns">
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
    -webkit-app-region: drag;
  }
  .title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-dim);
  }
  .btns { display: flex; gap: 4px; -webkit-app-region: no-drag; }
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
