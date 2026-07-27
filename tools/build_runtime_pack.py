"""Create a deterministic, manifest-validated Local Runtime tar.zst asset."""
from __future__ import annotations

import argparse
import io
import json
import sys
import tarfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import LOCAL_RUNTIME_ASSET, LOCAL_RUNTIME_VERSION
from runtime_manager import RUNTIME_MANIFEST, RUNTIME_PROTOCOL_VERSION


def _tar_info(path: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(path)
    info.size = size
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o644
    return info


def build(source: Path, output_dir: Path) -> Path:
    import zstandard

    source = source.resolve()
    if not (source / "MeThemLocalRuntime.exe").is_file():
        raise SystemExit(f"Runtime worker is missing: {source}")
    files = sorted(path for path in source.rglob("*") if path.is_file())
    manifest = {
        "runtime_version": LOCAL_RUNTIME_VERSION,
        "protocol_version": RUNTIME_PROTOCOL_VERSION,
        "files": [
            {"path": path.relative_to(source).as_posix(), "size": path.stat().st_size}
            for path in files
        ],
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / LOCAL_RUNTIME_ASSET
    with target.open("wb") as raw:
        compressor = zstandard.ZstdCompressor(level=10, threads=-1)
        with compressor.stream_writer(raw, closefd=False) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|") as archive:
                archive.addfile(
                    _tar_info(f"{LOCAL_RUNTIME_VERSION}/{RUNTIME_MANIFEST}", len(manifest_bytes)),
                    io.BytesIO(manifest_bytes),
                )
                for path in files:
                    relative = path.relative_to(source).as_posix()
                    info = _tar_info(f"{LOCAL_RUNTIME_VERSION}/{relative}", path.stat().st_size)
                    if path.suffix.lower() == ".exe":
                        info.mode = 0o755
                    with path.open("rb") as handle:
                        archive.addfile(info, handle)
    print(target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    build(args.source, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
