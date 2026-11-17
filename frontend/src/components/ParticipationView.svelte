<script>
  import { onMount, onDestroy } from 'svelte';
  import { BarChart3 } from 'lucide-svelte';
  import EmptyState from './EmptyState.svelte';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { buildParticipation, participationColor } from '../lib/talktime.js';
  import { meetingParts, speechByPart } from '../lib/meeting-map.js';
  import { formatDuration, _hhmmss } from '../lib/format.js';
  import { settings, themName, currentMeeting, transcript, meetingTab, analysis } from '../lib/store.js';
  import { audioAvailable, requestAudioSeek, playbackPosition, playbackPlaying } from '../lib/audio.js';
  import { goToTranscript } from '../lib/meeting.js';

  // Read-only projection; the reducer, bridge, prompts and exports are unchanged.
  // Built for the side rail beside the transcript: who spoke when already
  // lives on the meeting map under the canvas, so this view answers the
  // other questions — how the talk was split, how it moved chapter by
  // chapter, and the notable moments.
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
  $: voiceByKey = new Map(speakers.map(voice => [voice.key, voice]));
  $: percentages = new Intl.NumberFormat($locale, { style: 'percent', maximumFractionDigits: 1 });
  $: wholePercent = new Intl.NumberFormat($locale, { style: 'percent', maximumFractionDigits: 0 });
  $: numbers = new Intl.NumberFormat($locale, { maximumFractionDigits: 0 });
  $: labels = new Map($transcript.filter(Boolean).map(segment => [
    segment.speaker_id || segment.speaker || 'unknown',
    nameFor({ role: segment.speaker, speakerId: segment.speaker_id,
      speakerName: segment.speaker_name }, $t, $settings.me_name, $themName),
  ]));
  $: intervals = [...stats.ribbon.map(item => ({ ...item, unreliable: false })),
    ...stats.unreliable.map(item => ({ ...item, unreliable: true }))].sort((a, b) => a.start - b.start);

  // Speakers are the columns: two to four voices fit the rail, and every
  // metric compares across one row.
  $: metrics = [
    { key: 'share', label: $t('participation.share'), title: $t('participation.shareBasis'),
      value: voice => percentages.format(voice.share / 100), score: voice => voice.share },
    { key: 'time', label: $t('participation.time'), value: voice => formatDuration(voice.seconds), score: voice => voice.seconds },
    { key: 'words', label: $t('participation.words'), value: voice => numbers.format(voice.words), score: voice => voice.words },
    { key: 'wpm', label: $t('participation.wpm'), value: voice => numbers.format(voice.wpm), score: voice => voice.wpm },
    { key: 'phrases', label: $t('participation.phrases'), value: voice => numbers.format(voice.phrases), score: voice => voice.phrases },
    { key: 'avg', label: $t('participation.avgPhraseLong'), value: voice => formatDuration(voice.avgPhrase), score: voice => voice.avgPhrase },
  ];
  function leader(metric, voices) {
    if (voices.length < 2) return null;
    const sorted = [...voices].sort((a, b) => metric.score(b) - metric.score(a));
    return metric.score(sorted[0]) > metric.score(sorted[1]) ? sorted[0].key : null;
  }

  // Chapter by chapter (equal slices without an analysis): who held the
  // floor in each part, drawn against the part's length so silence shows.
  $: parts = meetingParts($analysis?.chapters, stats.meetingSeconds);
  $: partRows = speakers.length ? speechByPart(stats.ribbon, parts.parts) : [];
  $: partOrder = new Map(speakers.map((voice, index) => [voice.key, index]));
  function orderedVoices(part) {
    return [...part.voices].sort((a, b) => (partOrder.get(a.key) ?? 99) - (partOrder.get(b.key) ?? 99));
  }
  function partTitle(part) {
    return part.title || `${formatDuration(part.start)} – ${formatDuration(part.end)}`;
  }
  $: currentPart = $audioAvailable && Number.isFinite($playbackPosition) && ($playbackPlaying || $playbackPosition > 0)
    ? partRows.find(part => $playbackPosition >= part.start && $playbackPosition < part.end) || null
    : null;

  // One jump affordance for the whole view: with saved source audio the
  // shared player seeks there and keeps playing; without it the transcript
  // opens on the matching line — the same reveal the summary rows use.
  function jumpTo(start) {
    if ($audioAvailable) requestAudioSeek(start);
    else goToTranscript({ timestamp: _hhmmss(start) });
  }
  function jumpHint() {
    return $t($audioAvailable ? 'participation.playHint' : 'participation.showInTranscript');
  }
  $: momentItems = (() => {
    const records = stats.records;
    if (!records) return [];
    const labelOf = (key) => voiceByKey.get(key)?.label || labels.get(key) || key;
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
      <div class="eyebrow accent">{$t('workspace.participation')}</div>
      <h2>{$t('participation.headLine', { talk: formatDuration(stats.speechSeconds), total: formatDuration(stats.meetingSeconds) })}</h2>
      {#if speakers.length}
        <div class="balance" aria-hidden="true">
          {#each speakers as voice, index (voice.key)}
            <span class="balance-part" style="--voice:{voice.color};width:{voice.share}%;--order:{Math.min(index, 7)}"></span>
          {/each}
        </div>
        <ul class="legend">
          {#each speakers as voice (voice.key)}
            <li style="--voice:{voice.color}">
              <i class="voice-dot" aria-hidden="true"></i>
              <span class="legend-name">{voice.label}</span>
              <span class="share-value">{percentages.format(voice.share / 100)}</span>
            </li>
          {/each}
        </ul>
      {:else}
        <p class="hint">{$t('participation.noReliable')}</p>
      {/if}
    </header>

    {#if speakers.length}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions (A labelled read-only scroll region needs keyboard scrolling; Space must not start recording.) -->
      <div class="table-scroll" role="region" aria-label={$t('workspace.participation')} tabindex="0" on:keydown={readoutKeydown}>
        <table>
          <caption class="sr-only">{$t('workspace.participation')}</caption>
          <thead><tr>
            <td class="corner"></td>
            {#each speakers as voice (voice.key)}
              <th scope="col" style="--voice:{voice.color}"><span class="table-name"><i class="voice-dot" aria-hidden="true"></i>{voice.label}</span></th>
            {/each}
          </tr></thead>
          <tbody>
            {#each metrics as metric (metric.key)}
              <tr>
                <th scope="row" title={metric.title}>{metric.label}</th>
                {#each speakers as voice (voice.key)}
                  <td class:lead={leader(metric, speakers) === voice.key} style="--voice:{voice.color}">{metric.value(voice)}</td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}

    {#if partRows.length}
      <section class="parts" aria-labelledby="participation-parts">
        <h3 id="participation-parts" class="eyebrow">{$t(parts.kind === 'chapters' ? 'participation.byChapter' : 'participation.byPart')}</h3>
        <ol class="part-list">
          {#each partRows as part, index (part.number)}
            <li>
              <button type="button" class="part" class:current={currentPart === part} title={jumpHint()} on:click={() => jumpTo(part.start)}>
                <span class="part-head">
                  <span class="part-title">{partTitle(part)}</span>
                  <span class="part-time">{formatDuration(part.length)}</span>
                </span>
                <span class="part-track" aria-hidden="true" style="--order:{Math.min(index, 7)}">
                  {#each orderedVoices(part) as voice (voice.key)}
                    <span class="part-fill" style="--voice:{voiceByKey.get(voice.key)?.color || 'var(--text-dim)'};width:{voice.fraction * 100}%"></span>
                  {/each}
                </span>
                {#if part.lead}
                  <span class="part-lead" style="--voice:{voiceByKey.get(part.lead.key)?.color || 'var(--text-dim)'}">
                    <i class="voice-dot" aria-hidden="true"></i>{voiceByKey.get(part.lead.key)?.label || labels.get(part.lead.key) || part.lead.key}
                    <span class="part-share">{wholePercent.format(part.lead.share)}</span>
                  </span>
                {:else}
                  <span class="part-lead quiet">—</span>
                {/if}
              </button>
            </li>
          {/each}
        </ol>
      </section>
    {/if}

    {#if momentItems.length}
      <section class="moments" aria-labelledby="participation-moments">
        <h3 id="participation-moments" class="eyebrow">{$t('participation.moments')}</h3>
        <ul class="moment-list">
          {#each momentItems as moment (moment.key)}
            <li>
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
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    {#if stats.unreliableTotal}
      <p class="unreliable-note hint">{$t('participation.unreliableNote', { count: numbers.format(stats.unreliableTotal) })}</p>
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
  .participation {
    --talk-me: var(--me-color); --talk-them: var(--them-color);
    flex: 1; container-type: inline-size; display: flex; flex-direction: column; gap: 22px;
    height: 100%; min-width: 0; overflow-y: auto; padding: 20px 18px; scrollbar-gutter: stable;
  }
  .participation > :global(*) { flex-shrink: 0; width: min(100%, 720px); margin-inline: auto; }
  h2 { margin: 7px 0 0; font-size: var(--font-size-heading); font-weight: 500; letter-spacing: var(--tracking-head); line-height: 1.25; }
  h3 { margin: 0 0 8px; }
  .voice-dot { display: inline-block; flex: 0 0 7px; width: 7px; height: 7px; border-radius: 50%; background: var(--voice); }

  /* One bar for the whole split of the talk, then the legend under it. */
  .balance { height: 10px; margin-top: 14px; display: flex; gap: 2px; overflow: hidden; border-radius: 3px; background: var(--surface-chip); }
  .balance-part { display: block; min-width: 2px; height: 100%; background: var(--voice); transform-origin: left; }
  .legend { margin: 9px 0 0; padding: 0; list-style: none; display: flex; flex-wrap: wrap; gap: 4px 16px; }
  .legend li { min-width: 0; display: flex; align-items: baseline; gap: 7px; }
  .legend .voice-dot { align-self: center; }
  .legend-name { min-width: 0; overflow-wrap: anywhere; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--voice); }
  .share-value { font: 500 var(--font-size-body)/1.3 var(--font-mono); font-variant-numeric: tabular-nums; }

  /* The comparison readout: speakers as columns, metrics as rows. */
  .table-scroll { min-width: 0; overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev-2); padding: 2px 4px; }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td { padding: 8px 10px; text-align: right; vertical-align: baseline; }
  thead th { font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); color: var(--voice); border-bottom: 1px solid var(--border); }
  .table-name { display: inline-flex; align-items: baseline; justify-content: flex-end; gap: 6px; overflow-wrap: anywhere; text-align: right; }
  .table-name .voice-dot { align-self: center; }
  tbody th { text-align: left; color: var(--text-dim); font-size: var(--font-size-control); font-weight: 400; white-space: nowrap; }
  td { font: var(--font-size-control)/1.5 var(--font-mono); white-space: nowrap; color: var(--text); }
  td.lead { color: var(--voice); font-weight: 600; }
  tbody tr + tr { border-top: 1px solid var(--surface-chip); }
  tbody tr:hover { background: var(--surface-subtle); }
  .corner { width: 40%; }

  /* Chapter by chapter: each part's length is the track, colored speech
     inside it, the empty rest is silence. */
  .part-list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 2px; }
  .part {
    width: 100%; padding: 8px 8px 9px; display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px 12px; align-items: center;
    border: 1px solid transparent; border-radius: var(--radius-sm); background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer;
  }
  .part:hover { background: var(--surface-subtle); }
  .part:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
  .part.current { border-color: rgba(var(--accent-rgb), 0.45); background: rgba(var(--accent-rgb), 0.07); }
  .part-head { grid-column: 1 / -1; min-width: 0; display: flex; align-items: baseline; gap: 10px; }
  .part-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-control); }
  .part-time { flex: 0 0 auto; color: var(--text-dim); font: var(--font-size-caption)/1.4 var(--font-mono); font-variant-numeric: tabular-nums; }
  .part-track { height: 7px; display: flex; gap: 1px; overflow: hidden; border-radius: 2px; background: var(--surface-chip); }
  .part-fill { display: block; height: 100%; background: var(--voice); }
  .part-lead { min-width: 0; display: inline-flex; align-items: baseline; gap: 6px; color: var(--voice); font-size: var(--font-size-caption); white-space: nowrap; }
  .part-lead .voice-dot { width: 6px; height: 6px; flex-basis: 6px; align-self: center; }
  .part-lead.quiet { color: var(--text-dim); }
  .part-share { color: var(--text); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }

  /* Notable moments as one compact list, every timed row a jump. */
  .moment-list { margin: 0; padding: 0; list-style: none; border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; }
  .moment-list li + li { border-top: 1px solid var(--surface-chip); }
  .moment {
    width: 100%; padding: 9px 12px; display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 1px 12px;
    color: inherit; text-align: left;
  }
  button.moment { appearance: none; border: 0; border-radius: 0; background: transparent; font: inherit; cursor: pointer; }
  button.moment:hover { background: var(--surface-subtle); }
  button.moment:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: -2px; }
  .moment-label { font-size: var(--font-size-control); overflow-wrap: anywhere; }
  .moment-value { grid-row: 1 / span 2; grid-column: 2; align-self: center; font: 500 var(--font-size-subheading)/1.3 var(--font-mono); font-variant-numeric: tabular-nums; }
  .moment-sub { font: var(--font-size-caption)/1.4 var(--font-mono); font-variant-numeric: tabular-nums; color: var(--text-dim); overflow-wrap: anywhere; }

  .unreliable-note { margin: -8px 0 0; color: var(--warning-text); }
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
  :global([data-theme='light']) .balance-part, :global([data-theme='light']) .part-fill { box-shadow: inset 0 0 0 1px var(--text-dim); }
  /* One column everywhere (capped at 720 px in a wide tab pane); the rail
     only tightens the cells. */
  @container (max-width: 660px) {
    .participation { gap: 20px; }
    th, td { padding: 7px 8px; }
  }
  @container (max-width: 340px) {
    .corner { width: auto; }
    th, td { padding: 6px 5px; }
    .part-lead { font-size: var(--font-size-micro); }
  }
  .revealing .balance-part { animation: balance-open 1100ms cubic-bezier(.16, 1, .3, 1) calc(150ms + var(--order) * 90ms) both; }
  /* Animate one clip per part track, not a layer per speech span. */
  .revealing .part-track { animation: track-open 1200ms cubic-bezier(.3, 0, .2, 1) calc(300ms + var(--order, 0) * 70ms) both; }
  @keyframes track-open { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0); } }
  @keyframes balance-open { 0% { transform: scaleX(0); } 100% { transform: none; } }
  :global(.motion-off) .balance-part, :global(.motion-off) .part-track { animation: none !important; }
  @media (prefers-reduced-motion: reduce) {
    .balance-part, .part-track { animation: none !important; }
  }
</style>
