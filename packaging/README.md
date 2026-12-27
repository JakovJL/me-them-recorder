# Packaging — release build runbook

This folder builds the standalone Windows installer. It is read by both humans
and coding agents; read it **before** running or changing the release pipeline.
The canonical narrative docs (`ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`,
`README.md`) describe *what the app is*; this file describes *how to produce a
shippable `.exe`* and the traps that the frozen build keeps stepping into.

## Files in this directory

| File | Role |
|---|---|
| `MeThemRecorder.spec` | Small PyInstaller onedir spec. Embeds the frontend/audio/cloud/system-tray stack and starter `templates.json`, and explicitly excludes Torch/CUDA/local ML. |
| `LocalRuntime.spec` | Separate console-worker onedir spec collecting Torch, CUDA, WhisperX, and pyannote. The parent launches it hidden with piped JSON lines. |
| `installer.iss` | Inno Setup definition. `MinVersion` gates which Windows versions can run the installer (see "Traps"). |
| `runtime_bootstrap.py` | Earliest PyInstaller hook: sets source metadata for virtual six.moves before PySide6 enables Shiboken source inspection; also writes the smoke checkpoint. |

Companion build tooling lives in `tools/`:

| File | Role |
|---|---|
| `BuildRelease.cmd` | Canonical lightweight app-release entry point. Reuses the published immutable Local Runtime. |
| `BuildRuntime.cmd` | Rare full CUDA + CPU runtime entry point for a new `LOCAL_RUNTIME_RELEASE_TAG`. |
| `tools/build_release.ps1` | Shared 9-step implementation. App releases skip the runtime build; runtime releases execute both PyInstaller/smoke paths. |
| `tools/build_runtime_pack.py` | Deterministically creates the version-rooted Zstandard runtime archive, splits it below the GitHub per-asset ceiling, and writes its runtime/release indexes and checksums. |
| `tools/freeze_patches.py` | Applies/reverts source patches that work around PyInstaller+Python 3.12 module-level bytecode bugs (see "Freeze patches"). |
| `tools/write_version_info.py` | Generates `build/windows-version-info.txt` from `config.APP_VERSION`; FileDescription/ProductName are `Me/Them`, InternalName/OriginalFilename identify the main `MeThem.exe`. |
| `tools/publish_release.ps1` | Publishes an already canonical, smoke-tested Setup plus checksum to the public binary-only GitHub Releases repository. |
| `tools/publish_runtime.ps1` | Verifies and publishes the immutable Local Runtime index, ordered archive parts, and checksum once per runtime version/tag. |

## Qt transparency dependency

Windows selects transparent pywebview Qt when pinned `PySide6==6.11.3` and
`QtPy==2.4.3` are installed. The spec includes Qt WebEngine/WebChannel so
PyInstaller hooks collect its helper, resources and plugins. This increases GUI
bundle size; the Local Runtime stays separate. `PYWEBVIEW_GUI` overrides selection.
With 6.11.3 the application spec was built outside the canonical script (same
PyInstaller pins): the release smoke test, startup and exit passed. The full
`BuildRelease.cmd` with the installer has not run on it yet. From Qt 6.12 on,
WebEngine is a separate package and the spec will need changes.
The alpha.344 canonical build and installer smoke passed on 6.10.2. The installed Qt app
was also launched normally on Windows 10 22H2 with a separate synthetic profile;
Quick/Full clipboard writes and Ghost entry/exit passed. Source-launch and
conferencing/capture acceptance are separate checks; WinForms fallback does not
claim background alpha. See [release validation](../docs/testing/2026-10-20-alpha344-release.md).

## How to build

One command, from the project root, after the dev environment (`Install.cmd`)
is in place and Inno Setup 6/7 is installed. On this machine Inno Setup 7 is
installed per-user at `%LOCALAPPDATA%\Programs\Inno Setup 7\` with the
command-line compiler `ISCC.exe` in it; `tools/build_release.ps1`
(`Find-InnoCompiler`) resolves it in this order: `$env:ISCC_PATH`, then
`%LOCALAPPDATA%\Programs\Inno Setup 7|6\ISCC.exe`, then the same under
`Program Files`, then `ISCC.exe` on `PATH`.

```powershell
.\BuildRelease.cmd
```

`BuildRelease.cmd` accepts no flags. It installs/checks the pinned build tools,
cleans old output, runs every test, builds/smokes the lightweight app and exact
Setup, and reuses the published immutable Local Runtime instead of rebuilding
about 1.9 GB for every app update. For development diagnostics only,
`tools/build_release.ps1` retains `-SkipFrontend`, `-SkipTests`,
`-SkipInstaller`, `-SkipRuntime`, `-PortableZip`, `-NoClean`, and
`-InstallBuildDependencies`; a manifest records which gates were enabled so a
partial build cannot be mistaken for the canonical profile.

Normal app-release artifacts are the small
`MeThemRecorder-<version>-Setup.exe`, `SHA256SUMS.txt`, and
`release-manifest.json`. `BuildRuntime.cmd` additionally produces the
two indexes — one for `cu126-v4` (2.005 GB in two 1.9 GB parts, 4.34 GB
installed) and one for `cpu-v4` (0.308 GB single asset, 0.92 GB installed) —
their ordered
`.tar.zst[.partNNN]` assets, and one cumulative `LOCAL_RUNTIME_SHA256SUMS.txt`.
Each index records the full archive hash, installed size, protocol/device
capabilities, and each part's size/SHA-256; parts are capped at 1.9 billion
bytes. These artifacts are git-ignored; `config.APP_VERSION` owns the app
version, while `LOCAL_RUNTIME_VERSION`, `LOCAL_RUNTIME_CPU_VERSION`, and
`LOCAL_RUNTIME_RELEASE_TAG` identify the independent runtime compatibility line.

## Publish for application updates

The public `JakovJL/me-them-recorder-releases` repository contains binaries and
release notes only; the source repository remains private. After the canonical
build succeeds, prepare a non-empty Markdown notes file and run:

```powershell
.\tools\publish_release.ps1 -NotesFile .\release-notes.md
```

The script re-checks the canonical profile, version, installed-Setup smoke
result, Setup filename, and SHA-256 before contacting GitHub. It creates a draft,
uploads the Setup and `SHA256SUMS.txt`, and publishes only after both assets are
present. Alpha versions become prereleases. Publishing warns at 1.8 GiB and
fails before GitHub's per-asset 2 GiB ceiling. A duplicate tag is rejected.
Before creating the release, the script commits the notes as
`release-notes/<tag>.md` on the releases repository's default branch, so the
new tag points at a fresh commit and the repository's tags page shows the real
release date instead of the bootstrap commit's date.
Never delete or move a tag that has a published release: GitHub converts that
release back to a **draft** (hiding it from the updater and public page), and
republishing resets its public date (`published_at`) to the republish moment —
the API has no way to set it back. The publish script never touches an
existing tag; it only advances the branch before `gh release create`.

## Publish the Local Runtime

Build and publish both runtime variants only when the configured stable tag does
not exist:

```powershell
.\BuildRuntime.cmd
.\tools\publish_runtime.ps1
```

The publisher requires a canonical manifest and passed CUDA and CPU smoke tests,
verifies the cumulative checksum for both indexes and every archive part,
enforces GitHub's 2 GiB per-asset ceiling, uploads both indexes and all parts
together, and rejects an existing tag. Publish the runtime release first; only
after `local-runtime-v4` is visible should the application release be published,
because a new app build cannot download a runtime that is not yet in GitHub.
Never overwrite a published runtime release: if the worker protocol or packaged
local stack changes incompatibly, increment
`LOCAL_RUNTIME_VERSION` / `LOCAL_RUNTIME_CPU_VERSION`, the release tag, and
protocol as appropriate. Ordinary app releases publish only the small Setup and
reuse the installed/runtime assets.

## Automated pre-flight

The pipeline puts Windows System32 first on its own PATH before dependency
analysis. Qt needs the OS ICU API; a host toolchain (for example Poppler) can
otherwise contribute an incompatible ICU DLL. SHA-256 support is resolved at
preflight from the current PowerShell host's own module directory and called
through Microsoft.PowerShell.Utility at finalization, so a Windows PowerShell
child is not confused by inherited PowerShell 7 module paths.

The canonical command performs these checks before the expensive freeze:

1. fails with the relevant PID if `MeThem.exe` or legacy `MeThemRecorder.exe` is still running rather
   than force-closing a recording;
2. verifies Python, PyInstaller, npm, Inno Setup, and the packaging specs;
3. rejects a venv that still contains applied `freeze_patches.py` changes;
4. reads the canonical `config.APP_VERSION`, then cleans `build/` and `release/`.

If an interrupted diagnostic build needs manual inspection,
`python tools/freeze_patches.py check` returns exit 1 with every target marked
`UNPATCHED` in the healthy state.

## Fixed installer policy

`packaging/installer.iss` makes release behavior explicit instead of relying on
Inno Setup defaults:

- per-user install with no UAC, defaulting to
  `%LOCALAPPDATA%\Programs\MeThemRecorder`;
- destination selection is shown on every interactive install and upgrade;
- the previous destination is preselected but never hidden;
- the Ready page always repeats the destination;
- custom shortcut and launch actions follow the selected Setup language;
- the normal AppId remains stable across releases.
- `/UPDATEFROMAPP=1` skips the interactive wizard, reuses the existing install
  directory, and relaunches the app after a verified in-app update.
- the WebView2 profile is created under the writable data root (`gui/host.py`
  passes `storage_path` to `webview.start`), so the installation folder holds
  only Setup-installed files;
- uninstall always removes legacy/fallback `{app}\MeThemRecorder.exe.WebView2`
  and `{app}\MeThem.exe.WebView2`
  profile and asks, in the Setup language and with "keep" as the default,
  before deleting `%LOCALAPPDATA%\MeThemRecorder`; a silent uninstall
  (including the release smoke uninstall) keeps user data (APP-010).

For post-build validation, the final Setup accepts the internal
`/RELEASESMOKE=1` switch. That selects a separate smoke AppId and suppresses
shortcuts, allowing the pipeline to install, run, and uninstall the exact
artifact without changing an existing user installation.

### Main executable name (alpha.338)

The owner selected `MeThem.exe`. PyInstaller's main `EXE` and the installer
shortcut/run/uninstall-icon macro use that name; `COLLECT` still produces the
historical `MeThemRecorder` bundle directory. The build copies the main PE to
`MeThemRecorder.exe` as a compatibility launcher: its early `app.py` entry
forwards argv/environment/cwd to the sibling `MeThem.exe` and exits before
profile or GUI startup. Ordinary old shortcuts therefore reach the new process.
In the build-only `--release-smoke-test` mode the launcher waits for the child
and returns its exit code, with a bounded timeout and owned-child cleanup.

Both bundle and installed-Setup smoke paths exercise the new main and the old
launcher; uninstall must remove both executables. Installer preparation closes
both image names before copying files. Stable AppId/install/data roots,
AppUserModelID, Setup asset names and `MeThemRecorder-mcp.exe` preserve upgrade
and existing external-client registration. Frozen MCP tests cover both GUI names.

`requirements-build.txt` is tracked explicitly despite the general `*.txt`
ignore. It pins PyInstaller/hooks separately from application dependencies;
fresh worktrees no longer depend on an untracked local copy (BUG-024).

## Freeze patches — the part that bites

PyInstaller 6.x + Python 3.12 miscompiles module-level statements that rely on
runtime name binding, and the frozen executable then crashes at import time
with `NameError`. This is a recurring, **class**-level failure, not a single
bug — when you hit one instance, scan for the whole family. Known families
covered by `tools/freeze_patches.py`:

| Package | Pattern | Patch |
|---|---|---|
| `scipy.stats._distn_infrastructure` | bare `del obj` after a `for` loop that iterates zero times in the frozen runtime | `del obj` → `try/except NameError` |
| `torch._numpy.{_ufuncs,_funcs,_dtypes,_ndarray}` | module-level `vars()[name] = ...` loses the `name` binding | `vars()` → `globals()` (semantically identical at module scope) |
| `lightning_fabric` `version.info` | data file not collected → `FileNotFoundError` | not a source patch; added to `collect_all` in the spec |

The patches are applied to the **installed source in the venv** right before the
PyInstaller step and **always reverted** from `.freeze-bak` backups in a
`finally`. The script also deletes the target's `__pycache__/*.pyc`, because
PyInstaller will otherwise reuse a stale bytecode cache whose mtime outranks
the patched `.py` — the patch never reaches the PYZ archive. Patches are
AST-scoped to module-level only (never touch code inside functions).

If a freeze crash appears that the current `freeze_patches.py` does not cover:

1. **Reproduce on a 3-minute probe, not a 15-minute full build.** Create
   `build/probe.py` = `import <broken.module>; print("OK")`, freeze it with
   `python -m PyInstaller probe.py`, run `dist/probe/probe.exe`. This isolates
   the package from the whole ML stack.
2. Identify the failing line and confirm it is module-level (`ast.parse`, walk
   `tree.body`).
3. Add the file to `TARGETS` in `freeze_patches.py` with a rewrite rule, verify
   on the probe, then run the full build **once**.

## Validate the artifact, not just the exit code

A "successful" PyInstaller run can still ship a broken PYZ if a patch silently
did not apply. Before trusting the smoke test, confirm the patch reached the
archive:

```python
from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader
ar = ZlibArchiveReader("build/pyinstaller-work/runtime/LocalRuntime/PYZ-00.pyz")
code = ar.extract("scipy.stats._distn_infrastructure")
print("patched:", any(isinstance(c, str) and "NameError" in c for c in code.co_consts))
```

The base smoke test (`app.py --release-smoke-test`) imports the UI, cloud, and
audio-capture stack without local ML, writes and decodes real 48 kHz WAV, FLAC,
and Ogg Opus files through the same in-process `soundfile` path used after Stop,
and writes `release-smoke-progress.txt`; `COMPLETE` at the end means the base
stack and all source codecs work without an external `ffmpeg.exe`. Since alpha.344,
the early hook points virtual `six.moves` source metadata at `six.py`, and the smoke test also imports
the Qt backend and `gui.qt_window`; this covers the frozen import ordering that
a source-only run misses. The separate
`MeThemLocalRuntime.exe --smoke-test` imports Torch, torchaudio, CTranslate2,
WhisperX, pyannote, and speechbrain before the runtime archive is accepted. Its
300-second cap exists
because a real failure crashes in seconds — a timeout usually means the
diagnostic `sys.settrace` leaked back in or a process is wedged, not that the
app is merely slow.

After Inno Setup finishes, the release pipeline silently installs that exact
Setup into `build/installer-smoke-app`, repeats the frozen smoke test from the
installed path with isolated user data, waits up to 15 seconds for Windows or
antivirus scanning to release the installed executable, and runs the generated
uninstaller. It then polls for the installed executable to disappear for up to
60 seconds: the uninstaller process can exit before its file deletions finish,
and antivirus inspection of a just-executed image can stretch that window past
any fixed sleep. The bounded pre-uninstall check prevents a successful Inno
process from leaving only a transiently locked `MeThemRecorder.exe` behind; the
post-uninstall poll fails the build only if the file never disappears (for
example, when Windows defers the deletion to a reboot).
The smoke AppId is distinct from the product AppId, and the pipeline verifies
that the installed executable is gone before checksums and the release manifest
are written.

## Traps that cost real time

These are not bugs in the app — they are ways the build quietly produces a
broken or unrunnable installer. Each has a fix already baked into the
pipeline; this list exists so the next person recognises the symptom.

- **Installer refuses to run ("program does not support this version of
  Windows").** Caused by `MinVersion` in `installer.iss` being set to a Windows
  11 build (22000). Keep it at `10.0.10240` unless there is a deliberate reason
  to raise the floor; the ML stack runs fine on Windows 10 x64.
- **`base_library.zip` cannot be deleted ("used by another process").** A
  previous manual smoke run left `MeThemRecorder.exe` alive (pythonnet/WinForms
  helper threads do not exit cleanly). Kill it before rebuilding.
- **Patch in `freeze_patches.py` has no effect.** Either the venv `.pyc` cache
  outranks the patched `.py` (script deletes it — do not bypass), or the patch
  ran against a stale backup. Run `python tools/freeze_patches.py check` to see
  the real state.
- **`scipy.signal.tests.*` / thousands of test modules flood the Local Runtime PyInstaller
  analysis.** Do not put `scipy`/`numpy` in the spec's `collect_all` loop —
  they are collected by PyInstaller's built-in hooks. Only add packages that
  genuinely need explicit collection (plugin loaders, model architectures,
  data-file readers like `lightning_fabric`).
- **`Could not locate cudnn_ops64_9.dll` (or other cuDNN 9 errors).**
  `ctranslate2>=4.5` requires cuDNN 9, which the `torch==2.8.0+cu126` wheels bundle.
  This error is a version-mix symptom: an old torch 2.3.1+cu121 (cuDNN 8) sitting
  next to a new ctranslate2. whisperx 3.8.6 additionally pins `torch~=2.8.0` +
  `torchvision` and needs `numpy>=2.1`, so partial upgrades of the GPU stack break
  it — keep the resolved set from `requirements.txt` together (torch first from the
  cu126 index, then the rest). (The old `pkg_resources` trap is gone with
  ctranslate2 4.4.0: nothing in the v4 set imports it, so `setuptools` needs no
  upper cap anymore.)
- **Frozen runtime fails on `libtorchcodec` / ffmpeg DLLs.** pyannote 4 imports
  torchcodec for file decoding, but the wheel needs system ffmpeg DLLs that the
  runtime deliberately does not bundle; the import is try/except-wrapped and the
  app always feeds pyannote the in-memory waveform dict instead. The spec excludes
  `torchcodec` entirely — if a future pyannote starts importing it unconditionally,
  either bundle ffmpeg DLLs or pin pyannote back.
- **Diarization silently degrades to transcript-only in the frozen runtime.** The
  build smoke only imports modules; it cannot catch contract drift. On the v4
  stack whisperx 3.8.6 removed `DiarizationPipeline` from the top-level namespace,
  and the first v4 build froze a worker whose diarization failed at request time.
  Run the frozen-runtime protocol probe (`ping` / `transcribe` /
  `align_and_diarize` against the built `MeThemLocalRuntime.exe`) before
  publishing — see `scratch/v4spike/probe_frozen.py` for the reference driver.
  The app-side fix (engine-owned `_ManagedDiarizer`) landed in α.261.
- **Smoke test times out at 300s with no `NameError`.** Check that
  `runtime_bootstrap.py` does not re-enable `sys.settrace` (it traced every
  runtime hook frame and made the frozen import pathologically slow). The hook
  must only write a small bootstrap checkpoint.
- **Frontend tests fail with `EPERM` on `frontend/tests/.compiled.lock`, or the
  lock-timing test misses its budget.** Run the frontend suite one file at a
  time (`node --test --test-concurrency=1`), as the documented command does. The
  release pipeline used to run files in parallel: they contended for the
  compiled-component lock, and under load the timing test failed.
- **Frontend tests look for `frontend/frontend/src/...` and fail with
  `ENOENT`.** Run Node from the project root, as in the documented command.
  The release pipeline supplies absolute test filenames, but some fixtures
  resolve component paths relative to the current directory.
