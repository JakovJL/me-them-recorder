"""Create a deterministic, manifest-validated Local Runtime tar.zst asset."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import (
    LOCAL_RUNTIME_PART_BYTES,
    LOCAL_RUNTIME_VERSION,
    local_runtime_asset_name,
    local_runtime_index_name,
)
from runtime_manager import (
    RUNTIME_CAPABILITIES,
    RUNTIME_CHECKSUM_ASSET,
    RUNTIME_DEVICE_CAPABILITIES,
    RUNTIME_INDEX_SCHEMA_VERSION,
    RUNTIME_MANIFEST,
    RUNTIME_PROTOCOL_VERSION,
    runtime_version_for_device,
)


def _tar_info(path: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(path)
    info.size = size
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o644
    return info


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _split_archive(archive: Path, part_bytes: int) -> list[Path]:
    if part_bytes <= 0:
        raise ValueError("part_bytes must be positive")
    if archive.stat().st_size <= part_bytes:
        return [archive]
    parts: list[Path] = []
    with archive.open("rb") as source:
        index = 1
        while source.tell() < archive.stat().st_size:
            path = archive.with_name(f"{archive.name}.part{index:03d}")
            remaining = part_bytes
            with path.open("wb") as output:
                while remaining > 0:
                    chunk = source.read(min(8 * 1024 * 1024, remaining))
                    if not chunk:
                        break
                    output.write(chunk)
                    remaining -= len(chunk)
            parts.append(path)
            index += 1
    archive.unlink()
    return parts


def build(
    source: Path,
    output_dir: Path,
    *,
    part_bytes: int = LOCAL_RUNTIME_PART_BYTES,
    device: str = "cuda",
) -> Path:
    import zstandard

    if device not in RUNTIME_DEVICE_CAPABILITIES:
        raise SystemExit(f"Unknown runtime device variant: {device!r}")
    runtime_version = runtime_version_for_device(device)
    asset_name = local_runtime_asset_name(runtime_version)
    index_name = local_runtime_index_name(runtime_version)
    capabilities = sorted(RUNTIME_CAPABILITIES | {RUNTIME_DEVICE_CAPABILITIES[device]})

    source = source.resolve()
    if not (source / "MeThemLocalRuntime.exe").is_file():
        raise SystemExit(f"Runtime worker is missing: {source}")
    files = sorted(path for path in source.rglob("*") if path.is_file())
    # Dependency versions the frozen app cannot probe itself (its bundle
    # excludes pyannote): the app reads these to decide whether the v4
    # community-1 repo is required for the managed model download.
    dependencies = {}
    try:
        from importlib.metadata import version as _version

        dependencies["pyannote.audio"] = _version("pyannote.audio")
    except Exception:  # noqa: BLE001 - manifest stays buildable regardless
        pass
    manifest = {
        "runtime_version": runtime_version,
        "protocol_version": RUNTIME_PROTOCOL_VERSION,
        "capabilities": capabilities,
        "files": [
            {"path": path.relative_to(source).as_posix(), "size": path.stat().st_size}
            for path in files
        ],
    }
    if dependencies:
        manifest["dependencies"] = dependencies
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / asset_name
    index_path = output_dir / index_name
    checksum_path = output_dir / RUNTIME_CHECKSUM_ASSET
    for stale in output_dir.glob(f"{asset_name}.part*"):
        stale.unlink()
    target.unlink(missing_ok=True)
    index_path.unlink(missing_ok=True)
    with target.open("wb") as raw:
        compressor = zstandard.ZstdCompressor(level=10, threads=-1)
        with compressor.stream_writer(raw, closefd=False) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|") as archive:
                archive.addfile(
                    _tar_info(f"{runtime_version}/{RUNTIME_MANIFEST}", len(manifest_bytes)),
                    io.BytesIO(manifest_bytes),
                )
                for path in files:
                    relative = path.relative_to(source).as_posix()
                    info = _tar_info(f"{runtime_version}/{relative}", path.stat().st_size)
                    if path.suffix.lower() == ".exe":
                        info.mode = 0o755
                    with path.open("rb") as handle:
                        archive.addfile(info, handle)
    archive_size = target.stat().st_size
    archive_sha256 = _sha256(target)
    parts = _split_archive(target, part_bytes)
    index = {
        "schema_version": RUNTIME_INDEX_SCHEMA_VERSION,
        "runtime_version": runtime_version,
        "protocol_version": RUNTIME_PROTOCOL_VERSION,
        "capabilities": capabilities,
        "archive": {"size": archive_size, "sha256": archive_sha256},
        "installed_size": sum(path.stat().st_size for path in files)
        + len(manifest_bytes),
        "parts": [
            {
                "name": path.name,
                "size": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for path in parts
        ],
    }
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    published = [index_path, *parts]
    # One release tag carries every device variant, so the checksum file is
    # cumulative: keep entries written by an earlier variant build.
    entries: dict[str, str] = {}
    if checksum_path.exists():
        for line in checksum_path.read_text(encoding="utf-8").splitlines():
            digest, _, name = line.partition("  ")
            if digest and name:
                entries[name] = digest
    for path in published:
        entries[path.name] = _sha256(path)
    checksum_path.write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sorted(entries.items())),
        encoding="utf-8",
    )
    for path in [*published, checksum_path]:
        print(path)
    return index_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument(
        "--device",
        choices=sorted(RUNTIME_DEVICE_CAPABILITIES),
        default="cuda",
        help="Which runtime variant this bundle is (selects version and capability).",
    )
    args = parser.parse_args()
    build(args.source, args.output_dir, device=args.device)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
