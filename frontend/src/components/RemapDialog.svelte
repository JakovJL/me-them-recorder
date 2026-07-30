<script>
  import { transcript, settings, themName } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { call } from '../lib/bridge.js';
  import { t } from '../lib/i18n.svelte.js';

  export let open = false;
  let mapping = {};

  $: if (open && $transcript.length) {
    const speakers = [...new Set($transcript.map((s) => s.speaker).filter((s) => s && s !== 'unknown'))];
    mapping = Object.fromEntries(speakers.map((sp, i) => [sp, i === 0 ? 'me' : 'them']));
  }

  async function apply() {
    await call('remap_speakers', mapping);
    open = false;
  }
</script>

{#if open}
  <div class="overlay">
    <div class="dialog card">
      <h3>{$t('remap.title')}</h3>
      {#each Object.keys(mapping) as sp}
        <div class="row">
          <span>{sp}</span>
          <select bind:value={mapping[sp]}>
            <option value="me">{speakerLabel({ speaker: 'me' }, $settings.me_name, $themName)}</option>
            <option value="them">{speakerLabel({ speaker: 'them' }, $settings.me_name, $themName)}</option>
          </select>
        </div>
      {/each}
      <button class="primary" on:click={apply}>{$t('remap.apply')}</button>
    </div>
  </div>
{/if}

<style>
  .overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; }
  .dialog { padding: 20px; width: 320px; display: flex; flex-direction: column; gap: 10px; }
  .row { display: flex; justify-content: space-between; align-items: center; }
  .primary { background: var(--accent); color: #fff; padding: 8px; }
</style>
