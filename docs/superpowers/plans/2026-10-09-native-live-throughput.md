# Native live throughput implementation plan

> **For agentic workers:** Use executing-plans to implement this bounded fix; OpenCode owns the regression-test package and Codex owns diagnosis, implementation, and real native verification.

Covers: TRN-003, REC-004, NFR-008.

**Goal:** Stop cumulative native live backlog on the owner's paired Call recording without dropping audio or changing models.

**Reopened after owner verification (2026-10-10):** alpha.291 ran with
R=13 but still reached 41.7 seconds of live lag. The implementation tasks
below are complete; the overall goal is not. Compare the full GUI/capture
lifecycle against the successful isolated worker before choosing another
fix. Evidence: `docs/testing/2026-10-10-live-capture-throughput.md`.

**Architecture:** The production live worker selects trained Nemotron right context R=13 (1040 ms lookahead, 1120 ms native encoder steps) when the installed manifest supports `offline-context`. Preserved older runtimes keep R=0. The existing 320 ms transport cadence, silence gate, per-turn context preservation, and offline R=13 remain intact.

**Tech stack:** Python, the existing verified transcribe.cpp livefix3 runtime, Nemotron 3.5 Q4, Windows/Vulkan.

## Constraints

- Preserve all existing dirty work; continue the existing fix branch. Commit/push/PR follow the owner's authorization; no release or runtime asset replacement. On 2026-10-10 the owner authorized publication together with the idle-loopback counter fix.
- Keep both original tracks and all samples. No CPU affinity or system power changes in the shipped fix.
- Use the installed manifest capability: livefix3 hello does not advertise `offline-context` even though its manifest and begin handler support it.
- A GPU-only explanation is insufficient: CPU prediction and small encoder steps are measured bottlenecks. No accuracy claim without a human reference.

## Task 1: Select a sustainable native live context

Files: `transcribe/streaming.py`, `gui/web_api.py`, `tests/test_live_worker.py`, `tests/test_live_streaming.py`.

- [x] Add `LIVE_CONTEXT_RIGHT = 13` beside the streaming batch constants with the trained lookahead/encoder-step rationale.
- [x] In `_run_streaming_live`, import `supports_offline_context`; pass `context_right=LIVE_CONTEXT_RIGHT if supports_offline_context() else 0` to the existing coordinator start. Record the selected context in the start diagnostic.
- [x] Add regression coverage for the actual worker selecting 13 on a supported manifest, 0 on an older one, and preserving 13 across per-channel finalize/reopen. Keep explicit offline contexts unchanged.
- [x] Run the focused live/coordinator/client/offline tests, then the Python suite and requirement-link check. Do not overlap CPU-heavy tests with native measurements.
- [x] Run the actual `_run_streaming_live` on capture-paced original 48 kHz paired audio in 1024-frame blocks, including Stop drain; record peak/final lag, sample continuity, timestamps, and emitted channels. Extend verification if backlog keeps growing.
- [x] Bump alpha.290 to alpha.291, synchronize version lines and test counts, and update affected architecture/backend/frontend-contract docs and release notes relative to published alpha.266. Write measured results and their limits in `docs/testing/`.
- [x] Independently inspect the final diff and leave the fix available for owner verification after restarting the backend. Native runtime/model assets remain unchanged.
