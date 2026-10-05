# Me/Them Recorder 0.1.0-alpha.270

Changes since **0.1.0-alpha.269**.

## Notifications and background work

- Notifications have a readable severity label, icon, and keyboard-accessible
  dismiss button. Long messages wrap within the window. Their four-second
  timer pauses during hover or keyboard focus; errors and warnings remain in
  the current session’s Messages log after dismissal.
- Notifications and their announcement regions remain accessible inside the
  active dialog, including nested windows, without moving focus on arrival.
- Summary, Q&A and live transcript containers no longer announce every token,
  clock tick or lag update. A separate channel reports stages, completion and
  errors; pending obsolete stages are replaced by the latest state.
- Download, setup and analysis progress have accessible names and real values.
  Unknown totals use an indeterminate indicator instead of a misleading 0%.
  Async errors stay visible beside recovery actions.
- A summary refresh keeps the previous result until the replacement succeeds.
  Cancel, provider failure and reopening the meeting preserve its saved summary.

Both visual styles and both themes are retained. New notification text is
translated into all 15 interface languages. No settings or file-format migration.
