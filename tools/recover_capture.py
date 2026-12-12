"""Inspect an experimental capture spool, or explicitly export its verified audio."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audio.io import AUDIO_FORMAT_SPECS, save_session
from audio.spool import open_recovery


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spool", type=Path)
    parser.add_argument("--out-dir", type=Path, help="Export only when this and --stem are given.")
    parser.add_argument("--stem")
    parser.add_argument("--format", choices=tuple(AUDIO_FORMAT_SPECS), default="flac")
    args = parser.parse_args(argv)
    if bool(args.out_dir) != bool(args.stem):
        parser.error("--out-dir and --stem must be given together")
    if args.stem and (Path(args.stem).name != args.stem or any(c in args.stem for c in '<>:"/\\|?*') or args.stem in {".", ".."}):
        parser.error("--stem must be a plain filename stem")
    streams = []
    try:
        streams, report = open_recovery(args.spool)
        if args.out_dir:
            suffix = AUDIO_FORMAT_SPECS[args.format].suffix
            for stream in streams:
                path = args.out_dir / f"{args.stem}_{stream.label}{suffix}"
                if path.exists() or path.with_name(path.name + ".part").exists():
                    raise ValueError(f"refusing to overwrite an existing recovery file: {path}")
            if not any(len(stream.chunks) for stream in streams):
                raise ValueError("capture has no verified audio to export")
            paths = save_session(streams, args.stem, args.out_dir, args.format)
            report["exported"] = {label: str(path) for label, path in paths.items()}
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        print(f"Capture recovery failed: {exc}", file=sys.stderr)
        return 1
    finally:
        for stream in streams:
            stream.chunks.close()


if __name__ == "__main__":
    raise SystemExit(main())
