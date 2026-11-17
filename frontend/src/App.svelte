<script>
  import { onMount } from 'svelte';
  import {
    view, recState, settingsOpen, localSetupDialog, guideState,
    messagesOpen, updateDialogOpen, exitConfirmOpen, fullscreen, logsOpen,
  } from './lib/store.js';
  import { confirmRequest } from './lib/confirm.js';
  import { hasOpenDialog } from './lib/focus-trap.js';
  import { spaceShortcutAllowed } from './lib/shortcuts.js';
  import { fullscreenShortcut } from './lib/fullscreen.js';
  import { init, setFullscreen } from './lib/bridge.js';
  import { startMeetingContextSync } from './lib/meeting-context.js';
  import { startRecordingContextSync } from './lib/recording-context.js';
  import { start, stop } from './lib/recorder.js';
  import { onMeetStart, onMeetStop } from './lib/meet-auto.js';
  import MeetAutoStrip from './components/MeetAutoStrip.svelte';
  import { ghostState } from './lib/ghost.js';
  import GhostPanel from './components/GhostPanel.svelte';
  import RecordingSaveStatus from './components/RecordingSaveStatus.svelte';
  import InterviewSetup from './components/InterviewSetup.svelte';
  import { t } from './lib/i18n.svelte.js';
  import TopBar from './components/TopBar.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import MeetingWorkspace from './components/MeetingWorkspace.svelte';
  import HistoryView from './components/HistoryView.svelte';
  import RecoveryBanner from './components/RecoveryBanner.svelte';
  import SettingsDialog from './components/SettingsDialog.svelte';
  import UpdateDialog from './components/UpdateDialog.svelte';
  import LocalSetupDialog from './components/LocalSetupDialog.svelte';
  import MessagesDialog from './components/MessagesDialog.svelte';
  import LogsDialog from './components/LogsDialog.svelte';
  import FirstRunGuide from './components/FirstRunGuide.svelte';
  import ExitConfirmDialog from './components/ExitConfirmDialog.svelte';
  import ConfirmHost from './components/ConfirmHost.svelte';
  import Toasts from './components/Toasts.svelte';

  onMount(() => {
    startMeetingContextSync();
    startRecordingContextSync();
    init();
  });

  function onKeydown(event) {
    if (event.defaultPrevented) return;
    if ($ghostState.enabled) return;
    // Any open modal owns the keyboard: the focused control behind it would
    // otherwise receive Space and start/stop a recording the user cannot see.
    const modalOpen = $settingsOpen || $localSetupDialog.open || $guideState.open
      || $messagesOpen || $logsOpen || $updateDialogOpen || $exitConfirmOpen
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
    if ($view !== 'recorder' || event.code !== 'Space' || event.repeat || event.isComposing) return;
    if (!spaceShortcutAllowed(event.target, modalOpen)) return;
    event.preventDefault();
    if ($recState === 'recording' || $recState === 'paused') stop('keyboard');
    else start('keyboard');
  }

  function onHotkeyStart() { start('hotkey'); }
  function onHotkeyStop() { stop('hotkey'); }

  let mainEl = null;
  // Skip-to-content: a button (not an anchor) so the handler never touches
  // location.hash, which carries the boot theme/locale fragment.
  function skipToMain() {
    mainEl?.focus();
  }
</script>

<svelte:window
  on:keydown={onKeydown}
  on:hotkey-start={onHotkeyStart}
  on:hotkey-stop={onHotkeyStop}
  on:meet-start={onMeetStart}
  on:meet-stop={onMeetStop}
/>

<div class="app">
  {#if !$ghostState.enabled}
    <button class="skip-link" type="button" on:click={skipToMain}>{$t('a11y.skipToMain')}</button>
  {/if}
  {#if $ghostState.enabled}
    <GhostPanel />
  {:else}
  <TopBar />
  <RecordingSaveStatus />
  <div class="layout">
    <Sidebar />
    <main class="content" bind:this={mainEl} tabindex="-1">
      <RecoveryBanner />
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
      <!-- Meet auto-record strip: floats over every view, centered on the
           content area, without taking layout space (zero-height host). -->
      <div class="meet-strip-host"><MeetAutoStrip /></div>
    </main>
  </div>
  {/if}
  <InterviewSetup dialogOnly />
  <SettingsDialog />
  <UpdateDialog />
  <MessagesDialog />
  <LogsDialog />
  <LocalSetupDialog />
  <FirstRunGuide />
  <ExitConfirmDialog />
  <ConfirmHost />
  <Toasts />
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100vh; overflow: hidden; background: var(--bg); }
  /* First tab stop: parked off-screen until focused, then a real pill over
     the top bar. A transform (not display:none) keeps it keyboard-reachable. */
  .skip-link {
    position: absolute; top: 8px; left: 10px; z-index: 60;
    padding: 8px 14px;
    border: 1px solid var(--accent-border-mid);
    border-radius: var(--radius-md);
    background: var(--bg-elev);
    color: var(--text);
    font-size: var(--font-size-control);
    transform: translateY(-300%);
    transition: transform var(--dur-fast) ease;
  }
  .skip-link:focus { transform: none; outline: none; box-shadow: 0 0 0 2px var(--accent); }
  .layout { flex: 1; display: flex; overflow: hidden; }
  .content { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
  .meet-strip-host { position: relative; flex: none; height: 0; }
  .content:focus { outline: none; }
  /* Layout role only; the quiet entrance comes from the shared .mount-fade
     utility in theme.css (killed by motion-off / prefers-reduced-motion). */
  .view-fade {
    flex: 1; min-width: 0; min-height: 0;
    display: flex; flex-direction: column;
  }
</style>
