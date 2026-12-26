<script>
  // Conversation disc — the record transport of the recorder.
  // A record plate whose centre label is the Start/Stop button with the
  // clock. During capture a needle travels the ring and leaves a continuous
  // trace of who spoke when: the microphone outward, system sound inward,
  // silence as a hairline. The whole meeting always fits one turn — when the
  // needle completes it, the trace folds to half and the rim scale doubles.
  // Before Start the recorder opens a sound check. Each open channel drives
  // a travelling wave. During capture only the unused arc carries waves.
  // `compact` is the small transport of the live-text layout: the whole disc
  // is the button and the clock sits beside it.
  // A connected headset puts headphones on the disc; their lights say what is
  // really listened to (lib/disc-headset.js).
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { ArrowDownToLine, Ban, KeyRound, Loader2, RotateCcw, Square } from 'lucide-svelte';
  import { buildDiscPlate, EDGE, LABEL } from '../lib/disc-plate.js';
  import {
    CUP_NUMERAL, HEADSET_SIDE_COMPACT, HEADSET_TOP, HEADSET_TOP_COMPACT, advanceHeadset,
    buildHeadset, createHeadset, drawHeadset, headsetMoves, headsetPose,
  } from '../lib/disc-headset.js';
  import { createDiscMembrane } from '../lib/disc-membrane.js';
  import { advanceDiscWave, createDiscWave, discWaveHeight, WAVE_POINTS } from '../lib/disc-wave.js';
  import {
    DISC_SLOTS, advanceDiscTrace, createDiscTrace, discLevel, discTracePosition,
    loadDiscEnvelope, resetDiscTrace,
  } from '../lib/disc-trace.js';

  export let capturing = false;
  export let paused = false;
  export let busy = false;
  export let saveError = false;
  export let disabled = false;
  export let title = '';
  export let ariaLabel = '';
  export let meLabel = '';
  export let themLabel = '';
  // Real signal, 0..1. `themLevel` is ignored for one-channel captures.
  export let meLevel = 0;
  export let themLevel = 0;
  // Relative frequency weights. Older hosts supply levels alone.
  export let meSpectrum = null;
  export let themSpectrum = null;
  export let twoChannel = true;
  // The sound check is open before Start: a contour shows real sound for
  // each channel whose probe opened.
  export let listening = false;
  export let listeningThem = false;
  // What is wrong with a channel, shown in its legend instead of the device
  // name: `{ text, tone: 'warn' | 'danger' }`, or null while it is fine.
  export let meNote = null;
  export let themNote = null;
  // One short line below the legend: `{ text, action }`, or null. `action`
  // labels a button that asks the host to `accept`.
  export let note = null;
  // Full device names behind the legend's words.
  export let meTitle = '';
  export let themTitle = '';
  // What the disc wears: `{ worn, boom, voice, sound }`, null until known.
  export let headset = null;
  // Capture seconds at which the recording moved to the headset or away.
  export let marks = [];
  // False while the host window is hidden: changes then apply unseen.
  export let shown = true;
  // Backend capture clock in seconds; the needle follows it between ticks.
  export let elapsed = 0;
  // The clock text the centre shows (already formatted by the host).
  export let readout = '00:00:00';
  // Meeting name engraved around the label; empty leaves the ring clean.
  export let engraving = '';
  // A model is loading with no progress to report: a pilot light circles
  // the ring, and a flash marks the moment it is ready.
  export let warming = false;
  // Small transport for the live-text layout.
  export let compact = false;
  // Synthetic conversation instead of the real signal (design preview).
  export let demo = false;
  // Decorative motion off: contours hold still, the trace still updates.
  export let reduced = false;
  // Seconds one turn of the needle covers before the trace folds.
  export let revolution = 300;
  // Before Start: false while the next Start could not transcribe. The label
  // then names what is missing instead of the clock, a click asks the host
  // to point at the readiness row (`blocked`), and the sound check still
  // shows real sound so the microphone can be judged before any download.
  export let ready = true;
  // What the not-ready label shows: 'download' | 'downloading' | 'key' | 'blocked'.
  export let face = '';
  // Short text under the glyph (a size, a share, a word).
  export let faceText = '';
  // A setup download in flight: 0..1 fills the baseline, -1 circles a pilot.
  export let setupProgress = null;

  const dispatch = createEventDispatcher();
  const SLOTS = DISC_SLOTS;
  const TAU = Math.PI * 2;
  const TOP = -Math.PI / 2;
  // Radii as shares of half the canvas; the plate itself ends at EDGE and
  // the rim numerals sit in the margin outside it.
  const BASE = 0.665;
  const GAP = 0.008;
  const OUT = 0.185;
  const IN = 0.165;
  const ENGRAVE = 0.437;
  const NUMERAL = 0.957;
  // The canvas reaches past the big disc by up to this share of its width on
  // each side, so the side numerals stand beside their rim mark.
  const SIDE = 0.1;
  const IGNITE = 0.85;    // seconds of the Start transition
  const SETTLE = 1.1;     // seconds of the Stop sweep
  const FLASH = 0.7;      // seconds of the "ready" flash
  const PRINT_HOLD = 14;  // seconds the finished print stays before sleep
  const REST = 0.02;      // drawn level below which a contour moves < 1 px
  const CALM_GAP = 100;   // ms between paints while nothing needs more
  // A calm loop wakes this long before its paint is due, so a late timer
  // still catches the right frame.
  const NAP_MARGIN = 12;

  let wrap;
  let block;
  let canvas;
  let ctx;
  let size = 0;
  let pad = 0;      // device pixels of canvas beside the plate's square
  let head = 0;     // device pixels of canvas above it, for the headband
  let clipHost = null;
  let dpr = 1;
  let plate = null;
  let angle = 0;
  let spin = 0;
  const micWave = createDiscWave(1);
  const systemWave = createDiscWave(-1);
  const membranes = new Map();
  let colors = {};
  let raf = 0;
  let napTimer = 0;       // sleeps between two calm paints
  let signal = 0;         // loudest drawn level of the last step
  let focused = typeof document === 'undefined' || document.hasFocus();
  let lamps = {};
  let lastPaint = 0;
  let clock = 0;
  let lastStamp = 0;
  let observer;
  let themeObserver;

  // Both rings, the captured seconds and the seconds one turn covers.
  const trace = createDiscTrace(revolution);
  let syncedElapsed = 0;
  let spread = 1;         // 2 → 1 while a fold eases in
  let hasPrint = false;
  let igniteT = IGNITE;   // seconds since Start
  let settleT = SETTLE;   // seconds since Stop
  let flashT = FLASH;     // seconds since the "ready" flash began
  let hearT = FLASH;      // seconds since the headphones came on
  const wear = createHeadset();
  let headsetKit = null;
  let printAge = 0;
  let wasCapturing = false;
  let wasWarming = false;
  let wasReady = ready;
  let me = 0;
  let them = 0;
  let meLamp = 0;
  let themLamp = 0;
  let demoReadout = '00:00:00';

  // Deterministic turn-taking so every preview run draws the same meeting.
  function makeTalk(seed) {
    let s = seed >>> 0;
    const rnd = () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296);
    let who = 'them';
    let until = 2.2;
    return (time) => {
      while (time >= until) {
        const r = rnd();
        if (who === 'gap') who = r < 0.5 ? 'me' : 'them';
        else if (r < 0.3) who = 'gap';
        else who = who === 'me' ? 'them' : 'me';
        until += who === 'gap' ? 0.5 + rnd() * 1.6 : 1.4 + rnd() * 5.5;
      }
      const syllable = Math.max(0, Math.sin(time * 21) * Math.sin(time * 6.7 + 1.1));
      const phrase = 0.55 + 0.45 * Math.sin(time * 1.9 + 0.4);
      const voice = 0.2 + 0.78 * syllable * phrase;
      return {
        me: who === 'me' ? voice : 0.012,
        them: who === 'them' ? voice * 0.92 : 0.01,
      };
    };
  }
  const talk = makeTalk(20261116);

  const clamp01 = (value) => Math.max(0, Math.min(1, value));
  const easeOut = (value) => 1 - Math.pow(1 - clamp01(value), 3);
  const two = (value) => String(value).padStart(2, '0');

  function clockText(seconds) {
    const whole = Math.max(0, Math.floor(seconds));
    return `${two(Math.floor(whole / 3600))}:${two(Math.floor((whole % 3600) / 60))}:${two(whole % 60)}`;
  }
  function scaleText(seconds) {
    const whole = Math.round(seconds);
    if (whole < 3600) return `${Math.floor(whole / 60)}:${two(whole % 60)}`;
    return `${Math.floor(whole / 3600)}:${two(Math.floor((whole % 3600) / 60))}:${two(whole % 60)}`;
  }

  function readColors() {
    const style = getComputedStyle(wrap);
    const get = (name, fallback) => style.getPropertyValue(name).trim() || fallback;
    colors = {
      meRgb: get('--me-rgb', '240, 165, 68'),
      themRgb: get('--them-rgb', '94, 176, 229'),
      record: get('--record-color', '#e5533d'),
      recordRgb: get('--record-rgb', '229, 83, 61'),
      accentRgb: get('--accent-rgb', '242, 179, 74'),
      pause: get('--pause-color', '#e8a33d'),
      bg: get('--bg', '#17140f'),
      elev: get('--bg-elev', '#201c16'),
      elev2: get('--bg-elev-2', '#29241c'),
      text: get('--text', '#efe8da'),
      dim: get('--text-dim', '#a79c8a'),
      border: get('--border', '#3a342a'),
      mono: get('--font-mono', 'monospace'),
      light: document.documentElement.dataset.theme === 'light',
    };
  }

  // The plate's square in device pixels; the canvas reaches past it.
  function plateSize() {
    return Math.round(size * dpr);
  }
  function buildStatic() {
    membranes.clear();
    headsetKit = null;
    plate = buildDiscPlate(plateSize(), dpr, colors, compact);
  }

  // CSS pixels the canvas may reach past each side of the big disc: SIDE of
  // its width, never past the nearest ancestor that clips horizontally.
  function sideRoom() {
    if (compact) return Math.ceil((size / 2) * HEADSET_SIDE_COMPACT);
    let room = size * SIDE;
    const box = wrap.getBoundingClientRect();
    for (let node = wrap.parentElement; node && node !== document.body; node = node.parentElement) {
      if (getComputedStyle(node).overflowX === 'visible') continue;
      // Its width can change while the clamped disc keeps its own.
      if (observer && clipHost !== node) {
        if (clipHost) observer.unobserve(clipHost);
        clipHost = node;
        observer.observe(node);
      }
      const left = node.getBoundingClientRect().left + node.clientLeft;
      room = Math.min(room, box.left - left, left + node.clientWidth - box.right);
      break;
    }
    return Math.max(0, Math.floor(room));
  }

  function resize() {
    if (!wrap || !canvas) return;
    const next = Math.round(wrap.clientWidth);
    if (!next) return;
    size = next;
    dpr = Math.min(2, window.devicePixelRatio || 1);
    const side = sideRoom();
    const above = Math.ceil((size / 2) * (compact ? HEADSET_TOP_COMPACT : HEADSET_TOP));
    pad = Math.round(side * dpr);
    head = Math.round(above * dpr);
    canvas.style.left = `${-side}px`;
    canvas.style.top = `${-above}px`;
    canvas.style.width = `${size + side * 2}px`;
    canvas.style.height = `${size + above}px`;
    canvas.width = plateSize() + pad * 2;
    canvas.height = plateSize() + head;
    ctx = canvas.getContext('2d');
    if (!ctx) return;
    readColors();
    buildStatic();
    paint();
  }

  // Writing a custom property restyles the block, so only a visible change does.
  function setLamp(name, value) {
    const text = Math.min(1, value * 1.5).toFixed(2);
    if (!block || lamps[name] === text) return;
    lamps[name] = text;
    block.style.setProperty(name, text);
  }

  function step(dt, realDt) {
    if (!reduced) clock += dt;
    const raw = demo
      ? talk(clock)
      : {
          me: capturing || listening ? discLevel(meLevel) : 0,
          them: (capturing || listeningThem) && twoChannel ? discLevel(themLevel) : 0,
        };
    if (!twoChannel) raw.them = 0;
    const ease = (now, target) => now + (target - now) * Math.min(1, dt * (target > now ? 26 : 9));
    me = ease(me, raw.me);
    them = ease(them, raw.them);
    // The string supplies its own attack and release. Keep its overshoot
    // separate from the metering and the history written under the needle.
    const still = reduced || compact || paused;
    advanceDiscWave(micWave, paused ? 0 : raw.me, dt, still || !(capturing || demo || listening), meSpectrum);
    advanceDiscWave(systemWave, paused ? 0 : raw.them, dt,
      still || !twoChannel || !(capturing || demo || listeningThem), themSpectrum);
    if (!reduced && !compact) {
      const speed = paused || (!capturing && hasPrint) ? 0
        : (capturing ? 0.65 : 0.13) + 0.72 * Math.max(me, them);
      spin += (speed - spin) * (1 - Math.exp(-dt * (speed > spin ? 5 : 2.4)));
      angle = (angle + spin * dt) % TAU;
    }
    meLamp = Math.max(me, meLamp - dt * 1.6);
    themLamp = Math.max(them, themLamp - dt * 1.6);
    signal = Math.max(me, them, micWave.peak, systemWave.peak);
    setLamp('--me-lamp', meLamp);
    setLamp('--them-lamp', themLamp);

    if (capturing && !wasCapturing) {
      trace.revolution = revolution;
      resetDiscTrace(trace);
      syncedElapsed = elapsed;
      spread = 1;
      hasPrint = true;
      printAge = 0;
      igniteT = reduced ? IGNITE : 0;
    }
    if (!capturing && wasCapturing) {
      printAge = 0;
      settleT = reduced ? SETTLE : 0;
    }
    wasCapturing = capturing;
    // The model finished loading: one flash says the transport is ready.
    if (wasWarming && !warming && !capturing && !reduced) flashT = 0;
    wasWarming = warming;
    // The missing model or key arrived: the same flash says Start works now.
    if (!wasReady && ready && !capturing && !reduced) flashT = 0;
    wasReady = ready;
    igniteT = Math.min(IGNITE, igniteT + dt);
    settleT = Math.min(SETTLE, settleT + dt);
    flashT = Math.min(FLASH, flashT + dt);
    hearT = Math.min(FLASH, hearT + dt);
    if (advanceHeadset(wear, headset, dt, reduced || !shown || document.hidden)) hearT = 0;
    spread += (1 - spread) * Math.min(1, dt * 4.5);
    if (spread < 1.002) spread = 1;

    if (capturing && !paused) {
      // The capture clock runs on real time even when paints are sparse; a
      // fresh backend tick corrects it when they drift apart. A few missed
      // paints take the current level, a longer blind stretch stays empty
      // until the host restores it.
      const tick = elapsed !== syncedElapsed ? elapsed : null;
      syncedElapsed = elapsed;
      const folds = advanceDiscTrace(trace, realDt, me, them, tick);
      // Each fold halves the picture: ease it in instead of jumping.
      for (let i = 0; i < folds; i += 1) spread = reduced ? 1 : spread * 2;
    } else if (!capturing && hasPrint) {
      printAge += dt;
      if (printAge > PRINT_HOLD) hasPrint = false;
    }
    if (demo) {
      const next = clockText(hasPrint ? trace.seconds : 0);
      if (next !== demoReadout) demoReadout = next;
    }
  }

  // One voice of the trace as a closed shape between the baseline and the
  // level contour, from the start of the turn up to the needle.
  function tracePath(W, hist, live, sign, upto, edgeOnly, fromSlot) {
    const reach = sign > 0 ? OUT : IN;
    const base = W * (BASE + sign * GAP);
    const turn = (TAU * spread) / SLOTS;
    const last = Math.min(SLOTS - 1, Math.floor(upto));
    const first = Math.max(0, fromSlot || 0);
    const value = (i) => {
      const a = hist[Math.max(0, i - 1)];
      const b = hist[i];
      const c = i + 1 <= last ? hist[i + 1] : b;
      return (a + b * 2 + c) / 4;
    };
    const radius = (v) => base + sign * W * reach * (0.012 + v * 0.988);
    ctx.beginPath();
    const startAngle = TOP + first * turn;
    if (edgeOnly) ctx.moveTo(Math.cos(startAngle) * radius(value(first)), Math.sin(startAngle) * radius(value(first)));
    else ctx.moveTo(Math.cos(startAngle) * base, Math.sin(startAngle) * base);
    for (let i = first; i <= last; i += 1) {
      const a = TOP + (i + 0.5) * turn;
      const r = radius(value(i));
      ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r);
    }
    const end = TOP + upto * turn;
    const tip = radius(live === null ? value(last) : Math.max(live, value(last) * 0.6));
    ctx.lineTo(Math.cos(end) * tip, Math.sin(end) * tip);
    if (edgeOnly) return;
    ctx.lineTo(Math.cos(end) * base, Math.sin(end) * base);
    ctx.arc(0, 0, base, end, startAngle, true);
    ctx.closePath();
  }

  function traceFill(rgb, fraction, alpha) {
    if (!ctx.createConicGradient) return `rgba(${rgb}, ${0.85 * alpha})`;
    // Older speech rests slightly dimmer; the part near the needle is fresh.
    const gradient = ctx.createConicGradient(TOP, 0, 0);
    const f = Math.max(0.002, Math.min(0.999, fraction));
    gradient.addColorStop(0, `rgba(${rgb}, ${0.5 * alpha})`);
    gradient.addColorStop(Math.max(0, f - 0.16), `rgba(${rgb}, ${0.62 * alpha})`);
    gradient.addColorStop(f, `rgba(${rgb}, ${0.98 * alpha})`);
    gradient.addColorStop(Math.min(1, f + 0.001), `rgba(${rgb}, ${0.5 * alpha})`);
    gradient.addColorStop(1, `rgba(${rgb}, ${0.5 * alpha})`);
    return gradient;
  }

  // Quadratic segments meet halfway between adjacent nodes. For a closed
  // strand, start halfway between the last point and the first so the join
  // at twelve has exactly the same curvature as the rest of the wave.
  function strandPath(wave, layer, base, reach, start) {
    const closed = start === null;
    const first = closed ? 0 : Math.floor(start);
    let prevX, prevY;
    for (let i = closed ? -1 : first; i <= WAVE_POINTS; i++) {
      const k = i < 0 ? WAVE_POINTS - 1 : i;
      const at = !closed && i === first ? start : k;
      const a = TOP + TAU * at / WAVE_POINTS;
      const r = base + reach * discWaveHeight(wave, k, layer, start);
      const x = Math.cos(a) * r;
      const y = Math.sin(a) * r;
      if (i === first) {
        if (closed) ctx.moveTo((prevX + x) / 2, (prevY + y) / 2);
        else ctx.moveTo(x, y);
      } else if (i > first) {
        ctx.quadraticCurveTo(prevX, prevY, (prevX + x) / 2, (prevY + y) / 2);
      }
      prevX = x;
      prevY = y;
    }
    if (closed) ctx.closePath();
    else ctx.lineTo(prevX, prevY);
  }

  // The baseline is a separate subpath for the fill only, so no closing
  // stroke cuts across the strands.
  function drawWave(W, wave, rgb, awake, alpha, from = null) {
    const live = from !== null;
    const sign = wave.direction;
    const base = W * (BASE + sign * GAP);
    const reach = W * (sign > 0 ? OUT : -IN);
    const tint = awake ? rgb : colors.light ? '120, 110, 96' : '167, 156, 138';
    const peak = awake ? wave.peak : 0;
    const attack = awake && wave.tonal && !compact && !reduced ? wave.attack : 0;
    const start = live ? from * WAVE_POINTS : null;
    if (live && (!peak || WAVE_POINTS - start < 3)) return;

    ctx.save();
    ctx.lineJoin = 'round';
    const strands = compact || reduced || !peak ? 1 : live ? 2 : 3;
    // At very low levels the contour alone already covers the ribbon.
    const liquid = strands > 1 && wave.tonal && peak * Math.abs(reach) > 2 * dpr;
    if (liquid && !membranes.has(wave)) {
      membranes.set(wave, createDiscMembrane(base, reach, tint, colors.light));
    }
    const paintSurface = liquid && membranes.get(wave);
    if (paintSurface) {
      ctx.globalAlpha = alpha * clamp01(peak * 5) * (live ? 0.68 : 1);
      paintSurface(ctx, wave, start);
    }
    const glow = `rgba(${tint}, ${colors.light ? 0.35 : 0.86})`;
    for (let layer = strands - 1; layer >= 0; layer--) {
      const bright = layer === 0;
      ctx.globalAlpha = alpha * (live || !bright ? clamp01(peak * 8) : awake ? 1 : 0.45);
      ctx.beginPath();
      if (!peak || reduced || compact) {
        ctx.arc(0, 0, base + reach * peak, 0, TAU);
      } else {
        strandPath(wave, layer, base, reach, start);
      }
      const width = live ? 1.25 : paintSurface ? 1.5 : 1.8;
      ctx.lineWidth = dpr * (bright && !compact ? width + attack * 0.65 : 1);
      ctx.strokeStyle = `rgba(${tint}, ${bright ? 0.96 : layer === 1 ? 0.68 : 0.42})`;
      if (bright && awake && !compact) {
        ctx.shadowBlur = (live ? 4 : 6 + peak * 5 + attack * 5) * dpr;
        ctx.shadowColor = glow;
        if (peak && !colors.light) {
          const crest = ctx.createRadialGradient(0, 0, base, 0, 0, base + reach);
          crest.addColorStop(0.35, `rgb(${tint})`);
          crest.addColorStop(1 - 0.28 * attack, colors.text);
          ctx.strokeStyle = crest;
        }
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
      if (live || peak === 0 || (bright && paintSurface)) continue;
      ctx.moveTo(base, 0);
      ctx.arc(0, 0, base, 0, TAU);
      if (bright) {
        const light = ctx.createRadialGradient(0, 0, base, 0, 0, base + reach);
        light.addColorStop(0, `rgba(${tint}, ${0.08 + attack * 0.14})`);
        light.addColorStop(1, `rgba(${tint}, ${0.56 + attack * 0.20})`);
        ctx.fillStyle = light;
      } else {
        ctx.fillStyle = `rgba(${tint}, ${paintSurface ? 0.07 : 0.105})`;
      }
      ctx.fill('evenodd');
    }
    ctx.restore();
  }

  function drawWaves(W, alpha, from = null) {
    drawWave(W, micWave, colors.meRgb, capturing || demo || listening, alpha, from);
    if (twoChannel) drawWave(W, systemWave, colors.themRgb, capturing || demo || listeningThem, alpha, from);
  }

  function drawTrace(W, alpha, upto) {
    const fraction = (upto / SLOTS) * spread;
    const voices = [[1, trace.me, me, colors.meRgb]];
    if (twoChannel) voices.push([-1, trace.them, them, colors.themRgb]);
    for (const [sign, hist, level, rgb] of voices) {
      const live = capturing && !paused ? level : null;
      tracePath(W, hist, live, sign, upto, false, 0);
      ctx.fillStyle = traceFill(rgb, fraction, alpha);
      ctx.fill();
      // Glowing fresh edge just behind the needle.
      if (capturing) {
        tracePath(W, hist, live, sign, upto, true, Math.floor(upto) - 26);
        ctx.strokeStyle = `rgba(${rgb}, ${alpha})`;
        ctx.lineWidth = 1.5 * dpr;
        ctx.lineJoin = 'round';
        ctx.shadowColor = `rgba(${rgb}, 0.9)`;
        ctx.shadowBlur = 12 * dpr;
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
    }
  }

  function drawArcText(W, text) {
    const value = String(text || '').trim().toUpperCase();
    if (!value) return;
    const fontPx = Math.max(8 * dpr, W * 0.044);
    ctx.font = `600 ${fontPx}px ${colors.mono}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const radius = W * ENGRAVE;
    const tracking = fontPx * 0.16;
    const limit = Math.PI * 0.92 * radius;
    let chars = Array.from(value);
    const widthOf = (list) => list.reduce((sum, ch) => sum + ctx.measureText(ch).width + tracking, 0);
    while (chars.length > 4 && widthOf(chars) > limit) chars = chars.slice(0, -1);
    if (chars.length < Array.from(value).length) chars = [...chars.slice(0, -1), '…'];
    let angle = TOP - widthOf(chars) / radius / 2;
    ctx.fillStyle = colors.dim;
    ctx.globalAlpha = 0.72;
    for (const ch of chars) {
      const advance = (ctx.measureText(ch).width + tracking) / radius;
      ctx.save();
      ctx.rotate(angle + advance / 2 + Math.PI / 2);
      ctx.fillText(ch, 0, -radius);
      ctx.restore();
      angle += advance;
    }
    ctx.globalAlpha = 1;
  }

  function drawScale(W, alpha) {
    if (alpha <= 0.01) return;
    const fontPx = Math.max(8.5 * dpr, W * 0.046);
    ctx.font = `500 ${fontPx}px ${colors.mono}`;
    ctx.textBaseline = 'middle';
    ctx.fillStyle = colors.dim;
    ctx.globalAlpha = alpha * 0.9;
    const turn = trace.turn / spread;
    // Cups cover the side numerals, which then stand on them.
    const covered = headsetPose(wear).cupsShown;
    // Same clearance from the plate as the top and bottom numerals.
    const beside = W * EDGE + Math.max(3 * dpr, W * (NUMERAL - EDGE) - fontPx / 2);
    for (let q = 0; q < 4; q += 1) {
      const text = q === 0 ? '0' : scaleText((turn * q) / 4);
      if (q === 0 || q === 2) {
        ctx.textAlign = 'center';
        ctx.fillText(text, 0, Math.sin(TOP + (TAU * q) / 4) * W * NUMERAL);
        continue;
      }
      // Side numerals stand beside their rim mark, outside the plate. With no
      // room there they slide inward above the mark rather than clip.
      const x = Math.min(beside, W + pad - ctx.measureText(text).width - dpr);
      const y = x < beside ? -fontPx * 0.9 : 0;
      ctx.textAlign = q === 1 ? 'left' : 'right';
      ctx.globalAlpha = alpha * 0.9 * (1 - covered);
      ctx.fillText(text, q === 1 ? x : -x, y);
      ctx.globalAlpha = alpha * 0.9;
    }
    ctx.globalAlpha = 1;
  }

  // The side numerals printed on the cups; one too long for a cup runs along it.
  function drawCupScale(W, alpha) {
    const shownOn = headsetPose(wear).cupsShown;
    if (alpha * shownOn <= 0.01 || !headsetKit) return;
    const fontPx = Math.max(8.5 * dpr, W * 0.06);
    ctx.font = `500 ${fontPx}px ${colors.mono}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = headsetKit.ink.numeral;
    ctx.globalAlpha = alpha * shownOn;
    for (const q of [1, 3]) {
      const text = scaleText(((trace.turn / spread) * q) / 4);
      ctx.save();
      ctx.translate((q === 1 ? 1 : -1) * CUP_NUMERAL.x * W, 0);
      if (ctx.measureText(text).width > CUP_NUMERAL.width * W) ctx.rotate(((q === 1 ? 1 : -1) * Math.PI) / 2);
      ctx.fillText(text, 0, fontPx * 0.06);
      ctx.restore();
    }
    ctx.globalAlpha = 1;
  }

  // A thin line across the ring where the recording changed its devices.
  function drawMarks(W, alpha) {
    if (alpha <= 0.01) return;
    ctx.strokeStyle = colors.text;
    ctx.fillStyle = colors.text;
    ctx.lineWidth = 1.25 * dpr;
    ctx.lineCap = 'butt';
    for (const at of marks) {
      if (!(at <= trace.seconds)) continue;
      const a = TOP + (TAU * at * spread) / trace.turn;
      const [from, to] = [W * (BASE - IN), W * (BASE + OUT + 0.02)];
      ctx.globalAlpha = alpha * 0.7;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * from, Math.sin(a) * from);
      ctx.lineTo(Math.cos(a) * to, Math.sin(a) * to);
      ctx.stroke();
      ctx.globalAlpha = alpha;
      ctx.beginPath();
      ctx.arc(Math.cos(a) * to, Math.sin(a) * to, Math.max(1.6 * dpr, W * 0.02), 0, TAU);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  // A pilot light with a fading tail circles the baseline while a model warms.
  function drawPilot(W, radius = BASE) {
    const head = TOP + (reduced ? 0 : (clock / 3) * TAU);
    const parts = 14;
    ctx.lineCap = 'round';
    ctx.lineWidth = 2.4 * dpr;
    for (let i = 0; i < parts; i += 1) {
      const from = head - ((i + 1) / parts) * 1.5;
      const to = head - (i / parts) * 1.5;
      const glow = Math.pow(1 - i / parts, 2);
      ctx.strokeStyle = `rgba(${colors.accentRgb}, ${0.06 + 0.9 * glow})`;
      ctx.beginPath();
      ctx.arc(0, 0, W * radius, from, to);
      ctx.stroke();
    }
  }

  // A determinate setup download fills a ring hugging the label clockwise
  // from the top: inside the voices' band, so a live microphone contour
  // (the same warm colour) never hides it.
  const PROGRESS_R = LABEL + 0.035;
  function drawProgress(W, share) {
    const end = TOP + TAU * clamp01(share);
    ctx.lineCap = 'round';
    ctx.lineWidth = 3 * dpr;
    ctx.strokeStyle = colors.dim;
    ctx.globalAlpha = 0.25;
    ctx.beginPath();
    ctx.arc(0, 0, W * PROGRESS_R, 0, TAU);
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = `rgba(${colors.accentRgb}, 0.95)`;
    ctx.shadowColor = `rgba(${colors.accentRgb}, 0.7)`;
    ctx.shadowBlur = 10 * dpr;
    ctx.beginPath();
    ctx.arc(0, 0, W * PROGRESS_R, TOP, Math.max(TOP + 0.02, end));
    ctx.stroke();
    ctx.shadowBlur = 0;
  }

  function drawPulse(W, rgb, progress, strength, inward = false) {
    ctx.strokeStyle = `rgba(${rgb}, ${strength * (1 - progress)})`;
    ctx.lineWidth = (3 - 2 * progress) * dpr;
    ctx.beginPath();
    ctx.arc(0, 0, W * (LABEL + (EDGE - LABEL) * (inward ? 1 - progress : progress)), 0, TAU);
    ctx.stroke();
  }

  function paint() {
    if (!ctx || !plate) return;
    const W = plateSize() / 2;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.globalAlpha = 1;
    ctx.shadowBlur = 0;
    ctx.drawImage(plate.base, pad, head);
    ctx.translate(pad + W, head + W);
    if (plate.sheen) {
      ctx.save();
      ctx.rotate(angle);
      ctx.drawImage(plate.sheen, -W, -W);
      ctx.restore();
    }

    // Baseline the two voices grow from; dashed while Start cannot record.
    const notReady = !ready && !capturing;
    ctx.strokeStyle = colors.dim;
    ctx.globalAlpha = notReady ? 0.55 : 0.3;
    ctx.lineWidth = dpr;
    if (notReady) ctx.setLineDash([3 * dpr, 5 * dpr]);
    ctx.beginPath();
    ctx.arc(0, 0, W * BASE, 0, TAU);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;

    if (!compact) drawArcText(W, engraving);

    const ignite = easeOut(igniteT / IGNITE);
    const printAlpha = capturing
      ? 1
      : hasPrint ? clamp01((PRINT_HOLD - printAge) / 2.5) : 0;
    const listenAlpha = capturing ? 1 - ignite : 1 - printAlpha;
    const upto = discTracePosition(trace);

    if (listenAlpha > 0.01) drawWaves(W, listenAlpha);
    // The translucent film stops at the needle. The print behind it
    // contains only the actual captured levels.
    if (capturing && !paused && !reduced && !compact) {
      drawWaves(W, 0.53 * ignite, clamp01(upto * spread / SLOTS));
    }
    if (printAlpha > 0.01 && upto > 0) drawTrace(W, printAlpha, upto);
    const scaleAlpha = printAlpha * clamp01(1 - (spread - 1) * 3) * (capturing ? ignite : 1);
    if (!compact) {
      drawMarks(W, printAlpha);
      drawScale(W, scaleAlpha);
    }
    if (wear.wear > 0) {
      headsetKit ||= buildHeadset(W, {
        width: canvas.width, height: canvas.height, x: pad + W, y: head + W,
      }, colors, compact);
      drawHeadset(ctx, headsetKit, wear, meLamp * 1.5, themLamp * 1.5);
      if (!compact) drawCupScale(W, scaleAlpha);
    }
    if (warming && !capturing) drawPilot(W);
    if (notReady && setupProgress !== null) {
      if (setupProgress < 0) drawPilot(W, PROGRESS_R);
      else drawProgress(W, setupProgress);
    }
    if (flashT < FLASH) drawPulse(W, colors.accentRgb, easeOut(flashT / FLASH), 0.8);
    // The headphones came on: one ring runs from the cups inward.
    if (hearT < FLASH && !compact) drawPulse(W, colors.themRgb, easeOut(hearT / FLASH), 0.6, true);

    // Stop: one light sweep runs over the finished print.
    if (!capturing && hasPrint && settleT < SETTLE) {
      const p = settleT / SETTLE;
      const head = TOP + TAU * easeOut(p);
      ctx.strokeStyle = colors.text;
      ctx.globalAlpha = 0.16 * Math.sin(Math.PI * p);
      ctx.lineWidth = W * (OUT + IN + GAP * 2);
      ctx.lineCap = 'butt';
      ctx.beginPath();
      ctx.arc(0, 0, W * (BASE + (OUT - IN) / 2), head - 0.5, head);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }

    if (capturing) {
      // Start: an ignition ring runs outward from the label.
      if (igniteT < IGNITE) drawPulse(W, colors.recordRgb, ignite, 0.75);
      // The needle drops from the rim onto the track.
      const a = TOP + (TAU * upto * spread) / SLOTS;
      const drop = easeOut(igniteT / (IGNITE * 0.6));
      const inner = W * (EDGE - 0.01 - (EDGE - 0.01 - (BASE - IN - 0.03)) * drop);
      const blink = paused && !reduced ? 0.45 + 0.4 * Math.sin(clock * 4) : 1;
      const color = paused ? colors.pause : colors.record;
      ctx.globalAlpha = blink;
      ctx.strokeStyle = color;
      ctx.shadowColor = color;
      ctx.shadowBlur = 12 * dpr;
      ctx.lineCap = 'round';
      ctx.lineWidth = 2 * dpr;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * inner, Math.sin(a) * inner);
      ctx.lineTo(Math.cos(a) * W * (EDGE - 0.01), Math.sin(a) * W * (EDGE - 0.01));
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(Math.cos(a) * W * BASE, Math.sin(a) * W * BASE, (compact ? 2.5 : 4) * dpr * drop, 0, TAU);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
    }
  }

  // Frames are needed while something moves or a signal is live. With
  // decorative motion off an idle disc paints its resting state and parks;
  // `wake` restarts the loop when a prop that matters changes.
  function busyNow() {
    return capturing || listening || listeningThem || hasPrint || warming || demo
      || flashT < FLASH || settleT < SETTLE || (setupProgress !== null && setupProgress < 0)
      || dressing();
  }
  // The headphones are on their way, or their light has just come on.
  function dressing() {
    return hearT < FLASH || headsetMoves(wear, headset);
  }
  // An open sound check alone does not need the full rate: in silence the
  // contours have nothing to follow, and in a window the user is not working
  // in nobody watches them. Every paint costs a whole window frame.
  function heard() {
    return discLevel(Math.max(listening ? meLevel : 0, listeningThem ? themLevel : 0));
  }
  function calmNow() {
    return !capturing && !hasPrint && !warming && !demo
      && flashT >= FLASH && settleT >= SETTLE && !dressing()
      && !(setupProgress !== null && setupProgress < 0)
      && (!focused || Math.max(signal, heard()) < REST);
  }
  function wake() {
    if (raf || typeof requestAnimationFrame !== 'function') return;
    // A nap keeps the motion clock running; a parked disc starts a new one.
    if (napTimer) clearTimeout(napTimer);
    else lastStamp = 0;
    napTimer = 0;
    lastPaint = 0;
    raf = requestAnimationFrame(frame);
  }
  function nap(gap) {
    napTimer = setTimeout(() => {
      napTimer = 0;
      raf = requestAnimationFrame(frame);
    }, gap - NAP_MARGIN);
  }
  function setFocused(value) {
    focused = value;
    if (value && wrap && !reduced) wake();
  }
  // Sound after silence shows on the next frame, not after the nap.
  function stir() {
    if (napTimer && !reduced && focused && heard() >= REST) wake();
  }
  function wakeOn() {
    if (wrap) wake();
  }
  function frame(stamp) {
    raf = 0;
    const live = busyNow();
    if (reduced && !live) {
      step(0, 0);
      paint();
      return;
    }
    // ~30 paints/s while something happens, a slow breath while asleep or
    // calm; with decorative motion off only the signal is redrawn.
    const gap = reduced ? 200 : live && !calmNow() ? 31 : CALM_GAP;
    const hidden = typeof document !== 'undefined' && document.hidden;
    if (hidden || (gap >= CALM_GAP && stamp - lastPaint >= gap)) nap(gap);
    else raf = requestAnimationFrame(frame);
    if (hidden) { lastStamp = stamp; return; }
    if (stamp - lastPaint < gap) return;
    const realDt = lastStamp ? Math.min(30, (stamp - lastStamp) / 1000) : 0.033;
    const dt = Math.min(reduced ? 1 : 0.1, realDt);
    lastStamp = stamp;
    lastPaint = stamp;
    step(dt, realDt);
    paint();
  }

  /**
   * Redraw the whole trace from the backend's level history (one value
   * 0-100 per step seconds). The host calls it when the disc appears in
   * the middle of a recording or the window comes back from hiding.
   */
  export function loadEnvelope(envelope, elapsedNow) {
    const mine = Array.isArray(envelope?.me) ? envelope.me : [];
    if (!capturing || mine.length < 3) return;
    trace.revolution = revolution;
    loadDiscEnvelope(trace, envelope, elapsedNow);
    syncedElapsed = elapsed;
    spread = 1;
    hasPrint = true;
    wasCapturing = true;
    igniteT = IGNITE;
    paint();
    wake();
  }

  /** One accent flash from the label outward: the transport greets the user. */
  export function flash() {
    if (reduced) return;
    flashT = 0;
    wake();
  }

  // Canvas content that depends on props repaints even while parked.
  $: if (ctx && engraving !== undefined) paint();
  $: if (ctx && (ready, setupProgress, marks) !== undefined) paint();
  $: if (wrap && compact !== undefined) resize();
  // Nobody saw it change: the window must not play it when it is back.
  $: if (!shown || (typeof document !== 'undefined' && document.hidden)) advanceHeadset(wear, headset, 0, true);
  $: wakeOn(capturing, listening, listeningThem, warming, reduced, demo, ready, setupProgress, headset, shown);
  $: stir(meLevel, themLevel);

  function press() {
    dispatch(ready || capturing || saveError ? 'toggle' : 'blocked');
  }

  onMount(() => {
    if (typeof ResizeObserver === 'function') {
      observer = new ResizeObserver(resize);
      observer.observe(wrap);
    }
    if (typeof MutationObserver === 'function') {
      themeObserver = new MutationObserver(() => { readColors(); buildStatic(); paint(); });
      themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-style'] });
    }
    // Mounted in the middle of a recording: stand on the capture clock at
    // once instead of replaying the Start transition from zero.
    if (capturing && !demo && elapsed > 1) {
      trace.revolution = revolution;
      resetDiscTrace(trace, elapsed);
      syncedElapsed = elapsed;
      hasPrint = true;
      wasCapturing = true;
    }
    resize();
    wake();
  });

  onDestroy(() => {
    if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(raf);
    clearTimeout(napTimer);
    observer?.disconnect();
    themeObserver?.disconnect();
  });
</script>

<svelte:window on:focus={() => setFocused(true)} on:blur={() => setFocused(false)} />

<div class="disc-block" class:compact class:still={reduced} bind:this={block}>
  <div class="disc" bind:this={wrap}>
    <canvas bind:this={canvas} aria-hidden="true"></canvas>
    <button
      type="button"
      class="hub"
      class:recording={capturing && !paused}
      class:paused
      class:still={reduced}
      class:not-ready={!ready && !capturing && !saveError}
      {disabled}
      {title}
      aria-label={ariaLabel}
      aria-disabled={!ready && !capturing && !saveError ? 'true' : undefined}
      on:click={press}
      on:pointerenter={() => dispatch('wake')}
      on:focus={() => dispatch('wake')}
      on:pointerleave={() => dispatch('sleep')}
      on:blur={() => dispatch('sleep')}
    >
      <span class="face">
        <span class="glyph">
          {#if capturing}<Square size={compact ? 11 : 15} fill="currentColor" />
          {:else if saveError}<RotateCcw size={compact ? 13 : 18} />
          {:else if busy}<Loader2 class="spin" size={compact ? 13 : 18} />
          {:else if !ready && face === 'key'}<KeyRound size={compact ? 13 : 20} />
          {:else if !ready && face === 'blocked'}<Ban size={compact ? 13 : 20} />
          {:else if !ready && face === 'download'}<ArrowDownToLine size={compact ? 13 : 20} />
          {:else if !ready && face === 'downloading'}<Loader2 class="spin" size={compact ? 13 : 18} />
          {:else}<span class="dot"></span>{/if}
        </span>
        {#if !compact}
          <span class="clock" class:face-text={!ready && !capturing && !saveError}>
            {!ready && !capturing && !saveError ? faceText : demo ? demoReadout : readout}
          </span>
        {/if}
      </span>
    </button>
  </div>
  {#if !compact}
    <div class="legend">
      <span
        class="chan me"
        role="meter"
        aria-label={meLabel}
        aria-valuemin="0"
        aria-valuemax="1"
        aria-valuenow={Number(clamp01(Number(meLevel) || 0).toFixed(2))}
        aria-valuetext={meNote ? meNote.text : undefined}
      >
        <i></i><b class="silkscreen">ME</b>
        {#key meNote ? meNote.text : meLabel}
          <span class="what" class:warn={meNote?.tone === 'warn'} class:danger={meNote?.tone === 'danger'} title={meTitle || undefined}>{meNote ? meNote.text : meLabel}</span>
        {/key}
      </span>
      {#if twoChannel}
        <span
          class="chan them"
          role="meter"
          aria-label={themLabel}
          aria-valuemin="0"
          aria-valuemax="1"
          aria-valuenow={Number(clamp01(Number(themLevel) || 0).toFixed(2))}
          aria-valuetext={themNote ? themNote.text : undefined}
        >
          <i></i><b class="silkscreen">THEM</b>
          {#key themNote ? themNote.text : themLabel}
            <span class="what" class:warn={themNote?.tone === 'warn'} class:danger={themNote?.tone === 'danger'} title={themTitle || undefined}>{themNote ? themNote.text : themLabel}</span>
          {/key}
        </span>
      {/if}
    </div>
    {#if note}
      <div class="note" class:offer={note.action}>
        <span>{note.text}</span>
        {#if note.action}
          <button type="button" on:click={() => dispatch('accept')}>{note.action}</button>
        {/if}
      </div>
    {/if}
  {/if}
</div>

<style>
  .disc-block {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    max-width: 100%;
    gap: 4px;
    --me-lamp: 0;
    --them-lamp: 0;
  }
  .disc {
    position: relative;
    width: clamp(268px, min(53vh, 52vw), 440px);
    aspect-ratio: 1;
    container-type: inline-size;
  }
  /* In a narrow column the disc yields room for the side numerals
     (1 + 2 × SIDE of its width). */
  .disc-block:not(.compact) .disc { max-width: calc(100% / 1.2); }
  .compact .disc { width: 60px; }
  /* resize() widens it past the disc box for the side numerals. */
  canvas {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }
  /* The centre label is the transport: glyph over the clock. */
  .hub {
    position: absolute;
    left: 50%;
    top: 50%;
    width: 38.5%;
    aspect-ratio: 1;
    transform: translate(-50%, -50%);
    border-radius: 50%;
    border: 0;
    padding: 0;
    background: none;
    color: var(--text);
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  /* Small transport: the whole disc is the button, the label stays its face. */
  .compact .hub { width: 100%; }
  .hub:focus-visible { outline: 2px solid var(--accent); outline-offset: 4px; }
  .compact .hub:focus-visible { outline-offset: 1px; }
  .hub:disabled { cursor: default; }
  .face {
    width: 100%;
    aspect-ratio: 1;
    box-sizing: border-box;
    border-radius: 50%;
    border: 1px solid var(--border);
    background: radial-gradient(ellipse at 42% 8%,
      color-mix(in srgb, var(--bg-elev-2) 85%, var(--text-dim)), var(--bg-elev) 53%, var(--bg) 88%);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 5cqw;
    padding: 0 0 2.4cqw;
    box-shadow: 0 6px 12px rgba(0, 0, 0, 0.32),
      inset 0 1px 0 color-mix(in srgb, var(--text) 20%, transparent),
      inset 0 -2px 3px rgba(0, 0, 0, 0.15);
    transition: transform var(--dur-fast) ease, box-shadow var(--dur-med) ease,
      background var(--dur-med) ease, color var(--dur-med) ease;
  }
  .compact .face {
    width: 46%;
    gap: 0;
    padding: 0;
    box-shadow: 0 2px 5px rgba(0, 0, 0, 0.4);
  }
  .hub:hover:not(:disabled) .face { transform: scale(1.03); }
  .hub:active:not(:disabled) .face { transform: scale(0.975); }
  .hub:disabled .face { opacity: 0.55; }
  .glyph {
    height: 5cqw;
    display: grid;
    place-items: center;
  }
  .compact .glyph { height: auto; }
  .glyph .dot {
    width: 3.6cqw;
    aspect-ratio: 1;
    border-radius: 50%;
    background: radial-gradient(circle at 42% 30%, var(--accent-hover), var(--accent) 57%, var(--accent-active));
    box-shadow: inset 0 1px 1px rgba(255, 255, 255, 0.38),
      0 0 3cqw rgba(var(--accent-rgb), 0.65), 0 0 7cqw rgba(var(--accent-rgb), 0.32);
  }
  .compact .glyph .dot { width: 9px; box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 75%, transparent); }
  .clock {
    font-family: var(--font-mono);
    font-size: 5.5cqw;
    font-weight: var(--font-weight-medium);
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.02em;
    line-height: 1;
    color: color-mix(in srgb, var(--text) 62%, var(--text-dim));
    transition: color var(--dur-med) ease;
  }
  .hub.recording .face {
    background: radial-gradient(circle at 50% 28%, var(--record-color), var(--record-deep) 84%);
    border-color: transparent;
    color: #fff;
    box-shadow: 0 0 9cqw rgba(var(--record-rgb), 0.45), 0 8px 18px rgba(0, 0, 0, 0.4);
    animation: hub-latch 0.55s cubic-bezier(0.2, 0.9, 0.3, 1.25);
  }
  .compact .hub.recording .face { box-shadow: 0 0 12px rgba(var(--record-rgb), 0.5); }
  .hub.paused .face {
    background: radial-gradient(circle at 50% 28%, var(--pause-color), color-mix(in srgb, var(--pause-color) 60%, #000) 84%);
    border-color: transparent;
    color: #26221b;
  }
  .hub.recording .clock, .hub.paused .clock { color: inherit; }
  /* Start cannot record yet: a dashed rim, a muted glyph, and the label says
     what is missing instead of the clock. */
  .hub.not-ready { cursor: default; }
  .hub.not-ready .face {
    border-style: dashed;
    border-color: color-mix(in srgb, var(--text-dim) 55%, transparent);
    color: var(--accent-ink);
  }
  .hub.not-ready:hover .face { transform: none; }
  .clock.face-text {
    font-size: 4.6cqw;
    letter-spacing: 0;
    color: var(--text);
    max-width: 86%;
    text-align: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hub.still .face { animation: none; transition: none; }
  @keyframes hub-latch {
    0% { transform: scale(0.94); }
    55% { transform: scale(1.045); }
    100% { transform: scale(1); }
  }
  @media (prefers-reduced-motion: reduce) {
    .face { animation: none !important; transition: none; }
  }
  .legend {
    display: flex;
    gap: 22px;
    font-size: var(--font-size-caption);
    color: var(--text-dim);
  }
  .chan { display: inline-flex; align-items: center; gap: 7px; }
  .chan b { font-size: var(--font-size-micro); letter-spacing: var(--tracking-label); }
  .chan i {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: currentColor;
  }
  .chan.me i {
    color: var(--me-color);
    opacity: calc(0.28 + var(--me-lamp) * 0.72);
    box-shadow: 0 0 calc(var(--me-lamp) * 10px) var(--me-color);
  }
  .chan.them i {
    color: var(--them-color);
    opacity: calc(0.28 + var(--them-lamp) * 0.72);
    box-shadow: 0 0 calc(var(--them-lamp) * 10px) var(--them-color);
  }
  .chan.me b { color: var(--me-color); }
  .chan.them b { color: var(--them-color); }
  /* Another device or trouble: the new words slide in where the old stood. */
  .what { animation: name-in var(--dur-med) ease-out; }
  /* Out of flow: a line that comes and goes must not move the fields below. */
  .note {
    position: absolute;
    top: calc(100% + 2px);
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 10px;
    white-space: nowrap;
    font-size: var(--font-size-caption);
    line-height: 1.2;
    color: var(--text);
    animation: name-in var(--dur-med) ease-out;
  }
  /* The offer stands in for the legend: both name the microphone in use. */
  .note.offer {
    top: auto;
    bottom: -9px;
    padding: 5px 6px 5px 11px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--bg-elev-2);
  }
  .note button {
    padding: 3px 9px;
    border: 1px solid var(--accent-border-mid);
    border-radius: var(--radius-sm);
    background: none;
    color: var(--accent-ink);
    font: inherit;
    cursor: pointer;
  }
  .note button:hover { background: var(--surface-chip); }
  .note button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .still .what, .still .note { animation: none; }
  @keyframes name-in {
    from { opacity: 0; transform: translateY(5px); }
  }
  @media (prefers-reduced-motion: reduce) {
    .what, .note { animation: none; }
  }
  .what.warn { color: var(--warning-text); }
  .what.danger { color: var(--danger-text); font-weight: var(--font-weight-semibold); }
</style>
