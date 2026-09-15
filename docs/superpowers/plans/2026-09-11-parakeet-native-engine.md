# Parakeet/GigaAM Native Offline Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a fourth local transcription engine (`native`) that runs Parakeet TDT 0.6B v3/v2, Parakeet 110M, and GigaAM-v3 e2e-RNNT offline models through the transcribe.cpp Live Runtime, final-only (no live drawer, automatic final after Stop).

**Architecture:** Extend `MeThemLiveRuntime` with three additive JSON-lines methods (`offline_begin`/`offline_feed`/`offline_run`) over upstream `transcribe_run`, advertise an `offline` capability, and pin the runtime to upstream 0.2.3 (`63a44d9`, includes the ggml scratch-memory release). A new `NativeOfflineEngine` plugs into the existing `transcribe/pipeline.py` engine factory, so Call/Online reuse channel identity and Room reuses the existing pyannote + timestamp-merge branch (the same shape as Groq + Room). Models live in the existing verified `live_model_manager` catalog with `streaming=False`.

**Tech Stack:** C++17 (transcribe.cpp wrapper), Python 3.12, Svelte 5, pytest, Node test runner.

**Spec:** `docs/superpowers/specs/2026-09-11-parakeet-native-engine-design.md`

## Global Constraints

- Version: `APP_VERSION` moves `0.1.0-alpha.196` → `0.1.0-alpha.197` in Task 1; at every task commit keep `README.md` "Current release" and the AGENTS.md version note in sync with that constant.
- Live Runtime version: `transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3`; upstream commit `63a44d9239d610b3908e8a66b384924cd4a77217`; protocol stays `1`; new capability `offline` (granted in both `hello` and the runtime manifest).
- Fallback rule: if the wrapper API audit in Task 1 finds broken drift between `856d7c1` and `63a44d9`, stop, report, and fall back to pinning `856d7c10a1a864b900e066b7c9801edf373f5148` with `livefix3` still adding only the offline methods.
- Every user-facing string lives in all 15 dictionaries under `frontend/src/lib/i18n/locales/`; new strings go into a shared `native-feature.js` block. No hardcoded UI text.
- Frontend changes require `cd frontend && npm run build` with zero errors before the task is done.
- Python tests: `.venv\Scripts\python.exe -m pytest tests/ -v`. Node tests use the command in `AGENTS.md`.
- Docs are updated in the same commit as the code they describe (AGENTS.md "Documentation currency").
- Commit style: conventional prefix, English, no AI/tool attribution. Run `tools/review.sh` on the staged diff before each commit; exit 2 is advisory.
- Never commit `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, `.env`.
- Model catalog constants (exact, do not "fix" by hand):

| id | display_name | family | quant | sha256 | bytes | languages | chunk |
|---|---|---|---|---|---|---|---|
| `parakeet-tdt-0.6b-v3-Q4_K_M` | `Parakeet TDT 0.6B v3` | parakeet | Q4_K_M | `b68557be1e3c40207fd7c4bd9d63f1d3316b963f15325bfb0cc16a8bb0ffd181` | 485425504 | 25 European (see Task 3) | 0 |
| `parakeet-tdt-0.6b-v3-Q5_K_M` | `Parakeet TDT 0.6B v3` | parakeet | Q5_K_M | `cc722e76adc1a629fc0b2535de879d99b8160d07ad4c0215e2ca7d7ea0ae4b8f` | 548946272 | 25 European | 0 |
| `parakeet-tdt-0.6b-v3-Q8_0` | `Parakeet TDT 0.6B v3` | parakeet | Q8_0 | `5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7` | 739508576 | 25 European | 0 |
| `parakeet-tdt-0.6b-v2-Q5_K_M` | `Parakeet TDT 0.6B v2` | parakeet | Q5_K_M | `dfa904520b95451599683613fea47766c378c5fdf5d8cddf48151226b6eaec85` | 539012608 | (`en`,) | 0 |
| `parakeet-tdt-0.6b-v2-Q8_0` | `Parakeet TDT 0.6B v2` | parakeet | Q8_0 | `f0d0e99cebb6d3b83f1f7069b82b5d3c2e39a54545b0da039cb4bafd9c4e5caa` | 729574912 | (`en`,) | 0 |
| `parakeet-tdt_ctc-110m-Q8_0` | `Parakeet 110M` | parakeet | Q8_0 | `7dd44c74a331d788a4e5f8b16913b3feb29ced22cf5613aad0e0f6cd30516296` | 135373280 | (`en`,) | 0 |
| `gigaam-v3-e2e-rnnt-Q8_0` | `GigaAM v3 e2e-RNNT` | gigaam | Q8_0 | `78d63b47723b7f8d78c6113a6ef983b5a86e2a86f6c273e1f5cb6967b1c4467a` | 273724832 | (`ru`,) | 20 |

All URLs follow `https://huggingface.co/<repo>/resolve/main/<filename>` with repos
`handy-computer/parakeet-tdt-0.6b-v3-gguf`, `handy-computer/parakeet-tdt-0.6b-v2-gguf`,
`handy-computer/parakeet-tdt_ctc-110m-gguf`, `handy-computer/gigaam-v3-e2e-rnnt-gguf`.

---

### Task 1: Live Runtime offline protocol methods + livefix3 pin

**Files:**
- Modify: `live-runtime/src/main.cpp`
- Modify: `live-runtime/CMakeLists.txt:10`
- Modify: `tools/build_live_runtime.ps1:12-53`
- Modify: `config.py:19,92`
- Modify: `tests/test_live_runtime_source.py`
- Modify: `README.md` (Current release), `AGENTS.md` (version note)

**Interfaces:**
- Consumes: nothing new.
- Produces: sidecar methods `offline_begin {language}`, `offline_feed {pcm16}`, `offline_run {}`; `hello` capability `"offline"`; `config.LIVE_RUNTIME_VERSION == "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3"`; manifest capability `offline`.

- [ ] **Step 1: Audit the wrapper against the target upstream commit**

Fetch `include/transcribe.h`, `include/transcribe/parakeet.h`, and `src/transcribe.cpp` from `63a44d9239d610b3908e8a66b384924cd4a77217` and verify every symbol `live-runtime/src/main.cpp` uses still exists with the same shape: `transcribe_parakeet_stream_ext(_init)`, `TRANSCRIBE_EXT_SLOT_STREAM`, `TRANSCRIBE_EXT_KIND_PARAKEET_STREAM`, `transcribe_stream_params::commit_policy/stable_prefix_agreement_n/family`, `transcribe_stream_begin/feed/finalize/get_text`, `transcribe_model_load_file`, `transcribe_model_accepts_ext_kind`, `transcribe_session_init/free`, `transcribe_backend_available/request`, `transcribe_log_set`. If any are missing or changed, stop and report per the global fallback rule.

- [ ] **Step 2: Write the failing source test**

Replace `tests/test_live_runtime_source.py` with:

```python
from __future__ import annotations

from pathlib import Path

import config


ROOT = Path(__file__).resolve().parents[1]
TARGET_COMMIT = "63a44d9239d610b3908e8a66b384924cd4a77217"


def test_native_runtime_pins_upstream_and_implements_protocol():
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")

    assert TARGET_COMMIT in cmake
    assert "${transcribe_cpp_SOURCE_DIR}/include" in cmake
    for method in ("hello", "load_model", "begin", "feed", "finalize", "shutdown"):
        assert f'"{method}"' in source
    assert "transcribe_stream_get_text" in source
    assert "text.full_text" in source
    assert "kStableHypothesisCount" in source
    assert "transcribe_session_init" in source
    assert "kMaxLineBytes" in source


def test_build_script_runtime_version_matches_python_contract():
    script = (ROOT / "tools" / "build_live_runtime.ps1").read_text(encoding="utf-8")
    assert config.LIVE_RUNTIME_VERSION in script
    assert TARGET_COMMIT in script


def test_native_runtime_supports_offline_context_and_delayload():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")

    assert '"context_right"' in source
    assert "att_context_right" in source
    for value in ("0", "3", "6", "13"):
        assert f"== {value}" in source
    assert "/DELAYLOAD:vulkan-1.dll" in cmake
    assert "delayimp" in cmake


def test_native_runtime_exposes_offline_decode():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")

    for method in ("offline_begin", "offline_feed", "offline_run"):
        assert f'"{method}"' in source
    assert "transcribe_run(" in source
    assert "transcribe_full_text" in source
    assert "transcribe_n_segments" in source
    assert "transcribe_get_segment" in source
    assert '"offline"' in source  # hello capability
    assert "kMaxOfflineSamples" in source


def test_live_runtime_version_is_livefix3():
    assert config.LIVE_RUNTIME_VERSION == (
        "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3"
    )
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_runtime_source.py -v`
Expected: FAIL (`assert '63a44d...' in cmake`, missing `"offline_begin"`).

- [ ] **Step 4: Extend `live-runtime/src/main.cpp`**

Add near the other constants:

```cpp
// 4 hours of 16 kHz mono float PCM is the offline buffer ceiling.
constexpr std::size_t kMaxOfflineSamples = 16000ULL * 60ULL * 60ULL * 4ULL;
```

Add to the `hello` capability string:

```cpp
return "{\"protocol_version\":1,\"runtime\":\"MeThemLiveRuntime\",\"transcribe_version\":" +
       json_escape(transcribe_version()) +
       ",\"transcribe_commit\":" + json_escape(transcribe_version_commit()) +
       ",\"capabilities\":[\"streaming\",\"multi-session\",\"offline\",\"cpu\"" + vulkan + "]}";
```

Add to `dispatch()` after the `finalize` branch:

```cpp
if (method == "offline_begin") return offline_begin(params);
if (method == "offline_feed") return offline_feed(params);
if (method == "offline_run") return offline_run(params);
```

Add member state to `Runtime` and reset it in `unload()`:

```cpp
std::vector<float> offline_samples_;
std::string offline_language_;
bool offline_active_ = false;
```

```cpp
void unload() {
    sessions_.clear();
    stream_views_.clear();
    offline_samples_.clear();
    offline_language_.clear();
    offline_active_ = false;
    model_.reset();
}
```

Add the three methods to `Runtime`:

```cpp
std::string offline_begin(const Json & params) {
    if (!model_) throw std::runtime_error("model is not loaded");
    const Json & language = params.at("language");
    if (language.kind != Json::Kind::Null && language.kind != Json::Kind::String) {
        throw std::runtime_error("language must be a string");
    }
    offline_language_ = language.kind == Json::Kind::String ? language.string : "";
    offline_samples_.clear();
    offline_active_ = true;
    return "{}";
}

std::string offline_feed(const Json & params) {
    if (!offline_active_) throw std::runtime_error("offline session is not active");
    const std::vector<std::uint8_t> bytes = decode_base64(string_param(params, "pcm16"));
    if (bytes.empty() || bytes.size() % 2 != 0) throw std::runtime_error("invalid pcm16 payload");
    const std::size_t incoming = bytes.size() / 2;
    if (offline_samples_.size() + incoming > kMaxOfflineSamples) {
        throw std::runtime_error("offline buffer limit exceeded");
    }
    for (std::size_t index = 0; index < incoming; ++index) {
        const std::uint16_t packed = static_cast<std::uint16_t>(bytes[index * 2]) |
            (static_cast<std::uint16_t>(bytes[index * 2 + 1]) << 8);
        const std::int32_t pcm = packed >= 0x8000u
            ? static_cast<std::int32_t>(packed) - 0x10000
            : static_cast<std::int32_t>(packed);
        offline_samples_.push_back(static_cast<float>(pcm) / 32768.0f);
    }
    return "{\"buffered_ms\":" + std::to_string(
        static_cast<std::int64_t>(offline_samples_.size()) * 1000 / 16000) + "}";
}

std::string offline_run(const Json &) {
    if (!offline_active_) throw std::runtime_error("offline session is not active");
    if (offline_samples_.empty()) throw std::runtime_error("no audio was fed");
    transcribe_session * raw = nullptr;
    const transcribe_status init = transcribe_session_init(model_.get(), nullptr, &raw);
    if (init != TRANSCRIBE_OK) {
        throw std::runtime_error(std::string("session init failed: ") + transcribe_status_string(init));
    }
    SessionPtr session(raw);
    transcribe_run_params run_params;
    transcribe_run_params_init(&run_params);
    run_params.language = offline_language_.empty() ? nullptr : offline_language_.c_str();
    const transcribe_status status = transcribe_run(
        session.get(), offline_samples_.data(),
        static_cast<int>(offline_samples_.size()), &run_params
    );
    if (status != TRANSCRIBE_OK) {
        throw std::runtime_error(std::string("offline run failed: ") + transcribe_status_string(status));
    }
    const char * text = transcribe_full_text(session.get());
    const char * detected = transcribe_detected_language(session.get());
    const int count = transcribe_n_segments(session.get());
    std::string segments = "[";
    for (int index = 0; index < count; ++index) {
        transcribe_segment row;
        transcribe_segment_init(&row);
        if (transcribe_get_segment(session.get(), index, &row) != TRANSCRIBE_OK) continue;
        if (segments.size() > 1) segments += ",";
        segments += "{\"t0_ms\":" + std::to_string(row.t0_ms) +
                    ",\"t1_ms\":" + std::to_string(row.t1_ms) +
                    ",\"text\":" + json_escape(row.text != nullptr ? row.text : "") + "}";
    }
    segments += "]";
    offline_samples_.clear();
    offline_active_ = false;
    return "{\"text\":" + json_escape(text != nullptr ? text : "") +
           ",\"language\":" + json_escape(detected != nullptr ? detected : "") +
           ",\"segments\":" + segments + "}";
}
```

- [ ] **Step 5: Pin the build script and CMake**

`live-runtime/CMakeLists.txt:10`:

```cmake
set(TRANSCRIBE_CPP_COMMIT "63a44d9239d610b3908e8a66b384924cd4a77217")
```

`tools/build_live_runtime.ps1`:

```powershell
$runtimeVersion = "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3"
```

```powershell
capabilities = @("streaming", "multi-session", "offline", "cpu", "offline-context") + $(if ($Vulkan) { @("vulkan") } else { @() })
```

```powershell
transcribe_commit = "63a44d9239d610b3908e8a66b384924cd4a77217"
```

`config.py:92`:

```python
LIVE_RUNTIME_VERSION = "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3"
```

- [ ] **Step 6: Bump the app version and sync docs**

`config.py:19` → `APP_VERSION = "0.1.0-alpha.197"`. Update `README.md` "Current release" to the same string and the version note paragraph in `AGENTS.md` (the text must match the constant).

- [ ] **Step 7: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_runtime_source.py tests/test_live_runtime_manager.py -v`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add live-runtime/src/main.cpp live-runtime/CMakeLists.txt tools/build_live_runtime.ps1 config.py tests/test_live_runtime_source.py README.md AGENTS.md
tools/review.sh
git commit -m "feat: add offline decode to the native Live Runtime (livefix3)"
```

---

### Task 2: Python client offline API

**Files:**
- Modify: `live_runtime_client.py:148-224`
- Create: `tests/test_live_runtime_client_offline.py`

**Interfaces:**
- Consumes: Task 1 methods/capability.
- Produces: `LiveRuntimeClient.supports_offline() -> bool`, `offline_begin(language: str = "") -> dict`, `offline_feed(pcm16: np.ndarray) -> dict`, `offline_run(*, duration_seconds: float) -> dict`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_live_runtime_client_offline.py`:

```python
from __future__ import annotations

import base64

import numpy as np

from live_runtime_client import LiveRuntimeClient


def test_supports_offline_reads_hello_capabilities_once(monkeypatch):
    client = LiveRuntimeClient()
    requested = []

    def fake_request(method, params, timeout=30.0):
        requested.append((method, params, timeout))
        return {"protocol_version": 1, "capabilities": ["streaming", "offline"]}

    monkeypatch.setattr(client, "_request", fake_request)
    assert client.supports_offline() is True
    assert client.supports_offline() is True
    assert [method for method, _, _ in requested] == ["hello"]


def test_offline_begin_sends_language(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured.update({"method": method, "params": params})
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.offline_begin("ru")
    assert captured == {"method": "offline_begin", "params": {"language": "ru"}}


def test_offline_feed_encodes_little_endian_pcm16(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured.update(params)
        return {"buffered_ms": 1}

    monkeypatch.setattr(client, "_request", fake_request)
    result = client.offline_feed(np.array([1, -2, 32767], dtype=np.int16))
    raw = base64.b64decode(captured["pcm16"])
    assert np.frombuffer(raw, dtype="<i2").tolist() == [1, -2, 32767]
    assert result == {"buffered_ms": 1}


def test_offline_run_timeout_scales_with_duration(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured["timeout"] = timeout
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.offline_run(duration_seconds=3600.0)
    assert captured["timeout"] >= 3600.0 * 2.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_runtime_client_offline.py -v`
Expected: FAIL with `AttributeError: 'LiveRuntimeClient' object has no attribute 'supports_offline'`.

- [ ] **Step 3: Implement the client methods**

In `LiveRuntimeClient.__init__` add:

```python
self._hello_result: dict | None = None
```

Replace `hello()` with a cached version and add the offline methods after `finalize()`:

```python
def hello(self) -> dict:
    if self._hello_result is None:
        result = self._request("hello", {})
        if result.get("protocol_version") != 1:
            self.close(force=True)
            raise LiveRuntimeWorkerError("live runtime protocol mismatch")
        self._hello_result = result
    return self._hello_result

def supports_offline(self) -> bool:
    return "offline" in self.hello().get("capabilities", [])

def offline_begin(self, language: str = "") -> dict:
    return self._request("offline_begin", {"language": language or ""})

def offline_feed(self, pcm16: np.ndarray) -> dict:
    samples = np.asarray(pcm16, dtype="<i2").reshape(-1)
    encoded = base64.b64encode(samples.tobytes()).decode("ascii")
    return self._request("offline_feed", {"pcm16": encoded})

def offline_run(self, *, duration_seconds: float) -> dict:
    timeout = max(RESPONSE_TIMEOUT_SECONDS, float(duration_seconds) * 2.0 + 30.0)
    return self._request("offline_run", {}, timeout=timeout)
```

In `close()` set `self._hello_result = None` next to `self._process = None`.

- [ ] **Step 4: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_runtime_client_offline.py tests/test_live_runtime_client.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add live_runtime_client.py tests/test_live_runtime_client_offline.py
tools/review.sh
git commit -m "feat: expose native Live Runtime offline decode in the Python client"
```

---

### Task 3: Offline catalog entries and manager helpers

**Files:**
- Modify: `live_model_manager.py:28-100,103-169`
- Modify: `gui/web_api.py:296-301` (keep the Nemotron model list scoped to streaming entries)
- Modify: `tests/test_live_model_manager.py`, `tests/test_web_api_settings.py`

**Interfaces:**
- Consumes: `live_model_manager.LiveModelInfo`.
- Produces: `LiveModelInfo.display_name: str`, `LiveModelInfo.chunk_seconds: int` (both defaulted), `DEFAULT_NATIVE_MODEL`, `native_model_ids() -> list[str]`, `find_native_model(model_id)`, `is_downloaded(model_id, directory=LIVE_MODELS_DIR) -> bool`; `_model_values("nemotron")` now returns only `streaming=True` ids so the new offline entries cannot leak into the Nemotron picker.

- [ ] **Step 1: Write the failing tests**

In `tests/test_live_model_manager.py`, update `test_catalog_has_pinned_q4_q5_q8_entries` to scope the quant set to streaming entries, and append:

```python
def test_catalog_has_pinned_q4_q5_q8_entries():
    streaming = {item.quant for item in live_model_manager.LIVE_MODEL_CATALOG if item.streaming}
    assert streaming == {"Q4_K_M", "Q5_K_M", "Q8_0"}
    assert all(len(item.sha256) == 64 for item in live_model_manager.LIVE_MODEL_CATALOG)
    assert all(item.download_bytes > 100_000_000 for item in live_model_manager.LIVE_MODEL_CATALOG)


def test_native_catalog_entries_are_offline_with_pinned_hashes():
    native = [item for item in live_model_manager.LIVE_MODEL_CATALOG if not item.streaming]
    ids = {item.id for item in native}
    assert "parakeet-tdt-0.6b-v3-Q5_K_M" in ids
    assert "parakeet-tdt-0.6b-v3-Q4_K_M" in ids
    assert "parakeet-tdt-0.6b-v3-Q8_0" in ids
    assert "parakeet-tdt-0.6b-v2-Q5_K_M" in ids
    assert "parakeet-tdt-0.6b-v2-Q8_0" in ids
    assert "parakeet-tdt_ctc-110m-Q8_0" in ids
    assert "gigaam-v3-e2e-rnnt-Q8_0" in ids
    for item in native:
        assert len(item.sha256) == 64
        assert item.download_bytes > 100_000_000
        assert item.display_name
        assert item.chunk_seconds >= 0
    v3 = live_model_manager.find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    assert v3.family == "parakeet"
    assert len(v3.languages) == 25
    gigaam = live_model_manager.find_live_model("gigaam-v3-e2e-rnnt-Q8_0")
    assert gigaam.family == "gigaam"
    assert gigaam.languages == ("ru",)
    assert gigaam.chunk_seconds == 20


def test_native_model_helpers():
    ids = live_model_manager.native_model_ids()
    assert live_model_manager.DEFAULT_NATIVE_MODEL in ids
    assert all(
        live_model_manager.find_live_model(model_id).streaming is False
        for model_id in ids
    )
    assert live_model_manager.find_native_model(
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    ) is None
```

Append to `tests/test_web_api_settings.py`:

```python
def test_nemotron_model_values_exclude_offline_entries():
    from config import LIVE_STREAMING_MODELS
    from gui.web_api import _model_values

    assert set(_model_values("nemotron")) == set(LIVE_STREAMING_MODELS)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_model_manager.py tests/test_web_api_settings.py -k "native or nemotron_model_values or catalog" -v`
Expected: FAIL (`native_model_ids` missing, v3 entry missing).

- [ ] **Step 3: Extend the dataclass and add catalog entries**

In `live_model_manager.py`, add to `LiveModelInfo`:

```python
    display_name: str = ""
    chunk_seconds: int = 0
```

After the nemotron catalog tuple entries, append:

```python
_NATIVE_BASE_URLS = {
    "parakeet-v3": "https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v3-gguf/resolve/main/",
    "parakeet-v2": "https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v2-gguf/resolve/main/",
    "parakeet-110m": "https://huggingface.co/handy-computer/parakeet-tdt_ctc-110m-gguf/resolve/main/",
    "gigaam": "https://huggingface.co/handy-computer/gigaam-v3-e2e-rnnt-gguf/resolve/main/",
}
_PARAKEET_V3_LANGUAGES = (
    "bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hu",
    "it", "lv", "lt", "mt", "pl", "pt", "ro", "ru", "sk", "sl", "es", "sv",
    "uk",
)

LIVE_MODEL_CATALOG: tuple[LiveModelInfo, ...] = (
    # ... existing three Nemotron entries stay unchanged ...
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q4_K_M",
        family="parakeet",
        quant="Q4_K_M",
        filename="parakeet-tdt-0.6b-v3-Q4_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q4_K_M.gguf",
        sha256="b68557be1e3c40207fd7c4bd9d63f1d3316b963f15325bfb0cc16a8bb0ffd181",
        download_bytes=485_425_504,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=3,
        accuracy=1,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q5_K_M",
        family="parakeet",
        quant="Q5_K_M",
        filename="parakeet-tdt-0.6b-v3-Q5_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q5_K_M.gguf",
        sha256="cc722e76adc1a629fc0b2535de879d99b8160d07ad4c0215e2ca7d7ea0ae4b8f",
        download_bytes=548_946_272,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=2,
        accuracy=2,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v3-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt-0.6b-v3-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v3"] + "parakeet-tdt-0.6b-v3-Q8_0.gguf",
        sha256="5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7",
        download_bytes=739_508_576,
        languages=_PARAKEET_V3_LANGUAGES,
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=1,
        accuracy=3,
        display_name="Parakeet TDT 0.6B v3",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v2-Q5_K_M",
        family="parakeet",
        quant="Q5_K_M",
        filename="parakeet-tdt-0.6b-v2-Q5_K_M.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v2"] + "parakeet-tdt-0.6b-v2-Q5_K_M.gguf",
        sha256="dfa904520b95451599683613fea47766c378c5fdf5d8cddf48151226b6eaec85",
        download_bytes=539_012_608,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=2,
        accuracy=2,
        display_name="Parakeet TDT 0.6B v2",
    ),
    LiveModelInfo(
        id="parakeet-tdt-0.6b-v2-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt-0.6b-v2-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-v2"] + "parakeet-tdt-0.6b-v2-Q8_0.gguf",
        sha256="f0d0e99cebb6d3b83f1f7069b82b5d3c2e39a54545b0da039cb4bafd9c4e5caa",
        download_bytes=729_574_912,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=1,
        accuracy=3,
        display_name="Parakeet TDT 0.6B v2",
    ),
    LiveModelInfo(
        id="parakeet-tdt_ctc-110m-Q8_0",
        family="parakeet",
        quant="Q8_0",
        filename="parakeet-tdt_ctc-110m-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["parakeet-110m"] + "parakeet-tdt_ctc-110m-Q8_0.gguf",
        sha256="7dd44c74a331d788a4e5f8b16913b3feb29ced22cf5613aad0e0f6cd30516296",
        download_bytes=135_373_280,
        languages=("en",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="CC-BY-4.0",
        speed=3,
        accuracy=1,
        display_name="Parakeet 110M",
    ),
    LiveModelInfo(
        id="gigaam-v3-e2e-rnnt-Q8_0",
        family="gigaam",
        quant="Q8_0",
        filename="gigaam-v3-e2e-rnnt-Q8_0.gguf",
        url=_NATIVE_BASE_URLS["gigaam"] + "gigaam-v3-e2e-rnnt-Q8_0.gguf",
        sha256="78d63b47723b7f8d78c6113a6ef983b5a86e2a86f6c273e1f5cb6967b1c4467a",
        download_bytes=273_724_832,
        languages=("ru",),
        streaming=False,
        timestamps="word",
        runtime_protocol=1,
        license="MIT",
        speed=3,
        accuracy=2,
        display_name="GigaAM v3 e2e-RNNT",
        chunk_seconds=20,
    ),
)

DEFAULT_NATIVE_MODEL = "parakeet-tdt-0.6b-v3-Q5_K_M"


def native_model_ids() -> list[str]:
    return [item.id for item in LIVE_MODEL_CATALOG if not item.streaming]


def find_native_model(model_id: str) -> LiveModelInfo | None:
    info = find_live_model(model_id)
    return info if info is not None and not info.streaming else None


def is_downloaded(model_id: str, directory: Path = LIVE_MODELS_DIR) -> bool:
    info = find_live_model(model_id)
    return info is not None and _marker_valid(info, directory)
```

In `gui/web_api.py`, scope the Nemotron list to streaming entries so the new offline entries cannot appear as quants:

```python
def _model_values(engine_key: str) -> list[str]:
    if engine_key == "nemotron":
        import live_model_manager

        return [
            item.id for item in live_model_manager.LIVE_MODEL_CATALOG if item.streaming
        ]
    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)
```

- [ ] **Step 4: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_live_model_manager.py tests/test_web_api_settings.py tests/test_live_runtime_manager.py -v`
Expected: PASS. If another test in `test_live_model_manager.py` assumes exactly three catalog entries, scope it to `streaming=True` entries the same way.

- [ ] **Step 5: Commit**

```bash
git add live_model_manager.py gui/web_api.py tests/test_live_model_manager.py tests/test_web_api_settings.py
tools/review.sh
git commit -m "feat: add Parakeet/GigaAM offline entries to the verified model catalog"
```

---

### Task 4: `NativeOfflineEngine`

**Files:**
- Create: `transcribe/native_engine.py`
- Create: `tests/test_native_engine.py`

**Interfaces:**
- Consumes: `live_runtime_client` offline methods (Task 2), catalog (Task 3), `transcribe.types.Segment`, `audio.io.load_audio_mono`.
- Produces: `NativeOfflineError`, `language_hint_for(model_id, requested) -> tuple[str, bool]`, `split_silence_spans(samples, max_seconds) -> list[tuple[int, int]]`, `NativeOfflineEngine(model_id, *, client=None)`, `NativeOfflineEngine.transcribe(path, params, progress=None, stage=None) -> list[Segment]`, attribute `model_id`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_native_engine.py`:

```python
from __future__ import annotations

import numpy as np
import pytest

from transcribe.native_engine import (
    NativeOfflineEngine,
    NativeOfflineError,
    language_hint_for,
    split_silence_spans,
)
from transcribe.params import TranscribeParams


class _FakeClient:
    def __init__(self, segments):
        self.segments = segments
        self.loaded = None
        self.language = None
        self.fed = []
        self.durations = []

    def load_model(self, path, backend="auto"):
        self.loaded = (path, backend)
        return {}

    def offline_begin(self, language=""):
        self.language = language
        return {}

    def offline_feed(self, pcm16):
        self.fed.append(np.asarray(pcm16))
        return {"buffered_ms": 0}

    def offline_run(self, *, duration_seconds):
        self.durations.append(duration_seconds)
        return {"text": "", "language": "", "segments": self.segments}


def test_language_hint_single_language_model_always_uses_its_language():
    hint, fell_back = language_hint_for("parakeet-tdt-0.6b-v2-Q8_0", "ru")
    assert hint == "en"
    assert fell_back is False


def test_language_hint_multilingual_uses_supported_request_and_reports_fallback():
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "ru") == ("ru", False)
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "ja") == ("", True)
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "") == ("", False)


def test_split_silence_spans_splits_long_speech():
    samples = np.ones(16000 * 50, dtype=np.float32) * 0.2
    spans = split_silence_spans(samples, max_seconds=20.0)
    assert len(spans) == 3
    assert spans[0][0] == 0
    assert spans[-1][1] == samples.size


def test_engine_converts_segments_and_uses_hint(tmp_path, monkeypatch):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    model_path = tmp_path / info.filename
    model_path.write_bytes(b"gguf")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model", lambda model_id: model_path
    )
    monkeypatch.setattr("transcribe.native_engine.load_audio_mono", lambda path: np.ones(16000, dtype=np.float32) * 0.1)
    client = _FakeClient([
        {"t0_ms": 100, "t1_ms": 900, "text": " привет "},
        {"t0_ms": 900, "t1_ms": 1200, "text": "  "},
        {"t0_ms": 1200, "t1_ms": 2000, "text": "мир"},
    ])
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="ru"))
    assert client.language == "ru"
    assert [(s.start, s.end, s.text) for s in segments] == [
        (0.1, 0.9, "привет"),
        (1.2, 2.0, "мир"),
    ]


def test_engine_unknown_model_raises():
    with pytest.raises(NativeOfflineError):
        NativeOfflineEngine("nope").transcribe("x.wav", TranscribeParams(language="ru"))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_native_engine.py -v`
Expected: FAIL with `ModuleNotFoundError: transcribe.native_engine`.

- [ ] **Step 3: Implement the engine**

Create `transcribe/native_engine.py`:

```python
"""Offline native-engine ASR through the transcribe.cpp Live Runtime.

The engine is final-only: it accumulates decoded 16 kHz PCM in the sidecar
and runs one ``transcribe_run`` per span. Single-language models always get
their own language; the multilingual Parakeet v3 gets the app's language when
supported and no hint otherwise. GigaAM is split at silence because it is
trained for utterances up to ~25 s.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

import numpy as np

from audio.io import load_audio_mono
from live_model_manager import LiveModelError, find_live_model, validate_model
from transcribe.params import TranscribeParams
from transcribe.types import Segment

_SAMPLE_RATE = 16_000
_FEED_SECONDS = 20.0
_SILENCE_WINDOW_SECONDS = 1.0
_SILENCE_FLOOR = 10.0 ** (-50.0 / 20.0)
_MIN_SPAN_SECONDS = 0.5


class NativeOfflineError(RuntimeError):
    pass


def language_hint_for(model_id: str, requested: Optional[str]) -> tuple[str, bool]:
    """Return ``(hint, fell_back)`` for a native model.

    A single-language model always uses its language. A multilingual model
    uses ``requested`` when supported; an explicit unsupported request falls
    back to no hint and reports it so the caller can warn.
    """
    info = find_live_model(model_id)
    if info is None:
        raise NativeOfflineError(f"unknown native model: {model_id}")
    languages = tuple(code for code in info.languages if code != "auto")
    if len(languages) == 1:
        return languages[0], False
    if requested and requested in languages:
        return requested, False
    if requested:
        return "", True
    return "", False


def split_silence_spans(samples: np.ndarray, max_seconds: float) -> list[tuple[int, int]]:
    """Split audio into speech runs no longer than ``max_seconds``.

    Silence-delimited runs are kept whole, so the split never cuts through a
    pause; a single run longer than the cap is hard-split.
    """
    window = max(1, int(_SAMPLE_RATE * _SILENCE_WINDOW_SECONDS))
    max_samples = max(1, int(_SAMPLE_RATE * max_seconds))
    runs: list[tuple[int, int]] = []
    start: int | None = None
    count = samples.size // window
    for index in range(count):
        frame = np.asarray(samples[index * window:(index + 1) * window], dtype=np.float32)
        loud = float(np.sqrt(np.mean(np.square(frame)))) > _SILENCE_FLOOR
        if loud and start is None:
            start = index * window
        if not loud and start is not None:
            end = index * window
            if end - start >= int(_SAMPLE_RATE * _MIN_SPAN_SECONDS):
                runs.append((start, end))
            start = None
    if start is not None:
        end = count * window
        if end - start >= int(_SAMPLE_RATE * _MIN_SPAN_SECONDS):
            runs.append((start, end))
    if not runs:
        return []
    spans: list[tuple[int, int]] = []
    for run_start, run_end in runs:
        for offset in range(run_start, run_end, max_samples):
            spans.append((offset, min(run_end, offset + max_samples)))
    return spans


class NativeOfflineEngine:
    """Engine-compatible wrapper over the Live Runtime offline protocol."""

    def __init__(self, model_id: str, *, client: object | None = None) -> None:
        self.model_id = model_id
        self._client = client

    def _runtime_client(self):
        if self._client is not None:
            return self._client
        from live_runtime_client import get_live_runtime_client

        return get_live_runtime_client()

    def transcribe(
        self,
        audio_path: Path,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        info = find_live_model(self.model_id)
        if info is None:
            raise NativeOfflineError(f"unknown native model: {self.model_id}")
        try:
            model_path = validate_model(self.model_id)
        except LiveModelError as exc:
            raise NativeOfflineError(f"native model unavailable: {exc.code}") from exc

        requested = params.language_for("native") if params is not None else None
        hint, _fell_back = language_hint_for(self.model_id, requested)
        samples = load_audio_mono(Path(audio_path))
        if samples is None or samples.size == 0:
            return []

        client = self._runtime_client()
        client.load_model(model_path, backend="auto")
        if stage is not None:
            stage("transcribing")

        spans = (
            split_silence_spans(samples, max_seconds=float(info.chunk_seconds))
            if info.chunk_seconds
            else [(0, int(samples.size))]
        )
        if not spans:
            return []

        total = int(samples.size)
        segments: list[Segment] = []
        feed_samples = int(_FEED_SECONDS * _SAMPLE_RATE)
        for span_start, span_end in spans:
            chunk = np.asarray(samples[span_start:span_end], dtype=np.float32)
            client.offline_begin(hint)
            for offset in range(0, chunk.size, feed_samples):
                piece = chunk[offset:offset + feed_samples]
                pcm16 = np.clip(
                    np.rint(piece * 32767.0), -32768, 32767
                ).astype(np.int16)
                client.offline_feed(pcm16)
            result = client.offline_run(
                duration_seconds=chunk.size / _SAMPLE_RATE
            )
            offset_seconds = span_start / _SAMPLE_RATE
            for row in result.get("segments", []):
                text = str(row.get("text") or "").strip()
                if not text:
                    continue
                start = offset_seconds + float(row.get("t0_ms", 0)) / 1000.0
                end = offset_seconds + float(row.get("t1_ms", 0)) / 1000.0
                segments.append(
                    Segment(start=start, end=max(end, start), text=text)
                )
            if progress is not None:
                progress(min(span_end, total), total)

        segments.sort(key=lambda item: item.start)
        return segments
```

- [ ] **Step 4: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_native_engine.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transcribe/native_engine.py tests/test_native_engine.py
tools/review.sh
git commit -m "feat: add the final-only NativeOfflineEngine"
```

---

### Task 5: Pipeline and fallback integration

**Files:**
- Modify: `transcribe/pipeline.py:436-453`
- Modify: `transcribe/fallback.py:39-43`
- Modify: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `NativeOfflineEngine` (Task 4), `live_model_manager.DEFAULT_NATIVE_MODEL` (Task 3).
- Produces: `_create_engine("native", model_id)` returns a `NativeOfflineEngine`; `probe_cloud("native").ok is True`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_pipeline.py`:

```python
def test_create_engine_native_returns_native_offline_engine():
    from transcribe.native_engine import NativeOfflineEngine
    from transcribe.pipeline import _create_engine

    engine = _create_engine("native", "parakeet-tdt-0.6b-v2-Q8_0")
    assert isinstance(engine, NativeOfflineEngine)
    assert engine.model_id == "parakeet-tdt-0.6b-v2-Q8_0"


def test_create_engine_native_defaults_to_the_catalog_default():
    from live_model_manager import DEFAULT_NATIVE_MODEL
    from transcribe.pipeline import _create_engine

    engine = _create_engine("native")
    assert engine.model_id == DEFAULT_NATIVE_MODEL


def test_probe_cloud_accepts_native_engine():
    from transcribe.fallback import probe_cloud

    assert probe_cloud("native").ok is True
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_pipeline.py -k "native" -v`
Expected: FAIL (`ValueError: Неизвестный движок: 'native'`, `probe_cloud` returns False).

- [ ] **Step 3: Implement the factory and probe changes**

`transcribe/pipeline.py`:

```python
    elif engine_key == "groq":
        from transcribe.groq_engine import GroqEngine
        engine = GroqEngine(model=engine_model) if engine_model else GroqEngine()
    elif engine_key == "native":
        from live_model_manager import DEFAULT_NATIVE_MODEL
        from transcribe.native_engine import NativeOfflineEngine

        engine = NativeOfflineEngine(engine_model or DEFAULT_NATIVE_MODEL)
    else:
        raise ValueError(f"Неизвестный движок: {engine_key!r}")
```

`transcribe/fallback.py`:

```python
    if engine_key in ("local", "native"):
        return CloudProbe(True, "локальный движок")
```

- [ ] **Step 4: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_pipeline.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transcribe/pipeline.py transcribe/fallback.py tests/test_pipeline.py
tools/review.sh
git commit -m "feat: route the native engine through the transcription pipeline"
```

---

### Task 6: Config and settings coupling

**Files:**
- Modify: `config.py:92,198-211,286-295`
- Modify: `settings.py:17-36,146-150,206-215,389-412`
- Modify: `gui/web_api.py` (`get_initial_state` only)
- Modify: `tests/test_settings.py`, `tests/test_web_api_misc.py`

**Interfaces:**
- Consumes: `live_model_manager` helpers (Task 3).
- Produces: `ENGINES` includes `native`; `LOCAL_ENGINE_KEYS == ("local", "nemotron", "native")`; `resolve_post_stop_action("auto", _, "native") == "native_final"`; `Settings.native_model: str`; load normalization for `native`; `native_model` present in `get_initial_state()` and in the persisted-preference guard test.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_settings.py`:

```python
def test_resolve_post_stop_action_native_runs_the_final():
    from config import resolve_post_stop_action

    assert resolve_post_stop_action("auto", "chunked", "native") == "native_final"
    assert resolve_post_stop_action("auto", "streaming", "native") == "native_final"
    assert resolve_post_stop_action("ask", "chunked", "native") == "ask"


def test_load_forces_native_engine_offline(tmp_path, monkeypatch):
    import json

    import settings as settings_module
    from live_model_manager import DEFAULT_NATIVE_MODEL

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "engine": "native",
        "live_transcription": True,
        "live_transcription_method": "streaming",
        "local_engine": "local",
    }), encoding="utf-8")
    loaded = settings_module.load(path)
    assert loaded.engine == "native"
    assert loaded.live_transcription is False
    assert loaded.live_transcription_method == "chunked"
    assert loaded.local_engine == "native"
    assert loaded.native_model == DEFAULT_NATIVE_MODEL


def test_load_replaces_unknown_native_model(tmp_path):
    import json

    import settings as settings_module
    from live_model_manager import DEFAULT_NATIVE_MODEL

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"native_model": "bogus"}), encoding="utf-8")
    assert settings_module.load(path).native_model == DEFAULT_NATIVE_MODEL
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -k "native" -v`
Expected: FAIL (`native_final` != `ask`, `Settings` has no `native_model`).

- [ ] **Step 3: Implement config and settings changes**

`config.py`:

```python
ENGINES = (
    ChoiceMeta("local", "Локально (WhisperX)"),
    ChoiceMeta("groq", "Groq API"),
    ChoiceMeta("nemotron", "Nemotron (локально)"),
    ChoiceMeta("native", "Parakeet/GigaAM (офлайн-финал)"),
)
LOCAL_ENGINE_KEYS = ("local", "nemotron", "native")
```

```python
    if action != "auto":
        return action
    if engine == "nemotron":
        return "nemotron_final"
    if engine == "native":
        return "native_final"
    return "keep_quick" if live_method == "streaming" else "ask"
```

`settings.py` — add the field next to `live_streaming_model`:

```python
    # Selected offline native model (Parakeet/GigaAM catalog id).
    native_model: str = DEFAULT_NATIVE_MODEL
```

with the import:

```python
from live_model_manager import DEFAULT_NATIVE_MODEL, find_live_model
```

In `validate()`, next to the streaming-model check:

```python
        native = find_live_model(self.native_model)
        if native is None or native.streaming:
            problems.append(f"Неизвестная офлайн-модель: {self.native_model!r}")
```

In `load()`, after the `live_streaming_model` normalization:

```python
    native = find_live_model(merged.get("native_model", ""))
    if native is None or native.streaming:
        merged["native_model"] = DEFAULT_NATIVE_MODEL
```

In the coupling block:

```python
    if merged.get("engine") == "nemotron":
        merged["live_transcription"] = True
        merged["live_transcription_method"] = "streaming"
        merged["local_engine"] = "nemotron"
    elif merged.get("engine") == "native":
        merged["live_transcription"] = False
        merged["live_transcription_method"] = "chunked"
        merged["local_engine"] = "native"
    else:
        if merged.get("engine") == "local":
            merged["local_engine"] = "local"
        if merged.get("live_transcription_method") == "streaming":
            merged["live_transcription_method"] = "chunked"
```

- [ ] **Step 4: Add `native_model` to initial state and its guard**

In `get_initial_state()`, add `native_model` next to `live_streaming_model`; extend the persisted-preference guard list in `tests/test_web_api_misc.py` the same way it lists `live_streaming_model`. Adding a `Settings` field without this would fail the guard that asserts every persisted preference appears in initial state.

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py tests/test_web_api_misc.py -v`
Expected: PASS.

- [ ] **Step 6: Update docs and commit**

Update the engine lists in `BACKEND.md` (Settings section) and `ARCHITECTURE.md` ("Engines and model responsibility" table gains the `native` row; "Three modes" references remain valid).

```bash
git add config.py settings.py gui/web_api.py tests/test_settings.py tests/test_web_api_misc.py BACKEND.md ARCHITECTURE.md
tools/review.sh
git commit -m "feat: register the native offline engine in config and settings"
```

---

### Task 7: WebApi lifecycle (selection, readiness, setup, post-Stop, Improve)

**Files:**
- Modify: `gui/web_api.py:296-301 (native branch),1075-1225,1329-...,2005-2048,2425-2530,3080-3173,4504-4647,6684-6706,3729-3734,3794-3830`
- Modify: `live_runtime_manager.py` (add `supports_offline`)
- Modify: `tests/test_web_api_settings.py`, `tests/test_web_api_import.py`

**Interfaces:**
- Consumes: Tasks 3, 4, 5, 6.
- Produces: `native` handled in `_model_values`, `_current_model_for`, `set_engine`, `_activate_engine_selection`, `set_live_transcription`, `set_live_transcription_method`, `_check_required_models_ready`, `get_local_setup_plan`, the setup worker, Stop flow, provenance, `improve_transcript`; `live_runtime_manager.supports_offline()`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_web_api_settings.py`:

```python
def test_activate_engine_selection_native_forces_live_off(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"

    payload = api._activate_engine_selection("native")

    assert api.settings.engine == "native"
    assert api.settings.local_engine == "native"
    assert api.settings.live_transcription is False
    assert api.settings.live_transcription_method == "chunked"
    assert payload == {
        "live_transcription": False,
        "live_transcription_method": "chunked",
    }


def test_set_live_transcription_is_a_noop_on_native(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "native"
    api.set_live_transcription(True)
    assert api.settings.live_transcription is False
```

Append to `tests/test_web_api_import.py`:

```python
def test_native_required_models_ready_requires_offline_runtime(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "call"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: False)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: True
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.liveStreamingNotReady"


def test_native_required_models_ready_reports_missing_model(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "call"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: False
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.liveStreamingNotReady"


def test_native_room_requires_pyannote_but_not_whisper(monkeypatch):
    api = _import_api(monkeypatch, Path("tmp-does-not-matter"))
    api.settings.engine = "native"
    api.settings.mode = "room"
    api.settings.native_model = "parakeet-tdt-0.6b-v2-Q8_0"
    api._room_blocked_by_device = lambda: False
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.validate_runtime", lambda: True)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        "live_model_manager.is_downloaded", lambda model_id, *a, **k: True
    )
    monkeypatch.setattr(
        "model_manager.is_pyannote_downloaded", lambda cache: False
    )
    error = api._check_required_models_ready()
    assert error is not None and error["key"] == "error.localModelNotDownloaded"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_settings.py tests/test_web_api_import.py -k "native" -v`
Expected: FAIL (native branches missing).

- [ ] **Step 3: Implement `live_runtime_manager.supports_offline`**

Next to `supports_offline_context`:

```python
def supports_offline(directory: Path = LIVE_RUNTIME_DIR) -> bool:
    """Whether the installed runtime exposes the offline decode methods."""
    return "offline" in snapshot(directory).get("capabilities", [])
```

- [ ] **Step 4: Implement the WebApi branches**

`_model_values` — add the native branch (the streaming-only Nemotron filter landed in Task 3):

```python
    if engine_key == "native":
        from live_model_manager import native_model_ids

        return native_model_ids()
```

`_current_model_for`:

```python
    def _current_model_for(self, engine_key: str) -> str:
        if engine_key == "groq":
            return self.settings.groq_model
        if engine_key == "nemotron":
            return self.settings.live_streaming_model
        if engine_key == "native":
            return self.settings.native_model
        return self.settings.whisper_model
```

`set_engine` model persistence:

```python
            elif key == "nemotron":
                self.settings.live_streaming_model = requested
            elif key == "native":
                self.settings.native_model = requested
```

and in the fallback-selection block:

```python
            elif key == "nemotron":
                self.settings.live_streaming_model = new_model
            elif key == "native":
                self.settings.native_model = new_model
```

`_activate_engine_selection`:

```python
        if engine == "nemotron":
            if not self.settings.live_transcription:
                self.settings.live_transcription = True
                payload["live_transcription"] = True
            if self.settings.live_transcription_method != "streaming":
                self.settings.live_transcription_method = "streaming"
                payload["live_transcription_method"] = "streaming"
        elif engine == "native":
            if self.settings.live_transcription:
                self.settings.live_transcription = False
                payload["live_transcription"] = False
            if self.settings.live_transcription_method != "chunked":
                self.settings.live_transcription_method = "chunked"
                payload["live_transcription_method"] = "chunked"
        elif self.settings.live_transcription_method == "streaming":
            self.settings.live_transcription_method = "chunked"
            payload["live_transcription_method"] = "chunked"
```

`set_live_transcription` (line ~3794) — change the early-return engine check to include `native`; `set_live_transcription_method` (line ~3815) — change the streaming refusal set to `("local", "groq", "native")`.

In the `_start_transcription` worker, before the pipeline branch, emit the language fallback warning for native (an explicit language the model does not support decodes without a hint instead of hard-failing):

```python
        if engine_key == "native":
            from transcribe.native_engine import language_hint_for

            requested = None if language == "auto" else language
            _hint, fell_back = language_hint_for(
                engine_model or self.settings.native_model, requested
            )
            if fell_back:
                put("warn", _msg("warn.nativeLanguageFallback"))
```

`_check_required_models_ready` — add before the pyannote block:

```python
        if engine_key == "native":
            if (
                with_diarization
                and mode_key in ("room", "online")
                and runtime_manager.use_external_runtime()
                and not runtime_manager.validate_runtime()
            ):
                return _msg("error.localRuntimeNotInstalled")
            from live_model_manager import is_downloaded
            from live_runtime_manager import supports_offline

            if not supports_offline() or not is_downloaded(self.settings.native_model):
                return _msg("error.liveStreamingNotReady")
            if (
                with_diarization
                and mode_key in ("room", "online")
                and not model_manager.is_pyannote_downloaded(MODELS_CACHE)
            ):
                info = model_manager.find_model("pyannote-3.1")
                name = info.name if info is not None else "pyannote 3.1"
                return _msg("error.localModelNotDownloaded", name=name)
            return None
```

Note: `native` has no GPU restriction on its own, but Room still needs pyannote; the existing `_room_blocked_by_device()` check at the top already covers the CPU-runtime Room refusal.

`get_local_setup_plan` — add a native branch before the torch section:

```python
        if engine_key == "native":
            import live_model_manager
            from live_runtime_manager import supports_offline

            setup = self.get_live_streaming_setup(validate=False)
            if not setup["runtime"].get("ready") or not supports_offline():
                component = {
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            if not live_model_manager.is_downloaded(self.settings.native_model):
                info = live_model_manager.find_live_model(self.settings.native_model)
                component = {
                    "id": self.settings.native_model,
                    "name_key": "localSetup.componentNativeModel",
                    "name": info.display_name if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
```

Then scope the Torch requirement for native: Call needs none (the sidecar decodes it), while Room/Online need it exactly like local/groq because pyannote still runs in the Local Runtime:

```python
        needs_torch_runtime = engine_key == "local" or mode_key in ("room", "online")
        if engine_key == "nemotron":
            needs_torch_runtime = mode_key == "room"
        if engine_key == "native":
            needs_torch_runtime = mode_key in ("room", "online")
```

The Whisper component stays scoped as-is (`engine_key == "local"` or nemotron Room), which is naturally false for native — native Room/Online use pyannote, not Whisper. The pyannote requirement block is unchanged too (it already covers Room/Online for every engine except nemotron, and native diarizes Online as well):

```python
        pyannote_modes = ("room",) if engine_key == "nemotron" else ("room", "online")
```

`supported`:

```python
        supported = external or engine_key in ("nemotron", "native")
```

`_run_nemotron_setup` is already plan- and engine-generic (it drives `get_local_setup_plan(engine, mode)` and routes each component), so no second worker is needed. Route native through it and let the offline model count as a live component:

```python
                is_live_component = (
                    component_id == "live-runtime"
                    or component_id == self.settings.live_streaming_model
                    or component_id == self.settings.native_model
                )
```

and in `download_local_setup` select it for both native engines, following the existing worker-selection idiom:

```python
                self._run_nemotron_setup
                if engine in ("nemotron", "native")
                else self._run_local_setup
```

Because the worker's completion path calls `_activate_engine_selection(engine)`, native setup persists the engine with its live-off coupling and rolls back on a settings save failure exactly like nemotron.

Stop flow (`_stop_recording` around line 4632) — add the native branch:

```python
                elif self.settings.engine == "native":
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                    )
```

Provenance (around line 6692):

```python
                quality = (
                    result_quality
                    or ("final" if engine_key in ("nemotron", "native") else "improved")
                )
                quality_method = (
                    "offline" if engine_key in ("nemotron", "native") else "final"
                )
```

and the Online combined-remote rule keeps only `nemotron`:

```python
                remote_speakers_combined = bool(
                    mode_key == "online"
                    and (engine_key == "nemotron" or not with_diarization)
                )
```

`improve_transcript` — extend the allowed override list:

```python
        if engine_override is not None and engine_override not in (
            "local",
            "groq",
            "nemotron",
            "native",
        ):
            return {"ok": False, "error": _msg("error.invalidImproveEngine")}
```

Nemotron keeps its diarization refusal; native does not. Mark native Improve provenance:

```python
            result_quality=(
                "improved" if effective_engine in ("nemotron", "native") else None
            ),
```

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_settings.py tests/test_web_api_import.py tests/test_web_api_misc.py tests/test_web_api_models.py -v`
Expected: PASS.

- [ ] **Step 6: Update docs and commit**

Update `BACKEND.md` (settings/bridge contract, setup plan, live runtime capability) and `FRONTEND.md` (initial state, `web_api` methods) in this commit.

```bash
git add gui/web_api.py live_runtime_manager.py tests/test_web_api_settings.py tests/test_web_api_import.py BACKEND.md FRONTEND.md
tools/review.sh
git commit -m "feat: wire the native engine into the WebApi lifecycle"
```

---

### Task 8: Frontend options, sidebar, i18n, node tests

**Files:**
- Modify: `frontend/src/lib/local-models.js`
- Modify: `frontend/src/lib/transcription.js`
- Modify: `frontend/src/components/Sidebar.svelte`
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Create: `frontend/src/lib/i18n/locales/native-feature.js`
- Modify: `frontend/src/lib/i18n/locales/*.js` (spread the block; mirror how `nemotron-feature.js` is imported)
- Modify: `frontend/tests/models.test.mjs`, `frontend/tests/transcription.test.mjs`, `frontend/tests/i18n.test.mjs`

**Interfaces:**
- Consumes: catalog snapshot entries with `streaming`, `display_name`, `quant`, `languages`, `download_bytes`; `settings.native_model`.
- Produces: `nativeModelOptions(models, download)`, extended `modelEngineFor`/`improveOptions`/`improveChoiceCapabilities`/`modelDownloadRelevant`/`modelCapabilityReadiness`; `effectivePostStopChoice`/`transcriptionModelLabel` native handling; all 15 locales carry `native.*` keys.

- [ ] **Step 1: Write the failing node tests**

In `frontend/tests/models.test.mjs` add:

```js
test('nativeModelOptions labels offline models and filters streaming ones', () => {
  const models = [
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', streaming: true, quant: 'Q4_K_M', languages: ['auto'] },
    { id: 'parakeet-tdt-0.6b-v3-Q5_K_M', streaming: false, display_name: 'Parakeet TDT 0.6B v3', quant: 'Q5_K_M', languages: ['en', 'ru'], download_bytes: 5 },
    { id: 'gigaam-v3-e2e-rnnt-Q8_0', streaming: false, display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0', languages: ['ru'], download_bytes: 6 },
  ];
  const options = nativeModelOptions(models);
  assert.deepEqual(options.map((o) => o.value), ['parakeet-tdt-0.6b-v3-Q5_K_M', 'gigaam-v3-e2e-rnnt-Q8_0']);
  assert.equal(options[0].label, 'Parakeet TDT 0.6B v3 · Q5');
  assert.equal(options[0].engine, 'native');
  assert.equal(options[1].badge, 'RU');
});

test('liveModelOptions ignores offline entries', () => {
  const models = [
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', streaming: true, quant: 'Q4_K_M' },
    { id: 'parakeet-tdt-0.6b-v2-Q8_0', streaming: false, display_name: 'Parakeet TDT 0.6B v2', quant: 'Q8_0' },
  ];
  assert.deepEqual(liveModelOptions(models).map((o) => o.value), ['nemotron-3.5-asr-streaming-0.6b-Q4_K_M']);
});

test('improveOptions includes downloaded native models and allows diarization', () => {
  const native = [{ id: 'gigaam-v3-e2e-rnnt-Q8_0', streaming: false, downloaded: true, display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0' }];
  const options = improveOptions([], native, false);
  const choice = options.find((o) => o.engine === 'native');
  assert.ok(choice);
  assert.deepEqual(improveChoiceCapabilities(choice), { glossary: false, diarization: true });
});
```

In `frontend/tests/transcription.test.mjs` add:

```js
test('effectivePostStopChoice hides the radio on native', () => {
  assert.equal(effectivePostStopChoice('auto', 'chunked', 'native'), '');
});

test('transcriptionModelLabel names native models', () => {
  assert.equal(
    transcriptionModelLabel({ engine: 'native', model_id: 'parakeet-tdt-0.6b-v3-Q5_K_M' }),
    'Parakeet TDT 0.6B v3 · Q5',
  );
  assert.equal(
    transcriptionModelLabel({ engine: 'native', model_id: 'gigaam-v3-e2e-rnnt-Q8_0' }),
    'GigaAM v3 e2e-RNNT · Q8',
  );
});
```

In `frontend/tests/i18n.test.mjs`, extend the key-parity assertions to include the new `native.*` keys (the existing test iterates locale keys; add the new keys to its expected list if it has one).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `node --test --test-concurrency=1 frontend/tests/models.test.mjs frontend/tests/transcription.test.mjs`
Expected: FAIL (`nativeModelOptions is not defined`).

- [ ] **Step 3: Implement `local-models.js` changes**

```js
export function nativeModelLabel(model) {
  const quant = String(model.quant || '').replace('_K_M', '').replace('_0', '');
  const name = model.display_name || model.id;
  return quant ? `${name} · ${quant}` : name;
}

export function nativeModelOptions(models, download = null) {
  return (models || [])
    .filter((model) => model.streaming === false)
    .map((model) => {
      const { downloading, percent } = downloadMeta(download, model.id, 'component');
      return {
        value: model.id,
        label: nativeModelLabel(model),
        engine: 'native',
        downloaded: Boolean(model.downloaded),
        downloading,
        percent,
        downloadBytes: model.download_bytes || 0,
        badge: singleLanguageBadge(model.languages),
      };
    });
}
```

`liveModelOptions` and `nemotronModelOptions` add `.filter((model) => model.streaming !== false)` before mapping.

`modelEngineFor` gains an optional native list (existing callers keep working):

```js
export function modelEngineFor(value, liveModels = [], groqValues = [], nativeModels = []) {
  if ((nativeModels || []).some((model) => model.id === value)) return 'native';
  if ((liveModels || []).some((model) => model.id === value)) return 'nemotron';
  if ((groqValues || []).includes(value)) return 'groq';
  return 'local';
}
```

`improveOptions` — the existing Nemotron loop must ignore offline entries (the shared catalog now mixes both), and a native loop is added:

```js
  for (const quant of quants) {
    if (quant.streaming === false || !quant.downloaded) continue;
    options.push({
      engine: 'nemotron',
      model: quant.id,
      label: `Nemotron 3.5 · ${String(quant.quant || '').replace('_K_M', '').replace('_0', '')}`,
    });
  }
  for (const model of quants) {
    if (model.streaming !== false || !model.downloaded) continue;
    options.push({
      engine: 'native',
      model: model.id,
      label: nativeModelLabel(model),
    });
  }
```

`improveChoiceCapabilities`:

```js
export function improveChoiceCapabilities(choice) {
  const nemotron = choice?.engine === 'nemotron';
  const native = choice?.engine === 'native';
  return { glossary: !nemotron && !native, diarization: !nemotron };
}
```

`selectTranscriptionModel` download branch:

```js
    const downloadCall = option.engine === 'nemotron' || option.engine === 'native'
      ? call('download_live_model', option.value)
      : call('download_model', `${WHISPER_ID_PREFIX}${option.value}`);
```

`modelDownloadRelevant` before the whisper branch:

```js
  if (id.startsWith('parakeet-') || id.startsWith('gigaam-')) return engine === 'native';
```

`modelCapabilityReadiness.recognition`:

```js
  const nativeReady = (live.models || []).some(
    (model) => model.streaming === false
      && model.id === flowSettings?.native_model
      && model.downloaded,
  );
```

```js
    recognition: flowSettings?.engine === 'groq'
      ? Boolean(credentials.groq)
      : flowSettings?.engine === 'native'
        ? nativeReady
        : Boolean(activeWhisper?.downloaded),
```

- [ ] **Step 4: Implement `transcription.js` changes**

```js
const NATIVE_FAMILIES = { parakeet: 'Parakeet', gigaam: 'GigaAM' };

function nativeModelLabel(modelId) {
  const id = String(modelId || '');
  if (id.startsWith('gigaam-v3-e2e-rnnt')) return 'GigaAM v3 e2e-RNNT';
  if (id.startsWith('parakeet-tdt_ctc-110m')) return 'Parakeet 110M';
  if (id.startsWith('parakeet-tdt-0.6b-v3')) return 'Parakeet TDT 0.6B v3';
  if (id.startsWith('parakeet-tdt-0.6b-v2')) return 'Parakeet TDT 0.6B v2';
  return id;
}
```

`effectivePostStopChoice` returns `''` for `native` too:

```js
  if (postStop !== 'auto') return postStop || '';
  if (engine === 'nemotron' || engine === 'native') return '';
```

`transcriptionModelLabel`:

```js
  if (engine === 'native') {
    const quant = nemotronQuant(modelId);
    const name = nativeModelLabel(modelId);
    return quant ? `${name} · ${quant}` : name;
  }
```

`legacyEngine` adds:

```js
  if (modelId.startsWith('parakeet-') || modelId.startsWith('gigaam-')) return 'native';
```

- [ ] **Step 5: Sidebar and SettingsDialog**

`Sidebar.svelte`:

```js
  import { modelDownloadRelevant, whisperModelOptions, liveModelOptions, nativeModelOptions, groqModelOptions, selectTranscriptionModel } from '../lib/local-models.js';
```

```js
  $: nativeOptions = nativeModelOptions(liveStreaming.models || [], liveDownload);
```

```js
  $: modelOptions = type === 'cloud'
    ? [{ label: $t('sidebar.typeCloud'), options: cloudOptions }]
    : [
        { label: $t('sidebar.modelGroupWhisper'), options: whisperOptions.map(withIcon) },
        { label: $t('sidebar.modelGroupNemotron'), options: liveOptions.map(withIcon) },
        { label: $t('sidebar.modelGroupNative'), options: nativeOptions.map(withIcon) },
      ];
```

```js
      ? 'groq'
      : (['nemotron', 'native'].includes(m.local_engine) ? m.local_engine : 'local');
```

```js
    const option = [...whisperOptions, ...liveOptions, ...nativeOptions, ...cloudOptions]
```

Add `$: nativeEngine = m.engine === 'native';` and the hint/live-note branches:

```svelte
    {#if nemotronEngine}
      <p class="hint engine-hint" role="note">{$t('sidebar.nemotronEngineHint')}</p>
    {:else if nativeEngine}
      <p class="hint engine-hint" role="note">{$t('sidebar.nativeEngineHint')}</p>
    {/if}
```

```svelte
    {#if nemotronEngine}
      ...
    {:else if nativeEngine}
      <p class="hint live-note" role="note">{$t('sidebar.nativeFinalOnly')}</p>
    {:else}
      ...
    {/if}
```

`SettingsDialog.svelte`: extend the live-models block around line 992 so entries with `streaming === false` render in a separate "Native models" list with the same download/delete actions routed to `download_live_model`/`delete_live_model`; use `$settings.native_model` for the active highlight instead of `$settings.live_streaming_model`.

- [ ] **Step 6: Add the i18n block**

Create `frontend/src/lib/i18n/locales/native-feature.js` mirroring the `nemotron-feature.js` shape with these keys (each one is referenced by the code in this task or Task 7):

```
engine.native, sidebar.modelGroupNative, sidebar.nativeEngineHint,
sidebar.nativeFinalOnly, localSetup.componentNativeModel,
warn.nativeLanguageFallback
```

Provide all 15 locales (`en, ru, de, es, fr, pt, zh, ja, ko, tr, it, pl, uk, id, vi`) with real translations; then spread the block into every locale dictionary exactly the way `nemotron-feature.js` is spread.

- [ ] **Step 7: Run the node tests and the frontend build**

Run: `node --test --test-concurrency=1 frontend/tests/models.test.mjs frontend/tests/transcription.test.mjs frontend/tests/i18n.test.mjs frontend/tests/primitives.test.mjs`
Run: `cd frontend; if ($?) { npm run build }`
Expected: PASS, zero build errors.

- [ ] **Step 8: Update docs and commit**

Update `FRONTEND.md` (dropdown groups, `local-models` helpers, `native-feature.js`).

```bash
git add frontend/src/lib/local-models.js frontend/src/lib/transcription.js frontend/src/components/Sidebar.svelte frontend/src/components/SettingsDialog.svelte frontend/src/lib/i18n/locales frontend/tests FRONTEND.md
tools/review.sh
git commit -m "feat: surface native offline models in the sidebar, settings, and Improve"
```

---

### Task 9: Build, validate, and publish the livefix3 runtime (checkpoint)

**Files:**
- No source changes (Task 1 already pinned the version); outputs under `release/live-runtime/`.

**Interfaces:**
- Consumes: Task 1 wrapper, Task 3 catalog.
- Produces: `MeThemRecorder-LiveRuntime-transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3.zip` + `.index.json`, published under the immutable `live-runtime-v1` tag; end-to-end validation evidence.

- [ ] **Step 1: Build the runtime**

Run: `.\BuildLiveRuntime.cmd`
Expected: `Live Runtime package: ...zip` and `Release index: ...index.json` with no errors.

- [ ] **Step 2: Smoke-test the offline protocol against a real model**

Download `parakeet-tdt-0.6b-v2-Q8_0.gguf` into a scratch model root outside the repo and extract the built zip into a scratch runtime dir. Drive the packaged binary through the Task 2 client (this also validates the real wire shape):

```python
# scratch/offline_smoke.py — run with .venv\Scripts\python.exe
from pathlib import Path

import numpy as np

from audio.io import load_audio_mono
from live_runtime_client import LiveRuntimeClient

runtime = Path("scratch/runtime")
models = Path("scratch/models")
client = LiveRuntimeClient(
    runtime_dir=runtime,
    model_root=models,
    executable=runtime / "MeThemLiveRuntime.exe",
)
assert client.supports_offline(), "packaged runtime does not advertise offline"
client.load_model(models / "parakeet-tdt-0.6b-v2-Q8_0.gguf", backend="cpu")
samples = load_audio_mono(Path("samples/jfk.wav"))
pcm16 = np.clip(np.rint(samples * 32767.0), -32768, 32767).astype(np.int16)
client.offline_begin("en")
step = 16000 * 20
for offset in range(0, pcm16.size, step):
    client.offline_feed(pcm16[offset:offset + step])
result = client.offline_run(duration_seconds=pcm16.size / 16000)
print(result["text"])
client.shutdown()
```

Expected: a correct "And so my fellow Americans..." transcript with non-empty `segments`. Compare with the upstream `transcribe-cli` output for `samples/jfk.wav` when a pinned checkout is available.

- [ ] **Step 3: Validate the packaged artifact end-to-end**

Run the archive through the app's install-validation path (extract + `validate_install` equivalent, then a second extraction via `live_runtime_manager`'s download/install path pointed at the local zip) and confirm the manifest advertises `offline` and every file hash matches.

- [ ] **Step 4: Publish (requires explicit user approval)**

Upload the zip and index to the `live-runtime-v1` release (same process as livefix2 on 2026-09-04). Do not publish without the user's explicit go-ahead; record the approval in the commit message or a note.

- [ ] **Step 5: Commit any packaging bookkeeping**

```bash
git add config.py tools/build_live_runtime.ps1  # only if steps above changed them
tools/review.sh
git commit -m "chore: record livefix3 runtime publication" # only if something changed
```

---

### Task 10: Docs, test counts, version sync, full verification

**Files:**
- Modify: `ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`, `README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: all previous tasks.
- Produces: docs matching the shipped code; updated test counts; clean full test run.

- [ ] **Step 1: Update the architecture docs**

`ARCHITECTURE.md`:
- "Engines and model responsibility" table gains the `native` row (offline final; Parakeet/GigaAM; Call without Torch; Room = ASR + pyannote merge; language rules; GigaAM chunking).
- The "Three modes" Room/Online paragraph notes native follows the Groq+Room merge shape.
- The Live Runtime paragraphs document the `offline` capability and the livefix3 version.

`BACKEND.md`:
- Live Runtime section: the three offline methods, capability gating, buffer cap, scaled client timeout.
- `live_model_manager` section: offline entries, `streaming=False`, `chunk_seconds`, `DEFAULT_NATIVE_MODEL`.
- Transcription section: `NativeOfflineEngine`, language rules, GigaAM spans.
- Settings section: `native_model`, `native` coupling, `resolve_post_stop_action` `native_final`.

`FRONTEND.md`: Sidebar groups, `nativeModelOptions`, `native-feature.js`, Improve capabilities, post-Stop effective choice.

`README.md`: add the feature to "Current release", update the test-count line to the numbers produced by the actual runs, and the structure/test-file list if changed.

`AGENTS.md`: version note already matches Task 1; update the test counts in "Tests" and regenerate the node test list line if a file was added.

- [ ] **Step 2: Run the full Python suite**

Run: `.venv\Scripts\python.exe -m pytest tests/ -v`
Expected: all tests PASS. Record the exact count.

- [ ] **Step 3: Run the full Node suite and the frontend build**

Run: `node --test --test-concurrency=1 frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/messages.test.mjs frontend/tests/models.test.mjs frontend/tests/participation.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs`
Run: `cd frontend; if ($?) { npm run build }`
Expected: all tests PASS, zero build errors. Record the exact count and update README/AGENTS in the same commit.

- [ ] **Step 4: Final self-review against the spec**

Walk the spec section by section and verify every decision has shipped: engine key `native`; final-only coupling; livefix3 with the new pin; the seven catalog entries; Room merge; language rules incl. `warn.nativeLanguageFallback`; GigaAM splitting; Improve override; provenance; i18n in 15 locales; docs. Fix anything that does not line up.

- [ ] **Step 5: Review gate and commit**

```bash
git add ARCHITECTURE.md BACKEND.md FRONTEND.md README.md AGENTS.md
tools/review.sh
git commit -m "docs: document the native offline engine and sync release metadata"
```

---

## Self-Review Notes

- **Spec coverage:** engine/runtime/protocol (Tasks 1–2), catalog (3), engine (4), pipeline (5), settings (6), lifecycle (7), UI/i18n (8), release (9), docs/version/tests (10). Every spec decision maps to a task.
- **Type consistency:** `NativeOfflineEngine.transcribe(path, params, progress, stage)` matches the pipeline interface; client methods and server method names match exactly (`offline_begin`/`offline_feed`/`offline_run`); `native_model` is the single settings key used across Tasks 6–8.
- **Open risk handled:** upstream API audit is Task 1 Step 1 with an explicit fallback; long CPU decodes covered by the scaled `offline_run` timeout and the stage panel's indeterminate progress.
