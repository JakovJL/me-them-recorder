import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();
const style = await import('../src/lib/interview-style.js');
const { settings } = await import('../src/lib/store.js');
const { validateProfile, emptyProfile, INTERVIEW_LIMITS } = await import('../src/lib/interview.js');

// Preparation sections and answer-style templates (alpha.351).

const OWN = [{ id: 'mine', name: 'My style', text: 'Short answers.' }];

test('templates resolve built-in ids and user keys; unknown keys are null', () => {
  assert.equal(style.BUILTIN_STYLE_TEMPLATES.map((item) => item.id).join(','), 'live,tech,star,hr');
  assert.match(style.templateText('tech'), /^Technical interview answers/);
  assert.equal(style.templateText('user:mine', OWN), 'Short answers.');
  assert.equal(style.templateText('user:gone', OWN), null);
  assert.equal(style.templateText('', OWN), null);
  assert.equal(style.isUserTemplate('user:mine', OWN), true);
  assert.equal(style.isUserTemplate('live', OWN), false);
});

test('a style is changed only against a selected template', () => {
  assert.equal(style.styleModified('Short answers.', 'user:mine', OWN), false);
  assert.equal(style.styleModified('Short answers. Plus more.', 'user:mine', OWN), true);
  assert.equal(style.styleModified('Anything', '', OWN), false, 'free text with no template is not "changed"');
});

test('section lamps flag errors, empty resume/vacancy and a changed template', () => {
  const profile = { ...emptyProfile(), cv_text: 'CV', style: 'x', style_template: 'user:mine' };
  assert.equal(style.sectionLamp('cv', profile), 'ok');
  assert.equal(style.sectionLamp('vacancy', profile), 'warn');
  assert.equal(style.sectionLamp('style', profile, { userTemplates: OWN }), 'accent');
  assert.equal(style.sectionLamp('rules', profile), '');
  assert.equal(style.sectionLamp('cv', profile, { errors: { cv_text: { key: 'x' } } }), 'danger');
  assert.equal(style.sectionLamp('language', profile, { errors: { english_level: { key: 'x' } } }), 'danger');
});

test('every validated field maps to the section that edits it', () => {
  const expected = {
    cv_text: 'cv', position: 'vacancy', style: 'style', instructions: 'rules',
    language: 'language', english_level: 'language',
  };
  for (const [field, section] of Object.entries(expected)) {
    assert.equal(style.sectionForField(field), section, field);
  }
});

test('new template ids are short ASCII slugs, unique and valid for the backend', () => {
  assert.equal(style.newTemplateId('My style', OWN), 'my-style');
  assert.equal(style.newTemplateId('Мой стиль', OWN), 'style');
  assert.equal(style.newTemplateId('Mine', OWN), 'mine-2');
  assert.match(style.newTemplateId('x'.repeat(80), []), /^[a-z0-9][a-z0-9-]{0,39}$/);
});

test('template names must be present, short and unique (own name allowed on rename)', () => {
  assert.equal(style.templateNameError('  ', OWN), 'interview.styleNameEmpty');
  assert.equal(style.templateNameError('n'.repeat(61), OWN), 'interview.styleNameTooLong');
  assert.equal(style.templateNameError('my STYLE', OWN), 'interview.styleNameTaken');
  assert.equal(style.templateNameError('My style', OWN, 'mine'), '');
  assert.equal(style.templateNameError('Other', OWN), '');
});

test('compact counts read as nav metadata', () => {
  assert.equal(style.compactCount(439), '439');
  assert.equal(style.compactCount(22250), '22.3k');
});

test('saving templates updates the settings store only on success', async () => {
  settings.update((value) => ({ ...value, interview_style_templates: [] }));
  api.set_interview_style_templates = async (templates) => ({ ok: true, templates });
  const reply = await style.saveStyleTemplates(OWN);
  assert.equal(reply.ok, true);
  assert.deepEqual(get(settings).interview_style_templates, OWN);
  api.set_interview_style_templates = async () => ({ ok: false, error: { key: 'error.interviewTemplateInvalid', params: {} } });
  await style.saveStyleTemplates([]);
  assert.deepEqual(get(settings).interview_style_templates, OWN, 'a refused save keeps the list');
});

test('profile validation covers the vacancy, style and English level limits', () => {
  assert.equal(INTERVIEW_LIMITS.position, 8000);
  assert.deepEqual(validateProfile({ ...emptyProfile(), position: 'x'.repeat(8000) }, []), []);
  const problems = validateProfile({
    ...emptyProfile(), position: 'x'.repeat(8001), style: 's'.repeat(4001), english_level: 'c2',
  }, []);
  assert.deepEqual(problems.map((item) => item.field).sort(), ['english_level', 'position', 'style']);
});
