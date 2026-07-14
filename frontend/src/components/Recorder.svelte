<script>
  import { level, recState, view, status } from '../lib/store.js';
  import { timer, start } from '../lib/recorder.js';
  import { Mic, Pause } from 'lucide-svelte';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  // Show the busy indicator only while actively working: "Транскрипция…" and
  // the local-engine "Подготовка модели…" stage. NOT on "готово" — that would
  // leave a pulsing dot on an idle recorder after returning from the transcript.
  $: showStatus = $status && /[тТ]ранскрипц|[пП]одготовк[аи]/.test($status);
</script>

<section class="recorder">
  <div class="stage">
    <div class="rings" class:recording>
      <span class="ring r1"></span>
      <span class="ring r2"></span>
      <span class="ring r3"></span>
    </div>

    <svg class="level" viewBox="0 0 120 120">
      <circle class="lvl-bg" cx="60" cy="60" r="54" />
      <circle
        class="lvl-fg"
        cx="60" cy="60" r="54"
        stroke-dasharray="339.29"
        stroke-dashoffset={339.29 * (1 - Math.min(1, $level))}
      />
    </svg>

    <button class="record" class:recording class:paused disabled={recording || paused} on:click={start} aria-label="Запись">
      {#if recording}<Mic size={40} color="#fff" />
      {:else if paused}<Pause size={40} color="#fff" />
      {:else}<span class="dot"></span>{/if}
    </button>
  </div>

  <div class="timer">{$timer}</div>

  <div class="hint">{recording ? 'Идёт запись…' : paused ? 'Пауза' : 'Нажмите, чтобы записать'}</div>
  {#if showStatus}
    <div class="status-line">
      <span class="status-dot"></span>
      <span class="status-text">{$status}</span>
    </div>
  {/if}
  {#if $view === 'transcript'}
    <button class="again" on:click={() => view.set('recorder')}>● Новая запись</button>
  {/if}
</section>

<style>
  .recorder {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 18px;
    user-select: none;
  }
  /* Concentric "stage": a fixed square that absolutely centers every child so
     the red button, the level ring, and the pulse rings all share one center. */
  .stage {
    position: relative;
    width: 200px;
    height: 200px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .rings { position: absolute; z-index: 1; width: 120px; height: 120px; }
  .ring {
    position: absolute; inset: 0; border-radius: 50%;
    border: 2px solid rgba(192,57,43,0.25);
    opacity: 0;
  }
  .rings.recording .ring { animation: expand 1.8s ease-out infinite; }
  .rings.recording .r2 { animation-delay: 0.6s; }
  .rings.recording .r3 { animation-delay: 1.2s; }
  /* level ring sits between the rings (z1) and the button (z2) */
  .level { position: absolute; z-index: 1; width: 200px; height: 200px; transform: rotate(-90deg); opacity: 0.5; pointer-events: none; }
  .lvl-bg { fill: none; stroke: rgba(200,205,212,0.16); stroke-width: 6; }
  .lvl-fg { fill: none; stroke: #e74c3c; stroke-width: 6; stroke-linecap: round; transition: stroke-dashoffset 0.1s linear; }
  .record {
    position: relative;
    z-index: 2;
    width: 120px; height: 120px; border-radius: 50%;
    background: #c0392b; color: #fff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 0 10px rgba(192,57,43,0.15);
    animation: breathe 2.4s ease-in-out infinite;
  }
  .record.paused { background: #d98000; box-shadow: 0 0 0 10px rgba(217,128,0,0.15); }
  .record .dot { width: 26px; height: 26px; border-radius: 50%; background: #fff; }
  @keyframes breathe {
    0%, 100% { transform: scale(1); }
    50% { transform: scale(1.04); }
  }
  @keyframes expand {
    0% { transform: scale(1); opacity: 0.6; }
    100% { transform: scale(1.9); opacity: 0; }
  }
  .timer { font-size: 34px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .hint { color: var(--text-dim); }
  .status-line { display: flex; align-items: center; gap: 8px; color: var(--text-dim); font-size: 13px; min-height: 18px; }
  .status-dot { width: 12px; height: 12px; border-radius: 50%; background: #8a8f98; animation: dotpulse 1.1s ease-in-out infinite; }
  .status-text { font-variant-numeric: tabular-nums; }
  @keyframes dotpulse {
    0%, 100% { transform: scale(1); opacity: 0.5; }
    50% { transform: scale(1.5); opacity: 1; }
  }
  .again { margin-top: 8px; background: var(--bg-elev-2); color: var(--text); padding: 8px 14px; border-radius: 8px; }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
