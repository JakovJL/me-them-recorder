import { test } from 'node:test';
import assert from 'node:assert/strict';
import { messages, translate, translatePlural, UI_LANGUAGES } from '../src/lib/i18n/index.js';

test('all knowledge controls, reports, recovery and help are translated in 15 locales', () => {
  const keys = Object.keys(messages.en).filter((key) => key.startsWith('knowledge.'));
  assert.ok(keys.length >= 40, 'The complete knowledge vocabulary is installed');
  for (const { key: lang } of UI_LANGUAGES) {
    for (const key of keys) {
      const value = messages[lang][key];
      assert.equal(typeof value, 'string', `${lang}: ${key}`);
      assert.ok(value.trim(), `${lang}: ${key} is nonempty`);
      assert.deepEqual([...value.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort(),
        [...messages.en[key].matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort(), `${lang}: ${key} placeholders`);
    }
    assert.match(translate(lang, 'knowledge.example'), /\]\(cv\.md\)/);
    assert.match(translate(lang, 'knowledge.example'), /projects\/payments\.md/);
    for (const count of [1, 2, 5, 21]) {
      const warning = translatePlural(lang, 'knowledge.warning', count, { count });
      assert.match(warning, new RegExp(String(count)));
      assert.doesNotMatch(warning, /knowledge\.|\{\{/);
    }
  }
});
