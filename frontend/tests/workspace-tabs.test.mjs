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

  test('the sidebar download plates cover both channels and live errors', () => {
    const src = component('RightSidebar.svelte');
    // One plate per download channel, each muted while the settings dialog is
    // open (the Models tab carries both there). Two plates, not one winner:
    // the model and live channels hold independent locks and can run at the
    // same time, and the loser used to lose its Cancel with the plate.
    assert.match(src, /modelDlPlate = !\$settingsOpen && !!modelDl && modelDl\.state === 'running'/);
    assert.match(src, /liveDlPlate = !\$settingsOpen && !!liveDl && liveDl\.state === 'running'/);
    assert.match(src, /liveDlErrorPlate = !\$settingsOpen && !!liveDl && liveDl\.state === 'error'/);
    // A failed live download keeps an actionable home with Retry and the ✕
    // that clears it backend-side.
    assert.match(src, /retryLiveDownload/);
    assert.match(src, /rightbar\.downloadErrorGeneric/);
    // An unknown model name must not render as an empty interpolation.
    assert.match(src, /rightbar\.downloadingGeneric/);
    assert.doesNotMatch(src, /\{\:else if downloadingModel\}/);
    assert.match(src, /rightbar\.liveRuntimeName/);
  });

  test('the sidebar keeps no dead imports', () => {
    const src = component('RightSidebar.svelte');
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
