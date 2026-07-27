# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all


SPEC_DIR = Path(SPECPATH).resolve()
if SPEC_DIR.is_file():
    SPEC_DIR = SPEC_DIR.parent
PROJECT_ROOT = SPEC_DIR.parent
ICON = PROJECT_ROOT / "frontend" / "src" / "assets" / "logo.ico"

if not ICON.is_file():
    raise SystemExit(f"Required runtime input is missing: {ICON}")

datas = []
binaries = []
hiddenimports = []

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
    "pytorch_lightning",
    "lightning",
    "lightning_fabric",
    "lightning_utilities",
):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [str(PROJECT_ROOT / "local_runtime_worker.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["webview", "pyaudiowpatch", "sounddevice"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeThemLocalRuntime",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon=str(ICON),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MeThemLocalRuntime",
)
