// TRN-007, admission stage 5: while Improve works the summary and answers
// stay, new ones may run with a warning, and a notice says when they reset.
import { test, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock({});
const {
  analysis, analysisState, questionHistory, questionState, resultsOnOldText,
} = await import('../src/lib/store.js');
const { admission, decide } = await import('../src/lib/admission.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };

const fixture = JSON.parse(readFileSync(new URL('./fixtures/admission.json', import.meta.url), 'utf8'));

let components;
before(async () => {
  components = await loadComponents([
    'components/SummaryView.svelte',
    'components/QuestionsView.svelte',
    'components/SummaryProgress.svelte',
    'components/QuestionProgress.svelte',
    'components/ProviderKeyPrompt.svelte',
    'components/EmptyState.svelte',
    'components/Expandable.svelte',
    'components/ProgressBar.svelte',
  ]);
});

beforeEach(() => {
  resultsOnOldText.set(false);
  analysis.set({ summary: 'About the old text', decisions: [], tasks: [], questions: [], chapters: [] });
  analysisState.set('ready');
  questionHistory.set([{ question: 'who?', answer: { answer: 'Ann', evidence: [] } }]);
  questionState.set('ready');
});

async function render(component) {
  const instance = mount(component, { target: document.body });
  await tick();
  const text = document.body.textContent;
  unmount(instance);
  document.body.innerHTML = '';
  return text;
}

test('summary and questions may run while Improve works, not during other passes', () => {
  admission.set(fixture.improving);
  assert.equal(decide(get(admission), 'analyze_transcript').ok, true);
  assert.equal(decide(get(admission), 'ask_transcript').ok, true);
  assert.equal(decide(get(admission), 'save_outputs').ok, false);
  admission.set(fixture.transcribing);
  assert.equal(decide(get(admission), 'analyze_transcript').ok, false);
  admission.set(null);
});

for (const name of ['SummaryView', 'QuestionsView']) {
  test(`${name}: the warning and the mark show only while Improve works`, async () => {
    const calm = await render(components[name]);
    assert.doesNotMatch(calm, /based on the previous text/);
    assert.doesNotMatch(calm, /Previous text/);

    resultsOnOldText.set(true);
    const improving = await render(components[name]);
    assert.match(improving, /based on the previous text and will be reset/);
    assert.match(improving, /Previous text/);
  });
}

test('the bridge turns the reset notice into a toast and mirrors the flag', () => {
  const source = readFileSync(new URL('../src/lib/bridge.js', import.meta.url), 'utf8');
  assert.match(source, /case 'notice':\s*showToast\(ev\.payload, 'info'\)/);
  assert.match(source, /case 'results_on_old_text':\s*resultsOnOldText\.set\(ev\.payload === true\)/);
  assert.match(source, /resultsOnOldText\.set\(s\.results_on_old_text === true\)/);
});

test('every locale carries the stage-5 strings', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/improve-results-feature.js');
  const keys = Object.keys(feature.en).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys, code);
  }
});
