# Nemotron Transcription Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Nemotron 3.5 streaming model a first-class transcription engine with a three-layer UX (instant live draft → fast R=13 offline final after Stop → glossary-accurate Improve), plus a hardware-matched first-run guide.

**Architecture:** A new Live Runtime version (livefix2) exposes an offline right-context decode (`context_right` in `begin()`, capability-gated) and links Vulkan with /DELAYLOAD. The offline final is a faster-than-realtime **replay** of the saved tracks through the existing `StreamingCoordinator` — no second ASR implementation. `engine="nemotron"` becomes a third engine key; `post_stop` resolves `auto → nemotron_final`; Room falls back to the local Whisper pipeline.

**Tech Stack:** Python 3.12 backend (pywebview bridge in `gui/web_api.py`), C++17 sidecar (`live-runtime/`, transcribe.cpp pinned 856d7c1), Vite + Svelte 5 frontend, pytest + `node --test`.

**Spec:** `docs/superpowers/specs/2026-09-01-nemotron-engine-design.md` (committed e078959). Read it before Task 1.

## Global Constraints

- Spec decisions 1–10 are binding; especially: existing streaming users (engine `local`) must be untouched; the offline final writes `quality="final", method="offline"`; source deletion stays suppressed for `final` like `quick`; Nemotron never appears in the Improve picker.
- `context_right` is sent to the runtime **only** when the installed manifest advertises capability `offline-context` (same optional-field pattern as `initial_prompt`).
- Code/comments English; **every UI string in all 15 locale blocks** of the new `frontend/src/lib/i18n/locales/nemotron-feature.js` (same grouped pattern as `live-feature.js`; the i18n parity test enforces completeness).
- Version bump happens once, in the final squashed commit: `config.APP_VERSION` `0.1.0-alpha.162` → `0.1.0-alpha.163`, synced into README "Current release" and the AGENTS note.
- Review gate runs **once**, on the final squashed diff (`tools/review.sh`), per the user's process. Per-task commits carry no gate.
- Frontend change ⇒ `cd frontend && npm run build` must pass before the batch ends.
- pytest runs via `.venv/Scripts/python.exe -m pytest tests/... -v` (system Python lacks pinned deps).
- Never `git add -A`; stage only the files each task lists. `scratch/`, `output/`, `recordings/`, `models/` are git-ignored experiment areas.

---

### Task 1: Live Runtime livefix2 — `context_right`, Vulkan delayload, version pin

**Files:**
- Modify: `live-runtime/src/main.cpp` (the `begin()` method, ~line 420)
- Modify: `live-runtime/CMakeLists.txt` (MSVC block at the bottom)
- Modify: `tools/build_live_runtime.ps1` (lines 12, 52)
- Modify: `config.py:92` (`LIVE_RUNTIME_VERSION`)
- Test: `tests/test_live_runtime_source.py`

**Interfaces:**
- Consumes: nothing (foundation task).
- Produces: runtime accepting optional integer `context_right` ∈ {0,3,6,13} in `begin` params; manifest capabilities include `"offline-context"`; `config.LIVE_RUNTIME_VERSION == "transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2"`. Later tasks gate on the capability string.

- [ ] **Step 1: Write the failing source-contract test**

Append to `tests/test_live_runtime_source.py`:

```python
def test_native_runtime_supports_offline_context_and_delayload():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")

    # begin() must accept an optional right-context parameter validated
    # against the values Nemotron 3.5 was trained for.
    assert '"context_right"' in source
    assert "att_context_right" in source
    for value in ("0", "3", "6", "13"):
        assert f"== {value}" in source
    # The loader must be delayloaded so loader-less machines still start
    # and fall back to the strict CPU backend.
    assert "/DELAYLOAD:vulkan-1.dll" in cmake
    assert "delayimp" in cmake


def test_live_runtime_version_is_livefix2():
    assert config.LIVE_RUNTIME_VERSION == (
        "transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2"
    )
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_runtime_source.py -v`
Expected: the two new tests FAIL (assertions miss).

- [ ] **Step 3: Implement the C++ and build-script changes**

In `live-runtime/src/main.cpp`, inside `begin()`, replace the hard-coded R=0 block (currently: the comment "Nemotron 3.5 was trained for R={0,3,6,13}. R=0 removes …" followed by `parakeet_stream.att_context_right = 0;`) with:

```cpp
            // Nemotron 3.5 was trained for R={0,3,6,13}. Live streams pin
            // R=0 so commit boundaries reach the drawer promptly; an
            // offline full-file decode may pass a larger trained value for
            // accuracy through the optional context_right parameter.
            const Json & context = params.at("context_right");
            int att_context_right = 0;
            if (context.kind == Json::Kind::Number) {
                att_context_right = static_cast<int>(context.number);
                if (att_context_right != 0 && att_context_right != 3
                        && att_context_right != 6 && att_context_right != 13) {
                    throw std::runtime_error("invalid context_right");
                }
            }
            parakeet_stream.att_context_right = att_context_right;
```

(`Json::Kind::Number` and `at()` returning a missing sentinel already exist in this file; an absent field therefore keeps R=0 — old callers are unaffected.)

In `live-runtime/CMakeLists.txt`, extend the existing `if(MSVC)` block:

```cmake
if(MSVC)
    # The downloaded runtime must not require a separately installed VC
    # redistributable. This setting propagates to FetchContent dependencies.
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()
```
becomes
```cmake
if(MSVC)
    # The downloaded runtime must not require a separately installed VC
    # redistributable. This setting propagates to FetchContent dependencies.
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
    # Resolve the Vulkan loader on first backend use: a machine without any
    # vendor GPU driver must still start and fall back to the CPU backend
    # instead of failing process creation on a missing vulkan-1.dll.
    target_link_options(MeThemLiveRuntime PRIVATE "/DELAYLOAD:vulkan-1.dll")
    target_link_libraries(MeThemLiveRuntime PRIVATE delayimp)
endif()
```

In `tools/build_live_runtime.ps1`: `$runtimeVersion = "transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2"` (line 12) and add the capability to the manifest (line 52):

```powershell
    capabilities = @("streaming", "multi-session", "cpu", "offline-context") + $(if ($Vulkan) { @("vulkan") } else { @() })
```

In `config.py:92`: `LIVE_RUNTIME_VERSION = "transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2"`.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_runtime_source.py tests/test_live_runtime_manager.py -v`
Expected: PASS (manager tests must still pass — they use fixtures, not the network).

- [ ] **Step 5: Build and install livefix2 locally (manual verification)**

```bash
"/d/PROGS/VS/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe" -S live-runtime -B build/live-runtime -A x64 -DME_THEM_LIVE_VULKAN=ON
"/d/PROGS/VS/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe" --build build/live-runtime --config Release --target MeThemLiveRuntime
mkdir -p live-runtimes/transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2
cp build/live-runtime/Release/MeThemLiveRuntime.exe live-runtimes/transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2/
```
Then write `live-runtimes/<new version>/runtime-manifest.json` by copying the livefix1 manifest and changing `runtime_version` plus `capabilities` to `["streaming", "multi-session", "cpu", "offline-context", "vulkan"]` (sizes/sha are dev-install diagnostics, not release assets; `validate_install` enforces the file entry — recompute with `sha256sum`/`stat` if it complains).
Verify: `"/d/PROGS/VC/Tools/MSVC/14.51.36231/bin/Hostx64/x64/dumpbin.exe" -dependents live-runtimes/<new>/MeThemLiveRuntime.exe` no longer lists `vulkan-1.dll` as a static import.

- [ ] **Step 6: Commit**

```bash
git add live-runtime/src/main.cpp live-runtime/CMakeLists.txt tools/build_live_runtime.ps1 config.py tests/test_live_runtime_source.py
git commit -m "feat: live runtime livefix2 accepts offline context_right and delayloads vulkan"
```

---

### Task 2: Client and coordinator `context_right` passthrough (capability-gated)

**Files:**
- Modify: `live_runtime_client.py:207` (`begin`)
- Modify: `transcribe/streaming.py:177` (`StreamingCoordinator.start`)
- Modify: `live_runtime_manager.py` (new helper after `snapshot()`, ~line 140)
- Test: `tests/test_live_runtime_client.py`, `tests/test_live_streaming.py`

**Interfaces:**
- Consumes: Task 1 capability string `"offline-context"`.
- Produces:
  - `LiveRuntimeClient.begin(stream_id: str, language: str, context_right: int | None = None) -> dict` — emits the field only when `context_right` is not None.
  - `StreamingCoordinator.start(model_path, *, backend: str, language: str, context_right: int = 0) -> None`.
  - `live_runtime_manager.supports_offline_context() -> bool` (True iff installed snapshot advertises the capability).

- [ ] **Step 1: Write failing tests**

In `tests/test_live_runtime_client.py` (follow its existing fake-process pattern; if it drives a stub executable, instead unit-test the payload builder — simplest: assert on the params dict shape via a recording fake):

```python
def test_begin_omits_context_right_unless_requested():
    import live_runtime_client as lrc

    recorded = {}

    class Fake(lrc.LiveRuntimeClient):
        def _request(self, method, params, timeout=None):
            recorded["call"] = (method, dict(params))
            return {}

    fake = Fake()
    fake.begin("me", "ru-RU")
    assert recorded["call"] == ("begin", {"stream": "me", "language": "ru-RU"})
    fake.begin("me", "ru-RU", context_right=13)
    assert recorded["call"] == (
        "begin", {"stream": "me", "language": "ru-RU", "context_right": 13},
    )
```

In `tests/test_live_streaming.py`, extend the existing `FakeClient.begin` signature to `def begin(self, stream, language, context_right=None): self.calls.append(("begin", stream, language, context_right))` and add:

```python
def test_start_passes_offline_context_right(tmp_path):
    client = FakeClient()
    coordinator = StreamingCoordinator(client, lambda event: None, generation=1)
    coordinator.start(
        tmp_path / "m.gguf", backend="cpu", language="ru", context_right=13
    )
    assert client.calls[2] == ("begin", "me", "ru-RU", 13)
    assert client.calls[3] == ("begin", "them", "ru-RU", 13)
    coordinator.abort()


def test_live_runtime_manager_offline_context_capability():
    import live_runtime_manager

    assert live_runtime_manager.supports_offline_context() in (True, False)
```

(The second test is a smoke; the real gate asserts below.)

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_runtime_client.py tests/test_live_streaming.py -v`
Expected: FAIL — `begin()` got an unexpected keyword / calls mismatch.

- [ ] **Step 3: Implement**

`live_runtime_client.py`:

```python
    def begin(
        self, stream_id: str, language: str, context_right: int | None = None
    ) -> dict:
        params: dict = {"stream": stream_id, "language": language}
        # Truthiness is deliberate: 0 and None both omit the field, which the
        # runtime treats identically (absent -> R=0). Only a positive trained
        # value crosses the wire.
        if context_right:
            params["context_right"] = int(context_right)
        return self._request("begin", params)
```

`transcribe/streaming.py` — `start()`:

```python
    def start(
        self, model_path, *, backend: str, language: str, context_right: int = 0
    ) -> None:
        locale = LANGUAGE_LOCALES.get(language)
        if locale is None:
            raise ValueError(f"unsupported streaming language: {language}")
        self.client.hello()
        self.client.load_model(model_path, backend)
        try:
            self.client.begin("me", locale, context_right=context_right or None)
            self.client.begin("them", locale, context_right=context_right or None)
        except Exception:
            self.client.unload_model()
            raise
        self._active = True
```

`live_runtime_manager.py`, after `snapshot()`:

```python
def supports_offline_context(directory: Path = LIVE_RUNTIME_DIR) -> bool:
    """Whether the installed runtime accepts the offline context_right field."""
    return "offline-context" in snapshot(directory).get("capabilities", [])
```

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_runtime_client.py tests/test_live_streaming.py -v`
Expected: PASS (including all pre-existing streaming tests — the old two-arg `begin` call sites now pass the keyword default).

- [ ] **Step 5: Commit**

```bash
git add live_runtime_client.py transcribe/streaming.py live_runtime_manager.py tests/test_live_runtime_client.py tests/test_live_streaming.py
git commit -m "feat: coordinator and client pass capability-gated context_right"
```

---

### Task 3: Offline replay module `transcribe/offline.py`

**Files:**
- Create: `transcribe/offline.py`
- Test: `tests/test_offline_decode.py`

**Interfaces:**
- Consumes: `StreamingCoordinator.start(..., context_right=)`, `live_model_manager.validate_model(model_id) -> Path`, `live_runtime_manager.supports_offline_context()`, `live_runtime_client.get_live_runtime_client()`, `audio.io.load_audio_mono(path) -> np.ndarray` (float32 16 kHz mono).
- Produces:

```python
class OfflineDecodeError(RuntimeError): ...
class OfflineDecodeCancelled(Exception): ...

def decode_recording(
    paths: dict[str, Path],            # {"me": Path, "them": Path} (call/online) or {"me": Path} (import)
    model_id: str,                     # e.g. "nemotron-3.5-asr-streaming-0.6b-Q8_0"
    language: str,                     # settings language key; "auto" allowed
    *,
    context_right: int = 13,
    progress=None,                     # Callable[[float], None], 0..1 across all channels
    cancel: threading.Event | None = None,
) -> list[Segment]                     # transcribe.types.Segment, speaker me/them
```

Raises `OfflineDecodeCancelled` between chunks when `cancel` is set; `OfflineDecodeError` on model/runtime problems. Returns merged, time-sorted segments.

- [ ] **Step 1: Write failing tests**

`tests/test_offline_decode.py`:

```python
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

import transcribe.offline as offline


class ReplayFakeClient:
    """Streams a scripted committed transcript for any feed."""

    def __init__(self, text="привет мир. "):
        self.text = text
        self.fed_ms = 0
        self.loaded = None
        self.begins = []

    def hello(self): ...
    def load_model(self, path, backend):
        self.loaded = path

    def begin(self, stream, language, context_right=None):
        self.begins.append((stream, language, context_right))

    def feed(self, stream, samples):
        self.fed_ms += int(samples.size / 16)  # 16 samples per ms
        chunk = self.text * max(1, samples.size // 16000)
        return {
            "committed": chunk,
            "unstable": "",
            "input_ms": self.fed_ms,
        }

    def finalize(self, stream):
        return {"committed": self.text, "unstable": "", "input_ms": self.fed_ms}

    def unload_model(self): ...


@pytest.fixture
def wired(monkeypatch, tmp_path):
    fake = ReplayFakeClient()
    monkeypatch.setattr(offline, "get_live_runtime_client", lambda: fake)
    monkeypatch.setattr(
        offline, "validate_model", lambda model_id: tmp_path / "model.gguf"
    )
    monkeypatch.setattr(offline, "supports_offline_context", lambda: True)
    return fake


def _audio(seconds=1.0):
    return (np.sin(np.linspace(0.0, 440 * 2 * np.pi, int(16000 * seconds))) * 9000)


def test_decode_replays_both_channels_with_context(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path: _audio(1.0)
    )
    segments = offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")},
        "nemotron-3.5-asr-streaming-0.6b-Q8_0",
        "ru",
    )
    assert wired.loaded == tmp_path / "model.gguf"
    assert ("me", "ru-RU", 13) in wired.begins
    assert ("them", "ru-RU", 13) in wired.begins
    assert segments and all(s.speaker in ("me", "them") for s in segments)


def test_decode_drops_context_without_capability(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "supports_offline_context", lambda: False)
    monkeypatch.setattr(offline, "load_audio_mono", lambda path: _audio(1.0))
    offline.decode_recording(
        {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
    )
    assert all(call[2] is None for call in wired.begins)


def test_decode_cancel_raises_between_chunks(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path: _audio(4.0))
    cancel = threading.Event()
    seen = []

    def progress(fraction):
        seen.append(fraction)
        if len(seen) == 2:
            cancel.set()

    with pytest.raises(offline.OfflineDecodeCancelled):
        offline.decode_recording(
            {"me": Path("a.opus")},
            "nemotron-3.5-asr-streaming-0.6b-Q8_0",
            "ru",
            progress=progress,
            cancel=cancel,
        )


def test_decode_rejects_unknown_model(wired):
    import transcribe.offline as od

    (wired_lazy := od)  # keep lint quiet about unused import style
    with pytest.raises(od.OfflineDecodeError):
        od.decode_recording(
            {"me": Path("a.opus")}, "not-a-model", "ru"
        )
```

(If `validate_model` is monkeypatched, the unknown-model test must run with the patch removed — structure that test with its own fixture that patches `validate_model` to raise `live_model_manager.LiveModelError("not_found", ...)` and asserts the wrapper converts it to `OfflineDecodeError`.)

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_offline_decode.py -v`
Expected: FAIL — `ModuleNotFoundError: transcribe.offline`.

- [ ] **Step 3: Implement `transcribe/offline.py`**

```python
"""Faster-than-realtime offline decode of saved tracks through the live runtime.

The post-Stop Nemotron final is a replay: the same StreamingCoordinator that
powers the live drawer is fed the decoded source files and finalized, so the
final pass reuses one proven segmentation/timestamping implementation.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import numpy as np

from audio.io import load_audio_mono
from live_model_manager import LiveModelError, validate_model
from live_runtime_client import get_live_runtime_client
from live_runtime_manager import supports_offline_context
from transcribe.streaming import StreamingCoordinator
from transcribe.types import Segment

_FEED_SECONDS = 1.0
_SAMPLE_RATE = 16_000
_OFFLINE_CONTEXT_RIGHT = 13


class OfflineDecodeError(RuntimeError):
    pass


class OfflineDecodeCancelled(Exception):
    pass


def decode_recording(
    paths: dict[str, Path],
    model_id: str,
    language: str,
    *,
    context_right: int = _OFFLINE_CONTEXT_RIGHT,
    progress: Callable[[float], None] | None = None,
    cancel: threading.Event | None = None,
) -> list[Segment]:
    try:
        model_path = validate_model(model_id)
    except LiveModelError as exc:
        raise OfflineDecodeError(f"live model unavailable: {exc.code}") from exc
    client = get_live_runtime_client()
    # Optional field: preserved livefix1 runtimes decode at R=0 instead.
    right = context_right if supports_offline_context() else 0

    total = 0.0
    decoded: dict[str, np.ndarray] = {}
    for stream_id, path in paths.items():
        pcm = load_audio_mono(Path(path))
        decoded[stream_id] = np.clip(
            np.rint(np.asarray(pcm, dtype=np.float32) * 32767.0),
            -32768, 32767,
        ).astype(np.int16)
        total += decoded[stream_id].size / _SAMPLE_RATE
    if total <= 0.0:
        raise OfflineDecodeError("no decodable audio")

    coordinator = StreamingCoordinator(client, lambda event: None, generation=0)
    coordinator.start(
        model_path, backend="auto", language=language, context_right=right
    )
    try:
        fed = 0.0
        chunk_samples = int(_FEED_SECONDS * _SAMPLE_RATE)
        for stream_id, samples in decoded.items():
            for offset in range(0, samples.size, chunk_samples):
                if cancel is not None and cancel.is_set():
                    raise OfflineDecodeCancelled()
                coordinator.feed(
                    stream_id,
                    samples[offset : offset + chunk_samples],
                    _SAMPLE_RATE,
                    timeline_start=0.0,
                )
                fed += chunk_samples / _SAMPLE_RATE
                if progress is not None:
                    progress(min(1.0, fed / total))
        if cancel is not None and cancel.is_set():
            raise OfflineDecodeCancelled()
        return coordinator.finalize()
    finally:
        if coordinator._active:  # noqa: SLF001 - abort unlocks without finalize
            coordinator.abort()
```

Note: `coordinator.feed` needs voiced audio to place lines; real meeting audio provides it. The `ReplayFakeClient` in tests returns text on silence, which exercises the plumbing only — that is the intent.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_offline_decode.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transcribe/offline.py tests/test_offline_decode.py
git commit -m "feat: offline replay decode through the streaming coordinator"
```

---

### Task 4: Engine key plumbing — settings, model values, post-stop resolution, prewarm

**Files:**
- Modify: `config.py` (`ENGINES` ~line 287, `resolve_post_stop_action` ~line 198)
- Modify: `settings.py:76,236` (engine field comment + validation — the validation reads `config.ENGINES`, so it picks the new key up automatically)
- Modify: `gui/web_api.py` (`_model_values` 294, `_current_model_value` 3293, `set_engine` 2116, initial state `engine_values` 766 + `model`/`model_values`, `_local_engine_idle_at_startup` 1556, `_check_required_models_ready`)
- Test: `tests/test_settings.py`, `tests/test_config.py` (create if absent), `tests/test_prewarm_policy.py`

**Interfaces:**
- Consumes: Task 2 `context_right`; `live_model_manager.LIVE_MODEL_CATALOG` ids.
- Produces:
  - `config.ENGINES` contains `ChoiceMeta("nemotron", "Nemotron (локально)")`.
  - `resolve_post_stop_action(action: str, live_method: str, engine: str = "local") -> str` — `auto` + engine `nemotron` → `"nemotron_final"`; all existing results unchanged otherwise.
  - `_model_values("nemotron") -> list[str]` = the three quant catalog ids; `_current_model_value()` returns `settings.live_streaming_model` when engine is nemotron.
  - `_check_required_models_ready` accepts `engine_key="nemotron"`: validates the live setup (runtime installed + selected GGUF downloaded) for call/online; for `mode_key="room"` runs the existing local-engine whisper checks instead.

- [ ] **Step 1: Write failing tests**

`tests/test_settings.py` (extend the resolver block at ~line 375):

```python
def test_resolve_post_stop_action_nemotron_engine():
    from config import resolve_post_stop_action

    assert (
        resolve_post_stop_action("auto", "streaming", engine="nemotron")
        == "nemotron_final"
    )
    assert (
        resolve_post_stop_action("auto", "off", engine="nemotron")
        == "nemotron_final"
    )
    assert resolve_post_stop_action("auto", "streaming") == "keep_quick"
    assert (
        resolve_post_stop_action("keep_quick", "streaming", engine="nemotron")
        == "keep_quick"
    )


def test_settings_accepts_nemotron_engine():
    from config import ENGINES

    assert "nemotron" in {e.key for e in ENGINES}
```

`tests/test_prewarm_policy.py` (follow its existing construction of a WebApi-with-settings fixture; add):

```python
def test_nemotron_engine_never_prewarms_whisper(...):
    # Construct/reuse the suite's WebApi fixture; set api.settings.engine = "nemotron"
    assert api._local_engine_idle_at_startup() is True
```

(Use the same fixture names that file already uses — read its first test and mirror the setup.)

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_settings.py tests/test_prewarm_policy.py -v`
Expected: new tests FAIL (`KeyError`/wrong result).

- [ ] **Step 3: Implement**

`config.py`:

```python
ENGINES = (
    ChoiceMeta("local", "Локально (WhisperX)"),
    ChoiceMeta("groq", "Groq API"),
    ChoiceMeta("nemotron", "Nemotron (локально)"),
)
```

`resolve_post_stop_action` — new signature and body:

```python
def resolve_post_stop_action(action: str, live_method: str, engine: str = "local") -> str:
    """Resolve the method/engine-aware post-Stop default to a concrete action.

    ``"auto"`` is the fresh-install default and is deliberately not a visible
    radio choice. Streaming keeps its quick transcript on other engines; the
    Nemotron engine instead runs its fast offline full-file decode, which is
    measurably better than the live draft. Explicit choices (including the
    ``auto_improve`` migration value) pass through unchanged.
    """
    if action != "auto":
        return action
    if engine == "nemotron":
        return "nemotron_final"
    return "keep_quick" if live_method == "streaming" else "ask"
```

Fix both call sites (`gui/web_api.py:1575` and `:4061`) to pass `engine=self.settings.engine`.

`gui/web_api.py` `_model_values`:

```python
def _model_values(engine_key: str) -> list[str]:
    if engine_key == "nemotron":
        import live_model_manager

        return [item.id for item in live_model_manager.LIVE_MODEL_CATALOG]
    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)
```

`_current_model_value`:

```python
    def _current_model_value(self) -> str:
        if self.settings.engine == "groq":
            return self.settings.groq_model
        if self.settings.engine == "nemotron":
            return self.settings.live_streaming_model
        return self.settings.whisper_model
```

`set_engine` — the model-pick block becomes engine-aware:

```python
        model_values = _model_values(key)
        new_model = self._current_model_for(key)
        if not new_model or new_model not in model_values:
            new_model = model_values[0]
            if key == "groq":
                self.settings.groq_model = new_model
            elif key == "nemotron":
                self.settings.live_streaming_model = new_model
            else:
                self.settings.whisper_model = new_model
```
with a small helper:
```python
    def _current_model_for(self, engine_key: str) -> str:
        if engine_key == "groq":
            return self.settings.groq_model
        if engine_key == "nemotron":
            return self.settings.live_streaming_model
        return self.settings.whisper_model
```
(and `_current_model_value` becomes `return self._current_model_for(self.settings.engine)`).

`set_engine` plan behavior (decided, reconciled with Task 9): `set_engine` keeps its existing contract — it calls `get_local_setup_plan(key, mode)` and returns `needs_local_setup` while components are missing (after Task 9 that includes the Live Runtime + GGUF). That refusal is the feature's consent point, not a dead end: the guide/LocalSetupDialog download path (Task 9's `download_local_setup("nemotron")`) installs the components and persists the engine selection on success, exactly like the local-engine flow. Between Task 4 and Task 9 the plan returns `ready=True` for `call` mode (nothing checks nemotron components yet); the Start gate below is the second line of defense in both phases. The Task 12 consent must therefore mirror `confirmLocalDownload`'s `needs_local_setup → openLocalSetup → return` routing — it does, see Task 12.

After the model-pick block, coerce the live method (chunked windows would run WhisperX on an engine that has none):

```python
        if key == "nemotron" and self.settings.live_transcription \
                and self.settings.live_transcription_method == "chunked":
            self.settings.live_transcription_method = "streaming"
            self._put("settings", {"live_transcription_method": "streaming"})
```

`_local_engine_idle_at_startup` — insert at the top of the predicate:

```python
        if self.settings.engine == "nemotron":
            # The Nemotron engine never runs WhisperX in this session; its
            # final is the native replay. Room mode falls back to Whisper,
            # but that path loads on demand exactly like a later Improve.
            return True
```

`_check_required_models_ready` — add at the top of the engine dispatch:

```python
        if engine_key == "nemotron":
            if mode_key == "room":
                engine_key = "local"  # Room falls back to the Whisper pipeline
            else:
                setup = self.get_live_streaming_setup(validate=True)
                if not setup["ready"]:
                    return _msg("error.liveStreamingNotReady")
                return None
```

(Add the `error.liveStreamingNotReady` i18n key in Task 10's block; payload follows the standard `{key, params}` contract.)

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_settings.py tests/test_prewarm_policy.py tests/test_web_api*.py -v` (adjust the web-api test filename to what exists — `grep -rl "engine_values" tests/`).
Expected: PASS — especially every test that asserts `engine_values == ["local", "groq"]` must be updated to the new three-key list (grep `engine_values` in tests/ and fix all).

- [ ] **Step 5: Commit**

```bash
git add config.py settings.py gui/web_api.py tests/test_settings.py tests/test_prewarm_policy.py
git commit -m "feat: nemotron engine key with model values and post-stop resolution"
```

---

### Task 5: `quality="final"` provenance + source-deletion gate

**Files:**
- Modify: `output.py:292-323` (`load_transcription_metadata`, `write_transcription_metadata`)
- Modify: `gui/web_api.py` (the auto-save deletion decision — locate with `grep -n "delete_wav_after" gui/web_api.py`; the site that suppresses deletion for quick)
- Test: `tests/test_output.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `quality` accepts `"final"` everywhere `"quick"`/`"improved"` already flow; deletion suppression applies to `{"quick", "final"}`.

- [ ] **Step 1: Write failing test**

`tests/test_output.py`:

```python
def test_transcription_metadata_accepts_final_quality(tmp_path):
    from output import load_transcription_metadata, write_transcription_metadata

    write_transcription_metadata(
        "m", tmp_path, quality="final", method="offline",
        model_id="nemotron-3.5-asr-streaming-0.6b-Q8_0", language="ru",
    )
    meta = load_transcription_metadata("m", tmp_path)
    assert meta["quality"] == "final"
    assert meta["method"] == "offline"
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_output.py -v`
Expected: FAIL — `ValueError: invalid transcription quality: 'final'`.

- [ ] **Step 3: Implement**

In `output.py`, change both membership sets to `{"quick", "improved", "final"}` (loader validation at ~292 and writer validation at ~322) and the docstring line "quick/improved" → "quick/final/improved".

In `gui/web_api.py`, find the auto-save deletion gate (`grep -n "delete_wav_after" gui/web_api.py`): wherever quality `quick` suppresses `delete_wav_after`, include `final` (e.g. `quality not in {"quick", "final"}`). Apply the same change to any sibling gate in the manual `save_outputs` path found by the same grep.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_output.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add output.py gui/web_api.py tests/test_output.py
git commit -m "feat: final transcript provenance with retained source audio"
```

---

### Task 6: Stop flow — the offline final worker

**Files:**
- Modify: `gui/web_api.py` (`stop_recording` post-stop block ~4043-4090; `_start_transcription` 5558 — engine override + nemotron branch; `_commit_quick_transcript` surroundings)
- Test: `tests/test_nemotron_stop.py` (create; mirror the fixture style of `tests/test_live_worker.py` — read its first 60 lines for the WebApi-with-fake-live construction)

**Interfaces:**
- Consumes: Tasks 2–5 (`decode_recording`, resolver, `final` quality).
- Produces: `_start_transcription(..., engine_override: Optional[str] = None, model_override: Optional[str] = None)`; behavior — when the effective engine is `nemotron`, the worker replays sources instead of calling the pipeline and commits `quality="final", method="offline", model_id=<quant id>`, `_last_remote_speakers_combined=True` for online, plus the existing `quick.remoteCombined` warning payload for online.

- [ ] **Step 1: Write failing tests**

`tests/test_nemotron_stop.py` — three tests around a WebApi fixture whose `stop_recording` runs with `settings.engine="nemotron"`, `post_stop_transcription="auto"`, live streaming attempted with a fake live draft, and `transcribe.offline.decode_recording` monkeypatched to return two `Segment`s:

```python
def test_auto_post_stop_runs_nemotron_final(...):
    # after stop_recording(...) resolves:
    #   decode_recording called once with both channel paths and context 13
    #   api._last_transcript_quality == "final"
    #   api._last_transcription_method == "offline"
    #   api._last_transcription_model_id startswith "nemotron-3.5"

def test_nemotron_final_failure_keeps_quick(...):
    # decode_recording raises OfflineDecodeError -> quality stays "quick",
    # source paths retained, transcription_state ends "error"

def test_room_mode_nemotron_falls_back_to_local_engine(...):
    # settings.mode = "room": pipeline.transcribe_room is invoked with the
    # local engine override (monkeypatch pipeline.transcribe_room and assert
    # its engine argument came from get_engine("local", ...))
```

Concrete assertions mirror `tests/test_live_worker.py`'s event/state checks — build the fixture by copying that file's `make_api()`-style helper.

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_nemotron_stop.py -v`
Expected: FAIL — resolver returns `keep_quick`, no replay call.

- [ ] **Step 3: Implement**

**3a. `_start_transcription` overrides.** Add parameters `engine_override=None, model_override=None`; set `engine_key = engine_override or self.settings.engine` and `engine_model = model_override or self._current_model_for(engine_key)`. In the worker, before `probe_cloud`, branch:

```python
                if engine_key == "nemotron":
                    segments = self._replay_offline(
                        wav_snapshot, language, put, cancel_event, progress
                    )
                else:
                    probe = probe_cloud(engine_key)
                    ...existing body...
```

`probe_cloud`/credential activation and the pipeline call are skipped for nemotron (no cloud, no WhisperX). Factor the replay into a helper on the class:

```python
    def _replay_offline(self, wavs, language, put, cancel_event, progress):
        from transcribe.offline import OfflineDecodeCancelled, decode_recording

        # Match the pipeline's entry contract: a call/online recording must
        # carry both channels. Dropping an empty path silently would commit
        # a "final" transcript missing half the meeting.
        missing = [
            key for key in ("me", "them") if key in wavs and not wavs[key]
        ]
        if missing:
            raise RuntimeError("missing channel for offline decode")
        paths = {key: Path(value) for key, value in wavs.items() if value}
        put("status", _msg("status.nemotronFinalizing"))
        try:
            return decode_recording(
                paths,
                self.settings.live_streaming_model,
                language,
                progress=lambda fraction: progress(
                    int(fraction * 1000), 1000
                ),
                cancel=cancel_event,
            )
        except OfflineDecodeCancelled:
            raise _TranscriptionCancelled()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(str(exc)) from exc
```

In the success-commit block — replace the quality/method lines **inside the existing `with self._transcribe_state_lock:` commit (~5885-5903), before any `done` event is emitted**, so the final `done` payload and `_auto_save_transcript` both read the new values:

```python
                    self._last_transcript_quality = (
                        "final" if engine_key == "nemotron" else "improved"
                    )
                    self._last_transcription_method = (
                        "offline" if engine_key == "nemotron" else "final"
                    )
```

**3b. Stop-flow routing** (~4043-4090). Replace the `== "auto_improve"` check with action dispatch:

```python
                action = resolve_post_stop_action(
                    self.settings.post_stop_transcription,
                    live_method,
                    self.settings.engine,
                )
                if action == "auto_improve":
                    ...existing _start_transcription call unchanged...
                elif action == "nemotron_final":
                    if mode_key == "room":
                        # Room has no channel identity: keep the Whisper
                        # pipeline for the final and say so.
                        self._put(
                            "transcription_warning",
                            _msg("warn.nemotronRoomFallback"),
                        )
                        self._start_transcription(
                            paths, stem, mode_key=mode_key,
                            draft_segments=live_draft,
                            preserved_quality="quick",
                            engine_override="local",
                        )
                    else:
                        self._start_transcription(
                            paths, stem, mode_key=mode_key,
                            draft_segments=live_draft,
                            preserved_quality="quick",
                            engine_override="nemotron",
                        )
```

And in the no-live-draft `else` branch of the stop flow, apply the same rule: engine nemotron + call/online → `_start_transcription(..., engine_override="nemotron")`; engine nemotron + room → `engine_override="local"` with the warning. (When `engine_override` equals the setting, passing it is harmless.)

Online combined-voices banner: in the success commit, `self._last_remote_speakers_combined` for nemotron online becomes `mode_key == "online"` (the replay never diarizes, so the existing `and not with_diarization` factor is implicitly false — document this next to the assignment); the existing `quick.remoteCombined` warning payload (`_commit_quick_transcript` already emits it for online) keeps rendering.

**3c. Failure path.** The existing `_finish_transcription("error", has_draft, …)` call already restores/keeps the quick draft — verify in the failure test that quality stays `quick` (the snapshot restore from Task 5's gate covers deletion).

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_nemotron_stop.py tests/test_live_worker.py tests/test_pipeline.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_nemotron_stop.py
git commit -m "feat: post-stop nemotron offline final with room fallback"
```

---

### Task 7: Imports and batch on the nemotron engine

**Files:**
- Modify: `gui/web_api.py` (`_transcribe_imported_audio` — locate with `grep -n "_transcribe_imported_audio" gui/web_api.py`; the single-file worker at `transcribe_imported_file` and `_run_batch_jobs`)
- Test: `tests/test_import_nemotron.py` (create; reuse the import-flow fixture pattern from `grep -rln "transcribe_imported_file" tests/`)

**Interfaces:**
- Consumes: Task 6 `engine_override="nemotron"` on `_start_transcription`.
- Produces: imports with engine nemotron run the replay on the copied `import_<ts>_me.<ext>` file; `with_diarization=True` is refused with `error.nemotronNoDiarization` payload (locale-neutral `{key, params}`).

- [ ] **Step 1: Write failing tests**

```python
def test_import_nemotron_plain_replay(...):
    # engine="nemotron": decode_recording receives {"me": <copied path>};
    # result committed with quality "final", speaker "me" only.

def test_import_nemotron_refuses_diarization(...):
    # with_diarization=True -> {"ok": False, "error": {"key": "error.nemotronNoDiarization"}}
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/test_import_nemotron.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement**

In the single-file import worker and `_run_batch_jobs`, before the Room-pipeline branch:

```python
        if self.settings.engine == "nemotron":
            if with_diarization:
                return {
                    "ok": False,
                    "error": _msg("error.nemotronNoDiarization"),
                }
            self._start_transcription(
                {"me": str(copied_path)},
                stem,
                mode_key="room",
                engine_override="nemotron",
            )
            return {"ok": True}
```

(`mode_key="room"` with the nemotron override routes to the replay branch from Task 6 — the room fallback only applies when the *effective* engine is `local`; ensure the Task 6 branch keys on `engine_key == "nemotron"` before the mode dispatch, which it does.) Batch jobs use the same guard per file.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_import_nemotron.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/test_import_nemotron.py
git commit -m "feat: imports transcribe through the nemotron replay"
```

---

### Task 8: `improve_transcript` engine/model override

**Files:**
- Modify: `gui/web_api.py:2662` (`improve_transcript`)
- Test: extend the file found by `grep -rln "improve_transcript" tests/`

**Interfaces:**
- Consumes: Task 6 `engine_override`/`model_override`.
- Produces: `improve_transcript(glossary_mode="meeting", template_name="", with_diarization=True, engine=None, model=None) -> dict`; `engine` ∈ {`local`, `groq`} (nemotron refused with `error.invalidImproveEngine`); `model` validated against the chosen engine's `_model_values`; groq requires a configured key (`error.groqKeyMissing` payload or the existing key-missing message the Groq engine path uses — grep `save_credentials`-adjacent groq gate and reuse its key).

- [ ] **Step 1: Write failing tests**

```python
def test_improve_rejects_nemotron_engine(...):
    result = api.improve_transcript(engine="nemotron")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidImproveEngine"

def test_improve_local_model_override(...):
    # engine="local", model="medium": _start_transcription receives
    # model_override="medium" (monkeypatch and assert).
```

- [ ] **Step 2: Run to verify failure**

Run: the extended test file with `-v`. Expected: FAIL (unexpected keyword).

- [ ] **Step 3: Implement**

At the top of the validation section:

```python
        engine_override = engine if engine in ("local", "groq") else None
        if engine is not None and engine_override is None:
            return {"ok": False, "error": _msg("error.invalidImproveEngine")}
        model_override = None
        if model_override is not None or engine_override is not None:
            chosen = engine_override or self.settings.engine
            values = _model_values(chosen)
            candidate = model_override or (
                self._current_model_for(chosen)
            )
            if candidate not in values:
                return {"ok": False, "error": _msg("error.unknownModel")}
            model_override = candidate
        if (engine_override or self.settings.engine) == "groq" and not getattr(
            self, "_groq_key", ""
        ):
            # Reuse the existing missing-key payload the Groq engine path
            # emits if one exists (grep `groqKey` in gui/web_api.py); only
            # add error.groqKeyMissing to the i18n block when nothing fits.
            return {"ok": False, "error": _msg("error.groqKeyMissing")}
```

and thread `engine_override=engine_override, model_override=model_override` into the `_start_transcription` call at the end of the method (find it via `grep -n "_start_transcription" gui/web_api.py | awk -F: '$1 > 2662 && $1 < 2900'`).

- [ ] **Step 4: Run tests**

Run: the extended file. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/
git commit -m "feat: improve pass runs on a chosen whisper or groq model"
```

---

### Task 9: Local-setup plan and download for the nemotron engine

**Files:**
- Modify: `gui/web_api.py:1049` (`get_local_setup_plan`), `:1237` (`download_local_setup`)
- Test: extend `grep -rln "get_local_setup_plan" tests/` result

**Interfaces:**
- Consumes: `get_live_streaming_setup(validate=False)`, `live_model_manager.find_live_model`.
- Produces: plan `{"supported": True, "ready": bool, "components": [...]}` where components are `{"id": "live-runtime", "name_key": "localSetup.componentLiveRuntime", "download_bytes": 81_000_000, "disk_bytes": 81_000_000}` (approx ZIP size; `download_live_runtime` reports exact progress) and `{"id": <quant id>, "name_key": "localSetup.componentNemotron", "name": "Nemotron 3.5 0.6B <quant>", "download_bytes": catalog download_bytes}`; `download_local_setup("nemotron", mode)` runs the missing live components sequentially through `_start_live_download` in one daemon thread, publishing the existing `local_setup` job states.

- [ ] **Step 1: Write failing tests**

```python
def test_local_setup_plan_nemotron_lists_live_components(...):
    # engine "nemotron" with nothing installed: components contain
    # "live-runtime" and the selected quant id; ready is False.

def test_download_local_setup_nemotron_drives_live_downloads(...):
    # monkeypatch _start_live_download recording components; missing both ->
    # sequential calls ["runtime", <quant id>]; job state reaches "complete".
```

- [ ] **Step 2: Run to verify failure** — new tests FAIL.

- [ ] **Step 3: Implement**

In `get_local_setup_plan`, before the external/local branches:

```python
        if engine_key == "nemotron":
            setup = self.get_live_streaming_setup(validate=False)
            if not setup["runtime"].get("ready"):
                components.append({
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                })
            selected_model = setup.get("model")
            if selected_model is None or not selected_model.get("downloaded"):
                info = live_model_manager.find_live_model(
                    self.settings.live_streaming_model
                )
                components.append({
                    "id": self.settings.live_streaming_model,
                    "name_key": "localSetup.componentNemotron",
                    "name": f"Nemotron 3.5 0.6B {info.quant}" if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                })
            for component in components:
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            ready = not components
            return {
                "supported": True,
                "ready": ready,
                "prompt_on_start": bool(
                    external
                    and not self.settings.local_runtime_prompt_seen
                    and not ready
                ),
                "engine": engine_key,
                "mode": mode_key,
                "components": components,
                "download_bytes": download_bytes,
                "disk_bytes": disk_bytes,
                "has_groq_key": bool(getattr(self, "_groq_key", "")),
                "has_hf_token": bool(getattr(self, "_hf_key", "")),
                "job": setup_state,
            }
```

(`setup_state` is whatever the method's tail already uses for the job slot — reuse the same variable/shape.)

(Import `live_model_manager` at the top of the branch like the existing method does.) In `download_local_setup`, add an early nemotron branch that reuses the job-state machine: spawn a daemon thread that, for each missing component id, calls `self._start_live_download(component)` — **checking each result**: a falsy/`ok: False` return aborts the job, publishes its error payload through the setup state, and stops (a malformed quant id must surface `error.modelNotFound`, not vanish). Join `self._live_download_thread` between components; mark the existing setup job state running/complete/error exactly as the local branch does (mirror the state transitions found in the current method body). On success, persist `settings.engine = "nemotron"` the same way the local branch persists its target engine.

- [ ] **Step 4: Run tests** — PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/web_api.py tests/
git commit -m "feat: local setup plan covers the nemotron engine components"
```

---

### Task 10: Frontend core — i18n block, sidebar coupling, provenance, Ask option

**Files:**
- Create: `frontend/src/lib/i18n/locales/nemotron-feature.js`
- Modify: all 15 `frontend/src/lib/i18n/locales/*.js` (one spread line each, mirroring `live-feature.js`)
- Modify: `frontend/src/components/Sidebar.svelte` (engine/model/live coupling), `frontend/src/components/TranscriptView.svelte` (provenance card + Ask action), `frontend/src/lib/store.js` (if a derived default needs seeding)
- Test: `frontend/tests/i18n.test.mjs` (parity auto-covers), new cases in `frontend/tests/models.test.mjs` for a pure `nemotronModelOptions` helper
- Build: `cd frontend && npm run build`

**Interfaces:**
- Consumes: backend `engine_values` (already contains `nemotron` after Task 4), `$modelsState.live_streaming.models`.
- Produces: `engine.nemotron` label; with engine nemotron the Model dropdown lists quants and writes `live_streaming_model` via `set_live_streaming_model`; live methods render Streaming|Off only; TranscriptView shows the `final` provenance card; the post-Stop Ask card gains a "run offline decode" action calling `transcribe_last`-equivalent path (the bridge method `transcribe_last` re-runs the last source through `_start_transcription`; verify with `grep -n "def transcribe_last" gui/web_api.py` and pass the nemotron override through it — add `engine` parameter defaulting to settings).

- [ ] **Step 1: Write failing node tests** in `frontend/tests/models.test.mjs`:

```js
test('nemotronModelOptions maps catalog quants to labels', () => {
  const options = nemotronModelOptions([
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M' },
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0' },
  ]);
  assert.deepEqual(options, [
    { value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', label: 'Nemotron 3.5 0.6B · Q4' },
    { value: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 0.6B · Q8' },
  ]);
});
```

with the pure helper exported from `frontend/src/lib/local-models.js`:

```js
export function nemotronModelOptions(models) {
  return (models || []).map((model) => ({
    value: model.id,
    label: `Nemotron 3.5 0.6B · ${String(model.quant || '').replace('_K_M', '').replace('_0', '')}`,
  }));
}
```

- [ ] **Step 2: Run** `node --test frontend/tests/models.test.mjs` — FAIL (import missing).

- [ ] **Step 3: Implement**

`nemotron-feature.js` — the grouped 15-locale block (same structure as `live-feature.js`; EN and RU given verbatim, translate the remaining 13 blocks mechanically — de, es, fr, pt, ja, zh, ko, tr, it, pl, uk, id, vi):

```js
// Nemotron-engine strings grouped so all 15 locale dictionaries receive the
// same contract in one reviewable block.
const feature = {
  en: {
    'engine.nemotron': 'Nemotron (fast, local)',
    'status.nemotronFinalizing': 'Decoding the recording offline…',
    'final.title': 'Offline decode ready',
    'final.desc': 'A faster, more accurate draft. Improve with a glossary for reference-grade text.',
    'quick.runFinal': 'Decode offline (better draft)',
    'warn.nemotronRoomFallback': 'Room meetings use the Whisper pipeline for speaker separation.',
    'error.invalidImproveEngine': 'Choose Whisper or Groq for improving.',
    'error.nemotronNoDiarization': 'Speaker separation is not available on the Nemotron engine.',
    'error.liveStreamingNotReady': 'The Nemotron engine needs the Live Runtime and its model — download them first.',
    'sidebar.nemotronEngineHint': 'Fast local engine — draft instantly, offline decode after Stop.',
    'localSetup.componentLiveRuntime': 'Live Runtime (native decode)',
    'localSetup.componentNemotron': 'Nemotron model',
  },
  ru: {
    'engine.nemotron': 'Nemotron (быстро, локально)',
    'status.nemotronFinalizing': 'Офлайн-декодирование записи…',
    'final.title': 'Офлайн-декод готов',
    'final.desc': 'Более точный черновик. Для эталонной точности — «Улучшить» с глоссарием.',
    'quick.runFinal': 'Декодировать офлайн (точнее черновика)',
    'warn.nemotronRoomFallback': 'Для разделения спикеров в комнате используется конвейер Whisper.',
    'error.invalidImproveEngine': 'Для улучшения выберите Whisper или Groq.',
    'error.nemotronNoDiarization': 'Разделение спикеров недоступно на движке Nemotron.',
    'error.liveStreamingNotReady': 'Движку Nemotron нужны Live Runtime и модель — сначала скачайте их.',
    'sidebar.nemotronEngineHint': 'Быстрый локальный движок — мгновенный черновик, офлайн-декод после Stop.',
    'localSetup.componentLiveRuntime': 'Live Runtime (нативный декод)',
    'localSetup.componentNemotron': 'Модель Nemotron',
  },
  de: { /* translate each key */ },
  // …es, fr, pt, ja, zh, ko, tr, it, pl, uk, id, vi…
};

export default feature;
```

In each of the 15 locale files add `import nemotronFeature from './nemotron-feature.js';` and spread `...nemotronFeature.<locale>,` next to the existing `...liveFeature.<locale>,` line.

`Sidebar.svelte`: in the Model field, when `m.engine === 'nemotron'` render the quant options instead of `m.model_values`:

```svelte
      {#if m.engine === 'nemotron'}
        <Dropdown
          id="model" value={m.live_streaming_model}
          options={nemotronModelOptions(liveStreaming.models)}
          disabled={modelLocked} ariaLabel={$t('sidebar.model')}
          on:change={(e) => setLiveStreamingModel(e.detail)}
        />
      {:else}
        …existing Dropdown…
      {/if}
```

In the live-methods row, hide the Chunked option and the separate streaming-model picker when `m.engine === 'nemotron'` (the Model selector above is the quant picker). Add a one-line hint under the Engine field when nemotron is selected: `$t('sidebar.nemotronEngineHint')` — add that key too (`en: 'Fast local engine — draft instantly, offline decode after Stop.'`, `ru: 'Быстрый локальный движок — мгновенный черновик, офлайн-декод после Stop.'`).

`TranscriptView.svelte`: the provenance card branches on `transcriptQuality` — render the `final.*` block (title/desc + existing Improve button) when quality is `final`, between the quick and improved variants; the post-Stop Ask card gains the `quick.runFinal` action calling `recorder.transcribe()` — verify which bridge method re-runs the last sources (`grep -n "transcribe_last\|transcribe(" frontend/src/lib/recorder.js`) and pass no special flag (the backend resolver already returns `nemotron_final` for `auto`; explicit runs go through `transcribe_last` with the engine override added in this task if missing).

- [ ] **Step 4: Run tests + build**

```bash
node --test --test-concurrency=1 frontend/tests/models.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/transcription.test.mjs
cd frontend && npm run build
```
Expected: PASS, zero build errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/i18n/locales/ frontend/src/lib/local-models.js frontend/src/components/Sidebar.svelte frontend/src/components/TranscriptView.svelte frontend/src/lib/recorder.js frontend/tests/models.test.mjs
git commit -m "feat: sidebar nemotron engine coupling and final provenance UI"
```

---

### Task 11: Improve dialog model picker

**Files:**
- Modify: `frontend/src/lib/local-models.js` (pure `improveOptions`), `frontend/src/components/ImproveTranscriptDialog.svelte`, `frontend/src/components/TranscriptView.svelte` (props wiring)
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- Consumes: `$modelsState.models` (whisper entries with `downloaded`), the has-groq-key flag (grep `has_groq_key` in `frontend/src/lib/` — it arrives via initial state into a store; use that store).
- Produces: `improveOptions(models, hasGroqKey) -> [{engine:'local', model:'small', label:'WhisperX · small'}, …, {engine:'groq', model:<settings>, label:'Groq'}]` (downloaded whisper only; groq only with key); dialog emits `onImprove({glossaryMode, templateName, withDiarization, engine, model})`; `TranscriptView` forwards engine/model in the `improve_transcript` bridge call.

- [ ] **Step 1: Failing test**

```js
test('improveOptions lists downloaded whisper and groq-with-key only', () => {
  const models = [
    { id: 'whisper-small', downloaded: true },
    { id: 'whisper-medium', downloaded: false },
  ];
  assert.deepEqual(improveOptions(models, false), [
    { engine: 'local', model: 'small', label: 'WhisperX · small' },
  ]);
  assert.equal(improveOptions(models, true).at(-1).engine, 'groq');
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement**

```js
export function improveOptions(models, hasGroqKey) {
  const options = (models || [])
    .filter((m) => m.id?.startsWith('whisper-') && m.downloaded)
    .map((m) => ({
      engine: 'local',
      model: m.id.replace('whisper-', ''),
      label: `WhisperX · ${m.id.replace('whisper-', '')}`,
    }));
  if (hasGroqKey) options.push({ engine: 'groq', model: null, label: 'Groq' });
  return options;
}
```

`ImproveTranscriptDialog.svelte`: add props `improveChoices = []`; a card row under the engine-card with one radio per choice (checked → `selectedEngine/selectedModel`); `submit()` includes `engine: selectedEngine, model: selectedModel`. Default selection: the choice matching the current backend engine/model when present, else the first. `TranscriptView.svelte` passes `improveChoices={improveOptions($modelsState.models, hasGroqKey)}` and extends its improve handler to call `api.improve_transcript(glossaryMode, templateName, withDiarization, engine, model)` (update `frontend/src/lib/recorder.js` improve wrapper signature accordingly).

- [ ] **Step 4: Run + build**

```bash
node --test --test-concurrency=1 frontend/tests/models.test.mjs
cd frontend && npm run build
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/local-models.js frontend/src/lib/recorder.js frontend/src/components/ImproveTranscriptDialog.svelte frontend/src/components/TranscriptView.svelte frontend/tests/models.test.mjs
git commit -m "feat: improve dialog picks the whisper or groq model"
```

---

### Task 12: First-run guide hardware branch

**Files:**
- Modify: `frontend/src/lib/guide.js` (pure helper), `frontend/src/components/FirstRunGuide.svelte` (detection line, card kind, reveal, nemotron consent)
- Test: `frontend/tests/guide.test.mjs`

**Interfaces:**
- Consumes: `$modelsState.nvidia_gpu` (backend field, verified present in `get_models_state`), bridge `set_engine`, `set_live_streaming_model`, `download_live_runtime`, `download_live_model`.
- Produces: `guideLocalCardKind(hasNvidia: boolean) -> 'whisper' | 'nemotron'` in `guide.js`; the guide shows the detection verdict line, the primary card by kind, and a reveal toggle for the other option; the nemotron consent performs engine switch + live downloads.

- [ ] **Step 1: Failing test**

```js
test('guideLocalCardKind follows detected hardware', () => {
  assert.equal(guideLocalCardKind(true), 'whisper');
  assert.equal(guideLocalCardKind(false), 'nemotron');
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement**

`guide.js`:

```js
export function guideLocalCardKind(hasNvidia) {
  // GPU machines keep the Whisper path; everyone else gets the light
  // Nemotron card that works on the processor.
  return hasNvidia ? 'whisper' : 'nemotron';
}
```

`FirstRunGuide.svelte`:
- `$: nvidia = Boolean($modelsState?.nvidia_gpu);` and `$: primaryCard = guideLocalCardKind(nvidia); $: revealedCard = primaryCard === 'whisper' ? 'nemotron' : 'whisper';`
- Above the two path cards render the verdict line: `$t(nvidia ? 'guide.detectedGpu' : 'guide.detectedCpu')` with a compact toggle button `$t('guide.showOtherLocal')` flipping a local `showAltLocal` flag that swaps the local card content to `revealedCard`.
- The nemotron card (copy keys below) mirrors the whisper card structure: click selects, the zone's «Скачать — {size}»-style button consents:

```js
  async function confirmNemotronDownload() {
    // Mirrors confirmLocalDownload: the consent button switches the engine
    // and lets the setup machinery own the downloads. When components are
    // missing, set_engine refuses with needs_local_setup and the shared
    // LocalSetupDialog installs them (persisting the engine on success) —
    // direct download calls here would be unreachable in the common fresh
    // case. When everything is already installed the switch succeeds and
    // only the quant selection remains.
    if (localBusy) return;
    localBusy = true;
    try {
      localError = null;
      const switched = await call('set_engine', 'nemotron');
      if (switched?.needs_local_setup) { openLocalSetup(switched.local_setup); return; }
      if (switched?.ok === false) { localError = switched.error || null; return; }
      const quant = 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M';
      settings.update((s) => ({ ...s, engine: 'nemotron', live_streaming_model: quant }));
      await call('set_live_streaming_model', quant);
      guideState.update((s) => ({ ...s, pathKind: 'local', pathReady: true }));
    } finally {
      localBusy = false;
    }
  }
```

Add guide i18n keys to `nemotron-feature.js` (all 15 blocks): `guide.detectedGpu` (en `'Detected: NVIDIA GPU'` / ru `'Определено: видеокарта NVIDIA'`), `guide.detectedCpu` (en `'Detected: processor, no NVIDIA'` / ru `'Определено: процессор без NVIDIA'`), `guide.showOtherLocal` (en `'Show the other local option'` / ru `'Показать другой локальный вариант'`), `guide.nemotronTitle` (en `'Nemotron 0.6B — works on processor'` / ru `'Nemotron 0.6B — работает на процессоре'`), `guide.nemotronDesc` (en `'Fast local drafts without a GPU: about 570 MB, no account, no key. Slower on processor.'` / ru `'Быстрые локальные черновики без видеокарты: около 570 МБ, без аккаунта и ключей. На процессоре медленнее.'`).

- [ ] **Step 4: Run + build**

```bash
node --test --test-concurrency=1 frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs
cd frontend && npm run build
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/guide.js frontend/src/components/FirstRunGuide.svelte frontend/src/lib/i18n/locales/nemotron-feature.js frontend/tests/guide.test.mjs
git commit -m "feat: first-run guide picks the local path by hardware"
```

---

### Task 13: Docs, version bump, full suites, single squash, one review gate

**Files:**
- Modify: `config.py:19` (`APP_VERSION`), `README.md`, `AGENTS.md`, `ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`

**Interfaces:**
- Consumes: everything above.
- Produces: one squashed `feat:` commit `0.1.0-alpha.162 → 0.1.0-alpha.163` containing all code + docs.

- [ ] **Step 1: Update docs** (content per the spec's "Versioning / docs" section):
  - `README.md`: "Current release: v0.1.0-alpha.163"; engines bullet gains Nemotron; live transcription section mentions the offline final; guide/get-started mentions the CPU path; test-count lines updated to the new totals.
  - `AGENTS.md`: extend the feature paragraph (one Nemotron-engine sentence cluster), update the test counts in "Tests" and "Repository map".
  - `ARCHITECTURE.md`: engine table gains the Nemotron row; the modes table notes Room fallback; the streaming paragraph notes the offline replay and livefix2 capability.
  - `FRONTEND.md`: bridge contract — `improve_transcript(..., engine, model)`, engine coupling notes, new i18n feature block, guide hardware branch.
  - `BACKEND.md`: settings engine key, `resolve_post_stop_action` engine param, live runtime version/capability, offline replay module, setup-plan branch.
- [ ] **Step 2: Bump version** — `config.APP_VERSION = "0.1.0-alpha.163"` and sync README/AGENTS lines.
- [ ] **Step 3: Full verification**

```bash
.venv/Scripts/python.exe -m pytest tests/ -v
node --test --test-concurrency=1 frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/models.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs
cd frontend && npm run build
```
Expected: all green, zero build errors. Fix anything red before proceeding.
- [ ] **Step 4: Squash to one commit** (house discipline: one clean feat commit per reviewed batch; base = the spec commit):

```bash
git reset --soft e078959
git add <every file from Tasks 1-12 + Task 13 docs/config>
git commit -m "feat: Nemotron transcription engine with offline final and hardware guide

Bump 0.1.0-alpha.162 → 0.1.0-alpha.163"
```

- [ ] **Step 5: One review-gate run**

```bash
tools/review.sh
```
Act on real findings (bugs/regressions) inline as fixes + `git commit --amend`; ignore style noise per AGENTS. Do not loop the gate.

---

## Self-review notes (kept for the executor)

- Spec coverage: engine key (T4), livefix2 (T1), passthrough (T2), replay (T3), final quality/deletion (T5), stop flow + room fallback (T6), imports (T7), improve picker (T8 backend, T11 frontend), setup plan (T9), sidebar/provenance/Ask (T10), guide (T12), docs/bump/gate (T13). Decision 10 (existing users untouched) is enforced by the resolver default `engine="local"` and the guard style in T6/T10.
- The `ReplayFakeClient`-based tests exercise plumbing, not recognizer quality — quality evidence lives in the spec's experiment table.
- If `tests/` filenames referenced by grep differ (e.g. web-api tests live in one file), adapt the target file, not the assertion intent.
