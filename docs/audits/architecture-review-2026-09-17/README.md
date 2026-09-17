# Performance review — 2026-09-17

Read-only performance review of the repository (Python backend + Svelte
frontend), produced by Union Alpha (opencode). The original working copy lives
in the OS temp directory; this folder keeps the in-repo copy.

- `report.html` — the full review (Russian), rendered with Tailwind from CDN;
  the text is readable without it.
- [README.md](./README.md) — this summary.

## Scope and evidence

No source files were modified. Real recordings, transcripts, and credentials
were not read; models and external APIs were not run; end-to-end WebView2/GPU
profiling was not performed. One isolated micro-benchmark was executed
(see below). Confirmed repeated work is separated from unmeasured
user-visible impact throughout the report.

## Top candidates (in recommended order)

1. **History search: reuse the date formatter and prepared search strings.**
   `HistoryView.svelte:61–74` rebuilds every haystack per keystroke, and
   `format.js:34` constructs a new `Intl.DateTimeFormat` per call — even for
   title-only searches. Micro-benchmark (Node 24.11.1, 1000 synthetic dates,
   ru-RU): current `formatDateTime` 79.69–89.34 ms vs 1.89–2.38 ms with a
   reused formatter; identical output on all 1000 dates. This is a local
   Node cost, not a measured whole-UI speedup.
2. **History refresh parses the entire archive.** `output.py:136–175`
   (`list_saved_meetings`) loads every meeting through the full loader —
   transcript parsing, `Segment` reconstruction, analysis and Q&A sidecars —
   although the list only needs Q&A presence, and metadata is read again for
   the title. Drop the redundant reads first; then consider a row cache with
   change-signature invalidation. SQLite is not required for the first step.
3. **Long transcripts keep every row in the DOM**, including inside the
   hidden (`display:none`) transcript tab (`TranscriptView.svelte`,
   `LivePanel.svelte`, `MeetingWorkspace.svelte:117–118`). Measure at
   1k/5k/10k segments before windowing; text selection, Copy, search,
   timestamp navigation, and scroll position must survive.
4. **Live updates re-copy/sort the accumulated draft** on every commit
   (`gui/web_api.py:1925–1938`, `transcribe/streaming.py:186–189,399–445`,
   `bridge.js:993–999,1017–1027`). Existing guards (delta events, no-op
   suppression, per-stream emit budget) must be preserved.
5. **Idle CPU: the decorative rAF loop keeps easing/scanning after motion
   settles** (`Recorder.svelte:651–719`); poll runs at a fixed 120 ms cadence
   (`bridge.js:1203–1210`). Measure before parking; never park recording,
   hotkeys, or warning delivery.
6. **Long-audio memory and partial-save retry**: native decode holds the
   whole decoded source (both tracks in the Nemotron replay, 
   `audio/io.py:238–246`, `offline.py:54–72`); a failed second track makes
   Retry re-encode the already-saved first track (`gui/web_api.py:1410–1439`).

## Explicitly not performance findings

The large `WebApi` aggregate (root ~4.5k lines, ~9.9k with mixins) and the
duplicated download loops across the model/runtime managers are maintenance
(locality/leverage) findings from the architecture review. They do not, by
themselves, make the app slow; treat them separately from perf work.
Recognition speed itself (model/quant/backend choice, VRAM, RTF) needs its own
measured experiment on permitted audio and was not diagnosed here.

## Follow-up policy

Same as the other audits in this directory: findings are candidates, not
accepted bugs. Verify against current code, measure before/after on identical
data, and add regression tests (e.g. formatter-output parity, history listing
against synthetic archives) before changing production behavior.
