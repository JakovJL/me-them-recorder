// Interview answers carry light Markdown (bold key phrases, bullet lines):
// the parser keeps it to plain data, the component renders text nodes only,
// and copy strips the markers.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { answerBlocks, answerSpans, answerPlainText } from '../src/lib/answer-markup.js';

const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const ANSWER = 'I automate by **risk and frequency**, because those tests pay back fastest.\n'
  + '- I start with **core business flows** such as checkout.\n'
  + '- I keep `unstable` UI steps manual.\n\n'
  + 'For example, on the warehouse project I **automated stock reservations**.';

test('bold, code and plain spans keep their text', () => {
  assert.deepEqual(answerSpans('Use **REST Assured** and `verify()` here.'), [
    { text: 'Use ', strong: false, code: false },
    { text: 'REST Assured', strong: true, code: false },
    { text: ' and ', strong: false, code: false },
    { text: 'verify()', strong: false, code: true },
    { text: ' here.', strong: false, code: false },
  ]);
});

test('a streaming bold phrase without its closing pair bolds the rest', () => {
  assert.deepEqual(answerSpans('I start with **core busi'), [
    { text: 'I start with ', strong: false, code: false },
    { text: 'core busi', strong: true, code: false },
  ]);
  assert.deepEqual(answerSpans('a lone ` stays'), [{ text: 'a lone ` stays', strong: false, code: false }]);
});

test('bold markers inside a code span are dropped, not shown', () => {
  assert.deepEqual(answerSpans('`shouldBe(**visible**)`'), [{ text: 'shouldBe(visible)', strong: false, code: true }]);
});

test('paragraphs, line breaks and lists become blocks', () => {
  const blocks = answerBlocks(ANSWER);
  assert.deepEqual(blocks.map((block) => block.type), ['paragraph', 'list', 'paragraph']);
  assert.equal(blocks[1].ordered, false);
  assert.equal(blocks[1].items.length, 2);
  const numbered = answerBlocks('Steps:\r\n1. Open the app\n2) Pay\n\n# Result\nline one\nline two');
  assert.deepEqual(numbered.map((block) => block.type), ['paragraph', 'list', 'paragraph']);
  assert.equal(numbered[1].ordered, true);
  assert.equal(numbered[1].start, 1);
  assert.deepEqual(numbered[2].lines.map((line) => line.map((span) => span.text).join('')), ['Result', 'line one', 'line two']);
  assert.deepEqual(answerBlocks('**Bold** line, not a bullet')[0].type, 'paragraph');
  assert.deepEqual(answerBlocks(''), []);
});

test('copy text drops bold, code and heading markers but keeps list lines', () => {
  assert.equal(
    answerPlainText('## Plan\nI use **risk**.\n- run `mvn test`\n- keep **UI** checks small'),
    'Plan\nI use risk.\n- run mvn test\n- keep UI checks small',
  );
});

test('AnswerText renders bold phrases and bullets as elements, never as HTML', async () => {
  setupJsdom();
  const { AnswerText } = await loadComponents(['components/AnswerText.svelte']);
  const target = document.createElement('div');
  document.body.appendChild(target);
  const instance = mount(AnswerText, { target, props: { text: ANSWER } });
  await tick();
  try {
    assert.equal(target.querySelectorAll('p').length, 2);
    assert.equal(target.querySelectorAll('ul > li').length, 2);
    assert.deepEqual([...target.querySelectorAll('strong')].map((node) => node.textContent), [
      'risk and frequency', 'core business flows', 'automated stock reservations',
    ]);
    assert.equal(target.querySelector('code').textContent, 'unstable');
    assert.equal(target.textContent.includes('**'), false, 'no raw markers');
    unmount(instance);
    const plain = mount(AnswerText, { target, props: { text: 'For example, on the AI project it fell by half.' } });
    await tick();
    assert.equal(target.textContent, 'For example, on the AI project it fell by half.', 'no stray whitespace nodes');
    unmount(plain);
    const hostile = mount(AnswerText, { target, props: { text: '<img src=x onerror=alert(1)> **<b>x</b>**' } });
    await tick();
    assert.equal(target.querySelector('img'), null);
    assert.equal(target.querySelector('b'), null);
    assert.equal(target.querySelector('strong').textContent, '<b>x</b>');
    unmount(hostile);
  } finally {
    target.remove();
  }
});
