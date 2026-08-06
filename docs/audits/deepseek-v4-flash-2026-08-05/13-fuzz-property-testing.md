# Audit 13 — fuzz and property-based testing

Scope: JSON-lines protocol, runtime indexes/archives, updater resume/cancel,
settings/credentials, audio/output formats, user text/filenames, frontend event
stores, and repeated state sequences.

## Confirmed bugs to cover first

### B1 — Stop race can hit a cleared live-stop event

Location: `gui/web_api.py` Stop/finally paths around `2283`, `2421`, and
`2527`.

The audit found an interleave where the worker clears `_live_stop_event` between
the bridge's checks and the final stop call. The stop path can raise
`AttributeError` after the session has already stopped, leaving save state
stuck.

Test: exhaustively interleave worker exit and bridge Stop; assert no exception,
session cleanup, one save, and `_saving_recording=False`.

### B2 — `ok: true, result: null` is not normalized safely

Location: `local_runtime_client.py:228` and diarize/segment consumers.

An empty result becomes `{"value": None}` and later `.get()` can raise
`AttributeError` instead of returning an empty result or a typed protocol error.

Test: scripted response lines for `result:null`, wrapped null, empty turns,
malformed JSON, and wrong-id/current-id sequences.

### B3 — Resume trusts an unvalidated partial prefix

Location: `updater.py:308-320`.

A partial shorter than the expected release is resumed by offset without proving
that its prefix belongs to the same payload. Final hash verification catches a
bad result after a potentially huge wasted transfer, and concurrent writers can
make the situation worse.

Test: correct and wrong prefixes at every length; invariant is that the final
published target is absent or byte-identical and hash-verified.

### B4 — Archive exact-size accounting should be property-tested

Location: `runtime_manager._extract_runtime` around `675-689`.

Directory members and file members contribute differently to decompressed size
accounting. Generate valid, truncated, nested, empty-directory, and link-member
archives and assert extraction/validation agree and never publish partial data.

### B5 — Engine operation locks can retain old engines

Location: `transcribe/engine_pool.py:34-35`, `80-100`.

Property: after repeated cache clear/replacement cycles, old engines are not
reachable through lock entries and a newly allocated engine never shares an
obsolete lock.

### B6 — Frontend timestamp formatter is not finite-safe

Location: `frontend/src/lib/format.js` `_hhmmss`.

NaN/Infinity can render as `NaN:NaN:NaN` instead of a safe timestamp.

Test inputs: NaN, infinities, negative, huge, string, null, undefined, and
fractional values; invariant is a valid `HH:MM:SS` string.

### B7 — Checksum filename binding is too permissive

Location: `updater._checksum_from_asset` around `223-226`.

Fallback checksum parsing should accept only the exact expected filename and a
64-hex digest, including the standard optional `*` marker.

### B8 — Empty multipart parts should fail deterministically

Location: `runtime_manager._MultipartReader:590-605`.

Generate empty/truncated parts at every position; invariant is no hang and no
partial runtime activation.

### B9 — Current-version update partial is removed by cleanup

Location: `updater.py:375-393`.

Property matrix: completed/partial × current/newer/older. Current-version
partials must survive cleanup so resume works after restart.

## Recommended test set

1. `tests/test_live_worker.py` — deterministic Stop interleaving.
2. `tests/test_runtime_manager.py` — `result:null` protocol responses.
3. `tests/test_updater.py` — wrong-prefix resume safety.
4. `tests/test_updater.py` — current-version partial preservation.
5. `tests/test_runtime_manager.py` — archive member/size properties.
6. `tests/test_runtime_manager.py` — index parts/size/hash invariants.
7. `tests/test_runtime_manager.py` — empty multipart parts.
8. `tests/test_runtime_manager.py` — engine lock lifetime.
9. `tests/test_glossary.py` — prompt size/dedupe properties.
10. `tests/test_diarize.py` — overlap/tie-break properties.
11. `tests/test_groq_mock.py` — overlap dedupe idempotence.
12. `tests/test_settings.py` — arbitrary malformed JSON never raises.
13. `frontend/tests/i18n.test.mjs` — interpolation never leaves placeholders.
14. `frontend/tests/recorder.test.mjs` — random event sequence invariants.
15. `frontend/tests/progress.test.mjs` — progress payload normalization.
16. New `frontend/tests/format.test.mjs` — finite timestamp formatting.
17. `tests/test_web_api_recording.py` — meeting switch during save sequence.

## Test approach

Use deterministic exhaustive interleavings for thread races, seeded bounded
loops for data generators, and counterexample-driven shrinking. The current
project uses plain pytest and Node tests; adding Hypothesis is not required for
the first pass.

No files were modified by the audit.
