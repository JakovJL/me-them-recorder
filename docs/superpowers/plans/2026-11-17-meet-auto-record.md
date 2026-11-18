# Meet Auto-Record Implementation Plan

> **For agentic workers:** Execute the tasks inline in this workspace, one
> writer at a time. No OpenCode/DeepSeek unless the owner says so. Every fact
> the work relies on is either listed as verified below or checked in the task
> that needs it (AGENTS.md "Check facts you are not sure of").

**Goal:** When the user turns it on, joining a Google Meet call in a browser
starts a recording according to the meeting's remembered rule, and leaving the
call stops it. No Google account, no network, nothing visible while it is off.

**Architecture:** A new package `meet_auto/` (registry presence, window
identification, a pure controller, a watch thread) and a bridge mixin
`gui/webapi/meet_auto.py`. Starts and stops travel the existing global-hotkey
channel into the frontend's `start()` / `stop()`, so every readiness check and
dialog stays as it is. A new `discard_recording()` drops an auto-started
session in its first 30 seconds. Settings keys `meet_*`, a Settings section,
a Recorder card and a tray checkbox complete it.

**Tech stack:** Python 3.12 stdlib (`winreg`, `ctypes`), pythonnet with .NET
`UIAutomationClient` (already shipped), Svelte 5, pytest, Node tests. No new
pip or npm dependency.

**Design:** [Required behavior](../specs/2026-11-17-google-meet-auto-record-design.md).
**Covers:** MEET-001…MEET-005 (registered in Task 0).
**Baseline:** `0.1.0-alpha.397`, `main` at `0e89135`. The spec and this plan
sit uncommitted in the owner's working tree on
`codex/docs-cleanup-version-policy` next to unrelated docs-cleanup changes;
agree with the owner how to commit them before cutting
`codex/meet-auto-record` from `main`.

## Facts this plan relies on

Verified on the owner's PC on 2026-11-17 (evidence in
`scratch/meet-check-2026-11-17/`, git-ignored):

| Fact | How |
|---|---|
| Windows sets `LastUsedTimeStop == 0` for the exe holding the mic and clears it about 1.5 s after release | 3 s capture from `.venv` Python |
| Edge stays marked for a whole Meet call, also while muted and while the Meet tab is in the background | real call, `watch_meet.py` log |
| The mark clears about 3 s after leaving the call | same log |
| During the call the Edge window title is `Meet - <meeting name> и еще 13 страниц — Личный: Microsoft​ Edge` (no link code); with the tab in the background Meet opens a picture-in-picture window titled `Meet - <meeting name>` | same log |
| The link code is readable from the address bar via UI Automation, from PowerShell and from Python + pythonnet (full assembly name needed: `UIAutomationClient, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35`) | `uia_address.py` |
| The address-bar name is localized («Адресная строка и панель поиска»), so match the first Edit whose value is a `meet.google.com` URL | same |
| The selected tab's UIA name is the page title plus an Edge suffix after `NBSP–` (`Google Meet\xa0– Использование памяти\xa0– 208 МБ`); after leaving a call the page title is `Google Meet` | `uia_tabs.py` |
| A recurring series keeps one Meet link on all dates | owner's calendar, 3 series |
| pythonnet ships in the built app (`build/dist/MeThemRecorder/_internal/pythonnet/runtime/Python.Runtime.dll`) | file present |
| `audio/` writes files only at save (`audio/io.py`); the Interview trace writer (`gui/webapi/interview_trace.py`) persists events on its own thread during a session | grep |

Not verified (each has a task that settles it): the selected-tab name *during*
a call (Task 3); UIA latency (Task 3); `UIAutomationClient` loading inside the
frozen app (Task 8); Chrome and Firefox (Task 8); everything else a session
writes in its first 30 s (Task 1).

## Global constraints

- Off by default. While `meet_auto_record` is false: no thread, no registry or
  window reads, nothing in the Recorder or tray.
- No network calls. No new dependency.
- No existing `WebApi` method changes its signature (`configure_tray`,
  `start_recording` stay as they are); only new methods are added.
- Integrity: `discard_recording()` acts only on the auto-started session it
  was issued for and only in its first 30 s; it never touches saved meetings;
  existing atomic saves, draft recovery and the failed-write Retry path stay
  untouched.
- Window titles, tab names, addresses and meeting names never go to
  `logs/app.log`; log only the link code's presence and the decision.
- Every user-facing string in all 15 locales; docs updated in the same commit
  as the code; `npm --prefix frontend run build` after frontend changes;
  `tools/req.py --check` green.
- The app runs from this workspace (`launch.pyw`): before switching branches or
  rebuilding `frontend/dist`, make sure the owner's running app is closed or
  ask.
- Version: one prerelease bump (current + 1; read the actual value first) in
  the commit that makes the feature visible (Task 6). No push, merge, PR or
  release.

## Task 0 — Register MEET-001…005

Files: `docs/requirements/PRODUCT_REQUIREMENTS.md`,
`docs/requirements/ACCEPTANCE_CRITERIA.md` (AC-MEET-001…005),
`docs/testing/TRACEABILITY.md`, `docs/testing/MANUAL_SCENARIOS.md`
(TC-MEET-001…), following an existing family (`python tools/req.py INT-015`
shows the shape).

- Requirement texts from spec §11; acceptance criteria from spec §§3–7.
- Manual scenarios: new meeting prompt; "always" + rejoin the same series;
  "never"; «Не записывать» within 30 s; leave → stop; Interview series with a
  profile; hidden window; tray pause; feature off.

Done when `tools/req.py --check` passes and `tools/req.py MEET-002` lists its
criteria and scenarios.

## Task 1 — `discard_recording()` (backend, tests first)

Files: `gui/web_api.py` (next to `_stop_ephemeral_recording`), a new test
`tests/test_meet_discard.py`.

1. **Settle what a session writes in 30 s.** With the autouse temp output
   directory, start a synthetic Call session and an Interview session (trace
   persistence on), let the live worker and an Interview suggestion run, list
   every file created. Record the answer in the commit message and
   `BACKEND.md`.
2. **Session ownership.** The watch thread issues a one-time token with the
   `meet-start` event; after a successful `start_recording` the frontend
   calls `claim_meet_session(token)`. The backend binds the token to the
   session only if it is unused, fresh (≤ 10 s) and the session started after
   it was issued. Only a claimed session can be discarded or auto-stopped.
3. **Discard.** Under the stop lock: refuse unless the session is claimed,
   elapsed ≤ 30 s and not `_saving_recording`. Then `session.stop()`,
   `_stop_live_worker()`, clear `_live_segments`, Interview trace `forget(stem)`
   and delete the stem's trace file only if this session created it, any other
   file found in step 1 likewise, `_finish_recording_context(session)`,
   `session = None`, bump `_live_gen`, publish `state idle` / `has_wav false`,
   restore the tray tooltip. Return `{ok: true, discarded: true}`.

Tests: no files remain after discard (Call and Interview); refused after 30 s
(injected clock), for an unclaimed/manual session, while saving; a second
discard is a no-op; a stale token never binds.

## Task 2 — `meet_auto/presence.py`

- `browsers_holding_mic(open_key=winreg.OpenKey) -> frozenset[str] | None`:
  enumerate `ConsentStore\microphone\NonPackaged`, return browser exe names
  (`chrome.exe`, `msedge.exe`, `firefox.exe`, `brave.exe`, `opera.exe`,
  `vivaldi.exe`) whose `LastUsedTimeStop == 0`; `None` when the key cannot be
  read (feature reports "not available on this computer").
- Tests (`tests/test_meet_presence.py`) with a fake registry: in use, released,
  missing value, missing key, non-browser exe ignored.

## Task 3 — `meet_auto/identify.py`

- `identify_meet(browsers) -> MeetCall | None`, `MeetCall(code: str | None,
  title: str, browser: str)`.
- Top-level windows of class `Chrome_WidgetWin_1` owned by a browser that holds
  the mic (Firefox class and UIA tree: not verified, Task 8). One UIA pass per
  window through pythonnet:
  - code: first Edit whose value matches
    `^(https?://)?meet\.google\.com/([a-z]{3}-[a-z]{4}-[a-z]{3})`;
  - title: the selected TabItem's name cut at the first ` –`, then
    `Meet - <title>` → `<title>`; `Meet` / `Google Meet` → empty title;
  - fallback title: window title after `Meet - `, cut at ` — `; the Edge
    "and N more pages" tail is localized and may stay — the title is only a
    default the user can edit once per meeting.
- `is Meet` = a code was found or the page title starts with `Meet - `.
- Runs on the watch thread, time-boxed (3 s) and never on the UI thread.
- **Check here:** on a real call (owner says «я в мите», agent reads), confirm
  the selected-tab name during the call and measure one UIA pass; write both
  into the spec §4.
- Tests (`tests/test_meet_identify.py`): pure parsers on the verified samples
  (window title above, PiP title, `Google Meet\xa0– …`,
  `https://meet.google.com/aqg-tvmq-bjs?authuser=0`, a non-Meet page); the
  UIA layer behind an injected function.

## Task 4 — `meet_auto/controller.py` (pure)

- Inputs per tick: time, `presence`, a lazy `identify`, recording state
  (`idle | recording | saving | other-work`), whether the current session is
  claimed, settings (`meet_new_meeting`, `meet_stop`), rules, session pause.
- Outputs: `start(call, rule)`, `prompt(call)`, `discard()`, `stop()`,
  `remember(code, rule)`, `log(event)`.
- Behavior exactly as spec §5: browser grabs the mic → identify once → rule
  `always` start, `never` nothing, new → by setting (`ask`: start and prompt;
  no answer in 30 s = "only now"; "never" = discard + remember;
  `record`: start + remember `always`); release ≥ 60 s with `meet_stop=leave` →
  stop (claimed session only); user stopped manually → no restart until the
  browser releases the mic; rejoin after release → new start; busy app → log
  and skip; paused → nothing.
- `meet_rules` upkeep: `last_seen` on every start, cap 500 by oldest
  `last_seen`.
- Tests (`tests/test_meet_controller.py`): one case per bullet above plus two
  browsers and a non-Meet mic grab.

## Task 5 — Settings, watch thread, bridge mixin

Files: `settings.py`, `meet_auto/watch.py`, `gui/webapi/meet_auto.py`,
`gui/web_api.py` (mixin, lifecycle), `gui/host.py` (dispatch helper beside
`_hotkey_action`), `gui/tray.py`.

- Settings keys (spec §8) with defaults and normalization in load; old files
  load unchanged. Tests `tests/test_meet_settings.py`.
- Watch thread: tick every 2 s; started in `WebApi.__init__` after
  `_prewarm_at_startup()` when enabled; started/stopped by the toggle; stopped
  in `prepare_close`.
- Before a start: apply the meeting's engine/mode/profile through the existing
  `set_engine` / `set_mode` / `select_interview_profile`, remember the
  previous values, restore them after that session ends unless the user changed
  them meanwhile. Nemotron not ready → keep the sidebar model; not ready
  either → log and skip; never download.
- Dispatch `meet-start` (detail: token, code, title, remembered
  `them_name`, prompt flag) and `meet-stop` through `evaluate_js` like the
  hotkeys; queue them until the window is loaded, as `dispatch_hotkey` does.
- New bridge methods: `get_meet_auto_state()`,
  `set_meet_auto_settings(patch)`, `answer_meet_prompt(code, choice)`,
  `set_meet_rule(code, rule)`, `delete_meet_rule(code)`,
  `claim_meet_session(token)`, `discard_recording()`,
  `set_meet_paused(paused)`, `configure_tray_meet(label)`. Events:
  `meet_state`, `meet_prompt`.
- Tray: a checkbox item (pystray `checked=`) shown only while
  `meet_auto_record` is true; it toggles a session pause (not persisted, cleared
  on restart), so pausing never hides the switch itself.
- Tests `tests/test_meet_bridge.py`: no thread or reads while off; toggle
  lifecycle; rule CRUD and validation; claim; settings restore after a session;
  pause; sentinel title/address never in the log.

## Task 6 — Frontend

Files: `frontend/src/lib/meet-auto.js`, `frontend/src/lib/recorder.js`,
`frontend/src/App.svelte`, `frontend/src/components/MeetAutoCard.svelte`,
`frontend/src/components/SettingsMeetSection.svelte`,
`frontend/src/components/SettingsDialog.svelte`,
`frontend/src/lib/settings-nav.js`, store wiring for `meet_state` /
`meet_prompt`, `frontend/src/lib/i18n/locales/meet-feature.js` (15 locales).

- `meet-start`: fill title / them name only if the form fields are empty,
  `start('meet')`, then `claim_meet_session(token)`. `startOnce` must report
  success to its caller (today it returns nothing; check every caller).
  Origin `meet` never shows the hotkey hint. `meet-stop` → `stop('meet')`.
- `MeetAutoCard`: new-meeting prompt (Always / Only now / Never), the 30 s
  «Не записывать», the quiet "Meet auto-record is on" line.
- `SettingsMeetSection` after `recording` in `SETTINGS_NAV`: the switch, new
  meetings, stop, model, remembered meetings (title, code, rule, mode/profile,
  summary, last seen; edit, delete), the privacy line, "not available on this
  computer" when presence is `None`.
- Summary after save for a claimed session whose rule has `summary` on: the
  same action as the Summary button.
- Tests: `frontend/tests/meet-auto.test.mjs`, `meet-settings.test.mjs`,
  the existing locale completeness test; then the build.
- Version bump in this commit (feature becomes visible), README "Status".

## Task 7 — Docs

Same commit as the code they describe: `FRONTEND.md` (bridge methods, events),
`docs/FRONTEND_STRUCTURE.md` (new components and libs), `BACKEND.md` and
`ARCHITECTURE.md` (`meet_auto/`, the flow, what a session writes in 30 s),
`README.md` (settings keys, test counts, structure), `AGENTS.md` repository
map (`meet_auto/`), `docs/UX-CONTRACT.md` (auto-start and discard lines).

## Task 8 — Verification

- `pytest tests/ -q`, `node --test --test-concurrency=1 frontend/tests/*.test.mjs`,
  the frontend build, `tools/req.py --check`.
- Real Meet in Edge with the built frontend (TC-MEET-*), window in the tray
  included. Chrome and Firefox if installed; otherwise state that they are not
  verified.
- Frozen app: in the next release build smoke, confirm `identify_meet` finds
  the code (pythonnet + `UIAutomationClient`). `BuildRelease.cmd` wipes
  `build/` — copy any evidence out first.
- Self-review of the diff: data loss (discard), races (token/claim, tick vs.
  manual Stop), privacy (logs), off-state inertness.
- When shipped: move the PLANS.md section to `docs/PLANS_ARCHIVE.md`, add one
  line each for spec and plan to `docs/archive/README.md`, delete both files.
