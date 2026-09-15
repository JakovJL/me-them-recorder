# Model Selection Simplification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One sidebar flow — choose Type (Local/Cloud), then Model — where the model determines the engine and each engine has exactly one live-transcription responsibility, with download/single-language icons in the model dropdown and Nemotron available as an Improve target.

**Architecture:** Backend settings normalization and bridge setters enforce the coupling (`local`/`groq` chunked-only, `nemotron` streaming-only); a persisted `local_engine` key remembers which local engine the Type toggle restores. The frontend builds one grouped model list from the existing `models_state` snapshots and routes every pick through the existing atomic `set_engine(engine, model)` bridge call. The Improve picker gains downloaded Nemotron quants and routes them through the existing offline replay. Settings loses every duplicated control and every Activate button.

**Tech Stack:** Python 3.12, pytest, pywebview bridge, Svelte 5 + Vite, `node --test`, JSON settings schema.

**Spec:** `docs/superpowers/specs/2026-09-11-model-selection-simplification-design.md`

## Global Constraints

- Version bump happens only in Task 9: `config.APP_VERSION`
  `0.1.0-alpha.195` → `0.1.0-alpha.196`; sync `README.md` "Current release"
  and the `AGENTS.md` release note in the same commit.
- One bump for the whole feature batch (matching the cards-and-panels
  precedent): Tasks 1–8 do not touch `APP_VERSION`.
- TDD: write the failing test, run it to see RED, then implement. Backend
  tests run from the repo root with the virtualenv:
  `.venv\Scripts\python.exe -m pytest tests/<file> -v`.
- Frontend tests run from `frontend/`:
  `node --test --test-concurrency=1 tests/models.test.mjs tests/live-sidebar.test.mjs tests/i18n.test.mjs`
  and the full suite before the final commit:
  `node --test --test-concurrency=1 tests/calendar.test.mjs tests/compiled-lock.test.mjs tests/contrast.test.mjs tests/dedupe.test.mjs tests/exit-dialog.test.mjs tests/glossary.test.mjs tests/guide.test.mjs tests/i18n.test.mjs tests/live-qa.test.mjs tests/live-sidebar.test.mjs tests/messages.test.mjs tests/models.test.mjs tests/participation.test.mjs tests/primitives.test.mjs tests/progress.test.mjs tests/recorder.test.mjs tests/speaker.test.mjs tests/transcription.test.mjs`
- Run `cd frontend && npm run build` after every task that touches
  `frontend/` (`npm` from the `frontend/` directory).
- Every new UI string is added in all 15 locale dictionaries; the shared
  feature block for this batch is
  `frontend/src/lib/i18n/locales/nemotron-feature.js` (one object per locale).
- Run the review gate once per diff before each commit:
  `tools/review.sh` (exit 2 findings are advisory; fix only real ones).
- Commit messages are English, conventional, no AI/tool attribution. Write
  the message to a UTF-8 file without BOM and use `git commit -F`.

---

### Task 1: Settings normalization and the `local_engine` key

**Files:**
- Modify: `config.py` (after the `ENGINES` tuple)
- Modify: `settings.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Consumes: existing `ENGINES`, `LIVE_TRANSCRIPTION_METHODS`.
- Produces: `config.LOCAL_ENGINE_KEYS = ("local", "nemotron")`;
  `Settings.local_engine: str`; `settings.load()` guarantees
  `engine == "nemotron"` implies `live_transcription is True` and
  `live_transcription_method == "streaming"`, and `engine in {local, groq}`
  never keeps `live_transcription_method == "streaming"`. Tasks 2, 5, 6 rely
  on these names.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_settings.py`:

```python
def test_load_normalizes_local_streaming_to_chunked(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "local",
            "live_transcription": True,
            "live_transcription_method": "streaming",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.engine == "local"
    assert settings.live_transcription is True
    assert settings.live_transcription_method == "chunked"
    assert settings.local_engine == "local"


def test_load_forces_nemotron_to_streaming_and_remembers_local_engine(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "nemotron",
            "live_transcription": False,
            "live_transcription_method": "chunked",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.live_transcription is True
    assert settings.live_transcription_method == "streaming"
    assert settings.local_engine == "nemotron"


def test_load_keeps_local_engine_memory_across_cloud(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"engine": "groq", "local_engine": "nemotron"}),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.engine == "groq"
    assert settings.local_engine == "nemotron"
    assert settings.live_transcription_method == "chunked"


def test_settings_rejects_unknown_local_engine():
    assert Settings(local_engine="cpu").validate()
```

Update the existing `test_explicit_post_stop_choice_is_preserved`
(`tests/test_settings.py:425`) so its streaming method is legal under the
new rules — add `"engine": "nemotron"` to the JSON payload:

```python
def test_explicit_post_stop_choice_is_preserved(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "nemotron",
            "live_transcription": True,
            "live_transcription_method": "streaming",
            "live_streaming_model": "nemotron-3.5-asr-streaming-0.6b-Q8_0",
            "post_stop_transcription": "keep_quick",
        }),
        encoding="utf-8",
    )
    ...
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v -k "local_engine or normalizes_local_streaming or forces_nemotron"`

Expected: FAIL — `Settings` has no `local_engine`, normalization absent.

- [ ] **Step 3: Implement the constant and the field**

In `config.py`, after the `ENGINES = (...)` tuple, add:

```python
# Engines that run inference on this machine. Used by the sidebar Type
# selector and the live-method coupling rules: these can only run chunked
# live (or stay off), while ``nemotron`` is inherently a streaming engine.
LOCAL_ENGINE_KEYS = ("local", "nemotron")
```

In `settings.py`, add `LOCAL_ENGINE_KEYS` to the `from config import (...)`
block, add the field right after `live_streaming_model`:

```python
    # Which local engine the sidebar Type selector restores when the user
    # comes back from Cloud: "local" | "nemotron".
    local_engine: str = "local"
```

Add to `validate()` next to the engine check:

```python
        if self.local_engine not in LOCAL_ENGINE_KEYS:
            problems.append(
                f"Неизвестный локальный движок: {self.local_engine!r}"
            )
```

- [ ] **Step 4: Implement the load-time normalization**

In `settings.py:load()`, insert directly after the `live_streaming_model`
validation block (currently lines 381–382):

```python
    if merged.get("local_engine") not in LOCAL_ENGINE_KEYS:
        merged["local_engine"] = "local"
    # Model-responsibility coupling: Whisper/Groq can only run chunked live,
    # and the Nemotron model is inherently a streaming engine. Normalizing here
    # means an old ``local + streaming`` file loads as ``local + chunked`` and
    # never reaches the UI as a combination the backend refuses.
    if merged.get("engine") == "nemotron":
        merged["live_transcription"] = True
        merged["live_transcription_method"] = "streaming"
        merged["local_engine"] = "nemotron"
    else:
        if merged.get("engine") == "local":
            merged["local_engine"] = "local"
        if merged.get("live_transcription_method") == "streaming":
            merged["live_transcription_method"] = "chunked"
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v`

Expected: PASS (all settings tests, including the updated post-stop one).

- [ ] **Step 6: Commit**

```bash
tools/review.sh
git add config.py settings.py tests/test_settings.py
git commit -m "feat: normalize model responsibilities in settings"
```

---

### Task 2: Bridge coupling and new initial-state fields

**Files:**
- Modify: `gui/web_api.py` (`set_engine` ~2416, `set_live_transcription` ~3749, `set_live_transcription_method` ~3758, `get_initial_state` ~741)
- Test: `tests/test_web_api_settings.py`, `tests/test_web_api_misc.py`

**Interfaces:**
- Consumes: `config.LOCAL_ENGINE_KEYS`, `Settings.local_engine` (Task 1).
- Produces: `set_engine()` returns and emits `local_engine`,
  `live_transcription`, `live_transcription_method`; `set_live_transcription_method("streaming")`
  off Nemotron returns `{"ok": False, "error": {"key": "error.streamingNotSupported", "params": {}}}`;
  `get_initial_state()` adds `local_engine` and `groq_model_values`.
  Tasks 5/6 consume both fields.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_web_api_settings.py`:

```python
def _ready_engine_api(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda engine, mode: {"supported": True, "ready": True},
    )
    monkeypatch.setattr("transcribe.engine_pool.release_local_engines", lambda: 0)
    return api


def test_set_engine_nemotron_forces_live_streaming(monkeypatch):
    api = _ready_engine_api(monkeypatch)

    result = api.set_engine("nemotron")

    assert result["ok"] is True
    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "streaming"
    assert api.settings.local_engine == "nemotron"
    assert result["local_engine"] == "nemotron"
    payloads = [
        event["payload"] for event in api.poll() if event["kind"] == "settings"
    ]
    assert {
        "live_transcription": True,
        "live_transcription_method": "streaming",
    } in payloads


def test_set_engine_whisper_coerces_streaming_to_chunked(monkeypatch):
    api = _ready_engine_api(monkeypatch)
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    api.settings.local_engine = "nemotron"

    result = api.set_engine("local")

    assert result["ok"] is True
    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "chunked"
    assert api.settings.local_engine == "local"


def test_set_engine_cloud_keeps_local_engine_memory(monkeypatch):
    api = _ready_engine_api(monkeypatch)
    api.settings.local_engine = "nemotron"

    result = api.set_engine("groq")

    assert result["ok"] is True
    assert api.settings.local_engine == "nemotron"


def test_streaming_method_refused_off_nemotron(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    result = api.set_live_transcription_method("streaming")

    assert result == {
        "ok": False,
        "error": {"key": "error.streamingNotSupported", "params": {}},
    }
    assert api.settings.live_transcription_method == "chunked"


def test_set_live_transcription_is_a_noop_on_nemotron(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"

    api.set_live_transcription(False)

    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "streaming"
    assert [event for event in api.poll() if event["kind"] == "settings"] == []
```

Update the existing `test_live_draft_setters_persist_and_emit_settings`
(`tests/test_web_api_settings.py:908`): replace the
`set_live_transcription_method("streaming")` call and its assertion with
`"chunked"` (streaming is no longer legal on the default local engine):

```python
    assert api.set_live_transcription_method("chunked") == {
        "ok": True,
        "value": "chunked",
    }
    ...
    assert api.settings.live_transcription_method == "chunked"
    ...
    assert {"live_transcription_method": "chunked"} in payloads
```

In `tests/test_web_api_misc.py`, add `"local_engine"` to the preference list
in `test_get_initial_state_exposes_every_user_preference` (line ~1310) and
add to `test_get_initial_state_exposes_keys_not_labels`:

```python
    assert state["groq_model_values"] == list(GROQ_MODELS)
```

(`GROQ_MODELS` is already imported in that test module; if not, import from
`config` at the top of the test function.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_settings.py tests/test_web_api_misc.py -v -k "nemotron or streaming_method or local_engine or groq_model_values"`

Expected: FAIL — coercion and new payload fields absent; refusals missing.

- [ ] **Step 3: Implement `set_engine` coupling**

In `gui/web_api.py`, add `LOCAL_ENGINE_KEYS` to the `from config import`
block (line 33). In `set_engine` (line 2416), right after
`self.settings.engine = key` (line 2444) add:

```python
        if key in LOCAL_ENGINE_KEYS:
            self.settings.local_engine = key
```

Replace the existing nemotron-only method coercion (lines 2477–2480) with:

```python
        # Model-responsibility coupling: Whisper/Groq never stream live, and
        # Nemotron is always a streaming engine with live on. The UI hides the
        # invalid controls; this is the one place the state can actually change.
        if key == "nemotron":
            if (
                not self.settings.live_transcription
                or self.settings.live_transcription_method != "streaming"
            ):
                self.settings.live_transcription = True
                self.settings.live_transcription_method = "streaming"
                self._put("settings", {
                    "live_transcription": True,
                    "live_transcription_method": "streaming",
                })
        elif self.settings.live_transcription_method == "streaming":
            self.settings.live_transcription_method = "chunked"
            self._put("settings", {"live_transcription_method": "chunked"})
```

Extend the settings event right after it (currently lines 2482–2486) and the
return value (line 2514):

```python
        self._put("settings", {
            "engine": key,
            "local_engine": self.settings.local_engine,
            "model_values": model_values,
            "model": new_model,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        ...
        return {
            "ok": True,
            "engine": key,
            "model": new_model,
            "local_engine": self.settings.local_engine,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        }
```

- [ ] **Step 4: Implement the setter guards and initial state**

Replace `set_live_transcription` (line 3749) body:

```python
    def set_live_transcription(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        if self.settings.engine == "nemotron":
            # Nemotron is a streaming engine: live is inherent, never
            # configurable. A stale caller cannot turn it off.
            return
        idle_before = self._local_engine_idle_at_startup()
        self.settings.live_transcription = bool(value)
        if (
            self.settings.live_transcription
            and self.settings.live_transcription_method == "streaming"
        ):
            self.settings.live_transcription_method = "chunked"
        self._persist_settings()
        self._put("settings", {
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        self._prewarm_if_engine_needed_again(idle_before)
```

In `set_live_transcription_method` (line 3758), after the allowlist check,
insert:

```python
        if self.settings.engine == "nemotron":
            # Always streaming on this engine; other methods are a no-op.
            return {"ok": True, "value": self.settings.live_transcription_method}
        if value == "streaming":
            # Streaming is the Nemotron model's responsibility: WhisperX and
            # Groq can only run chunked live. The UI does not offer this call.
            return {"ok": False, "error": _msg("error.streamingNotSupported")}
```

In `get_initial_state()` (line 741) add next to `"live_streaming_model"`:

```python
            "local_engine": self.settings.local_engine,
```

and next to `"model_values"`:

```python
            "groq_model_values": list(GROQ_MODELS),
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_settings.py tests/test_web_api_misc.py -v`

Expected: PASS.

- [ ] **Step 6: Run the broader backend suite for regressions**

Run: `.venv\Scripts\python.exe -m pytest tests/test_settings.py tests/test_web_api_live_streaming.py tests/test_live_worker.py tests/test_nemotron_stop.py tests/test_prewarm_policy.py -v`

Expected: PASS. `tests/test_web_api_live_streaming.py` builds
`Settings(engine="groq", live_transcription_method="streaming")` directly in
its `_api()` fixture (line 13); that combination is now illegal, so change
`engine="groq"` to `engine="nemotron"` there. The tests' start-refusal and
download assertions are engine-name agnostic.

- [ ] **Step 7: Commit**

```bash
git add gui/web_api.py tests/test_web_api_settings.py tests/test_web_api_misc.py tests/test_web_api_live_streaming.py
git commit -m "feat: enforce model responsibilities in the bridge"
```

---

### Task 3: Whisper language metadata

**Files:**
- Modify: `model_manager.py` (`ModelInfo` ~44, `_model_state` ~258)
- Test: `tests/test_model_manager.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: each `models_state.models` entry carries `languages`
  (`list[str] | None`); `None` means all languages. Task 5 turns exactly one
  language into a dropdown badge.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_model_manager.py`:

```python
def test_scan_models_exposes_languages_for_every_model(tmp_path):
    snapshot = model_manager.scan_models(tmp_path)

    whisper = [m for m in snapshot["models"] if m["kind"] == "whisper"]
    assert whisper, "catalog must contain whisper entries"
    assert all("languages" in model for model in snapshot["models"])
    # Multilingual models leave it None so the UI shows no badge.
    assert all(model["languages"] is None for model in whisper)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_model_manager.py -v -k languages`

Expected: FAIL — no `languages` key.

- [ ] **Step 3: Implement the field and serialization**

In `model_manager.py`, add to `ModelInfo` after `name: str`:

```python
    # ISO 639-1 codes the model was trained on; None means all languages.
    # The frontend badges a model only when it declares exactly one.
    languages: tuple[str, ...] | None = None
```

In `_model_state(info, cache)`, after `state = asdict(info)`:

```python
    if state.get("languages") is not None:
        state["languages"] = list(state["languages"])
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv\Scripts\python.exe -m pytest tests/test_model_manager.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add model_manager.py tests/test_model_manager.py
git commit -m "feat: expose model language metadata"
```

---

### Task 4: Improve accepts Nemotron quants

**Files:**
- Modify: `gui/web_api.py` (`improve_transcript` ~3003, `_start_transcription` ~6266, worker quality ~6624)
- Test: `tests/test_web_api_transcription_cancel.py`

**Interfaces:**
- Consumes: `live_streaming_model` / `LIVE_STREAMING_MODELS` (existing),
  `error.nemotronNoDiarization`, `error.streamingNotSupported` is Task 2.
- Produces: `improve_transcript(..., engine="nemotron", model=<quant id>)`
  runs the offline replay; a Nemotron pass reports `quality="improved"`,
  `method="offline"`; Task 8's dialog consumes the acceptance.

- [ ] **Step 1: Write the failing tests**

In `tests/test_web_api_transcription_cancel.py`, replace
`test_improve_rejects_nemotron_engine` and
`test_improve_without_engine_on_nemotron_settings_defaults_to_local` with:

```python
def test_improve_accepts_nemotron_quant_override(tmp_path):
    api = _api()
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "call"
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(
        engine="nemotron",
        model="nemotron-3.5-asr-streaming-0.6b-Q8_0",
        with_diarization=False,
    )

    assert result == {"ok": True}
    assert started[0][1]["engine_override"] == "nemotron"
    assert started[0][1]["model_override"].endswith("Q8_0")
    assert started[0][1]["result_quality"] == "improved"
    # One-off overrides never rewrite the persisted settings.
    assert api.settings.engine == "local"
    assert api.settings.live_streaming_model.endswith("Q4_K_M")


def test_improve_without_engine_on_nemotron_settings_replays_current_quant(
    tmp_path,
):
    api = _api()
    api.settings.engine = "nemotron"
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    api._last_wavs = {"me": str(source)}
    api._last_mode = "call"
    started = []
    api._start_transcription = lambda *args, **kwargs: started.append(
        (args, kwargs)
    ) or True

    result = api.improve_transcript(with_diarization=False)

    assert result == {"ok": True}
    # No explicit override: the effective engine is the settings engine, and
    # the model resolves through _current_model_for("nemotron").
    assert started[0][1]["engine_override"] is None
    assert started[0][1]["model_override"] is None
    assert started[0][1]["result_quality"] == "improved"


def test_improve_nemotron_refuses_diarization():
    api = _api()

    result = api.improve_transcript(engine="nemotron", with_diarization=True)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.nemotronNoDiarization"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_transcription_cancel.py -v -k "nemotron"`

Expected: FAIL — `invalidImproveEngine` for the quant override; the
no-override case falls back to local.

- [ ] **Step 3: Implement the acceptance and the diarization refusal**

In `improve_transcript` (line 3003), replace the engine allowlist and the
implicit-local block (lines 3038–3052) with:

```python
        engine_key_requested = (
            str(engine).strip() if engine is not None else ""
        )
        engine_override = engine_key_requested or None
        if engine_override is not None and engine_override not in (
            "local",
            "groq",
            "nemotron",
        ):
            return {"ok": False, "error": _msg("error.invalidImproveEngine")}
        effective_engine = engine_override or self.settings.engine
        if effective_engine == "nemotron" and with_diarization:
            # The offline replay cannot split one mixed track: refuse before
            # starting instead of claiming a speaker-separated improvement.
            return {"ok": False, "error": _msg("error.nemotronNoDiarization")}
```

Update the docstring paragraph that claims Nemotron is refused — it now
runs the existing offline replay, and without an explicit engine a Nemotron
settings engine replays its current quant.

Pass the quality through the call (line ~3113):

```python
            engine_override=engine_override,
            model_override=model_override,
            result_quality=(
                "improved" if effective_engine == "nemotron" else None
            ),
```

- [ ] **Step 4: Implement `result_quality` in `_start_transcription`**

Add the parameter after `model_override` (line ~6279):

```python
        result_quality: Optional[str] = None,
```

In the worker, replace the quality line (line ~6624):

```python
                quality = (
                    result_quality
                    or ("final" if engine_key == "nemotron" else "improved")
                )
```

(`quality_method` stays `"offline"` for Nemotron.)

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_web_api_transcription_cancel.py tests/test_nemotron_stop.py tests/test_web_api_live_streaming.py -v`

Expected: PASS. The post-Stop `nemotron_final` path passes no
`result_quality`, so it still commits `quality="final"`.

- [ ] **Step 6: Commit**

```bash
git add gui/web_api.py tests/test_web_api_transcription_cancel.py
git commit -m "feat: allow nemotron improve replays"
```

---

### Task 5: Frontend pure helpers and store defaults

**Files:**
- Modify: `frontend/src/lib/local-models.js`
- Modify: `frontend/src/lib/store.js` (settings defaults)
- Modify: `frontend/src/lib/bridge.js` (dev fake API defaults)
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- Consumes: `models_state.models[].languages` (Task 3),
  `models_state.live_streaming.models[]` (`languages`, `quant`,
  `download_bytes`), `settings.groq_model_values` / `local_engine` (Task 2).
- Produces (used by Tasks 6/7/8):
  - `modelEngineFor(value, liveModels, groqValues) -> 'local'|'nemotron'|'groq'`
  - `singleLanguageBadge(languages) -> ''|'EN'`
  - `whisperModelOptions(models, download) -> [{value,label,engine,downloaded,downloading,percent,downloadBytes,badge}]`
  - `liveModelOptions(models, download) -> [{...}]`
  - `groqModelOptions(values) -> [{...}]`
  - `selectTranscriptionModel(option) -> {ok, handled, cancelled?}` (async)
  - `improveOptions(models, liveModels, hasGroqKey)`
  - `defaultImproveChoice(choices, engine, model)` (fourth parameter
    `activeWhisper` is removed)

- [ ] **Step 1: Write the failing tests**

In `frontend/tests/models.test.mjs`, extend the import block (line 10):

```js
const {
  modelCapabilityReadiness,
  selectWhisperModel,
  nemotronModelOptions,
  whisperModelOptions,
  liveModelOptions,
  groqModelOptions,
  singleLanguageBadge,
  modelEngineFor,
  improveOptions,
  defaultImproveChoice,
} = await import('../src/lib/local-models.js');
```

Replace the `improveOptions` and `defaultImproveChoice` describe blocks with:

```js
  describe('improveOptions', () => {
    const quants = [
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0', downloaded: true },
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q5_K_M', quant: 'Q5_K_M', downloaded: false },
    ];

    test('lists downloaded whisper, downloaded nemotron quants, and groq-with-key', () => {
      const models = [
        { id: 'whisper-small', downloaded: true },
        { id: 'whisper-medium', downloaded: false },
      ];
      assert.deepEqual(improveOptions(models, quants, false), [
        { engine: 'local', model: 'small', label: 'WhisperX · small' },
        { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
      ]);
      assert.equal(improveOptions(models, quants, true).at(-1).engine, 'groq');
    });

    test('never offers pyannote, missing quants, or an empty catalog', () => {
      const models = [{ id: 'pyannote-3.1', downloaded: true }];
      assert.deepEqual(improveOptions(models, quants, true), [
        { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, null, true), [
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, null, false), []);
    });
  });

  describe('defaultImproveChoice', () => {
    const choices = [
      { engine: 'local', model: 'small', label: 'WhisperX · small' },
      { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
      { engine: 'groq', model: null, label: 'Groq' },
    ];

    test('selects the choice matching the current engine and model', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'small'), choices[0]);
      assert.equal(
        defaultImproveChoice(choices, 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q8_0'),
        choices[1],
      );
      assert.equal(
        defaultImproveChoice(choices, 'groq', 'whisper-large-v3-turbo'),
        choices[2],
        'the groq match is by engine — its choice carries no model',
      );
    });

    test('nothing matching falls back to the first choice; empty list to none', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'large-v3'), choices[0]);
      assert.equal(defaultImproveChoice([], 'local', 'small'), null);
    });
  });

  describe('model option builders', () => {
    test('whisperModelOptions flags downloads, progress, and single-language badges', () => {
      const options = whisperModelOptions(
        [
          {
            id: 'whisper-small', kind: 'whisper', size_id: 'small',
            name: 'Whisper small', downloaded: false, approx_bytes: 480,
            languages: ['en'],
          },
          {
            id: 'whisper-medium', kind: 'whisper', size_id: 'medium',
            name: 'Whisper medium', downloaded: true, approx_bytes: 1500,
            languages: null,
          },
          { id: 'pyannote-3.1', kind: 'pyannote', downloaded: true },
        ],
        { model_id: 'whisper-small', state: 'running', done_bytes: 240, total_bytes: 480 },
      );

      assert.deepEqual(options, [
        {
          value: 'small', label: 'Whisper small', engine: 'local',
          downloaded: false, downloading: true, percent: 50,
          downloadBytes: 480, badge: 'EN',
        },
        {
          value: 'medium', label: 'Whisper medium', engine: 'local',
          downloaded: true, downloading: false, percent: null,
          downloadBytes: 1500, badge: '',
        },
      ]);
    });

    test('liveModelOptions labels quants and follows the live download object', () => {
      const options = liveModelOptions(
        [
          {
            id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M',
            downloaded: true, download_bytes: 495, languages: ['auto', 'en', 'ru'],
          },
          {
            id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0',
            downloaded: false, download_bytes: 751, languages: ['auto'],
          },
        ],
        {
          component: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', state: 'running',
          done_bytes: 100, total_bytes: 400,
        },
      );

      assert.equal(options[0].label, 'Nemotron 3.5 0.6B · Q4');
      assert.equal(options[0].downloaded, true);
      assert.equal(options[1].downloading, true);
      assert.equal(options[1].percent, 25);
      assert.equal(options[1].badge, '', 'a multi-language model must not be badged');
    });

    test('groqModelOptions are downloadable-free cloud entries', () => {
      assert.deepEqual(groqModelOptions(['whisper-large-v3-turbo']), [
        {
          value: 'whisper-large-v3-turbo', label: 'whisper-large-v3-turbo',
          engine: 'groq', downloaded: true, downloading: false,
          percent: null, downloadBytes: 0, badge: '',
        },
      ]);
    });

    test('modelEngineFor discriminates families by id', () => {
      const live = [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M' }];
      const groq = ['whisper-large-v3-turbo', 'whisper-large-v3'];
      assert.equal(modelEngineFor('nemotron-3.5-asr-streaming-0.6b-Q4_K_M', live, groq), 'nemotron');
      assert.equal(modelEngineFor('whisper-large-v3-turbo', live, groq), 'groq');
      assert.equal(modelEngineFor('large-v3-turbo', live, groq), 'local');
    });

    test('singleLanguageBadge only fires for exactly one language', () => {
      assert.equal(singleLanguageBadge(['en']), 'EN');
      assert.equal(singleLanguageBadge(['auto', 'en']), '');
      assert.equal(singleLanguageBadge(null), '');
    });
  });
```

Add to the `modelDownloadRelevant` block:

```js
  test('a live quant download blocks only on the nemotron engine', () => {
    const dlQuant = {
      model_id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0',
      state: 'running',
    };
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'nemotron', mode: 'call' }), true);
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'local', mode: 'call' }), false);
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'groq', mode: 'call' }), false);
  });
```

Also add a `selectTranscriptionModel` describe block:

```js
  describe('selectTranscriptionModel', () => {
    test('switches engine and model atomically without re-selecting downloads', async () => {
      const calls = [];
      window.pywebview.api.set_engine = async (engine, model) => {
        calls.push(['set_engine', engine, model]);
        return {
          ok: true, engine, model,
          local_engine: engine === 'groq' ? 'local' : engine,
          live_transcription: engine === 'nemotron',
          live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
        };
      };
      settings.update((state) => ({ ...state, engine: 'local', model: 'medium', local_engine: 'local' }));

      const { selectTranscriptionModel } = await import('../src/lib/local-models.js');
      await selectTranscriptionModel({
        value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        engine: 'nemotron', downloaded: true,
      });

      assert.deepEqual(calls, [
        ['set_engine', 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M'],
      ]);
      assert.equal(get(settings).engine, 'nemotron');
      assert.equal(get(settings).live_transcription, true);
      assert.equal(get(settings).live_transcription_method, 'streaming');
    });
  });
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/models.test.mjs`

Expected: FAIL — helpers not exported; old signatures still in place.

- [ ] **Step 3: Implement the helpers**

In `frontend/src/lib/local-models.js`, keep `whisperModelEntry`,
`nemotronModelOptions`, `selectWhisperModel`, `offerActiveWhisperDownload`,
`modelCapabilityReadiness`. Add:

```js
// Which engine a model choice belongs to. Live quant ids come from the
// catalog snapshot, Groq ids from the Cloud list; everything else is a
// local Whisper size.
export function modelEngineFor(value, liveModels = [], groqValues = []) {
  if ((liveModels || []).some((model) => model.id === value)) return 'nemotron';
  if ((groqValues || []).includes(value)) return 'groq';
  return 'local';
}

// A model that declares exactly one language gets a short badge; None or a
// multi-language list stays unbadged.
export function singleLanguageBadge(languages) {
  return Array.isArray(languages) && languages.length === 1
    ? languages[0].toUpperCase()
    : '';
}

function downloadMeta(download, matchId, matchKey) {
  const active = download && download[matchKey] === matchId && download.state === 'running';
  return {
    downloading: Boolean(active),
    percent: active && download.total_bytes
      ? Math.round((download.done_bytes / download.total_bytes) * 100)
      : null,
  };
}

export function whisperModelOptions(models, download = null) {
  return (models || [])
    .filter((model) => model.kind === 'whisper')
    .map((model) => {
      const { downloading, percent } = downloadMeta(download, model.id, 'model_id');
      return {
        value: model.size_id,
        label: model.name,
        engine: 'local',
        downloaded: Boolean(model.downloaded),
        downloading,
        percent,
        downloadBytes: model.approx_bytes || 0,
        badge: singleLanguageBadge(model.languages),
      };
    });
}

export function liveModelOptions(models, download = null) {
  return (models || []).map((model) => {
    const { downloading, percent } = downloadMeta(download, model.id, 'component');
    return {
      value: model.id,
      label: `Nemotron 3.5 0.6B · ${String(model.quant || '').replace('_K_M', '').replace('_0', '')}`,
      engine: 'nemotron',
      downloaded: Boolean(model.downloaded),
      downloading,
      percent,
      downloadBytes: model.download_bytes || 0,
      badge: singleLanguageBadge(model.languages),
    };
  });
}

export function groqModelOptions(values) {
  return (values || []).map((id) => ({
    value: id,
    label: id,
    engine: 'groq',
    downloaded: true,
    downloading: false,
    percent: null,
    downloadBytes: 0,
    badge: '',
  }));
}
```

Add the selection flow (uses `showLocalSetup` from the store):

```js
export async function selectTranscriptionModel(option) {
  const current = get(settings);
  const previous = {
    engine: current.engine,
    model: current.model,
    local_engine: current.local_engine,
    live_transcription: current.live_transcription,
    live_transcription_method: current.live_transcription_method,
  };
  const needsDownload = option.engine !== 'groq' && !option.downloaded;

  if (needsDownload) {
    const confirmed = await confirmDialog({
      title: t('dialog.titleDownloadModel'),
      message: t('sidebar.confirmModelDownload', {
        name: option.label,
        size: formatBytes(option.downloadBytes, t),
      }),
      confirmLabel: t('dialog.download'),
      cancelLabel: t('dialog.cancel'),
    });
    if (!confirmed) return { ok: false, handled: true, cancelled: true };
  }

  const result = await call('set_engine', option.engine, option.value);
  if (result?.needs_local_setup) {
    showLocalSetup(result.local_setup, 'selection');
    return { ok: false, handled: true, setup: true };
  }
  if (result?.ok === false) {
    showToast(result.error, 'error');
    return { ok: false, handled: true };
  }
  applyEngineResult(result);

  if (!needsDownload) return { ok: true, handled: true, downloading: false };

  try {
    const downloadCall = option.engine === 'nemotron'
      ? call('download_live_model', option.value)
      : call('download_model', `${WHISPER_ID_PREFIX}${option.value}`);
    const downloaded = await downloadCall;
    if (downloaded.ok) return { ok: true, handled: true, downloading: true };
    await revertSelection(previous);
    showToast(downloaded.error, 'error');
    return { ok: false, handled: true };
  } catch (error) {
    await revertSelection(previous);
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    return { ok: false, handled: true };
  }
}
```

with small local helpers in the same module:

```js
const WHISPER_ID_PREFIX = 'whisper-';

function applyEngineResult(result) {
  settings.update((state) => ({
    ...state,
    engine: result.engine,
    model: result.model,
    local_engine: result.local_engine ?? state.local_engine,
    live_transcription: result.live_transcription ?? state.live_transcription,
    live_transcription_method:
      result.live_transcription_method ?? state.live_transcription_method,
  }));
}

async function revertSelection(previous) {
  settings.update((state) => ({ ...state, ...previous }));
  await call('set_engine', previous.engine, previous.model);
}
```

Import `showLocalSetup` from `./store.js` at the top (it is already imported
there in the Sidebar; `local-models.js` currently imports `modelDownload,
modelsState, settings` — add `showLocalSetup`).

Replace `improveOptions` and `defaultImproveChoice`:

```js
export function improveOptions(models, liveModels, hasGroqKey) {
  const options = (models || [])
    .filter((m) => m.id?.startsWith('whisper-') && m.downloaded)
    .map((m) => ({
      engine: 'local',
      model: m.id.replace('whisper-', ''),
      label: `WhisperX · ${m.id.replace('whisper-', '')}`,
    }));
  for (const quant of liveModels || []) {
    if (!quant.downloaded) continue;
    options.push({
      engine: 'nemotron',
      model: quant.id,
      label: `Nemotron 3.5 · ${String(quant.quant || '').replace('_K_M', '').replace('_0', '')}`,
    });
  }
  if (hasGroqKey) options.push({ engine: 'groq', model: null, label: 'Groq' });
  return options;
}

export function defaultImproveChoice(choices, engine, model) {
  const list = choices || [];
  const match = list.find(
    (choice) => choice.engine === engine
      && (engine === 'groq' || choice.model === model),
  );
  return match || list[0] || null;
}
```

Add the quant rule to `modelDownloadRelevant` before the whisper branch:

```js
  if (id.startsWith('nemotron-3.5-asr-streaming')) return engine === 'nemotron';
```

- [ ] **Step 4: Update the store and dev-bridge defaults**

In `frontend/src/lib/store.js`, add to the `settings` writable:
`local_engine: 'local'` and `groq_model_values: []`.

In `frontend/src/lib/bridge.js`, mirror the same two keys in the dev fake
settings object (around line 116) and add `selectTranscriptionModel`-friendly
fakes if it defines `set_engine` already (it does).

- [ ] **Step 5: Run the tests to verify they pass**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/models.test.mjs`

Expected: PASS.

- [ ] **Step 6: Build**

Run (from `frontend/`): `npm run build`

Expected: zero errors.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/lib/local-models.js frontend/src/lib/store.js frontend/src/lib/bridge.js frontend/tests/models.test.mjs
git commit -m "feat: add unified model option helpers"
```

---

### Task 6: Dropdown icons and the unified Sidebar selector

**Files:**
- Modify: `frontend/src/components/Dropdown.svelte`
- Modify: `frontend/src/components/Sidebar.svelte`
- Modify: `frontend/src/lib/i18n/locales/nemotron-feature.js` (15 locales)
- Test: `frontend/tests/live-sidebar.test.mjs`

**Interfaces:**
- Consumes: Task 5 helpers; Task 2 `local_engine`/`groq_model_values`.
- Produces: Dropdown options accept `icon` (`'download'`|`'spinner'`),
  `badge`, `percent`; Sidebar renders Type + grouped Model and a
  two-state live control.

- [ ] **Step 1: Add the i18n keys**

In `frontend/src/lib/i18n/locales/nemotron-feature.js`, add these keys to
**all 15 locale objects** (English values shown; translate for the others,
matching each locale's existing tone):

```js
    'error.streamingNotSupported': 'Live streaming is available only with the Nemotron model.',
    'sidebar.type': 'Type',
    'sidebar.typeLocal': 'Local',
    'sidebar.typeCloud': 'Cloud',
    'sidebar.liveAlwaysOn': 'Live streaming is always on for Nemotron.',
    'sidebar.modelGroupWhisper': 'WhisperX (offline)',
    'sidebar.modelGroupNemotron': 'Nemotron (streaming)',
    'sidebar.singleLanguage': 'Only {{language}}',
```

- [ ] **Step 2: Write the failing component tests**

In `frontend/tests/live-sidebar.test.mjs`, replace the pywebview mock and
the `describe('sidebar live transcription module')` block. The new mock:

```js
dom.window.pywebview = {
  api: {
    set_engine: async (engine, model) => ({
      ok: true,
      engine,
      model: model || { local: 'medium', groq: 'whisper-large-v3-turbo', nemotron: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M' }[engine],
      local_engine: engine === 'groq' ? 'local' : engine,
      live_transcription: engine === 'nemotron',
      live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
      model_values: [],
    }),
    set_live_transcription: async (value) => ({ ok: true, value }),
    set_live_transcription_method: async (value) => ({ ok: true, value }),
    set_live_streaming_model: async (value) => ({ ok: true, value }),
    download_live_runtime: async () => ({ ok: true }),
    download_live_model: async () => ({ ok: true }),
    cancel_live_download: async () => ({ ok: true }),
  },
};
```

Reset `modelsState` and `settings` in `beforeEach` with one downloaded
Whisper size, one missing one, and one missing quant so the icons are
deterministic:

```js
beforeEach(() => {
  settingsOpen.set(false);
  desiredSettingsSection.set(null);
  settings.update((s) => ({
    ...s,
    mode: 'call',
    engine: 'local',
    model: 'medium',
    local_engine: 'local',
    groq_model_values: ['whisper-large-v3-turbo'],
    live_transcription: false,
    live_transcription_method: 'chunked',
    live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  }));
  modelsState.update((s) => ({
    ...s,
    models: [
      { id: 'whisper-small', kind: 'whisper', size_id: 'small', name: 'Whisper small', downloaded: false, approx_bytes: 480, languages: null },
      { id: 'whisper-medium', kind: 'whisper', size_id: 'medium', name: 'Whisper medium', downloaded: true, approx_bytes: 1500, languages: null },
    ],
    live_streaming: {
      ...(s.live_streaming || {}),
      models: [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M', downloaded: false, download_bytes: 495, languages: ['auto'] }],
      runtime: { ready: true, version: '1', error: null },
      download: null,
    },
  }));
});
```

Replace the old live-module tests with:

```js
describe('sidebar type and model selector', () => {
  test('renders the Type segment and the model dropdown', async () => {
    const { cleanup } = render();
    const typeButtons = [...document.querySelectorAll('.type-seg button')];
    assert.deepEqual(typeButtons.map((b) => b.textContent.trim()), ['Local', 'Cloud']);
    assert.ok(document.querySelector('#model'), 'one unified model selector');
    assert.equal(document.querySelector('#engine'), null, 'no separate engine dropdown');
    cleanup();
  });

  test('switching to Cloud selects the Groq engine', async () => {
    const calls = [];
    dom.window.pywebview.api.set_engine = async (engine, model) => {
      calls.push(['set_engine', engine, model]);
      return {
        ok: true, engine: 'groq', model: 'whisper-large-v3-turbo',
        local_engine: 'local', live_transcription: false,
        live_transcription_method: 'chunked', model_values: [],
      };
    };
    const { cleanup } = render();
    document.querySelectorAll('.type-seg button')[1].click();
    await tick();
    await tick();
    assert.deepEqual(calls, [['set_engine', 'groq', undefined]]);
    assert.equal(get(settings).engine, 'groq');
    cleanup();
  });

  test('missing local models carry a download icon; downloaded ones do not', async () => {
    const { cleanup } = render();
    document.querySelector('#model .trigger').click();
    await tick();
    const rows = [...document.querySelectorAll('#model li[role="option"]')];
    const rowFor = (text) => rows.find((row) => row.textContent.includes(text));
    assert.ok(rowFor('Whisper small').querySelector('.opt-icon'), 'missing model badged');
    assert.equal(rowFor('Whisper medium').querySelector('.opt-icon'), null, 'downloaded model clean');
    cleanup();
  });

  test('Nemotron hides the live control and states streaming is always on', async () => {
    settings.update((s) => ({
      ...s,
      engine: 'nemotron',
      model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
      live_transcription: true,
      live_transcription_method: 'streaming',
    }));
    const { cleanup } = render();
    assert.equal(document.querySelector('.live-seg'), null);
    assert.match(
      document.querySelector('.module.live .live-note').textContent,
      /always on/i,
    );
    cleanup();
  });

  test('Whisper offers Off | By chunks and chunked turns live on', async () => {
    settings.update((s) => ({
      ...s,
      engine: 'local',
      model: 'medium',
      live_transcription: false,
      live_transcription_method: 'chunked',
    }));
    const { cleanup } = render();
    const buttons = [...document.querySelectorAll('.live-seg button')];
    assert.deepEqual(buttons.map((b) => b.textContent.trim()), ['Off', 'By chunks']);
    buttons[1].click();
    await tick();
    assert.equal(get(settings).live_transcription, true);
    assert.equal(get(settings).live_transcription_method, 'chunked');
    cleanup();
  });

  test('room mode disables chunked live and shows the Call/Online hint', async () => {
    settings.update((s) => ({ ...s, mode: 'room', engine: 'local', model: 'medium' }));
    const { cleanup } = render();
    const [off, chunked] = document.querySelectorAll('.live-seg button');
    assert.equal(off.disabled, false);
    assert.equal(chunked.disabled, true);
    assert.match(document.querySelector('.live-note').textContent, /Room mode/);
    cleanup();
  });

  test('live settings link pre-selects the Transcription section', async () => {
    const { cleanup } = render();
    document.querySelector('.module.live .row-head .btn-link').click();
    await tick();
    assert.equal(get(settingsOpen), true);
    assert.equal(get(desiredSettingsSection), 'transcription');
    cleanup();
  });
});
```

Keep the `live drawer lag strip` describe block unchanged.

- [ ] **Step 3: Run the tests to verify they fail**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/live-sidebar.test.mjs`

Expected: FAIL — no `.type-seg`, `#engine` still present, three live
buttons.

- [ ] **Step 4: Extend `Dropdown.svelte`**

Add `Download, Loader2` to the lucide import. Normalize extra fields in
`items` (both group children and flat options):

```js
        ...o.options.map((child) =>
          typeof child === 'string'
            ? { value: child, label: child, disabled: false }
            : {
                value: child.value, label: child.label,
                disabled: Boolean(child.disabled),
                icon: child.icon || '', badge: child.badge || '',
                percent: child.percent ?? null,
              }
        ),
...
      : [{
          value: o.value, label: o.label, disabled: Boolean(o.disabled),
          icon: o.icon || '', badge: o.badge || '', percent: o.percent ?? null,
        }];
```

In the trigger, render the selected option's icon/badge/percent:

```svelte
    <span class="trigger-label" class:placeholder={!selected}>
      {#if selected?.icon === 'download'}<Download size={13} class="opt-icon" />{/if}
      {#if selected?.icon === 'spinner'}<Loader2 size={13} class="opt-icon spin" />{/if}
      <span class="trigger-text">{selected ? selected.label : '—'}</span>
      {#if selected?.percent != null}<span class="opt-percent">{selected.percent}%</span>{/if}
    </span>
    <span class="trigger-tail">
      {#if selected?.badge}<span class="opt-badge">{selected.badge}</span>{/if}
      <span class="chevron" class:rotated={open}><ChevronDown size={15} /></span>
    </span>
```

In list rows, render the same tail and a leading icon (reserve space so
labels align):

```svelte
            <span class="opt-label">
              {#if item.icon === 'download'}<Download size={13} class="opt-icon" />{/if}
              {#if item.icon === 'spinner'}<Loader2 size={13} class="opt-icon spin" />{/if}
              {#if !item.icon}<span class="opt-icon-space" aria-hidden="true"></span>{/if}
              <span class="opt-text">{item.label}</span>
            </span>
            <span class="opt-tail">
              {#if item.badge}<span class="opt-badge">{item.badge}</span>{/if}
              {#if item.percent != null}<span class="opt-percent">{item.percent}%</span>{/if}
              {#if item.value === value}<Check size={14} class="opt-check" />{/if}
            </span>
```

Add styles: `.opt-icon { color: var(--text-dim); flex: 0 0 auto; }`,
`.opt-icon.spin { animation: opt-spin 1s linear infinite; }`,
`.opt-badge { font-size: var(--font-size-micro); font-family: var(--font-mono); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 0 4px; color: var(--text-dim); }`,
`.opt-percent { font-family: var(--font-mono); font-size: var(--font-size-micro); color: var(--text-dim); }`,
`.opt-icon-space { width: 13px; flex: 0 0 auto; }`,
`@keyframes opt-spin { to { transform: rotate(360deg); } }`, and disable the
spin under `prefers-reduced-motion`.

- [ ] **Step 5: Rework `Sidebar.svelte`**

Imports: drop `nemotronModelOptions` and `selectWhisperModel`, add
`whisperModelOptions, liveModelOptions, groqModelOptions, selectTranscriptionModel`.
Remove the Engine dropdown and the `activeWhisperMissing` block.

Add the derived options and handlers:

```js
  $: type = m.engine === 'groq' ? 'cloud' : 'local';
  $: whisperOptions = whisperModelOptions($modelsState.models || [], $modelDownload);
  $: liveOptions = liveModelOptions(liveStreaming.models || [], liveDownload);
  $: cloudOptions = groqModelOptions(m.groq_model_values || []);

  function withIcon(option) {
    return {
      ...option,
      icon: option.downloading
        ? 'spinner'
        : (option.downloaded ? '' : 'download'),
    };
  }

  $: modelOptions = type === 'cloud'
    ? [{ label: $t('sidebar.typeCloud'), options: cloudOptions }]
    : [
        { label: $t('sidebar.modelGroupWhisper'), options: whisperOptions.map(withIcon) },
        { label: $t('sidebar.modelGroupNemotron'), options: liveOptions.map(withIcon) },
      ];

  async function setType(value) {
    if (locked || type === value) return;
    const target = value === 'cloud'
      ? 'groq'
      : (m.local_engine === 'nemotron' ? 'nemotron' : 'local');
    changeSetting('set_engine', 'engine', target);
  }

  async function changeModel(value) {
    if (modelLocked) return;
    const option = [...whisperOptions, ...liveOptions, ...cloudOptions]
      .find((candidate) => candidate.value === value);
    if (!option) return;
    await selectTranscriptionModel(option);
  }
```

Update `changeSetting` to merge the richer `set_engine` response:

```js
  async function changeSetting(method, key, value) {
    if (locked) return;
    const result = await call(method, value);
    if (result?.needs_local_setup) {
      showLocalSetup(result.local_setup, 'selection');
      return;
    }
    if (result?.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    if (key === 'mode' && value === 'room' && $settings.live_transcription) {
      showToast($t('sidebar.liveRoomWarning'), 'warn');
    }
    settings.update((current) => ({
      ...current,
      [key]: value,
      ...(result?.engine !== undefined
        ? {
            engine: result.engine,
            model: result.model,
            local_engine: result.local_engine ?? current.local_engine,
            live_transcription:
              result.live_transcription ?? current.live_transcription,
            live_transcription_method:
              result.live_transcription_method
              ?? current.live_transcription_method,
          }
        : {}),
    }));
  }
```

Replace the Engine field markup with the Type segment:

```svelte
    <div class="field">
      <span class="eyebrow">{m.engine === 'groq' ? $t('sidebar.typeCloud') : $t('sidebar.typeLocal')}</span>
      <div class="seg-control type-seg" role="group" aria-label={$t('sidebar.type')}>
        <button
          class:active={type === 'local'}
          disabled={locked}
          aria-pressed={type === 'local'}
          on:click={() => setType('local')}
        >{$t('sidebar.typeLocal')}</button>
        <button
          class:active={type === 'cloud'}
          disabled={locked}
          aria-pressed={type === 'cloud'}
          on:click={() => setType('cloud')}
        >{$t('sidebar.typeCloud')}</button>
      </div>
    </div>
```

Replace the Model field with:

```svelte
    <div class="field">
      <label class="eyebrow" for="model">{$t('sidebar.model')}</label>
      <Dropdown
        id="model"
        value={m.model}
        options={modelOptions}
        disabled={modelLocked}
        ariaLabel={$t('sidebar.model')}
        on:change={(e) => changeModel(e.detail)}
      />
    </div>
```

Delete the `activeWhisperMissing` paragraph. Replace the whole live module:

```svelte
  <section class="module live">
    <div class="row-head">
      <span class="eyebrow">{$t('settings.liveTranscription')}</span>
      <button class="btn-link" on:click={openLiveSettings} disabled={locked}>{$t('sidebar.liveSettings')}</button>
    </div>
    {#if nemotronEngine}
      <p class="hint live-note" role="note">{$t('sidebar.liveAlwaysOn')}</p>
      {#if !liveRuntimeReady}
        <div class="live-install">
          <span class="live-install-name">{$t('settings.liveRuntime')}</span>
          {#if liveDownload?.component === 'runtime' && liveDownloading}
            <span class="live-install-progress">{$t('settings.localModelsProgress', downloadProgress(liveDownload))}</span>
            <button class="btn-link" on:click={cancelLiveDownload}>{$t('settings.localModelsCancel')}</button>
          {:else}
            <button class="btn btn-primary btn-sm" on:click={downloadLiveRuntime} disabled={liveLocked}>{$t('settings.localModelsDownload')}</button>
          {/if}
        </div>
      {/if}
    {:else}
      <div class="seg-control live-seg" role="group" aria-label={$t('settings.liveMethod')}>
        <button
          class:active={!m.live_transcription}
          disabled={liveLocked}
          aria-pressed={!m.live_transcription}
          on:click={() => setLiveMode('off')}
        >{$t('sidebar.liveOff')}</button>
        <button
          class:active={m.live_transcription}
          disabled={liveLocked || isRoom}
          aria-pressed={m.live_transcription}
          on:click={() => setLiveMode('chunked')}
        >{$t('settings.liveMethodChunked')}</button>
      </div>
      {#if isRoom}
        <p class="hint warn live-note" role="note">{$t('settings.liveOnlyCall')}</p>
      {/if}
    {/if}
  </section>
```

Delete `setLiveStreamingModel`, `liveModelLabel`, `liveModelOptions`,
`activeLiveModel`, `nemotronModelValues`, `streamingModelLocked`,
`downloadLiveModel`, `FALLBACK_LIVE_MODELS`, and the now-unused
`.live-seg.two` / `.live-blocked` styles. Keep `setLiveMode`,
`downloadProgress`, `downloadLiveRuntime`, `cancelLiveDownload`.

- [ ] **Step 6: Run the tests to verify they pass**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/live-sidebar.test.mjs tests/models.test.mjs tests/i18n.test.mjs`

Expected: PASS.

- [ ] **Step 7: Build**

Run (from `frontend/`): `npm run build`

Expected: zero errors.

- [ ] **Step 8: Commit**

```bash
git add frontend/src/components/Dropdown.svelte frontend/src/components/Sidebar.svelte frontend/src/lib/i18n/locales/nemotron-feature.js frontend/tests/live-sidebar.test.mjs
git commit -m "feat: unify sidebar type and model selection"
```

---

### Task 7: Settings cleanup (management only)

**Files:**
- Modify: `frontend/src/components/SettingsDialog.svelte`
- Modify: `frontend/src/lib/i18n/locales/nemotron-feature.js`
- Test: `frontend/tests/primitives.test.mjs`

**Interfaces:**
- Consumes: nothing new.
- Produces: the Settings → Transcription live section keeps only the
  per-model note, chunk interval, and post-Stop policy; the Models section
  keeps download/delete/status with no Activate buttons.

- [ ] **Step 1: Write the failing source-contract tests**

Append to `frontend/tests/primitives.test.mjs`:

```js
describe('settings model responsibility cleanup', () => {
  const settingsSource = readFileSync(
    join(__dirname, '..', 'src', 'components', 'SettingsDialog.svelte'),
    'utf8',
  );

  test('models section offers no activation (the sidebar is the one place)', () => {
    assert.doesNotMatch(settingsSource, /activate_model/);
    assert.doesNotMatch(settingsSource, /activateLocalModel/);
    assert.doesNotMatch(settingsSource, /activateLiveModel/);
  });

  test('transcription section has no duplicated live controls', () => {
    assert.doesNotMatch(settingsSource, /set_live_transcription\b/);
    assert.doesNotMatch(settingsSource, /setLiveMethod/);
    assert.doesNotMatch(settingsSource, /setLiveStreamingModel/);
  });
});
```

(`readFileSync` and `join` are already imported in that file.)

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `frontend/`):
`node --test --test-concurrency=1 --test-name-pattern="model responsibility" tests/primitives.test.mjs`

Expected: FAIL — `activate_model`, `set_live_transcription`, and friends
are still present.

- [ ] **Step 3: Remove the duplicate live controls and activation**

In `SettingsDialog.svelte`:

1. Delete the `activateLocalModel` and `activateLiveModel` functions.
2. Delete the two Activate buttons (live models ~line 1059, Whisper models
   ~line 1391 region) and any now-unused `check` class styles.
3. In the `sectionLive` group (line ~1624), delete the
   `settings.liveTranscription` toggle card, the whole method
   `choice-card`, and the streaming-model `preference-card`; keep the
   interval card (visible for every model, with the new note) and the
   post-Stop `choice-card`. The group becomes:

```svelte
            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.sectionLive')}</span>
              <div class="notice" role="note">{$t('settings.livePerModelNote')}</div>
              <div class="preference-card panel">
                <div>
                  <strong>{$t('settings.liveInterval')}</strong>
                  <span class="hint">{$t('settings.liveIntervalDesc')}</span>
                </div>
                <div class="live-interval">
                  <input
                    type="range" min="5" max="120" step="5"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    aria-label={$t('settings.liveInterval')}
                    disabled={modelsLocked}
                  />
                  <input
                    type="number" min="1" max="600" step="1"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    class="input live-interval-num"
                    aria-label={$t('settings.liveInterval')}
                    disabled={modelsLocked}
                  />
                  <span class="live-interval-unit">{$t('summary.sec', { value: '' })}</span>
                </div>
                {#if Number(liveChunkInput) < 30}
                  <div class="notice warn live-quality-warning" role="note">
                    <strong>{$t('settings.liveIntervalQualityTitle')}</strong>
                    <span>{$t('settings.liveIntervalQualityWarning')}</span>
                  </div>
                {/if}
              </div>
              <div class="choice-card panel" role="radiogroup" aria-label={$t('settings.postStop')}>
                <strong>{$t('settings.postStop')}</strong>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'ask'} on:change={() => setPostStopTranscription('ask')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAsk')}</b><small class="hint">{$t('settings.postStopAskDesc')}</small></span>
                </label>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'auto_improve'} on:change={() => setPostStopTranscription('auto_improve')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopAuto')}</b><small class="hint">{$t('settings.postStopAutoDesc')}</small></span>
                </label>
                <label class="check-row multi">
                  <input type="radio" checked={effectivePostStop === 'keep_quick'} on:change={() => setPostStopTranscription('keep_quick')} disabled={modelsLocked} />
                  <span><b>{$t('settings.postStopKeep')}</b><small class="hint">{$t('settings.postStopKeepDesc')}</small></span>
                </label>
              </div>
            </div>
```

4. Remove the now-unused `setLiveTranscription`, `setLiveMethod`, and
   `setLiveStreamingModel` functions, the `streamingModelOptions` derived
   value, and the `isRoom`-only `settings.liveOnlyCall` hint if nothing
   else references it. Keep `effectivePostStop`, `setPostStopTranscription`,
   and the interval setter.

- [ ] **Step 4: Add the explanatory i18n key**

In `nemotron-feature.js`, add to all 15 locales (English shown):

```js
    'settings.livePerModelNote': 'Nemotron always streams live. Whisper and Groq can run live in chunks or stay off; the model in the sidebar decides.',
```

- [ ] **Step 5: Run the tests to verify they pass**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/primitives.test.mjs tests/i18n.test.mjs`

Expected: PASS.

- [ ] **Step 6: Build**

Run (from `frontend/`): `npm run build`

Expected: zero errors. If Svelte reports unused variables, remove them.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/SettingsDialog.svelte frontend/src/lib/i18n/locales/nemotron-feature.js frontend/tests/primitives.test.mjs
git commit -m "feat: make settings model management-only"
```

---

### Task 8: Improve dialog with Nemotron quants and honest limits

**Files:**
- Modify: `frontend/src/components/ImproveTranscriptDialog.svelte`
- Modify: `frontend/src/components/TranscriptView.svelte`
- Modify: `frontend/src/lib/i18n/locales/nemotron-feature.js`
- Test: `frontend/tests/models.test.mjs`

**Interfaces:**
- Consumes: Task 5 `improveOptions`/`defaultImproveChoice`; Task 4 backend
  acceptance and `error.nemotronNoDiarization`.
- Produces: the dialog disables glossary and speaker separation when a
  Nemotron choice is selected; `TranscriptView` feeds live quants into the
  picker.

- [ ] **Step 1: Write the failing test update**

In `frontend/tests/models.test.mjs`, the Task 5 tests already cover the new
`improveOptions`/`defaultImproveChoice`. Add one component-level assertion
by extracting the gating rule into a pure exported helper in
`ImproveTranscriptDialog.svelte`'s module — export it from
`local-models.js` instead so it is testable:

Add to `local-models.js`:

```js
// The Improve dialog disables the two features the Nemotron offline replay
// cannot honour: glossary prompts and diarization.
export function improveChoiceCapabilities(choice) {
  const nemotron = choice?.engine === 'nemotron';
  return { glossary: !nemotron, diarization: !nemotron };
}
```

Add to `frontend/tests/models.test.mjs`:

```js
const { improveChoiceCapabilities } = await import('../src/lib/local-models.js');

describe('improveChoiceCapabilities', () => {
  test('Nemotron disables glossary and diarization; others keep both', () => {
    assert.deepEqual(improveChoiceCapabilities({ engine: 'nemotron' }), {
      glossary: false, diarization: false,
    });
    assert.deepEqual(improveChoiceCapabilities({ engine: 'local' }), {
      glossary: true, diarization: true,
    });
    assert.deepEqual(improveChoiceCapabilities({ engine: 'groq' }), {
      glossary: true, diarization: true,
    });
    assert.deepEqual(improveChoiceCapabilities(null), {
      glossary: true, diarization: true,
    });
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run (from `frontend/`):
`node --test --test-concurrency=1 --test-name-pattern="improveChoiceCapabilities" tests/models.test.mjs`

Expected: FAIL — helper not exported.

- [ ] **Step 3: Implement the helper and wire the dialog**

Add `improveChoiceCapabilities` to `local-models.js` as above.

In `ImproveTranscriptDialog.svelte`:

- Remove `activeWhisper` prop and the fourth argument to
  `defaultImproveChoice`, and apply the same reset when the dialog opens on
  a Nemotron default:

```js
    const fallback = defaultImproveChoice(improveChoices, engine, model);
    selectedEngine = fallback?.engine ?? null;
    selectedModel = fallback?.model ?? null;
    if (fallback?.engine === 'nemotron') {
      glossaryMode = 'none';
      withDiarization = false;
    }
```

- Update the engine card so it can name Nemotron, and resolve the effective
  model from the settings `model` (the quant) instead of `activeWhisper`:

```js
  $: cardEngine = selectedEngine ?? engine;
  $: cardModel = selectedEngine === 'groq'
    ? (engine === 'groq' ? model : null)
    : (selectedEngine === 'local' ? selectedModel : model);
```

and in the card line:

```svelte
        <span class="hint">{cardEngine === 'groq'
          ? $t('engine.groq')
          : cardEngine === 'nemotron'
            ? $t('engine.nemotron')
            : $t('engine.local')} · {cardModel || '—'} · {language}</span>
```

- Import and derive the capabilities:

```js
  import { defaultImproveChoice, improveChoiceCapabilities } from '../lib/local-models.js';
  $: capabilities = improveChoiceCapabilities({ engine: selectedEngine ?? engine });
```

- Replace the inline radio assignment with an event-driven reset, so
  selecting a Nemotron choice clears the features it cannot honour:

```js
  function selectChoice(choice) {
    selectedEngine = choice.engine;
    selectedModel = choice.model;
    if (choice.engine === 'nemotron') {
      glossaryMode = 'none';
      withDiarization = false;
    }
  }
```

Bind that to the radio inputs:

```svelte
                on:change={() => selectChoice(choice)}
```

- Disable the glossary fieldset when `!capabilities.glossary` and show the
  note; disable the diarization checkbox when `!capabilities.diarization`:

```svelte
      <fieldset disabled={!capabilities.glossary}>
        <legend>{$t('improve.glossary')}</legend>
        ...
        {#if !capabilities.glossary}
          <p class="hint">{$t('improve.nemotronGlossaryNote')}</p>
        {/if}
      </fieldset>
```

and for the diarization label add
`{#if !capabilities.diarization}<small class="hint">{$t('improve.nemotronDiarizationNote')}</small>{/if}`.

- In `TranscriptView.svelte`, pass the live quants and drop the removed
  prop:

```js
  $: improveChoices = improveOptions(
    $modelsState.models,
    $modelsState.live_streaming?.models || [],
    Boolean($localSetup.has_groq_key),
  );
...
    {improveChoices}
    {diarizationAvailable}
```

- Add the i18n keys to all 15 locales in `nemotron-feature.js`:

```js
    'improve.nemotronGlossaryNote': 'Nemotron does not apply the glossary. Choose Whisper or Groq for terminology accuracy.',
    'improve.nemotronDiarizationNote': 'Nemotron cannot separate speakers; for a Room meeting choose Whisper.',
```

- [ ] **Step 4: Run the tests to verify they pass**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/models.test.mjs tests/i18n.test.mjs`

Expected: PASS.

- [ ] **Step 5: Build**

Run (from `frontend/`): `npm run build`

Expected: zero errors.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/ImproveTranscriptDialog.svelte frontend/src/components/TranscriptView.svelte frontend/src/lib/local-models.js frontend/src/lib/i18n/locales/nemotron-feature.js frontend/tests/models.test.mjs
git commit -m "feat: offer nemotron quant improves"
```

---

### Task 9: Docs, version bump, and full verification

**Files:**
- Modify: `config.py` (`APP_VERSION`)
- Modify: `README.md`, `AGENTS.md`, `ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`

**Interfaces:**
- Consumes: every task above.
- Produces: accurate docs and a single version increment.

- [ ] **Step 1: Bump the version**

`config.py`: `APP_VERSION = "0.1.0-alpha.196"`. Update the README "Current
release" line and the AGENTS.md release note to the same string.

- [ ] **Step 2: Update the docs in the same commit**

- `ARCHITECTURE.md`: replace the "Three engines" selection wording with the
  model-responsibility rule (Local → Whisper chunked / Nemotron streaming,
  Cloud → Groq chunked), note the Type → Model sidebar flow, and the
  Nemotron Improve replay.
- `FRONTEND.md`: update the Sidebar entry (Type segment, unified grouped
  Model with download/language icons), `Dropdown.svelte` option shape,
  `local-models.js` helper list, initial-state additions
  (`local_engine`, `groq_model_values`), Settings cleanup, Improve dialog
  gating.
- `BACKEND.md`: add `local_engine` and load-time normalization, the
  bridge coupling rules and `error.streamingNotSupported`, the
  `improve_transcript` Nemotron override + `result_quality`, and
  `ModelInfo.languages`.
- `README.md`: describe the simplified selection; refresh test counts if
  the suite size changed.
- `AGENTS.md`: update the feature paragraph and test counts if changed.

- [ ] **Step 3: Run the full backend suite**

Run: `.venv\Scripts\python.exe -m pytest tests/ -v`

Expected: PASS. Update README/AGENTS test counts if the number changed.

- [ ] **Step 4: Run the full frontend suite and build**

Run (from `frontend/`):
`node --test --test-concurrency=1 tests/calendar.test.mjs tests/compiled-lock.test.mjs tests/contrast.test.mjs tests/dedupe.test.mjs tests/exit-dialog.test.mjs tests/glossary.test.mjs tests/guide.test.mjs tests/i18n.test.mjs tests/live-qa.test.mjs tests/live-sidebar.test.mjs tests/messages.test.mjs tests/models.test.mjs tests/participation.test.mjs tests/primitives.test.mjs tests/progress.test.mjs tests/recorder.test.mjs tests/speaker.test.mjs tests/transcription.test.mjs`

then `npm run build`.

Expected: all PASS, zero build errors.

- [ ] **Step 5: Manual smoke (document the result in the commit body)**

Launch the app and verify: Type toggles Local/Cloud; the model list groups
WhisperX and Nemotron with a download arrow on missing models that vanishes
after download; selecting Nemotron hides the live segment and states
always-on; selecting Whisper offers Off/Chunks; Settings → Transcription no
longer shows the duplicated live controls; Improve offers the downloaded
quant and disables glossary/separation with the notes.

- [ ] **Step 6: Commit**

```bash
tools/review.sh
git add config.py README.md AGENTS.md ARCHITECTURE.md FRONTEND.md BACKEND.md
git commit -m "docs: document model selection simplification (alpha.196)"
```

---

## Self-review notes (already applied)

- Spec coverage: Type → one model (Tasks 5–6), icons/badges (Tasks 3, 5, 6),
  live responsibility rules (Tasks 1, 2, 6), Improve with quants (Tasks 4,
  8), Settings cleanup (Task 7), silent migration (Task 1), docs/version
  (Task 9).
- Type consistency: `local_engine`, `groq_model_values`, `result_quality`,
  `LOCAL_ENGINE_KEYS`, `selectTranscriptionModel`,
  `improveChoiceCapabilities`, `whisperModelOptions`, `liveModelOptions`,
  `groqModelOptions`, `modelEngineFor`, `singleLanguageBadge` are each
  defined once and referenced with the same names in later tasks.
- No placeholders: every code step carries the code to write or the exact
  deletion/markup to apply.
