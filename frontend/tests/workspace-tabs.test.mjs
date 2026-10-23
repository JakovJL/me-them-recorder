import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';

const here = dirname(fileURLToPath(import.meta.url));
const component = (name) => readFileSync(join(here, '..', 'src', 'components', name), 'utf8');

describe('workspace tabs signal readiness without width-shifting pills', () => {
  test('summary and questions carry ready labels instead of badges', () => {
    const src = component('MeetingWorkspace.svelte');
    assert.doesNotMatch(src, /status-pill/, 'tabs must not inflate with pills');
    assert.match(src, /class:ready=\{\!\!\$analysis\}/);
    assert.match(src, /class:ready=\{questionCount > 0\}/);
  });

  test('the activity entries cover both download channels and live errors', () => {
    const src = component('ActivityCenter.svelte');
    // One entry per download channel. Two entries, not one winner: the model
    // and live channels hold independent locks and can run at the same time,
    // and the loser used to lose its Cancel with the plate.
    assert.match(src, /modelDl && modelDl\.state === 'running'/);
    assert.match(src, /liveDl && liveDl\.state === 'running'/);
    assert.match(src, /liveDl && liveDl\.state === 'error'/);
    // A failed live download keeps an actionable home with Retry and the ✕
    // that clears it backend-side.
    assert.match(src, /retryLiveDownload/);
    assert.match(src, /rightbar\.downloadErrorGeneric/);
    // An unknown model name must not render as an empty interpolation.
    assert.match(src, /rightbar\.downloadingGeneric/);
    assert.doesNotMatch(src, /\{\:else if downloadingModel\}/);
    assert.match(src, /rightbar\.liveRuntimeName/);
  });

  test('the activity center keeps no dead imports', () => {
    const src = component('ActivityCenter.svelte');
    assert.doesNotMatch(src, /formatBytes/, 'formatBytes is imported but never used');
  });

  test('view navigation stays unlocked while recording or paused', () => {
    const src = component('Sidebar.svelte');
    assert.match(
      src,
      /navLocked = \['saving', 'save_error'\]\.includes\(\$recState\) \|\| \$transcriptionState === 'running'/,
      'History stays reachable while capture continues; only saving/transcription lock the views',
    );
  });


  test('quant chips select through the engine result and carry delete', () => {
    const models = readFileSync(join(here, '..', 'src', 'lib', 'local-models.js'), 'utf8');
    assert.match(models, /result\.engine === 'nemotron' \? \{ live_streaming_model: result\.model \} : \{\}/);
    const row = component('ModelFamilyRow.svelte');
    // Delete is one hover-revealed gesture everywhere: a corner X on each
    // quant chip and a row-edge trash on chip-less cards, with the backend
    // refusing protected models by message.
    assert.match(row, /quant-chip-x/);
    assert.match(row, /row-delete/);
    assert.match(row, /dispatch\('delete', quant\)/);
    assert.doesNotMatch(row, /chip-delete/);
    // The quant track composes the shared seg-control (the Local/Cloud
    // language) and carries no recommendation decorations.
    assert.match(row, /quant-row seg-control/);
    assert.doesNotMatch(row, /class:fits=|Sparkles size=\{11\}|quant-fit/);
  });
});

describe('stage 2: APG tabs and shell wiring', () => {
  test('workspace tabs link ids, rove tabindex and answer arrow/Home/End keys', () => {
    const src = component('MeetingWorkspace.svelte');
    for (const name of ['transcript', 'summary', 'questions', 'participation']) {
      assert.match(src, new RegExp(`id="workspace-tab-${name}"`), `${name} tab id`);
      assert.match(src, new RegExp(`aria-controls="workspace-panel-${name}"`), `${name} tab controls`);
      assert.match(src, new RegExp(`id="workspace-panel-${name}"`), `${name} panel id`);
      assert.match(src, new RegExp(`aria-labelledby="workspace-tab-${name}"`), `${name} panel labelledby`);
      assert.match(src, new RegExp(`tabindex=\\{\\$meetingTab === '${name}' \\? 0 : -1\\}`), `${name} roving tabindex`);
    }
    // Automatic activation with permanently mounted panes: focus and store
    // move together; Enter/Space stay native.
    assert.match(src, /onTablistKeydown/);
    assert.match(src, /'ArrowLeft', 'ArrowRight', 'Home', 'End'/);
    assert.match(src, /meetingTab\.set\(tabs\[next\]\.dataset\.tab\)/);
    assert.doesNotMatch(src, /on:keydown=\{[^}]*Enter/, 'no synthetic Enter handling on tabs');
  });

  test('the shell offers skip-to-main and per-view headings', () => {
    const app = readFileSync(join(here, '..', 'src', 'App.svelte'), 'utf8');
    // A button (not an anchor): the handler must never touch location.hash,
    // which carries the boot theme/locale fragment.
    assert.match(app, /<button class="skip-link" type="button" on:click=\{skipToMain\}/);
    assert.match(app, /mainEl\?\.focus\(\)/);
    assert.match(app, /<main class="content" bind:this=\{mainEl\} tabindex="-1">/);
    assert.doesNotMatch(app, /href="#/);
    const recorder = component('Recorder.svelte');
    assert.match(recorder, /<h2 class="sr-only">\{\$t\('recorder\.ariaRecord'\)\}<\/h2>/);
    // History and the meeting workspace render their own visible h2s.
    assert.match(component('HistoryView.svelte'), /<h2>\{\$t\('history\.title'\)\}<\/h2>/);
    assert.match(component('MeetingHeader.svelte'), /<h2 class="head-name"/);
  });
});

describe('history row actions', () => {
  test('the row action menu button stays visible and clickable without hover', () => {
    const src = component('HistoryView.svelte');
    const rest = src.match(/\.more-btn \{([^}]*)\}/);
    assert.ok(rest, 'the row menu button rule exists');
    // A hover-only reveal vanished in hosts without hover (translucent Qt window, touch).
    assert.doesNotMatch(rest[1], /opacity:\s*0;/, 'the button is never invisible at rest');
    assert.doesNotMatch(rest[1], /pointer-events:\s*none/, 'the button is clickable at rest');
    // `.btn-icon` sets `flex: 0 0 32px`; the 36px target needs the basis too.
    assert.match(rest[1], /flex:\s*0 0 36px;/);
    // Copy, rename and delete live in that menu.
    for (const cls of ['copy-btn', 'rename-btn', 'delete-btn', 'export-btn']) {
      assert.match(src, new RegExp(`class="menu-item ${cls}`), `${cls} is a menu item`);
    }
  });
});
