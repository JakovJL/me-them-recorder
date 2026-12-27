# Requirements traceability

This matrix is intentionally compact. It shows where a requirement is
specified and where it is checked. `Automated` means that a current test suite
already covers the behavior; `Target` means automation should be added or
expanded.

| Requirement | Acceptance criteria | Manual cases | Automation status |
|---|---|---|---|
| REC-001, TRN-001, TRN-002 | AC-REC-001 | TC-REC-001, TC-TRN-009 | Automated: bridge/engine, recording-context ownership/flush/Stop/import, and post-Stop cassette tests; native metadata checks and manual device coverage |
| REC-002 | AC-REC-004 | TC-REC-006 | Automated: Room/import maximum-speaker propagation, WhisperX result-shape regression, warned diarization fallback, and 3+ identity/name persistence; manual audio-quality flow required |
| REC-003 | — | TC-REC-002 | Automated: recording state tests |
| REC-004 | AC-REC-002 | TC-REC-001 | Automated: Stop state tests; manual device coverage required |
| REC-006 | AC-REC-006 | TC-REC-009 | Automated: `tests/test_deferred_passes.py`, `tests/test_history_after_cancelled_transcription.py`, `frontend/tests/deferred-start.test.mjs`; manual Windows pass with real capture required |
| REC-007 | AC-REC-007 | TC-REC-010 | Automated: `tests/test_deferred_passes.py`, `tests/test_admission_table.py`, `frontend/tests/open-during-pass.test.mjs`; manual Windows pass with real capture required |
| REC-008 | AC-REC-008 | TC-REC-011 | Automated: `tests/test_audio_devices.py`, `tests/test_mic_follow.py`, `frontend/tests/headset.test.mjs`, `frontend/tests/recorder.test.mjs`; owner's 3.5 mm headset, plugged in three times during a recording, 2026-12-27; USB, Bluetooth and the other side's sound still manual |
| REC-005 | AC-REC-003 | TC-REC-005 | Automated: transcription failure/retry tests |
| CAP-001 | AC-CAP-001 | TC-REC-003 | Automated: missing/silent and final compact-timeline interruption warnings; manual device recovery coverage required |
| TRN-003, TRN-007 | AC-REC-005 | TC-REC-004, TC-REC-007, TC-REC-008, TC-TRN-009, TC-TRN-010 | Automated: `tests/test_improve_keeps_results.py`, `frontend/tests/improve-results.test.mjs`; settings migration, live delta, Quick lifecycle, Improve/cancel/failure, preserved text/focus/selection and hidden-scene tests; native timing/audio quality manual coverage required |
| TRN-010, TRN-011 | AC-TRN-007 | TC-TRN-009 | Automated: importer/batch WebApi tests and per-file session/current-progress/reachable queue-cancel regressions in `transcription-tape-motion.test.mjs` |
| TRN-012, TRN-008 | AC-TRN-008 | — | Automated: settings coupling, sidebar model tests; manual hardware pass required |
| OUT-006 | — | — | Automated: provenance/meta sidecar tests |
| OUT-007, TRN-006 | AC-OUT-006 | TC-SET-001 | Automated: glossary/template store tests |
| TRN-008, NFR-008 | AC-TRN-005 | TC-TRN-007 | Automated: catalog, downloader, archive/path/protocol and crash-fallback contracts; Target: native build plus full corpus/hardware/update audit |
| TRN-009 | AC-TRN-006 | TC-TRN-008 | Automated: raw silence/room-tone/quiet/final-tail classification, Call/Online channel skipping, and conservative Russian draft hint |
| TRN-004 | AC-TRN-001 | TC-TRN-001, TC-TRN-002 | Automated: setup/model guard tests |
| TRN-005 | AC-TRN-003 | TC-TRN-006 | Automated: audio I/O tests; manual installed-build coverage required |
| TRN-006 | — | TC-SET-001 | Automated: glossary tests |
| OUT-001 | AC-OUT-001 | TC-OUT-001 | Automated: output/WebApi tests |
| OUT-002 | AC-OUT-002 | TC-OUT-002 | Automated: history/output tests; per-meeting admission (`tests/test_admission_table.py`, `frontend/tests/batch-ui.test.mjs`, `frontend/tests/admission.test.mjs`) |
| OUT-003 | AC-OUT-003 | TC-OUT-003 | Automated: cleanup blocking tests |
| OUT-004 | AC-OUT-004 | TC-OUT-004 | Automated: output/WebApi current-analysis override tests |
| OUT-005 | AC-OUT-005 | TC-OUT-005 | Automated: pure calendar-helper tests (`frontend/tests/calendar.test.mjs`); manual UI coverage required |
| OUT-008 | AC-OUT-008 | TC-OUT-008 | Automated: `tests/test_audio_mixdown.py`, `tests/test_web_api_share.py`, `frontend/tests/share.test.mjs`, `frontend/tests/meeting-header.test.mjs`. 2026-12-27: the built page with the real bridge copied two files on an isolated clipboard, and both arrived unchanged in a Chromium page. The running app then built the MP3 of 23 real meetings: nothing goes over full scale or is missing, and in the 18 with two voices they differ turn by turn by 0.4 dB, 1.8 at most. The owner used Show in folder in the real window. Teams, Outlook and the sound of the MP3 are not checked by hand yet |
| OUT-009 | AC-OUT-009 | TC-OUT-009 | Automated: `tests/test_meeting_folder.py` (names, texts, the user's own changes), `tests/test_web_api_share.py` (worker, earlier meetings, deletion, the sidecar race), `frontend/tests/share.test.mjs`; the same 2026-12-27 run renamed, added and deleted folders; the owner added the earlier meetings in the running app: 23 folders with the right names, start times and complete texts, the source files unchanged. A new recording, a file edited by hand and a deleted meeting are not checked by hand yet |
| ANA-001, ANA-002 | AC-ANA-001 | TC-ANA-001, TC-ANA-002, TC-ANA-007 | Automated: analysis/custom-provider tests; streamed answers in `tests/test_question_streaming.py` (partial extraction, mocked SSE for all four providers, bridge throttle/gating/cancel), `frontend/tests/questions-motion.test.mjs`, `frontend/tests/live-qa.test.mjs`; manual provider UX required (streaming on a real provider not yet claimed) |
| ANA-005 | AC-ANA-003 | TC-ANA-005 | Automated: analysis focus tests (section zeroing, empty sections, legacy no-focus prompt) |
| ANA-003, ANA-004 | AC-ANA-002 | TC-ANA-003, TC-ANA-004 | Automated: retry/privacy tests (the preflight-estimate coverage was removed with the estimate itself in alpha.246) |
| SET-001 | AC-SET-001 | TC-SET-001 | Automated: settings/WebApi tests |
| SET-002 | AC-SET-001 | TC-SET-002 | Automated: i18n/event tests; full locale manual pass required |
| SET-003 | AC-SET-002 | TC-SET-003 | Automated: pure model-capability readiness matrix; manual Settings navigation pass required |
| APP-001 | AC-APP-001 | TC-APP-001 | Target: native tray smoke test |
| APP-002 | AC-APP-002 | TC-APP-002 | Automated: updater tests; release channel manual coverage required |
| APP-003 | AC-TRN-004 | TC-TRN-004 | Automated: device/mode guard tests |
| APP-004 | AC-APP-003 | — | Automated: hotkey manager tests; manual global-focus coverage required |
| APP-005 | AC-APP-003 | — | Automated: MCP queries/server/registration tests; manual client registration pass required |
| APP-006 | AC-APP-004 | TC-APP-003 | Automated: bridge `set_fullscreen`/persistence/event tests, work-area placement state-machine tests, and pure frontend keyboard-helper + store-sync tests; manual window/tray coverage required |
| APP-007 | AC-APP-004 | TC-APP-003, TC-APP-004 | Automated: settings round-trip/normalization and host placement-attachment tests; manual scaling coverage required |
| APP-008 | AC-APP-005 | TC-APP-005, TC-TRN-009 | Automated: shared entrance recipes plus cassette stage/tab/visibility/app/OS motion lifecycle and cleanup; manual live-recording and actual OS preference coverage required |
| APP-009 | AC-APP-006 | TC-APP-006 | Automated: navigation never locked (`workspace-tabs.test.mjs`, `live-sidebar.test.mjs`); manual recording-while-browsing coverage required |
| APP-010 | AC-APP-007 | TC-APP-007 | Automated: installer-text assertions (`tests/test_release.py`) and host WebView2 storage-path test; manual install/uninstall pass required |
| APP-012 | AC-APP-009 | TC-APP-009 | Automated: admission table and bridge source scan (`tests/test_admission_table.py`, `tests/test_admission_bridge.py`, `tests/test_admission_fixture.py`), frontend store/scan/mount (`frontend/tests/admission.test.mjs`), the pass watchdog (`tests/test_transcription_watchdog.py`, `frontend/tests/transcription-stalled.test.mjs`) and the existing lock tests mounted with backend decisions; manual Windows pass with real capture required |
| APP-011 | AC-APP-008 | TC-APP-008 | Automated: session-buffer and logs-bridge tests with the secrets regression (`tests/test_session_log.py`), plus frontend store/mount/guard tests (`frontend/tests/logs.test.mjs`); manual live WebView2 open/close/copy/save pass required |
| MEET-001 | AC-MEET-001 | TC-MEET-001 | Automated: `tests/test_meet_settings.py` (defaults, old files, invalid values), `tests/test_meet_bridge.py` (no thread or reads while off, switch on/off, titles and codes never logged); manual pass not yet run |
| MEET-002 | AC-MEET-002 | TC-MEET-002, TC-MEET-007 | Automated: `tests/test_meet_controller.py` (join/leave/short drop/manual stop/busy/pause/already running/claim timeout), `tests/test_meet_presence_identify.py` (registry and Meet identification on the 2026-11-17 Edge samples), `tests/test_meet_bridge.py` (start token, claim, leave → stop, notify only for a claimed start and only while `meet_notify` is on, text limits); frontend listeners, strip countdown, start announcement (focused/unfocused/off) and the `meet_start` sound gate in `frontend/tests/meet-auto.test.mjs`; strip and settings reviewed in the dev preview 2026-11-18 (RU, dark/light, 1100×760 and 900×640, Recorder live layout and History); real-call check of the detection itself passed 2026-11-17 (Edge); owner run 2026-11-18 in the source app with the built frontend (Edge): the call already running at switch-on was skipped, two later joins auto-started with the link code read and both recordings saved, owner confirmed it works; the stop cause was not logged then (a log line was added afterwards); a join during a manual recording was skipped as busy (log 00:38); with the window hidden in the tray an auto start was claimed at 10:09 and the owner confirmed "works from the tray" |
| MEET-003 | AC-MEET-003 | TC-MEET-002, TC-MEET-003, TC-MEET-004 | Automated: `tests/test_meet_controller.py` (prompt, silence, never, record-without-asking), `tests/test_meet_bridge.py` (always/never answers, rule edit/delete), `tests/test_meet_settings.py` (cap, merge), `frontend/tests/meet-auto.test.mjs`; manual pass not yet run |
| MEET-004 | AC-MEET-004 | TC-MEET-005 | Automated: `tests/test_meet_bridge.py` (discard deletes only the session's files including a trace written before the claim, keeps an older file of the same stem, refuses manual/late discards); manual pass not yet run |
| MEET-005 | AC-MEET-005 | TC-MEET-006 | Automated: `tests/test_meet_bridge.py` (mode applied and restored, unready Interview not started, names learned, summary after save); manual pass not yet run |
| MEET-006 | AC-MEET-006 | TC-MEET-008 | Automated: `tests/test_meet_bridge.py` (stored at the claim, gone after a discard, no code), `tests/test_web_api_share.py` (kept through every save, by hand, private Interview); a real call not yet checked |
| ANA-006 | AC-ANA-001 | TC-ANA-001 | Automated: analysis/question cancel tests, `tests/test_transport_cancel.py` (local socket server: silent headers, slow body, endless SSE line, non-SSE body, Custom `force_blocking`, retry pause), `tests/test_web_api_analysis.py` (`question_job`), `frontend/tests/recent-questions.test.mjs` (background chips with Cancel, History); real provider pass not yet claimed |
| ANA-007 | — | — | Automated: analysis/custom-provider tests |
| ANA-008 | — | — | Automated: cancel/exit-confirm tests |
| ANA-009 | AC-ANA-004 | TC-ANA-006 | Automated: `tests/test_analysis.py` (schema/normalization) and `tests/test_web_api_analysis.py` (pending, saved, stale, manual-title cases); real provider pass not yet claimed |
| ANA-010 | AC-ANA-005 | TC-ANA-007 | Automated: `tests/test_title_only.py` and `frontend/tests/summary-footer.test.mjs`; real provider pass not yet claimed |
| INT-001, INT-002 | AC-INT-001 | TC-INT-001, TC-INT-002 | Automated: `tests/test_interview.py` (profile/conversation-mode/provisional-prompt/question-override), `tests/test_interview_bridge.py` (live-tail request-only archive and frozen retry), `tests/test_interview_tiers.py` (Quick/Full share the same tail and focus), `tests/test_interview_replay.py` (saved-request focus replay), `tests/test_interview_settings.py`, `frontend/tests/interview.test.mjs` (`latestLiveThemBlock`) plus `frontend/tests/interview-ui.test.mjs` and `frontend/tests/ghost-ui.test.mjs` (gray-tail readiness, no auto-send); physical gray-before-white call pass remains pending; `tests/test_interview_prompts.py`, `frontend/tests/interview-prompts.test.mjs`, `frontend/tests/interview-prompts-ui.test.mjs` (answer formats, exact on-screen text, one request path, draft library and frozen text); `tests/test_interview_profiles.py`, `frontend/tests/interview-profiles.test.mjs` (preparation profiles: migration, switch/create/rename/delete, rollback, unsaved-edit question, Check questions saved) |
| INT-003, INT-004 | AC-INT-002 | TC-INT-003, TC-INT-004 | Automated: `tests/test_interview.py` (full-context/no-earlier-suggestions/streaming-schema/providers/budget, question-shaped conversational prompts and B1 wording), `tests/test_interview_quality.py` (visible Quick, conservative repair, adaptive stream reset, cancellation and real-tier persistence/basis), `tests/test_interview_trace_replay.py` (frozen input integrity, shared generation and actual HTTP cap), `frontend/tests/answer-markup.test.mjs` (bold/bullets rendered as text, Copy without markers); old model/format reports deleted by owner decision; fresh [12 serial Quick checks](2026-11-07-cerebras-serial-12.md) cover Cerebras timing, selection and answer quality; manual provider acceptance remains separate |
| INT-005 | AC-INT-003 | TC-INT-004 | Automated: `tests/test_interview_bridge.py` (cancel/retry/Stop/switch isolation, epoch guards) plus `frontend/tests/interview.test.mjs` (delta/question guards); live-hardware lifecycle pass not yet claimed |
| INT-006, INT-007 | AC-INT-004 | TC-INT-005, TC-INT-006 | Automated: `tests/test_interview_output.py` (sidecar/export), `tests/test_interview_bridge.py` (persistence/restore), `frontend/tests/interview-ui.test.mjs` (panel); manual persistence/UI pass not yet claimed |
| NFR-001, NFR-002 | AC-TRN-002, AC-OUT-001 | TC-TRN-003, TC-OUT-001 | Automated: atomic write/download tests |
| NFR-003 | AC-REC-002, AC-APP-001 | TC-REC-001, TC-APP-001 | Automated: worker/state-lock tests; manual shutdown coverage required |
| NFR-004 | AC-OUT-002 | TC-OUT-002, TC-TRN-006 | Automated: schema compatibility tests |
| NFR-005, NFR-007 | AC-ANA-002, AC-SET-001 | TC-ANA-003, TC-SET-002, TC-TRN-009 | Automated: message-key/i18n and localized cassette-engraving tests; manual privacy and full locale pass required |
| NFR-006 | — | BuildRelease smoke path | Automated by release build pipeline |

## Gaps to close first

1. Build and smoke the native sidecar on the supported MSVC/CMake toolchain.
2. Complete the streaming 20-hour corpus, stability, licensing, and installed-
   update audit; do not publish runtime/model assets before it passes.
3. Add an end-to-end capture-health test for missing and silent channels.
4. Add a native tray smoke test that records while the window is hidden.
5. Add a frozen-build mixed-format history test.
6. Add a full 15-locale UI smoke pass to the release checklist.

## Ghost implementation coverage (local checks complete; real-call acceptance open)

| Requirements | Acceptance | Manual scenarios | Implementation / evidence |
|---|---|---|---|
| INT-008 | AC-INT-008 | TC-INT-008, TC-INT-014, TC-INT-015, TC-INT-016, TC-INT-019 | `test_web_api_settings.py` (Interview ↔ streaming engine), `test_settings.py`, compiled `live-sidebar.test.mjs`, `test_ghost_recording_stop.py`, `test_live_runtime_client.py`, compiled `ghost-ui.test.mjs` and two-instance `interview-ui.test.mjs`; fast Stop/next Start and clean/dirty Prepare covered with mocks; physical device timing and post-Ghost exit acceptance open |
| INT-009 | AC-INT-009 | TC-INT-009, TC-INT-017 | `test_interview_tiers.py` (draft ownership), `test_interview_chaining.py` (Quick→Full waiting, cancel/Stop/Retry), `test_interview_full_modes.py` (three Full behaviors, Full with no usable Quick, Retry), `test_interview_quality.py` (normalized main Quick in Full basis/history; rejected Quick starts no Full), `ghost.test.mjs`, compiled `ghost-ui.test.mjs` per-card clipboard/snapshot/refusal cases (a continuing Full copies Quick, a blank line and the story); real-host dual-stream render/Stop retention; stale jobs and request identity covered |
| INT-010 | AC-INT-010 | TC-INT-010 | Primary/reserve-before-content tests, fresh manual Full and frozen retries; real providers/latency acceptance open |
| INT-011 | AC-INT-011 | TC-INT-011 | Real Windows 10 WebView2 capture/alpha/restoration passed; width handle: `tests/test_ghost_window.py` (right edge, work area, bridge validation), compiled `ghost-ui.test.mjs` (drag and arrow keys); conferencing/Windows 11 acceptance open |
| INT-012 | AC-INT-012 | TC-INT-012 | `test_hotkey.py`, `test_ghost_window.py`, `ghost.test.mjs`, compiled `ghost-ui.test.mjs` recovery/persistent-error/late-reply cases; actual Windows RegisterHotKey conflict 1409 and recovery after releasing the blocker passed; real native hit testing, hide/restore and message-thread callbacks passed; physical keys/mixed DPI/NVDA open |
| INT-013 | AC-INT-013 | TC-INT-013, TC-INT-015, TC-INT-024 | Real Stop-path no-write tests, independent blocked source writer/next Start, error/retry/deduplication, exit/deletion and snapshot recovery tests; the end of an unfinished text: `tests/test_unfinished_tail.py`, `tests/test_offline_decode.py`, `frontend/tests/unfinished-text.test.mjs`, checked in the real app with prepared speech and a slowed engine, a real interview is open; earlier output/export/no-output host checks remain; real device timing open |
| INT-014 | AC-INT-014 | TC-INT-018 | `tests/test_interview_trace.py` (writer, press reconstruction, saving off, write failure, deletion, sanitizing), `frontend/tests/ghost.test.mjs` (applied acknowledgement, action context), compiled `ghost-ui.test.mjs` (button context); live rehearsal pending |
| INT-015 | AC-INT-015 | TC-INT-020, TC-INT-021, TC-INT-022, TC-INT-023 | `tests/test_interview_knowledge.py` (index parsing, path safety, limits, UTF-8, cache, selector reply, watchdog, cancel, reserve), `tests/test_interview_knowledge_wiring.py` (one selection per press, Quick/Full/Retry, budget drop, next-session freeze, trace linkage; mocked transports), `tests/test_interview_knowledge_api.py` (folder set/choose/check bridge, recording deferral), `tests/test_interview.py` with `tests/fixtures/interview_no_knowledge_messages.json` (knowledge-free prompt bytes, block position, budget, closing final check), `tests/test_interview_output.py` (`kb_files` additive sidecar), `tests/test_interview_settings.py` (key defaults and validation), and `frontend/tests/interview-knowledge-api.test.mjs`, `frontend/tests/interview-knowledge-ui.test.mjs`, `frontend/tests/interview-knowledge-locales.test.mjs` (bridge, warning and Ghost dismissal, 15 locales). The built frontend ran in a synthetic native window with a local mock provider (RU dark/light, minimum size with German, broken link/PDF/15 001-character Cyrillic file, Ghost warning and native fit shrink, warning link during synthetic capture); no real provider, actual audio capture or LLM answer. Text-backend runs with real providers ([2026-11-02](2026-11-02-interview-knowledge-quality.md), [2026-11-03](2026-11-03-interview-knowledge-prompts.md)) cover selection and answer quality without audio/ASR or Ghost; owner rehearsals M1–M3 and the full M4 remain pending |

Detailed scope and remaining acceptance: [Ghost verification report](2026-10-18-interview-ghost-mode.md).
The alpha.336 [native recovery follow-up](2026-10-19-ghost-native-recovery.md)
adds failed-exit/reentry, effective-state, retry-hotkey and pending-state sound
coverage for INT-011/012 (`test_ghost_recovery.py`, `ghost.test.mjs`).
The [real provider smoke](2026-10-19-ghost-real-provider-smoke.md) covers
short-input Quick/Full on Cerebras, OpenRouter and Custom plus a real reserve
success for INT-009/010. Groq returned HTTP 403 and remains unverified for this
account/route; long-context and real-call acceptance stay open.
