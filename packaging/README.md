# Packaging — release build runbook

This folder builds the standalone Windows installer. It is read by both humans
and coding agents; read it **before** running or changing the release pipeline.
The canonical narrative docs (`ARCHITECTURE.md`, `BACKEND.md`, `FRONTEND.md`,
`README.md`) describe *what the app is*; this file describes *how to produce a
shippable `.exe`* and the traps that the frozen build keeps stepping into.

## Files in this directory

| File | Role |
|---|---|
| `MeThemRecorder.spec` | PyInstaller onedir spec. Lists which ML packages are `collect_all`'d, embeds the frontend `dist/`, icon, and Windows version info. |
| `installer.iss` | Inno Setup definition. `MinVersion` gates which Windows versions can run the installer (see "Traps"). |
| `runtime_bootstrap.py` | PyInstaller runtime hook (earliest code in the frozen process). Writes a bootstrap checkpoint during the smoke test only; must stay cheap. |

Companion build tooling lives in `tools/`:

| File | Role |
|---|---|
| `tools/build_release.ps1` | End-to-end release pipeline (7 steps: tools check → clean → frontend → tests → PyInstaller → smoke → installer + checksums). |
| `tools/freeze_patches.py` | Applies/reverts source patches that work around PyInstaller+Python 3.12 module-level bytecode bugs (see "Freeze patches"). |
| `tools/write_version_info.py` | Generates `build/windows-version-info.txt` from `config.APP_VERSION` for the EXE metadata. |

## How to build

One command, from the project root, after the dev environment (`Install.cmd`)
is in place and Inno Setup 6/7 is installed:

```powershell
.\tools\build_release.ps1
```

Flags: `-SkipFrontend`, `-SkipTests`, `-SkipInstaller`, `-PortableZip`,
`-NoClean`, `-InstallBuildDependencies`. Use `-SkipFrontend` when only the
Python bundle changed and the frontend `dist/` is current — it saves a minute.

Artifacts land in `release/`:
`MeThemRecorder-<version>-Setup.exe`, `SHA256SUMS.txt`, `release-manifest.json`.
All three are git-ignored (huge); the source of truth for the version is
`config.APP_VERSION`.

## Pre-flight checklist (do this every time, not just when something breaks)

1. **Kill lingering processes.** The frozen app can leave `MeThemRecorder.exe`
   (or its torch/pythonnet helper threads) alive after a manual smoke run, and
   they lock `base_library.zip` so the next `--clean` cannot delete it:
   ```powershell
   Get-Process MeThemRecorder -ErrorAction SilentlyContinue | Stop-Process -Force
   ```
2. **Remove stale build dirs** if you aborted mid-build:
   ```powershell
   Remove-Item build/dist, build/pyinstaller-work -Recurse -Force -EA SilentlyContinue
   ```
3. **Confirm venv sources are unpatched** (the build patches and reverts; a
   leftover patch means the next build double-patches or fails):
   ```bash
   python tools/freeze_patches.py check   # exit 1 (UNPATCHED) is the healthy state
   ```
4. Confirm `config.APP_VERSION` is bumped per the SemVer rules in `AGENTS.md`
   and that `README.md`/`AGENTS.md` "Current release" strings match it.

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
ar = ZlibArchiveReader("build/pyinstaller-work/MeThemRecorder/PYZ-00.pyz")
code = ar.extract("scipy.stats._distn_infrastructure")
print("patched:", any(isinstance(c, str) and "NameError" in c for c in code.co_consts))
```

The smoke test (`app.py --release-smoke-test`) imports every heavy module
inside the frozen EXE and writes `release-smoke-progress.txt`; `COMPLETE` at
the end means the whole ML stack is importable. Its 300-second cap exists
because a real failure crashes in seconds — a timeout usually means the
diagnostic `sys.settrace` leaked back in or a process is wedged, not that the
app is merely slow.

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
- **`scipy.signal.tests.*` / thousands of test modules flood the PyInstaller
  analysis.** Do not put `scipy`/`numpy` in the spec's `collect_all` loop —
  they are collected by PyInstaller's built-in hooks. Only add packages that
  genuinely need explicit collection (plugin loaders, model architectures,
  data-file readers like `lightning_fabric`).
- **Smoke test times out at 300s with no `NameError`.** Check that
  `runtime_bootstrap.py` does not re-enable `sys.settrace` (it traced every
  runtime hook frame and made the frozen import pathologically slow). The hook
  must only write a small bootstrap checkpoint.
