# Ordinary shortcut launch — Ghost alpha.340

Date: 2026-10-19. Owner requested the current Ghost version from the ordinary
shortcut, for everyday use. This is a local launcher configuration change;
application source/version was not changed and no release was built/published.

Updated existing `Me Them Recorder.lnk` files on Desktop, in the original
project folder and in the user's pinned TaskBar directory. Before mutation,
exact shortcut files and original target/arguments/working-directory/icon were
backed up under `%LOCALAPPDATA%/MeThemRecorder/source-launch/backups/`.

The shortcuts keep the existing main project's Python 3.12 environment and now
invoke `%LOCALAPPDATA%/MeThemRecorder/source-launch/launch.pyw`, with the Ghost
worktree as working directory. The minimal launcher selects built production
assets and Qt/PySide6 from the current Ghost worktree. It uses the owner's
ordinary main-project data directory, including settings, CV, credentials,
history, models and runtimes. `interview_ghost_default` is explicitly false:
startup opens the ordinary interface, and Ghost remains an explicit action.
The initial shortcut configuration incorrectly used the diagnostic interview
profile and entered Ghost immediately; this was corrected after owner feedback.
The normal settings and launcher were backed up before this correction; only
the Ghost automatic-entry preference was changed in the normal settings.
The main worktree's application source and Python environment remain unchanged.

Pinned Qt 6.10.2/QtPy dependencies were copied from the already verified temporary
installation into permanent `source-launch/deps/qt-6.10.2/`. Key renderer/core/
Python package hashes match. Startup no longer depends on temporary preview or
diagnostic folders. The stable launcher was syntax-checked. The earlier
diagnostic-profile model/runtime preflight does not validate the normal profile.

Actual validation:

- Launched the existing ordinary Desktop shortcut through Windows Shell.
- Native window `Me/Them Recorder 0.1.0-alpha.340`, PID 488, HWND 8129102,
  geometry 1100×760: ordinary interface at startup. The normal profile remains
  in Call mode with automatic Ghost entry disabled.
- UI Automation did not expose descendant buttons in this normal-window check;
  it is not evidence for recording controls or the rendered content.
- QtWebEngineProcess.exe is running from the permanent dependency folder.
- Opened the existing pinned shortcut as a second activation: the app log
  confirms single-instance activation, original GUI PID remains 488 and only
  the normal Python launcher/child process pair remains; no duplicate GUI.
- Windows Shell was notified to refresh changed shortcuts. Exact active target
  metadata and verification JSON are in the permanent source-launch directory.

This validates source startup and repeat activation, not an audio/provider call
or frozen installer. No recording was started by the agent.
