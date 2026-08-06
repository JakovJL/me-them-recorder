# Audit 3 — installer, updater, and tray

Scope: Windows Setup, in-app update, release selection, downloads, close/tray
behavior, clean-machine install, and uninstall.

## Findings

### P1 — In-app update may install a duplicate copy from a custom directory

Locations: `gui/web_api.py:1291-1298`, `packaging/installer.iss:20-21,66`.

The audit claims that `/UPDATEFROMAPP=1` launches Setup silently without
proving that the current executable belongs to the installer destination.
When the app was installed to a custom directory or launched from a portable
location, Setup may install to the default directory, leaving the running
installation orphaned.

Suggested verification: install to a custom directory, invoke in-app update,
and assert the same directory is updated and only one installation remains.

### P1 — Failed Setup can leave update state stuck at installing

Locations: `gui/web_api.py:1285-1318`, `packaging/installer.iss:73-74`.

The audit claims the update worker launches Setup but does not inspect its exit
code or restore a retryable state when Setup fails. A failed update may leave
the next launch showing a permanent `installing` state.

Suggested verification: use a fake Setup process that exits non-zero and
assert the update state becomes `available` or `error`, with retry possible.

### P2 — Current-version partial download is deleted on restart

Location: `updater.py:375-393`.

The audit claims `cleanup_old_downloads()` treats a current-version `.part` as
stale, defeating resume after an interrupted update and application restart.

Suggested verification: preserve a current-version partial, run cleanup, and
assert it survives. Update the existing test if it encodes the opposite.

### P2 — Installer smoke has no timeout around Setup itself

Locations: `tools/build_release.ps1:208-215`.

The audit notes that frozen app smoke has a timeout but `Start-Process -Wait`
around Setup/uninstaller has no independent timeout. A wedged Inno process can
block a release build indefinitely.

Suggested verification: fake a Setup process that never exits and assert the
build pipeline aborts with a bounded diagnostic.

### P2 — Possible double launch when Setup runs over a tray-hidden app

Location: `packaging/installer.iss:73`.

The audit claims that a tray-hidden app may not be closed by Inno's
`CloseApplications=yes`, allowing the `[Run]` entry to start another instance.

Suggested verification: run the app hidden in tray, launch Setup manually, and
assert only one process/tray icon remains after installation.

## Model self-withdrawals

The audit considered but rejected as current bugs: checksum verification,
normal interrupted-download handling, prerelease ordering policy, clean
machine smoke isolation, standard uninstall behavior, and the basic tray
close/restore flow.

## Status

These are model-generated candidates. No production fix was applied.
