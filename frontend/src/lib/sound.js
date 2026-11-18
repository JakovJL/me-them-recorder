// Completion sounds synthesized with Web Audio (no audio assets): one short
// distinct motif per finishing event. The signals mix with whatever the user
// is listening to (ordinary system output, no exclusive mode) and play only
// while the window is unfocused — a result the user can see needs no chime,
// and every interaction-triggered re-emit (opening a saved meeting, Undo)
// implies focus anyway. A short global cooldown makes several meetings
// finishing together produce one signal instead of a chord.
//
// Nothing touches AudioContext at module scope: the context factory and the
// clock are injectable, and bridge.js consumes only the pure event mapping
// plus one shared player.

export const SOUND_EVENTS = ['summary', 'transcription', 'qa'];

// Three selectable variants per event. Every motif is a list of notes
// {freq Hz, offset s, duration s}; the contours differ in direction and
// length so no two of the nine sound alike. Variant 1 is the default the
// original feature shipped.
export const SOUND_VARIANTS = [1, 2, 3];

export const SOUND_MOTIFS = {
  summary: {
    1: [
      { freq: 659.25, offset: 0.0, duration: 0.16 }, // E5
      { freq: 783.99, offset: 0.14, duration: 0.16 }, // G5
      { freq: 1046.5, offset: 0.28, duration: 0.24 }, // C6
    ],
    2: [
      { freq: 783.99, offset: 0.0, duration: 0.22 }, // G5
      { freq: 1046.5, offset: 0.18, duration: 0.34 }, // C6
    ],
    3: [
      { freq: 523.25, offset: 0.0, duration: 0.16 }, // C5
      { freq: 659.25, offset: 0.14, duration: 0.16 }, // E5
      { freq: 783.99, offset: 0.28, duration: 0.22 }, // G5
    ],
  },
  transcription: {
    1: [
      { freq: 440.0, offset: 0.0, duration: 0.16 }, // A4
      { freq: 587.33, offset: 0.15, duration: 0.22 }, // D5
    ],
    2: [
      { freq: 587.33, offset: 0.0, duration: 0.16 }, // D5
      { freq: 783.99, offset: 0.15, duration: 0.24 }, // G5
    ],
    3: [
      { freq: 440.0, offset: 0.0, duration: 0.12 }, // A4
      { freq: 523.25, offset: 0.11, duration: 0.12 }, // C5
      { freq: 659.25, offset: 0.22, duration: 0.24 }, // E5
    ],
  },
  // Meet auto-record started while the window was unfocused: a low-to-high
  // pair, distinct from every completion motif. One variant.
  meet_start: {
    1: [
      { freq: 392.0, offset: 0.0, duration: 0.14 }, // G4
      { freq: 587.33, offset: 0.13, duration: 0.14 }, // D5
      { freq: 587.33, offset: 0.30, duration: 0.18 }, // D5 again
    ],
  },
  qa: {
    1: [
      { freq: 1046.5, offset: 0.0, duration: 0.14 }, // C6
      { freq: 783.99, offset: 0.14, duration: 0.24 }, // G5
    ],
    2: [
      { freq: 659.25, offset: 0.0, duration: 0.34 }, // E5
    ],
    3: [
      { freq: 783.99, offset: 0.0, duration: 0.14 }, // G5
      { freq: 587.33, offset: 0.14, duration: 0.26 }, // D5
    ],
  },
};

// The slider value assumed when settings carry none (older files, dev mock).
export const DEFAULT_SOUND_VOLUME = 0.6;
// Peak envelope a 100% slider maps to: notifications, not alarms.
const PEAK_GAIN = 0.5;
// Exponential ramps; a 12 ms attack removes the click at note onset.
const ATTACK_SECONDS = 0.012;
// Simultaneous completions (several meetings, a transcription and its
// summary) must not stack into a chord: one signal per cooldown window.
export const SOUND_COOLDOWN_MS = 2000;

const EVENT_FIELDS = {
  summary: 'sound_summary',
  transcription: 'sound_transcription',
  qa: 'sound_qa',
  // Not a completion: governed by the Meet section's own switch, not by the
  // completion-sound master (Settings → General).
  meet_start: 'meet_notify',
};

// The persisted variant key for one event (``sound_summary_variant``, ...).
const variantField = (kind) => `${EVENT_FIELDS[kind]}_variant`;

// The persisted value is strict: a real integer 1..3, anything else falls
// back to the first motif (an old file, a hand edit, a stale UI).
export function normalizeVariant(value) {
  return Number.isInteger(value) && SOUND_VARIANTS.includes(value) ? value : 1;
}

export function resolveMotif(kind, variant) {
  const variants = SOUND_MOTIFS[kind];
  if (!variants) return null;
  return variants[normalizeVariant(variant)] || variants[1];
}

// 0..1 signal level; unusable values fall back to the default.
export function soundVolume(value) {
  const volume = Number(value);
  if (!Number.isFinite(volume)) return DEFAULT_SOUND_VOLUME;
  return Math.min(1, Math.max(0, volume));
}

// The whole gating rule in one pure place: master switch, per-event switch,
// window focus (only unfocused windows are announced), and a non-zero level.
// A missing key means "enabled" so an old settings snapshot cannot mute the
// feature by accident.
export function shouldPlaySound(settings, kind, focused) {
  const preferences = settings || {};
  if (kind !== 'meet_start' && preferences.sound_notifications === false) return false;
  const field = EVENT_FIELDS[kind];
  if (!field) return false;
  if (preferences[field] === false) return false;
  if (focused) return false;
  return soundVolume(preferences.sound_volume) > 0;
}

// Pure mapping from one bridge event to a sound kind, or null when the event
// is not a real completion: a null analysis payload is load_meeting's
// non-terminal re-emit, a finalizing `done` re-publishes the on-screen
// transcript while the replacement pass still runs, and every other event
// kind is not a completion at all.
export function soundEventForBridgeEvent(ev) {
  const kind = ev?.kind;
  if (kind === 'analysis_done') return ev.payload ? 'summary' : null;
  if (kind === 'done') {
    if (!Array.isArray(ev.payload)) return null;
    const meta = ev.payload[3] || {};
    return meta.finalizing ? null : 'transcription';
  }
  if (kind === 'question_done' || kind === 'live_question_done') {
    return ev.payload ? 'qa' : null;
  }
  return null;
}

// Schedule one motif on an AudioContext. Exported for tests; the player is
// the only production caller.
export function scheduleMotif(context, motif, { volume = DEFAULT_SOUND_VOLUME, startAt } = {}) {
  if (!context || !Array.isArray(motif) || !motif.length) return;
  const level = soundVolume(volume) * PEAK_GAIN;
  if (level <= 0) return;
  const base = Number.isFinite(startAt) ? startAt : context.currentTime;
  for (const note of motif) {
    const start = base + note.offset;
    const end = start + note.duration;
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.type = 'sine';
    oscillator.frequency.setValueAtTime(note.freq, start);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(level, start + ATTACK_SECONDS);
    gain.gain.exponentialRampToValueAtTime(0.0001, end);
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(start);
    oscillator.stop(end + 0.02);
  }
}

function defaultAudioContextFactory() {
  const Ctor = typeof window !== 'undefined'
    ? window.AudioContext || window.webkitAudioContext
    : undefined;
  return Ctor ? new Ctor() : null;
}

// Unknown focus means "treat as focused": the signal exists for the
// background case, so uncertainty must stay silent.
function defaultIsFocused() {
  return typeof document !== 'undefined' && typeof document.hasFocus === 'function'
    ? document.hasFocus()
    : true;
}

// One shared player for the app: lazily creates the AudioContext on the first
// signal, enforces the cooldown, and never lets a missing audio device throw
// through the bridge event pump.
export function createSoundPlayer({
  audioContextFactory = defaultAudioContextFactory,
  isFocused = defaultIsFocused,
  now = () => Date.now(),
  cooldownMs = SOUND_COOLDOWN_MS,
} = {}) {
  let context = null;
  let lastPlayedAt = Number.NEGATIVE_INFINITY;

  function ensureAudio() {
    if (context) return context;
    try {
      context = audioContextFactory();
    } catch {
      return null;
    }
    if (context?.state === 'suspended' && typeof context.resume === 'function') {
      try {
        context.resume();
      } catch {
        /* scheduling below still works on hosts that auto-resume */
      }
    }
    return context;
  }

  function emit(kind, variant, settings) {
    const motif = resolveMotif(kind, variant);
    if (!motif) return false;
    if (soundVolume(settings?.sound_volume) <= 0) return false;
    const audio = ensureAudio();
    if (!audio) return false;
    scheduleMotif(audio, motif, { volume: settings?.sound_volume });
    return true;
  }

  function play(kind, settings) {
    if (!shouldPlaySound(settings, kind, isFocused())) return false;
    const at = now();
    if (at - lastPlayedAt < cooldownMs) return false;
    if (!emit(kind, settings?.[variantField(kind)], settings)) return false;
    lastPlayedAt = at;
    return true;
  }

  // Settings preview: bypasses the master/event switches, the focus gate,
  // and the cooldown (the user explicitly asked to hear it), while still
  // honoring the volume slider and the selected variant.
  function preview(kind, variant, settings) {
    return emit(kind, variant ?? settings?.[variantField(kind)], settings);
  }

  return { play, preview };
}
