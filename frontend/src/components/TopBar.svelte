<script>
  import { call } from '../lib/bridge.js';
  import { settingsOpen, recState, settings, transcriptionState } from '../lib/store.js';
  import logoUrl from '../assets/logo.svg';

  $: locked = $recState === 'recording' || $recState === 'paused' || $transcriptionState === 'running';

  function openSettings() {
    if (locked) return;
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
  <div class="identity">
    <img src={logoUrl} alt="" class="logo" />
    <span class="title">Me/Them Recorder</span>
    <span class="version">v{$settings.version}</span>
  </div>
  <button class="settings-btn" on:mousedown|stopPropagation on:click={openSettings} disabled={locked} title={locked ? 'Недоступно во время записи или транскрипции' : ''}>Настройки</button>
  <div class="btns">
    <button class="tb" on:mousedown|stopPropagation on:click={minimize} title="Свернуть" aria-label="Свернуть">–</button>
    <button class="tb close" on:mousedown|stopPropagation on:click={close} title="Закрыть" aria-label="Закрыть">✕</button>
  </div>
</div>

<style>
  .titlebar {
    height: 34px;
    flex: 0 0 34px;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: center;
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
  .settings-btn {
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-body);
    padding: 4px 10px;
    border-radius: 6px;
  }
  .settings-btn:hover { background: var(--bg-elev-2); color: var(--text); }
  .settings-btn:disabled { opacity: 0.45; cursor: default; }
  .btns { display: flex; gap: 4px; justify-self: end; }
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
