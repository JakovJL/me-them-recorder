// Named Interview preparation profiles (INT-001): the preparation dialog
// lists them and switches between them. The backend keeps the active profile
// in the long-standing settings keys, so a reply only has to be folded into
// the settings store for every editor in the dialog to follow it.
import { call } from './bridge.js';
import { settings, interviewKnowledgeRevision } from './store.js';
import { CHECK_SAMPLE_QUESTIONS } from './interview-check.js';

// Mirrored from analysis/interview_profiles.py.
export const MAX_PROFILES = 20;
export const MAX_PROFILE_NAME = 60;
export const MAX_CHECK_QUESTIONS_CHARS = 25000;
// The profile that holds the preparation saved before profiles existed.
export const MIGRATED_PROFILE_ID = 'main';

const SAMPLE_QUESTIONS_TEXT = CHECK_SAMPLE_QUESTIONS.join('\n');

// The Check questions as the dialog shows them: nothing saved means the samples.
export function checkQuestionsText(saved) {
  const value = String(saved ?? '');
  return value.trim() ? value : SAMPLE_QUESTIONS_TEXT;
}

// What Save stores: unchanged samples (or nothing) are stored as ''.
export function storedCheckQuestions(text) {
  const value = String(text ?? '');
  return !value.trim() || value.trim() === SAMPLE_QUESTIONS_TEXT ? '' : value;
}

// [{id, name}] as the settings snapshot carries it; one migrated profile
// when an older snapshot has no list.
export function profileList(raw) {
  const list = Array.isArray(raw)
    ? raw.filter((entry) => entry && typeof entry.id === 'string' && entry.id)
      .map((entry) => ({ id: entry.id, name: typeof entry.name === 'string' ? entry.name : '' }))
    : [];
  return list.length ? list : [{ id: MIGRATED_PROFILE_ID, name: '' }];
}

export function activeProfileId(value, profiles = profileList(value?.interview_profiles)) {
  const active = value?.interview_active_profile;
  return profiles.some((entry) => entry.id === active) ? active : profiles[0].id;
}

// The migrated profile has no name of its own until it is renamed.
export function profileLabel(entry, t) {
  return entry?.name || t('interview.profiles.defaultName');
}

const STATE_KEYS = [
  'interview_profiles', 'interview_active_profile', 'interview_profile',
  'interview_knowledge_dir', 'interview_check_questions',
];

function applyState(reply) {
  const patch = Object.fromEntries(STATE_KEYS.filter((key) => key in reply).map((key) => [key, reply[key]]));
  // The knowledge editor follows a new folder by this revision, as it does
  // for a settings event.
  if ('interview_knowledge_dir' in patch) interviewKnowledgeRevision.update((revision) => revision + 1);
  settings.update((current) => ({ ...current, ...patch }));
}

async function profileCall(method, ...args) {
  try {
    const reply = await call(method, ...args);
    if (reply?.ok) applyState(reply);
    return reply || { ok: false, error: { key: 'error.unexpected', params: { message: '' } } };
  } catch (error) {
    return { ok: false, error: { key: 'error.unexpected', params: { message: error?.message || String(error || '') } } };
  }
}

export const selectInterviewProfile = (id) => profileCall('select_interview_profile', id);
// ``copyCurrent`` copies the saved active profile; otherwise the new one is blank.
export const createInterviewProfile = (name, copyCurrent) => profileCall('create_interview_profile', name, copyCurrent === true);
export const renameInterviewProfile = (id, name) => profileCall('rename_interview_profile', id, name);
export const deleteInterviewProfile = (id) => profileCall('delete_interview_profile', id);
