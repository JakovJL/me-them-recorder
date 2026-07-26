from __future__ import annotations

from pathlib import Path

import model_manager


def _make_whisper_cache(cache: Path, size: str, payload: bytes = b"x" * 10) -> Path:
    snap = cache / f"models--Systran--faster-whisper-{size}" / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(payload)
    (snap / "config.json").write_bytes(b"{}")
    return cache / f"models--Systran--faster-whisper-{size}"


def test_catalog_covers_all_whisper_sizes_and_pyannote():
    ids = {m.id for m in model_manager.MODEL_CATALOG}
    assert ids == {"whisper-small", "whisper-medium", "whisper-large-v3", "pyannote-3.1"}
    whisper = [m for m in model_manager.MODEL_CATALOG if m.kind == "whisper"]
    assert {m.size_id for m in whisper} == {"small", "medium", "large-v3"}
    for m in model_manager.MODEL_CATALOG:
        assert m.approx_bytes > 0
        assert m.name and m.desc_key and m.repo


def test_find_model_roundtrip():
    assert model_manager.find_model("whisper-medium").size_id == "medium"
    assert model_manager.find_model("pyannote-3.1").kind == "pyannote"
    assert model_manager.find_model("nope") is None


def test_is_whisper_downloaded_checks_model_bin(tmp_path):
    assert model_manager.is_whisper_downloaded("small", tmp_path) is False
    _make_whisper_cache(tmp_path, "small")
    assert model_manager.is_whisper_downloaded("small", tmp_path) is True
    assert model_manager.is_whisper_downloaded("medium", tmp_path) is False


def test_is_pyannote_downloaded_requires_all_repos(tmp_path):
    assert model_manager.is_pyannote_downloaded(tmp_path) is False
    hub = tmp_path / "hub"
    for repo in model_manager.PYANNOTE_REPOS:
        snap = hub / f"models--{repo.replace('/', '--')}" / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "config.yaml").write_bytes(b"a: 1")
    assert model_manager.is_pyannote_downloaded(tmp_path) is True


def test_dir_bytes_skips_symlinks_and_missing(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"12345")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.bin").write_bytes(b"123")
    assert model_manager.dir_bytes(tmp_path) == 5 + 3
    assert model_manager.dir_bytes(tmp_path / "missing") == 0


def test_scan_models_reports_state_and_total(tmp_path):
    _make_whisper_cache(tmp_path, "medium", b"y" * 100)
    (tmp_path / "torch").mkdir()
    (tmp_path / "torch" / "vad.bin").write_bytes(b"z" * 50)

    snapshot = model_manager.scan_models(tmp_path)

    by_id = {m["id"]: m for m in snapshot["models"]}
    assert by_id["whisper-medium"]["downloaded"] is True
    assert by_id["whisper-medium"]["disk_bytes"] == 102
    assert by_id["whisper-small"]["downloaded"] is False
    assert by_id["whisper-small"]["disk_bytes"] == 0
    assert by_id["pyannote-3.1"]["downloaded"] is False
    assert snapshot["total_bytes"] == 152
    assert snapshot["cache_path"] == str(tmp_path)


import pytest


def test_model_error_carries_reason():
    err = model_manager.ModelError("active")
    assert err.reason == "active"


def test_delete_whisper_model_removes_dir_and_evicts_pool(tmp_path, monkeypatch):
    target = _make_whisper_cache(tmp_path, "small", b"x" * 42)
    evicted = []
    monkeypatch.setattr(
        "transcribe.engine_pool.clear_engine_cache", lambda: evicted.append(True)
    )

    freed = model_manager.delete_model("whisper-small", active_whisper="medium", cache=tmp_path)

    assert freed == 44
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
    hub = tmp_path / "hub"
    for repo in model_manager.PYANNOTE_REPOS:
        snap = hub / f"models--{repo.replace('/', '--')}" / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "model.bin").write_bytes(b"p" * 7)
    import diarize.pyannote_diar as pyannote_diar

    monkeypatch.setattr(pyannote_diar, "_CACHE", object())

    freed = model_manager.delete_model("pyannote-3.1", active_whisper="medium", cache=tmp_path)

    assert freed == 21
    assert model_manager.is_pyannote_downloaded(tmp_path) is False
    assert pyannote_diar._CACHE is None


def test_clear_all_keeps_active_whisper(tmp_path, monkeypatch):
    _make_whisper_cache(tmp_path, "small", b"a" * 10)
    _make_whisper_cache(tmp_path, "medium", b"b" * 20)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    freed = model_manager.clear_all_models(active_whisper="medium", cache=tmp_path)

    assert freed == 12
    assert model_manager.is_whisper_downloaded("medium", tmp_path) is True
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
        _tree([("config.json", 2), ("model.bin", 5)]),
        [b"hello"],
    )

    model_manager.download_model("whisper-small", cache=tmp_path)

    repo = tmp_path / "models--Systran--faster-whisper-small"
    assert (repo / "refs" / "main").read_text(encoding="utf-8") == "abc123"
    snap = repo / "snapshots" / "abc123"
    assert (snap / "config.json").read_bytes() == b"hello"
    assert (snap / "model.bin").read_bytes() == b"hello"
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
        _tree([("config.yaml", 3)]),
        [b"py"],
    )

    model_manager.download_model("pyannote-3.1", token="hf_x", cache=tmp_path)

    for repo in model_manager.PYANNOTE_REPOS:
        d = tmp_path / "hub" / f"models--{repo.replace('/', '--')}"
        assert (d / "refs" / "main").read_text(encoding="utf-8") == "rev1"
        assert (d / "snapshots" / "rev1" / "config.yaml").read_bytes() == b"py"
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


def test_offline_hf_injects_local_files_only_and_restores(monkeypatch):
    import huggingface_hub

    seen = {}
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda *a, **k: seen.setdefault("sd", k) or "sd")
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda *a, **k: seen.setdefault("dl", k) or "dl")
    orig_sd = huggingface_hub.snapshot_download
    orig_dl = huggingface_hub.hf_hub_download

    with model_manager.offline_hf():
        huggingface_hub.snapshot_download("repo")
        huggingface_hub.hf_hub_download("repo", "f")

    assert seen["sd"]["local_files_only"] is True
    assert seen["dl"]["local_files_only"] is True
    assert huggingface_hub.snapshot_download is orig_sd
    assert huggingface_hub.hf_hub_download is orig_dl
