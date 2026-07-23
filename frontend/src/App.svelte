<script>
  import { onMount } from 'svelte';
  import { view } from './lib/store.js';
  import { init } from './lib/bridge.js';
  import TopBar from './components/TopBar.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import MeetingWorkspace from './components/MeetingWorkspace.svelte';
  import HistoryView from './components/HistoryView.svelte';
  import RightSidebar from './components/RightSidebar.svelte';
  import SettingsDialog from './components/SettingsDialog.svelte';
  import UpdateDialog from './components/UpdateDialog.svelte';

  onMount(() => init());
</script>

<div class="app">
  <TopBar />
  <div class="layout">
    <Sidebar />
    <main class="content">
      {#if $view === 'recorder'}
        <Recorder />
      {:else if $view === 'history'}
        <HistoryView />
      {:else}
        <MeetingWorkspace />
      {/if}
    </main>
    {#if $view !== 'history'}<RightSidebar />{/if}
  </div>
  <SettingsDialog />
  <UpdateDialog />
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
  .layout { flex: 1; display: flex; overflow: hidden; }
  .content { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
</style>
