import hashlib
import io
import json
import queue
import tarfile
import threading
from pathlib import Path

import pytest

import runtime_manager


def test_runtime_payload_sends_optional_prompt_only_with_capability():
    import local_runtime_client
    from transcribe.params import default_params

    empty = local_runtime_client._params_payload(default_params("auto"))
    legacy_prompted = local_runtime_client._params_payload(
        default_params("en", "Prefer these terms: Codex")
    )
    capable_prompted = local_runtime_client._params_payload(
        default_params("en", "Prefer these terms: Codex"),
        frozenset({"initial_prompt"}),
    )

    assert "initial_prompt" not in empty
    assert "initial_prompt" not in legacy_prompted
    assert capable_prompted["initial_prompt"] == "Prefer these terms: Codex"


def _runtime_root(
    tmp_path: Path,
    version: str = runtime_manager.LOCAL_RUNTIME_VERSION,
    *,
    capabilities: list[str] | None = None,
) -> Path:
    root = tmp_path / version
    root.mkdir(parents=True)
    worker = root / runtime_manager.RUNTIME_WORKER_EXE
    worker.write_bytes(b"worker")
    (root / runtime_manager.RUNTIME_MANIFEST).write_text(
        json.dumps({
            "runtime_version": version,
            "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
            "capabilities": capabilities or [],
            "files": [{"path": runtime_manager.RUNTIME_WORKER_EXE, "size": 6}],
        }),
        encoding="utf-8",
    )
    return root


def _archive(tmp_path: Path, members: dict[str, bytes]) -> Path:
    import zstandard

    path = tmp_path / "runtime.tar.zst"
    with path.open("wb") as raw:
        with zstandard.ZstdCompressor().stream_writer(raw, closefd=False) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|") as archive:
                for name, value in members.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(value)
                    archive.addfile(info, io.BytesIO(value))
    return path


def test_validate_runtime_accepts_complete_size_manifest(tmp_path):
    _runtime_root(tmp_path)
    assert runtime_manager.validate_runtime(tmp_path) is True


def test_validate_runtime_rejects_changed_file_size(tmp_path):
    root = _runtime_root(tmp_path)
    (root / runtime_manager.RUNTIME_WORKER_EXE).write_bytes(b"truncated")
    assert runtime_manager.validate_runtime(tmp_path) is False


def test_runtime_selection_prefers_newest_capable_installed_version(
    monkeypatch, tmp_path
):
    _runtime_root(tmp_path, "cu121-v1")
    _runtime_root(tmp_path, "cu121-v3", capabilities=["initial_prompt"])
    monkeypatch.setattr(
        runtime_manager,
        "LOCAL_RUNTIME_COMPATIBLE_VERSIONS",
        ("cu121-v3", "cu121-v1"),
    )

    selected = runtime_manager.active_runtime_path(
        tmp_path, frozenset({"initial_prompt"})
    )

    assert selected == tmp_path / "cu121-v3"
    assert runtime_manager.runtime_capabilities(tmp_path) == frozenset(
        {"initial_prompt"}
    )


def test_runtime_selection_prefers_matching_cpu_variant(monkeypatch, tmp_path):
    _runtime_root(tmp_path, "cu121-v3", capabilities=["initial_prompt", "device:cuda"])
    _runtime_root(tmp_path, "cpu-v3", capabilities=["initial_prompt", "device:cpu"])
    monkeypatch.setattr(
        runtime_manager,
        "LOCAL_RUNTIME_COMPATIBLE_VERSIONS",
        ("cu121-v3", "cpu-v3"),
    )
    monkeypatch.setattr(runtime_manager, "resolve_device", lambda *_args: "cpu")

    selected = runtime_manager.active_runtime_path(
        tmp_path, frozenset({"initial_prompt"})
    )

    assert selected == tmp_path / "cpu-v3"
    assert runtime_manager.active_runtime_device(tmp_path) == "cpu"


def test_runtime_selection_falls_back_to_cuda_variant_on_cpu(monkeypatch, tmp_path):
    _runtime_root(tmp_path, "cu121-v3", capabilities=["initial_prompt", "device:cuda"])
    monkeypatch.setattr(
        runtime_manager,
        "LOCAL_RUNTIME_COMPATIBLE_VERSIONS",
        ("cu121-v3", "cpu-v3"),
    )
    monkeypatch.setattr(runtime_manager, "resolve_device", lambda *_args: "cpu")

    selected = runtime_manager.active_runtime_path(
        tmp_path, frozenset({"initial_prompt"})
    )

    assert selected == tmp_path / "cu121-v3"


def test_has_nvidia_gpu_uses_cached_pci_probe(monkeypatch):
    runtime_manager.reset_gpu_cache()
    monkeypatch.setattr(runtime_manager, "_nvidia_in_pci_registry", lambda: True)

    assert runtime_manager.has_nvidia_gpu() is True

    monkeypatch.setattr(runtime_manager, "_nvidia_in_pci_registry", lambda: False)
    assert runtime_manager.has_nvidia_gpu() is True

    runtime_manager.reset_gpu_cache()


def test_gpu_info_parses_nvidia_smi(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(
        runtime_manager, "_nvidia_smi_rows", lambda: "NVIDIA GeForce RTX 3050, 4096"
    )

    assert runtime_manager.gpu_info() == {
        "name": "NVIDIA GeForce RTX 3050",
        "vram_bytes": 4096 * 1024**2,
    }


def test_gpu_info_keeps_the_name_when_memory_is_unparseable(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(
        runtime_manager, "_nvidia_smi_rows", lambda: "NVIDIA GeForce RTX 3050, [N/A]"
    )

    assert runtime_manager.gpu_info() == {
        "name": "NVIDIA GeForce RTX 3050",
        "vram_bytes": None,
    }


def test_gpu_info_falls_back_to_the_display_class_registry(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", lambda: "")
    monkeypatch.setattr(
        runtime_manager,
        "_nvidia_registry_adapter",
        lambda: ("NVIDIA GeForce RTX 3050 Laptop GPU", 4 * 1024**3),
    )

    assert runtime_manager.gpu_info() == {
        "name": "NVIDIA GeForce RTX 3050 Laptop GPU",
        "vram_bytes": 4 * 1024**3,
    }


def test_gpu_info_degrades_without_smi_or_registry(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", lambda: "")
    monkeypatch.setattr(runtime_manager, "_nvidia_registry_adapter", lambda: None)

    assert runtime_manager.gpu_info() == {"name": "", "vram_bytes": None}


def test_gpu_info_never_raises_when_probing_fails(monkeypatch):
    runtime_manager.reset_gpu_info_cache()

    def boom():
        raise OSError("nvidia-smi is gone")

    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", boom)

    assert runtime_manager.gpu_info() == {"name": "", "vram_bytes": None}


def test_gpu_info_is_cached_and_resettable(monkeypatch):
    runtime_manager.reset_gpu_info_cache()
    calls = []

    def rows():
        calls.append(1)
        return "NVIDIA GeForce RTX 3050, 4096"

    monkeypatch.setattr(runtime_manager, "_nvidia_smi_rows", rows)

    runtime_manager.gpu_info()
    runtime_manager.gpu_info()
    assert len(calls) == 1, "the adapter probe runs once per session"

    runtime_manager.reset_gpu_info_cache()
    runtime_manager.gpu_info()
    assert len(calls) == 2


def test_runtime_snapshot_exposes_adapter_and_vram(monkeypatch, tmp_path):
    monkeypatch.setattr(
        runtime_manager,
        "gpu_info",
        lambda: {"name": "NVIDIA GeForce RTX 3050", "vram_bytes": 4096},
    )

    snapshot = runtime_manager.runtime_snapshot(tmp_path)

    assert snapshot["gpu_name"] == "NVIDIA GeForce RTX 3050"
    assert snapshot["gpu_vram_bytes"] == 4096


def test_runtime_pack_marks_cpu_variant_and_keeps_checksum_entries(tmp_path):
    from tools import build_runtime_pack

    source = tmp_path / "source"
    source.mkdir()
    (source / runtime_manager.RUNTIME_WORKER_EXE).write_bytes(b"worker")
    release = tmp_path / "release"

    gpu_index = build_runtime_pack.build(source, release, part_bytes=96, device="cuda")
    cpu_index = build_runtime_pack.build(source, release, part_bytes=96, device="cpu")

    gpu = json.loads(gpu_index.read_text(encoding="utf-8"))
    cpu = json.loads(cpu_index.read_text(encoding="utf-8"))
    checksums = (release / runtime_manager.RUNTIME_CHECKSUM_ASSET).read_text(
        encoding="utf-8"
    )

    assert "device:cuda" in gpu["capabilities"]
    assert "device:cpu" in cpu["capabilities"]
    assert gpu_index.name in checksums
    assert cpu_index.name in checksums


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/absolute",
        f"{runtime_manager.LOCAL_RUNTIME_VERSION}/stream:data",
    ],
)
def test_safe_member_path_rejects_archive_escape(name):
    with pytest.raises(runtime_manager.LocalRuntimeError):
        runtime_manager._safe_member_path(name)


def test_extract_runtime_installs_valid_archive_atomically(tmp_path):
    manifest = json.dumps({
        "runtime_version": runtime_manager.LOCAL_RUNTIME_VERSION,
        "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
        "files": [{"path": runtime_manager.RUNTIME_WORKER_EXE, "size": 6}],
    }).encode()
    prefix = runtime_manager.LOCAL_RUNTIME_VERSION
    archive = _archive(tmp_path, {
        f"{prefix}/{runtime_manager.RUNTIME_MANIFEST}": manifest,
        f"{prefix}/{runtime_manager.RUNTIME_WORKER_EXE}": b"worker",
    })
    destination = tmp_path / "installed"

    root = runtime_manager._extract_runtime(
        archive,
        threading.Event(),
        None,
        destination,
        installed_size=len(manifest) + 6,
        exact_installed_size=True,
    )

    assert root == destination / runtime_manager.LOCAL_RUNTIME_VERSION
    assert runtime_manager.validate_runtime(destination) is True


def test_extract_runtime_rejects_traversal_member(tmp_path):
    prefix = runtime_manager.LOCAL_RUNTIME_VERSION
    archive = _archive(tmp_path, {f"{prefix}/../escape.exe": b"bad"})
    with pytest.raises(runtime_manager.LocalRuntimeError):
        runtime_manager._extract_runtime(
            archive, threading.Event(), None, tmp_path / "installed"
        )
    assert not (tmp_path / "installed" / "escape.exe").exists()


def test_multipart_pack_streams_back_into_a_valid_runtime(tmp_path):
    from tools import build_runtime_pack

    source = tmp_path / "source"
    source.mkdir()
    (source / runtime_manager.RUNTIME_WORKER_EXE).write_bytes(b"worker")
    (source / "payload.bin").write_bytes(bytes(range(256)) * 8)
    release = tmp_path / "release"

    index_path = build_runtime_pack.build(source, release, part_bytes=96)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    parts = [release / item["name"] for item in index["parts"]]

    assert len(parts) > 1
    assert all(path.stat().st_size <= 96 for path in parts)
    assert sum(path.stat().st_size for path in parts) == index["archive"]["size"]
    assert runtime_manager._archive_sha256(parts) == index["archive"]["sha256"]
    installed = runtime_manager._extract_runtime(
        parts,
        threading.Event(),
        None,
        tmp_path / "installed",
        installed_size=index["installed_size"],
        exact_installed_size=True,
    )
    assert runtime_manager.validate_runtime_at(installed)


class _Response:
    def __init__(self, value: bytes):
        self.value = io.BytesIO(value)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size: int = -1) -> bytes:
        return self.value.read(size)


def test_fetch_runtime_release_accepts_multipart_index(monkeypatch):
    part_payloads = [b"first", b"second"]
    archive_payload = b"".join(part_payloads)
    part_names = ["runtime.tar.zst.part001", "runtime.tar.zst.part002"]
    index = {
        "schema_version": runtime_manager.RUNTIME_INDEX_SCHEMA_VERSION,
        "runtime_version": runtime_manager.LOCAL_RUNTIME_VERSION,
        "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
        "capabilities": ["initial_prompt"],
        "archive": {
            "size": len(archive_payload),
            "sha256": hashlib.sha256(archive_payload).hexdigest(),
        },
        "installed_size": 100,
        "parts": [
            {
                "name": name,
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            for name, payload in zip(part_names, part_payloads)
        ],
    }
    index_bytes = (json.dumps(index) + "\n").encode()
    from config import LOCAL_RUNTIME_INDEX_ASSET

    assets = [{
        "name": LOCAL_RUNTIME_INDEX_ASSET,
        "browser_download_url": "https://example.test/runtime-index",
        "size": len(index_bytes),
        "digest": f"sha256:{hashlib.sha256(index_bytes).hexdigest()}",
    }]
    assets.extend({
        "name": name,
        "browser_download_url": f"https://example.test/{name}",
        "size": len(payload),
    } for name, payload in zip(part_names, part_payloads))
    release_bytes = json.dumps({"draft": False, "assets": assets}).encode()
    responses = [_Response(release_bytes), _Response(index_bytes)]
    monkeypatch.setattr(runtime_manager.updater, "_open", lambda *_a, **_k: responses.pop(0))

    release = runtime_manager.fetch_runtime_release()

    assert release.schema_version == 2
    assert [part.filename for part in release.parts] == part_names
    assert release.download_bytes == len(archive_payload)
    assert release.capabilities == frozenset({"initial_prompt"})


def test_fetch_runtime_release_keeps_legacy_single_asset(monkeypatch):
    from config import LOCAL_RUNTIME_LEGACY_VERSION, local_runtime_asset_name

    legacy_asset = local_runtime_asset_name(LOCAL_RUNTIME_LEGACY_VERSION)
    payload = b"legacy"
    asset = {
        "name": legacy_asset,
        "browser_download_url": "https://example.test/runtime.tar.zst",
        "size": len(payload),
        "digest": f"sha256:{hashlib.sha256(payload).hexdigest()}",
    }
    response = _Response(json.dumps({"draft": False, "assets": [asset]}).encode())
    monkeypatch.setattr(runtime_manager.updater, "_open", lambda *_a, **_k: response)

    release = runtime_manager.fetch_runtime_release(LOCAL_RUNTIME_LEGACY_VERSION)

    assert release.schema_version == 1
    assert len(release.parts) == 1
    assert release.parts[0].filename == legacy_asset


def test_multipart_download_retries_a_mirror_and_aggregates_progress(
    monkeypatch, tmp_path
):
    payloads = {"part1": b"abc", "part2": b"defg"}
    parts = (
        runtime_manager.RuntimePart(
            "part1",
            "https://primary.test/part1",
            3,
            hashlib.sha256(payloads["part1"]).hexdigest(),
            ("https://mirror.test/part1",),
        ),
        runtime_manager.RuntimePart(
            "part2",
            "https://primary.test/part2",
            4,
            hashlib.sha256(payloads["part2"]).hexdigest(),
        ),
    )
    release = runtime_manager.RuntimeRelease(
        runtime_manager.LOCAL_RUNTIME_VERSION,
        runtime_manager.RUNTIME_PROTOCOL_VERSION,
        frozenset(),
        parts,
        7,
        hashlib.sha256(b"abcdefg").hexdigest(),
        10,
    )
    calls = []
    progress = []

    def download(part, _cancel, callback, directory):
        calls.append(part.download_url)
        if part.download_url == "https://primary.test/part1":
            raise runtime_manager.updater.DownloadInterrupted("down")
        path = directory / part.filename
        path.write_bytes(payloads[part.filename])
        callback(part.size, part.size)
        return path

    monkeypatch.setattr(runtime_manager.updater, "download_release", download)

    paths = runtime_manager._download_runtime_parts(
        release,
        threading.Event(),
        lambda done, total: progress.append((done, total)),
        tmp_path,
    )

    assert calls[:2] == [
        "https://primary.test/part1",
        "https://mirror.test/part1",
    ]
    assert [path.name for path in paths] == ["part1", "part2"]
    assert progress[-1] == (7, 7)


def test_multipart_cancel_removes_completed_and_partial_files(monkeypatch, tmp_path):
    parts = (
        runtime_manager.RuntimePart("part1", "https://example.test/1", 1, "a" * 64),
        runtime_manager.RuntimePart("part2", "https://example.test/2", 1, "b" * 64),
    )
    release = runtime_manager.RuntimeRelease(
        runtime_manager.LOCAL_RUNTIME_VERSION,
        runtime_manager.RUNTIME_PROTOCOL_VERSION,
        frozenset(),
        parts,
        2,
        "c" * 64,
        10,
    )

    def download(part, _cancel, _callback, directory):
        if part.filename == "part1":
            path = directory / part.filename
            path.write_bytes(b"1")
            return path
        (directory / "part2.part").write_bytes(b"partial")
        raise runtime_manager.updater.DownloadCancelled()

    monkeypatch.setattr(runtime_manager.updater, "download_release", download)

    with pytest.raises(runtime_manager.updater.DownloadCancelled):
        runtime_manager._download_runtime_parts(
            release, threading.Event(), None, tmp_path
        )

    assert not (tmp_path / "part1").exists()
    assert not (tmp_path / "part2.part").exists()


def test_multipart_network_interruption_keeps_partial_files(monkeypatch, tmp_path):
    parts = (
        runtime_manager.RuntimePart("part1", "https://example.test/1", 1, "a" * 64),
    )
    release = runtime_manager.RuntimeRelease(
        runtime_manager.LOCAL_RUNTIME_VERSION,
        runtime_manager.RUNTIME_PROTOCOL_VERSION,
        frozenset(),
        parts,
        1,
        "b" * 64,
        10,
    )

    def download(_part, _cancel, _callback, directory):
        (directory / "part1.part").write_bytes(b"partial")
        raise runtime_manager.updater.DownloadInterrupted("interrupted")

    monkeypatch.setattr(runtime_manager.updater, "download_release", download)

    with pytest.raises(runtime_manager.updater.DownloadInterrupted):
        runtime_manager._download_runtime_parts(
            release, threading.Event(), None, tmp_path
        )

    assert (tmp_path / "part1.part").read_bytes() == b"partial"


def test_install_runtime_cleans_archives_after_terminal_install_failure(
    monkeypatch, tmp_path
):
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    archives = tuple(downloads / name for name in ("part1", "part2"))
    for path in archives:
        path.write_bytes(b"archive")
        path.with_suffix(path.suffix + ".part").write_bytes(b"partial")
    release = runtime_manager.RuntimeRelease(
        runtime_manager.LOCAL_RUNTIME_VERSION,
        runtime_manager.RUNTIME_PROTOCOL_VERSION,
        frozenset(),
        tuple(
            runtime_manager.RuntimePart(
                path.name,
                f"https://example.test/{path.name}",
                path.stat().st_size,
                "a" * 64,
            )
            for path in archives
        ),
        sum(path.stat().st_size for path in archives),
        "b" * 64,
        10,
    )
    monkeypatch.setattr(runtime_manager, "validate_runtime", lambda *_args: False)
    monkeypatch.setattr(
        runtime_manager, "fetch_runtime_release", lambda *_args: release
    )
    monkeypatch.setattr(
        runtime_manager,
        "_download_runtime_parts",
        lambda *_args, **_kwargs: archives,
    )
    monkeypatch.setattr(
        runtime_manager,
        "_archive_sha256",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            runtime_manager.LocalRuntimeError("error.localRuntimeInvalidArchive")
        ),
    )

    with pytest.raises(runtime_manager.LocalRuntimeError):
        runtime_manager.install_runtime(
            threading.Event(),
            directory=tmp_path / "runtime",
            downloads=downloads,
            device="cuda",
        )

    for path in archives:
        assert not path.exists()
        assert not path.with_suffix(path.suffix + ".part").exists()


def test_runtime_index_rejects_asset_size_disagreement():
    index = {
        "schema_version": runtime_manager.RUNTIME_INDEX_SCHEMA_VERSION,
        "runtime_version": runtime_manager.LOCAL_RUNTIME_VERSION,
        "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
        "capabilities": [],
        "archive": {"size": 3, "sha256": "a" * 64},
        "installed_size": 5,
        "parts": [{"name": "part1", "size": 3, "sha256": "b" * 64}],
    }
    assets = [{
        "name": "part1",
        "browser_download_url": "https://example.test/part1",
        "size": 4,
    }]

    with pytest.raises(runtime_manager.LocalRuntimeError) as exc:
        runtime_manager._release_from_index(index, assets)

    assert exc.value.message_key == "error.localRuntimeInvalidRelease"


def test_cleanup_inactive_runtimes_only_removes_known_versions(monkeypatch, tmp_path):
    old = _runtime_root(tmp_path, "cu121-v1")
    current = _runtime_root(tmp_path, "cu121-v3", capabilities=["initial_prompt"])
    unrelated = tmp_path / "user-data"
    unrelated.mkdir()
    (unrelated / "keep.bin").write_bytes(b"keep")
    monkeypatch.setattr(
        runtime_manager,
        "LOCAL_RUNTIME_COMPATIBLE_VERSIONS",
        ("cu121-v3", "cu121-v1"),
    )

    freed = runtime_manager.cleanup_inactive_runtimes(tmp_path)

    assert freed > 0
    assert current.exists()
    assert not old.exists()
    assert unrelated.exists()


def test_external_runtime_is_disabled_inside_worker(monkeypatch):
    monkeypatch.setattr(runtime_manager, "IS_FROZEN", True)
    monkeypatch.setenv("ME_THEM_RUNTIME_WORKER", "1")
    assert runtime_manager.use_external_runtime() is False
    monkeypatch.delenv("ME_THEM_RUNTIME_WORKER")
    assert runtime_manager.use_external_runtime() is True


def test_worker_request_rejects_stale_response_and_times_out(monkeypatch, tmp_path):
    import local_runtime_client

    class Sink:
        def write(self, _value):
            return None

        def flush(self):
            return None

    class Process:
        def __init__(self):
            self.stdin = Sink()
            self.killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

    stale_client = local_runtime_client.RuntimeWorkerClient(tmp_path)
    stale_process = Process()
    stale_client._process = stale_process
    stale_client._stdout_queue.put(json.dumps({"id": 99, "ok": True}) + "\n")

    with pytest.raises(
        local_runtime_client.LocalRuntimeWorkerError,
        match="unexpected response",
    ):
        stale_client._request("ping", {})
    assert stale_process.killed is True
    assert stale_client._process is None

    timeout_client = local_runtime_client.RuntimeWorkerClient(tmp_path)
    timeout_process = Process()
    timeout_client._process = timeout_process
    timeout_client._stdout_queue = queue.Queue()
    monkeypatch.setattr(
        local_runtime_client, "RUNTIME_WORKER_RESPONSE_TIMEOUT_SECONDS", 0.01
    )

    with pytest.raises(
        local_runtime_client.LocalRuntimeWorkerError,
        match="timed out",
    ):
        timeout_client._request("ping", {})
    assert timeout_process.killed is True
    assert timeout_client._process is None
