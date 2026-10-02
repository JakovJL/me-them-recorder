# Me/Them Recorder 0.1.0-alpha.268

Changes since the previous release, **0.1.0-alpha.266**.
Local-first Windows recorder for microphone and system audio, transcription,
speaker-aware meeting notes, summaries, and Q&A.

## Installer and data cleanup

- **Uninstall no longer leaves hidden gigabytes behind.** The WebView2
  profile now lives in the user data root instead of next to the installed
  executable, uninstall always removes a legacy
  `MeThemRecorder.exe.WebView2` folder, and it asks — in the installer's
  language, with "keep" preselected — whether to also delete
  `%LOCALAPPDATA%\MeThemRecorder` (settings, meetings, recordings, downloaded
  models and runtimes). Silent uninstall keeps user data, and reinstalling
  after a full cleanup starts fresh with the setup guide.

## UI polish

- **The first-run guide is icon-free and quieter:** the path cards carry a
  title plus a one-line description instead of an icon and a run-on label,
  a "Step N of 3" counter with a three-segment track frames the wizard, a
  Back button moves between steps without clearing the mic/path facts, and
  a finished path shows an explicit ready line. The local-component
  consent dialog drops its icon set too (text-only rows, one size line).
