# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files


SPEC_DIR = Path(SPECPATH).resolve()
if SPEC_DIR.is_file():
    SPEC_DIR = SPEC_DIR.parent
PROJECT_ROOT = SPEC_DIR.parent
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
ICON = PROJECT_ROOT / "frontend" / "src" / "assets" / "logo.ico"
STARTER_TEMPLATES = PROJECT_ROOT / "templates.json"
VERSION_FILE = PROJECT_ROOT / "build" / "windows-version-info.txt"

for required in (FRONTEND_DIST / "index.html", ICON, STARTER_TEMPLATES, VERSION_FILE):
    if not required.is_file():
        raise SystemExit(f"Required release input is missing: {required}")

datas = [
    (str(FRONTEND_DIST), "frontend/dist"),
    (str(ICON), "frontend/src/assets"),
    (str(STARTER_TEMPLATES), "."),
]
binaries = []
hiddenimports = [
    "pystray._win32",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    "webview.platforms.qt",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
]

# Audio capture remains in the small application bundle.  Torch, CUDA,
# WhisperX and pyannote are packaged by LocalRuntime.spec and downloaded only
# after explicit consent inside the app.
for package in ("pyaudiowpatch",):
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
    excludes=[
        "av",
        "ctranslate2",
        "faster_whisper",
        "lightning",
        "lightning_fabric",
        "matplotlib",
        "nltk",
        "onnxruntime",
        "pandas",
        "pyannote",
        "pytorch_lightning",
        "scipy",
        "sklearn",
        "speechbrain",
        "torch",
        "torchaudio",
        "transformers",
        "whisperx",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeThem",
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
