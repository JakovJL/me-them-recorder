<script>
  import { onMount } from 'svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import Transcript from './components/Transcript.svelte';
  import Toasts from './components/Toasts.svelte';
  import TopBar from './components/TopBar.svelte';
  import { init } from './lib/bridge.js';

  let collapsed = false;

  onMount(() => init());
</script>

<div class="app">
  <TopBar />
  <div class="layout">
    <Sidebar collapsed={collapsed} />
    <main class="content">
      <button class="hamburger" on:click={() => (collapsed = !collapsed)} aria-label="Меню">☰</button>
      <Recorder />
      <Transcript />
    </main>
  </div>
</div>
<Toasts />

<style>
  .app {
    display: flex;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
  }
  .layout {
    flex: 1;
    display: flex;
    overflow: hidden;
  }
  .content {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 16px;
    padding: 24px;
    overflow-y: auto;
  }
  .hamburger {
    align-self: flex-start;
    background: var(--bg-elev-2);
    color: var(--text);
    padding: 6px 12px;
    font-size: 18px;
  }
</style>
