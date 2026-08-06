# Audit 7 — security

Scope: credentials, `.env`, logs, temporary files, path traversal, archive
extraction, subprocesses, URLs and redirects, updater/checksums, worker
protocol, Custom API, installer, and user-controlled filenames.

## Findings

### M1 — Transcript-derived prompt may be inherited through worker environment

Locations reported: `transcribe/groq_engine.py:348`,
`transcribe/glossary.py:36-55`, `local_runtime_client.py:117-127`.

The audit suspects that transcript-derived prompt text can reach the child
worker through inherited `os.environ`. The exact assignment needs a local code
check; if confirmed, prompt data should travel only in the JSON-lines request
and transcript-derived environment values should be scrubbed before `Popen`.

Suggested test: capture the worker `Popen` environment and assert it contains
no glossary or transcript prompt value.

### M2 — Custom API follows redirects without re-validating the final host

Locations: `analysis/custom_api.py:52-71`, request calls around `128` and `192`.

Custom API intentionally permits local `http://` endpoints, but a redirect from
a configured local endpoint to an arbitrary host could forward the
Authorization header. The updater already validates final URLs; Custom API
should use a redirect handler that rejects cross-host or cross-scheme redirects
before sending credentials.

Suggested test: local mock server returns `302 Location: http://evil.example/`;
assert the request is rejected and no credential reaches the redirected host.

### M3 — Device names appear in INFO logging

Location: `gui/web_api.py:2198-2206`.

The audit found no transcript text or token values logged, but device labels
are written in channel-health logging. This is low privacy impact and optional
to reduce.

## Verified clean areas

- `.env` ignore rules, atomic credential save/rollback, and token deletion.
- Log rotation and temp-file cleanup.
- Path traversal protections for output, models, and worker audio paths.
- Runtime archive traversal, symlink/hardlink/device rejection, and extraction
  size limits.
- No `shell=True`; worker and installer use argument lists.
- HTTPS and SHA-256 validation for updater/runtime releases.
- Runtime index schema, per-part validation, capability checks, and protocol
  framing.
- Installer privilege/destination policy and isolated smoke AppId.
- Generated recording filenames, bounded `them_name`, and glossary limits.

## Priority

1. Verify and fix Custom API redirect handling.
2. Verify whether transcript prompts enter the worker environment; remove that
   path if present.
3. Optionally remove device names from INFO logs.

No files were modified by the audit.
