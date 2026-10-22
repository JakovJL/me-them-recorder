// Quiet entrances for dialogs, toasts, finished results, and live content.
//
// The rules are checked on the same surfaces the user sees and through the
// Svelte compiler (not raw source): a scoped animation declaration can be
// pruned silently, and every new keyframe must carry its own
// prefers-reduced-motion guard (the OS preference is not folded into the
// app-level .motion-off class).
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compile } from 'svelte/compiler';

const __dirname = dirname(fileURLToPath(import.meta.url));
const component = (name) => readFileSync(join(__dirname, '..', 'src', 'components', name), 'utf8');
const cssFor = (name) => compile(component(name), { generate: 'client', filename: name }).css.code;

describe('quiet entrances', () => {
  test('the dialog backdrop fades in and honors reduced motion', () => {
    const css = cssFor('Dialog.svelte');
    assert.match(css, /@keyframes [\w-]*dialog-backdrop/, 'backdrop keyframes survive the compile');
    assert.match(css, /\.backdrop[^{]*\{[^}]*animation: [^;}]*dialog-backdrop/);
    assert.match(
      css,
      /@media \(prefers-reduced-motion: reduce\) \{[^@]*\.backdrop[^{]*\{[^}]*animation: none/,
      'the backdrop animation has its own reduced-motion guard',
    );
  });

  test('the dialog panel reuses the shared mount fade', () => {
    assert.match(component('Dialog.svelte'), /class="modal modal-\{size\}[^"]*mount-fade/);
  });

  test('toasts rise in with their own reduced-motion guard', () => {
    const css = cssFor('Toasts.svelte');
    assert.match(css, /@keyframes [\w-]*toast-in/);
    assert.match(css, /\.toast[^{]*\{[^}]*animation: [^;}]*toast-in/);
    assert.match(
      css,
      /@media \(prefers-reduced-motion: reduce\) \{[^@]*\.toast[^{]*\{[^}]*animation: none/,
      'the toast animation has its own reduced-motion guard',
    );
  });

  test('the summary result has no mount fade that replays after its one-shot completion', () => {
    assert.doesNotMatch(component('SummaryView.svelte'), /class="summary-content mount-fade"/);
  });

  test('answer entrances belong to fresh completions rather than mounting saved history', () => {
    assert.doesNotMatch(component('QuestionsView.svelte'), /class="answer-card panel mount-fade"/);
    assert.match(component('QuestionsView.svelte'), /class:fresh=\{item === completedItem\}/);
  });
});

describe('quiet entrances for live content and sidebar plates', () => {
  test('live committed rows settle from dim while the typing tail stays unanimated', () => {
    const src = component('LivePanel.svelte');
    assert.match(src, /class="line \{[^"]*\} line-settle" data-start=/, 'committed rows settle from dim, never blink');
    assert.doesNotMatch(src, /class="line [^"]*mount-fade/, 'text rows never fade in from invisible');
    assert.doesNotMatch(src, /class="line unstable[^"]*line-settle/, 'the dimmed tail never animates');
    assert.match(src, /\{#each \$liveTranscript as seg \(/, 'committed rows stay keyed so the entrance cannot replay on updates');
  });

  test('transcript rows settle from dim as they are published', () => {
    assert.match(
      component('TranscriptView.svelte'),
      /class="line \{speakerClass\(segment\.speaker\)\} line-settle"/,
    );
  });

  test('the line settle keyframe carries its own reduced-motion guard', () => {
    const theme = readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');
    assert.match(theme, /@keyframes line-settle/);
    assert.match(theme, /\.line-settle \{ animation: line-settle var\(--dur-fast\) ease-out; \}/);
    assert.match(
      theme,
      /@media \(prefers-reduced-motion: reduce\) \{\s*\.line-settle \{ animation: none; \}\s*\}/,
      'the line settle animation has its own reduced-motion guard',
    );
  });

  test('every sidebar download plate reuses the shared fade', () => {
    const plates = component('RightSidebar.svelte').match(/class="download-plate panel[^"]*mount-fade"/g) || [];
    assert.equal(plates.length, 3, 'running model, running live, and failed live plates');
  });

  test('every background-job chip reuses the shared fade', () => {
    const chips = component('BackgroundJobs.svelte').match(/class="hint background-job[^"]*mount-fade"/g) || [];
    assert.equal(chips.length, 3, 'summary chip, question chip, and ready answer button');
  });

  test('the active workspace pane replays the shared fade without remounting', () => {
    const src = component('MeetingWorkspace.svelte');
    const panes = src.match(/class="pane mount-fade" class:active=/g) || [];
    assert.equal(panes.length, 4, 'every pane carries the shared entrance');
    assert.doesNotMatch(src, /\{#key\b/, 'no {#key} block may remount a pane on tab switch');
  });
});

describe('stage 8: motion guards inventory', () => {
  const theme = () => readFileSync(join(__dirname, '..', 'src', 'styles', 'theme.css'), 'utf8');

  test('decorative always-on animations keep OS reduced-motion static states', () => {
    const css = theme();
    // The typing dots are decoration, not feedback: reduced motion freezes them.
    assert.match(css, /@media \(prefers-reduced-motion: reduce\) \{\s*\.typing span \{ animation: none; \}\s*\}/);
    // The live drawer entrance already had mount-fade-style OS coverage.
    const live = component('LivePanel.svelte');
    assert.match(live, /\.live-drawer \{[^}]*animation: slideUp/);
    assert.match(live, /@media \(prefers-reduced-motion: reduce\) \{\s*\.live-drawer \{ animation: none; \}/);
  });

  test('custom loaders compose the shared spin recipe, not private keyframes', () => {
    const hub = component('GlossaryHubDialog.svelte');
    assert.match(hub, /class="spinner spin"/);
    assert.doesNotMatch(hub, /hub-spin/, 'private spin keyframes froze under motion-off');
    // The shared recipe is what the app-wide kill list re-enables.
    assert.match(theme(), /\.motion-off \.spin \{[^}]*animation-iteration-count: infinite/);
  });

  test('scene animations keep their dual (OS + app) static variants', () => {
    for (const [name, root] of [
      ['SummaryProgress.svelte', '.summary-machine'],
      ['QuestionProgress.svelte', '.question-progress-scene'],
    ]) {
      const src = component(name);
      const escaped = root.replace('.', '\\.');
      assert.match(src, new RegExp('@media \\(prefers-reduced-motion: reduce\\) \\{\\s*' + escaped), `${name} OS`);
      assert.match(src, new RegExp(':global\\(\\.motion-off\\) ' + escaped), `${name} app`);
    }
  });
});
