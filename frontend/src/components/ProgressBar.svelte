<script>
  import { progressPercent } from '../lib/feedback.js';
  export let label;
  export let done = 0;
  export let total = 0;
  export let large = false;
  $: percent = progressPercent(done, total);
</script>

<div class="progress" class:progress-lg={large} class:progress-unknown={percent === null}
  role="progressbar" aria-label={label} aria-valuemin="0" aria-valuemax="100"
  aria-valuenow={percent === null ? undefined : Math.round(percent)}>
  <span class="progress-fill" style={`width: ${percent ?? 0}%`}></span>
</div>
