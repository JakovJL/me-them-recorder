<script>
  // A meeting's picture in a history row: a small record whose two rings
  // show who spoke when (the user outside, them inside). The default slot is
  // the centre label — the row puts the meeting's glyph there.
  import { meetingDiscGeometry } from '../lib/meeting-print.js';

  export let print = null;
  export let size = 40;
  export let plain = false;

  $: geometry = meetingDiscGeometry(print, size);
  const STRENGTHS = [1, 2, 3];
</script>

<span class="meeting-disc" class:plain style={`width:${size}px;height:${size}px`}>
  <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} aria-hidden="true">
    <circle class="plate" cx={geometry.center} cy={geometry.center} r={geometry.plate} />
    <circle class="groove" cx={geometry.center} cy={geometry.center} r={geometry.outer.radius} />
    {#if geometry.inner}
      <circle class="groove" cx={geometry.center} cy={geometry.center} r={geometry.inner.radius} />
    {/if}
    {#each STRENGTHS as strength}
      {#if geometry.outer.paths[strength]}
        <path class={`ring me s${strength}`} d={geometry.outer.paths[strength]} stroke-width={geometry.width} />
      {/if}
      {#if geometry.inner && geometry.inner.paths[strength]}
        <path class={`ring them s${strength}`} d={geometry.inner.paths[strength]} stroke-width={geometry.width} />
      {/if}
    {/each}
    <circle class="hub" cx={geometry.center} cy={geometry.center} r={geometry.hub} />
  </svg>
  <span class="label"><slot /></span>
</span>

<style>
  .meeting-disc {
    position: relative;
    display: inline-grid;
    place-items: center;
    flex: none;
  }
  svg { display: block; }
  .plate { fill: var(--bg-elev-2); stroke: var(--border); stroke-width: 1; }
  .groove { fill: none; stroke: rgba(var(--track-rgb), 0.09); stroke-width: 1; }
  .hub { fill: var(--bg); stroke: var(--border); stroke-width: 1; }
  .ring { fill: none; stroke-linecap: butt; }
  .ring.me { stroke: var(--me-color); }
  .ring.them { stroke: var(--them-color); }
  .ring.s1 { opacity: 0.38; }
  .ring.s2 { opacity: 0.68; }
  .ring.s3 { opacity: 1; }
  .label {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--accent-ink);
  }
  .plain .label { color: var(--text-dim); }
</style>
