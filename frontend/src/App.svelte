<script>
  import { onMount } from 'svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Recorder from './components/Recorder.svelte';
  import Transcript from './components/Transcript.svelte';
  import Toasts from './components/Toasts.svelte';
  import { init } from './lib/bridge.js';

  onMount(() => init());
</script>

<div class="layout">
  <Sidebar />
  <main class="content">
    <Recorder />
    <Transcript />
  </main>
</div>
<Toasts />

<style>
  .layout {
    display: flex;
    height: 100vh;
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
</style>
