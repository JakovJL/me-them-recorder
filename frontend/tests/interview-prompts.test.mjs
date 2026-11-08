import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();
const formats = await import('../src/lib/interview-prompts.js');
const { validateProfile, emptyProfile, normalizeInterviewSnapshot, fullMode } = await import('../src/lib/interview.js');
const style = await import('../src/lib/interview-style.js');

const entry = (id, mark, extra = {}) => ({
  id, shared: `${mark} rules`, quick: `${mark} quick`, quick_core: `${mark} core`,
  full: `${mark} full`, full_continue: `${mark} continue`, ...extra,
});
const catalog = [entry('spoken-points', 'Current'), entry('plain', 'Plain')];
const library = [entry('mine', 'Mine', { name: 'Mine' })];
const draft = (over = {}) => ({
  ...formats.draftFormatFields({ answer_format: 'spoken-points', full_mode: 'auto_continue' }, catalog, library), ...over,
});

test('each Full behavior uses exactly one pair of tier texts', () => {
  for (const mode of ['auto_continue', 'manual_continue']) {
    assert.deepEqual(formats.tierFields(mode), { quick: 'quick_core', full: 'full_continue' });
  }
  assert.deepEqual(formats.tierFields('standalone'), { quick: 'quick', full: 'full' });
});

test('a draft holds a private copy of the exact saved texts', () => {
  const fields = formats.draftFormatFields({ answer_format: 'user:mine', full_mode: 'standalone' }, catalog, library);
  assert.equal(fields.answer_format, 'user:mine');
  assert.equal(fields.full_mode, 'standalone');
  assert.equal(fields.format_texts.quick, 'Mine quick');
  assert.notEqual(fields.answer_formats[0], library[0]);
  assert.deepEqual(fields.answer_formats, library);
});

test('an unknown selection or Full behavior falls back to the defaults', () => {
  const fields = formats.draftFormatFields({ answer_format: 'user:gone', full_mode: 'legacy' }, catalog, []);
  assert.equal(fields.answer_format, 'spoken-points');
  assert.equal(fields.full_mode, 'auto_continue');
  assert.equal(fields.format_texts.shared, 'Current rules');
});

test('the status says whether what is shown is what is in use', () => {
  const saved = draft();
  assert.equal(formats.formatStatus(draft(), saved, catalog), 'used');
  assert.equal(formats.formatStatus(draft({ full_mode: 'standalone' }), saved, catalog), 'selected');
  assert.equal(formats.formatStatus(draft({
    answer_format: 'plain', format_texts: formats.formatTexts(catalog[1]),
  }), saved, catalog), 'selected');
  assert.equal(formats.formatStatus(draft({
    format_texts: { ...saved.format_texts, quick: 'Changed' },
  }), saved, catalog), 'edited');
  assert.equal(formats.formatStatus(draft({
    answer_formats: [{ ...library[0], name: 'Renamed' }],
  }), saved, catalog), 'edited');
});

test('an unedited format saves as it is', () => {
  assert.equal(formats.formatNeedsName(draft(), catalog), false);
  assert.deepEqual(formats.commitFormats(draft(), catalog), { key: 'spoken-points', library });
});

test('edits to a built-in format become a named format of their own', () => {
  const edited = draft({ format_texts: { ...draft().format_texts, quick_core: 'Edited' } });
  assert.equal(formats.formatNeedsName(edited, catalog), true);
  const result = formats.commitFormats(edited, catalog, ' My format ');
  assert.equal(result.key, 'user:my-format');
  assert.equal(result.library.length, 2);
  assert.deepEqual(result.library[1], {
    id: 'my-format', name: 'My format', shared: 'Current rules', quick: 'Current quick',
    quick_core: 'Edited', full: 'Current full', full_continue: 'Current continue',
  });
  assert.equal(catalog[0].quick_core, 'Current core', 'the built-in entry never changes');
});

test('edits to your own format update it in place', () => {
  const base = draft({ answer_format: 'user:mine', format_texts: formats.formatTexts(library[0]) });
  const edited = { ...base, format_texts: { ...base.format_texts, full_continue: 'Edited' } };
  assert.equal(formats.formatNeedsName(edited, catalog), false);
  const result = formats.commitFormats(edited, catalog);
  assert.equal(result.key, 'user:mine');
  assert.equal(result.library.length, 1);
  assert.equal(result.library[0].full_continue, 'Edited');
  assert.equal(result.library[0].name, 'Mine');
});

test('names are unique and generated ids avoid the whole library', () => {
  assert.equal(formats.formatNameError('mine', library), 'interview.prompts.nameTaken');
  assert.equal(formats.formatNameError('mine', library, 'mine'), '');
  assert.equal(formats.formatNameError(' ', library), 'interview.prompts.nameEmpty');
  assert.equal(formats.formatNameError('x'.repeat(61), library), 'interview.prompts.nameTooLong');
  const id = formats.newFormatId('Мой формат', []);
  assert.match(id, /^[a-z0-9][a-z0-9_-]*$/);
  assert.notEqual(formats.newFormatId('Мой формат', [{ id }]), id);
});

test('too long instructions are reported on their own field and section', () => {
  const profile = { ...emptyProfile(), format_texts: { shared: '', quick_core: 'x'.repeat(8001) } };
  assert.deepEqual(validateProfile(profile).map((problem) => problem.field), ['format_quick_core']);
  for (const field of ['format_shared', 'format_quick', 'format_quick_core', 'format_full', 'format_full_continue', 'full_mode']) {
    assert.equal(style.sectionForField(field), 'prompts');
  }
  assert.equal(validateProfile({ full_mode: 'unknown' })[0].field, 'full_mode');
});

test('an error in the other Full behavior switches to the behavior that shows it', () => {
  const auto = { full_mode: 'auto_continue' };
  assert.equal(formats.revealFormatField(auto, 'format_quick_core'), auto);
  assert.equal(formats.revealFormatField(auto, 'format_shared'), auto);
  assert.equal(formats.revealFormatField(auto, 'cv_text'), auto);
  assert.equal(formats.revealFormatField(auto, 'format_full').full_mode, 'standalone');
  const separate = { full_mode: 'standalone' };
  assert.equal(formats.revealFormatField(separate, 'format_quick'), separate);
  assert.equal(formats.revealFormatField(separate, 'format_full_continue').full_mode, 'auto_continue');
});

test('the format and Full behavior survive session snapshots', () => {
  for (const mode of ['auto_continue', 'manual_continue', 'standalone']) {
    const session = normalizeInterviewSnapshot({ profile: { full_mode: mode, answer_format: 'user:mine' } });
    assert.equal(session.profile.full_mode, mode);
    assert.equal(session.profile.answer_format, 'user:mine');
    assert.equal(fullMode(session.profile), mode);
  }
  assert.equal(fullMode({}), 'auto_continue');
  assert.equal(normalizeInterviewSnapshot({ profile: {} }).profile.answer_format, 'spoken-points');
});

test('all format locales have the exact same keys and interpolation parameters', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/interview-prompts-feature.js');
  assert.equal(Object.keys(feature).length, 15);
  const keys = Object.keys(feature.en).sort();
  const placeholders = (text) => [...text.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort();
  for (const table of Object.values(feature)) {
    assert.deepEqual(Object.keys(table).sort(), keys);
    for (const key of keys) assert.deepEqual(placeholders(table[key]), placeholders(feature.en[key]));
  }
});
