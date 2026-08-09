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
  export let open = false;
  export let stretch = false;
</script>

<div class="expandable" class:open class:stretch inert={!open}>
  <div class="clip">
    <slot />
  </div>
</div>

<style>
  .expandable {
    display: grid;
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
  @media (prefers-reduced-motion: reduce) {
    .expandable { transition: none; }
  }
</style>
