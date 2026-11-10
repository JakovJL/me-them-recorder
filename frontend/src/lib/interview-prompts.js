// Answer formats: one coherent Quick + Full pair plus its common rules. The
// built-in catalog comes from Python in the bootstrap snapshot; user formats
// are a saved library. The preparation draft owns a working copy of both, so
// nothing is written until the dialog's Save, and Discard undoes everything.
import { FULL_MODES } from './interview.js';

export const MAX_FORMAT_CHARS = 8000;
export const MAX_FORMAT_NAME = 60;
export const MAX_USER_FORMATS = 30;
export const DEFAULT_FORMAT = 'spoken-points';
export const DEFAULT_FULL_MODE = 'auto_continue';
export const FORMAT_FIELDS = ['shared', 'quick', 'quick_core', 'full', 'full_continue'];
export const FORMAT_GROUPS = [
  { label: 'interview.prompts.groupMain', ids: ['spoken-points', 'by-question'] },
  { label: 'interview.prompts.groupEarlier', ids: ['current', 'compact-points'] },
  { label: 'interview.prompts.groupTry', ids: ['plain', 'pauses', 'cues'] },
];

const USER_PREFIX = 'user:';

export const userFormatKey = (id) => `${USER_PREFIX}${id}`;
export const isUserFormat = (key) => String(key ?? '').startsWith(USER_PREFIX);

export function findFormat(key, catalog = [], library = []) {
  const clean = String(key ?? '');
  if (isUserFormat(clean)) return library.find((item) => userFormatKey(item.id) === clean) || null;
  return catalog.find((item) => item.id === clean) || null;
}

export function formatTexts(entry) {
  return Object.fromEntries(FORMAT_FIELDS.map((field) => [field, String(entry?.[field] ?? '')]));
}

export function sameTexts(left, right) {
  return FORMAT_FIELDS.every((field) => String(left?.[field] ?? '') === String(right?.[field] ?? ''));
}

// The two tier texts that apply to a Full behavior: the ones the app sends.
export function tierFields(mode) {
  return mode === 'standalone'
    ? { quick: 'quick', full: 'full' }
    : { quick: 'quick_core', full: 'full_continue' };
}

// A validation error must land on a field the user can see. The Full behavior
// decides which tier texts are on screen, so switch to one that shows it.
export function revealFormatField(draft, problemField) {
  const name = String(problemField ?? '').replace(/^format_/, '');
  if (!['quick', 'quick_core', 'full', 'full_continue'].includes(name)) return draft;
  if (Object.values(tierFields(draft.full_mode)).includes(name)) return draft;
  return { ...draft, full_mode: name === 'quick' || name === 'full' ? 'standalone' : DEFAULT_FULL_MODE };
}

// The draft's working copy of a saved preparation.
export function draftFormatFields(profile, catalog = [], library = []) {
  const copy = library.map((item) => ({ ...item }));
  const key = findFormat(profile?.answer_format, catalog, copy)
    ? String(profile.answer_format) : DEFAULT_FORMAT;
  return {
    answer_format: key,
    full_mode: FULL_MODES.includes(profile?.full_mode) ? profile.full_mode : DEFAULT_FULL_MODE,
    answer_formats: copy,
    format_texts: formatTexts(findFormat(key, catalog, copy)),
  };
}

// Text edits first: an edited format is the one thing Save will change.
export function formatStatus(draft, saved, catalog = []) {
  const library = draft?.answer_formats || [];
  const source = findFormat(draft?.answer_format, catalog, library);
  if (source && !sameTexts(draft?.format_texts, source)) return 'edited';
  if (draft?.answer_format !== saved?.answer_format || draft?.full_mode !== saved?.full_mode) return 'selected';
  return JSON.stringify(library) === JSON.stringify(saved?.answer_formats || []) ? 'used' : 'edited';
}

export function formatNameError(name, library = [], exceptId = '') {
  const clean = String(name ?? '').trim();
  if (!clean) return 'interview.prompts.nameEmpty';
  if (clean.length > MAX_FORMAT_NAME) return 'interview.prompts.nameTooLong';
  if (library.some((item) => item.id !== exceptId && item.name.trim().toLowerCase() === clean.toLowerCase())) {
    return 'interview.prompts.nameTaken';
  }
  return '';
}

export function newFormatId(name, library = []) {
  const slug = String(name ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);
  const base = slug || 'format';
  let id = base;
  for (let n = 2; library.some((item) => item.id === id); n += 1) id = `${base}-${n}`;
  return id;
}

// A built-in format never changes: its edits need a name of their own.
export function formatNeedsName(draft, catalog = []) {
  const source = findFormat(draft?.answer_format, catalog, draft?.answer_formats || []);
  return Boolean(source) && !isUserFormat(draft?.answer_format) && !sameTexts(draft?.format_texts, source);
}

// What Save writes: the selection and the library with the edits folded in.
export function commitFormats(draft, catalog = [], name = '') {
  const library = draft?.answer_formats || [];
  const key = String(draft?.answer_format ?? DEFAULT_FORMAT);
  const texts = formatTexts(draft?.format_texts);
  const source = findFormat(key, catalog, library);
  if (!source || sameTexts(texts, source)) return { key, library };
  if (isUserFormat(key)) {
    return { key, library: library.map((item) => (userFormatKey(item.id) === key ? { ...item, ...texts } : item)) };
  }
  const id = newFormatId(name, library);
  return { key: userFormatKey(id), library: [...library, { id, name: String(name).trim(), ...texts }] };
}
