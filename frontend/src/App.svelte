<script>
  import { onMount } from 'svelte';
  import { view } from './lib/store.js';
  import { init } from './lib/bridge.js';
  import TopBar from './components/TopBar.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import Transcript from './components/Transcript.svelte';
  import RightSidebar from './components/RightSidebar.svelte';
  import SettingsDialog from './components/SettingsDialog.svelte';

  onMount(() => init());
</script>

<div class="app">
  <TopBar />
  <div class="layout">
    <Sidebar />
    <main class="content">
      {#if $view === 'recorder'}
        <Recorder />
      {:else}
        <Transcript />
      {/if}
    </main>
    <RightSidebar />
  </div>
  <SettingsDialog />
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
  .layout { flex: 1; display: flex; overflow: hidden; }
  .content { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
</style>
