# Audit 2 — Local Runtime V3

Scope: CUDA/CPU selection, runtime discovery, multipart downloads, resume,
checksums, atomic installation, manifests, capabilities, and release tooling.

## Findings

### P1 — Decompressed runtime content is protected by sizes, not per-file hashes

Location: `runtime_manager.py:884-888`, manifest validation around `691-751`.

The audit notes that the archive and parts are hash-checked, but installed
manifest entries are size-checked rather than content-hash-checked. A
same-size corrupted file could therefore install and fail later during model
load or transcription.

Suggested fix direction: publish per-file hashes or a decompressed-content
digest and verify it before activation. This is a design change and should be
weighed against the archive hash already protecting the downloaded payload.

### P1 — Resume provenance and variant namespace need explicit isolation

Locations: `updater.py:301-371`, `config.py:91-96`,
`runtime_manager.py:758`.

The audit identifies two related risks: stale `.part` files are resumed based
only on size, and CUDA/CPU downloads share a common download directory. An
interrupted file from one variant could be reused for the other variant if
names are not variant-specific.

Suggested verification: leave a CUDA partial, start a CPU download in the same
directory, and assert the CPU request starts from zero with separate names.

### P2 — Locked worker backup can poison a later runtime installation

Locations: `runtime_manager.py:645`, `697-706`.

The audit claims a running worker can prevent backup cleanup on Windows,
leaving `.<version>.previous` behind. A later install may then fail while
removing the stale backup.

Suggested verification: simulate a locked worker EXE and repeat installation;
assert the operation either waits/refuses cleanly or recovers on the next run.

### P2 — Fallback runtime can be reported as fully installed

Locations: `runtime_manager.py:274-293`, `356-361`, `378-394`.

The audit claims that a CPU-only machine with only legacy `cu121-v1` can get a
fallback path while the UI reports `installed=true`, suppressing the setup
plan and silently losing newer capabilities such as prompt support.

Suggested verification: resolve a CPU device with only legacy CUDA runtime
installed and assert the snapshot exposes the fallback or proposes CPU setup.

### P2 — Shared V3 tag makes a single-variant runtime fix expensive

Locations: `tools/publish_runtime.ps1:82-107`,
`tools/build_runtime_pack.py:150-163`.

The audit notes that the publisher requires both CUDA and CPU variants under
one immutable tag, so a CPU-only correction requires rebuilding/re-publishing
the large CUDA payload too.

Suggested follow-up: document this as an intentional release policy or split
variant tags in a future version; do not change the current published tag.

### P2 — Inactive runtimes are not automatically reclaimed

Location: `runtime_manager.py:821-839`.

The audit claims that `cleanup_inactive_runtimes()` is not called after a
device switch, so CUDA and CPU runtimes can accumulate on disk.

Suggested verification: install both variants, switch active device, and
assert cleanup behavior is explicit and visible to the user.

### P2 — Legacy worker protocol is not compared to selected manifest exactly

Locations: `runtime_manager.py:518-544`, `local_runtime_client.py:143-158`.

The audit claims the client checks membership in supported protocol versions
but does not compare the worker's exact ping version to the selected
manifest's version.

Suggested verification: fake a legacy runtime whose ping reports a different
protocol and assert startup fails with a clear mismatch error.

## Model self-withdrawals

The audit considered and rejected as real defects: a multipart boundary
`readinto` issue with local files, CPU `compute_type` handling (the worker
correctly overrides it), and a CPU-only publish path as a correctness bug.

## Status

These are model-generated candidates. No production fix was applied.
