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

# Onefile: the whole server is a single self-contained exe, shipped as a
# sibling of MeThemRecorder.exe without a _internal dependency folder.
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MeThemRecorder-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
