# Onboarding v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fresh installs open in the Windows UI language with a language switcher inside the first-run guide; the guide drops the scenario step (mic → path); sidebar mode labels lose NLP jargon.

**Architecture:** Three independent layers, one batch. Backend: autodetect hooks the fresh-install branch of `settings.load()` behind two small helpers. Frontend: the pure step machine in `lib/guide.js` shrinks to `['mic', 'path']`, `FirstRunGuide.svelte` loses the scenario branch and gains a footer language `<select>` that reuses the exact Settings→bridge language path. Strings: 4 guide keys removed and 2 mode keys rewritten across all 15 locales; the i18n parity test (`frontend/tests/i18n.test.mjs:150-155`) enforces exact key-set equality with `messages.en`, so any missed locale fails CI.

**Tech Stack:** Python 3.12 (ctypes Win32, stdlib only), Svelte 5 + Vite, pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2026-08-31-onboarding-v2-design.md`

## Global Constraints

- Version: bump `config.APP_VERSION` from `"0.1.0-alpha.156"` to `"0.1.0-alpha.157"` in Task 5; sync `README.md` "Current release" and the AGENTS.md header note in the same commit. No other commit bumps the version.
- Every user-facing string lives in **all 15** locale tables under `frontend/src/lib/i18n/locales/` (en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi). Never hardcode.
- Autodetect runs **only** when `settings.json` did not exist before `load()`. An existing file without the `ui_language` key keeps the current forced-`"en"` rule (upgrade path). A corrupt file is an existing file → `"en"`.
- pytest runs via the project venv: `.venv\Scripts\python.exe -m pytest tests/ -v` (bare `pytest` on system Python fails on imports — environment, not regression).
- After any `frontend/` change: `cd frontend && npm run build` must succeed before the task is done.
- One review-gate run per final diff (`tools/review.sh` after the squash in Task 5); per-task commits are checkpoints and get squashed (Task 5, Step 6) per the repo's squash-unpushed-work convention.
- No AI/tool attribution in commit messages.

---

### Task 1: Backend — OS UI language autodetect on fresh install

**Files:**
- Modify: `settings.py` (fresh-install branch at `load()`, currently lines 289-291; add two helpers near it)
- Test: `tests/test_settings.py` (replace `test_fresh_install_defaults_ui_language_to_en`, lines 186-191; keep lines 220-243 untouched)

**Interfaces:**
- Produces: `settings.detect_os_ui_language() -> str` (one of `config.UI_LANGUAGES`, never raises) and `settings._windows_ui_language() -> str` (raises off Windows). Later tasks and `get_initial_state` need no changes — `ui_language` flows through the existing `Settings` dataclass.

- [ ] **Step 1: Write the failing tests**

In `tests/test_settings.py`, replace `test_fresh_install_defaults_ui_language_to_en` with:

```python
def test_fresh_install_detects_os_ui_language(tmp_path, monkeypatch):
    monkeypatch.setattr("settings.detect_os_ui_language", lambda: "ru")
    path = tmp_path / "settings.json"
    assert not path.exists()
    settings = load(path)
    assert settings.ui_language == "ru"
    assert settings.validate() == []


def test_fresh_install_unsupported_os_language_falls_back_to_en(tmp_path, monkeypatch):
    monkeypatch.setattr("settings.detect_os_ui_language", lambda: "cs")
    assert load(tmp_path / "settings.json").ui_language == "en"


def test_detect_os_ui_language_falls_back_when_windows_api_missing(monkeypatch):
    def boom():
        raise RuntimeError("not win32")

    monkeypatch.setattr("settings._windows_ui_language", boom)
    assert settings_mod.detect_os_ui_language() == "en"


def test_detect_os_ui_language_maps_windows_locale_name(monkeypatch):
    monkeypatch.setattr("settings._windows_ui_language", lambda: "pt_BR")
    assert settings_mod.detect_os_ui_language() == "pt"
```

`settings_mod` is the module import; if the test file currently uses `from settings import load, Settings`, add `import settings as settings_mod` at the top. (`pt_BR` must map to `"pt"` — code before `"_"`, validated against `config.UI_LANGUAGES`.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v -k "detect or fresh_install"`
Expected: FAIL — `AttributeError: module 'settings' has no attribute 'detect_os_ui_language'` (and the removed old name no longer collected).

- [ ] **Step 3: Implement**

In `settings.py`, add above `load()`:

```python
def _windows_ui_language() -> str:
    """Windows display language like "ru_RU"; raises anywhere else."""
    import ctypes
    import locale

    lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    return locale.windows_locale.get(int(lcid), "")


def detect_os_ui_language() -> str:
    """Best-effort OS UI language for fresh installs; falls back to "en"."""
    try:
        name = _windows_ui_language()
    except Exception:
        return "en"
    code = name.split("_")[0].lower()
    return code if code in UI_LANGUAGES else "en"
```

`UI_LANGUAGES` is already imported from `config` (`settings.py:32`). Then change the fresh-install branch in `load()`:

```python
    file_existed = path.exists()
    if not file_existed:
        log.info("settings: file missing, using defaults -> %s", path)
        return Settings(ui_language=detect_os_ui_language())
```

Do NOT touch the corrupt-JSON return (`return Settings()`) or the `"ui_language" not in raw` migration at lines 390-393 — both are existing-file paths that stay `"en"` by design.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v`
Expected: PASS, including the untouched `test_existing_install_without_key_defaults_ui_language_to_en` and `test_explicit_ui_language_is_honored`.

- [ ] **Step 5: Commit**

```bash
git add settings.py tests/test_settings.py
git commit -m "feat: fresh installs adopt the Windows UI language"
```

---

### Task 2: Frontend — guide step machine shrinks to mic → path

**Files:**
- Modify: `frontend/src/lib/guide.js` (whole file, 15 lines today)
- Modify: `frontend/src/lib/store.js:151` (guideState default)
- Test: `frontend/tests/guide.test.mjs` (rewrite steps/canAdvance tests and `resetGuide`)

**Interfaces:**
- Produces: `GUIDE_STEPS = ['mic', 'path']`; `canAdvance(step, { micSeen, pathReady })` (the `mode` key disappears from the options object — Task 3 relies on this); `guideState` without a `mode` field, `step` defaulting to `'mic'`.

- [ ] **Step 1: Rewrite the failing tests**

In `frontend/tests/guide.test.mjs`, replace the first two tests and `resetGuide`:

```js
test('steps flow mic -> path -> null', () => {
  assert.deepEqual(GUIDE_STEPS, ['mic', 'path']);
  assert.equal(nextStep('mic'), 'path');
  assert.equal(nextStep('path'), null);
});

test('canAdvance gates each step on its own fact', () => {
  assert.equal(canAdvance('mic', { micSeen: true }), true);
  assert.equal(canAdvance('mic', { micSeen: false }), false);
  assert.equal(canAdvance('path', { pathReady: true }), true);
  assert.equal(canAdvance('path', { pathReady: false }), false);
  assert.equal(canAdvance('unknown', {}), false);
});

// Reset to the exact initial shape so store assertions are order-independent.
function resetGuide() {
  guideState.set({
    open: false, variant: null, step: 'mic',
    micSeen: false, pathKind: '', pathReady: false, handoffPending: false,
  });
}
```

Everything else in the file (applyFirstRunOffer tests, mic_test_level test) stays as-is.

- [ ] **Step 2: Run tests to verify they fail**

Run: `node --test frontend/tests/guide.test.mjs`
Expected: FAIL — `GUIDE_STEPS` is still `['scenario', 'mic', 'path']`.

- [ ] **Step 3: Implement**

`frontend/src/lib/guide.js` becomes:

```js
// First-run guide step machine: pure, node-testable. The wizard cannot
// advance past a step until that step produced its one fact. Scenario choice
// left onboarding in v2: mode stays whatever settings saved (call by default),
// Room is picked in the sidebar like any other time.
export const GUIDE_STEPS = ['mic', 'path'];

export function nextStep(step) {
  const index = GUIDE_STEPS.indexOf(step);
  return index >= 0 && index < GUIDE_STEPS.length - 1 ? GUIDE_STEPS[index + 1] : null;
}

export function canAdvance(step, { micSeen = false, pathReady = false } = {}) {
  if (step === 'mic') return Boolean(micSeen);
  if (step === 'path') return Boolean(pathReady);
  return false;
}
```

In `frontend/src/lib/store.js` (guideState default, line ~148-157): drop the `mode: '',` field and change `step: 'scenario'` to `step: 'mic'`; update the block comment above it (`scenario → mic → path` → `mic → path`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `node --test frontend/tests/guide.test.mjs`
Expected: PASS (all tests in the file).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/guide.js frontend/src/lib/store.js frontend/tests/guide.test.mjs
git commit -m "feat: first-run guide steps are mic check then transcription path"
```

---

### Task 3: Frontend — FirstRunGuide loses the scenario branch, gains the language selector

**Files:**
- Modify: `frontend/src/components/FirstRunGuide.svelte` (imports ~lines 8-23; state ~27-35; stuck gate line 38-40; open-effect line 58-72; `pickLocal` line 180; `pickScenario` lines 140-157; template branch lines 280-304; footer lines 391-401; styles)
- Modify: all 15 `frontend/src/lib/i18n/locales/*.js` (remove 4 guide keys)

**Interfaces:**
- Consumes: `GUIDE_STEPS`/`canAdvance` from Task 2 (no `mode`), `applyLocale`/`locale` from `lib/i18n.svelte.js`, `setUiLanguage` from `lib/bridge.js:1032` (persists via `set_ui_language` **and** reconfigures the tray immediately — no extra work needed), `UI_LANGUAGES` from `lib/i18n/index.js`, existing i18n key `settings.interfaceLanguage` (aria-label; no new key).
- Produces: `guideState` without `mode`; the guide never calls `set_mode`.

- [ ] **Step 1: Component script changes**

1. Icons: `import { Cloud, Loader, ShieldCheck } from 'lucide-svelte';` (drop `PhoneCall`, `Users`).
2. i18n/bridge imports:

```js
import { applyLocale, locale, msg, t } from '../lib/i18n.svelte.js';
import { UI_LANGUAGES } from '../lib/i18n/index.js';
import { call, showToast, setUiLanguage } from '../lib/bridge.js';
```

3. Delete `let roomError = null;` and its two reset sites (open-effect line ~62, `pickScenario` line ~142).
4. Delete the whole `pickScenario` function (lines ~140-157).
5. Stuck gate (line ~38): `$guideState.step === 'scenario'` → `$guideState.step === 'mic'`.
6. Header comment (lines 2-4): "scenario -> mic check -> transcription path" → "mic check -> transcription path".
7. In `pickLocal`, replace the plan call — mode lives in settings now (a Settings re-run by a room-mode user keeps the honest pyannote component list):

```js
plan = await call('get_local_setup_plan', 'local', get(settings).mode || 'call');
```

8. Add the language handler next to the other handlers:

```js
  // Same path as Settings → Appearance: optimistic store, reactive UI,
  // bridge persists and reconfigures the tray in the new language.
  function changeLanguage(event) {
    const value = event.target.value;
    settings.update((s) => ({ ...s, ui_language: value }));
    applyLocale(value);
    setUiLanguage(value);
  }
```

Note (no code change needed): with the default step now `'mic'`, the open-effect starts the mic probe while a stuck card is still up. That is benign and useful — the meter is already warm when the user accepts; `close()`/`declineStuck()` stop it via `stopMicTest()`.

- [ ] **Step 2: Template changes**

1. Delete the entire scenario `{:else if $guideState.step === 'scenario'} ...` branch (lines ~280-304, including the roomError paragraph).
2. Footer — selector first, `margin-right: auto` parks the Continue button on the right (`.foot` is `display:flex; justify-content:flex-end; gap:9px`, `Dialog.svelte:110`). The selector renders on every step including the stuck card:

```svelte
    <svelte:fragment slot="footer">
      <select
        class="guide-lang"
        value={$locale}
        on:change={changeLanguage}
        aria-label={$t('settings.interfaceLanguage')}
      >
        {#each UI_LANGUAGES as lang (lang.key)}
          <option value={lang.key}>{lang.label}</option>
        {/each}
      </select>
      {#if !stuckCard}
        <button
          class="btn btn-primary"
          disabled={!micError && (localBusy || !canAdvance($guideState.step, $guideState))}
          on:click={advance}
        >
          {$t($guideState.step === 'path' ? 'guide.finish' : 'guide.continue')}
        </button>
      {/if}
    </svelte:fragment>
```

- [ ] **Step 3: Style**

Add to the component `<style>`:

```css
  .guide-lang {
    margin-right: auto;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg-elev-2);
    color: var(--text);
  }
```

- [ ] **Step 4: Remove the 4 scenario i18n keys from all 15 locales**

Delete these lines from **every** file in `frontend/src/lib/i18n/locales/` (en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi):

- `'guide.scenarioLead': ...`
- `'guide.scenarioCall': ...`
- `'guide.scenarioRoom': ...`
- `'guide.roomBlocked': ...`

Verification is automatic: the i18n parity test fails on any locale that keeps a key `en` lost (or vice versa).

- [ ] **Step 5: Build and run the suites**

Run: `cd frontend && npm run build` — zero errors.
Run: `node --test --test-concurrency=1 frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs` — PASS (live-qa/live-sidebar drive the guide store indirectly).

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/FirstRunGuide.svelte frontend/src/lib/i18n/locales/
git commit -m "feat: guide opens on the mic check with an in-dialog language switcher"
```

---

### Task 4: Frontend — setup-again reset and jargon-free mode labels

**Files:**
- Modify: `frontend/src/components/SettingsDialog.svelte:670-681` (`runSetupAgain`)
- Modify: all 15 `frontend/src/lib/i18n/locales/*.js` (`mode.room`, `mode.online`)
- Modify: `docs/superpowers/specs/2026-08-31-onboarding-v2-design.md` (two factual syncs)

**Interfaces:**
- Consumes: Task 2's `guideState` shape (no `mode` field — `runSetupAgain` must seed exactly that shape).
- Produces: final user-visible strings for `mode.call` / `mode.room` / `mode.online`.

- [ ] **Step 1: runSetupAgain**

```js
  // Re-run the first-run guide from Settings (Settings → General). The exact
  // reset shape restarts the mic → path wizard from scratch; FirstRunGuide
  // renders the full wizard for the 'settings' variant (only 'stuck' at the
  // mic step shows the compact card).
  function runSetupAgain() {
    guideState.set({
      open: true,
      variant: 'settings',
      step: 'mic',
      micSeen: false,
      pathKind: '',
      pathReady: false,
      handoffPending: false,
    });
  }
```

- [ ] **Step 2: Rewrite `mode.room` and `mode.online` in all 15 locales**

`mode.call` stays unchanged. English source of truth; every locale gets the same two keys rewritten:

- **en:** `'mode.room': 'In-person meeting — one mic records everyone, voices labeled'`, `'mode.online': 'Group call — mic + system audio, each speaker labeled'`
- **ru:** `'Встреча в комнате — один микрофон пишет всех, голоса подписаны'`, `'Групповой звонок — микрофон + системный звук, каждый спикер подписан'`
- **uk:** `'Зустріч у кімнаті — один мікрофон пише всіх, голоси підписано'`, `'Груповий дзвінок — мікрофон + системний звук, кожного спікера підписано'`
- **de:** `'Meeting vor Ort — ein Mikrofon erfasst alle, Stimmen werden benannt'`, `'Gruppenanruf — Mikrofon + Systemton, jeder Sprecher wird benannt'`
- **es:** `'Reunión presencial — un micrófono graba a todos, voces identificadas'`, `'Llamada grupal — micrófono + audio del sistema, cada hablante identificado'`
- **fr:** `'Réunion en présentiel — un micro enregistre tout le monde, voix identifiées'`, `'Appel de groupe — micro + audio système, chaque intervenant identifié'`
- **pt:** `'Reunião presencial — um microfone grava todos, vozes identificadas'`, `'Chamada em grupo — microfone + áudio do sistema, cada falante identificado'`
- **it:** `'Riunione in presenza — un microfono registra tutti, voci etichettate'`, `'Chiamata di gruppo — microfono + audio di sistema, ogni parlante etichettato'`
- **pl:** `'Spotkanie na żywo — jeden mikrofon nagrywa wszystkich, głosy są oznaczone'`, `'Połączenie grupowe — mikrofon + dźwięk systemowy, każdy mówca oznaczony'`
- **tr:** `'Yüz yüze toplantı — tek mikrofon herkesi kaydeder, sesler etiketlenir'`, `'Grup araması — mikrofon + sistem sesi, her konuşan etiketlenir'`
- **zh:** `'线下会议 — 一个麦克风收录所有人，自动标注说话人'`, `'群组通话 — 麦克风 + 系统声音，标注每位说话人'`
- **ja:** `'対面会議 — 1つのマイクで全員を録音し、発話者を表示'`, `'グループ通話 — マイク + システム音声、発話者ごとに表示'`
- **ko:** `'대면 회의 — 마이크 하나로 모두를 녹음하고 발화자가 표시됩니다'`, `'그룹 통화 — 마이크 + 시스템 소리, 발화자별 표시'`
- **id:** `'Rapat tatap muka — satu mikrofon merekam semua, suara diberi label'`, `'Panggilan grup — mikrofon + audio sistem, setiap pembicara diberi label'`
- **vi:** `'Họp trực tiếp — một mic thu mọi người, giọng nói được gắn nhãn'`, `'Cuộc gọi nhóm — mic + âm thanh hệ thống, gắn nhãn từng người nói'`

- [ ] **Step 3: Sync the two spec lines implementation corrected**

In `docs/superpowers/specs/2026-08-31-onboarding-v2-design.md`:

1. "top-right corner of the guide dialog" → "left side of the guide dialog footer" (implementation found `.foot` is a right-aligned flex row, `Dialog.svelte:110`).
2. Tray sentence → "the shared bridge `setUiLanguage` (`bridge.js:1032`) reconfigures the tray immediately with the new locale, so the guide selector needs no extra tray work."

- [ ] **Step 4: Build and test**

Run: `cd frontend && npm run build` — zero errors.
Run: `node --test frontend/tests/i18n.test.mjs` — PASS (parity + no stale keys).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/SettingsDialog.svelte frontend/src/lib/i18n/locales/ docs/superpowers/specs/2026-08-31-onboarding-v2-design.md
git commit -m "feat: setup-again restarts at the mic check and mode labels drop jargon"
```

---

### Task 5: Docs, version bump, full suites, squash

**Files:**
- Modify: `config.py:19` (`APP_VERSION`)
- Modify: `README.md` (release line, `first_run_guide_done` paragraph ~lines 264-267, test counts)
- Modify: `AGENTS.md` (release note at top, test counts)
- Modify: `FRONTEND.md` (~line 126-128 bridge contract wording if it names the scenario step, ~352-354 guideState fields, ~421 `lib/guide.js` description)
- Modify: `BACKEND.md` (`ui_language` rule wherever it documents settings keys)

**Interfaces:**
- Consumes: everything above. Produces: the single squashed batch commit.

- [ ] **Step 1: Version bump**

`config.py:19` → `APP_VERSION = "0.1.0-alpha.157"`. Sync the same string into `README.md` "Current release" and the AGENTS.md header ("Current release: **v0.1.0-alpha.157**").

- [ ] **Step 2: Documentation**

1. `README.md` (~264-267): after the `first_run_guide_done` sentence add: "A fresh install (no `settings.json` yet) seeds `ui_language` from the Windows display language when it is one of the 15 supported UI languages; upgraded installs without an explicit choice stay on English, and any saved choice always wins."
2. `FRONTEND.md`: guideState description → "the mic → path step-machine fields of `lib/guide.js`"; the `lib/guide.js` bullet → "pure first-run-guide step machine (mic → path)"; check the bridge-contract text near line 126-128 for any claim that the guide calls `set_mode` (it no longer does) and fix it.
3. `BACKEND.md`: in the settings/`ui_language` section add the autodetect rule (fresh file only; existing files keep English; explicit choice always wins).
4. Test counts: replace Task 1's removed test with 4 new ones → run the suites (Step 3) and write the **actual** totals into `README.md` and `AGENTS.md` (expected ≈776 pytest / unchanged 16 node files — trust the output, not this estimate).

- [ ] **Step 3: Full verification**

Run: `.venv\Scripts\python.exe -m pytest tests/ -v` — all PASS (the Custom-API mock-server smoke test may fail environmentally per repo history; verify the failure reproduces on a pristine tree before treating it as a regression).
Run: `node --test --test-concurrency=1 frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/models.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs` — all PASS.
Run: `cd frontend && npm run build` — zero errors.

- [ ] **Step 4: Manual smoke (packaged or `launch.bat` dev run)**

1. Delete `%APPDATA%`-located `settings.json` (or point `STORAGE_DIR` at a temp dir), launch, confirm the UI opens in the OS language (ru on this machine) and the guide shows mic check — no scenario cards.
2. Switch language via the guide footer select — UI and tray flip immediately; restart keeps the choice.
3. Settings → "Set up again" — wizard restarts at mic check.

- [ ] **Step 5: Review gate**

```bash
git add config.py README.md AGENTS.md FRONTEND.md BACKEND.md docs/ && tools/review.sh
```

Stage explicitly — the tree carries unrelated dirty files (the Confluence workflow doc, its README index line, `screenshots/`, `.playwright-mcp/`) that must not enter this batch.

Act on findings per AGENTS.md policy (fix real ones; advisory exit 2 → one run, then proceed).

- [ ] **Step 6: Squash into one batch commit**

```bash
git reset --soft 4f378da
git commit -m "feat: onboarding v2 — OS-language start, mic-first guide, plain mode labels

Fresh installs seed the UI language from Windows and can switch it inside
the guide; the wizard drops the scenario gate (mode stays call, Room lives
in the sidebar), and sidebar mode labels describe outcomes instead of
NLP terms. Bump 0.1.0-alpha.156 -> 0.1.0-alpha.157."
```

`4f378da` is the last docs commit (plan fixups, sitting on the plan and spec commits) — the squash folds the five task commits into one feat commit and leaves all docs commits separate. If the review gate returned real findings fixed after Step 5, include those fixes in this final tree.
