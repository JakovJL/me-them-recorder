import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const __dir = dirname(fileURLToPath(import.meta.url));
const components = resolve(__dir, '..', 'src', 'components');
const app = readFileSync(resolve(__dir, '..', 'src', 'App.svelte'), 'utf8');
const recorder = readFileSync(resolve(components, 'Recorder.svelte'), 'utf8');
const rightbar = readFileSync(resolve(components, 'RightSidebar.svelte'), 'utf8');

assert.match(app, /import Toasts from ['"]\.\/components\/Toasts\.svelte['"]/);
assert.equal(
  (app.match(/<Toasts\s*\/>/g) || []).length,
  1,
  'App must mount exactly one toast container so user feedback is visible',
);

// Spec 1+2: exactly one visible way to start/stop; Pause/Resume and Stop live only in center.
assert.ok(
  !rightbar.includes('on:click={start}') &&
  !rightbar.includes('on:click={stop}') &&
  !rightbar.includes('on:click={pause}') &&
  !/import\s*\{[^}]*\b(start|stop|pause)\b[^}]*\}\s*from\s*['"]\.\.\/lib\/recorder\.js['"]/.test(rightbar),
  'RightSidebar must not start/stop/pause or import those controls',
);

assert.ok(
  recorder.includes('on:click={pause}') &&
  recorder.includes('recording || paused ? stop : start'),
  'Recorder must own the stop + pause/start transport (single button toggles start/stop via ternary)',
);

// Spec: start_recording invoked from exactly one place in the built bundle.
const assetsDir = resolve(__dir, '..', 'dist', 'assets');
const bundle = readdirSync(assetsDir).find((f) => f.endsWith('.js') && f.startsWith('index-'));
const built = readFileSync(resolve(assetsDir, bundle), 'utf8');
const calls = (built.match(/start_recording/g) || []).length;
assert.equal(
  calls,
  1,
  `start_recording must be invoked from exactly one place, found ${calls}`,
);

console.log('ok - recording controls are deduplicated to the center control');
