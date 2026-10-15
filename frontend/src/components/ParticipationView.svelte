<script>
  import { onMount, onDestroy } from 'svelte';
  import { BarChart3 } from 'lucide-svelte';
  import EmptyState from './EmptyState.svelte';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { buildParticipation, participationColor } from '../lib/talktime.js';
  import { formatDuration, _hhmmss } from '../lib/format.js';
  import { settings, themName, currentMeeting, transcript, meetingTab } from '../lib/store.js';
  import { audioAvailable, requestAudioSeek, playbackPosition } from '../lib/audio.js';
  import { goToTranscript } from '../lib/meeting.js';

  // Read-only projection; the reducer, bridge, prompts and exports are unchanged.
  function nameFor(bucket, translate, me, them) {
    const detected = bucket.speakerId && !bucket.speakerName
      ? translate('transcript.defaultSpeaker', { number: speakerNumber(bucket.speakerId) || 0 }) : '';
    return speakerLabel({ speaker: bucket.role, speaker_name: bucket.speakerName,
      speaker_id: bucket.speakerId }, me, them, detected);
  }
  $: stats = buildParticipation($transcript, { totalDuration: $currentMeeting?.duration || 0 });
  $: speakers = stats.speakers.map(bucket => ({ ...bucket,
    label: nameFor(bucket, $t, $settings.me_name, $themName), color: participationColor(bucket),
  }));
  $: span = Number.isFinite(stats.meetingSeconds) ? Math.max(0, stats.meetingSeconds) : 0;
  $: percentages = new Intl.NumberFormat($locale, { style: 'percent', maximumFractionDigits: 1 });
  $: numbers = new Intl.NumberFormat($locale, { maximumFractionDigits: 0 });
  $: lanes = groupSpans(stats.ribbon);
  $: labels = new Map($transcript.filter(Boolean).map(segment => [
    segment.speaker_id || segment.speaker || 'unknown',
    nameFor({ role: segment.speaker, speakerId: segment.speaker_id,
      speakerName: segment.speaker_name }, $t, $settings.me_name, $themName),
  ]));
  $: intervals = [...stats.ribbon.map(item => ({ ...item, unreliable: false })),
    ...stats.unreliable.map(item => ({ ...item, unreliable: true }))].sort((a, b) => a.start - b.start);
  function groupSpans(items) {
    const groups = new Map();
    for (const item of items) {
      if (!groups.has(item.key)) groups.set(item.key, []);
      groups.get(item.key).push(item);
    }
    return groups;
  }
  function position(item) {
    const start = Math.max(0, Math.min(span, item.start));
    const end = Math.max(start, Math.min(span, item.end));
    return `left:${span > 0 ? start / span * 100 : 0}%;width:${span > 0 ? (end - start) / span * 100 : 0}%`;
  }
  function axisTicks(duration) {
    if (!(duration > 0)) return [];
    const steps = [15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    const step = steps.find(value => duration / value <= 4) || steps.at(-1);
    const result = [0];
    for (let value = step; value < duration; value += step) {
      if (duration - value >= duration * 0.12) result.push(value);
    }
    return [...result, duration];
  }
  $: ticks = axisTicks(span);

  // One jump affordance for the whole tab: with saved source audio the shared
  // player seeks there and keeps playing; without it the transcript tab opens
  // on the matching line — the same reveal the summary/Q&A evidence rows use.
  function jumpTo(start) {
    if ($audioAvailable) requestAudioSeek(start);
    else goToTranscript({ timestamp: _hhmmss(start) });
  }
  function jumpHint() {
    return $t($audioAvailable ? 'participation.playHint' : 'participation.showInTranscript');
  }
  function blockLabel(label, item) {
    return `${label} · ${formatDuration(item.start)} – ${formatDuration(item.end)} · ${jumpHint()}`;
  }
  function blockAria(label, item) {
    return $t('participation.blockAria', {
      speaker: label,
      range: `${formatDuration(item.start)} – ${formatDuration(item.end)}`,
      duration: formatDuration(item.end - item.start),
    });
  }
  // The lit block and the accent playhead mirror the shared playback clock;
  // both are plain state styling, so they keep working under every motion switch.
  function isLit(item) {
    return $audioAvailable && Number.isFinite($playbackPosition)
      && $playbackPosition >= item.start && $playbackPosition < item.end;
  }
  $: playheadLeft = $audioAvailable && Number.isFinite($playbackPosition) && span > 0
    ? Math.max(0, Math.min(span, $playbackPosition)) / span * 100
    : null;
  $: momentItems = (() => {
    const records = stats.records;
    if (!records) return [];
    const labelOf = (key) => speakers.find(voice => voice.key === key)?.label || labels.get(key) || key;
    const items = [];
    if (records.longestMonologue && records.longestMonologue.seconds > 0) {
      const mono = records.longestMonologue;
      items.push({
        key: 'monologue',
        label: $t('participation.longestMonologue'),
        value: formatDuration(mono.seconds),
        sub: `${labelOf(mono.key)} · @ ${formatDuration(mono.start)}`,
        start: mono.start,
      });
    }
    if (records.longestPause && records.longestPause.seconds >= 1) {
      const pause = records.longestPause;
      items.push({
        key: 'pause',
        label: $t('participation.longestPause'),
        value: formatDuration(pause.seconds),
        sub: `@ ${formatDuration(pause.at)}`,
        start: pause.at,
      });
    }
    if (records.overlapSeconds >= 1) {
      items.push({
        key: 'overlap',
        label: $t('participation.overlap'),
        value: formatDuration(records.overlapSeconds),
        sub: '',
        start: null,
      });
    }
    return items;
  })();

  let mounted = false;
  let reduced = false;
  let visible = true;
  let revealing = false;
  let revealTimer;
  let showIntervals = false;
  let entranceKey;
  const seen = new Set();
  function settle() { clearTimeout(revealTimer); revealing = false; }
  function updateEntrance(ready, active, key, hasData, motion, hidden) {
    if (!ready) return;
    if (!active || hidden || !motion || key !== entranceKey) settle();
    entranceKey = key;
    if (!active || hidden || !hasData || seen.has(key)) return;
    seen.add(key);
    // Bounded session memory; no persisted setting or backend state.
    if (seen.size > 32) seen.delete(seen.values().next().value);
    if (motion) { revealing = true; revealTimer = setTimeout(settle, 2400); }
  }
  $: updateEntrance(mounted, $meetingTab === 'participation',
    $currentMeeting?.stem || $transcript, stats.hasSpeakers,
    $settings.animations !== false && !reduced, !visible);
  onMount(() => {
    const media = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const motionChanged = () => { reduced = Boolean(media?.matches); };
    const visibilityChanged = () => { visible = document.visibilityState !== 'hidden'; };
    motionChanged(); visibilityChanged();
    media?.addEventListener?.('change', motionChanged);
    document.addEventListener('visibilitychange', visibilityChanged);
    mounted = true;
    return () => {
      mounted = false;
      media?.removeEventListener?.('change', motionChanged);
      document.removeEventListener('visibilitychange', visibilityChanged);
    };
  });
  onDestroy(settle);
  // Space scrolls the focused readout instead of reaching the capture shortcut.
  function readoutKeydown(event) { if (event.key === ' ') event.stopPropagation(); }
</script>

<section class="participation" class:revealing>
  {#if !stats.hasSpeakers}
    <EmptyState fill title={$t('participation.emptyTitle')} description={$t('participation.emptyBody')}>
      <BarChart3 slot="icon" size={24} aria-hidden="true" />
    </EmptyState>
  {:else}
    <header class="overview-head">
      <div>
        <div class="eyebrow accent">{$t('workspace.participation')}</div>
        <h2>{$t('participation.headLine', { talk: formatDuration(stats.speechSeconds), total: formatDuration(stats.meetingSeconds) })}</h2>
      </div>
    </header>

    {#if momentItems.length}
      <section class="moments" aria-labelledby="participation-moments">
        <h3 id="participation-moments" class="eyebrow">{$t('participation.moments')}</h3>
        <div class="moment-row">
          {#each momentItems as moment (moment.key)}
            {#if moment.start != null}
              <button type="button" class="moment" on:click={() => jumpTo(moment.start)} title={jumpHint()}>
                <span class="moment-label">{moment.label}</span>
                <span class="moment-value">{moment.value}</span>
                {#if moment.sub}<span class="moment-sub">{moment.sub}</span>{/if}
              </button>
            {:else}
              <div class="moment">
                <span class="moment-label">{moment.label}</span>
                <span class="moment-value">{moment.value}</span>
                {#if moment.sub}<span class="moment-sub">{moment.sub}</span>{/if}
              </div>
            {/if}
          {/each}
        </div>
      </section>
    {/if}

    <div class="score-layout">
      <section class="balance" aria-labelledby="participation-balance">
        <h3 id="participation-balance" class="eyebrow">{$t('participation.balance')}</h3>
        <div class="balance-voices" aria-hidden={speakers.length > 0 ? 'true' : undefined}>
          {#each speakers as voice, index (voice.key)}
            <div class="voice" style="--voice:{voice.color};--share:{voice.share}%;--order:{Math.min(index, 7)}">
              <div class="voice-head">
                <span class="voice-name"><i class="voice-dot"></i>{voice.label}</span>
                <span class="share-value">{percentages.format(voice.share / 100)}</span>
              </div>
              <div class="balance-track"><span class="balance-fill"></span></div>
              <div class="voice-time">{formatDuration(voice.seconds)}</div>
            </div>
          {:else}
            <p class="hint">{$t('participation.noReliable')}</p>
          {/each}
        </div>
        {#if speakers.length}<p class="share-basis hint">{$t('participation.shareBasis')}</p>{/if}
      </section>

      <figure class="score" aria-labelledby="participation-timeline">
        <figcaption id="participation-timeline" class="eyebrow">{$t('participation.timeline')}</figcaption>
        <div class="score-sheet">
          <div class="score-rows">
            <div class="grid-lines" aria-hidden="true">
              {#each ticks as time}<i style="left:{span > 0 ? time / span * 100 : 0}%"></i>{/each}
              {#if playheadLeft != null}<i class="playhead" style="left:{playheadLeft}%"></i>{/if}
              <span class="read-head"></span>
            </div>
            {#each speakers as voice, index (voice.key)}
              <div class="score-row" style="--voice:{voice.color};--order:{Math.min(index, 7)}">
                <span class="track-name" title={voice.label}><i class="voice-dot"></i>{voice.label}</span>
                <div class="track" data-speaker={voice.key}>
                  {#each lanes.get(voice.key) || [] as item, i (i)}
                    <button type="button" class="speech-block" class:lit={isLit(item)} style={position(item)}
                      title={blockLabel(voice.label, item)} aria-label={blockAria(voice.label, item)}
                      on:click={() => jumpTo(item.start)}></button>
                  {/each}
                </div>
              </div>
            {/each}
            {#if stats.unreliableTotal}
              <div class="score-row unreliable-row">
                <span class="track-name">{$t('participation.unreliable')}</span>
                <div class="track">
                  {#each stats.unreliable as item, i (i)}
                    <button type="button" class="speech-block unreliable" class:lit={isLit(item)} style={position(item)}
                      title={blockLabel($t('participation.unreliable'), item)}
                      aria-label={blockAria($t('participation.unreliable'), item)}
                      on:click={() => jumpTo(item.start)}></button>
                  {/each}
                </div>
              </div>
            {/if}
          </div>
          <div class="time-axis" aria-hidden="true">
            {#each ticks as time, i (i)}
              <span style="left:{span > 0 ? time / span * 100 : 0}%">{formatDuration(time)}</span>
            {/each}
          </div>
        </div>
        <p class="score-description hint">{$t('participation.timelineDescription')}</p>
      </figure>
    </div>

    {#if stats.unreliableTotal}
      <p class="unreliable-note hint">{$t('participation.unreliableNote', { count: numbers.format(stats.unreliableTotal) })}</p>
    {/if}
    {#if speakers.length}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions (A labelled read-only scroll region needs keyboard scrolling; Space must not start recording.) -->
      <div class="table-scroll" role="region" aria-label={$t('workspace.participation')} tabindex="0" on:keydown={readoutKeydown}>
        <table>
          <caption class="sr-only">{$t('workspace.participation')}</caption>
          <thead><tr>
            <th scope="col">{$t('participation.speaker')}</th><th scope="col">{$t('participation.share')}</th>
            <th scope="col">{$t('participation.time')}</th><th scope="col">{$t('participation.words')}</th>
            <th scope="col">{$t('participation.wpm')}</th>
            <th scope="col">{$t('participation.phrases')}</th><th scope="col">{$t('participation.avgPhrase')}</th>
          </tr></thead>
          <tbody>
            {#each speakers as voice (voice.key)}
              <tr style="--voice:{voice.color}">
                <th scope="row"><span class="table-name"><i class="voice-dot" aria-hidden="true"></i>{voice.label}</span></th>
                <td>{percentages.format(voice.share / 100)}</td><td>{formatDuration(voice.seconds)}</td>
                <td>{numbers.format(voice.words)}</td><td>{numbers.format(voice.wpm)}</td>
                <td>{numbers.format(voice.phrases)}</td><td>{formatDuration(voice.avgPhrase)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
    <details class="intervals" on:toggle={event => { showIntervals = event.currentTarget.open; }}>
      <summary>{$t('participation.timelineText')}</summary>
      {#if showIntervals}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions (The expanded text alternative is a keyboard-scrollable region, not a button.) -->
        <div class="interval-scroll" tabindex="0" role="region" aria-label={$t('participation.timelineText')} on:keydown={readoutKeydown}>
          <ol class="interval-list">
            {#each intervals as item, i (i)}
              <li>
                <button type="button" class="interval-time" title={jumpHint()} on:click={() => jumpTo(item.start)}
                >{formatDuration(item.start)} – {formatDuration(item.end)}</button>
                <span class="interval-name">{labels.get(item.key) || item.key}</span>
                {#if item.unreliable}<span class="interval-warning">{$t('participation.unreliable')}</span>{/if}
              </li>
            {/each}
          </ol>
        </div>
      {/if}
    </details>
  {/if}
</section>

<style>
  /* Inline-size containment has no intrinsic width; fill the workspace's flex pane. */
  .participation { --talk-me: var(--me-color); --talk-them: var(--them-color); flex: 1; container-type: inline-size; display: flex; flex-direction: column; gap: 24px; height: 100%; min-width: 0; overflow-y: auto; padding: 24px; scrollbar-gutter: stable; }
  .participation > :global(*) { flex-shrink: 0; }
  .overview-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
  h2 { margin: 9px 0 0; font-size: clamp(20px, 2.3vw, 28px); font-weight: 500; letter-spacing: var(--tracking-head); line-height: 1.25; }
  h3, figcaption { margin: 0; }
  .moments { display: flex; flex-direction: column; gap: 10px; }
  .moment-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; }
  .moment { min-width: 0; display: flex; flex-direction: column; gap: 3px; padding: 10px 12px 9px; border: 1px solid var(--border); border-radius: var(--radius-md); text-align: left; color: inherit; }
  button.moment { appearance: none; background: transparent; font: inherit; cursor: pointer; }
  button.moment:hover { background: var(--surface-subtle); border-color: var(--text-dim); }
  button.moment:active { border-color: var(--accent-ink); }
  .moment-label { font: 500 var(--font-size-caption)/1.4 var(--font-mono); color: var(--text-dim); overflow-wrap: anywhere; }
  .moment-value { font: 500 var(--font-size-subheading)/1.3 var(--font-mono); font-variant-numeric: tabular-nums; }
  .moment-sub { font: var(--font-size-caption)/1.4 var(--font-mono); font-variant-numeric: tabular-nums; color: var(--text-dim); overflow-wrap: anywhere; }
  .score-layout { display: grid; grid-template-columns: minmax(220px, .72fr) minmax(0, 1.28fr); gap: 28px; }
  .balance { min-width: 0; display: flex; flex-direction: column; }
  .balance-voices { display: flex; flex-direction: column; gap: 22px; padding: 25px 0 16px; }
  .voice-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
  .voice-name { min-width: 0; display: flex; align-items: baseline; gap: 8px; overflow-wrap: anywhere; font-size: var(--font-size-subheading); font-weight: 500; }
  .voice-dot { display: inline-block; flex: 0 0 7px; width: 7px; height: 7px; border-radius: 50%; background: var(--voice); }
  .share-value { flex: 0 0 auto; font: 500 26px/1.15 var(--font-mono); letter-spacing: -.055em; }
  .balance-track { height: 10px; margin-top: 11px; position: relative; border-radius: 2px; background: var(--surface-chip); }
  .balance-fill { display: block; position: relative; width: var(--share); height: 100%; background: var(--voice); border-radius: 2px; transform-origin: left; }
  .balance-fill::after { content: ''; position: absolute; right: 0; top: -3px; bottom: -3px; width: 2px; background: var(--voice); }
  .voice-time { margin-top: 7px; font: var(--font-size-caption)/1.5 var(--font-mono); color: var(--text-dim); }
  .share-basis { margin: auto 0 0; padding-top: 8px; line-height: 1.6; }
  .score { min-width: 0; margin: 0; padding: 18px 20px 14px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev-2); }
  .score-sheet { margin-top: 22px; transform-origin: center bottom; }
  .score-rows { position: relative; min-height: 116px; display: flex; flex-direction: column; justify-content: center; }
  .grid-lines { position: absolute; inset: 0 0 0 94px; pointer-events: none; overflow: hidden; }
  .grid-lines > i { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--border); }
  .grid-lines > i.playhead { border-left: none; width: 2px; margin-left: -1px; background: var(--accent); box-shadow: 0 0 10px 2px rgba(var(--accent-rgb), .25); }
  .read-head { position: absolute; top: 0; bottom: 0; left: 0; width: 1px; opacity: 0; background: var(--accent-ink); box-shadow: 0 0 16px 4px rgba(var(--accent-rgb), .16); }
  .score-row { display: grid; grid-template-columns: 82px minmax(0, 1fr); gap: 12px; align-items: center; min-height: 48px; position: relative; }
  .track-name { min-width: 0; font-size: var(--font-size-caption); line-height: 1.5; overflow-wrap: anywhere; display: flex; gap: 6px; align-items: baseline; }
  .track-name .voice-dot { width: 5px; height: 5px; flex-basis: 5px; }
  .track { height: 22px; position: relative; background: var(--surface-subtle); border-radius: 2px; }
  .speech-block { position: absolute; top: 1px; bottom: 1px; min-width: 1px; appearance: none; padding: 0; border: 0; background: var(--voice); border-radius: 2px; opacity: .85; cursor: pointer; font: inherit; transition: opacity var(--dur-fast), box-shadow var(--dur-fast); }
  .speech-block:hover { opacity: 1; box-shadow: 0 0 0 1px var(--text); }
  .speech-block:focus-visible { opacity: 1; outline: 2px solid var(--accent-ink); outline-offset: 1px; z-index: 1; }
  .speech-block.lit { opacity: 1; box-shadow: 0 0 0 1px var(--text), 0 0 0 3px rgba(var(--accent-rgb), .3); }
  .unreliable-row { color: var(--warning-text); --order: 0; }
  .unreliable { background: repeating-linear-gradient(45deg, transparent 0 4px, var(--warning-text) 4px 6px); border: 1px dashed var(--warning-text); opacity: .8; }
  .time-axis { position: relative; height: 19px; margin: 12px 0 0 94px; font: var(--font-size-micro)/1.4 var(--font-mono); color: var(--text-dim); }
  .time-axis span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
  .time-axis span:first-child { transform: none; }
  .time-axis span:last-child { transform: translateX(-100%); }
  .score-description { margin: 14px 0 0; padding-top: 12px; border-top: 1px solid var(--border); line-height: 1.6; }
  .unreliable-note { margin: -8px 0 0; color: var(--warning-text); }
  /* The readout is a card like the score above it: framed, rounded, on the
     elevated surface, with inner air so no column kisses the border. */
  .table-scroll { min-width: 0; overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev-2); padding: 4px 10px 6px; }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td { text-align: right; vertical-align: middle; padding: 15px 12px; }
  thead th { color: var(--text-dim); font-size: var(--font-size-caption); font-weight: 500; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th:first-child { text-align: left; }
  /* Numeric cells never wrap, so auto layout can only give spare width to
     the speaker column — no mid-table void, no columns past the right edge. */
  td:not(:first-child) { white-space: nowrap; }
  tbody th { font-size: var(--font-size-body); font-weight: 500; }
  td { font: var(--font-size-control)/1.5 var(--font-mono); }
  tbody tr + tr { border-top: 1px solid var(--surface-chip); }
  tbody tr:hover { background: var(--surface-subtle); }
  .table-name { display: flex; align-items: baseline; gap: 8px; overflow-wrap: anywhere; }
  .intervals { margin-top: -8px; }
  summary { width: fit-content; max-width: 100%; min-height: 30px; padding: 6px 2px; cursor: pointer; color: var(--text-dim); font-size: var(--font-size-caption); border-radius: 3px; }
  summary:hover { color: var(--text); }
  summary:active { color: var(--accent-ink); }
  .interval-scroll { max-height: 240px; overflow-y: auto; margin-top: 10px; padding-right: 8px; }
  .interval-list { margin: 0; padding: 0; list-style: none; }
  .interval-list li { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; padding: 8px 0; border-bottom: 1px solid var(--border); font-size: var(--font-size-caption); }
  .interval-time { padding: 0; border: 0; background: none; cursor: pointer; border-radius: 3px; font-family: var(--font-mono); font-variant-numeric: tabular-nums; color: var(--text-dim); }
  .interval-time:hover { color: var(--accent-ink); }
  .interval-time:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
  .interval-name { overflow-wrap: anywhere; }
  .interval-warning { color: var(--warning-text); }
  .table-scroll:focus-visible, summary:focus-visible, .interval-scroll:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 3px; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
  :global([data-theme='light']) .speech-block:not(.unreliable), :global([data-theme='light']) .balance-fill { box-shadow: inset 0 0 0 1px var(--text-dim); }
  @container (max-width: 660px) {
    .score-layout { grid-template-columns: minmax(0, 1fr); gap: 22px; }
    .balance-voices { padding: 18px 0 10px; gap: 16px; }
    .share-value { font-size: 23px; }
    .score { padding: 16px; }
    /* The table is width-100 with unwrapping numeric cells; tight padding is
       all a narrow pane needs for every column to stay readable in place. */
    th, td { padding: 13px 8px; }
  }
  @container (max-width: 380px) {
    .score-row { grid-template-columns: 62px minmax(0, 1fr); gap: 8px; }
    .grid-lines { left: 70px; }
    .time-axis { margin-left: 70px; }
    .time-axis span:not(:first-child):not(:last-child) { display: none; }
    th, td { padding: 11px 5px; }
    thead th { font-size: var(--font-size-micro); }
  }
  .revealing .score-sheet { animation: score-open 950ms cubic-bezier(.16, 1, .3, 1) both; }
  /* Animate one clip per lane, not a compositor layer per transcript segment. */
  .revealing .track { animation: track-open 1550ms cubic-bezier(.3, 0, .2, 1) calc(150ms + var(--order, 0) * 70ms) both; }
  .revealing .read-head { animation: score-read 2150ms cubic-bezier(.3, 0, .2, 1) both; }
  .revealing .balance-fill { animation: balance-open 1300ms cubic-bezier(.16, 1, .3, 1) calc(350ms + var(--order) * 85ms) both; }
  @keyframes score-open { from { transform: perspective(800px) rotateX(-30deg) translateY(16px); } to { transform: none; } }
  @keyframes track-open { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0); } }
  @keyframes score-read { 0% { left: 0; opacity: 0; } 12% { opacity: .8; } 85% { opacity: .6; } 100% { left: 100%; opacity: 0; } }
  @keyframes balance-open { 0% { transform: scaleX(0); } 70% { transform: scaleX(1) scaleY(1.25); } 100% { transform: none; } }
  :global(.motion-off) .score-sheet, :global(.motion-off) .track,
  :global(.motion-off) .read-head, :global(.motion-off) .balance-fill { animation: none !important; }
  :global(.motion-off) .speech-block { transition: none; }
  @media (prefers-reduced-motion: reduce) {
    .score-sheet, .track, .read-head, .balance-fill { animation: none !important; }
    .speech-block { transition: none; }
  }
</style>
