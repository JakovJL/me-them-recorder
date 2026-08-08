# Me/Them Recorder — Stage 1: Make History Useful

**Проект:** Me/Them Recorder (Windows desktop app)
**Версия:** v0.1.0-alpha.101 → 0.1.0-alpha.102 (после имплементации)
**Дата:** 2026-08-06
**Платформа:** Windows 11, Python 3.12, Svelte 5, pywebview, pystray, WinAPI ctypes

---

## Контекст проекта

Me/Them Recorder — десктопное приложение для записи встреч с локальной транскрипцией (WhisperX) и анализом (OpenRouter/Custom API). Записывает аудио (микрофон + системный звук или один микрофон), транскрибирует, разделяет спикеров (me/them), сохраняет транскрипт и опционально генерирует саммари/задачи/вопросы.

**Структура ключевых файлов:**
- `config.py` — пути, константы, `APP_VERSION`
- `settings.py` — `Settings` dataclass, persisted in `settings.json`
- `output.py` — сохранение/загрузка транскриптов (`.txt`, `.json`, `.analysis.json`, `.summary.md`)
- `gui/web_api.py` — мост между Python и Svelte (~155 КБ, монолит)
- `gui/host.py` — pywebview host, создание окна, трей
- `gui/tray.py` — `TrayController` для системного трея
- `app.py` — entry point
- `frontend/src/components/` — Svelte компоненты
- `frontend/src/lib/store.js` — Svelte stores
- `frontend/src/lib/bridge.js` — bridge между JS и Python (event polling + `call()`)
- `frontend/src/lib/i18n/locales/*.js` — 15 файлов локализации (en, ru, de, es, fr, id, it, ja, ko, pl, pt, tr, uk, vi, zh)

**Текущее состояние:**
- `auto_save_transcript` настройка существует, по умолчанию `False`
- `HistoryView.svelte` ищет только по `stem` и `excerpt` (не ищет по title, спикерам, дате)
- `list_saved_meetings` возвращает: `stem`, `saved_at`, `segment_count`, `duration`, `excerpt`, `has_analysis`, `title` (не возвращает имена спикеров)
- Нет экспорта в Markdown
- Нет глобальных хоткеев
- Трей есть (восстановление/exit), но без tooltip-статуса

---

## Что нужно сделать (4 фичи)

### 1. Автосохранение транскрипта

**Решение:** Включить `auto_save_transcript` по умолчанию + сохранять черновик при сбое финальной транскрипции.

**Изменения:**

#### 1.1. settings.py
- `auto_save_transcript: bool = False` → `auto_save_transcript: bool = True`
- Существующие users с `settings.json` сохраняют своё значение (merge over defaults; только новые инсталляции получают `True`)

#### 1.2. output.py — draft support

**write_json** — добавить параметр `draft: bool = False`:
- `draft=False` (по умолчанию): JSON-массив сегментов (legacy схема, без изменений)
- `draft=True`: JSON-объект `{"draft": true, "segments": [...]}`

```python
def write_json(segments: Iterable[Segment], path: Path, *, draft: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "start": float(seg.start),
            "end": float(seg.end),
            "speaker": seg.speaker or "unknown",
            "speaker_name": seg.speaker_name,
            "text": seg.text,
            "confidence": (None if seg.confidence is None else float(seg.confidence)),
        }
        for seg in segments
    ]
    if draft:
        wrapper = {"draft": True, "segments": payload}
        path.write_text(json.dumps(wrapper, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
```

**write_text** — добавить параметр `draft: bool = False`:
- `draft=True`: первая строка получает префикс `[DRAFT] `
- `draft=False`: без изменений

```python
def write_text(segments: Iterable[Segment], path: Path, *, draft: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for i, seg in enumerate(segments):
        label = seg.speaker_name or seg.speaker or "unknown"
        prefix = "[DRAFT] " if (draft and i == 0) else ""
        lines.append(f"{prefix}{_hhmmss(seg.start)} {label}: {seg.text}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path
```

**write_both** — добавить параметр `draft: bool = False` (keyword-only):

```python
def write_both(
    segments: list[Segment],
    stem: str,
    out_dir: Path = OUTPUT_DIR,
    wav_paths: dict[str, Path] | None = None,
    delete_wav: bool = False,
    *,
    draft: bool = False,
) -> dict[str, Path]:
    txt_path = out_dir / f"{stem}.txt"
    json_path = out_dir / f"{stem}.json"
    write_text(segments, txt_path, draft=draft)
    write_json(segments, json_path, draft=draft)
    if delete_wav and wav_paths:
        for label, wav in wav_paths.items():
            try:
                wav.unlink()
            except OSError as exc:
                log.warning("output: couldn't delete %s: %s", wav, exc)
    return {"txt": txt_path, "json": json_path}
```

**_segments_from_payload** — поддержка draft wrapper:
```python
def _segments_from_payload(payload: object) -> list[Segment]:
    if isinstance(payload, dict) and "segments" in payload:
        payload = payload["segments"]  # draft wrapper
    if not isinstance(payload, list):
        raise ValueError("Файл транскрипта имеет неверный формат.")
    # ... остальная логика без изменений
```

**load_saved_meeting** — возвращать `draft` flag:
```python
def load_saved_meeting(stem: str, out_dir: Path = OUTPUT_DIR) -> dict[str, object]:
    # ... чтение raw JSON ...
    is_draft = isinstance(raw, dict) and raw.get("draft") is True
    segments = _segments_from_payload(raw)
    # ... analysis, saved_at ...
    return {
        "stem": safe_stem,
        "segments": segments,
        "analysis": analysis,
        "saved_at": saved_at,
        "draft": is_draft,
    }
```

#### 1.3. gui/web_api.py — _auto_save_draft

Новый метод, сохраняет live-черновик при сбое финальной транскрипции:

```python
def _auto_save_draft(self, put) -> None:
    """Save live draft segments as a draft transcript after transcription failure."""
    segments = getattr(self, "_last_segments", None) or []
    if not segments:
        return
    stem = getattr(self, "_last_stem", None) or "meeting"
    wav_paths = {k: Path(v) for k, v in getattr(self, "_last_wavs", {}).items()}
    try:
        from diarize.assign import apply_display_names
        apply_display_names(
            segments,
            self.settings.me_name,
            getattr(self, "_them_name", ""),
            preserve_existing=True,
        )
        from output import write_both
        paths = write_both(
            segments, stem=stem,
            wav_paths=wav_paths,
            delete_wav=self.settings.delete_wav_after,
            draft=True,
        )
        put("status", _msg("status.draftSaved", name=paths["txt"].name))
        put("draft_saved", True)
        self._emit_meeting_history()
    except Exception as exc:
        log.warning("auto-save draft failed: %s", exc)
```

**Wire в failure path:** В `_finish_transcription`, в ветке ошибки/провала, до финального emit state:

```python
if getattr(self, "_last_transcript_is_draft", False) and self._last_segments:
    self._auto_save_draft(put)
```

#### 1.4. Frontend — draft badge

**TranscriptView.svelte** — добавить бейдж:

```svelte
{#if $transcriptDraft}
  <span class="draft-badge" title={$t('workspace.draftTooltip')}>
    {$t('workspace.draft')}
  </span>
{/if}
```

CSS:
```css
.draft-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 0.75rem;
  font-weight: 600;
  background: var(--warn-bg, #f59e0b20);
  color: var(--warn-fg, #f59e0b);
  border: 1px solid var(--warn-border, #f59e0b40);
}
```

**web_api.py load_meeting** — emit `transcript_draft` event:
```python
self._put("transcript_draft", bool(loaded.get("draft", False)))
```

**bridge.js** — handle `transcript_draft` event → `transcriptDraft.set(payload)` (store уже существует в `store.js`)

#### 1.5. i18n keys

`en.js`:
```javascript
'status.draftSaved': 'Draft saved: {{name}}',
'status.noTranscriptToSave': 'No transcript to save',
'workspace.draft': 'Draft',
'workspace.draftTooltip': 'This transcript is a draft saved after a transcription failure. Re-run transcription for a complete version.',
```

`ru.js`:
```javascript
'status.draftSaved': 'Сохранён черновик: {{name}}',
'status.noTranscriptToSave': 'Нет транскрипта для сохранения',
'workspace.draft': 'Черновик',
'workspace.draftTooltip': 'Этот транскрипт — черновик, сохранённый после сбоя транскрипции. Запустите транскрипцию заново для полной версии.',
```

Остальные 13 локалей — English fallback.

#### 1.6. Frontend defaults

- `store.js`: `auto_save_transcript: true`
- `bridge.js` (installDevApi): `auto_save_transcript: true`

#### 1.7. Edge cases
- Нет сегментов вообще (live не запускался, финальной нет): не сохранять ничего
- Groq без API ключа, live не запускался: нет draft, нет auto-save
- Приложение закрыто во время транскрипции: draft не сохраняется (это существующий bug 1.1 из UNHANDLED_USE_CASES.md, не в scope)

#### 1.8. Live-воркер при Stop НЕ ТРОГАЕМ
Текущий flow: `_stop_live_worker()` даёт ~2 сек grace, затем отпускает. Это поведение остаётся без изменений.

---

### 2. Починка поиска по метаданным

**Проблема:** `HistoryView.svelte` фильтрует только по `stem` (например `meeting_2026-07-29_14-30-00`) и `excerpt` (первые 180 символов). Поиск "июль" или "я и маша" не работает.

**Причина:** `title` возвращается `list_saved_meetings` но **не используется в фильтре**. Имена спикеров не возвращаются вообще. Дата в stem — `07`, не "июль".

#### 2.1. Backend: speakers в list_saved_meetings

В `output.py`, `list_saved_meetings`, после вычисления `segments`, собрать уникальные имена спикеров:

```python
seen = set()
speakers = []
for seg in segments:
    name = seg.speaker_name or seg.speaker or "unknown"
    if name not in seen:
        seen.add(name)
        speakers.append(name)
```

Добавить в meeting dict: `"speakers": speakers,`

#### 2.2. Frontend: расширить фильтр

В `HistoryView.svelte`, заменить:

```javascript
$: filtered = $meetings.filter((meeting) => !query
  || meeting.stem.toLocaleLowerCase().includes(query)
  || (meeting.excerpt || '').toLocaleLowerCase().includes(query));
```

На:

```javascript
$: filtered = $meetings.filter((meeting) => {
  if (!query) return true;
  const haystack = [
    meeting.stem || '',
    meeting.title || '',
    meeting.excerpt || '',
    meeting.saved_at || '',
    formatDateTime(meeting.saved_at, $locale),
    ...(meeting.speakers || []),
  ].join(' ').toLocaleLowerCase();
  return haystack.includes(query);
});
```

Это ищет по: `stem`, `title`, `excerpt`, `saved_at` (ISO), `formatDateTime(saved_at, locale)` (локализованная дата — "июль" найдёт), `speakers` (каждое имя).

`formatDateTime` уже импортирован в HistoryView из `../lib/format.js`.

---

### 3. Экспорт в Markdown

#### 3.1. output.py — export_markdown

Новая функция в `output.py` после `write_analysis`:

```python
def export_markdown(stem: str, out_dir: Path = OUTPUT_DIR) -> Path:
    """Export a saved meeting as a single Markdown file."""
    safe_stem = _safe_stem(stem)
    loaded = load_saved_meeting(safe_stem, out_dir=out_dir)
    segments = loaded["segments"]
    analysis = loaded["analysis"]
    title = load_meeting_title(safe_stem, out_dir=out_dir) or safe_stem

    lines: list[str] = [f"# {title}", ""]

    # Metadata header
    saved_at = str(loaded.get("saved_at", ""))
    duration = max((seg.end for seg in segments), default=0.0)
    speakers = []
    seen = set()
    for seg in segments:
        name = seg.speaker_name or seg.speaker or "unknown"
        if name not in seen:
            seen.add(name)
            speakers.append(name)
    meta_parts = []
    if saved_at:
        meta_parts.append(f"**Date:** {saved_at}")
    if duration:
        meta_parts.append(f"**Duration:** {_hhmmss(duration)}")
    if speakers:
        meta_parts.append(f"**Speakers:** {', '.join(speakers)}")
    if meta_parts:
        lines.append(" · ".join(meta_parts))
        lines.append("")
    lines.append("---")
    lines.append("")

    # Transcript
    lines.append("## Transcript")
    lines.append("")
    for seg in segments:
        label = seg.speaker_name or seg.speaker or "unknown"
        lines.append(f"{_hhmmss(seg.start)} **{label}:** {seg.text}")
    lines.append("")

    # Analysis sections (only if data exists)
    if isinstance(analysis, dict):
        summary = str(analysis.get("summary") or "").strip()
        if summary:
            lines.extend(["---", "", "## Summary", "", summary, ""])

        decisions = analysis.get("decisions") or []
        if decisions:
            lines.extend(["---", "", "## Decisions", ""])
            for item in decisions:
                lines.append(f"- {_analysis_item(item)}")
            lines.append("")

        tasks = analysis.get("tasks") or []
        if tasks:
            lines.extend(["---", "", "## Tasks", ""])
            for item in tasks:
                text = _analysis_item(item)
                details = []
                if item.get("assignee"):
                    details.append(f"assignee: {item['assignee']}")
                if item.get("deadline"):
                    details.append(f"due: {item['deadline']}")
                if details:
                    text += f" ({'; '.join(details)})"
                lines.append(f"- [ ] {text}")
            lines.append("")

        questions = analysis.get("questions") or []
        if questions:
            lines.extend(["---", "", "## Key Questions", ""])
            for item in questions:
                lines.append(f"- {_analysis_item(item)}")
            lines.append("")

        chapters = analysis.get("chapters") or []
        if chapters:
            lines.extend(["---", "", "## Chapters", ""])
            for item in chapters:
                title_text = _analysis_item(item, "title")
                chapter_ts = item.get("timestamp") or item.get("start")
                ts_prefix = f"{_hhmmss(float(chapter_ts))} " if chapter_ts else ""
                summary = str(item.get("summary") or "").strip()
                lines.append(f"- {ts_prefix}**{title_text}**" + (f" — {summary}" if summary else ""))
            lines.append("")

    export_path = out_dir / f"{safe_stem}.export.md"
    export_path.write_text("\n".join(lines), encoding="utf-8")
    return export_path
```

Пустые секции опускаются (нет `## Tasks` без задач). Если анализа нет — только секция Transcript.

#### 3.2. delete_saved_meetings — добавить .export.md

В `output.py`, `delete_saved_meeting`, изменить suffix tuple:

```python
for suffix in (".json", ".txt", ".analysis.json", ".summary.md", ".meta.json", ".export.md"):
```

#### 3.3. gui/web_api.py — export_meeting

После `rename_meeting`:

```python
def export_meeting(self, stem: str) -> dict:
    """Export a saved meeting as a single Markdown file."""
    try:
        from output import export_markdown
        path = export_markdown(stem)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
    return {"ok": True, "path": str(path)}
```

#### 3.4. Frontend — кнопка экспорта

В `MeetingWorkspace.svelte`, в header, добавить кнопку:

```svelte
{#if $transcript.length > 0}
  <button class="export-btn" on:click={exportMeeting} disabled={exporting}>
    {$t('workspace.export')}
  </button>
{/if}
```

Handler:
```javascript
let exporting = false;

async function exportMeeting() {
  if (exporting) return;
  exporting = true;
  try {
    const result = await call('export_meeting', $currentMeeting?.stem || '');
    if (result.ok) showToast($t('workspace.exportSuccess', { name: result.path }), 'success');
    else showToast($t('workspace.exportFailed', { error: result.error }), 'error');
  } catch (error) {
    showToast($t('workspace.exportFailed', { error: error?.message || error }), 'error');
  } finally {
    exporting = false;
  }
}
```

#### 3.5. i18n keys

`en.js`:
```javascript
'workspace.export': 'Export Markdown',
'workspace.exportSuccess': 'Exported: {{name}}',
'workspace.exportFailed': 'Export failed: {{error}}',
```

`ru.js`:
```javascript
'workspace.export': 'Экспорт в Markdown',
'workspace.exportSuccess': 'Экспортировано: {{name}}',
'workspace.exportFailed': 'Ошибка экспорта: {{error}}',
```

Остальные 13 локалей — English fallback.

---

### 4. Глобальные хоткеи записи

**Решение:** Два отдельных хоткея — `Alt+R` старт, `Alt+S` стоп. Оба configurable. Окно не разворачивается автоматически. Tray tooltip показывает статус.

#### 4.1. settings.py — два новых поля

После `live_chunk_seconds`:

```python
# Global Windows hotkeys for start/stop recording (empty = disabled).
global_hotkey_start: str = "alt+r"
global_hotkey_stop: str = "alt+s"
```

В validation/merge method:
```python
if not isinstance(merged.get("global_hotkey_start"), str):
    merged["global_hotkey_start"] = "alt+r"
if not isinstance(merged.get("global_hotkey_stop"), str):
    merged["global_hotkey_stop"] = "alt+s"
```

#### 4.2. Frontend defaults

`store.js`:
```javascript
global_hotkey_start: 'alt+r',
global_hotkey_stop: 'alt+s',
```

`bridge.js` (installDevApi):
```javascript
global_hotkey_start: 'alt+r',
global_hotkey_stop: 'alt+s',
```

#### 4.3. hotkey.py — новый модуль

WinAPI `RegisterHotKey` через hidden message-only window. Класс `HotkeyManager`:

```python
"""Windows global hotkey registration via RegisterHotKey."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

VK_MAP = {
    "a": 0x41, "b": 0x42, "c": 0x43, "d": 0x44, "e": 0x45, "f": 0x46,
    "g": 0x47, "h": 0x48, "i": 0x49, "j": 0x4A, "k": 0x4B, "l": 0x4C,
    "m": 0x4D, "n": 0x4E, "o": 0x4F, "p": 0x50, "q": 0x51, "r": 0x52,
    "s": 0x53, "t": 0x54, "u": 0x55, "v": 0x56, "w": 0x57, "x": 0x58,
    "y": 0x59, "z": 0x5A,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
    "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "f11": 0x7A, "f12": 0x7B,
    "space": 0x20, "enter": 0x0D, "esc": 0x1B, "tab": 0x09,
    "0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
    "5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39,
}

MOD_MAP = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
}


class HotkeyManager:
    """Register Windows global hotkeys and dispatch callbacks.

    Args:
        callbacks: dict with keys "start" and "stop", values are callables.
        hotkeys: dict with keys "start" and "stop", values are hotkey strings
            like "alt+r", "ctrl+shift+s", or "" to disable.
    """

    HOTKEY_IDS = {"start": 1, "stop": 2}

    def __init__(self, callbacks: dict[str, Callable], hotkeys: dict[str, str]) -> None:
        self._callbacks = callbacks
        self._hotkeys = hotkeys
        self._thread: threading.Thread | None = None
        self._running = False
        self._registered: set[str] = set()
        self._hwnd = None

    @property
    def registered(self) -> set[str]:
        return set(self._registered)

    def _parse(self, hotkey: str) -> tuple[int | None, int | None]:
        """Parse 'alt+r' into (modifiers, vk_code)."""
        parts = hotkey.strip().lower().split("+")
        if not parts:
            return None, None
        mods = MOD_NOREPEAT
        vk = None
        for part in parts:
            part = part.strip()
            if part in MOD_MAP:
                mods |= MOD_MAP[part]
            elif part in VK_MAP:
                vk = VK_MAP[part]
            else:
                return None, None
        if vk is None:
            return None, None
        return mods, vk

    def start(self) -> None:
        if self._thread is not None:
            return
        self._running = True
        self._thread = threading.Thread(target=self._message_loop, name="hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._hwnd is not None:
            ctypes.windll.user32.PostMessageW(self._hwnd, 0x0010, 0, 0)  # WM_CLOSE
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self._registered.clear()

    def reregister(self, hotkeys: dict[str, str]) -> None:
        self._hotkeys = dict(hotkeys)
        if self._hwnd is not None:
            user32 = ctypes.windll.user32
            for hid in self.HOTKEY_IDS.values():
                user32.UnregisterHotKey(self._hwnd, hid)
            self._registered.clear()
            self._register_all()
            user32.PostMessageW(self._hwnd, 0x0000, 0, 0)

    def _register_all(self) -> None:
        user32 = ctypes.windll.user32
        for name, hotkey_str in self._hotkeys.items():
            hid = self.HOTKEY_IDS.get(name)
            if hid is None or not hotkey_str:
                continue
            mods, vk = self._parse(hotkey_str)
            if mods is None or vk is None:
                continue
            if user32.RegisterHotKey(self._hwnd, hid, mods, vk):
                self._registered.add(name)
                log.info("registered hotkey %s: %s", name, hotkey_str)
            else:
                log.warning("could not register hotkey %s: %s", name, hotkey_str)

    def _message_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        WNDPROCTYPE = ctypes.WINFUNCTYPE(
            ctypes.c_long, wintypes.HWND, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM
        )

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_HOTKEY:
                hid = wparam
                for name, mapped_id in self.HOTKEY_IDS.items():
                    if mapped_id == hid and name in self._callbacks:
                        try:
                            self._callbacks[name]()
                        except Exception:
                            log.exception("hotkey callback error: %s", name)
                return 0
            elif msg == 0x0002:  # WM_DESTROY
                self._running = False
                kernel32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        wc = wintypes.WNDCLASS()
        wc.lpfnWndProc = WNDPROCTYPE(wndproc)
        wc.lpszClassName = "MeThemHotkeyWindow"
        wc.hInstance = kernel32.GetModuleHandleW(None)
        atom = user32.RegisterClassW(ctypes.byref(wc))
        if not atom:
            log.error("could not register hotkey window class")
            return

        self._hwnd = user32.CreateWindowExW(
            0, wc.lpszClassName, "MeThemHotkey", 0,
            0, 0, 0, 0, 0, 0, wc.hInstance, None
        )
        if not self._hwnd:
            log.error("could not create hotkey window")
            return

        self._register_all()

        msg = wintypes.MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), 0, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        for hid in self.HOTKEY_IDS.values():
            user32.UnregisterHotKey(self._hwnd, hid)
        user32.DestroyWindow(self._hwnd)
        self._hwnd = None
        self._registered.clear()
```

#### 4.4. gui/tray.py — tooltip update

Добавить метод в `TrayController`:

```python
def update_tooltip(self, text: str) -> None:
    """Update the tray icon tooltip text."""
    if self._icon is not None:
        try:
            self._icon.title = text
            self._icon.update_menu()
        except Exception:
            log.debug("could not update tray tooltip", exc_info=True)
```

#### 4.5. gui/web_api.py — hotkey setters + tray tooltip

Добавить методы:

```python
def set_global_hotkey_start(self, value: str) -> dict:
    self.settings.global_hotkey_start = str(value or "").strip()
    self._persist_settings()
    self._put("settings", {"global_hotkey_start": self.settings.global_hotkey_start})
    if self._hotkey_mgr is not None:
        self._hotkey_mgr.reregister({
            "start": self.settings.global_hotkey_start,
            "stop": self.settings.global_hotkey_stop,
        })
    return {"ok": True}

def set_global_hotkey_stop(self, value: str) -> dict:
    self.settings.global_hotkey_stop = str(value or "").strip()
    self._persist_settings()
    self._put("settings", {"global_hotkey_stop": self.settings.global_hotkey_stop})
    if self._hotkey_mgr is not None:
        self._hotkey_mgr.reregister({
            "start": self.settings.global_hotkey_start,
            "stop": self.settings.global_hotkey_stop,
        })
    return {"ok": True}
```

Tray tooltip updates:
- В `start_recording` (после успешного старта): `self._tray.update_tooltip("Me/Them Recorder — Recording...")`
- В `stop_recording` (после начала сохранения): `self._tray.update_tooltip("Me/Them Recorder — Saving...")`
- В `_finish_transcription` (после завершения): `self._tray.update_tooltip(f"Me/Them Recorder {APP_VERSION}")`

Добавить `self._hotkey_mgr = None` в `__init__` WebApi.

#### 4.6. gui/host.py — запуск HotkeyManager

В `run()`, после `api.set_tray_controller(tray)`:

```python
from hotkey import HotkeyManager
hotkey_mgr = HotkeyManager(
    callbacks={
        "start": lambda: _hotkey_action(api, "start"),
        "stop": lambda: _hotkey_action(api, "stop"),
    },
    hotkeys={
        "start": settings.global_hotkey_start,
        "stop": settings.global_hotkey_stop,
    },
)
api._hotkey_mgr = hotkey_mgr
hotkey_mgr.start()
```

Helper перед `run()`:

```python
def _hotkey_action(api: WebApi, action: str) -> None:
    import webview
    if action == "start":
        webview.windows[0].evaluate_js(
            "window.dispatchEvent(new CustomEvent('hotkey-start'))"
        )
    elif action == "stop":
        webview.windows[0].evaluate_js(
            "window.dispatchEvent(new CustomEvent('hotkey-stop'))"
        )
```

В `finally` блоке `run()`:
```python
finally:
    hotkey_mgr.stop()
    tray.stop()
```

#### 4.7. Frontend — event listeners

В `App.svelte` (или `Recorder.svelte`):

```javascript
import { onMount, onDestroy } from 'svelte';
import { call } from './lib/bridge.js';

function handleHotkeyStart() { call('start_recording'); }
function handleHotkeyStop() { call('stop_recording'); }

onMount(() => {
  window.addEventListener('hotkey-start', handleHotkeyStart);
  window.addEventListener('hotkey-stop', handleHotkeyStop);
});
onDestroy(() => {
  window.removeEventListener('hotkey-start', handleHotkeyStart);
  window.removeEventListener('hotkey-stop', handleHotkeyStop);
});
```

#### 4.8. Settings UI

В `SettingsDialog.svelte`, в Application section, после recording format:

```svelte
<span class="pref-group-label">{$t('settings.sectionHotkeys')}</span>
<label class="pref">
  <strong>{$t('settings.hotkeyStart')}</strong>
  <input
    type="text"
    value={$settings.global_hotkey_start}
    placeholder="alt+r"
    on:change={(e) => call('set_global_hotkey_start', e.target.value)}
  />
</label>
<label class="pref">
  <strong>{$t('settings.hotkeyStop')}</strong>
  <input
    type="text"
    value={$settings.global_hotkey_stop}
    placeholder="alt+s"
    on:change={(e) => call('set_global_hotkey_stop', e.target.value)}
  />
</label>
```

#### 4.9. i18n keys

`en.js`:
```javascript
'settings.sectionHotkeys': 'Hotkeys',
'settings.hotkeyStart': 'Start recording hotkey',
'settings.hotkeyStop': 'Stop recording hotkey',
```

`ru.js`:
```javascript
'settings.sectionHotkeys': 'Горячие клавиши',
'settings.hotkeyStart': 'Горячая клавиша начала записи',
'settings.hotkeyStop': 'Горячая клавиша остановки записи',
```

Остальные 13 локалей — English fallback.

#### 4.10. Поведение
- `Alt+R` — старт Call-режима с текущими настройками. Если запись идёт — игнор.
- `Alt+S` — стоп записи. Если записи нет — игнор.
- Окно не разворачивается автоматически. Если свёрнуто в трей — запись идёт в фоне.
- Пустая строка в settings = хоткей выключен.
- `RegisterHotKey` возвращает `False` если сочетание занято — log warning.

---

## Порядок реализации

1. **Auto-save default** (settings.py, store.js, bridge.js — 1 строка каждое)
2. **Draft в output.py** (write_json, write_text, write_both, _segments_from_payload, load_saved_meeting)
3. **Draft auto-save в web_api.py** (_auto_save_draft, wire в failure path, i18n)
4. **Draft badge в TranscriptView** (frontend + bridge + i18n)
5. **Speakers field** (list_saved_meetings в output.py)
6. **Search fix** (HistoryView.svelte — 1 reactive block)
7. **Markdown export** (export_markdown в output.py + .export.md в delete)
8. **Export UI** (web_api export_meeting + MeetingWorkspace кнопка + i18n)
9. **Hotkey settings** (settings.py + store.js + bridge.js)
10. **HotkeyManager** (новый hotkey.py)
11. **Wire hotkeys** (host.py, web_api.py, tray.py, SettingsDialog, App.svelte, i18n)
12. **Version bump** (config.py: `0.1.0-alpha.101` → `0.1.0-alpha.102`, README.md, AGENTS.md)

Каждая задача независимо тестируемая. TDD: сначала тест, потом реализация.

---

## Тесты

### test_output_draft.py (новый файл)

```python
"""Tests for draft transcript saving, speakers field, and export_markdown."""
import json
from pathlib import Path

import pytest

from output import write_both, write_json, write_text, load_saved_meeting, list_saved_meetings
from transcribe.types import Segment


def _seg(start=0.0, end=1.0, text="hello", speaker="me", speaker_name=None, confidence=None):
    return Segment(start=start, end=end, text=text, speaker=speaker,
                   speaker_name=speaker_name, confidence=confidence)


def test_write_both_draft_adds_draft_flag_to_json(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    paths = write_both(segments, stem="test_draft", out_dir=tmp_path, draft=True)
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["draft"] is True
    assert isinstance(data["segments"], list)
    assert len(data["segments"]) == 1


def test_write_both_non_draft_omits_draft_flag(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    paths = write_both(segments, stem="test_normal", out_dir=tmp_path)
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    if isinstance(data, dict):
        assert "draft" not in data or data["draft"] is False
    else:
        assert isinstance(data, list)


def test_write_text_draft_prepends_marker(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    txt_path = tmp_path / "test_draft.txt"
    write_text(segments, txt_path, draft=True)
    first_line = txt_path.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("[DRAFT]")


def test_write_text_non_draft_no_marker(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    txt_path = tmp_path / "test_normal.txt"
    write_text(segments, txt_path)
    first_line = txt_path.read_text(encoding="utf-8").splitlines()[0]
    assert not first_line.startswith("[DRAFT]")


def test_load_saved_meeting_returns_draft_flag(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    write_both(segments, stem="test_load", out_dir=tmp_path, draft=True)
    loaded = load_saved_meeting("test_load", out_dir=tmp_path)
    assert loaded["draft"] is True


def test_load_saved_meeting_draft_false_for_normal(tmp_path):
    segments = [_seg(0, 5, "Hello world", "me", "Я")]
    write_both(segments, stem="test_load_normal", out_dir=tmp_path)
    loaded = load_saved_meeting("test_load_normal", out_dir=tmp_path)
    assert loaded["draft"] is False


def test_list_saved_meetings_includes_speakers(tmp_path):
    segments = [
        _seg(0, 5, "Hello", "me", "Я"),
        _seg(5, 10, "Hi", "them", "Маша"),
        _seg(10, 15, "Bye", "me", "Я"),
    ]
    write_both(segments, stem="test_speakers", out_dir=tmp_path)
    meetings = list_saved_meetings(out_dir=tmp_path)
    assert len(meetings) == 1
    assert "speakers" in meetings[0]
    speakers = meetings[0]["speakers"]
    assert "Я" in speakers
    assert "Маша" in speakers
    assert len(speakers) == 2


def test_list_saved_meetings_speakers_fallback_to_role(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", None)]
    write_both(segments, stem="test_no_name", out_dir=tmp_path)
    meetings = list_saved_meetings(out_dir=tmp_path)
    assert "me" in meetings[0]["speakers"]


def test_export_markdown_basic(tmp_path):
    segments = [
        _seg(0, 5, "Hello world", "me", "Я"),
        _seg(5, 10, "Hi there", "them", "Маша"),
    ]
    write_both(segments, stem="test_export", out_dir=tmp_path)
    from output import export_markdown
    md_path = export_markdown("test_export", out_dir=tmp_path)
    assert md_path.exists()
    content = md_path.read_text(encoding="utf-8")
    assert "[00:00:00]" in content
    assert "**Я:**" in content
    assert "**Маша:**" in content


def test_export_markdown_with_analysis(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_export_an", out_dir=tmp_path)
    analysis = {
        "summary": "Test summary",
        "decisions": [{"text": "Decided X"}],
        "tasks": [{"text": "Do Y", "assignee": "Я", "deadline": "tomorrow"}],
        "questions": [{"text": "Why?"}],
        "chapters": [{"title": "Intro", "timestamp": 0}],
    }
    (tmp_path / "test_export_an.analysis.json").write_text(
        json.dumps(analysis, ensure_ascii=False), encoding="utf-8"
    )
    from output import export_markdown
    md_path = export_markdown("test_export_an", out_dir=tmp_path)
    content = md_path.read_text(encoding="utf-8")
    assert "## Summary" in content
    assert "Test summary" in content
    assert "## Decisions" in content
    assert "Decided X" in content
    assert "## Tasks" in content
    assert "Do Y" in content


def test_export_markdown_omits_empty_sections(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_export_empty", out_dir=tmp_path)
    from output import export_markdown
    md_path = export_markdown("test_export_empty", out_dir=tmp_path)
    content = md_path.read_text(encoding="utf-8")
    assert "## Summary" not in content
    assert "## Decisions" not in content


def test_delete_saved_meeting_removes_export_md(tmp_path):
    segments = [_seg(0, 5, "Hello", "me", "Я")]
    write_both(segments, stem="test_del", out_dir=tmp_path)
    from output import export_markdown
    export_markdown("test_del", out_dir=tmp_path)
    assert (tmp_path / "test_del.export.md").exists()
    from output import delete_saved_meeting
    delete_saved_meeting("test_del", out_dir=tmp_path)
    assert not (tmp_path / "test_del.export.md").exists()
```

### test_web_api_misc.py (добавить к существующему)

```python
def test_auto_save_transcript_defaults_true():
    from settings import Settings
    s = Settings()
    assert s.auto_save_transcript is True


def test_hotkey_defaults():
    from settings import Settings
    s = Settings()
    assert s.global_hotkey_start == "alt+r"
    assert s.global_hotkey_stop == "alt+s"


def test_auto_save_draft_saves_live_segments(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)

    from gui.web_api import WebApi
    from settings import Settings
    from transcribe.types import Segment
    import queue

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.settings.delete_wav_after = False
    api._events = queue.Queue()
    api._last_segments = [Segment(0, 5, "Hello", "me", "Я")]
    api._last_stem = "test_draft_meeting"
    api._last_wavs = {}
    api._last_transcript_is_draft = True
    api._them_name = ""
    api._meeting_history = lambda: []

    api._auto_save_draft(put=lambda kind, payload: None)

    json_path = tmp_path / "test_draft_meeting.json"
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["draft"] is True


def test_auto_save_draft_no_segments_does_nothing(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)

    from gui.web_api import WebApi
    from settings import Settings
    import queue

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._last_segments = []
    api._last_stem = "test_empty"
    api._last_wavs = {}

    api._auto_save_draft(put=lambda kind, payload: None)
    assert not (tmp_path / "test_empty.json").exists()
```

### test_hotkey.py (новый файл)

```python
"""Tests for global hotkey registration logic."""


def test_hotkey_manager_can_be_imported():
    from hotkey import HotkeyManager
    assert HotkeyManager is not None


def test_hotkey_manager_empty_hotkeys_does_not_register():
    from hotkey import HotkeyManager
    mgr = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "", "stop": ""},
    )
    assert mgr.registered == set()


def test_hotkey_manager_parse_hotkey():
    from hotkey import HotkeyManager
    mgr = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "alt+r", "stop": "alt+s"},
    )
    mods_start, vk_start = mgr._parse("alt+r")
    assert mods_start is not None
    assert vk_start is not None
```

---

## Версионирование

Per AGENTS.md SemVer rules:
- Auto-save default change: MINOR (behavior change, backward-compatible)
- Draft saving: MINOR (new capability)
- Search fix: PATCH (bug fix)
- Markdown export: MINOR (new feature)
- Global hotkeys: MINOR (new feature)
- Combined: bump prerelease counter → `0.1.0-alpha.101` → `0.1.0-alpha.102`

`config.APP_VERSION` — единственный source of truth. После изменения синхронизировать в `README.md` и `AGENTS.md`.

---

## Существующие файлы — ключевые сигнатуры

**output.py:**
- `_safe_stem(stem: str) -> str`
- `_hhmmss(seconds: float) -> str` — `[HH:MM:SS]` format
- `_analysis_item(item: dict, text_key: str = "text") -> str`
- `write_text(segments, path) -> Path`
- `write_json(segments, path) -> Path`
- `write_both(segments, stem, out_dir, wav_paths, delete_wav) -> dict[str, Path]`
- `load_saved_meeting(stem, out_dir) -> dict`
- `list_saved_meetings(out_dir) -> list[dict]`
- `delete_saved_meeting(stem, out_dir) -> list[str]`
- `save_meeting_title(stem, title, out_dir) -> Path`
- `load_meeting_title(stem, out_dir) -> str`
- `write_analysis(analysis, stem, out_dir) -> dict[str, Path]`

**settings.py:**
- `@dataclass class Settings` with fields: mode, engine, whisper_model, groq_model, openrouter_model, analysis_provider, custom_api_base_url, custom_api_model, delete_wav_after, auto_save_transcript, live_transcription, live_chunk_seconds, me_name, ui_language, glossary, meeting_glossary, openrouter_allow_data_collection, loopback_auto, recording_audio_format, automatic_update_checks, input_device, loopback_device, local_device, theme
- Validation method merges stored values over defaults

**gui/web_api.py:**
- `class WebApi` with `__init__(self, settings)`, `poll()`, `get_initial_state()`
- Recording: `start_recording()`, `stop_recording()`, `pause_recording()`
- Transcription: `transcribe_last()`, `_begin_transcription()`, `_finish_transcription()`, `_start_transcription()`
- Live: `_start_live_worker()`, `_run_live()`, `_live_drain_once()`, `_stop_live_worker()`
- Auto-save: `_auto_save_transcript(put)`
- Meetings: `list_meetings()`, `load_meeting(stem)`, `delete_meeting(stem)`, `rename_meeting(stem, title)`, `save_outputs(delete_wav, title)`
- Settings: `set_mode()`, `set_engine()`, `set_auto_save_transcript()`, etc.
- Analysis: `analyze_transcript()`, `ask_transcript(question)`

**gui/tray.py:**
- `class TrayController` with `__init__(api, title, icon_path)`, `bind_window(window)`, `configure(open_label, exit_label)`, `hide_to_tray()`, `on_window_closing()`, `exit_application(force)`, `stop()`

**gui/host.py:**
- `run(dev=False)` — creates WebApi, TrayController, webview window, starts event loop

**Transcribe types (transcribe/types.py):**
- `Segment` dataclass: `start: float`, `end: float`, `text: str`, `speaker: str`, `confidence: float | None`, `speaker_name: str | None`

**config.py:**
- `APP_VERSION = "0.1.0-alpha.101"`
- `OUTPUT_DIR = DATA_DIR / "output"`
- `RECORDINGS_DIR = DATA_DIR / "recordings"`
- `RECORDINGS_STORAGE_LIMIT_BYTES = 5 * 1024**3`

**Frontend store.js:**
- `settings` writable with all Settings fields
- `transcript`, `transcriptDraft`, `transcriptSaveState`, `transcriptionState`
- `meetings`, `currentMeeting`, `recState`, `analysis`, `analysisState`

**Frontend bridge.js:**
- `call(method, ...args)` — calls Python bridge method
- Event polling loop (`POLL_MS = 120`) — dispatches events to stores
- `installDevApi()` — dev mode with default state

**Frontend format.js:**
- `formatDateTime(value, activeLocale)` — returns localized date string (e.g. "29 июля 2026 г., 14:30")
- `formatDuration(value)`, `_hhmmss(seconds)`, `formatBytes(value, translate)`
