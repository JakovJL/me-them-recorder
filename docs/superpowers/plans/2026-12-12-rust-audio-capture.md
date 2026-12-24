# Rust audio capture implementation

Requirements: REC-001, REC-003, REC-004, CAP-001, TRN-003, TRN-005,
NFR-001, INT-013, MEET-004. Specification:
[`2026-12-12-rust-audio-capture.md`](../specs/2026-12-12-rust-audio-capture.md).

- [x] Add pinned Rust worker/build tooling under the existing workspace;
      build output stays in ignored `build/`.
- [x] Implement the versioned control protocol, bounded writer, indexed PCM
      spool and shared timeline, with hardware-free synthetic input.
- [x] Add Windows WASAPI capture and conservative selected-device resolution.
- [x] Add the Python client/session adapter and lazy spool readers; wire Start
      to explicit backend selection and preserve the no-save path.
- [x] Keep live reads and final encoding bounded, preserve save-error Retry,
      and provide explicit non-destructive recovery tooling.
- [x] Run Rust/Python tests and a long synthetic resource probe; review changed
      paths for lost audio, races, path handling and shutdown ordering.
- [x] Update current architecture/backend/developer docs and version/test count
      where required; record results and exact manual steps.
- [x] Merge into the current line with the Python recorder still the default.
- [ ] Obtain physical Windows acceptance before changing the default backend.

Code is ready as an opt-in prototype, merged on 2026-12-24 as alpha.406 (its
own branch numbered it alpha.405). Automated evidence and the
requested manual scenarios are in
[`2026-12-12-rust-audio-capture.md`](../../testing/2026-12-12-rust-audio-capture.md).
The Python default, packaging pipeline and published runtime catalogs remain
unchanged. Tauri is outside this implementation.
Physical Calls with both 20- and 200-ms WASAPI buffers exposed BUG-102 (mic
frame loss). The worker now reports device-position/QPC diagnostics; a short
physical run confirmed 0.520 s of source-position holes. A build preserving
each small gap immediately passes synthetic export tests; its physical retest
also passed (6.520 s / 0.002 s precisely preserved in the two track indexes).
The source-loss cause still blocks capture acceptance.
