# Me/Them Recorder 0.1.0-alpha.269

Changes since **0.1.0-alpha.268**.

## Dialogs and keyboard navigation

- All shared dialogs keep Tab and Shift+Tab inside the active window. Nested
  dialogs make the background inactive and restore focus to the parent and
  then the opener. Hidden, disabled and removed controls are handled safely.
- Rename prompts start in the text field and include it in the Tab cycle;
  confirmations start on Cancel. Busy/setup dismissal guards remain in force.
- Dropdowns focus an explicitly named listbox, support arrows, Home/End,
  Enter/Space and type-ahead, and skip unavailable options. Escape closes the
  list first; the next Escape closes the dialog. Lists fit the window edges
  and escape scrolling-panel clipping, with a visible active-option outline.
- Transcript actions use a keyboard-accessible disclosure with focus return.
  Space on a button or listbox no longer triggers the recording shortcut.
- History search uses the shared focus halo; solid keyboard outlines use the
  readable accent in both light and dark themes. Dialog descriptions and default
  close labels reuse translations available in all 15 interface languages.

Both visual styles and both themes are preserved. No settings migration or
transcript format change is required.
