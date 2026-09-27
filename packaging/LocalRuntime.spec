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
    "pyannoteai",
    "nltk",
    "pytorch_lightning",
    "lightning",
    "lightning_fabric",
    "lightning_utilities",
    # pyannote 4 hard-imports these (core.model -> telemetry -> OTLP exporter;
    # einops in every pipeline module; metric learning in the embedding tasks).
    "opentelemetry",
    "einops",
    "pytorch_metric_learning",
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
    # torchcodec ships ffmpeg-dependent DLLs that cannot run here and pyannote 4
    # wraps its import in try/except, falling back to the in-memory waveform
    # path the app always uses. Keep it out of the bundle entirely so the
    # frozen import fails cleanly instead of half-loading native deps.
    excludes=["webview", "pyaudiowpatch", "sounddevice", "torchcodec"],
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
