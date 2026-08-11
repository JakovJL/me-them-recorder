# Animations Setting + Recorder rAF Parking — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a persisted "Animations" preference (Settings → Appearance, **on by default**) that disables decorative motion app-wide to reduce CPU/battery load, and make the recorder's `requestAnimationFrame` loop park while idle under reduced motion so the app idles at ~0% CPU.

**Architecture:** One boolean `animations` (default `true`) flows through the existing settings pipeline (`settings.py` field → `WebApi.set_animations` → `settings` bridge event → Svelte store). The frontend derives a single reduced-motion signal — `animations === false` **or** the OS `prefers-reduced-motion` — defined once as the pure helper `motionReduced()` in a new `frontend/src/lib/motion.js`. The app toggle applies a `motion-off` class on `<html>`; a curated CSS kill-list in `theme.css` freezes decorative CSS animations/transitions while explicitly re-enabling `.spin` loaders (essential progress feedback). `Recorder.svelte` consumes the same signal **reactively** (settings-store subscription + media-query listener) to skip its decorative rAF work and park the loop entirely when nothing essential is being drawn.

**Tech Stack:** Python 3.12 + pytest (no new deps); Svelte 5 + Vite (node:test, jsdom); 15 i18n locale files.

## Global Constraints

- Work on the current `main` branch (working tree clean at plan time). Each commit stages **only the explicit paths listed**, never `git add -A`.
- Python tests run with the project venv, POSIX path in Git Bash: `.venv/Scripts/python.exe -m pytest <file> -v`. The system Python lacks pinned deps and fails on import.
- Frontend tests: `node --test frontend/tests/<file>.test.mjs` (no venv needed). The documented full-suite command in `README.md`, `docs/testing/TEST_PLAN.md`, and `AGENTS.md` must stay valid: **do not create new test files** — append to existing ones.
- `frontend/tests/i18n.test.mjs` enforces key parity: every new i18n key must be added to **all 15 locale files** under `frontend/src/lib/i18n/locales/`.
- No new runtime dependencies. Do not touch existing `@media (prefers-reduced-motion: reduce)` blocks — they keep handling the OS signal; the `motion-off` class handles the app signal.
- Semantics: `animations` defaults to `true` (animated). Disabling it means **decorative** motion is off; essential feedback always stays — `.spin` loaders (model download, transcription, analysis, Q&A), live level meters, recording state colors. The OS `prefers-reduced-motion` preference is still honored independently (either signal disables decorative motion).
- All user-facing strings go through `$t`/`$msg`; the backend emits only locale-agnostic `{key, params}` payloads. New i18n keys: `settings.sectionMotion`, `settings.animations`, `settings.animationsDesc`.
- Windows-first app; all shell commands POSIX (Git Bash).

---

### Task 1: Persist the `animations` preference in `settings.py`

**Files:**
- Modify: `settings.py` — add the dataclass field after `theme_style` (~line 139); add validation in `validate()` (~line 200); add load-time coercion in `load()` near the `theme_style` handling (~line 330)
- Test: `tests/test_settings.py` (append)

**Interfaces:**
- Produces:
  - `Settings.animations: bool = True`
  - `load(path)` coerces a non-bool saved value back to `True` (default), so old/corrupt `settings.json` files keep working.
  - `validate()` returns a problem string for a non-bool `animations`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_settings.py`:

```python
def test_animations_defaults_on_and_invalid_saved_value_migrates(tmp_path):
    assert Settings().animations is True
    assert Settings(animations=False).validate() == []
    assert Settings(animations="yes").validate(), "non-bool must be flagged"

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"animations": "yes"}), encoding="utf-8")
    assert load(path).animations is True
    assert load(path).validate() == []

    path.write_text(json.dumps({"animations": False}), encoding="utf-8")
    assert load(path).animations is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/test_settings.py -v`
Expected: FAIL — `AttributeError: 'Settings' object has no attribute 'animations'`

- [ ] **Step 3: Implement the field, validation, and load coercion**

In `settings.py`, in the `Settings` dataclass, immediately after the `theme_style` field:

```python
    # Visual style of the UI, independent of the dark/light theme:
    # "studio" (current amber console desk) | "indigo" (the former
    # indigo-accent look with system fonts).
    theme_style: str = "studio"
    # Whether decorative UI animations are enabled. False applies the app's
    # reduced-motion mode (an in-app override of prefers-reduced-motion,
    # default on). Essential feedback (spinners, meters, state colors) stays.
    animations: bool = True
```

In `validate()`, next to the `theme_style` check:

```python
        if not isinstance(self.animations, bool):
            problems.append("animations должно быть true или false")
```

In `load()`, next to the `theme_style` coercion:

```python
    if not isinstance(merged.get("animations"), bool):
        merged["animations"] = True
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/test_settings.py -v`
Expected: PASS (the new test plus the existing suite)

- [ ] **Step 5: Commit**

```bash
git add settings.py tests/test_settings.py
git commit -m "feat: persist the animations preference in settings"
```

---

### Task 2: Expose `set_animations` over the bridge

**Files:**
- Modify: `gui/web_api.py` — add `"animations"` to `get_initial_state()` right after the `"theme_style"` key (~line 638); add `set_animations` next to `set_theme_style` (~line 2782)
- Test: `tests/test_web_api_settings.py` (append; also extend the "all user setting changes are persisted immediately" test)

**Interfaces:**
- Consumes: `Settings.animations` (Task 1).
- Produces:
  - `WebApi.set_animations(enabled: bool) -> None` — bool-coerces, persists via `_persist_settings()`, emits `{"kind": "settings", "payload": {"animations": <bool>}}` (the generic `settings` event the frontend already merges).
  - `get_initial_state()` includes `"animations": bool`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_web_api_settings.py`:

```python
def test_set_animations_persists_and_emits_settings_event(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_animations(False)
    assert api.settings.animations is False
    events = api.poll()
    assert any(
        event == {"kind": "settings", "payload": {"animations": False}}
        for event in events
    )

    api.set_animations(1)
    assert api.settings.animations is True
    events = api.poll()
    assert any(
        event == {"kind": "settings", "payload": {"animations": True}}
        for event in events
    )
```

Also extend the existing `test_all_user_setting_changes_are_persisted_immediately` (same file): after the `api.set_theme_style("indigo")` line add `api.set_animations(False)`, change `assert len(snapshots) == 11` to `assert len(snapshots) == 12`, and add `"animations": False` to the `expected` dict.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_web_api_settings.py -v`
Expected: FAIL — `AttributeError: 'WebApi' object has no attribute 'set_animations'`

- [ ] **Step 3: Implement the setter and initial state**

In `gui/web_api.py`, in `get_initial_state()`, right after `"theme_style": self.settings.theme_style,`:

```python
            "animations": self.settings.animations,
```

In `gui/web_api.py`, right after `set_theme_style`:

```python
    def set_animations(self, enabled: bool) -> None:
        self.settings.animations = bool(enabled)
        self._persist_settings()
        self._put("settings", {"animations": bool(enabled)})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_web_api_settings.py -v`
Expected: PASS (new tests + the extended count test)

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_web_api_settings.py
git commit -m "feat: expose set_animations over the bridge"
```

---

### Task 3: Frontend plumbing — `motion.js`, store default, `applyMotion`, CSS kill-list, first-paint

**Files:**
- Create: `frontend/src/lib/motion.js`
- Modify: `frontend/src/lib/store.js:13` — add `animations: true` after `theme_style: 'studio',`
- Modify: `frontend/src/lib/bridge.js` — `MOTION_STORAGE_KEY` (~line 17), `applyMotion` export after `applyThemeStyle` (~line 48), `let unsubMotion = null` next to `let unsubMeetingGlossary = null` (~line 68), dev-API `state.animations: true` after `theme_style` (~line 78), dev stub `set_animations` after `set_theme_style: ok` (~line 180), subscription in `init()` right after `settings.set(...)` (~line 815)
- Modify: `frontend/src/styles/theme.css` — append the kill-list at the end of the file (~line 334)
- Modify: `frontend/index.html` — first-paint class inside the inline script (~line 13)
- Test: `frontend/tests/primitives.test.mjs` (append a `motion.js` describe block; add a top-level import); `frontend/tests/recorder.test.mjs` (append `settings` store/event tests)

**Interfaces:**
- Consumes: initial-state key `animations` (Task 2).
- Produces:
  - `motionReduced(animationsEnabled, prefersReducedMotion) -> boolean` — pure helper, the single definition of "reduced motion is active": `animationsEnabled === false || prefersReducedMotion === true`.
  - `applyMotion(enabled)` — toggles class `motion-off` on `document.documentElement` and caches `'off'`/`'on'` under localStorage key `me-them-motion`.
  - Dev fake API: `set_animations(value)` mutates `state.animations` and returns `{ok, value}`.
  - `<html class="motion-off">` when the preference is off, from first paint on (index.html) and reactively thereafter (store subscription).

- [ ] **Step 1: Write the failing tests**

Append to `frontend/tests/primitives.test.mjs` — add this top-level import next to the existing `store.js` import:

```js
const { motionReduced } = await import('../src/lib/motion.js');
```

and this describe block at the end of the file:

```js
// --- motion.js (reduced-motion signal) --------------------------------------

describe('motion.js', () => {
  test('animations enabled and no OS preference means full motion', () => {
    assert.equal(motionReduced(true, false), false);
    assert.equal(motionReduced(undefined, false), false, 'missing setting defaults to animated');
  });
  test('the app toggle alone disables motion', () => {
    assert.equal(motionReduced(false, false), true);
  });
  test('the OS preference alone disables motion', () => {
    assert.equal(motionReduced(true, true), true);
  });
  test('either signal disables motion (OR semantics)', () => {
    assert.equal(motionReduced(false, true), true);
  });
});
```

Append to `frontend/tests/recorder.test.mjs`:

```js
test('store seeds animations on by default', async () => {
  const source = await readFile(
    new URL('../src/lib/store.js', import.meta.url),
    'utf8',
  );
  assert.match(source, /animations:\s*true/, 'store default enables animations');
});

test('settings event toggles the animations preference', () => {
  applyEvent({ kind: 'settings', payload: { animations: false } });
  assert.equal(get(settings).animations, false);
  applyEvent({ kind: 'settings', payload: { animations: true } });
  assert.equal(get(settings).animations, true);
});
```

Note: the default is seeded at runtime from `get_initial_state().animations`, so the store's own default is asserted via its source (`readFile` is already imported in this file); the `settings` event test covers the live toggle path.

- [ ] **Step 2: Run tests to verify they fail**

Run: `node --test frontend/tests/primitives.test.mjs frontend/tests/recorder.test.mjs`
Expected: FAIL — `ERR_MODULE_NOT_FOUND: ../src/lib/motion.js` (module does not exist yet)

- [ ] **Step 3: Create `motion.js` and wire the plumbing**

Create `frontend/src/lib/motion.js`:

```js
// Reduced-motion signal: the single definition of when decorative motion is
// disabled. The app "Animations" preference (Settings → Appearance, on by
// default) OR the OS prefers-reduced-motion preference — either one wins.
export function motionReduced(animationsEnabled, prefersReducedMotion) {
  return animationsEnabled === false || prefersReducedMotion === true;
}
```

In `frontend/src/lib/store.js`, in the `settings` writable default, right after `theme_style: 'studio',`:

```js
  animations: true,
```

In `frontend/src/lib/bridge.js`:

1. Near the other storage-key constants:

```js
// First-paint cache for the "Animations" preference; absence means animated.
// Kept in sync by applyMotion().
const MOTION_STORAGE_KEY = 'me-them-motion';
```

2. After `applyThemeStyle`:

```js
// Apply the app-level reduced-motion class and remember it for the next
// launch (first-paint cache, kept in sync like the theme). The OS
// prefers-reduced-motion media query keeps working independently.
export function applyMotion(enabled) {
  const off = motionReduced(enabled, false);
  document.documentElement.classList.toggle('motion-off', off);
  try {
    localStorage.setItem(MOTION_STORAGE_KEY, off ? 'off' : 'on');
  } catch {
    /* storage may be unavailable in some embedded contexts; the class is what matters */
  }
}
```

3. Next to `let unsubMeetingGlossary = null;`:

```js
let unsubMotion = null;
```

4. In the dev fake API `state` object, right after `theme_style: 'studio',`:

```js
    animations: true,
```

5. In the dev fake API methods, right after `set_theme_style: ok,`:

```js
      set_animations: async (value) => {
        state.animations = Boolean(value);
        return { ok: true, value: state.animations };
      },
```

6. In `init()`, right after `settings.set({ ...s, theme: initialTheme, theme_style: initialStyle });`:

```js
  // Reflect the persisted "Animations" preference (Settings → Appearance) onto
  // <html>. The subscription covers the initial seed, SettingsDialog optimistic
  // updates, and backend ``settings`` events alike (it fires immediately).
  unsubMotion = settings.subscribe((s) => applyMotion(s.animations));
```

Add the import at the top of `bridge.js` with the other lib imports:

```js
import { motionReduced } from './motion.js';
```

In `frontend/src/styles/theme.css`, append at the end of the file:

```css
/* App-level "Animations off" (Settings → Appearance): kills decorative CSS
   motion app-wide. Essential feedback survives — the ``.spin`` loaders are
   re-enabled below, and live meters / state colors are not animations. */
.motion-off *,
.motion-off *::before,
.motion-off *::after {
  animation-duration: 0.01ms !important;
  animation-iteration-count: 1 !important;
  transition-duration: 0.01ms !important;
  transition-delay: 0s !important;
  scroll-behavior: auto !important;
}
.motion-off .spin {
  animation-duration: 1s !important;
  animation-iteration-count: infinite !important;
}
```

In `frontend/index.html`, inside the inline script right after the `data-style` handling:

```js
          if (localStorage.getItem('me-them-motion') === 'off') {
            document.documentElement.classList.add('motion-off');
          }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `node --test frontend/tests/primitives.test.mjs frontend/tests/recorder.test.mjs`
Expected: PASS

- [ ] **Step 5: Verify the build and the class behavior**

Run: `cd frontend && npm run build`
Expected: `vite build` succeeds with no errors.

Manual check (dev server): set the toggle to off → `<html>` gains `motion-off`; reload → class applied before first paint (no animation flash); `.spin` icons still rotate.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib/motion.js frontend/src/lib/store.js frontend/src/lib/bridge.js frontend/src/styles/theme.css frontend/index.html frontend/tests/primitives.test.mjs frontend/tests/recorder.test.mjs
git commit -m "feat: app-wide motion-off class driven by the animations setting"
```

---

### Task 4: "Animations" toggle in Settings → Appearance + i18n keys (15 locales)

**Files:**
- Modify: `frontend/src/components/SettingsDialog.svelte` — add `setAnimations` handler near `setDeleteWav` (~line 570); add the new pref-group in the Appearance tab between the theme-style group and the brightness group (~line 1418)
- Modify: all 15 files in `frontend/src/lib/i18n/locales/` — insert `settings.animations`, `settings.animationsDesc`, `settings.sectionMotion` in alphabetical position
- Test: `node --test frontend/tests/i18n.test.mjs` (enforces key parity across locales)

**Interfaces:**
- Consumes: `$settings.animations` (Task 3 default), `call('set_animations', bool)` (Task 2), store subscription in bridge.js (Task 3).
- Produces: the Appearance tab toggle; three new i18n keys in every locale.

- [ ] **Step 1: Add the handler and the toggle UI**

In `SettingsDialog.svelte`, next to `setDeleteWav`:

```js
  function setAnimations(e) {
    const enabled = e.target.checked;
    settings.update((s) => ({ ...s, animations: enabled }));
    call('set_animations', enabled);
  }
```

In the Appearance tab (`{:else if activeSection === 'appearance'}`), between the closing `</div>` of the theme-style pref-group and the `<div class="pref-group">` that starts the brightness group, insert:

```svelte
            <div class="pref-group">
              <span class="pref-group-label">{$t('settings.sectionMotion')}</span>
              <div class="preference-card horizontal">
                <div>
                  <strong>{$t('settings.animations')}</strong>
                  <span>{$t('settings.animationsDesc')}</span>
                </div>
                <label class="checkbox compact">
                  <input type="checkbox" checked={$settings.animations !== false} on:change={setAnimations} />
                  {$settings.animations !== false ? $t('common.yes') : $t('common.no')}
                </label>
              </div>
            </div>
```

- [ ] **Step 2: Add the i18n keys to all 15 locales**

Insert these three keys in **each** of the 15 files (`en`, `ru`, `de`, `es`, `fr`, `id`, `it`, `ja`, `ko`, `pl`, `pt`, `tr`, `uk`, `vi`, `zh`) in alphabetical position among the `settings.*` keys:

| Locale | `settings.animations` | `settings.animationsDesc` | `settings.sectionMotion` |
|---|---|---|---|
| en | `Animations` | `Reduces CPU and battery use by disabling decorative animations. Progress indicators and meters keep working.` | `Motion` |
| ru | `Анимации` | `Снижает нагрузку на процессор и батарею: декоративные анимации отключаются. Индикаторы прогресса и уровни продолжают работать.` | `Анимации` |
| de | `Animationen` | `Reduziert CPU- und Akkuverbrauch, indem dekorative Animationen deaktiviert werden. Fortschrittsanzeigen und Pegel funktionieren weiter.` | `Bewegung` |
| es | `Animaciones` | `Reduce el uso de CPU y batería desactivando las animaciones decorativas. Los indicadores de progreso y los niveles siguen funcionando.` | `Movimiento` |
| fr | `Animations` | `Réduit l'utilisation du processeur et de la batterie en désactivant les animations décoratives. Les indicateurs de progression et les niveaux continuent de fonctionner.` | `Mouvement` |
| id | `Animasi` | `Mengurangi penggunaan CPU dan baterai dengan menonaktifkan animasi dekoratif. Indikator progres dan level tetap berfungsi.` | `Gerakan` |
| it | `Animazioni` | `Riduce l'uso di CPU e batteria disattivando le animazioni decorative. Gli indicatori di avanzamento e i livelli continuano a funzionare.` | `Movimento` |
| ja | `アニメーション` | `装飾アニメーションを無効にして CPU とバッテリーの消費を抑えます。進捗インジケーターとレベルメーターは引き続き動作します。` | `モーション` |
| ko | `애니메이션` | `장식용 애니메이션을 비활성화하여 CPU 및 배터리 사용량을 줄입니다. 진행 표시기와 레벨 미터는 계속 작동합니다.` | `모션` |
| pl | `Animacje` | `Zmniejsza zużycie procesora i baterii, wyłączając animacje dekoracyjne. Wskaźniki postępu i poziomy nadal działają.` | `Ruch` |
| pt | `Animações` | `Reduz o uso de CPU e bateria desativando animações decorativas. Os indicadores de progresso e níveis continuam funcionando.` | `Movimento` |
| tr | `Animasyonlar` | `Dekoratif animasyonları kapatarak CPU ve pil kullanımını azaltır. İlerleme göstergeleri ve seviyeler çalışmaya devam eder.` | `Hareket` |
| uk | `Анімації` | `Зменшує навантаження на процесор і батарею: декоративні анімації вимикаються. Індикатори прогресу та рівні продовжують працювати.` | `Анімація` |
| vi | `Hoạt ảnh` | `Giảm tải CPU và pin bằng cách tắt các hoạt ảnh trang trí. Chỉ báo tiến trình và mức vẫn hoạt động.` | `Chuyển động` |
| zh | `动画` | `关闭装饰性动画以降低 CPU 和电池消耗。进度指示器和电平表仍会正常工作。` | `动效` |

- [ ] **Step 3: Run the i18n parity test**

Run: `node --test frontend/tests/i18n.test.mjs`
Expected: PASS — all 15 locales carry the same key set.

- [ ] **Step 4: Verify the build**

Run: `cd frontend && npm run build`
Expected: succeeds.

Manual check: Settings → Appearance shows the new Motion group with the Animations checkbox, checked by default; unchecking stops decorative motion immediately (re-enables the `motion-off` CSS and parks the recorder's decorative rAF work via Task 5); the label reads Yes/No like the other compact checkboxes.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/SettingsDialog.svelte frontend/src/lib/i18n/locales/
git commit -m "feat: Animations toggle in Settings Appearance (15 locales)"
```

---

### Task 5: Reactive reduced-motion signal + rAF parking in `Recorder.svelte`

**Files:**
- Modify: `frontend/src/components/Recorder.svelte` — replace the one-shot `reducedMotion` const (lines 551–552) with a reactive signal; extend `onMount` (lines 200–204), `onDestroy` (lines 208–211); park the loop at the end of `dialFrame` (~line 619); add a `wakeDial` helper and a `$: if (capturing) wakeDial();` block near the other derived state (~line 40)
- Test: `frontend/tests/recorder.test.mjs` (append source-assertion tests, matching the existing "oversized recorder content" test style)

**Interfaces:**
- Consumes: `motionReduced` (Task 3), the `settings` store (already imported in Recorder.svelte), `get` from `svelte/store` (already imported).
- Produces:
  - `reducedMotion` becomes a mutable `let` kept in sync by `syncMotion()` — reacts to the OS media query **and** `settings.animations` at runtime.
  - `wakeDial()` — starts the rAF loop if it is parked.
  - The loop parks (`dialRaf = 0`) at the end of `dialFrame` when `reducedMotion && !capturing`; it is woken by capture start or by `animations` flipping back on.

- [ ] **Step 1: Write the failing tests**

Append to `frontend/tests/recorder.test.mjs`:

```js
test('recorder reduces motion from both the app setting and the OS signal', async () => {
  const source = await readFile(
    new URL('../src/components/Recorder.svelte', import.meta.url),
    'utf8',
  );

  assert.match(source, /settings\.subscribe\(syncMotion\)/, 'must subscribe to the settings store');
  assert.match(source, /prefers-reduced-motion/, 'must keep listening to the OS signal');
  assert.match(source, /motionReduced\(/, 'must use the shared motionReduced helper');
});

test('recorder parks the rAF loop when idle under reduced motion', async () => {
  const source = await readFile(
    new URL('../src/components/Recorder.svelte', import.meta.url),
    'utf8',
  );

  assert.match(source, /reducedMotion && !capturing/, 'park condition');
  assert.match(source, /if \(capturing\) wakeDial\(\)/, 'capture start wakes the loop');
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `node --test frontend/tests/recorder.test.mjs`
Expected: FAIL — none of the new patterns are in the source yet.

- [ ] **Step 3: Implement the reactive signal and the parking**

In `Recorder.svelte`:

1. Add the import with the other lib imports (after the `modelDownloadRelevant` import):

```js
  import { motionReduced } from '../lib/motion.js';
```

2. Replace the `const reducedMotion` declaration (lines 551–552) with:

```js
  // Reactive reduced-motion signal: the OS ``prefers-reduced-motion`` media
  // query OR the app setting (Settings → Appearance → Animations). Either one
  // disables decorative motion. ``matchMedia`` may be absent in tests.
  let reducedMotion = false;
  let motionMql = null;
  let unsubMotion = null;
  function syncMotion() {
    const was = reducedMotion;
    reducedMotion = motionReduced(
      get(settings).animations,
      Boolean(motionMql?.matches),
    );
    // Re-enabling animations while idle must restart the parked loop.
    if (was && !reducedMotion) wakeDial();
  }
  function wakeDial() {
    if (dialRaf) return;
    dialLastT = null;
    dialRaf = requestAnimationFrame(dialFrame);
  }
```

3. Replace `onMount` (keep the ring seed) with:

```js
  onMount(() => {
    if (typeof matchMedia === 'function') {
      motionMql = matchMedia('(prefers-reduced-motion: reduce)');
      motionMql.addEventListener('change', syncMotion);
    }
    unsubMotion = settings.subscribe(syncMotion);
    syncMotion();
    // Seed the ring so it never flashes a full circle before the first frame
    // (stroke-dashoffset defaults to 0), then let the rAF loop own it.
    if (lvlFgEl) lvlFgEl.style.strokeDashoffset = String(339.29 * (1 - levelPct));
    wakeDial();
  });
```

4. Replace `onDestroy` with:

```js
  onDestroy(() => {
    if (peakDecayTimer) clearInterval(peakDecayTimer);
    unsubMotion?.();
    motionMql?.removeEventListener('change', syncMotion);
    if (dialRaf) { cancelAnimationFrame(dialRaf); dialRaf = 0; }
  });
```

5. Near the other derived state (after the `capturing` derivation), add:

```js
  // Under reduced motion the loop parks while idle; capture must wake it.
  $: if (capturing) wakeDial();
```

6. At the very end of `dialFrame`, replace the unconditional reschedule:

```js
    // Park the loop when there is nothing essential to draw: with decorative
    // motion disabled (the reduced-motion signal), the only remaining job of
    // this loop is the live level ring, which matters only while capturing.
    // Idle → zero frames. Capture start or re-enabling animations wakes it.
    if (reducedMotion && !capturing) {
      dialRaf = 0;
    } else {
      dialRaf = requestAnimationFrame(dialFrame);
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `node --test frontend/tests/recorder.test.mjs`
Expected: PASS

- [ ] **Step 5: Build and manual perf check**

Run: `cd frontend && npm run build`
Expected: succeeds.

Manual check (dev server): with Animations off, hover the record button (no dial spin), start/stop a recording (no latch/capstan motion, no seconds hand), and confirm the level ring still tracks the mic while recording. With the OS "reduce motion" enabled and the app toggle on, behavior is identical. With Animations on, all motion behaves as before.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/Recorder.svelte frontend/tests/recorder.test.mjs
git commit -m "perf: park the recorder rAF loop when idle under reduced motion"
```

---

### Task 6: Update `FRONTEND.md` and run the full verification

**Files:**
- Modify: `FRONTEND.md` — bridge methods list (add `set_animations`), initial-state description (add `animations`, default on), the Appearance-tab paragraph (mention the Motion group), the Recorder paragraph (mention reactive reduced-motion + rAF parking), and the settings/`theme`-style analog list if applicable

**Interfaces:**
- Consumes: the final state of Tasks 1–5.

- [ ] **Step 1: Update the docs**

In `FRONTEND.md`:

1. In the JS → Python methods list, after `set_analysis_provider`, add `set_animations`:

```
   `set_analysis_provider`, `set_animations`, `set_language`, `set_local_device`,
```

2. In the initial-state paragraph, after the `theme_style` mention, add a sentence:

```
The active interface locale is in `ui_language` ... Both the initial client
state and document language default to English until the backend supplies an
explicitly saved choice. `animations` (default `true`) is the persisted
Settings → Appearance "Animations" preference: when `false`, decorative motion
is disabled app-wide via a `motion-off` class on `<html>` (the OS
`prefers-reduced-motion` signal still applies independently). Spinners,
progress indicators, live meters, and state colors always keep working.
```

3. In the Appearance-tab paragraph of the SettingsDialog description, after the visual-style picker sentence, add:

```
The same section holds the "Animations" toggle (`set_animations`, default on):
turning it off applies a global `motion-off` kill-list so decorative CSS
animations/transitions freeze (`.spin` loaders stay), and the recorder's
rAF loop skips its decorative work and parks while idle.
```

4. In the Recorder description, after the prefers-reduced-motion sentence, add:

```
The reduced-motion signal is reactive: it combines the OS
`prefers-reduced-motion` media query with the persisted `settings.animations`
preference via `motionReduced()` (`frontend/src/lib/motion.js`), and the rAF
loop parks entirely (`no frames scheduled`) while idle under reduced motion,
waking on capture.
```

- [ ] **Step 2: Run the full backend suite**

Run: `.venv/Scripts/python.exe -m pytest tests/ -q`
Expected: PASS (no regressions)

- [ ] **Step 3: Run the full frontend suite and build**

Run: `node --test frontend/tests/calendar.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/models.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs`
Expected: PASS

Run: `cd frontend && npm run build`
Expected: succeeds

- [ ] **Step 4: Commit**

```bash
git add FRONTEND.md
git commit -m "docs: FRONTEND.md animations setting and recorder rAF parking"
```
