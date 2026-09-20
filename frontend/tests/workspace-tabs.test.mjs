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

  test('the sidebar download plate hides while the settings dialog is open', () => {
    const src = component('RightSidebar.svelte');
    assert.match(src, /dlPlate = !\$settingsOpen && !!anyDownload/);
    assert.doesNotMatch(src, /\{\:else if downloadingModel\}/);
    assert.match(src, /rightbar\.liveRuntimeName/);
  });

});
});
