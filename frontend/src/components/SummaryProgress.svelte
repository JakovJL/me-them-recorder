<script>
  import { onDestroy, onMount } from 'svelte';
  import { t, nt } from '../lib/i18n.svelte.js';
  import ProgressBar from './ProgressBar.svelte';
  import { connectSummaryFragments } from '../lib/summary-connections.js';

  export let phaseState = null;
  export let progress = [0, 0];
  export let onCancel;

  // One permanent scene: token updates never remount its geometry or controls.
  const fragments = [
    { x: -154, y: -49, angle: -9, width: 59 },
    { x: -173, y: 9, angle: 5, width: 68 },
    { x: -139, y: 61, angle: -5, width: 52 },
    { x: 151, y: -54, angle: 8, width: 62 },
    { x: 177, y: 3, angle: -6, width: 54 },
    { x: 145, y: 61, angle: 7, width: 64 },
  ];
  const rows = [54, 73, 91, 110, 129];
  const bornAt = Date.now();
  let elapsed = 0;
  let timer;
  let origin;
  let paused = false;
  let tailNode;
  let followTail = true;
  let lastTail = '';

  $: phase = phaseState?.phase || 'waiting';
  $: parts = phaseState?.parts || 1;
  $: part = phaseState?.part || 1;
  $: tail = phaseState?.tail || '';
  $: written = phaseState?.written || 0;
  $: title = phase === 'waiting' ? $t('summary.phaseIdle')
    : phase === 'send' ? $t(parts > 1 ? 'summary.phaseSendTitle' : 'summary.phaseSendSingleTitle', { part, parts })
    : $t({ reason: 'summary.phaseReasonTitle', write: 'summary.phaseWriteTitle', merge: 'summary.phaseMergeTitle', finalize: 'summary.phaseFinalizeTitle' }[phase]);
  $: startClock(phaseState?.startedAt || bornAt);
  $: scrollTail(tail, tailNode);

  function startClock(nextOrigin) {
    if (origin === nextOrigin) return;
    origin = nextOrigin;
    clearInterval(timer);
    elapsed = Math.max(0, Date.now() - origin);
    timer = setInterval(() => { elapsed = Math.max(0, Date.now() - origin); }, 100);
  }
  function clockLabel(ms) {
    const seconds = Math.max(0, ms) / 1000;
    return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(Math.floor(seconds % 60)).padStart(2, '0')}.${Math.floor(seconds % 1 * 10)}`;
  }
  function trackTail() {
    followTail = !tailNode || tailNode.scrollHeight - tailNode.scrollTop - tailNode.clientHeight < 8;
  }
  function scrollTail(value, node) {
    if (!node || value === lastTail) return;
    lastTail = value;
    // Let the text update land first; a user reading earlier lines keeps control.
    if (followTail) queueMicrotask(() => { if (node.isConnected) node.scrollTop = node.scrollHeight; });
  }
  onMount(() => {
    const visibility = () => { paused = document.visibilityState === 'hidden'; };
    visibility();
    document.addEventListener('visibilitychange', visibility);
    return () => document.removeEventListener('visibilitychange', visibility);
  });
  onDestroy(() => clearInterval(timer));
</script>

<section class="summary-machine" data-phase={phase} class:paused aria-label={$t('status.analyzing')}>
  <header class="machine-head">
    <span class="machine-label"><span class="signal-dot" aria-hidden="true"></span>{$t('summary.motionLabel')}</span>
    <span class="clock">{clockLabel(elapsed)}</span>
  </header>

  <div class="scene" aria-hidden="true">
    <div class="scene-light"></div>
    <svg viewBox="0 0 520 194" focusable="false" class="assembly" use:connectSummaryFragments={fragments}>
      <g class="registration" fill="none" stroke="currentColor" stroke-width="1">
        <path d="M24 48v-8h8 M488 40h8v8 M24 146v8h8 M488 154h8v-8" />
        <path d="M251 12h18 M260 8v8 M251 182h18 M260 178v8" />
      </g>
      {#key phase}
        <g class="phase-wave">
          <ellipse cx="260" cy="97" rx="75" ry="62" />
          <ellipse class="wave-echo" cx="260" cy="97" rx="75" ry="62" />
        </g>
      {/key}
      <g class="threads" fill="none" stroke-linecap="round">
        {#each fragments as fragment, i}
          {@const left = fragment.x < 0}
          {@const startX = 260 + fragment.x + (left ? fragment.width / 2 : -fragment.width / 2)}
          {@const endX = left ? 210 : 310}
          {@const endY = 58 + (i % 3) * 36}
          {@const path = `M${startX} ${97 + fragment.y} C${left ? 184 : 336} ${97 + fragment.y}, ${left ? 171 : 349} ${endY}, ${endX} ${endY}`}
          <path class="thread" d={path} />
          <path class="thread-signal" d={path} pathLength="100" style={`--delay: ${i * -0.62}s`} />
        {/each}
      </g>
      {#each fragments as fragment, i}
        <g class="fragment" style={`--x: ${fragment.x}px; --y: ${fragment.y}px; --angle: ${fragment.angle}deg; --delay: ${(i % 3) * 140 + Math.floor(i / 3) * 70}ms; --drift-delay: ${i * -0.73}s`}>
          <g class="fragment-drift">
          <g class="fragment-paper" transform={`translate(${-fragment.width / 2} -16)`}>
            <rect width={fragment.width} height="32" rx="5" />
            <path class="fragment-mark" d={`M9 10h${fragment.width * 0.35}`} />
            <path class="fragment-text" d={`M9 17h${fragment.width - 19} M9 23h${fragment.width * 0.48}`} />
            <circle cx={fragment.width - 10} cy="10" r="1.5" class="fragment-pin" />
          </g>
          </g>
        </g>
      {/each}
      <g class="document">
        <g class="document-drift">
        <g class="sheet-back back-one"><rect x="204" y="29" width="112" height="143" rx="8" /></g>
        <g class="sheet-back back-two"><rect x="204" y="29" width="112" height="143" rx="8" /></g>
        <rect class="sheet-face" x="204" y="23" width="112" height="143" rx="8" />
        <path class="sheet-binding" d="M215 34h2 M215 44h2 M215 54h2" />
        <path class="sheet-heading" d="M228 43h46" />
        {#each rows as y, i}
          <g class="ink-row" style={`--row: ${i}`}>
            <rect class="ink-track" x="228" {y} width={i === 4 ? 42 : i === 1 ? 55 : 66} height="3" rx="1.5" />
            <rect class="ink" x="228" {y} width={i === 4 ? 42 : i === 1 ? 55 : 66} height="3" rx="1.5" />
            {#if i > 0 && i < 4}<rect class="ink-small" x="228" y={y + 6} width={i === 2 ? 48 : 61} height="2" rx="1" />{/if}
          </g>
        {/each}
        <path class="sheet-rule" d="M228 145h66" />
        <rect class="scan-band" x="212" y="29" width="96" height="2" rx="1" />
        <path class="sheet-check" d="m277 145 5 5 10-12" pathLength="1" />
        </g>
      </g>
    </svg>
  </div>

  <div class="phase-copy">
    {#key phase}<h2>{title}</h2>{/key}
    <div class="phase-detail">
      {#if phase === 'write' || (phase === 'merge' && written > 0)}
        {$nt('summary.phaseWritten', written, { written })}
      {:else}
        {$t('summary.phaseParts', { part, parts })}
      {/if}
    </div>
  </div>

  <footer class="machine-foot">
    <div class="meter"><ProgressBar label={$t('status.analyzing')} done={progress[0]} total={progress[1] > 1 ? progress[1] : 0} /></div>
    <button type="button" class="btn btn-ghost cancel" on:click={onCancel}>{$t('summary.cancel')}</button>
  </footer>

  {#if tail}
    <div class="reasoning-note">
      <span class="reasoning-label">{$t('summary.phaseReason')}</span>
      <div class="reasoning-tail" bind:this={tailNode} on:scroll={trackTail}>{tail}</div>
    </div>
  {/if}
</section>

<style>
  .summary-machine {
    position: relative; isolation: isolate; flex-shrink: 0; width: min(760px, 100%); box-sizing: border-box;
    margin: 18px auto 0; padding: 17px 20px 14px; border: 1px solid var(--border);
    border-radius: var(--radius-lg); background: var(--panel-bg); overflow: hidden;
    animation: machine-arrive 520ms cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .machine-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .machine-label, .clock, .phase-detail, .reasoning-label { font-family: var(--font-mono); font-size: var(--font-size-caption); }
  .machine-label { display: flex; align-items: center; gap: 8px; color: var(--text-dim); letter-spacing: var(--tracking-label); text-transform: uppercase; line-height: 1.5; }
  .signal-dot { flex: 0 0 5px; width: 5px; height: 5px; border-radius: 50%; background: var(--accent-ink); }
  .clock { flex: 0 0 auto; color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .scene { position: relative; margin: 6px -12px 2px; }
  .scene-light { position: absolute; inset: 0 5%; background: radial-gradient(ellipse at 50% 55%, rgba(var(--accent-rgb), 0.16), transparent 63%); pointer-events: none; transition: opacity 800ms ease; }
  .assembly { display: block; width: 100%; height: auto; max-height: 220px; overflow: visible; }
  .registration { color: var(--text-dim); opacity: 0.2; }
  .phase-wave ellipse { fill: none; stroke: var(--accent-ink); stroke-width: 1.4; opacity: 0; transform-origin: 260px 97px; }
  [data-phase="reason"] .phase-wave ellipse, [data-phase="write"] .phase-wave ellipse,
  [data-phase="merge"] .phase-wave ellipse, [data-phase="finalize"] .phase-wave ellipse { animation: phase-wave 1200ms cubic-bezier(0.16, 1, 0.3, 1) both; }
  [data-phase] .phase-wave .wave-echo { animation-delay: 150ms; stroke-width: 0.65; }
  .thread { stroke: var(--accent-ink); stroke-width: 0.9; opacity: 0.22; }
  .thread-signal { stroke: var(--accent-ink); stroke-width: 2; stroke-dasharray: 14 86; opacity: 0; filter: drop-shadow(0 0 2px rgba(var(--accent-rgb), 0.45)); animation: thread-travel 2.8s linear infinite; animation-delay: var(--delay); }
  .threads { transition: opacity 450ms ease; }
  .fragment {
    transform: translate(calc(260px + var(--x)), calc(97px + var(--y))) rotate(var(--angle)); transform-box: view-box;
    transition: transform 1050ms cubic-bezier(0.22, 1.28, 0.36, 1), opacity 550ms ease;
    transition-delay: var(--delay);
  }
  .fragment-paper rect { fill: var(--bg-elev-2); stroke: var(--accent-border-mid); stroke-width: 1; }
  .fragment-mark, .fragment-text { fill: none; stroke-linecap: round; stroke-width: 2; }
  .fragment-mark { stroke: var(--accent-ink); opacity: 0.85; }
  .fragment-text { stroke: var(--text-dim); opacity: 0.45; }
  .fragment-pin { fill: var(--accent-ink); opacity: 0.55; }
  .document { transform-origin: 260px 96px; transition: transform 950ms cubic-bezier(0.22, 1.28, 0.36, 1); }
  .document-drift { transform-origin: 260px 96px; }
  .sheet-back { transform-origin: 260px 96px; transition: transform 1000ms cubic-bezier(0.22, 1.28, 0.36, 1), opacity 700ms ease; }
  .sheet-back rect { fill: var(--bg-elev); stroke: var(--accent-border-mid); stroke-width: 1; }
  .back-one { transform: translate(-11px, 2px) rotate(-11deg); opacity: 0.65; }
  .back-two { transform: translate(11px, 3px) rotate(10deg); opacity: 0.85; }
  .sheet-face { fill: var(--bg-elev-2); stroke: var(--accent-ink); stroke-width: 1.2; filter: drop-shadow(0 3px 5px rgba(var(--accent-rgb), 0.1)); }
  .sheet-heading { fill: none; stroke: var(--accent-ink); stroke-width: 4; stroke-linecap: round; }
  .sheet-binding { stroke: var(--accent-ink); stroke-width: 2; opacity: 0.55; }
  .ink-track { fill: var(--text-dim); opacity: 0.15; }
  .ink { fill: var(--accent-ink); opacity: 0.35; transform-box: fill-box; transform-origin: left center; transition: opacity 700ms ease, transform 800ms ease; }
  .ink-small { fill: var(--text-dim); opacity: 0.35; }
  .sheet-rule { stroke: var(--border); }
  .scan-band { fill: var(--accent-ink); opacity: 0; filter: drop-shadow(0 0 4px rgba(var(--accent-rgb), 0.6)); }
  .sheet-check { fill: none; stroke: var(--success-text); stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 1; stroke-dashoffset: 1; opacity: 0; transition: stroke-dashoffset 650ms ease 200ms, opacity 200ms ease; }

  [data-phase="send"] .fragment, [data-phase="waiting"] .fragment { transform: translate(calc(260px + var(--x) * 0.18), calc(97px + var(--y) * 0.3)) rotate(calc(var(--angle) * 3)); opacity: 0.75; }
  [data-phase="send"] .threads, [data-phase="waiting"] .threads { opacity: 0; }
  [data-phase="send"] .document, [data-phase="waiting"] .document { transform: scale(0.84) rotate(7deg); }
  [data-phase="send"] .ink, [data-phase="waiting"] .ink { transform: scaleX(0.08); }
  [data-phase="reason"] .thread-signal, [data-phase="write"] .thread-signal { opacity: 0.95; }
  [data-phase="write"] .thread-signal { animation-duration: 1.9s; }
  /* Release the entrance's transform when it ends, so the next phase can
     transition from the resting pose instead of snapping after fill-forwards. */
  [data-phase="reason"] .fragment { animation: fragment-unfold 1050ms cubic-bezier(0.22, 1.28, 0.36, 1) backwards; animation-delay: var(--delay); }
  [data-phase="reason"] .fragment-drift, [data-phase="write"] .fragment-drift { animation: fragment-drift 4.8s ease-in-out infinite; animation-delay: var(--drift-delay); }
  [data-phase="reason"] .document { transform: rotate(-4deg) scale(1.02); }
  [data-phase="reason"] .document-drift, [data-phase="write"] .document-drift { animation: document-hover 4.8s ease-in-out infinite; }
  [data-phase="reason"] .ink { animation: ink-thought 3.6s ease-in-out infinite; animation-delay: calc(var(--row) * -0.5s); }
  [data-phase="write"] .fragment { transform: translate(calc(260px + var(--x) * 0.9), calc(97px + var(--y) * 0.86)) rotate(calc(var(--angle) * 0.4)) scale(0.94); }
  [data-phase="write"] .fragment-mark { animation: fragment-read 2.8s ease-in-out infinite; animation-delay: var(--drift-delay); }
  [data-phase="merge"] .fragment, [data-phase="finalize"] .fragment { transform: translate(260px, 97px) rotate(calc(var(--angle) * -2)) scale(0.08); opacity: 0; }
  [data-phase="merge"] .threads, [data-phase="finalize"] .threads { opacity: 0; }
  [data-phase="write"] .document { transform: scale(1.08); animation: document-press 1050ms cubic-bezier(0.22, 1, 0.36, 1) backwards; }
  [data-phase="write"] .back-one { transform: translate(-4px, 2px) rotate(-4deg); }
  [data-phase="write"] .back-two { transform: translate(4px, 3px) rotate(4deg); }
  [data-phase="write"] .ink { animation: ink-write 2.8s cubic-bezier(0.22, 0.68, 0.26, 1) infinite; animation-delay: calc(var(--row) * 180ms); }
  [data-phase="write"] .scan-band { animation: ink-scan 3.2s ease-in-out 1.1s infinite; }
  [data-phase="merge"] .document { transform: scale(1.04); }
  [data-phase="merge"] .back-one { transform: translate(-3px, 3px) rotate(-2deg); opacity: 1; animation: sheet-merge-left 1500ms cubic-bezier(0.22, 1, 0.36, 1) backwards; }
  [data-phase="merge"] .back-two { transform: translate(3px, 3px) rotate(2deg); opacity: 1; animation: sheet-merge-right 1500ms cubic-bezier(0.22, 1, 0.36, 1) 100ms backwards; }
  [data-phase="merge"] .ink { opacity: 0.8; }
  [data-phase="merge"] .scan-band { animation: ink-scan 3.2s ease-in-out 1s infinite; }
  [data-phase="finalize"] .document { transform: translateY(-2px) scale(1.06); }
  [data-phase="finalize"] .back-one { transform: translate(0, 5px); }
  [data-phase="finalize"] .back-two { transform: translate(0, 2px); }
  [data-phase="finalize"] .ink { opacity: 0.9; }
  [data-phase="finalize"] .sheet-check { opacity: 1; stroke-dashoffset: 0; }

  .phase-copy { min-width: 0; min-height: 70px; text-align: center; }
  .phase-copy h2 { margin: 0; color: var(--text); font-family: var(--font); font-size: var(--font-size-heading); font-weight: var(--font-weight-semibold); letter-spacing: var(--tracking-head); line-height: 1.35; overflow-wrap: anywhere; animation: phase-arrive 420ms cubic-bezier(0.16, 1, 0.3, 1) both; }
  .phase-detail { margin-top: 6px; color: var(--text-dim); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .reasoning-note { margin-top: 14px; padding: 11px 13px; border-left: 2px solid var(--accent-border-soft); background: var(--surface-subtle); border-radius: 0 var(--radius-sm) var(--radius-sm) 0; }
  .reasoning-label { display: block; margin-bottom: 6px; color: var(--accent-ink); font-size: var(--font-size-micro); letter-spacing: var(--tracking-label); text-transform: uppercase; }
  .reasoning-tail { max-height: 4.65em; overflow-y: auto; overscroll-behavior: contain; color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; }
  .machine-foot { display: flex; align-items: center; gap: 22px; margin-top: 9px; }
  .meter { flex: 1; min-width: 40px; opacity: 0.75; }
  .meter :global(.progress) { height: 2px; }
  .meter :global(.progress-unknown .progress-fill) { animation: none; opacity: 0; }
  .cancel { flex: 0 0 auto; min-height: 32px; color: var(--text-dim); }
  .cancel:hover { color: var(--text); }
  .paused .scene * { animation-play-state: paused !important; }
  @keyframes machine-arrive { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes phase-arrive { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes phase-wave { 0% { opacity: 0; transform: scale(0.55); } 18% { opacity: 0.45; } 100% { opacity: 0; transform: scale(1.48); } }
  @keyframes thread-travel { from { stroke-dashoffset: 100; } to { stroke-dashoffset: -100; } }
  @keyframes fragment-unfold { from { transform: translate(calc(260px + var(--x) * 0.18), calc(97px + var(--y) * 0.3)) rotate(calc(var(--angle) * 3)) scale(0.8); opacity: 0.25; } to { transform: translate(calc(260px + var(--x)), calc(97px + var(--y))) rotate(var(--angle)); opacity: 1; } }
  @keyframes fragment-drift { 0%, 100% { transform: translateY(3px) rotate(-2deg); } 50% { transform: translateY(-5px) rotate(2deg); } }
  @keyframes fragment-read { 0%, 100% { opacity: 0.4; } 45% { opacity: 1; } }
  @keyframes document-hover { 0%, 100% { transform: translateY(2px) rotate(1deg); } 50% { transform: translateY(-4px) rotate(-1deg); } }
  @keyframes ink-thought { 50% { opacity: 0.8; } }
  @keyframes document-press { 0% { transform: rotate(-4deg) scale(1.02); } 22% { transform: rotate(-6deg) scale(0.94); } 62% { transform: translateY(-3px) rotate(2deg) scale(1.14); } 100% { transform: scale(1.08); } }
  @keyframes ink-write { 0% { transform: scaleX(0.02); opacity: 0.2; } 45%, 75% { transform: scaleX(1); opacity: 0.95; } 100% { transform: scaleX(1); opacity: 0.2; } }
  @keyframes ink-scan { 0% { transform: translateY(0); opacity: 0; } 15% { opacity: 0.5; } 68% { opacity: 0.5; } 85%, 100% { transform: translateY(118px); opacity: 0; } }
  @keyframes sheet-merge-left { 0% { transform: translate(-4px, 2px) rotate(-4deg); } 36%, 48% { transform: translate(-62px, -3px) rotate(-22deg); } 82% { transform: translate(2px, 3px) rotate(2deg); } 100% { transform: translate(-3px, 3px) rotate(-2deg); } }
  @keyframes sheet-merge-right { 0% { transform: translate(4px, 3px) rotate(4deg); } 36%, 48% { transform: translate(62px, -3px) rotate(22deg); } 82% { transform: translate(-2px, 3px) rotate(-2deg); } 100% { transform: translate(3px, 3px) rotate(2deg); } }
  @media (max-width: 700px) { .summary-machine { padding-inline: 14px; } .scene { margin-inline: -8px; } }
  @media (prefers-reduced-motion: reduce) {
    .summary-machine, .summary-machine * { animation: none !important; transition: none !important; }
    .thread-signal, .phase-wave, .scan-band { display: none; }
  }
  :global(.motion-off) .summary-machine, :global(.motion-off) .summary-machine * { animation: none !important; transition: none !important; }
  :global(.motion-off) .thread-signal, :global(.motion-off) .phase-wave, :global(.motion-off) .scan-band { display: none; }
</style>
