<script>
  // Collapsible block animated with the grid-rows technique: the wrapper
  // transitions grid-template-rows 0fr -> 1fr (smooth height) while fading
  // opacity in parallel, and the inner clip hides overflow so the collapsed
  // track stays at exactly zero. While closed the wrapper is inert, so its
  // controls are unreachable by tab or screen readers. The whole transition
  // is disabled under prefers-reduced-motion.
  //
  // `stretch` makes the wrapper fill the parent's height while open
  // (height: 100% against a definite-height parent) — used by full-height
  // states like the Questions welcome that center their content vertically.
  // The wrapper is still collapsed to zero when closed, so it never squeezes
  // sibling content.
  //
  // Once the expand transition settles, the clip stops hiding overflow: an
  // open Dropdown's absolutely-positioned option list must be able to escape
  // the panel instead of being sliced at its bottom edge (the Cerebras
  // reasoning dropdown hid its third option exactly there). Collapsing
  // re-arms the clip immediately. Panels that mount already open never run
  // the transition at all, so they settle on mount; under reduced motion no
  // transitionend fires, so a zero transition duration settles too.
  import { onMount } from 'svelte';
  export let open = false;
  export let stretch = false;

  let settled = false;
  let wrapper;
  $: if (!open) settled = false;
  $: if (open && wrapper && transitionsOff(wrapper)) settled = true;
  onMount(() => {
    // A panel mounted already open never runs its expand transition (the
    // class is present at insertion, so no transitionstart/end fires) —
    // there is nothing to wait for, so settle right away. Reachable after a
    // view remount (e.g. the Recorder import card driven by module stores).
    if (open) settled = true;
  });
  // Real browsers always report a used duration ('0s, 0s' when none,
  // '0.22s, 0.22s' for our two properties); an empty string means the
  // environment computes no transitions at all (test DOM) — both count as
  // "no expand animation", so the settled state applies synchronously.
  function transitionsOff(el) {
    const d = getComputedStyle(el).transitionDuration;
    return !d || d.split(',').every((v) => parseFloat(v) === 0);
  }
  function settle(event) {
    // Only the wrapper's own expand may settle the clip. The collapse ends
    // with the same property name — settling there would leave overflow
    // visible on a closed (0fr) panel and bleed its content.
    if (
      open
      && event.target === event.currentTarget
      && event.propertyName === 'grid-template-rows'
    ) {
      settled = true;
    }
  }
</script>

<div
  class="expandable"
  bind:this={wrapper}
  class:open
  class:stretch
  class:settled
  inert={!open}
  on:transitionend={settle}
>
  <div class="clip">
    <slot />
  </div>
</div>

<style>
  .expandable {
    display: grid;
    /* Explicit constrained column: with the implicit `auto` track, a wide
       min-content child (the long unbreakable path in the manual-JSON <pre>)
       inflates the track past the container — the panel bleeds out and its
       own overflow-x never engages. minmax(0, 1fr) caps the track at the
       available width so any inner scroller works. */
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 0fr;
    opacity: 0;
    transition: grid-template-rows 0.22s ease, opacity 0.22s ease;
  }
  .expandable.open {
    grid-template-rows: 1fr;
    opacity: 1;
  }
  .expandable.stretch.open {
    height: 100%;
    min-height: 0;
  }
  .clip {
    min-height: 0;
    overflow: hidden;
  }
  .expandable.settled .clip {
    overflow: visible;
  }
  @media (prefers-reduced-motion: reduce) {
    .expandable { transition: none; }
  }
</style>
