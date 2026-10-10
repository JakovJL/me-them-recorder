<script>
  import { onMount } from 'svelte';
  import {
    view, recState, settingsOpen, localSetupDialog, guideState,
    messagesOpen, updateDialogOpen, exitConfirmOpen, fullscreen,
  } from './lib/store.js';
  import { confirmRequest } from './lib/confirm.js';
  import { hasOpenDialog } from './lib/focus-trap.js';
  import { spaceShortcutAllowed } from './lib/shortcuts.js';
  import { fullscreenShortcut } from './lib/fullscreen.js';
  import { init, setFullscreen } from './lib/bridge.js';
  import { start, stop } from './lib/recorder.js';
  import TopBar from './components/TopBar.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import MeetingWorkspace from './components/MeetingWorkspace.svelte';
  import HistoryView from './components/HistoryView.svelte';
  import RightSidebar from './components/RightSidebar.svelte';
  import SettingsDialog from './components/SettingsDialog.svelte';
  import UpdateDialog from './components/UpdateDialog.svelte';
  import LocalSetupDialog from './components/LocalSetupDialog.svelte';
  import MessagesDialog from './components/MessagesDialog.svelte';
  import FirstRunGuide from './components/FirstRunGuide.svelte';
  import ExitConfirmDialog from './components/ExitConfirmDialog.svelte';
  import ConfirmHost from './components/ConfirmHost.svelte';
  import Toasts from './components/Toasts.svelte';

  onMount(() => init());

  function onKeydown(event) {
    if (event.defaultPrevented) return;
    // Any open modal owns the keyboard: the focused control behind it would
    // otherwise receive Space and start/stop a recording the user cannot see.
    const modalOpen = $settingsOpen || $localSetupDialog.open || $guideState.open
      || $messagesOpen || $updateDialogOpen || $exitConfirmOpen
      || Boolean($confirmRequest) || hasOpenDialog();
    // F11 toggles the window; Escape leaves full screen only while no dialog
    // owns the key (an open dialog closes its topmost instance instead).
    const action = fullscreenShortcut(event, { fullscreen: $fullscreen, modalOpen });
    if (action === 'toggle') {
      event.preventDefault();
      setFullscreen(!$fullscreen);
      return;
    }
    if (action === 'exit') {
      event.preventDefault();
      setFullscreen(false);
      return;
    }
    if (event.code !== 'Space' || event.repeat) return;
    if (!spaceShortcutAllowed(event.target, modalOpen)) return;
    event.preventDefault();
    if ($recState === 'recording' || $recState === 'paused') stop('keyboard');
    else start('keyboard');
  }

  function onHotkeyStart() { start('hotkey'); }
  function onHotkeyStop() { stop('hotkey'); }
</script>

<svelte:window
  on:keydown={onKeydown}
  on:hotkey-start={onHotkeyStart}
  on:hotkey-stop={onHotkeyStop}
/>

<div class="app">
  <TopBar />
  <div class="layout">
    <Sidebar />
    <main class="content">
      {#key $view}
        <div class="view-fade mount-fade">
          {#if $view === 'recorder'}
            <Recorder />
          {:else if $view === 'history'}
            <HistoryView />
          {:else}
            <MeetingWorkspace />
          {/if}
        </div>
      {/key}
    </main>
    {#if $view !== 'history'}<RightSidebar />{/if}
  </div>
  <SettingsDialog />
  <UpdateDialog />
  <MessagesDialog />
  <LocalSetupDialog />
  <FirstRunGuide />
  <ExitConfirmDialog />
  <ConfirmHost />
  <Toasts />
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
  .layout { flex: 1; display: flex; overflow: hidden; }
  .content { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
  /* Layout role only; the quiet entrance comes from the shared .mount-fade
     utility in theme.css (killed by motion-off / prefers-reduced-motion). */
  .view-fade {
    flex: 1; min-width: 0; min-height: 0;
    display: flex; flex-direction: column;
  }
</style>
