import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';
import { translate, translatePlural, translateMsg, messages, UI_LANGUAGES } from '../src/lib/i18n/index.js';
import {
  t as reactiveT,
  msg as reactiveMsg,
  getLanguage,
  setLanguage,
} from '../src/lib/i18n.svelte.js';
import {
  resetRecordingUi,
  settings,
  status,
  transcript,
  liveTranscript,
  level,
  channelHealth,
  captureWarning,
  recState,
  hasWav,
  hasTranscript,
  transcriptSaveState,
  transcriptionState,
  transcriptionError,
  analysis,
  analysisState,
  analysisError,
  analysisFocus,
  questionState,
  questionError,
  questionHistory,
  recordingElapsed,
  currentMeeting,
  view,
} from '../src/lib/store.js';

const trayApi = setupPywebviewMock();
const { setUiLanguage } = await import('../src/lib/bridge.js');

describe('translate', () => {
  test('translate("en") returns the en string for a key', () => {
    assert.equal(translate('en', 'common.yes'), 'Yes');
  });
  test('translate("ru") returns the ru string for a key', () => {
    assert.equal(translate('ru', 'common.yes'), 'Да');
  });
  test('translate("de") returns the de string for a key', () => {
    assert.equal(translate('de', 'common.yes'), 'Ja');
  });
  test('translate en interpolates {{params}}', () => {
    assert.equal(translate('en', 'status.openedMeeting', { stem: 'abc' }), 'Opened meeting abc');
  });
  test('translate ru interpolates {{params}}', () => {
    assert.equal(translate('ru', 'status.openedMeeting', { stem: 'abc' }), 'Открыта встреча abc');
  });
  test('translate falls back to the key when missing', () => {
    assert.equal(translate('en', 'does.not.exist'), 'does.not.exist');
  });
  test('translate falls back to en when key missing in active lang', () => {
    const saved = messages.ru['common.yes'];
    delete messages.ru['common.yes'];
    try {
      assert.equal(translate('ru', 'common.yes'), 'Yes');
    } finally {
      messages.ru['common.yes'] = saved;
    }
  });
  test('plain {{#if}} block hides for an empty param and shows for a filled one', () => {
    assert.equal(translate('en', 'summary.model', { model: 'm1', parts: 1, usage: '' }), 'Model: m1');
    assert.equal(
      translate('en', 'summary.model', { model: 'm1', parts: 1, usage: '18.4k tokens · $0.01' }),
      'Model: m1 · 18.4k tokens · $0.01',
    );
  });
  test('ui_language round-trip: en yields en strings', () => {
    const lang = 'en';
    assert.equal(translate(lang, 'settings.interfaceLanguage'), 'Interface language');
    assert.equal(translate(lang, 'common.yes'), 'Yes');
  });
  test('ui_language round-trip: ru yields ru strings', () => {
    const lang = 'ru';
    assert.equal(translate(lang, 'settings.interfaceLanguage'), 'Язык интерфейса');
    assert.equal(translate(lang, 'common.yes'), 'Да');
  });
  test('ui_language round-trip: a key resolves symmetrically in both locales', () => {
    const key = 'settings.general';
    assert.notEqual(translate('en', key), translate('ru', key));
    assert.equal(translate('en', key), 'General');
    assert.equal(translate('ru', key), 'Общее');
  });
});

describe('translatePlural', () => {
  test('translatePlural ru: count=1 -> .one', () => {
    assert.equal(translatePlural('ru', 'summary.token', 1, { tokens: 1 }), '1 токен');
  });
  test('translatePlural ru: count=2-4 -> .few', () => {
    assert.equal(translatePlural('ru', 'summary.token', 2, { tokens: 2 }), '2 токена');
    assert.equal(translatePlural('ru', 'summary.token', 3, { tokens: 3 }), '3 токена');
    assert.equal(translatePlural('ru', 'summary.token', 4, { tokens: 4 }), '4 токена');
  });
  test('translatePlural ru: count=5+ -> .many', () => {
    assert.equal(translatePlural('ru', 'summary.token', 5, { tokens: 5 }), '5 токенов');
    assert.equal(translatePlural('ru', 'summary.token', 11, { tokens: 11 }), '11 токенов');
    assert.equal(translatePlural('ru', 'summary.token', 21, { tokens: 21 }), '21 токен');
    assert.equal(translatePlural('ru', 'summary.token', 22, { tokens: 22 }), '22 токена');
  });
  test('translatePlural en: count=1 -> .one', () => {
    assert.equal(translatePlural('en', 'summary.token', 1, { tokens: 1 }), '1 token');
  });
  test('translatePlural en: count=3 -> .other', () => {
    assert.equal(translatePlural('en', 'summary.token', 3, { tokens: 3 }), '3 tokens');
  });
  test('translatePlural de: count=1 -> .one', () => {
    assert.equal(translatePlural('de', 'summary.token', 1, { tokens: 1 }), '1 Token');
  });
  test('translatePlural de: count=3 -> .other', () => {
    assert.equal(translatePlural('de', 'summary.token', 3, { tokens: 3 }), '3 Tokens');
  });
});

describe('translateMsg', () => {
  test('translateMsg unwraps {key, params}', () => {
    assert.equal(translateMsg('en', { key: 'status.openedMeeting', params: { stem: 'xyz' } }), 'Opened meeting xyz');
  });
  test('translateMsg passes through a plain string', () => {
    assert.equal(translateMsg('en', 'plain text'), 'plain text');
  });
  test('translateMsg returns empty string for null', () => {
    assert.equal(translateMsg('en', null), '');
  });
  test('translateMsg uses fallbackKey on null', () => {
    assert.equal(translateMsg('en', null, 'common.yes'), 'Yes');
  });
  test('translateMsg renders a backend warning list', () => {
    assert.equal(
      translateMsg('en', [
        { key: 'warn.micNotRecorded' },
        { key: 'warn.themNotRecorded' },
      ]),
      'Microphone not recording; the transcript will be incomplete. · System audio not recorded; the transcript contains only the microphone.',
    );
  });
  test('translateMsg treats an empty warning list as absent', () => {
    assert.equal(translateMsg('en', []), '');
  });
});

describe('dictionary completeness', () => {
  test('UI_LANGUAGES lists all supported locales', () => {
    assert.deepEqual(UI_LANGUAGES.map((l) => l.key), ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi']);
  });
  test('all locales have identical key sets', () => {
    const locales = Object.keys(messages);
    const reference = Object.keys(messages.en).sort();
    for (const loc of locales) {
      if (loc === 'en') continue;
      const keys = Object.keys(messages[loc]).sort();
      assert.deepEqual(keys, reference, `${loc} key set differs from en`);
    }
  });
  test('backend literal message keys exist in all dictionaries', () => {
    for (const relativePath of ['../../gui/web_api.py', '../../credentials.py']) {
      const source = readFileSync(new URL(relativePath, import.meta.url), 'utf8');
      for (const match of source.matchAll(/_msg\(\s*['"]([^'"]+)['"]/g)) {
        for (const loc of Object.keys(messages)) {
          assert.ok(messages[loc][match[1]], `${loc} missing backend key: ${match[1]}`);
        }
      }
    }
  });
  test('Speech recognition and AI helper keys exist in all 15 locales', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = [
      'settings.modelsComputeTitle',
      'settings.modelsComputeAdapterNone',
      'settings.modelsComputeVram',
      'settings.modelsComputeCuda',
      'settings.modelsComputeCpu',
      'settings.modelsComputeNoRuntime',
      'settings.modelsAttentionTitle',
      'settings.modelsReasonNothingInstalled',
      'settings.modelsReasonRecognitionMissing',
      'settings.modelsReasonStreamingMissing',
      'settings.modelsReasonRuntimeMissing',
      'settings.modelsReasonSpeakersMissing',
      'settings.modelsReasonGroqKey',
      'settings.modelsReasonAiProvider',
      'settings.modelsUse',
      'settings.modelsActive',
      'settings.modelsRecommended',
      'settings.modelsAdvanced',
      'settings.modelsAdvancedDisk',
      'settings.modelsAdvancedRuntime',
      'settings.speechTab',
      'settings.aiHelperTab',
      'settings.speechLeadTitle',
      'settings.speechLead',
      'settings.aiLeadTitle',
      'settings.aiLead',
      'settings.modelsColModel',
      'settings.modelsColSize',
      'settings.modelsGroupLive',
      'settings.modelsGroupLiveHint',
      'settings.modelsGroupAccurate',
      'settings.modelsGroupAccurateHint',
      'settings.modelsGroupLight',
      'settings.modelsGroupLightHint',
      'settings.modelsGroupSpeakers',
      'settings.modelsGroupSpeakersHint',
      'settings.modelsWhenLive',
      'settings.modelsWhenAfter',
      'settings.modelsPick',
      'settings.providerReady',
      'settings.providerNoKey',
      'settings.providerNotSet',
      'settings.providerSoonShort',
    ];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, key);
        assert.notEqual(out, key, `${locale}: ${key} must be defined`);
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
      }
    }
  });
  test('the models-tab placeholders interpolate in every locale', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    for (const locale of locales) {
      assert.match(
        translate(locale, 'settings.modelsComputeVram', { size: '4 GB' }),
        /4 GB/,
        `${locale}: the VRAM line must show the size`,
      );
      assert.match(
        translate(locale, 'settings.modelsReasonRecognitionMissing', { name: 'Whisper medium' }),
        /Whisper medium/,
        `${locale}: the missing-model reason must name the model`,
      );
      assert.match(
        translate(locale, 'settings.modelsAdvancedDisk', { bytes: '1.2 GB' }),
        /1\.2 GB/,
        `${locale}: the disk line must show the size`,
      );
      assert.match(
        translate(locale, 'settings.modelsAdvancedRuntime', { version: 'protocol 1' }),
        /protocol 1/,
        `${locale}: the runtime line must show the version`,
      );
    }
  });
  test('native-feature keys exist in all 15 locales', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = [
      'engine.native',
      'sidebar.modelGroupNative',
      'sidebar.nativeEngineHint',
      'sidebar.nativeFinalOnly',
      'localSetup.componentNativeModel',
      'warn.nativeLanguageFallback',
      'improve.nativeGlossaryNote',
    ];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, key);
        assert.notEqual(out, key, `${locale}: ${key} must be defined`);
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
      }
    }
  });
  test('logs-feature keys exist in all 15 locales', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = [
      'logs.open',
      'logs.title',
      'logs.empty',
      'logs.copy',
      'logs.copied',
      'logs.copyFailed',
      'logs.save',
      'logs.saved',
      'logs.saveFailed',
      'logs.close',
      'logs.trimmed',
      'logs.count',
    ];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, key);
        assert.notEqual(out, key, `${locale}: ${key} must be defined`);
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
      }
    }
    assert.match(
      translate('en', 'logs.saved', { path: 'C:/tmp/a.txt' }),
      /C:\/tmp\/a\.txt/,
      'the saved toast must show the path',
    );
    assert.match(
      translate('ru', 'logs.trimmed', { count: 3 }),
      /3/,
      'the trim note must show the count',
    );
  });
  test('glossary-feature keys exist in all 15 locales', () => {
    const locales = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];
    const keys = [
      'glossary.counterTerms',
      'glossary.counterPrompt',
      'glossary.counterTruncated',
      'glossary.counterBudget',
      'glossary.counterExcluded',
      'glossary.dragToReorder',
      'glossary.draftTarget',
      'glossary.draftExternal',
      'glossary.externalHint',
      'glossary.externalPromptLabel',
      'glossary.externalCopy',
      'glossary.externalCopied',
      'glossary.externalCopyFailed',
      'glossary.externalPaste',
      'glossary.externalImport',
      'glossary.externalErrorHint',
      'glossary.generateMore',
      'glossary.generateMoreCount',
      'error.draftImportFailed',
      'glossary.excludeFromPrompt',
      'glossary.includeInPrompt',
      'glossary.excludedHint',
      'glossary.manage',
      'glossary.search',
      'glossary.addTerm',
      'glossary.edit',
      'glossary.empty',
      'glossary.autoApplyDesc',
      'glossary.autoAppliedTitle',
      'glossary.autoAppliedHint',
      'glossary.generate',
      'glossary.generateHint',
      'glossary.draftName',
      'glossary.draftDescription',
      'glossary.draftSave',
      'glossary.draftDirty',
      'glossary.draftTitle',
      'glossary.draftGenerated',
      'glossary.draftNotReady',
      'glossary.draftManual',
      'error.draftDescriptionRequired',
      'error.draftProviderNotReady',
    ];
    for (const locale of locales) {
      for (const key of keys) {
        const out = translate(locale, key);
        assert.notEqual(out, key, `${locale}: ${key} must be defined`);
        assert.notEqual(out, '', `${locale}: ${key} must not be empty`);
      }
    }
  });
  test('English bootstrap state has no Russian device placeholder flash', () => {
    const bootstrap = get(settings);
    assert.equal(bootstrap.ui_language, 'en');
    assert.ok(bootstrap.mic_values.every(({ name }) => !/[\u0410-\u042f\u0430-\u044fЁё]/.test(name)));
    assert.ok(bootstrap.loopback_values.every(({ name }) => !/[\u0410-\u042f\u0430-\u044fЁё]/.test(name)));
  });
});

describe('reactive stores', () => {
  test('reactive translator store switches from en to ru at runtime', () => {
    setLanguage('en');
    assert.equal(get(reactiveT)('sidebar.recording'), 'Record');
    setLanguage('ru');
    assert.equal(get(reactiveT)('sidebar.recording'), 'Запись');
    assert.equal(getLanguage(), 'ru');
  });
  test('reactive message store retranslates an existing payload', () => {
    const payload = { key: 'error.noActiveRecording' };
    setLanguage('en');
    assert.equal(get(reactiveMsg)(payload), 'No active recording.');
    setLanguage('ru');
    assert.equal(get(reactiveMsg)(payload), 'Нет активной записи.');
  });
});

describe('bridge locale switching', () => {
  test('successful language changes refresh the tray labels', async () => {
    const calls = [];
    trayApi.set_ui_language = async () => ({ ok: true, value: 'ru' });
    trayApi.configure_tray = async (...args) => calls.push(args);

    await setUiLanguage('ru');

    assert.equal(calls.length, 1);
    assert.equal(calls[0].length, 2);
  });
});

describe('resetRecordingUi', () => {
  test('new recording clears stale UI artifacts', () => {
    settings.update((value) => ({ ...value, mode: 'call' }));
    recState.set('idle');
    transcriptionState.set('ready');
    analysisState.set('ready');
    questionState.set('ready');
    status.set({ key: 'status.savedSegments', params: { count: 1 } });
    transcript.set([{ start: 0, speaker: 'me', text: 'old' }]);
    liveTranscript.set([{ start: 0, speaker: 'me', text: 'old live' }]);
    level.set(0.8);
    channelHealth.set({ mode: 'call', me: { state: 'ok' }, them: { state: 'missing' } });
    captureWarning.set([{ key: 'warn.themNotRecorded' }]);
    hasWav.set(true);
    hasTranscript.set(true);
    transcriptSaveState.set('saved');
    transcriptionError.set({ key: 'error.unexpected' });
    analysis.set({ summary: 'old' });
    analysisError.set({ key: 'error.unexpected' });
    analysisFocus.set({ sections: ['tasks'], emphasis: 'detailed', instructions: 'keep' });
    questionError.set({ key: 'error.unexpected' });
    questionHistory.set([{ question: 'old' }]);
    recordingElapsed.set(8);
    currentMeeting.set({ stem: 'old' });
    view.set('transcript');

    settings.update((value) => ({
      ...value,
      analysis_focus: { sections: ['decisions', 'chapters'], emphasis: 'concise' },
    }));

    assert.equal(resetRecordingUi(), true);
    assert.equal(get(recordingElapsed), 0);
    assert.equal(get(captureWarning), '');
    assert.deepEqual(get(transcript), []);
    assert.deepEqual(get(channelHealth), { mode: 'call', me: null, them: null });
    assert.equal(get(hasWav), false);
    assert.equal(get(hasTranscript), false);
    assert.equal(get(analysis), null);
    // A new recording restores the persisted default focus, dropping the
    // per-meeting free-text instructions.
    assert.deepEqual(get(analysisFocus), {
      sections: ['decisions', 'chapters'],
      emphasis: 'concise',
      instructions: '',
    });
    assert.deepEqual(get(questionHistory), []);
    assert.equal(get(currentMeeting), null);
    assert.equal(get(view), 'recorder');
  });
});

describe('stage panel', () => {
  test('result keys the recorder and header still use exist in both locales', () => {
    for (const lang of ['en', 'ru']) {
      for (const key of [
        'rightbar.wavReady', 'rightbar.transcribe', 'rightbar.transcribeAgain',
        'rightbar.saveTranscript', 'rightbar.openFolder',
      ]) {
        assert.notEqual(translate(lang, key), key, `${key} must be defined for ${lang}`);
      }
    }
  });
  test('rightbar keys retired with the side panels are removed from both locales', () => {
    for (const lang of ['en', 'ru']) {
      for (const key of [
        'rightbar.startRecording', 'rightbar.useButtons', 'rightbar.creatingWav',
        'rightbar.processing', 'rightbar.micAndSystem', 'rightbar.processingTitle',
        'rightbar.results', 'rightbar.useLastWav', 'rightbar.saveFormatHint',
        'rightbar.transcribeHint',
        // The right column itself: idle card, meeting-details eyebrow,
        // recording plate, result line and its saved state.
        'rightbar.idleTitle', 'rightbar.idleHint', 'rightbar.meetingDetails',
        'rightbar.recordingOn', 'rightbar.recordingPaused', 'rightbar.saving',
        'rightbar.resultMeta', 'rightbar.transcriptSaved',
        'rightbar.transcribeProgress', 'rightbar.modelDownloadProgress',
      ]) {
        assert.equal(translate(lang, key), key, `${key} must be removed from ${lang}`);
      }
    }
  });
  test('live.askHint retired with the drawer draft note is removed from both locales', () => {
    for (const lang of ['en', 'ru']) {
      assert.equal(translate(lang, 'live.askHint'), 'live.askHint',
        'the removed draft note must not resolve');
    }
  });
});

// Regressions for the 2026-10-22 revision batch (docs/plans_bugs.md
// BUG-041/043/044): the checkbox-name and short-placeholder keys must exist
// in every locale, placeholders must stay short enough for the fixed-width
// fields they fill (BUG-043 measured 181px in the 258px right panel and 219px
// in the Ghost tier grid; the caps below are the char-budget of the longest
// current locale plus headroom), and the animations description must read in
// the positive polarity next to a Yes/No state.
describe('2026-10-22 revision locale contracts', () => {
  const LOCALES = ['en', 'ru', 'de', 'es', 'fr', 'pt', 'zh', 'ja', 'ko', 'tr', 'it', 'pl', 'uk', 'id', 'vi'];

  test('glossary.autoApply exists in all 15 locales', () => {
    for (const locale of LOCALES) {
      const out = translate(locale, 'glossary.autoApply');
      assert.notEqual(out, 'glossary.autoApply', `${locale}: glossary.autoApply must be defined`);
      assert.notEqual(out, '', `${locale}: glossary.autoApply must not be empty`);
    }
  });

  test('ghost.modelDefaultPlaceholder exists in all 15 locales', () => {
    for (const locale of LOCALES) {
      const out = translate(locale, 'ghost.modelDefaultPlaceholder');
      assert.notEqual(out, 'ghost.modelDefaultPlaceholder', `${locale}: the short placeholder must be defined`);
      assert.notEqual(out, '', `${locale}: the short placeholder must not be empty`);
    }
  });

  test('meeting-detail and ghost placeholders fit their fixed-width fields', () => {
    const caps = [
      ['recorder.titlePlaceholder', 26],
      ['recorder.themNamePlaceholder', 26],
      ['ghost.modelDefaultPlaceholder', 32],
    ];
    for (const locale of LOCALES) {
      for (const [key, cap] of caps) {
        const out = translate(locale, key);
        assert.ok(out.length <= cap, `${locale}: ${key} is ${out.length} chars (cap ${cap}) — long placeholders get clipped (BUG-043)`);
      }
    }
  });

  test('the animations description reads as the effect of turning OFF (BUG-044)', () => {
    // Next to a Yes/No state label the sentence must not claim the
    // animations are already off; it names the switch-off as the saver.
    assert.match(translate('en', 'settings.animationsDesc'), /Turn off/, 'en must phrase the saving as turning off');
    assert.match(translate('ru', 'settings.animationsDesc'), /Выключение/, 'ru must phrase the saving as turning off');
    assert.doesNotMatch(
      translate('en', 'settings.animationsDesc'), /by disabling decorative animations/,
      'the old inverted phrasing must not return',
    );
  });
});
