// The headphones the conversation disc puts on when a headset is connected
// (REC-008). Two halves: a pure model of what is worn and lit and how far each
// part has moved, and the drawing, whose resting body is cached so that only
// the lights are painted while someone talks. Lengths are fractions of the
// disc's radius W, the centre is (0, 0) and y points down, as in disc-plate.js.
const TAU = Math.PI * 2;

// Room the band needs above the disc and the cups beside the small one.
export const HEADSET_TOP = 0.13;
export const HEADSET_TOP_COMPACT = 0.2;
export const HEADSET_SIDE_COMPACT = 0.26;

// Seconds: the band and the cups go on, the microphone folds down after them;
// everything leaves faster than it came. The lights fade in on their own.
const PUT_ON = 0.58;
const TAKE_OFF = 0.35;
const FOLD_DOWN = 0.34;
const FOLD_UP = 0.18;
const LIGHT = 0.3;
// The band is drawn during the first part of `wear`, the cups during the rest.
const BAND_SHARE = 0.55;

const clamp01 = (value) => Math.max(0, Math.min(1, value));
const easeOut = (value) => 1 - (1 - clamp01(value)) ** 3;
// Overshoots a little before it rests: the cups and the arm click into place.
const clickIn = (value) => {
  const t = clamp01(value) - 1;
  return 1 + 2.4 * t * t * t + 1.4 * t * t;
};
const toward = (value, goal, step) => (value < goal
  ? Math.min(goal, value + step) : Math.max(goal, value - step));

// ------------------------------------------------------------------ the model
/** Progress 0..1 of each part: worn, microphone arm, and their two lights. */
export function createHeadset() {
  return { known: false, wear: 0, boom: 0, voice: 0, sound: 0 };
}

function goals(target) {
  const worn = Boolean(target?.worn);
  return {
    wear: worn ? 1 : 0,
    boom: worn && target.boom ? 1 : 0,
    voice: worn && target.boom && target.voice ? 1 : 0,
    sound: worn && target.sound ? 1 : 0,
  };
}

/**
 * Move every part towards `target` ({worn, boom, voice, sound}, null while
 * unknown). `snap` skips the motion: decoration is off or nobody watches.
 * The first known state is a fact, not an event, and never plays.
 * Returns true when the sound light has just come on.
 */
export function advanceHeadset(state, target, dt, snap = false) {
  const goal = goals(target);
  if (snap || !state.known) {
    state.known = state.known || Boolean(target);
    Object.assign(state, goal);
    return false;
  }
  const wasDark = state.sound === 0;
  state.wear = toward(state.wear, goal.wear, dt / (goal.wear ? PUT_ON : TAKE_OFF));
  const on = state.wear === 1;
  state.boom = toward(state.boom, on ? goal.boom : Math.min(goal.boom, state.boom),
    dt / (goal.boom ? FOLD_DOWN : FOLD_UP));
  state.sound = toward(state.sound, on ? goal.sound : 0, dt / LIGHT);
  state.voice = toward(state.voice, on && state.boom === 1 ? goal.voice : 0, dt / LIGHT);
  return wasDark && state.sound > 0;
}

/** Whether a part still has to move. */
export function headsetMoves(state, target) {
  if (!state.known) return Boolean(target);
  const goal = goals(target);
  return ['wear', 'boom', 'voice', 'sound'].some((part) => state[part] !== goal[part]);
}

/** Where the parts stand: 0..1, a little over 1 while they click in. */
export function headsetPose(state) {
  const cups = (state.wear - BAND_SHARE) / (1 - BAND_SHARE);
  return {
    band: easeOut(state.wear / BAND_SHARE),
    cups: clickIn(cups),
    cupsShown: clamp01(cups * 4),
    boom: clickIn(state.boom),
    boomShown: clamp01(state.boom * 4),
  };
}

// ---------------------------------------------------------------- the drawing
const BIG = {
  band: { radius: 1.12, x: 1.035, y: -0.355, width: 0.046, cushion: 0.08 },
  yoke: { x: 1.01, y: -0.37, w: 0.05, h: 0.18, r: 0.02 },
  cup: { x: 0.97, y: -0.25, w: 0.18, h: 0.5, r: 0.085, edge: 0.007 },
  pad: { x: 0.91, y: -0.2, w: 0.075, h: 0.4, r: 0.036 },
  light: { x: 0.919, y: -0.15, w: 0.023, h: 0.3 },
  boom: { radius: 1.05, from: 0.19, to: [-0.602, 0.86], width: 0.034, core: 0.013 },
  tip: { x: -0.565, y: 0.886, w: 0.15, h: 0.094, turn: 0.611, light: 0.025, lightAt: 0.015 },
  glow: 0.05,
};
// At 60 px the parts are coarser and the lights are plain colour.
const SMALL = {
  band: { radius: 1.13, x: 1.09, y: -0.28, width: 0.08, cushion: 0 },
  cup: { x: 0.99, y: -0.29, w: 0.22, h: 0.58, r: 0.1, edge: 0.03 },
  pad: { x: 0.91, y: -0.22, w: 0.09, h: 0.44, r: 0.04 },
  light: { x: 0.92, y: -0.22, w: 0.08, h: 0.44 },
  boom: { radius: 1.12, from: 0.26, to: [-0.68, 0.88], width: 0.06, core: 0 },
  tip: { x: -0.64, y: 0.91, w: 0, h: 0, turn: 0, light: 0.095, lightAt: 0 },
  glow: 0,
};
/** Middle of a cup and the width a numeral may take on it. */
export const CUP_NUMERAL = { x: 1.062, width: 0.16 };

function rgbOf(color) {
  const hex = String(color).trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i)?.[1];
  if (hex) {
    const full = hex.length === 3 ? [...hex].map((c) => c + c).join('') : hex;
    return [0, 2, 4].map((at) => parseInt(full.slice(at, at + 2), 16));
  }
  const parts = String(color).match(/[\d.]+/g);
  return parts && parts.length >= 3 ? parts.slice(0, 3).map(Number) : [128, 128, 128];
}

/** Colour `share` of the way from `a` to `b`, as canvas understands it. */
export function mixColor(a, b, share) {
  const [from, to] = [rgbOf(a), rgbOf(b)];
  return `rgb(${from.map((value, i) => Math.round(value + (to[i] - value) * share)).join(', ')})`;
}

// Metal, leather and rubber out of the theme's own tokens, so every theme and
// style gets its headphones without a palette of their own.
export function headsetPalette(colors) {
  const { light, text, dim, border, bg, elev, elev2 } = colors;
  return light ? {
    metalDark: mixColor(dim, border, 0.3), metal: mixColor(border, elev2, 0.4),
    yoke: mixColor(dim, border, 0.6),
    cupLight: mixColor(elev2, elev, 0.7), cupDark: mixColor(border, dim, 0.1),
    edge: mixColor(border, dim, 0.45), rubber: mixColor(dim, text, 0.25),
    numeral: mixColor(dim, text, 0.5), shine: 0.7, shadow: 'rgba(57, 48, 34, 0.28)',
  } : {
    metalDark: mixColor(border, dim, 0.16), metal: mixColor(dim, text, 0.4),
    yoke: mixColor(dim, text, 0.4),
    cupLight: mixColor(elev2, dim, 0.22), cupDark: mixColor(bg, elev2, 0.45),
    edge: mixColor(border, dim, 0.45), rubber: mixColor(bg, '#000000', 0.4),
    numeral: mixColor(dim, text, 0.7), shine: 0.18, shadow: 'rgba(0, 0, 0, 0.5)',
  };
}

function slab(c, W, { x, y, w, h, r = 0 }) {
  c.beginPath();
  c.roundRect(x * W, y * W, w * W, h * W, r * W);
}

function drawBand(c, W, g, ink, shown) {
  const { radius, x, y, width, cushion } = g.band;
  const centre = y + Math.sqrt(radius * radius - x * x);
  const half = Math.asin(x / radius) * shown;
  const metal = c.createLinearGradient(-x * W, 0, x * W, 0);
  metal.addColorStop(0, ink.metalDark);
  metal.addColorStop(0.5, ink.metal);
  metal.addColorStop(1, ink.metalDark);
  c.lineCap = 'round';
  for (const [thick, lift, paint] of [[cushion, -0.012, ink.rubber], [width, 0, metal]]) {
    if (!thick || half <= 0) continue;
    c.lineWidth = thick * W;
    c.strokeStyle = paint;
    c.beginPath();
    c.arc(0, centre * W, (radius + lift) * W, -TAU / 4 - half, -TAU / 4 + half);
    c.stroke();
  }
}

function drawBoom(c, W, g, ink, pose, tint) {
  const { radius, from, to, width, core } = g.boom;
  const start = Math.atan2(from, -Math.sqrt(radius * radius - from * from));
  c.save();
  // It folds around its hinge on the left cup.
  const hinge = [Math.cos(start) * radius * W, Math.sin(start) * radius * W];
  c.globalAlpha = pose.boomShown;
  c.translate(...hinge);
  c.rotate((pose.boom - 1) * 1.12);
  c.translate(-hinge[0], -hinge[1]);
  c.lineCap = 'round';
  for (const [thick, paint] of [[width, ink.metalDark], [core, ink.metal]]) {
    if (!thick) continue;
    c.lineWidth = thick * W;
    c.strokeStyle = core ? paint : ink.metal;
    c.beginPath();
    c.arc(0, 0, radius * W, start, Math.atan2(to[1], to[0]), true);
    c.stroke();
  }
  const { x, y, w, h, turn, light, lightAt } = g.tip;
  c.translate(x * W, y * W);
  c.rotate(turn);
  if (w) {
    const foam = c.createLinearGradient(-w / 2 * W, 0, w / 2 * W, 0);
    foam.addColorStop(0, ink.cupLight);
    foam.addColorStop(1, ink.cupDark);
    c.fillStyle = foam;
    c.strokeStyle = ink.edge;
    c.lineWidth = 0.007 * W;
    slab(c, W, { x: -w / 2, y: -h / 2, w, h, r: h / 2 });
    c.fill();
    c.stroke();
  }
  // The light that is off: a dim eye, so the contour already has its place.
  c.fillStyle = `rgba(${tint}, 0.25)`;
  c.beginPath();
  c.arc(lightAt * W, 0, light * W, 0, TAU);
  c.fill();
  c.restore();
}

function drawCup(c, W, g, ink, pose, tint) {
  c.save();
  c.globalAlpha = pose.cupsShown;
  c.translate((1 - pose.cups) * 0.22 * W, 0);
  if (g.yoke) {
    const slide = c.createLinearGradient(0, g.yoke.y * W, 0, g.cup.y * W);
    slide.addColorStop(0, ink.metalDark);
    slide.addColorStop(1, ink.yoke);
    c.fillStyle = slide;
    slab(c, W, g.yoke);
    c.fill();
  }
  c.fillStyle = ink.rubber;
  slab(c, W, g.pad);
  c.fill();
  c.fillStyle = `rgba(${tint}, 0.22)`;
  slab(c, W, { ...g.light, r: g.light.w / 2 });
  c.fill();
  const shell = c.createLinearGradient((g.cup.x + g.cup.w) * W, 0, g.cup.x * W, 0);
  shell.addColorStop(0, ink.cupLight);
  shell.addColorStop(1, ink.cupDark);
  c.fillStyle = shell;
  c.strokeStyle = ink.edge;
  c.lineWidth = g.cup.edge * W;
  slab(c, W, g.cup);
  c.fill();
  c.stroke();
  if (g.yoke) {
    c.strokeStyle = `rgba(255, 249, 235, ${ink.shine})`;
    c.lineWidth = 0.01 * W;
    c.lineCap = 'round';
    c.beginPath();
    c.moveTo((g.cup.x + g.cup.w - 0.024) * W, -0.15 * W);
    c.lineTo((g.cup.x + g.cup.w - 0.024) * W, 0.15 * W);
    c.stroke();
  }
  c.restore();
}

function canvasOf(width, height) {
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.ceil(width));
  canvas.height = Math.max(1, Math.ceil(height));
  return canvas;
}

// A light with its halo, painted once: blurring it per frame would cost more
// than the whole disc.
function lamp(W, w, h, r, tint, glow) {
  const margin = glow * 3;
  const canvas = canvasOf((w + margin * 2) * W, (h + margin * 2) * W);
  const c = canvas.getContext('2d');
  if (!c) return null;
  c.fillStyle = `rgb(${tint})`;
  c.shadowColor = `rgb(${tint})`;
  c.shadowBlur = glow * W * 1.6;
  for (let i = 0; i < (glow ? 2 : 1); i += 1) {
    slab(c, W, { x: margin, y: margin, w, h, r });
    c.fill();
  }
  return { canvas, margin };
}

/**
 * Drawing kit for one size and theme. `box` is the canvas of the disc in
 * device pixels with the disc's centre inside it.
 */
export function buildHeadset(W, box, colors, compact) {
  const g = compact ? SMALL : BIG;
  const body = canvasOf(box.width, box.height);
  const plain = canvasOf(box.width, box.height);
  if (!body.getContext('2d') || typeof plain.getContext('2d')?.roundRect !== 'function') return null;
  return {
    W, box, g, body, plain, drawn: '',
    ink: headsetPalette(colors),
    tints: [colors.meRgb, colors.themRgb],
    soundLamp: lamp(W, g.light.w, g.light.h, g.light.w / 2, colors.themRgb, g.glow),
    voiceLamp: lamp(W, g.tip.light * 2, g.tip.light * 2, g.tip.light, colors.meRgb, g.glow),
  };
}

// The body with one shadow under all of it. It is redrawn only while it moves.
function bodyOf(kit, pose) {
  const key = Object.values(pose).map((value) => value.toFixed(3)).join();
  if (kit.drawn === key) return kit.body;
  kit.drawn = key;
  const { W, box, g, ink, plain, body, tints } = kit;
  const p = plain.getContext('2d');
  p.setTransform(1, 0, 0, 1, 0, 0);
  p.clearRect(0, 0, plain.width, plain.height);
  p.translate(box.x, box.y);
  if (pose.boomShown > 0) drawBoom(p, W, g, ink, pose, tints[0]);
  drawBand(p, W, g, ink, pose.band);
  if (pose.cupsShown > 0) {
    drawCup(p, W, g, ink, pose, tints[1]);
    p.scale(-1, 1);
    drawCup(p, W, g, ink, pose, tints[1]);
  }
  const c = body.getContext('2d');
  c.clearRect(0, 0, body.width, body.height);
  c.save();
  c.shadowColor = ink.shadow;
  c.shadowBlur = 0.035 * W;
  c.shadowOffsetY = 0.018 * W;
  c.drawImage(plain, 0, 0);
  c.restore();
  return body;
}

/**
 * Paint the headset over the disc. `ctx` stands at the disc's centre;
 * `meLamp`/`themLamp` are the channels' levels, which the lights follow.
 */
export function drawHeadset(ctx, kit, state, meLamp, themLamp) {
  if (!kit || state.wear <= 0) return;
  const { W, box, g } = kit;
  ctx.globalAlpha = 1;
  ctx.drawImage(bodyOf(kit, headsetPose(state)), -box.x, -box.y);
  const bright = (level) => 0.35 + 0.65 * clamp01(level);
  if (state.sound > 0 && kit.soundLamp) {
    const { canvas, margin } = kit.soundLamp;
    const [x, y] = [(g.light.x - margin) * W, (g.light.y - margin) * W];
    ctx.globalAlpha = state.sound * bright(themLamp);
    ctx.drawImage(canvas, x, y);
    ctx.drawImage(canvas, -x - canvas.width, y);
  }
  if (state.voice > 0 && kit.voiceLamp) {
    const { canvas } = kit.voiceLamp;
    const { x, y, turn, lightAt } = g.tip;
    ctx.globalAlpha = state.voice * bright(meLamp);
    ctx.drawImage(canvas, (x + Math.cos(turn) * lightAt) * W - canvas.width / 2,
      (y + Math.sin(turn) * lightAt) * W - canvas.height / 2);
  }
  ctx.globalAlpha = 1;
}
