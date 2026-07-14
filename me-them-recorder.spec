# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Me/Them Recorder (plan item 22 — distribution).

NOT built by default. The resulting bundle is ~1.5-2 GB because of torch +
CUDA. Use this only when you need a standalone .exe; otherwise run from venv.

Build:
    .venv\\Scripts\\activate
    pip install pyinstaller
    pyinstaller me-them-recorder.spec --noconfirm

The bundle is NOT truly portable: it embeds CUDA DLLs that match the build
machine's CUDA setup. Moving it to a machine without a compatible NVIDIA
driver will fail. For portability, prefer the venv-based install in README.

Caveats handled here:
  - hiddenimports for lazy/optional modules (pyaudiowpatch, groq, whisperx)
  - torch + ctranslate2 data files included
  - customtkinter package data
  - .env / settings.json are NOT bundled (user creates them next to the exe)
"""

import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

hiddenimports = []
# Lazy/optional imports the static analyzer can't see:
hiddenimports += collect_submodules("whisperx")
hiddenimports += collect_submodules("pyannote.audio")
hiddenimports += collect_submodules("ctranslate2")
hiddenimports += ["pyaudiowpatch", "groq", "sounddevice", "soundfile"]
hiddenimports += collect_submodules("customtkinter")

datas = []
datas += collect_data_files("customtkinter", include_py_files=False)
datas += collect_data_files("ctranslate2", include_py_files=False)
datas += collect_data_files("whisperx", include_py_files=False)

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib.tests", "numpy.tests", "pytest"],  # trim size
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeThemRecorder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # UPX breaks CUDA DLLs
    console=False,                  # GUI app
    disable_windowed_traceback=False,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="me-them-recorder",
)
