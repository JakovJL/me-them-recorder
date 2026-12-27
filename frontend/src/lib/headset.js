// What the recorder says about its devices (REC-008). The backend publishes
// one picture (`audio_devices`): `worn`/`boom` are what Windows offers, `on`
// is what is really listened to. Pure functions: the words are locale keys.

// How long the line under the disc stays, and how long when it has a button.
export const NOTE_MS = 4000;
export const OFFER_MS = 12000;
// A toast that a headset was found waits this long: most are in use by then,
// and one message is enough.
export const FOUND_TOAST_MS = 1500;

/** Every part of the headset that is connected is also used. */
export function headsetLit(picture) {
  return Boolean(picture?.worn)
    && (!picture.boom || Boolean(picture.me?.on))
    && (!picture.them || picture.them.on);
}

/**
 * The line for the change between two pictures, or null when nothing about
 * the headset changed. The first picture is a fact, not an event.
 */
export function headsetNews(previous, next) {
  if (!previous || !next) return null;
  const words = (boom, what) => ({ key: `headset.${boom ? what : `phones${what[0].toUpperCase()}${what.slice(1)}`}` });
  if (!next.worn) return previous.worn ? words(previous.boom, 'off') : null;
  const arrived = !previous.worn || (next.boom && !previous.boom);
  if (arrived && next.boom && !next.me?.on && !next.auto?.me) return { key: 'headset.other', offer: true };
  if (headsetLit(next)) return arrived || !headsetLit(previous) ? words(next.boom, 'on') : null;
  return arrived ? words(next.boom, 'seen') : null;
}

/** Legend text of the microphone. */
export function microphoneLabel(picture) {
  if (!picture?.me) return 'recorder.mic';
  if (picture.me.moving) return 'devices.moving';
  return ['built_in', 'headset', 'external'].includes(picture.me.kind)
    ? `devices.mic.${picture.me.kind}` : 'recorder.mic';
}

/** Legend text of the system sound. */
export function outputLabel(picture, capturing) {
  const them = picture?.them;
  if (!them) return 'recorder.systemSound';
  if (them.moving && !capturing) return 'devices.moving';
  // The usual recorder moves when something plays there, not before.
  if (them.moving && picture.worn && !them.on) return 'devices.waiting';
  return ['speakers', 'headphones', 'display'].includes(them.kind)
    ? `devices.out.${them.kind}` : 'recorder.systemSound';
}

/** What the disc wears; null until the devices are known. */
export function discHeadset(picture) {
  if (!picture) return null;
  return {
    worn: Boolean(picture.worn),
    boom: Boolean(picture.boom),
    voice: Boolean(picture.me?.on),
    sound: Boolean(picture.them?.on),
  };
}
