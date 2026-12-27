import { interpolate } from './interpolate.js';
import { pluralCategory } from './plural.js';
import en from './locales/en.js';
import ru from './locales/ru.js';
import de from './locales/de.js';
import es from './locales/es.js';
import fr from './locales/fr.js';
import pt from './locales/pt.js';
import zh from './locales/zh.js';
import ja from './locales/ja.js';
import ko from './locales/ko.js';
import tr from './locales/tr.js';
import it from './locales/it.js';
import pl from './locales/pl.js';
import uk from './locales/uk.js';
import id from './locales/id.js';
import vi from './locales/vi.js';
import { installGhostFeature } from './locales/ghost-feature.js';
import { installAnswersFeature } from './locales/answers-feature.js';
import { installInterviewPromptsFeature } from './locales/interview-prompts-feature.js';
import { installInterviewPrepFeature } from './locales/interview-prep-feature.js';
import { installInterviewProfilesFeature } from './locales/interview-profiles-feature.js';
import { installMeetingCanvasFeature } from './locales/meeting-canvas-feature.js';
import { installOnboardingFeature } from './locales/onboarding-feature.js';
import { installInterruptFeature } from './locales/interrupt-feature.js';
import { installImproveResultsFeature } from './locales/improve-results-feature.js';
import { installStalledFeature } from './locales/stalled-feature.js';
import { installHotkeyFeature } from './locales/hotkey-feature.js';
import { installOpenDuringPassFeature } from './locales/open-during-pass-feature.js';
import { installHeadsetFeature } from './locales/headset-feature.js';
import { installUnfinishedTextFeature } from './locales/unfinished-text-feature.js';
import { installShareFeature } from './locales/share-feature.js';

export const UI_LANGUAGES = [
  { key: 'en', label: 'English' },
  { key: 'ru', label: 'Русский' },
  { key: 'de', label: 'Deutsch' },
  { key: 'es', label: 'Español' },
  { key: 'fr', label: 'Français' },
  { key: 'pt', label: 'Português' },
  { key: 'zh', label: '中文' },
  { key: 'ja', label: '日本語' },
  { key: 'ko', label: '한국어' },
  { key: 'tr', label: 'Türkçe' },
  { key: 'it', label: 'Italiano' },
  { key: 'pl', label: 'Polski' },
  { key: 'uk', label: 'Українська' },
  { key: 'id', label: 'Bahasa Indonesia' },
  { key: 'vi', label: 'Tiếng Việt' },
];

const PLURAL_ALIASES = [
  ['summary.token', 'summary.tokenOne', 'summary.tokenFew', 'summary.tokenMany'],
  ['summary.phaseWritten', 'summary.phaseWrittenOne', 'summary.phaseWrittenFew', 'summary.phaseWrittenMany'],
  ['history.calendarDayMeetings', 'history.calendarDayMeetingsOne', 'history.calendarDayMeetingsFew', 'history.calendarDayMeetingsMany'],
  ['activity.tasks', 'activity.tasksOne', 'activity.tasksFew', 'activity.tasksMany'],
  ['history.matches', 'history.matchesOne', 'history.matchesFew', 'history.matchesMany'],
  ['sidebar.storageMeta', 'sidebar.storageMetaOne', 'sidebar.storageMetaFew', 'sidebar.storageMetaMany'],
];

const allTables = [en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi];

for (const table of allTables) {
  for (const [base, one, few, many] of PLURAL_ALIASES) {
    table[`${base}.one`] = table[one];
    table[`${base}.few`] = table[few] || table[many];
    table[`${base}.many`] = table[many];
    table[`${base}.other`] = table[many];
  }
}

export const messages = { en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi };
installGhostFeature(messages);
installAnswersFeature(messages);
installInterviewPromptsFeature(messages);
installInterviewPrepFeature(messages);
installInterviewProfilesFeature(messages);
installMeetingCanvasFeature(messages);
installOnboardingFeature(messages);
installHeadsetFeature(messages);
installUnfinishedTextFeature(messages);
installInterruptFeature(messages);
installImproveResultsFeature(messages);
installStalledFeature(messages);
installHotkeyFeature(messages);
installOpenDuringPassFeature(messages);
installShareFeature(messages);

function resolveLang(locale) {
  return messages[locale] ? locale : 'en';
}

export function translate(locale, key, params) {
  const lang = resolveLang(locale);
  const table = messages[lang] || messages.en;
  const value = table[key];
  if (value === undefined) {
    if (lang !== 'en' && messages.en[key] !== undefined) {
      return interpolate(messages.en[key], params);
    }
    return key;
  }
  return interpolate(value, params);
}

export function translatePlural(locale, key, count, params) {
  const p = { ...(params || {}), value: count };
  const lang = resolveLang(locale);
  const suffix = '.' + pluralCategory(lang, count);
  return translate(locale, key + suffix, p);
}

export function translateMsg(locale, payload, fallbackKey) {
  if (Array.isArray(payload)) {
    const rendered = payload
      .map((item) => translateMsg(locale, item))
      .filter(Boolean)
      .join(' · ');
    return rendered || (fallbackKey ? translate(locale, fallbackKey) : '');
  }
  if (payload && typeof payload === 'object' && payload.key) {
    return translate(locale, payload.key, payload.params || {});
  }
  if (typeof payload === 'string') return payload;
  if (fallbackKey) return translate(locale, fallbackKey);
  return '';
}
