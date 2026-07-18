# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files


SPEC_DIR = Path(SPECPATH).resolve()
if SPEC_DIR.is_file():
    SPEC_DIR = SPEC_DIR.parent
PROJECT_ROOT = SPEC_DIR.parent
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
ICON = PROJECT_ROOT / "frontend" / "src" / "assets" / "logo.ico"
VERSION_FILE = PROJECT_ROOT / "build" / "windows-version-info.txt"

for required in (FRONTEND_DIST / "index.html", ICON, VERSION_FILE):
    if not required.is_file():
        raise SystemExit(f"Required release input is missing: {required}")

datas = [
    (str(FRONTEND_DIST), "frontend/dist"),
    (str(ICON), "frontend/src/assets"),
]
binaries = []
hiddenimports = [
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
]

# These packages load plugins, model architectures, or native libraries at
# runtime. Collect them explicitly so cloud and local engines behave the same
# way in a frozen build as they do in the verified virtual environment.
for package in (
    "whisperx",
    "faster_whisper",
    "ctranslate2",
    "pyannote.audio",
    "pyannote.core",
    "pyannote.database",
    "pyannote.metrics",
    "pyannote.pipeline",
    "speechbrain",
    "nltk",
    "pyaudiowpatch",
    # pyannote.audio -> pytorch_lightning -> lightning_fabric reads version.info
    # and other data files at import time, so collect the whole lightning stack.
    "pytorch_lightning",
    "lightning",
    "lightning_fabric",
    "lightning_utilities",
):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# pywebview's Windows backend resolves its WebView2 interop DLLs dynamically.
datas += collect_data_files("webview", include_py_files=False)

a = Analysis(
    [str(PROJECT_ROOT / "app.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(PROJECT_ROOT / "packaging" / "runtime_bootstrap.py")],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeThemRecorder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON),
    version=str(VERSION_FILE),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MeThemRecorder",
)
