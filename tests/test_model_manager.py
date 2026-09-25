from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import ModuleType

import model_manager


def _mark_complete(repo_cache: Path, commit: str = "rev1") -> None:
    snap = repo_cache / "snapshots" / commit
    refs = repo_cache / "refs"
    refs.mkdir(parents=True, exist_ok=True)
    (refs / "main").write_text(commit, encoding="utf-8")
    files = [
        {
            "path": path.relative_to(snap).as_posix(),
            "size": path.stat().st_size,
        }
        for path in snap.rglob("*")
        if path.is_file()
    ]
    (repo_cache / model_manager.COMPLETE_MARKER).write_text(
        json.dumps({"version": 1, "commit": commit, "files": files}),
        encoding="utf-8",
    )


def _make_whisper_cache(
    cache: Path,
    size: str,
    payload: bytes = b"x" * 10,
    *,
    marker: bool = True,
) -> Path:
    repo = model_manager.whisper_cache_dir(cache, size)
    snap = repo / "snapshots" / "rev1"
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "model.bin").write_bytes(payload)
    (snap / "config.json").write_bytes(b"{}")
    (snap / "tokenizer.json").write_bytes(b"{}")
    (snap / "vocabulary.json").write_bytes(b"{}")
    refs = repo / "refs"
    refs.mkdir()
    (refs / "main").write_text("rev1", encoding="utf-8")
    if marker:
        _mark_complete(repo)
    return repo


def _make_pyannote_cache(
    cache: Path, monkeypatch=None, *, monkeypatch_major: int = 3
) -> list[Path]:
    """Build a complete pyannote cache for the required repo set.

    ``monkeypatch_major`` pins the pyannote major the probe reports, so the
    fixture is immune to the ambient venv: pass 3 for the classic repos, 4
    to also fetch community-1. ``monkeypatch`` is the pytest fixture (needed
    to install the pin); optional only so legacy callers can omit it when
    they already pin the probe themselves.
    """
    if monkeypatch is not None:
        monkeypatch.setattr(
            model_manager, "pyannote_stack_major", lambda: monkeypatch_major
        )
    repos = []
    for name in model_manager.required_pyannote_repos():
        repo = cache / "hub" / f"models--{name.replace('/', '--')}"
        snap = repo / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "config.yaml").write_bytes(b"a: 1")
        _mark_complete(repo)
        repos.append(repo)
    return repos


def test_catalog_covers_all_whisper_sizes_and_pyannote():
    ids = {m.id for m in model_manager.MODEL_CATALOG}
    assert ids == {"whisper-small", "whisper-medium", "whisper-large-v3-turbo", "whisper-large-v3", "pyannote-3.1"}
    whisper = [m for m in model_manager.MODEL_CATALOG if m.kind == "whisper"]
    assert {m.size_id for m in whisper} == {"small", "medium", "large-v3-turbo", "large-v3"}
    for m in model_manager.MODEL_CATALOG:
        assert m.approx_bytes > 0
        assert m.name and m.desc_key and m.repo


def test_find_model_roundtrip():
    assert model_manager.find_model("whisper-medium").size_id == "medium"
    assert model_manager.find_model("pyannote-3.1").kind == "pyannote"
    assert model_manager.find_model("nope") is None


def test_is_whisper_downloaded_checks_required_files_and_marker(tmp_path):
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False
    partial = model_manager.whisper_cache_dir(tmp_path, "small")
    snap = partial / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"partial")
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False

    _make_whisper_cache(tmp_path, "small", marker=False)
    assert model_manager.is_whisper_downloaded("small", tmp_path) is True
    (partial / model_manager.COMPLETE_MARKER).write_text(
        json.dumps({"version": 1, "complete": False}), encoding="utf-8"
    )
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False
    assert model_manager.is_whisper_downloaded("medium", tmp_path) is False


def test_is_pyannote_downloaded_requires_all_repos(tmp_path, monkeypatch):
    assert model_manager.is_pyannote_downloaded(tmp_path) is False
    repos = _make_pyannote_cache(tmp_path, monkeypatch, monkeypatch_major=3)
    assert model_manager.is_pyannote_downloaded(tmp_path) is True
    (repos[0] / "snapshots" / "rev1" / "config.yaml").write_bytes(b"truncated")
    assert model_manager.is_pyannote_downloaded(tmp_path) is False


def test_is_pyannote_downloaded_v4_requires_community1(tmp_path, monkeypatch):
    """A complete v3 cache must NOT count as installed on a v4 stack.

    pyannote 4.0.7 resolves speaker-diarization-3.1 to community-1, so with
    only the v3 dirs present the check has to say "not downloaded" — the
    Settings tab must offer the community-1 download, not silently pass.
    """
    monkeypatch.setattr(model_manager, "pyannote_stack_major", lambda: 4)
    for name in model_manager.PYANNOTE_REPOS:
        repo = tmp_path / "hub" / f"models--{name.replace('/', '--')}"
        snap = repo / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "config.yaml").write_bytes(b"a: 1")
        _mark_complete(repo)
    assert model_manager.is_pyannote_downloaded(tmp_path) is False

    # Adding community-1 completes the v4 requirement set.
    repo = (
        tmp_path / "hub"
        / "models--pyannote--speaker-diarization-community-1"
    )
    snap = repo / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    (snap / "config.yaml").write_bytes(b"a: 1")
    _mark_complete(repo)
    assert model_manager.is_pyannote_downloaded(tmp_path) is True


def test_dir_bytes_skips_symlinks_and_missing(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"12345")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.bin").write_bytes(b"123")
    assert model_manager.dir_bytes(tmp_path) == 5 + 3
    assert model_manager.dir_bytes(tmp_path / "missing") == 0


def test_scan_models_reports_state_and_total(tmp_path):
    target = _make_whisper_cache(tmp_path, "medium", b"y" * 100)
    (tmp_path / "torch").mkdir()
    (tmp_path / "torch" / "vad.bin").write_bytes(b"z" * 50)

    snapshot = model_manager.scan_models(tmp_path)

    by_id = {m["id"]: m for m in snapshot["models"]}
    assert by_id["whisper-medium"]["downloaded"] is True
    assert by_id["whisper-medium"]["disk_bytes"] == model_manager.dir_bytes(target)
    assert by_id["whisper-small"]["downloaded"] is False
    assert by_id["whisper-small"]["disk_bytes"] == 0
    assert by_id["pyannote-3.1"]["downloaded"] is False
    assert snapshot["total_bytes"] == model_manager.dir_bytes(tmp_path)
    assert snapshot["cache_path"] == str(tmp_path)


def test_model_state_serializes_declared_languages(tmp_path):
    single = model_manager.ModelInfo(
        id="whisper-single",
        kind="whisper",
        repo="example/single",
        size_id="small",
        approx_bytes=1,
        speed=1,
        accuracy=1,
        desc_key="settings.localModelsDescWhisperSmall",
        name="Single language",
        languages=("en",),
    )
    assert model_manager._model_state(single, tmp_path)["languages"] == ["en"]

    all_languages = model_manager.ModelInfo(
        id="whisper-all",
        kind="whisper",
        repo="example/all",
        size_id="small",
        approx_bytes=1,
        speed=1,
        accuracy=1,
        desc_key="settings.localModelsDescWhisperSmall",
        name="All languages",
    )
    assert model_manager._model_state(all_languages, tmp_path)["languages"] is None


import pytest


def test_model_error_carries_reason():
    err = model_manager.ModelError("active")
    assert err.reason == "active"


def test_delete_whisper_model_removes_dir_and_evicts_pool(tmp_path, monkeypatch):
    target = _make_whisper_cache(tmp_path, "small", b"x" * 42)
    expected_freed = model_manager.dir_bytes(target)
    evicted = []
    monkeypatch.setattr(
        "transcribe.engine_pool.clear_engine_cache", lambda: evicted.append(True)
    )

    freed = model_manager.delete_model("whisper-small", active_whisper="medium", cache=tmp_path)

    assert freed == expected_freed
    assert not target.exists()
    assert evicted == [True]


def test_delete_active_whisper_model_is_refused(tmp_path):
    _make_whisper_cache(tmp_path, "medium")
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.delete_model("whisper-medium", active_whisper="medium", cache=tmp_path)
    assert excinfo.value.reason == "active"


def test_delete_unknown_model_is_refused(tmp_path):
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.delete_model("whisper-tiny", active_whisper="medium", cache=tmp_path)
    assert excinfo.value.reason == "not_found"


def test_delete_pyannote_removes_all_repos_and_resets_cache(tmp_path, monkeypatch):
    repos = _make_pyannote_cache(tmp_path, monkeypatch, monkeypatch_major=3)
    expected_freed = sum(model_manager.dir_bytes(repo) for repo in repos)
    import diarize.pyannote_diar as pyannote_diar

    monkeypatch.setattr(pyannote_diar, "_CACHE", object())

    freed = model_manager.delete_model("pyannote-3.1", active_whisper="medium", cache=tmp_path)

    assert freed == expected_freed
    assert model_manager.is_pyannote_downloaded(tmp_path) is False
    assert pyannote_diar._CACHE is None


def test_clear_all_removes_active_whisper_too(tmp_path, monkeypatch):
    small = _make_whisper_cache(tmp_path, "small", b"a" * 10)
    medium = _make_whisper_cache(tmp_path, "medium", b"b" * 20)
    expected_freed = model_manager.dir_bytes(small) + model_manager.dir_bytes(medium)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    freed = model_manager.clear_all_models(cache=tmp_path)

    assert freed == expected_freed
    assert model_manager.is_whisper_downloaded("medium", tmp_path) is False
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False


import threading

import requests


class _Resp:
    def __init__(self, payload=None, status=200, chunks=(), headers=None, link=""):
        self._payload = payload
        self.status_code = status
        self._chunks = chunks
        self.headers = headers or {}
        if link:
            self.headers["Link"] = link

    def raise_for_status(self):
        if self.status_code >= 400:
            exc = requests.exceptions.HTTPError(response=self)
            raise exc

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield from self._chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_requests(monkeypatch, commit_resp, tree_resp, file_chunks):
    state = {"get": []}

    def fake_get(url, **kwargs):
        state["get"].append((url, kwargs))
        if "/revision/main" in url:
            return commit_resp
        if "/tree/main" in url:
            return tree_resp
        return _Resp(chunks=file_chunks, headers={"Content-Length": str(sum(len(c) for c in file_chunks))})

    monkeypatch.setattr(model_manager.requests, "get", fake_get)
    return state


def _tree(files):
    return _Resp(payload=[{"type": "file", "path": p, "size": s} for p, s in files])


def test_download_whisper_writes_cache_layout_and_refs(monkeypatch, tmp_path):
    state = _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "abc123"}),
        _tree([
            ("config.json", 5),
            ("model.bin", 5),
            ("tokenizer.json", 5),
            ("vocabulary.json", 5),
        ]),
        [b"hello"],
    )

    model_manager.download_model("whisper-small", cache=tmp_path)

    repo = tmp_path / "models--Systran--faster-whisper-small"
    assert (repo / "refs" / "main").read_text(encoding="utf-8") == "abc123"
    snap = repo / "snapshots" / "abc123"
    assert (snap / "config.json").read_bytes() == b"hello"
    assert (snap / "model.bin").read_bytes() == b"hello"
    assert model_manager.is_whisper_downloaded("small", tmp_path) is True
    marker = json.loads(
        (repo / model_manager.COMPLETE_MARKER).read_text(encoding="utf-8")
    )
    assert marker["commit"] == "abc123"
    assert {item["path"] for item in marker["files"]} == {
        "config.json", "model.bin", "tokenizer.json", "vocabulary.json",
    }
    urls = [u for u, _ in state["get"]]
    assert any("/revision/main" in u for u in urls)
    assert any("/tree/main" in u for u in urls)
    assert any(u.endswith("/resolve/main/model.bin") for u in urls)


def test_download_pyannote_requires_token(tmp_path):
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("pyannote-3.1", token="", cache=tmp_path)
    assert excinfo.value.reason == "no_token"


def test_download_pyannote_uses_hub_subdir_and_token(monkeypatch, tmp_path):
    state = _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "rev1"}),
        _tree([("config.yaml", 2)]),
        [b"py"],
    )

    model_manager.download_model("pyannote-3.1", token="hf_x", cache=tmp_path)

    for repo in model_manager.PYANNOTE_REPOS:
        d = tmp_path / "hub" / f"models--{repo.replace('/', '--')}"
        assert (d / "refs" / "main").read_text(encoding="utf-8") == "rev1"
        assert (d / "snapshots" / "rev1" / "config.yaml").read_bytes() == b"py"
        assert (d / model_manager.COMPLETE_MARKER).is_file()
    authed = [k for _, k in state["get"] if k.get("headers", {}).get("Authorization") == "Bearer hf_x"]
    assert authed, "every request must carry the HF bearer token"


def test_progress_callback_receives_cumulative_bytes(monkeypatch, tmp_path):
    _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "r"}),
        _tree([("model.bin", 6)]),
        [b"ab", b"cd", b"ef"],
    )
    ticks = []
    model_manager.download_model(
        "whisper-small", cache=tmp_path, progress=lambda d, t: ticks.append((d, t))
    )

    assert ticks[-1] == (6, 6)
    assert all(done <= total for done, total in ticks)


def test_size_mismatch_keeps_managed_download_incomplete(monkeypatch, tmp_path):
    _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "r"}),
        _tree([("model.bin", 6)]),
        [b"short"],
    )

    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path)

    assert excinfo.value.reason == "network"
    repo = model_manager.whisper_cache_dir(tmp_path, "small")
    assert (repo / model_manager.COMPLETE_MARKER).is_file()
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False


def test_download_rejects_repository_path_traversal(monkeypatch, tmp_path):
    _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "r"}),
        _tree([("../../escape.bin", 1)]),
        [b"x"],
    )

    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path)

    assert excinfo.value.reason == "failed"
    assert not model_manager.whisper_cache_dir(tmp_path, "small").exists()


def test_cancel_event_aborts_and_cleans_partial(monkeypatch, tmp_path):
    cancel = threading.Event()
    cancel.set()
    _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "r"}),
        _tree([("model.bin", 4)]),
        [b"ab"],
    )

    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path, cancel=cancel)

    assert excinfo.value.reason == "cancelled"
    assert not (tmp_path / "models--Systran--faster-whisper-small").exists()


def test_http_403_maps_to_gated(monkeypatch, tmp_path):
    monkeypatch.setattr(
        model_manager.requests, "get", lambda *a, **k: _Resp(status=403)
    )
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path)
    assert excinfo.value.reason == "gated"


def test_http_401_maps_to_no_token(monkeypatch, tmp_path):
    monkeypatch.setattr(
        model_manager.requests, "get", lambda *a, **k: _Resp(status=401)
    )
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path)
    assert excinfo.value.reason == "no_token"


def test_connection_error_maps_to_network(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(model_manager.requests, "get", boom)
    with pytest.raises(model_manager.ModelError) as excinfo:
        model_manager.download_model("whisper-small", cache=tmp_path)
    assert excinfo.value.reason == "network"


def test_offline_hf_injects_managed_cache_and_restores(monkeypatch, tmp_path):
    import huggingface_hub

    seen = {"sd": [], "dl": []}

    def fake_snapshot(*args, **kwargs):
        seen["sd"].append(kwargs)
        return "sd"

    def fake_download(*args, **kwargs):
        seen["dl"].append(kwargs)
        return "dl"

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)
    orig_sd = huggingface_hub.snapshot_download
    orig_dl = huggingface_hub.hf_hub_download
    direct_owner = ModuleType("pyannote.audio.core.pipeline")
    direct_owner.hf_hub_download = orig_dl
    monkeypatch.setitem(sys.modules, "pyannote.audio.core.pipeline", direct_owner)

    with model_manager.offline_hf(tmp_path):
        huggingface_hub.snapshot_download("repo")
        huggingface_hub.hf_hub_download("repo", "f")
        direct_owner.hf_hub_download("repo", "aliased")

    assert all(call["local_files_only"] is True for call in seen["sd"])
    assert all(call["local_files_only"] is True for call in seen["dl"])
    assert all(call["cache_dir"] == str(tmp_path) for call in seen["sd"])
    assert all(call["cache_dir"] == str(tmp_path) for call in seen["dl"])
    assert len(seen["dl"]) == 2
    assert huggingface_hub.snapshot_download is orig_sd
    assert huggingface_hub.hf_hub_download is orig_dl
    assert direct_owner.hf_hub_download is orig_dl


def test_configure_model_cache_environment_overrides_parent_values(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("HF_HOME", "parent-hf")
    monkeypatch.setenv("TORCH_HOME", "parent-torch")
    monkeypatch.setenv("PYANNOTE_CACHE", "parent-pyannote")

    model_manager.configure_model_cache_environment(tmp_path)

    assert os.environ["HF_HOME"] == str(tmp_path)
    assert os.environ["TORCH_HOME"] == str(tmp_path / "torch")
    assert os.environ["PYANNOTE_CACHE"] == str(tmp_path / "hub")


def test_scan_models_exposes_languages_for_every_model(tmp_path):
    snapshot = model_manager.scan_models(tmp_path)

    whisper = [m for m in snapshot["models"] if m["kind"] == "whisper"]
    assert whisper, "catalog must contain whisper entries"
    assert all("languages" in model for model in snapshot["models"])
    # Multilingual models leave it None so the UI shows no badge.
    assert all(model["languages"] is None for model in whisper)
