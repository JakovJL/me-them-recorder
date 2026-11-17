// Interview preparation dialog: its sections in nav order, the profile fields
// each one owns (so a validation error opens the section that holds the
// invalid field) and the nav lamps. The last one, the check, is an action
// rather than a setting: the nav shows it apart and without a lamp.
export const PREP_SECTIONS = ['cv', 'vacancy', 'knowledge', 'prompts', 'rules', 'language', 'providers', 'check'];
export const SECTION_FIELDS = {
  cv: ['cv_text'],
  vacancy: ['position'],
  knowledge: [],
  prompts: ['full_mode', 'answer_format', 'format_shared', 'format_quick', 'format_quick_core', 'format_full', 'format_full_continue'],
  rules: ['instructions', 'experience_gap'],
  language: ['language', 'english_level'],
  providers: [],
  check: [],
};

export function sectionForField(field) {
  return PREP_SECTIONS.find((section) => SECTION_FIELDS[section].includes(field)) || 'cv';
}

// Nav lamp per section: danger for a field error, warn for the two inputs
// worth filling (resume, vacancy), none for what is optional and unused (the
// rules, a knowledge base with no folder) and for the check.
export function sectionLamp(section, profile, { errors = {}, knowledge = false } = {}) {
  if (SECTION_FIELDS[section].some((field) => errors[field])) return 'danger';
  const value = profile || {};
  if (section === 'cv') return String(value.cv_text ?? '').trim() ? 'ok' : 'warn';
  if (section === 'vacancy') return String(value.position ?? '').trim() ? 'ok' : 'warn';
  if (section === 'knowledge') return knowledge ? 'ok' : '';
  if (section === 'rules') return String(value.instructions ?? '').trim() ? 'ok' : '';
  if (section === 'check') return '';
  return 'ok';
}

export function compactCount(length) {
  const size = Number(length) || 0;
  return size >= 1000 ? `${(size / 1000).toFixed(1)}k` : String(size);
}
