// Interview preparation sections and answer-style templates (alpha.351).
// Built-in template bodies are model instructions in English (the provider
// prompt language); their names are localized as interview.styleTemplate.<id>.
// User templates live in settings.interview_style_templates and are saved
// immediately through set_interview_style_templates, independent of the
// preparation draft (the draft only remembers which template it came from).
import { call, showToast } from './bridge.js';
import { settings } from './store.js';
import { tNow as t } from './i18n.svelte.js';

export const BUILTIN_STYLE_TEMPLATES = [
  {
    id: 'live',
    text: `Spoken live-interview answers in first person, plain human speech.
Length: default 20–40 seconds; "Tell me about yourself" 60–90 seconds; complex questions up to ~2 minutes, never ramble.
Structure: direct answer first, then one concrete example from the resume (project → my action → result).
Tone: calm, confident, short sentences; no buzzwords, no filler, no emojis.`,
  },
  {
    id: 'tech',
    text: `Technical interview answers in first person.
Give a precise definition, then one short example from my work.
Show the reasoning: trade-offs, risks, why this level or tool and not another.
Keep technical terms in English; no tool lists without a purpose.`,
  },
  {
    id: 'star',
    text: `Behavioural answers as a brief STAR: situation → task → my action → measurable result.
One story per answer; my own contribution, not the team's.
Close with what I learned or would do differently.`,
  },
  {
    id: 'hr',
    text: `HR screening: short, positive answers (15–30 seconds).
Motivation, availability and expectations in plain words; no technical depth unless asked.
Do not name a salary figure first; ask about the range.`,
  },
];

export const MAX_STYLE_TEMPLATES = 30;
export const MAX_STYLE_TEMPLATE_NAME = 60;

// Dialog sections in nav order and the profile fields each one owns, so a
// validation error opens the section that holds the invalid field.
export const PREP_SECTIONS = ['cv', 'vacancy', 'style', 'prompts', 'rules', 'language', 'providers'];
export const SECTION_FIELDS = {
  cv: ['cv_text'],
  vacancy: ['position'],
  style: ['style'],
  prompts: ['full_mode', 'answer_format', 'format_shared', 'format_quick', 'format_quick_core', 'format_full', 'format_full_continue'],
  rules: ['instructions'],
  language: ['language', 'english_level'],
  providers: [],
};

export function userTemplateKey(id) {
  return `user:${id}`;
}

function userTemplate(key, userTemplates) {
  if (!String(key || '').startsWith('user:')) return null;
  return (Array.isArray(userTemplates) ? userTemplates : [])
    .find((item) => userTemplateKey(item?.id) === key) || null;
}

// Text of the selected template, or null when nothing (or a vanished user
// template) is selected.
export function templateText(key, userTemplates = []) {
  if (!key) return null;
  const own = userTemplate(key, userTemplates);
  if (own) return String(own.text ?? '');
  const builtin = BUILTIN_STYLE_TEMPLATES.find((item) => item.id === key);
  return builtin ? builtin.text : null;
}

export function isUserTemplate(key, userTemplates = []) {
  return Boolean(userTemplate(key, userTemplates));
}

export function styleModified(style, key, userTemplates = []) {
  const text = templateText(key, userTemplates);
  return text !== null && String(style ?? '') !== text;
}

export function sectionForField(field) {
  return PREP_SECTIONS.find((section) => SECTION_FIELDS[section].includes(field)) || 'cv';
}

// Nav lamp per section: danger for a field error, warn for the two inputs
// worth filling (resume, vacancy), accent for a changed template text.
export function sectionLamp(section, profile, { errors = {}, userTemplates = [] } = {}) {
  if (SECTION_FIELDS[section].some((field) => errors[field])) return 'danger';
  const value = profile || {};
  if (section === 'cv') return String(value.cv_text ?? '').trim() ? 'ok' : 'warn';
  if (section === 'vacancy') return String(value.position ?? '').trim() ? 'ok' : 'warn';
  if (section === 'style') {
    if (!String(value.style ?? '').trim()) return '';
    return styleModified(value.style, value.style_template, userTemplates) ? 'accent' : 'ok';
  }
  if (section === 'rules') return String(value.instructions ?? '').trim() ? 'ok' : '';
  return 'ok';
}

export function compactCount(length) {
  const size = Number(length) || 0;
  return size >= 1000 ? `${(size / 1000).toFixed(1)}k` : String(size);
}

// A short ASCII id from the name, unique among the user's templates.
export function newTemplateId(name, userTemplates = []) {
  const taken = new Set((Array.isArray(userTemplates) ? userTemplates : []).map((item) => item?.id));
  const base = String(name || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 32) || 'style';
  let candidate = base;
  for (let index = 2; taken.has(candidate); index += 1) candidate = `${base}-${index}`;
  return candidate;
}

// '' when the name is usable, else an i18n error key.
export function templateNameError(name, userTemplates = [], exceptId = '') {
  const clean = String(name || '').trim();
  if (!clean) return 'interview.styleNameEmpty';
  if (clean.length > MAX_STYLE_TEMPLATE_NAME) return 'interview.styleNameTooLong';
  const lower = clean.toLowerCase();
  const clash = (Array.isArray(userTemplates) ? userTemplates : [])
    .some((item) => item?.id !== exceptId && String(item?.name || '').trim().toLowerCase() === lower);
  return clash ? 'interview.styleNameTaken' : '';
}

export async function saveStyleTemplates(templates) {
  try {
    const reply = await call('set_interview_style_templates', templates);
    if (reply?.ok) {
      settings.update((current) => ({ ...current, interview_style_templates: reply.templates }));
    } else {
      showToast(reply?.error || { key: 'error.interviewTemplateInvalid', params: {} }, 'error');
    }
    return reply;
  } catch (error) {
    showToast(t('error.unexpected', { message: error?.message || String(error) }), 'error');
    return { ok: false };
  }
}
