# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
PROJECT_ROOT = SPEC_DIR.parent

# Headless MCP stdio server. UI/audio/ML stacks are excluded: the exe only
# needs the stdlib plus config/output/mcp so assistants can read output/.
a = Analysis(
    [str(PROJECT_ROOT / "mcp" / "__main__.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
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
        "sounddevice",
        "speechbrain",
        "torch",
        "torchaudio",
        "transformers",
        "webview",
        "whisperx",
        "pyaudiowpatch",
        "pystray",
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
    name="MeThemRecorder-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MeThemRecorderMcp",
)
