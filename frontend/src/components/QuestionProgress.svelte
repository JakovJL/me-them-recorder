<script>
  import { onMount } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import ProgressBar from './ProgressBar.svelte';

  export let progress = [0, 0];
  export let onCancel;

  const papers = [{ x: 34, y: 27, width: 184 }, { x: 54, y: 78, width: 164 }, { x: 34, y: 129, width: 184 }];
  const channels = [
    'M218 44 C270 44, 269 67, 347 67',
    'M218 95 C267 95, 278 96, 347 96',
    'M218 146 C270 146, 269 125, 347 125',
  ];
  const reply = 'M363 37H508Q524 37 524 53V132Q524 148 508 148H391L369 166V148H363Q347 148 347 132V53Q347 37 363 37Z';
  const clip = `question-lens-${Math.random().toString(36).slice(2)}`;
  let scene;
  let paused = false;
  $: total = Math.max(0, Number(progress[1]) || 0);
  $: done = Math.min(total, Math.max(0, Number(progress[0]) || 0));

  onMount(() => {
    let visible = true;
    let destroyed = false;
    const pause = () => { if (!destroyed) paused = !visible || document.visibilityState === 'hidden'; };
    const observer = window.IntersectionObserver ? new window.IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      pause();
    }) : null;
    observer?.observe(scene);
    document.addEventListener('visibilitychange', pause);
    pause();
    return () => {
      destroyed = true;
      observer?.disconnect();
      document.removeEventListener('visibilitychange', pause);
    };
  });
</script>

<div class="question-progress-scene" class:paused>
  <div class="eyebrow accent search-label">{$t('questions.searching')}</div>
  <div class="qa-scene" bind:this={scene} aria-hidden="true">
    <div class="desk-light"></div>
    <svg class="search-table" viewBox="0 0 560 194" focusable="false">
      <defs><clipPath id={clip}><circle r="23" /></clipPath></defs>
      <path class="registration" d="M18 39V25H32 M529 25H542V39 M18 151V165H32 M529 165H542V151" />
      <g class="channels" fill="none" stroke-linecap="round">
        {#each channels as path, i}
          <path class="channel" d={path} />
          <path class="channel-signal" d={path} pathLength="100" style={`--delay: ${i * 0.7}s`} />
        {/each}
      </g>
      {#each papers as paper, i}
        <g class="source-paper" style={`--delay: ${i * 120}ms; --read-delay: ${i * -2.2}s`}>
          <rect class="paper-face" x={paper.x} y={paper.y} width={paper.width} height="34" rx="6" />
          <path class="paper-mark" d={`M${paper.x + 13} ${paper.y + 12}h${i === 1 ? 54 : 71}`} />
          <path class="paper-text" d={`M${paper.x + 13} ${paper.y + 22}h${paper.width - 52}`} />
          <circle class="paper-pin" cx={paper.x + paper.width - 14} cy={paper.y + 12} r="2" />
        </g>
      {/each}
      <g class="reply">
        <path class="reply-shadow" d={reply} />
        <path class="reply-face" d={reply} />
        <path class="reply-outline" d={reply} pathLength="1" />
        <path class="reply-heading" d="M372 58h57" />
        {#each [128, 104, 119, 68] as width, i}
          <rect class="reply-track" x="372" y={74 + i * 17} {width} height="3" rx="1.5" />
          <rect class="reply-ink" x="372" y={74 + i * 17} {width} height="3" rx="1.5" style={`--delay: ${i * 210}ms`} />
        {/each}
      </g>
      <g class="search-lens">
        <circle class="lens-halo" r="33" />
        <circle class="lens-glass" r="27" />
        <g clip-path={`url(#${clip})`}>
          <g class="lens-ink">
            <path class="lens-line strong" d="M-17 -12H11 M-17 4H17" />
            <path class="lens-line" d="M-17 -4H17 M-17 12H5" />
          </g>
        </g>
        <circle class="lens-rim" r="27" />
        <path class="lens-glint" d="M-19 -8A21 21 0 0 1 -8 -19" />
        <path class="lens-handle" d="M19 19L36 36" />
      </g>
    </svg>
  </div>
  <footer class="search-foot">
    <div class="search-meter">
      {#if total > 1}<div class="parts">{$t('questions.processed', { done, total })}</div>{/if}
      <ProgressBar label={$t('questions.searching')} {done} total={total > 1 ? total : 0} />
    </div>
    <button type="button" class="btn btn-ghost cancel-question" on:click={onCancel}>{$t('questions.cancel')}</button>
  </footer>
</div>

<style>
  .question-progress-scene { position: relative; isolation: isolate; min-width: 0; padding: 2px 2px 0; }
  .search-label { min-height: 2.8em; line-height: 1.4; overflow-wrap: anywhere; }
  .qa-scene { position: relative; margin: -3px -8px 2px; }
  .desk-light { position: absolute; inset: 0 0 0 8%; background: radial-gradient(ellipse at 65% 55%, rgba(var(--accent-rgb), 0.14), transparent 66%); pointer-events: none; }
  .search-table { display: block; width: 100%; height: auto; max-height: 194px; overflow: visible; }
  .registration { fill: none; stroke: var(--text-dim); stroke-width: 1; opacity: 0.18; }
  .channels { animation: channel-arrive 1300ms ease 400ms backwards; }
  .channel { stroke: var(--accent-ink); stroke-width: 1; opacity: 0.25; }
  .channel-signal { stroke: var(--accent-ink); stroke-width: 2.4; stroke-dasharray: 18 82; opacity: 0.9; filter: drop-shadow(0 0 3px rgba(var(--accent-rgb), 0.5)); animation: signal-travel 2.8s linear infinite; animation-delay: calc(1.2s + var(--delay)); }
  .source-paper { transform-origin: 218px 96px; animation: source-arrive 760ms cubic-bezier(0.22, 1, 0.36, 1) backwards; animation-delay: var(--delay); }
  .paper-face { fill: var(--bg-elev-2); stroke: var(--accent-border-mid); stroke-width: 1; }
  .paper-mark, .paper-text { fill: none; stroke-linecap: round; stroke-width: 3; }
  .paper-mark { stroke: var(--accent-ink); opacity: 0.45; animation: paper-read 6.6s ease-in-out infinite; animation-delay: var(--read-delay); }
  .paper-text { stroke: var(--text-dim); opacity: 0.4; }
  .paper-pin { fill: var(--accent-ink); opacity: 0.5; }
  .reply { transform-origin: 435px 96px; animation: reply-assemble 1300ms cubic-bezier(0.22, 1, 0.36, 1) 250ms backwards; }
  .reply-shadow { fill: var(--bg-elev); stroke: var(--accent-border-soft); transform: translate(5px, 5px); }
  .reply-face { fill: var(--bg-elev-2); }
  .reply-outline { fill: none; stroke: var(--accent-ink); stroke-width: 1.4; stroke-dasharray: 1; animation: outline-draw 1400ms cubic-bezier(0.22, 0.68, 0.26, 1) 350ms backwards; }
  .reply-heading { fill: none; stroke: var(--accent-ink); stroke-width: 4; stroke-linecap: round; }
  .reply-track { fill: var(--text-dim); opacity: 0.14; }
  .reply-ink { fill: var(--accent-ink); transform-box: fill-box; transform-origin: left center; animation: answer-ink 3.6s cubic-bezier(0.22, 0.68, 0.26, 1) infinite; animation-delay: var(--delay); }
  .search-lens { transform: translate(181px, 95px) rotate(3deg); animation: lens-scan 6.6s cubic-bezier(0.45, 0, 0.25, 1) infinite; }
  .lens-halo { fill: none; stroke: var(--accent-ink); stroke-width: 1; opacity: 0.18; }
  .lens-glass { fill: var(--bg-elev-2); filter: drop-shadow(0 4px 5px rgba(var(--accent-rgb), 0.23)); }
  .lens-rim { fill: none; stroke: var(--accent-ink); stroke-width: 2; }
  .lens-glint { fill: none; stroke: var(--accent-ink); stroke-width: 2; stroke-linecap: round; opacity: 0.45; }
  .lens-handle { stroke: var(--accent-ink); stroke-width: 7; stroke-linecap: round; }
  .lens-ink { animation: lens-read 6.6s ease-in-out infinite; }
  .lens-line { fill: none; stroke: var(--text-dim); stroke-width: 3; stroke-linecap: round; opacity: 0.5; }
  .lens-line.strong { stroke: var(--accent-ink); stroke-width: 4; opacity: 0.95; }
  .search-foot { display: flex; align-items: flex-end; gap: 18px; margin-top: 8px; }
  .search-meter { flex: 1; min-width: 36px; padding-bottom: 14px; }
  .search-meter :global(.progress) { height: 2px; }
  .search-meter :global(.progress-unknown .progress-fill) { opacity: 0; animation: none; }
  .parts { margin-bottom: 8px; color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.4; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .cancel-question { flex: 0 0 auto; min-height: 32px; color: var(--text-dim); }
  .cancel-question:hover { color: var(--text); }
  .paused .qa-scene * { animation-play-state: paused !important; }
  @keyframes source-arrive { from { opacity: 0; transform: translate(-26px, 18px) rotate(-7deg) scale(0.9); } to { opacity: 1; transform: none; } }
  @keyframes channel-arrive { 0%, 40% { opacity: 0; } 100% { opacity: 1; } }
  @keyframes signal-travel { from { stroke-dashoffset: 100; } to { stroke-dashoffset: -100; } }
  @keyframes paper-read { 0%, 34%, 100% { opacity: 0.35; } 12%, 22% { opacity: 1; } }
  @keyframes reply-assemble { from { opacity: 0; transform: translate(28px, 18px) rotate(8deg) scale(0.86); } to { opacity: 1; transform: none; } }
  @keyframes outline-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
  @keyframes answer-ink { 0% { transform: scaleX(0.03); opacity: 0.2; } 45%, 85% { transform: scaleX(1); opacity: 0.9; } 100% { transform: scaleX(1); opacity: 0.2; } }
  @keyframes lens-scan {
    0%, 16%, 100% { transform: translate(173px, 44px) rotate(-8deg); }
    33%, 49% { transform: translate(184px, 95px) rotate(3deg); }
    66%, 82% { transform: translate(173px, 146px) rotate(8deg); }
  }
  @keyframes lens-read { 0%, 100% { transform: translateY(4px) scale(1.08); } 50% { transform: translateY(-4px) scale(1.16); } }
  @media (prefers-reduced-motion: reduce) {
    .question-progress-scene, .question-progress-scene * { animation: none !important; transition: none !important; }
    .channel-signal { display: none; }
  }
  :global(.motion-off) .question-progress-scene, :global(.motion-off) .question-progress-scene * { animation: none !important; transition: none !important; }
  :global(.motion-off) .channel-signal { display: none; }
</style>
