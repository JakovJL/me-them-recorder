"""Generate PyInstaller Windows version metadata from config.APP_VERSION."""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.py"


def read_app_version(path: Path = CONFIG_PATH) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise ValueError("config.APP_VERSION not found")
    return match.group(1)


def numeric_version(version: str) -> tuple[int, int, int, int]:
    match = re.fullmatch(
        r"(\d+)\.(\d+)\.(\d+)(?:-[a-z]+(?:\.(\d+))?)?",
        version,
    )
    if not match:
        raise ValueError(f"Unsupported APP_VERSION: {version}")
    major, minor, patch, prerelease = match.groups()
    return int(major), int(minor), int(patch), int(prerelease or 0)


def render(version: str) -> str:
    numbers = numeric_version(version)
    tuple_text = ", ".join(str(value) for value in numbers)
    return f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({tuple_text}),
    prodvers=({tuple_text}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        u'040904B0',
        [StringStruct(u'CompanyName', u'Me/Them Recorder'),
         StringStruct(u'FileDescription', u'Me/Them Recorder'),
         StringStruct(u'FileVersion', u'{version}'),
         StringStruct(u'InternalName', u'MeThemRecorder'),
         StringStruct(u'LegalCopyright', u'Me/Them Recorder contributors'),
         StringStruct(u'OriginalFilename', u'MeThemRecorder.exe'),
         StringStruct(u'ProductName', u'Me/Them Recorder'),
         StringStruct(u'ProductVersion', u'{version}')])
    ]),
    VarFileInfo([VarStruct(u'Translation', [1033, 1200])])
  ]
)
"""


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: write_version_info.py OUTPUT", file=sys.stderr)
        return 2
    output = Path(sys.argv[1]).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(read_app_version()), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
