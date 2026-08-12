from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import live_model_manager


class _Response:
    def __init__(self, payload: bytes, *, status_code: int = 200, url: str = "https://cdn.test/model"):
        self.payload = payload
        self.status_code = status_code
        self.url = url

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield self.payload

    def close(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def _small_catalog(monkeypatch, payload: bytes = b"gguf"):
    info = live_model_manager.LiveModelInfo(
        id="test-Q4",
        family="test",
        quant="Q4",
        filename="test.gguf",
        url="https://example.test/test.gguf",
        sha256=hashlib.sha256(payload).hexdigest(),
        download_bytes=len(payload),
        languages=("auto", "en"),
        streaming=True,
        timestamps="word",
        runtime_protocol=1,
        license="test",
        speed=3,
        accuracy=1,
    )
    monkeypatch.setattr(live_model_manager, "LIVE_MODEL_CATALOG", (info,))
    return info


def test_catalog_has_pinned_q4_q5_q8_entries():
    assert {item.quant for item in live_model_manager.LIVE_MODEL_CATALOG} == {
        "Q4_K_M",
        "Q5_K_M",
        "Q8_0",
    }
    assert all(len(item.sha256) == 64 for item in live_model_manager.LIVE_MODEL_CATALOG)
    assert all(item.download_bytes > 400_000_000 for item in live_model_manager.LIVE_MODEL_CATALOG)


def test_snapshot_requires_complete_marker(monkeypatch, tmp_path):
    info = _small_catalog(monkeypatch)
    path = tmp_path / info.filename
    path.write_bytes(b"gguf")

    assert live_model_manager.snapshot(tmp_path)["models"][0]["downloaded"] is False

    marker = path.with_name(path.name + ".manifest.json")
    marker.write_text(json.dumps({
        "version": 1,
        "id": info.id,
        "size": info.download_bytes,
        "sha256": info.sha256,
    }), encoding="utf-8")
    result = live_model_manager.snapshot(tmp_path)
    assert result["models"][0]["downloaded"] is True
    assert result["total_bytes"] == len(b"gguf")


def test_validate_model_rejects_wrong_hash(monkeypatch, tmp_path):
    info = _small_catalog(monkeypatch, b"good")
    (tmp_path / info.filename).write_bytes(b"evil")
    with pytest.raises(live_model_manager.LiveModelError) as exc:
        live_model_manager.validate_model(info.id, tmp_path)
    assert exc.value.code == "checksum_mismatch"


def test_delete_model_removes_payload_and_marker(monkeypatch, tmp_path):
    info = _small_catalog(monkeypatch)
    path = tmp_path / info.filename
    path.write_bytes(b"gguf")
    marker = path.with_name(path.name + ".manifest.json")
    marker.write_text("{}", encoding="utf-8")

    assert live_model_manager.delete_model(info.id, tmp_path) == 4
    assert not path.exists()
    assert not marker.exists()


def test_download_model_resumes_and_publishes_verified_marker(monkeypatch, tmp_path):
    info = _small_catalog(monkeypatch, b"gguf")
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "test.gguf.part").write_bytes(b"gg")
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return _Response(b"uf", status_code=206)

    monkeypatch.setattr(live_model_manager.requests, "get", get)
    target = live_model_manager.download_model(
        info.id,
        directory=tmp_path / "models",
        downloads=downloads,
    )

    assert calls[0][1]["headers"] == {"Range": "bytes=2-"}
    assert target.read_bytes() == b"gguf"
    assert live_model_manager.snapshot(tmp_path / "models")["models"][0][
        "downloaded"
    ] is True


def test_download_model_rejects_checksum_and_removes_partial(monkeypatch, tmp_path):
    info = _small_catalog(monkeypatch, b"good")
    monkeypatch.setattr(
        live_model_manager.requests,
        "get",
        lambda *args, **kwargs: _Response(b"evil"),
    )
    downloads = tmp_path / "downloads"

    with pytest.raises(live_model_manager.LiveModelError) as exc:
        live_model_manager.download_model(
            info.id,
            directory=tmp_path / "models",
            downloads=downloads,
        )

    assert exc.value.code == "checksum_mismatch"
    assert not (downloads / "test.gguf.part").exists()
