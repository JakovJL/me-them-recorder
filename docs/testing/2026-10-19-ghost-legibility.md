# Ghost readability and shortcuts — alpha.340

Date: 2026-10-19. Local source preview only; no release, push or PR.
Owner asked to check text/buttons over arbitrary desktop backgrounds, reduce
chrome and show only a short complete shortcut list opened by a real hotkey.

## Findings and behavior

Actual alpha.339 source-host snapshots over an owned white backdrop at 20%
confirmed pale text, opacity labels and answer-view switches lost contrast.
The same problem appeared against a multicolour 22px checker pattern.

Alpha.340 adds a theme-matched glyph halo owned by
`theme.css:--ghost-text-halo`. Controls, opacity controls and answer-view segments
keep their own opaque theme surfaces; disabled controls remain visibly neutral.
The panel's alpha remains exactly the user value; no native global fading or
new opaque canvas is introduced. Answer provider/model/question metadata and
normal native-status explanations move under the info icon. Exceptional capture
and hotkey failures still remain visible in the overlay.

Alt+9 is the new configurable `interview_hotkey_help`. Its button shows the
actual binding. The popup contains only nine short shortcut rows in two columns,
without explanatory paragraphs or scrolling; a separate info icon holds those
explanations. It can briefly grow the window to fit and returns to compact
answer-fitted height on close. Start/Stop labels are short, and no extra live
conversation heading occupies the left pane.

## Native source-host verification

The isolated probe uses real app.py, Qt host, event polling and built frontend,
with synthetic conversation/answers and its own controlled background widget.
It never starts an audio session or provider request. Only owned surfaces are
captured. Capture affinity is cleared on that diagnostic window for screenshots
and restored afterward; the owner's preview exclusion remains enabled.

- Dark app theme: white, black, text-document and multicolour checker backgrounds,
  each at 20/60/100% = 12 actual source-host snapshots before and after changes.
- Light app theme: additional white/black backdrop samples at 20% confirm the halo
  follows the theme's inverse surface and controls retain their own contrast.
- Actual injected Alt+9 goes through Windows RegisterHotKey, native ID9, host
  dispatch, backend event, frontend poll and the GhostPanel help subscription.
- At600px width the shortcut sheet has 9 rows, scrollHeight=clientHeight=172,
  and all content fits. At520px native minimum width it still has 9 rows with
  scrollHeight=clientHeight=172, bottom 214.5 inside viewport 223. Closing restores
  a 193px window. There is no shortcut-sheet scrollbar.
- Owner preview was freshly verified idle by UIAutomation Start, then reopened.
  It reports alpha.340, no recording, capture excluded, all 9 actions registered
  and no hotkey errors. Position(578,93), width 600 and user opacity 45% were
  preserved. A real Alt+9 on this preview exposed all Alt+1…9 UIAutomation labels;
  window height changed 193 ->223 ->193 when opened and closed.

On the busiest background at 20%, background content still competes with the
answer despite stronger glyph edges. Higher opacity is visibly calmer. This is
an observed limitation, not a blanket WCAG/accessibility certification.

## Tests and review

- Focused backend 122 passed: settings, Ghost state/recovery, native hotkey
  registration and host. Backend inventory 1710 collected.
- Full frontend 937 passed; the final reviewed pending-help fix additionally
  passed 19 focused Ghost/store/component checks. Final production build passed.
- Requirement links: 68 requirements, 43 acceptance criteria, 50 manual scenarios.
- OpenCode supplied isolated settings/store/localization/test edits, but its
  implementation run timed out before a handoff. Codex inspected and integrated
  the actual diff and verified it independently.
- The real native check caught two missing integration links: native hotkey ID
  registration and the old frontend poll filter that ignored help actions.
  Both were corrected, with regression coverage of the actual dispatch path.
- One completed bounded OpenCode review of the final shortcut path found a real
  edge case: skip-first subscription could drop help received before mount.
  A consumed-count function now processes pending requests on mount without
  replaying handled requests. Off-mode help is ignored; component tests cover
  both pre-mount help and remount. No review loop was used to chase approval.

The task-owned artifacts are in
`%TEMP%/ghost-legibility-check-20261019/`: before/after JSON, screenshots, build
and test logs, native probe and completed review event log. Frozen Qt packaging,
real audio/providers, conferencing capture matrix, NVDA and final owner
acceptance remain separate pending work. Main-worktree changes were preserved.
